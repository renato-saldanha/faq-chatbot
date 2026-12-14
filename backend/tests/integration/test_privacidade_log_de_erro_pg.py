"""F04 C1, zona vermelha, Regra 4: o hash do IP não chega ao log pelo erro do Postgres (spec D-13, API-FAIL-01).

O servidor inclui a linha recusada na mensagem do erro (`DETAIL: Failing row contains (...)`), e `hide_parameters` do
SQLAlchemy não esconde isso. A falha vem do próprio banco: `CHECK (false) NOT VALID` recusa toda linha nova ou
alterada da tabela. O teste cobre a classe, e não só os dois pontos de log da F04: cada tabela que guarda o hash, nos
caminhos de código que a gravam (criar sessão, reservar pergunta, registrar mensagem, tentativa inválida, bloqueio),
passando por todos os pontos de log de erro com pilha, inclusive o handler global da aplicação.
"""

import logging
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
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
from app.db import get_db_session
from app.logging_privacy import install_ip_hash_redaction
from app.main import app
from app.repositories.tentativas_invalidas_repository import TentativasInvalidasRepository
from app.services.clock import ControllableClock, get_clock

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
IP = "203.0.113.7"
HASH = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"  # HMAC-SHA256 do IP com o segredo de teste
INVALIDA = "asudhasudhas"
VALIDA = "Como cancelo minha conta?"
CHECK_QUE_RECUSA_TUDO = "ALTER TABLE {tabela} ADD CONSTRAINT ck_probe_log CHECK (false) NOT VALID"


@dataclass
class Api:
    client: httpx.AsyncClient
    relogio: ControllableClock
    engine: AsyncEngine

    async def criar_sessao(self) -> httpx.Response:
        return await self.client.post("/api/chat/session", headers={"X-Forwarded-For": IP})

    async def perguntar(self, sessao_id: str, pergunta: str) -> httpx.Response:
        return await self.client.post(
            "/api/chat/ask", json={"pergunta": pergunta, "sessao_id": sessao_id}, headers={"X-Forwarded-For": IP}
        )

    async def recusar_toda_linha_de(self, tabela: str) -> None:
        async with self.engine.begin() as conexao:
            await conexao.execute(text(CHECK_QUE_RECUSA_TUDO.format(tabela=tabela)))


def _limpar_caches() -> None:
    for funcao in (get_similarity_service, get_openai_client, get_embedding_generator, get_answer_verifier):
        funcao.cache_clear()


@pytest.fixture
def guarda_do_hash_ligada() -> Iterator[None]:
    """Liga a guarda como o `app.main` faz com `DEMO_MODE=1` (a ligação é conferida em test_main_logging_hash.py)."""
    fabrica = logging.getLogRecordFactory()
    logging.setLogRecordFactory(logging.LogRecord)
    install_ip_hash_redaction()
    yield
    logging.setLogRecordFactory(fabrica)


@pytest_asyncio.fixture
async def api(
    engine_de_teste: AsyncEngine,
    fabrica_de_sessoes: Callable[[], AsyncSession],
    ligar_modo_demo,
    guarda_do_hash_ligada: None,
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
    try:
        async with httpx.AsyncClient(transport=transporte, base_url="http://teste") as client:
            yield Api(client, relogio, engine_de_teste)
    finally:
        # o ALTER TABLE do teste some com o schema recriado na próxima sessão de testes, mas a tabela esvaziada
        # pelo `TRUNCATE` das fixtures seguintes continuaria recusando linhas dentro desta
        async with engine_de_teste.begin() as conexao:
            for tabela in ("sessao_chat", "ciclo_sessao", "mensagem_ip", "bloqueio_ip", "tentativa_invalida"):
                await conexao.execute(text(f"ALTER TABLE {tabela} DROP CONSTRAINT IF EXISTS ck_probe_log"))
        _limpar_caches()


async def _sessao_com_duas_invalidas(api: Api) -> str:
    sessao_id = (await api.criar_sessao()).json()["sessao_id"]
    for sufixo in ("", "x"):
        api.relogio.advance(timedelta(seconds=10))
        assert (await api.perguntar(sessao_id, INVALIDA + sufixo)).status_code == 200
    api.relogio.advance(timedelta(seconds=10))
    return sessao_id


async def _sessao_nova(api: Api) -> str:
    sessao_id = (await api.criar_sessao()).json()["sessao_id"]
    api.relogio.advance(timedelta(seconds=10))
    return sessao_id


# (tabela recusada, caminho, status esperado, o que o caminho faz)
CASOS = [
    pytest.param("sessao_chat", "abrir_sessao", 503, id="sessao_chat-ao-abrir-a-sessao"),
    pytest.param("ciclo_sessao", "abrir_sessao", 503, id="ciclo_sessao-ao-abrir-a-sessao"),
    pytest.param("mensagem_ip", "pergunta_valida", 500, id="mensagem_ip-ao-registrar-a-mensagem"),
    pytest.param("sessao_chat", "pergunta_valida", 500, id="sessao_chat-ao-reservar-a-pergunta"),
    pytest.param("tentativa_invalida", "primeira_invalida", 200, id="tentativa_invalida-ao-registrar"),
    pytest.param("sessao_chat", "primeira_invalida", 200, id="sessao_chat-ao-gravar-a-ultima-mensagem"),
    pytest.param("bloqueio_ip", "terceira_invalida", 410, id="bloqueio_ip-ao-bloquear"),
]


@pytest.mark.asyncio
async def test_controle_o_erro_do_postgres_traz_o_hash_na_mensagem(api: Api, fabrica_de_sessoes) -> None:
    # sem este controle o teste de classe poderia passar porque o erro nunca levou o hash
    sessao_id = uuid.UUID(await _sessao_nova(api))
    await api.recusar_toda_linha_de("tentativa_invalida")
    async with fabrica_de_sessoes() as db:
        with pytest.raises(DBAPIError) as erro:
            await TentativasInvalidasRepository(db).registrar(sessao_id, HASH, "vazia", "", T0)
        await db.rollback()

    assert HASH in str(erro.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(("tabela", "caminho", "status_esperado"), CASOS)
async def test_o_log_de_erro_nao_leva_o_hash_do_ip_em_nenhum_ponto(
    api: Api, caplog: pytest.LogCaptureFixture, tabela: str, caminho: str, status_esperado: int
) -> None:
    with caplog.at_level(logging.DEBUG):
        if caminho == "abrir_sessao":
            await api.recusar_toda_linha_de(tabela)
            resposta = await api.criar_sessao()
        else:
            sessao_id = await (_sessao_com_duas_invalidas(api) if caminho == "terceira_invalida" else _sessao_nova(api))
            await api.recusar_toda_linha_de(tabela)
            pergunta = VALIDA if caminho == "pergunta_valida" else INVALIDA + "yy"
            resposta = await api.perguntar(sessao_id, pergunta)

    assert resposta.status_code == status_esperado
    assert "Traceback (most recent call last)" in caplog.text  # o erro foi registrado com a pilha
    assert HASH not in caplog.text
    assert HASH.upper() not in caplog.text
    assert IP not in caplog.text
