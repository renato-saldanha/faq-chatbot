"""Efeito da entrada inválida (PRD §6 F04): tentativa gravada, bloqueio na 3ª e as duas falhas do PRD.

Zona vermelha (Regras 4, 5, 6, 7): o repositório é um falso em memória que compartilha o estado com o de F03; a
atomicidade e a trava de verdade são provadas contra o Postgres em `tests/integration/test_entradas_invalidas_pg.py`.
"""

import logging
import random
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.services.classificador_entrada import TipoEntradaInvalida
from app.services.clock import ControllableClock
from app.services.entradas_invalidas_service import Bloqueado, EntradasInvalidasService, Reescrita, SessaoEncerrada
from app.services.limites_demo_service import LimitesDemoService, SessaoChatInfo, SessaoCriada
from app.services.mensagens_demo import MENSAGEM_ENTRADA_INCOMPREENSIVEL, MENSAGEM_ENTRADA_REPETIDA
from tests.fakes.limites_demo_repository_fake import LimitesDemoRepositoryFalso, montar_servico
from tests.fakes.tentativas_invalidas_repository_fake import TentativasInvalidasRepositoryFalso

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
HASH_A = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
IP_A = "203.0.113.7"
JWT = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"
SEMENTE = 20261213
LOG_DA_FALHA_AO_GRAVAR = "Falha ao registrar tentativa inválida"
LOG_DA_FALHA_DO_BLOQUEIO = "Falha ao bloquear IP"
LOG_DA_FALHA_DO_ENCERRAMENTO = "Falha ao encerrar a sessão depois da falha do bloqueio"
LOG_DA_FALHA_DO_ROLLBACK = "Falha ao desfazer a transação das tentativas inválidas"


class Mundo:
    def __init__(self, **config: object) -> None:
        settings = Settings(demo_mode=True, jwt_secret_key=JWT, ip_hash_secret="f03-segredo-de-teste", **config)  # type: ignore[arg-type]
        self.repo_limites = LimitesDemoRepositoryFalso()
        self.repo = TentativasInvalidasRepositoryFalso(self.repo_limites)
        self.relogio = ControllableClock(T0)
        self.limites: LimitesDemoService = montar_servico(self.repo_limites, self.relogio, settings)
        self.servico = EntradasInvalidasService(self.repo, self.limites, self.relogio, settings)  # type: ignore[arg-type]

    async def abrir_sessao(self) -> SessaoChatInfo:
        criada = await self.limites.criar_sessao(HASH_A)
        assert isinstance(criada, SessaoCriada)
        info = await self.limites.obter_sessao(criada.sessao_id)
        assert info is not None
        return info

    async def tratar(self, sessao: SessaoChatInfo, tipo: TipoEntradaInvalida, texto: str = "asudhasudhas") -> object:
        return await self.servico.tratar(tipo, texto, sessao)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tipo", "mensagem"),
    [
        (TipoEntradaInvalida.VAZIA, MENSAGEM_ENTRADA_INCOMPREENSIVEL),
        (TipoEntradaInvalida.SEM_SENTIDO, MENSAGEM_ENTRADA_INCOMPREENSIVEL),
        (TipoEntradaInvalida.REPETIDA, MENSAGEM_ENTRADA_REPETIDA),
    ],
)
async def test_primeira_e_segunda_dao_reescrita_do_tipo(tipo: TipoEntradaInvalida, mensagem: str) -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()

    primeira = await mundo.tratar(sessao, tipo)
    segunda = await mundo.tratar(sessao, tipo)

    assert primeira == Reescrita(mensagem) == segunda
    assert [t.tipo for t in mundo.repo.tentativas] == [tipo.value, tipo.value]
    assert mundo.repo_limites.bloqueios == []


@pytest.mark.asyncio
async def test_grava_a_tentativa_com_o_hash_o_tipo_a_hora_e_a_ultima_mensagem() -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    mundo.relogio.advance(timedelta(seconds=10))

    await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO, "asudhasudhas")

    (tentativa,) = mundo.repo.tentativas
    assert (tentativa.sessao_id, tentativa.ip_hash, tentativa.tipo) == (sessao.id, HASH_A, "sem_sentido")
    assert tentativa.criada_em == T0 + timedelta(seconds=10)
    assert mundo.repo_limites.sessoes[sessao.id].ultima_mensagem_normalizada == "asudhasudhas"
    assert mundo.repo.commits == 1


@pytest.mark.asyncio
async def test_terceira_bloqueia_com_o_motivo_entradas_invalidas_e_encerra_a_sessao() -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
    await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO)
    mundo.relogio.advance(timedelta(seconds=40))

    desfecho = await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO)

    assert desfecho == Bloqueado()
    (bloqueio,) = mundo.repo_limites.bloqueios
    assert (bloqueio.ip_hash, bloqueio.motivo) == (HASH_A, "entradas_invalidas")
    assert (bloqueio.inicio, bloqueio.fim) == (T0 + timedelta(seconds=40), T0 + timedelta(seconds=40, days=7))
    assert mundo.repo_limites.sessoes[sessao.id].encerrada_em == T0 + timedelta(seconds=40)
    assert len(mundo.repo.tentativas) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(("limite", "bloqueia_na"), [(1, 1), (2, 2), (3, 3), (5, 5)])
