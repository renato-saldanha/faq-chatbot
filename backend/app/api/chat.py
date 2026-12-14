import logging
import uuid
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._deps import get_answer_verifier, get_embedding_generator, get_faq_repository
from app.config import Settings, get_settings
from app.db import get_db_session
from app.rate_limit import limiter
from app.repositories.faq_repository import FaqRepository
from app.repositories.interacao_repository import InteracaoRepository
from app.repositories.limites_demo_repository import LimitesDemoRepository
from app.repositories.tentativas_invalidas_repository import TentativasInvalidasRepository
from app.services.chat_service import ChatResponse, ChatService
from app.services.classificador_entrada import (
    ClassificadorEntrada,
    TipoEntradaInvalida,
    get_classificador_entrada,
)
from app.services.client_ip import get_client_ip, hash_client_ip
from app.services.clock import Clock, get_clock
from app.services.entradas_invalidas_service import (
    Bloqueado,
    EntradasInvalidasService,
    Reescrita,
    SessaoEncerrada,
)
from app.services.limites_demo_service import BloqueioInfo, LimitesDemoService, SessaoChatInfo
from app.services.mensagens_demo import (
    MENSAGEM_CHAT_INDISPONIVEL,
    MENSAGEM_RAPIDO_DEMAIS,
    MENSAGEM_SESSAO_EXPIRADA,
    aviso_limite_demo,
    aviso_limite_sessao,
)
from app.services.similarity_service import (
    ConfirmingSimilarityService,
    EmbeddingSimilarityService,
    FallbackSimilarityService,
    FuzzySimilarityService,
    HybridSimilarityService,
    SimilarityService,
    normalize_text,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])

__all__ = ["get_classificador_entrada", "get_entradas_invalidas_service", "router"]


@lru_cache
def get_similarity_service() -> SimilarityService:
    """Instância única por processo — o backend não guarda estado de request (repository é injetado por chamada).

    O fuzzy puro usa SIMILARITY_THRESHOLD; o fuzzy que atua como fallback de embedding/hybrid usa
    FALLBACK_SIMILARITY_THRESHOLD. Com a chave da OpenAI vazia, o fallback atende tudo e nenhum cliente é criado.
    Com a chave, embedding e hybrid passam pela confirmação na faixa intermediária, dentro do fallback.
    """
    settings = get_settings()
    backend = settings.similarity_backend
    if backend == "fuzzy":
        return FuzzySimilarityService(threshold=settings.similarity_threshold)
    if backend in ("embedding", "hybrid"):
        fallback = FuzzySimilarityService(threshold=settings.fallback_similarity_threshold)
        if not settings.openai_api_key.strip():
            return fallback
        embedding = EmbeddingSimilarityService(get_embedding_generator())
        primary: SimilarityService = embedding
        if backend == "hybrid":
            primary = HybridSimilarityService(
                FuzzySimilarityService(threshold=settings.similarity_threshold), embedding
            )
        confirmando = ConfirmingSimilarityService(primary, get_answer_verifier(), settings.direct_answer_threshold)
        return FallbackSimilarityService(confirmando, fallback)
    raise ValueError(f"SIMILARITY_BACKEND inválido: {backend!r}")


