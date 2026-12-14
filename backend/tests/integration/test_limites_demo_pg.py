"""Fluxos de F03 de ponta a ponta no backend, contra Postgres real e o relógio controlável (contrato HTTP API).

O que mocks não provam (spec da F03, Assumption 18): atomicidade entre conexões, o CHECK do banco, a varredura de todas
as tabelas atrás do IP e o log durante o fluxo.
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
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.chat import get_similarity_service
from app.config import get_settings
from app.db import get_db_session
from app.main import app
from app.repositories.limites_demo_repository import LimitesDemoRepository
from app.services.clock import ControllableClock, get_clock
from app.services.limites_demo_service import BloqueioInfo, LimitesDemoService, SessaoChatInfo

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
IP_A = "203.0.113.7"
IP_B = "198.51.100.9"
HASH_A = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
HASH_B = "55270e048aacfcb69f2e70965853351ead0b1bcd0b30ed8090cbd01b9112b693"
DIAS_7 = timedelta(days=7)
RESPOSTA_SENHA = "Clique em 'Esqueci minha senha' na tela de login e siga as instruções enviadas por e-mail."
Q = [
    "Como recupero minha senha?",
    "Quais formas de pagamento são aceitas?",
    "Como falo com um atendente humano?",
    "Qual o prazo de entrega?",
    "Como cancelo minha conta?",
    "Como rastreio meu pedido?",
    "Posso parcelar minha compra?",
    "Como reporto um bug?",
    "Qual o horário de atendimento?",
    "Existe suporte por telefone?",
    "Como solicito reembolso?",
]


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


@pytest_asyncio.fixture
async def api(
    engine_de_teste: AsyncEngine, fabrica_de_sessoes: Callable[[], AsyncSession], ligar_modo_demo
) -> AsyncIterator[Api]:
    ligar_modo_demo()
    get_similarity_service.cache_clear()
    relogio = ControllableClock(T0)

    async def sessao_de_teste() -> AsyncIterator[AsyncSession]:
        async with fabrica_de_sessoes() as sessao:
            yield sessao

    app.dependency_overrides[get_db_session] = sessao_de_teste
    app.dependency_overrides[get_clock] = lambda: relogio
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transporte, base_url="http://teste") as client:
        yield Api(client, relogio, engine_de_teste)
    get_similarity_service.cache_clear()


@pytest.mark.asyncio
async def test_primeira_sessao_grava_so_o_hash(api: Api) -> None:
    resposta = await api.criar_sessao()

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert set(corpo) == {"sessao_id", "perguntas_restantes"} and corpo["perguntas_restantes"] == 10
    assert uuid.UUID(corpo["sessao_id"]).version == 4
    assert await api.consultar("SELECT id::text, ip_hash FROM sessao_chat") == [(corpo["sessao_id"], HASH_A)]
    assert await api.consultar("SELECT ip_hash, inicio, fim, sessoes_criadas FROM ciclo_sessao") == [
        (HASH_A, T0, T0 + DIAS_7, 1)
    ]


@pytest.mark.asyncio
async def test_tres_criacoes_simultaneas_resultam_em_2_sessoes_e_1_bloqueio(api: Api) -> None:
    # Regra 5, repetido para pegar a ordem de chegada ao banco variar
    for _ in range(5):
        await api.engine.dispose()
        async with api.engine.begin() as conexao:
            await conexao.execute(text("TRUNCATE mensagem_ip, bloqueio_ip, sessao_chat, ciclo_sessao CASCADE"))

        respostas = await asyncio.gather(*(api.criar_sessao() for _ in range(3)))

        codigos = sorted(r.status_code for r in respostas)
        assert codigos == [201, 201, 403]
        assert await api.contar("sessao_chat", "ip_hash = :h", h=HASH_A) == 2
        assert await api.consultar("SELECT motivo FROM bloqueio_ip WHERE ip_hash = :h", h=HASH_A) == [
            ("sessoes_esgotadas",)
        ]


@pytest.mark.asyncio
async def test_criacoes_simultaneas_de_ips_diferentes_nao_se_esperam_nem_se_misturam(api: Api) -> None:
    respostas = await asyncio.gather(
        *(api.criar_sessao(ip) for ip in (IP_A, IP_B, IP_A, IP_B)),
    )

    assert [r.status_code for r in respostas] == [201, 201, 201, 201]
    assert await api.contar("sessao_chat", "ip_hash = :h", h=HASH_A) == 2
    assert await api.contar("sessao_chat", "ip_hash = :h", h=HASH_B) == 2
    assert await api.contar("bloqueio_ip") == 0


@pytest.mark.asyncio
async def test_quatro_perguntas_simultaneas_a_contagem_bate_com_as_respostas_200(api: Api) -> None:
    sessao_id = (await api.criar_sessao()).json()["sessao_id"]
    api.relogio.advance(timedelta(seconds=1))

    respostas = await asyncio.gather(*(api.perguntar(sessao_id, q) for q in Q[:4]))

    aceitas = [r for r in respostas if r.status_code == 200]
    recusadas = [r for r in respostas if r.status_code != 200]
    assert len(aceitas) == 3
    assert all(r.status_code == 429 for r in recusadas)
    assert (await api.consultar("SELECT perguntas_respondidas FROM sessao_chat")) == [(len(aceitas),)]
    assert await api.contar("mensagem_ip", "ip_hash = :h", h=HASH_A) == 3
    assert sorted(r.json()["perguntas_restantes"] for r in aceitas) == [7, 8, 9]


@pytest.mark.asyncio
async def test_perguntas_da_mesma_sessao_alem_do_limite_nunca_passam_de_10(api: Api) -> None:
    # corrida pela reserva: 3 perguntas por minuto, 10 por sessão. Rodadas de 3 com o relógio andando. As rodadas
    # seguidas não repetem texto (F04: o texto igual ao da mensagem anterior viraria entrada inválida, sem reserva).
    sessao_id = (await api.criar_sessao()).json()["sessao_id"]
    aceitas = 0
    for rodada in range(6):
        api.relogio.advance(timedelta(seconds=61))
        respostas = await asyncio.gather(*(api.perguntar(sessao_id, Q[(3 * rodada + i) % len(Q)]) for i in range(3)))
        aceitas += sum(r.status_code == 200 for r in respostas)
        assert {r.status_code for r in respostas} <= {200, 410}
    assert aceitas == 10
    assert (await api.consultar("SELECT perguntas_respondidas, encerrada_em IS NOT NULL FROM sessao_chat")) == [
        (10, True)
    ]


@pytest.mark.asyncio
async def test_perguntas_por_sessao_ate_o_encerramento_com_relogio_andando(api: Api) -> None:
    sessao_id = (await api.criar_sessao()).json()["sessao_id"]
    corpos = []
    for pergunta in Q[:10]:
        api.relogio.advance(timedelta(seconds=21))
        resposta = await api.perguntar(sessao_id, pergunta)
        assert resposta.status_code == 200
        corpos.append(resposta.json())

    assert [c["perguntas_restantes"] for c in corpos] == [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
    assert corpos[0]["resposta"] == RESPOSTA_SENHA
    assert corpos[-1]["sessao_encerrada"] is True
    assert corpos[-1]["aviso_encerramento"] == (
        "Você chegou ao limite de 10 perguntas desta conversa. Recarregue a página para começar uma nova."
    )
    api.relogio.advance(timedelta(seconds=21))
    onze = await api.perguntar(sessao_id, Q[10])
    assert (onze.status_code, onze.json()) == (
        410,
        {"detail": "Sua conversa expirou. Recarregue a página para começar uma nova."},
    )


@pytest.mark.asyncio
async def test_decima_pergunta_na_ultima_sessao_traz_o_aviso_da_demo(api: Api) -> None:
    await api.criar_sessao()
    ultima = (await api.criar_sessao()).json()["sessao_id"]
    for pergunta in Q[:9]:
        api.relogio.advance(timedelta(seconds=21))
        assert (await api.perguntar(ultima, pergunta)).status_code == 200
    api.relogio.advance(timedelta(seconds=21))

    corpo = (await api.perguntar(ultima, Q[9])).json()

    assert corpo["aviso_encerramento"].startswith("Você chegou ao limite de perguntas desta demonstração.")
    assert corpo["contato"] == "ranalisesaldanha@gmail.com"


@pytest.mark.asyncio
async def test_nao_encontrei_tambem_consome_e_o_texto_normalizado_fica_na_sessao(api: Api) -> None:
    sessao_id = (await api.criar_sessao()).json()["sessao_id"]
    api.relogio.advance(timedelta(seconds=21))

    corpo = (await api.perguntar(sessao_id, "Qual a velocidade de rotação de Júpiter?")).json()

    assert (corpo["sem_resposta"], corpo["perguntas_restantes"]) == (True, 9)
    assert await api.consultar("SELECT perguntas_respondidas, ultima_mensagem_normalizada FROM sessao_chat") == [
        (1, "qual a velocidade de rotacao de jupiter")
    ]


@pytest.mark.asyncio
async def test_janela_por_minuto_soma_as_sessoes_do_ip(api: Api) -> None:
    sa = (await api.criar_sessao()).json()["sessao_id"]
    sb = (await api.criar_sessao()).json()["sessao_id"]
    for segundo, sessao, pergunta in ((1, sa, Q[0]), (2, sa, Q[1]), (3, sb, Q[2])):
        api.relogio.set(T0 + timedelta(seconds=segundo))
        assert (await api.perguntar(sessao, pergunta)).status_code == 200
    api.relogio.set(T0 + timedelta(seconds=4))

    recusada = await api.perguntar(sb, Q[3])

    assert recusada.status_code == 429
    assert await api.consultar("SELECT perguntas_respondidas FROM sessao_chat WHERE id = :i", i=uuid.UUID(sb)) == [(1,)]
    assert await api.contar("mensagem_ip") == 3  # a recusada não entra na janela


@pytest.mark.asyncio
async def test_bloqueio_de_7_dias_abre_ciclo_novo_com_duas_sessoes(api: Api) -> None:
    await api.criar_sessao()
    await api.criar_sessao()
    api.relogio.set(T0 + timedelta(minutes=1))
    assert (await api.criar_sessao()).status_code == 403
    fim = (await api.consultar("SELECT fim FROM bloqueio_ip"))[0][0]
    assert fim == T0 + timedelta(minutes=1) + DIAS_7

    api.relogio.set(T0 + timedelta(days=3))
    assert (await api.criar_sessao()).status_code == 403
    assert (await api.consultar("SELECT fim FROM bloqueio_ip")) == [(fim,)]  # não estendeu

    api.relogio.set(fim - timedelta(seconds=1))
    assert (await api.criar_sessao()).status_code == 403
    api.relogio.set(fim)
    assert (await api.criar_sessao()).status_code == 201
    api.relogio.advance(timedelta(minutes=5))
    assert (await api.criar_sessao()).status_code == 201

    assert await api.contar("bloqueio_ip") == 1
    assert await api.consultar("SELECT inicio, sessoes_criadas FROM ciclo_sessao ORDER BY id") == [
        (T0, 2),
        (fim, 2),
    ]


@pytest.mark.asyncio
async def test_ciclo_sem_bloqueio_termina_exatamente_em_7_dias(api: Api) -> None:
    await api.criar_sessao()
    await api.criar_sessao()
    api.relogio.set(T0 + DIAS_7)

    resposta = await api.criar_sessao()

    assert resposta.status_code == 201
    assert await api.contar("bloqueio_ip") == 0
    assert await api.consultar("SELECT inicio, sessoes_criadas FROM ciclo_sessao ORDER BY id") == [
        (T0, 2),
        (T0 + DIAS_7, 1),
    ]


@pytest.mark.asyncio
async def test_um_segundo_antes_do_fim_do_ciclo_a_terceira_sessao_bloqueia(api: Api) -> None:
    await api.criar_sessao()
    await api.criar_sessao()
    api.relogio.set(T0 + DIAS_7 - timedelta(seconds=1))

    assert (await api.criar_sessao()).status_code == 403
    assert await api.consultar("SELECT motivo FROM bloqueio_ip") == [("sessoes_esgotadas",)]


@pytest.mark.asyncio
async def test_bloqueio_de_um_ip_nao_afeta_outro(api: Api) -> None:
    await api.criar_sessao()
    await api.criar_sessao()
    api.relogio.set(T0 + timedelta(minutes=1))
    await api.criar_sessao()
    api.relogio.set(T0 + timedelta(minutes=2))

    resposta = await api.criar_sessao(IP_B)

    assert resposta.status_code == 201
    assert (await api.consultar("SELECT ip_hash FROM sessao_chat ORDER BY criada_em, id"))[-1] == (HASH_B,)
    assert await api.contar("bloqueio_ip", "ip_hash = :h", h=HASH_B) == 0


@pytest.mark.asyncio
async def test_ordem_das_verificacoes_com_banco_real(api: Api) -> None:
    primeira = (await api.criar_sessao()).json()["sessao_id"]
    await api.criar_sessao()
    await api.criar_sessao()  # 3ª: bloqueia
    api.relogio.advance(timedelta(seconds=21))

    com_sessao = await api.perguntar(primeira, Q[0])
    sem_sessao = await api.perguntar(None, Q[0])

    for resposta in (com_sessao, sem_sessao):
        assert resposta.status_code == 403
        assert resposta.json()["bloqueado"] is True
    assert await api.consultar(
        "SELECT perguntas_respondidas FROM sessao_chat WHERE id = :i", i=uuid.UUID(primeira)
    ) == [(0,)]


@pytest.mark.asyncio
async def test_sessao_de_outro_ip_inexistente_ou_ausente_410(api: Api) -> None:
    sessao_id = (await api.criar_sessao(IP_A)).json()["sessao_id"]
    api.relogio.advance(timedelta(seconds=21))

    for sessao, ip in ((sessao_id, IP_B), ("3f2b8c1e-9d4a-4e7b-8a6c-1b2d3e4f5a60", IP_A), (None, IP_A)):
        resposta = await api.perguntar(sessao, Q[0], ip)
        assert resposta.status_code == 410, (sessao, ip)
    assert await api.consultar("SELECT perguntas_respondidas FROM sessao_chat") == [(0,)]
    assert await api.contar("mensagem_ip") == 0


@pytest.mark.asyncio
async def test_sessao_id_malformado_422_sem_tocar_no_banco(api: Api) -> None:
    await api.criar_sessao()
    resposta = await api.client.post(
        "/api/chat/ask",
        json={"pergunta": Q[0], "sessao_id": "nao-e-um-uuid"},
        headers={"X-Forwarded-For": IP_A},
    )

    assert resposta.status_code == 422
    assert [d["loc"] for d in resposta.json()["detail"]] == [["body", "sessao_id"]]
    assert await api.contar("mensagem_ip") == 0


@pytest.mark.asyncio
async def test_banco_inacessivel_503_e_a_tentativa_nao_conta(api: Api, caplog: pytest.LogCaptureFixture) -> None:
    await api.criar_sessao()
    sessao_quebrada = create_async_engine(
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/inexistente", poolclass=NullPool, hide_parameters=True
    )

    async def sessao_sem_banco() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(sessao_quebrada) as sessao:
            yield sessao

    original = app.dependency_overrides[get_db_session]
    app.dependency_overrides[get_db_session] = sessao_sem_banco
    with caplog.at_level(logging.DEBUG):
        resposta = await api.criar_sessao()
    app.dependency_overrides[get_db_session] = original
    await sessao_quebrada.dispose()

    assert resposta.status_code == 503
    assert resposta.json() == {"detail": "O chat está indisponível no momento. Tente novamente em alguns minutos."}
    assert IP_A not in caplog.text and HASH_A not in caplog.text
    voltou = await api.criar_sessao()
    assert voltou.status_code == 201
    assert await api.consultar("SELECT sessoes_criadas FROM ciclo_sessao") == [(2,)]
    assert await api.contar("bloqueio_ip") == 0


@pytest.mark.asyncio
async def test_nenhuma_coluna_de_nenhuma_tabela_contem_o_ip_e_o_log_tambem_nao(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    # Regra 4 / E2E-PRIVACY-01 no nível do backend: fluxo completo, varredura de TODAS as tabelas do schema e do log
    with caplog.at_level(logging.DEBUG):
        s1 = (await api.criar_sessao()).json()["sessao_id"]
        for segundo, pergunta in enumerate(Q[:6], start=1):
            api.relogio.set(T0 + timedelta(seconds=segundo))
            await api.perguntar(s1, pergunta)  # as 3 primeiras 200, as demais 429
        assert (await api.criar_sessao()).status_code == 201
        assert (await api.criar_sessao()).status_code == 403
        await api.criar_sessao(IP_B)

    tabelas = [linha[0] for linha in await api.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    assert {"sessao_chat", "ciclo_sessao", "bloqueio_ip", "mensagem_ip", "interacao"} <= set(tabelas)
    for tabela in tabelas:
        linhas = await api.consultar(f'SELECT t::text FROM "{tabela}" t')
        assert not any(IP_A in linha[0] or IP_B in linha[0] for linha in linhas), tabela
    for tabela in ("sessao_chat", "ciclo_sessao", "bloqueio_ip", "mensagem_ip"):
        hashes = {linha[0] for linha in await api.consultar(f"SELECT DISTINCT ip_hash FROM {tabela}")}
        assert hashes <= {HASH_A, HASH_B}, tabela
    assert IP_A not in caplog.text and IP_B not in caplog.text


@pytest.mark.asyncio
async def test_operacao_de_bloqueio_encerra_sessao_e_barra_a_criacao(
    api: Api, fabrica_de_sessoes: Callable[[], AsyncSession]
) -> None:
    api.relogio.set(T0)
    s1 = (await api.criar_sessao()).json()["sessao_id"]
    s2 = (await api.criar_sessao()).json()["sessao_id"]
    api.relogio.set(T0 + timedelta(minutes=1))
    async with fabrica_de_sessoes() as db:
        service = LimitesDemoService(LimitesDemoRepository(db), api.relogio, get_settings())

        bloqueio = await service.bloquear_ip(HASH_A, "entradas_invalidas", uuid.UUID(s2))
        lida = await service.obter_sessao(uuid.UUID(s2))

        assert isinstance(bloqueio, BloqueioInfo)
        assert (bloqueio.inicio, bloqueio.fim) == (T0 + timedelta(minutes=1), T0 + timedelta(minutes=1) + DIAS_7)
        assert isinstance(lida, SessaoChatInfo) and lida.encerrada is True
        outra = await service.obter_sessao(uuid.UUID(s1))
        assert outra is not None and outra.encerrada is False
        with pytest.raises(ValueError):
            await service.bloquear_ip(HASH_A, "outro", uuid.UUID(s1))
    api.relogio.set(T0 + timedelta(minutes=2))

    resposta = await api.criar_sessao()

    assert resposta.status_code == 403
    assert await api.consultar("SELECT motivo FROM bloqueio_ip") == [("entradas_invalidas",)]