async def test_o_limite_vem_da_configuracao(limite: int, bloqueia_na: int) -> None:
    mundo = Mundo(demo_invalid_attempts_limit=limite)
    sessao = await mundo.abrir_sessao()

    desfechos = [await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO) for _ in range(bloqueia_na)]

    assert desfechos[:-1] == [Reescrita(MENSAGEM_ENTRADA_INCOMPREENSIVEL)] * (bloqueia_na - 1)
    assert desfechos[-1] == Bloqueado()
    assert len(mundo.repo_limites.bloqueios) == 1


@pytest.mark.asyncio
async def test_a_contagem_e_da_sessao_e_nao_do_ip() -> None:
    mundo = Mundo()
    s1 = await mundo.abrir_sessao()
    s2 = await mundo.abrir_sessao()
    await mundo.tratar(s1, TipoEntradaInvalida.VAZIA)
    await mundo.tratar(s1, TipoEntradaInvalida.VAZIA)

    desfecho = await mundo.tratar(s2, TipoEntradaInvalida.VAZIA)

    assert desfecho == Reescrita(MENSAGEM_ENTRADA_INCOMPREENSIVEL)
    assert mundo.repo_limites.bloqueios == []


@pytest.mark.asyncio
async def test_ip_ja_bloqueado_nao_tem_o_bloqueio_estendido_por_tentativa_extra() -> None:
    # corrida: uma 4ª tentativa de uma requisição que já tinha passado pela checagem de bloqueio
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    for _ in range(3):
        await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO)
    (primeiro,) = mundo.repo_limites.bloqueios
    mundo.relogio.advance(timedelta(days=1))

    desfecho = await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO)

    assert desfecho == Bloqueado()
    assert mundo.repo_limites.bloqueios == [primeiro]


# --- falhas do PRD ------------------------------------------------------------------------------------------------


def _erro_de_banco() -> OperationalError:
    return OperationalError("INSERT INTO tentativa_invalida ...", None, OSError("conexão perdida"))


@pytest.mark.asyncio
async def test_falha_ao_gravar_entrega_reescrita_sem_contar(caplog: pytest.LogCaptureFixture) -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA, "")
    await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO, "asudhasudhas")
    mundo.repo.erro_ao_registrar = _erro_de_banco()

    with caplog.at_level(logging.INFO):
        desfecho = await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO, "kkkkkkkk")

    assert desfecho == Reescrita(MENSAGEM_ENTRADA_INCOMPREENSIVEL)
    assert len(mundo.repo.tentativas) == 2
    assert mundo.repo_limites.bloqueios == []
    assert mundo.repo_limites.sessoes[sessao.id].encerrada_em is None
    assert mundo.repo_limites.sessoes[sessao.id].ultima_mensagem_normalizada == "asudhasudhas"
    assert mundo.repo.rollbacks == 1
    (registro,) = [r for r in caplog.records if LOG_DA_FALHA_AO_GRAVAR in r.getMessage()]
    assert registro.exc_info is not None and registro.exc_info[0] is OperationalError


@pytest.mark.asyncio
async def test_falha_ao_gravar_e_ao_desfazer_ainda_entrega_a_reescrita_sem_hash_no_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    mundo.repo.erro_ao_registrar = _erro_de_banco()
    mundo.repo.erro_no_rollback = _erro_de_banco()

    with caplog.at_level(logging.DEBUG):
        desfecho = await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)

    assert desfecho == Reescrita(MENSAGEM_ENTRADA_INCOMPREENSIVEL)
    assert LOG_DA_FALHA_AO_GRAVAR in caplog.text and LOG_DA_FALHA_DO_ROLLBACK in caplog.text
    assert HASH_A not in caplog.text and str(sessao.id) not in caplog.text


@pytest.mark.asyncio
async def test_falha_ao_gravar_depois_da_falha_a_proxima_tentativa_volta_a_contar() -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    mundo.repo.erro_ao_registrar = _erro_de_banco()
    await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
    mundo.repo.erro_ao_registrar = None

    desfechos = [await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA) for _ in range(3)]

    assert desfechos[2] == Bloqueado()
    assert len(mundo.repo.tentativas) == 3


@pytest.mark.asyncio
async def test_falha_ao_gravar_nunca_bloqueia_mesmo_com_2_tentativas_gravadas() -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
    await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
    mundo.repo.erro_ao_registrar = _erro_de_banco()

    desfecho = await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)

    assert isinstance(desfecho, Reescrita)
    assert mundo.repo_limites.bloqueios == []


