from functools import lru_cache

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._deps import get_embedding_generator, get_faq_repository
from app.config import get_settings
from app.db import get_db_session
from app.rate_limit import limiter
from app.repositories.faq_repository import FaqRepository
from app.repositories.interacao_repository import InteracaoRepository
from app.services.chat_service import ChatResponse, ChatService
from app.services.similarity_service import (
    EmbeddingSimilarityService,
    FallbackSimilarityService,
    FuzzySimilarityService,
    HybridSimilarityService,
    SimilarityService,
)

router = APIRouter(prefix="/api/chat", tags=["chat"])


@lru_cache
def get_similarity_service() -> SimilarityService:
    """Instância única por processo — o backend não guarda estado de request (repository é injetado por chamada).

    O fuzzy puro usa SIMILARITY_THRESHOLD; o fuzzy que atua como fallback de embedding/hybrid usa
    FALLBACK_SIMILARITY_THRESHOLD. Com a chave da OpenAI vazia, o fallback atende tudo e nenhum cliente é criado.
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
        if backend == "embedding":
            return FallbackSimilarityService(embedding, fallback)
        hybrid = HybridSimilarityService(FuzzySimilarityService(threshold=settings.similarity_threshold), embedding)
        return FallbackSimilarityService(hybrid, fallback)
    raise ValueError(f"SIMILARITY_BACKEND inválido: {backend!r}")


class ChatAskRequest(BaseModel):
    pergunta: str = Field(max_length=1000)

    @field_validator("pergunta")
    @classmethod
    def pergunta_nao_pode_ser_vazia(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("pergunta não pode ser vazia")
        return v


def get_interacao_repository(session: AsyncSession = Depends(get_db_session)) -> InteracaoRepository:
    return InteracaoRepository(session)


def get_chat_service(
    faq_repository: FaqRepository = Depends(get_faq_repository),
    interacao_repository: InteracaoRepository = Depends(get_interacao_repository),
) -> ChatService:
    similarity_service = get_similarity_service()
    return ChatService(similarity_service, interacao_repository, faq_repository)


@router.post("/ask", response_model=ChatResponse)
@limiter.limit("10/minute")
async def ask(
    request: Request, body: ChatAskRequest, chat_service: ChatService = Depends(get_chat_service)
) -> ChatResponse:
    return await chat_service.ask(body.pergunta)