class ChatAskRequest(BaseModel):
    pergunta: str = Field(max_length=1000)
    # Só vale no modo demonstração. Fora do formato UUID, o FastAPI responde o 422 padrão antes das regras de F03.
    sessao_id: uuid.UUID | None = None

    @field_validator("pergunta")
    @classmethod
    def pergunta_nao_pode_ser_vazia(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("pergunta não pode ser vazia")
        return v


class ChatSessionResponse(BaseModel):
    sessao_id: uuid.UUID
    perguntas_restantes: int


class ChatBlockedResponse(BaseModel):
    bloqueado: bool
    mensagem: str
    contato: str


class ChatAskDemoResponse(ChatResponse):
    perguntas_restantes: int
    sessao_encerrada: bool
    aviso_encerramento: str | None
    contato: str | None
    # Verdadeiro na reescrita de uma entrada inválida (PRD §6 F04); toda resposta da demo traz o campo.
    invalida: bool = False


def get_interacao_repository(session: AsyncSession = Depends(get_db_session)) -> InteracaoRepository:
    return InteracaoRepository(session)


def get_chat_service(
    faq_repository: FaqRepository = Depends(get_faq_repository),
    interacao_repository: InteracaoRepository = Depends(get_interacao_repository),
) -> ChatService:
    similarity_service = get_similarity_service()
    return ChatService(similarity_service, interacao_repository, faq_repository)


def get_limites_demo_service(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
) -> LimitesDemoService:
    return LimitesDemoService(LimitesDemoRepository(session), clock, settings)


def get_entradas_invalidas_service(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    clock: Clock = Depends(get_clock),
    limites: LimitesDemoService = Depends(get_limites_demo_service),
) -> EntradasInvalidasService:
    return EntradasInvalidasService(TentativasInvalidasRepository(session), limites, clock, settings)


def _modo_demo_ligado() -> bool:
    return get_settings().demo_mode


def _ip_hash(request: Request, settings: Settings) -> str:
    return hash_client_ip(get_client_ip(request), settings.ip_hash_secret)


async def _resposta_de_bloqueio(service: LimitesDemoService) -> JSONResponse:
    corpo = await service.resposta_bloqueio()
    return JSONResponse(
        status_code=403,
        content=ChatBlockedResponse(
            bloqueado=corpo.bloqueado, mensagem=corpo.mensagem, contato=corpo.contato
        ).model_dump(),
    )


@router.post(
    "/session",
    status_code=201,
    response_model=ChatSessionResponse,
    responses={403: {"model": ChatBlockedResponse}, 503: {"description": "Banco indisponível"}},
)
async def criar_sessao(
    request: Request,
    settings: Settings = Depends(get_settings),
    service: LimitesDemoService = Depends(get_limites_demo_service),
) -> ChatSessionResponse | JSONResponse:
    """Abre a sessão de chat do carregamento da página (só no modo demonstração; PRD §6 F03)."""
    if not settings.demo_mode:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        resultado = await service.criar_sessao(_ip_hash(request, settings))
    except (SQLAlchemyError, OSError, TimeoutError):
        # Sem IP nem hash no log (Regra 4); o engine esconde os parâmetros das consultas (hide_parameters).
        logger.warning("Banco indisponível ao criar sessão de chat", exc_info=True)
        return JSONResponse(status_code=503, content={"detail": MENSAGEM_CHAT_INDISPONIVEL})
    if isinstance(resultado, BloqueioInfo):
        return await _resposta_de_bloqueio(service)
    return ChatSessionResponse(sessao_id=resultado.sessao_id, perguntas_restantes=resultado.perguntas_restantes)


async def _responder_entrada_invalida(
    tipo: TipoEntradaInvalida,
    body: ChatAskRequest,
    sessao: SessaoChatInfo,
    settings: Settings,
    service: LimitesDemoService,
    entradas_invalidas: EntradasInvalidasService,
) -> ChatAskDemoResponse | JSONResponse:
    """Efeito da entrada inválida (PRD §6 F04): reescrita (200), bloqueio (403) ou sessão encerrada (410).

    Não reserva pergunta, não cria interação e não chama a busca: a resposta repete o contador que a sessão já tinha.
    """
    desfecho = await entradas_invalidas.tratar(tipo, normalize_text(body.pergunta), sessao)
    if isinstance(desfecho, Bloqueado):
        return await _resposta_de_bloqueio(service)
    if isinstance(desfecho, SessaoEncerrada):
        raise HTTPException(status_code=410, detail=MENSAGEM_SESSAO_EXPIRADA)
    assert isinstance(desfecho, Reescrita)
    return ChatAskDemoResponse(
        resposta=desfecho.mensagem,
        faq_item_id=None,
        categoria=None,
        sem_resposta=True,
        score=None,
        perguntas_restantes=settings.demo_questions_per_session - sessao.perguntas_respondidas,
        sessao_encerrada=False,
        aviso_encerramento=None,
        contato=None,
        invalida=True,
    )


async def _perguntar_no_modo_demo(
    request: Request,
    body: ChatAskRequest,
    settings: Settings,
    service: LimitesDemoService,
    classificador: ClassificadorEntrada,
    entradas_invalidas: EntradasInvalidasService,
    chat_service: ChatService,
) -> ChatAskDemoResponse | JSONResponse:
    """Ordem de verificações do PRD §6: 403, 410, 429 (F03), classificação (F04), reserva da pergunta e busca."""
    ip_hash = _ip_hash(request, settings)
    if await service.verificar_bloqueio(ip_hash) is not None:
        return await _resposta_de_bloqueio(service)
    sessao = await service.carregar_sessao_ativa(body.sessao_id, ip_hash)
    if sessao is None:
        raise HTTPException(status_code=410, detail=MENSAGEM_SESSAO_EXPIRADA)
    if not await service.registrar_mensagem_no_minuto(ip_hash):
        raise HTTPException(status_code=429, detail=MENSAGEM_RAPIDO_DEMAIS)
    tipo = await classificador.classificar(body.pergunta, sessao)
    if tipo is not None:
        return await _responder_entrada_invalida(tipo, body, sessao, settings, service, entradas_invalidas)
    respondidas = await service.reservar_pergunta(sessao.id, normalize_text(body.pergunta))
    if respondidas is None:  # corrida com outra requisição da mesma sessão
        raise HTTPException(status_code=410, detail=MENSAGEM_SESSAO_EXPIRADA)
    try:
        resposta = await chat_service.ask(body.pergunta)
    except Exception:
        await service.devolver_pergunta(sessao.id)
        raise

    por_sessao = settings.demo_questions_per_session
    encerrada = respondidas >= por_sessao
    aviso: str | None = None
    contato: str | None = None
    if encerrada:
        if await service.ip_tem_sessao_disponivel(ip_hash):
            aviso = aviso_limite_sessao(por_sessao)
        else:
            aviso = aviso_limite_demo(settings.demo_contact_email)
            contato = settings.demo_contact_email
    return ChatAskDemoResponse(
        **resposta.model_dump(),
        perguntas_restantes=por_sessao - respondidas,
        sessao_encerrada=encerrada,
        aviso_encerramento=aviso,
        contato=contato,
    )


@router.post(
    "/ask",
    response_model=None,
    responses={200: {"model": ChatAskDemoResponse}, 403: {"model": ChatBlockedResponse}},
)
# No modo demonstração o limite de F03 (Postgres) substitui o do slowapi: com os dois, o 429 do slowapi passaria na
# frente do 403 e do 410 e quebraria a ordem do PRD, e o slowapi registra o IP em log (Regra 4).
@limiter.limit("10/minute", exempt_when=_modo_demo_ligado)
async def ask(
    request: Request,
    body: ChatAskRequest,
    chat_service: ChatService = Depends(get_chat_service),
    settings: Settings = Depends(get_settings),
    service: LimitesDemoService = Depends(get_limites_demo_service),
    classificador: ClassificadorEntrada = Depends(get_classificador_entrada),
    entradas_invalidas: EntradasInvalidasService = Depends(get_entradas_invalidas_service),
) -> ChatResponse | ChatAskDemoResponse | JSONResponse:
    if not settings.demo_mode:
        return await chat_service.ask(body.pergunta)
    return await _perguntar_no_modo_demo(
        request, body, settings, service, classificador, entradas_invalidas, chat_service
    )
