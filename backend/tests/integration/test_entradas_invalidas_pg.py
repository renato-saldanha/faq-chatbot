"""Entradas inválidas de F04 contra Postgres real (spec da F04, Seção 7).

O que o repositório em memória não prova: a trava da linha da sessão e a contagem atômica entre conexões
independentes (Regra 5), o vocabulário lido do banco a cada classificação, os CHECKs da tabela nova e a varredura de
todas as tabelas atrás do IP (Regra 4). Zona vermelha: Regras 4, 5, 6 e 7.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api._deps import get_answer_verifier, get_embedding_generator, get_openai_client
from app.api.chat import get_similarity_service
from app.config import get_settings
from app.db import get_db_session
from app.main import app
from app.repositories.faq_repository import FaqRepository
from app.repositories.tentativas_invalidas_repository import TentativasInvalidasRepository
from app.services.classificador_entrada import ClassificadorEntradasDemo, TipoEntradaInvalida
from app.services.clock import ControllableClock, get_clock
from app.services.limites_demo_service import SessaoChatInfo

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
IP_A = "203.0.113.7"
IP_B = "198.51.100.9"
HASH_A = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
HASH_B = "55270e048aacfcb69f2e70965853351ead0b1bcd0b30ed8090cbd01b9112b693"
M_ENTENDER = (
    'Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: "Como cancelo minha conta?"'
)
M_BLOQUEIO = (
    "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. "
    "Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com."
)
M_NAO_ENCONTREI = "Não encontrei uma resposta para sua pergunta. Tente reformular ou entre em contato com o suporte."


@dataclass
class Api:
    client: httpx.AsyncClient
    relogio: ControllableClock
    engine: AsyncEngine

    async def criar_sessao(self, ip: str = IP_A) -> httpx.Response:
        return await self.client.post("/api/chat/session", headers={"X-Forwarded-For": ip})

    async def perguntar(self, sessao_id: str | None, pergunta: str, ip: str = IP_A) -> httpx.Response:
        corpo: dict[str, object] = {"pergunta": pergunta}
        if sessao_id is not None:
            corpo["sessao_id"] = sessao_id
        return await self.client.post("/api/chat/ask", json=corpo, headers={"X-Forwarded-For": ip})

    async def consultar(self, sql: str, **parametros: object) -> list[tuple]:
        async with self.engine.connect() as conexao:
            return [tuple(linha) for linha in (await conexao.execute(text(sql), parametros)).all()]

    async def contar(self, tabela: str, onde: str = "true", **parametros: object) -> int:
        return (await self.consultar(f"SELECT count(*) FROM {tabela} WHERE {onde}", **parametros))[0][0]


def _limpar_caches() -> None:
    for funcao in (get_similarity_service, get_openai_client, get_embedding_generator, get_answer_verifier):
        funcao.cache_clear()


@pytest_asyncio.fixture
async def api(
    engine_de_teste: AsyncEngine, fabrica_de_sessoes: Callable[[], AsyncSession], ligar_modo_demo
) -> AsyncIterator[Api]:
    ligar_modo_demo(DEMO_INVALID_ATTEMPTS_LIMIT="3")
    _limpar_caches()
    relogio = ControllableClock(T0)

    async def sessao_de_teste() -> AsyncIterator[AsyncSession]:
        async with fabrica_de_sessoes() as sessao:
            yield sessao

    app.dependency_overrides[get_db_session] = sessao_de_teste
    app.dependency_overrides[get_clock] = lambda: relogio
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transporte, base_url="http://teste") as client:
        yield Api(client, relogio, engine_de_teste)
    _limpar_caches()


# --- API-BLOCK-05: a trava da sessão e a contagem atômica ------------------------------------------------------------


@pytest.mark.asyncio
async def test_tres_simultaneas_bloqueiam_uma_vez(api: Api) -> None:
    # Regra 5, repetido para a ordem de chegada ao banco variar
    for _ in range(5):
        await api.engine.dispose()
        async with api.engine.begin() as conexao:
            await conexao.execute(
                text("TRUNCATE tentativa_invalida, mensagem_ip, bloqueio_ip, sessao_chat, ciclo_sessao CASCADE")
            )
        sessao_id = (await api.criar_sessao()).json()["sessao_id"]
        api.relogio.set(T0 + timedelta(seconds=10))

        respostas = await asyncio.gather(*(api.perguntar(sessao_id, q) for q in ("😀😀😀", "???", "123456")))

        codigos = sorted(r.status_code for r in respostas)
        assert codigos == [200, 200, 403]
        bloqueada = next(r for r in respostas if r.status_code == 403)
        assert bloqueada.json()["mensagem"] == M_BLOQUEIO
        assert all(r.json()["invalida"] is True for r in respostas if r.status_code == 200)
        assert await api.contar("tentativa_invalida", "sessao_id = :s", s=uuid.UUID(sessao_id)) == 3
        assert await api.consultar("SELECT motivo FROM bloqueio_ip") == [("entradas_invalidas",)]


@pytest.mark.asyncio
async def test_a_trava_da_sessao_serializa_duas_tentativas_de_conexoes_diferentes(
    api: Api, fabrica_de_sessoes: Callable[[], AsyncSession]
) -> None:
    # duas conexões gravam ao mesmo tempo: a segunda espera a primeira, e as contagens devolvidas são 1 e 2
    sessao_id = uuid.UUID((await api.criar_sessao()).json()["sessao_id"])

    async def registrar(texto: str) -> int:
        async with fabrica_de_sessoes() as db:
            repo = TentativasInvalidasRepository(db)
            total = await repo.registrar(sessao_id, HASH_A, "vazia", texto, T0)
            await asyncio.sleep(0.05)  # segura a trava da linha com a transação aberta
            await repo.commit()
            return total

    totais = await asyncio.gather(registrar("a1"), registrar("a2"), registrar("a3"))

    assert sorted(totais) == [1, 2, 3]


@pytest.mark.asyncio
async def test_a_contagem_e_por_sessao_e_nao_por_ip(api: Api, fabrica_de_sessoes: Callable[[], AsyncSession]) -> None:
    s1 = uuid.UUID((await api.criar_sessao()).json()["sessao_id"])
    s2 = uuid.UUID((await api.criar_sessao()).json()["sessao_id"])

    async def registrar(sessao_id: uuid.UUID) -> int:
        async with fabrica_de_sessoes() as db:
            repo = TentativasInvalidasRepository(db)
            total = await repo.registrar(sessao_id, HASH_A, "vazia", "", T0)
            await repo.commit()
            return total

    assert [await registrar(s1), await registrar(s1), await registrar(s2), await registrar(s1)] == [1, 2, 1, 3]


# --- API-ORDER-01, API-ORDER-03 --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_entrada_vazia_nao_chega_a_openai_mas_uma_pergunta_valida_chega(
    api: Api, ligar_modo_demo, stub_factory
) -> None:
    stub = stub_factory()
    ligar_modo_demo(
        DEMO_INVALID_ATTEMPTS_LIMIT="3",
        SIMILARITY_BACKEND="embedding",
        OPENAI_API_KEY="sk-test-stub",
        OPENAI_BASE_URL=stub.base_url,
    )
    _limpar_caches()
    try:
        sessao_id = (await api.criar_sessao()).json()["sessao_id"]

        resposta = await api.perguntar(sessao_id, "😀😀😀")

        assert resposta.status_code == 200 and resposta.json()["invalida"] is True
        assert stub.requests() == [] and stub.confirmations() == []
        assert await api.contar("interacao") == 0
        assert await api.consultar("SELECT tipo FROM tentativa_invalida") == [("vazia",)]

        # controle: o mesmo dublê registra a pergunta válida, então o log vazio acima prova que a busca não rodou
        api.relogio.advance(timedelta(seconds=10))
        valida = await api.perguntar(sessao_id, "Como cancelo minha conta?")
        assert valida.status_code == 200 and valida.json()["invalida"] is False
        assert len(stub.requests()) >= 1
    finally:
        async with api.engine.begin() as conexao:
            await conexao.execute(text("UPDATE faq_item SET embedding = NULL"))
            await conexao.execute(text("UPDATE faq_parafrase SET embedding = NULL"))
        _limpar_caches()


@pytest.mark.asyncio
async def test_fora_do_modo_demo_nada_muda(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    get_settings.cache_clear()
    _limpar_caches()
    antes = await api.contar("interacao")

    resposta = await api.client.post("/api/chat/ask", json={"pergunta": "😀😀😀"})

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert (corpo["sem_resposta"], corpo["resposta"]) == (True, M_NAO_ENCONTREI)
    assert "invalida" not in corpo
    assert await api.contar("interacao") == antes + 1
    assert await api.contar("interacao", "sem_resposta AND pergunta_usuario = :p", p="😀😀😀") >= 1
    assert await api.contar("tentativa_invalida") == 0


# --- Regra 4 ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tentativa_grava_so_o_hash(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        sessao_id = (await api.criar_sessao()).json()["sessao_id"]
        api.relogio.set(T0 + timedelta(seconds=10))

        resposta = await api.perguntar(sessao_id, "asudhasudhas")

    assert resposta.status_code == 200
    assert await api.consultar("SELECT sessao_id::text, ip_hash, tipo, criada_em FROM tentativa_invalida") == [
        (sessao_id, HASH_A, "sem_sentido", T0 + timedelta(seconds=10))
    ]
    assert await api.consultar("SELECT ultima_mensagem_normalizada FROM sessao_chat") == [("asudhasudhas",)]
    tabelas = [linha[0] for linha in await api.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    assert "tentativa_invalida" in tabelas
    for tabela in tabelas:
        linhas = await api.consultar(f'SELECT t::text FROM "{tabela}" t')
        assert not any(IP_A in linha[0] for linha in linhas), tabela
    assert IP_A not in caplog.text


@pytest.mark.asyncio
async def test_o_banco_recusa_hash_que_nao_e_hexadecimal_e_tipo_desconhecido(api: Api) -> None:
    sessao_id = uuid.UUID((await api.criar_sessao()).json()["sessao_id"])

    for ip_hash, tipo in ((IP_A, "vazia"), ("0" * 63, "vazia"), (HASH_A.upper(), "vazia"), (HASH_A, "outro")):
        with pytest.raises(DBAPIError):
            async with api.engine.begin() as conexao:
                await conexao.execute(
                    text(
                        "INSERT INTO tentativa_invalida (sessao_id, ip_hash, tipo, criada_em) "
                        "VALUES (:s, :h, :t, now())"
                    ),
                    {"s": sessao_id, "h": ip_hash, "t": tipo},
                )
    assert await api.contar("tentativa_invalida") == 0


@pytest.mark.asyncio
async def test_a_sessao_da_tentativa_precisa_existir(api: Api, fabrica_de_sessoes: Callable[[], AsyncSession]) -> None:
    async with fabrica_de_sessoes() as db:
        repo = TentativasInvalidasRepository(db)

        with pytest.raises(DBAPIError):
            await repo.registrar(uuid.uuid4(), HASH_A, "vazia", "", T0)
        await repo.rollback()

    assert await api.contar("tentativa_invalida") == 0


@pytest.mark.asyncio
async def test_a_falha_no_meio_desfaz_a_tentativa_e_a_ultima_mensagem(
    api: Api, fabrica_de_sessoes: Callable[[], AsyncSession]
) -> None:
    sessao_id = uuid.UUID((await api.criar_sessao()).json()["sessao_id"])
    async with fabrica_de_sessoes() as db:
        repo = TentativasInvalidasRepository(db)
        await repo.registrar(sessao_id, HASH_A, "vazia", "texto novo", T0)

        await repo.rollback()

    assert await api.contar("tentativa_invalida") == 0
    assert await api.consultar("SELECT ultima_mensagem_normalizada FROM sessao_chat") == [(None,)]


@pytest.mark.asyncio
async def test_listar_por_sessao_so_traz_as_da_sessao(api: Api) -> None:
    s1 = (await api.criar_sessao()).json()["sessao_id"]
    s2 = (await api.criar_sessao()).json()["sessao_id"]
    await api.perguntar(s1, "😀😀😀")
    api.relogio.advance(timedelta(seconds=10))
    await api.perguntar(s2, "asudhasudhas")
    api.relogio.advance(timedelta(seconds=10))
    await api.perguntar(s1, "asudhasudhas")

    assert await api.consultar(
        "SELECT tipo FROM tentativa_invalida WHERE sessao_id = :s ORDER BY id", s=uuid.UUID(s1)
    ) == [("vazia",), ("sem_sentido",)]
    assert await api.contar("tentativa_invalida", "sessao_id = :s", s=uuid.UUID(s2)) == 1


# --- vocabulário da base ----------------------------------------------------------------------------------------------


def _sessao_de_teste(ultima: str | None = None) -> SessaoChatInfo:
    return SessaoChatInfo(
        id=uuid.uuid4(), ip_hash=HASH_B, perguntas_respondidas=0, ultima_mensagem_normalizada=ultima, encerrada=False
    )


async def _classificar_na_transacao(
    engine: AsyncEngine, preparar: str, texto: str, **parametros: object
) -> TipoEntradaInvalida | None:
    """Classifica com a base como `preparar` a deixa, dentro de uma transação desfeita no fim (o seed fica intacto)."""
    async with engine.connect() as conexao:
        transacao = await conexao.begin()
        try:
            db = AsyncSession(bind=conexao, expire_on_commit=False)
            for comando in filter(None, (c.strip() for c in preparar.split(";"))):
                await db.execute(text(comando), parametros)
            classificador = ClassificadorEntradasDemo(FaqRepository(db))
            return await classificador.classificar(texto, _sessao_de_teste())
        finally:
            await transacao.rollback()


INSERIR_ITEM_ZABUMBAS = (
    "INSERT INTO faq_item (categoria_id, pergunta, resposta, ativo) "
    "SELECT min(id), 'Vocês alugam zabumbas?', 'Sim, alugamos zabumbas para eventos.', :ativo FROM categoria"
)


@pytest.mark.asyncio
@pytest.mark.parametrize(("ativo", "esperado"), [(True, None), (False, TipoEntradaInvalida.SEM_SENTIDO)])
async def test_vocabulario_acompanha_itens_ativos(api: Api, ativo: bool, esperado: TipoEntradaInvalida | None) -> None:
    resultado = await _classificar_na_transacao(api.engine, INSERIR_ITEM_ZABUMBAS, "zabumbas", ativo=ativo)

    assert resultado == esperado


@pytest.mark.asyncio
async def test_vocabulario_sem_o_item_da_base_zabumbas_e_sem_sentido(api: Api) -> None:
    assert await _classificar_na_transacao(api.engine, "SELECT 1", "zabumbas") == TipoEntradaInvalida.SEM_SENTIDO


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Como cancelo minha conta?", None),
        ("Qual o horário de atendimento?", None),
        ("asudhasudhas", TipoEntradaInvalida.SEM_SENTIDO),
        ("😀😀😀", TipoEntradaInvalida.VAZIA),
    ],
)
async def test_base_vazia_usa_a_lista_comum(api: Api, texto: str, esperado: TipoEntradaInvalida | None) -> None:
    apagar = "DELETE FROM interacao; DELETE FROM faq_parafrase; DELETE FROM faq_item"

    assert await _classificar_na_transacao(api.engine, apagar, texto) == esperado


@pytest.mark.asyncio
async def test_o_vocabulario_do_item_alterado_vale_na_proxima_classificacao(api: Api) -> None:
    # o admin edita um item pelo painel: a próxima classificação já enxerga a palavra nova
    atualizar = "UPDATE faq_item SET resposta = 'Aceitamos zabumbas.' WHERE pergunta = 'Como cancelo minha conta?'"

    assert await _classificar_na_transacao(api.engine, atualizar, "zabumbas") is None