@pytest.mark.asyncio
async def test_falha_do_bloqueio_encerra_a_sessao_sem_bloquear(caplog: pytest.LogCaptureFixture) -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
    await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO)
    mundo.repo_limites.erro_ao_travar_sessoes = _erro_de_banco()
    mundo.relogio.advance(timedelta(seconds=20))

    with caplog.at_level(logging.INFO):
        desfecho = await mundo.tratar(sessao, TipoEntradaInvalida.SEM_SENTIDO)

    assert desfecho == SessaoEncerrada()
    assert mundo.repo_limites.bloqueios == []
    assert mundo.repo_limites.sessoes[sessao.id].encerrada_em == T0 + timedelta(seconds=20)
    assert len(mundo.repo.tentativas) == 3
    (registro,) = [r for r in caplog.records if LOG_DA_FALHA_DO_BLOQUEIO in r.getMessage()]
    assert registro.exc_info is not None and registro.exc_info[0] is OperationalError


@pytest.mark.asyncio
async def test_falha_do_bloqueio_e_do_encerramento_ainda_responde_sessao_encerrada(
    caplog: pytest.LogCaptureFixture,
) -> None:
    mundo = Mundo()
    sessao = await mundo.abrir_sessao()
    for _ in range(2):
        await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
    mundo.repo_limites.erro_ao_travar_sessoes = _erro_de_banco()

    async def quebra(*args: object, **kwargs: object) -> None:
        raise _erro_de_banco()

    mundo.repo_limites.encerrar_sessao = quebra  # type: ignore[method-assign]

    with caplog.at_level(logging.INFO):
        desfecho = await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)

    assert desfecho == SessaoEncerrada()
    assert LOG_DA_FALHA_DO_BLOQUEIO in caplog.text
    assert LOG_DA_FALHA_DO_ENCERRAMENTO in caplog.text
    assert HASH_A not in caplog.text and str(sessao.id) not in caplog.text


# --- Regra 4: nenhum log leva IP nem hash ---------------------------------------------------------------------------


def _hashes_e_ips_hostis() -> list[tuple[str, str]]:
    gerador = random.Random(SEMENTE)
    pares = [(IP_A, HASH_A)]
    for _ in range(30):
        ip = f"{gerador.choice([203, 198])}.0.113.{gerador.randint(1, 254)}"
        pares.append((ip, "".join(gerador.choice("0123456789abcdef") for _ in range(64))))
    return pares


@pytest.mark.asyncio
async def test_logs_de_falha_sem_ip_nem_hash(caplog: pytest.LogCaptureFixture) -> None:
    for ip, ip_hash in _hashes_e_ips_hostis():
        caplog.clear()
        mundo = Mundo()
        sessao = await mundo.abrir_sessao()
        # o hash de cada visitante é o da sessão aberta no falso; o ip em claro nunca entra no serviço
        sessao = SessaoChatInfo(sessao.id, ip_hash, 0, None, False)
        mundo.repo_limites.sessoes[sessao.id].ip_hash = ip_hash
        mundo.repo.erro_ao_registrar = _erro_de_banco()
        with caplog.at_level(logging.DEBUG):
            await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
            mundo.repo.erro_ao_registrar = None
            await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
            await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
            mundo.repo_limites.erro_ao_travar_sessoes = _erro_de_banco()
            await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)

        assert LOG_DA_FALHA_AO_GRAVAR in caplog.text and LOG_DA_FALHA_DO_BLOQUEIO in caplog.text
        assert ip not in caplog.text
        assert ip_hash not in caplog.text
        assert str(sessao.id) not in caplog.text


@pytest.mark.asyncio
async def test_o_destino_do_log_falhar_nao_derruba_a_resposta(monkeypatch: pytest.MonkeyPatch) -> None:
    # destino da guarda: o log. Um handler cujo fluxo recusa a escrita não pode impedir a reescrita nem o bloqueio.
    class FluxoQuebrado:
        def write(self, _texto: str) -> None:
            raise OSError("disco cheio")

        def flush(self) -> None:
            return None

    monkeypatch.setattr(logging, "raiseExceptions", False)
    logger = logging.getLogger("app.services.entradas_invalidas_service")
    handler = logging.StreamHandler(FluxoQuebrado())  # type: ignore[arg-type]
    logger.addHandler(handler)
    try:
        mundo = Mundo()
        sessao = await mundo.abrir_sessao()
        mundo.repo.erro_ao_registrar = _erro_de_banco()
        primeira = await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
        mundo.repo.erro_ao_registrar = None
        await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
        await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
        mundo.repo_limites.erro_ao_travar_sessoes = _erro_de_banco()
        ultima = await mundo.tratar(sessao, TipoEntradaInvalida.VAZIA)
    finally:
        logger.removeHandler(handler)

    assert primeira == Reescrita(MENSAGEM_ENTRADA_INCOMPREENSIVEL)
    assert ultima == SessaoEncerrada()
    assert uuid.UUID(str(sessao.id))
