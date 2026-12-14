import logging
import random
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings
from app.services.clock import ControllableClock
from app.services.limites_demo_service import (
    BloqueioInfo,
    LimitesDemoService,
    RespostaBloqueio,
    SessaoChatInfo,
    SessaoCriada,
)
from tests.fakes.limites_demo_repository_fake import LimitesDemoRepositoryFalso, montar_servico

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
HASH_A = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
HASH_B = "55270e048aacfcb69f2e70965853351ead0b1bcd0b30ed8090cbd01b9112b693"
JWT = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"
SEMENTE = 20261209
DIAS_7 = timedelta(days=7)


def _montar(**config: object) -> tuple[LimitesDemoService, LimitesDemoRepositoryFalso, ControllableClock]:
    settings = Settings(demo_mode=True, jwt_secret_key=JWT, ip_hash_secret="f03-segredo-de-teste", **config)  # type: ignore[arg-type]
    repo = LimitesDemoRepositoryFalso()
    relogio = ControllableClock(T0)
    return montar_servico(repo, relogio, settings), repo, relogio


async def _criar(service: LimitesDemoService, ip_hash: str = HASH_A) -> SessaoCriada:
    resultado = await service.criar_sessao(ip_hash)
    assert isinstance(resultado, SessaoCriada), resultado
    return resultado


@pytest.mark.asyncio
async def test_criar_sessao_sem_ciclo_abre_ciclo() -> None:
    service, repo, _ = _montar()

    sessao = await _criar(service)

    assert sessao.perguntas_restantes == 10
    assert sessao.sessao_id.version == 4
    (ciclo,) = repo.ciclos
    assert (ciclo.ip_hash, ciclo.inicio, ciclo.fim, ciclo.sessoes_criadas) == (HASH_A, T0, T0 + DIAS_7, 1)
    assert repo.sessoes[sessao.sessao_id].ip_hash == HASH_A
    assert repo.commits == 1


@pytest.mark.asyncio
async def test_segunda_sessao_do_ciclo_e_criada() -> None:
    service, repo, relogio = _montar()
    primeira = await _criar(service)
    relogio.advance(timedelta(minutes=10))

    segunda = await _criar(service)

    assert segunda.sessao_id != primeira.sessao_id
    assert repo.ciclos[0].sessoes_criadas == 2
    assert repo.bloqueios == []


@pytest.mark.asyncio
async def test_terceira_sessao_bloqueia_e_encerra_ciclo() -> None:
    service, repo, relogio = _montar()
    await _criar(service)
    await _criar(service)
    relogio.advance(timedelta(minutes=1))

    resultado = await service.criar_sessao(HASH_A)

    assert isinstance(resultado, BloqueioInfo)
    agora = T0 + timedelta(minutes=1)
    assert (resultado.ip_hash, resultado.motivo, resultado.inicio, resultado.fim) == (
        HASH_A,
        "sessoes_esgotadas",
        agora,
        agora + DIAS_7,
    )
    assert len(repo.sessoes) == 2
    assert [b.motivo for b in repo.bloqueios] == ["sessoes_esgotadas"]
    assert repo.ciclos[0].fim == agora


@pytest.mark.asyncio
async def test_tentativa_durante_bloqueio_nao_estende_nem_escreve() -> None:
    service, repo, relogio = _montar()
    await _criar(service)
    await _criar(service)
    relogio.advance(timedelta(minutes=1))
    await service.criar_sessao(HASH_A)
    fim = repo.bloqueios[0].fim
    commits = repo.commits
    relogio.advance(timedelta(days=3))

    resultado = await service.criar_sessao(HASH_A)

    assert isinstance(resultado, BloqueioInfo)
    assert resultado.fim == fim
    assert [b.fim for b in repo.bloqueios] == [fim]
    assert len(repo.sessoes) == 2
    assert repo.commits == commits


@pytest.mark.asyncio
async def test_bloqueio_termina_exatamente_em_7_dias_e_abre_ciclo_novo() -> None:
    service, repo, relogio = _montar()
    await _criar(service)
    await _criar(service)
    await service.criar_sessao(HASH_A)  # 3ª tentativa em T0: bloqueio com fim em T0 + 7 dias
    relogio.set(T0 + DIAS_7 - timedelta(seconds=1))
    assert isinstance(await service.criar_sessao(HASH_A), BloqueioInfo)

    relogio.set(T0 + DIAS_7)
    await _criar(service)
    relogio.advance(timedelta(minutes=5))
    await _criar(service)

    assert len(repo.bloqueios) == 1
    assert [c.sessoes_criadas for c in repo.ciclos] == [2, 2]
    assert repo.ciclos[1].inicio == T0 + DIAS_7


@pytest.mark.asyncio
async def test_ciclo_sem_bloqueio_termina_exatamente_em_7_dias() -> None:
    service, repo, relogio = _montar()
    await _criar(service)
    await _criar(service)
    relogio.set(T0 + DIAS_7)

    await _criar(service)

    assert repo.bloqueios == []
    assert [c.sessoes_criadas for c in repo.ciclos] == [2, 1]
    assert repo.ciclos[1].inicio == T0 + DIAS_7


@pytest.mark.asyncio
async def test_um_segundo_antes_do_fim_do_ciclo_a_terceira_sessao_bloqueia() -> None:
    service, repo, relogio = _montar()
    await _criar(service)
    await _criar(service)
    relogio.set(T0 + DIAS_7 - timedelta(seconds=1))

    assert isinstance(await service.criar_sessao(HASH_A), BloqueioInfo)
    assert [b.motivo for b in repo.bloqueios] == ["sessoes_esgotadas"]


@pytest.mark.asyncio
async def test_bloqueio_de_um_ip_nao_afeta_outro() -> None:
    service, repo, _ = _montar()
    await _criar(service)
    await _criar(service)
    await service.criar_sessao(HASH_A)

    outra = await _criar(service, HASH_B)

    assert repo.sessoes[outra.sessao_id].ip_hash == HASH_B
    assert all(b.ip_hash == HASH_A for b in repo.bloqueios)


@pytest.mark.asyncio
async def test_limites_vem_da_configuracao() -> None:
    service, repo, relogio = _montar(
        demo_sessions_per_ip=3, demo_questions_per_session=4, demo_cycle_days=2, demo_block_days=5
    )
    for _ in range(3):
        sessao = await _criar(service)
    assert sessao.perguntas_restantes == 4
    assert repo.ciclos[0].fim == T0 + timedelta(days=2)

    bloqueio = await service.criar_sessao(HASH_A)

    assert isinstance(bloqueio, BloqueioInfo)
    assert bloqueio.fim == T0 + timedelta(days=5)


@pytest.mark.asyncio
async def test_modelo_de_referencia_com_tentativas_aleatorias() -> None:
    # Regras 5 e 6, classe: tentativas de criar sessão em instantes aleatórios (inclusive exatamente nas fronteiras
    # do ciclo e do bloqueio), contra um modelo escrito aqui a partir da spec. Semente fixa.
    gerador = random.Random(SEMENTE)
    service, repo, relogio = _montar()
    agora = T0
    ciclo_fim: datetime | None = None
    contadas = 0
    bloqueio_fim: datetime | None = None
    for _ in range(600):
        agora += gerador.choice(
            [
                timedelta(seconds=gerador.randint(0, 90)),
                timedelta(hours=gerador.randint(1, 30)),
                timedelta(days=gerador.randint(1, 8)),
                timedelta(seconds=1),
                DIAS_7,
            ]
        )
        # fronteira exata: às vezes pula direto para o fim do ciclo ou do bloqueio
        alvos = [x for x in (ciclo_fim, bloqueio_fim) if x is not None and x >= agora]
        if alvos and gerador.random() < 0.3:
            agora = gerador.choice(alvos) + gerador.choice([timedelta(seconds=-1), timedelta(0)])
        relogio.set(agora)

        if bloqueio_fim is not None and agora < bloqueio_fim:
            esperado = "bloqueado"
        else:
            if ciclo_fim is None or agora >= ciclo_fim:
                ciclo_fim, contadas = agora + DIAS_7, 0
            if contadas >= 2:
                esperado, bloqueio_fim, ciclo_fim = "bloqueado", agora + DIAS_7, agora
            else:
                esperado, contadas = "criada", contadas + 1

        resultado = await service.criar_sessao(HASH_A)

        assert isinstance(resultado, SessaoCriada if esperado == "criada" else BloqueioInfo), agora
        # propriedade: nunca mais de 2 sessões por ciclo
        assert all(c.sessoes_criadas <= 2 for c in repo.ciclos)
    assert any(b.motivo == "sessoes_esgotadas" for b in repo.bloqueios)


@pytest.mark.asyncio
async def test_verificar_bloqueio_devolve_o_ativo_ou_nada() -> None:
    service, _, relogio = _montar()
    await _criar(service)
    await _criar(service)
    await service.criar_sessao(HASH_A)

    assert isinstance(await service.verificar_bloqueio(HASH_A), BloqueioInfo)
    assert await service.verificar_bloqueio(HASH_B) is None
    relogio.set(T0 + DIAS_7)
    assert await service.verificar_bloqueio(HASH_A) is None


@pytest.mark.asyncio
async def test_ip_tem_sessao_disponivel() -> None:
    service, _, relogio = _montar()
    assert await service.ip_tem_sessao_disponivel(HASH_A) is True  # sem ciclo
    await _criar(service)
    assert await service.ip_tem_sessao_disponivel(HASH_A) is True  # 1 de 2
    await _criar(service)
    assert await service.ip_tem_sessao_disponivel(HASH_A) is False  # ciclo cheio
    relogio.set(T0 + DIAS_7)
    assert await service.ip_tem_sessao_disponivel(HASH_A) is True  # ciclo expirado
    await _criar(service)
    await _criar(service)
    await service.criar_sessao(HASH_A)  # bloqueia
    assert await service.ip_tem_sessao_disponivel(HASH_A) is False  # bloqueado
    assert await service.ip_tem_sessao_disponivel(HASH_B) is True


@pytest.mark.asyncio
async def test_carregar_sessao_ativa() -> None:
    service, repo, relogio = _montar()
    sessao = await _criar(service)

    ativa = await service.carregar_sessao_ativa(sessao.sessao_id, HASH_A)
    assert ativa == SessaoChatInfo(
        id=sessao.sessao_id, ip_hash=HASH_A, perguntas_respondidas=0, ultima_mensagem_normalizada=None, encerrada=False
    )
    assert await service.carregar_sessao_ativa(None, HASH_A) is None
    assert await service.carregar_sessao_ativa(uuid.uuid4(), HASH_A) is None
    assert await service.carregar_sessao_ativa(sessao.sessao_id, HASH_B) is None  # criada por outro IP
    repo.sessoes[sessao.sessao_id].encerrada_em = relogio.now()
    assert await service.carregar_sessao_ativa(sessao.sessao_id, HASH_A) is None  # encerrada


@pytest.mark.asyncio
async def test_registrar_mensagem_no_minuto_aceita_3_e_recusa_a_4a() -> None:
    service, repo, relogio = _montar()
    for segundo in (1, 2, 3):
        relogio.set(T0 + timedelta(seconds=segundo))
        assert await service.registrar_mensagem_no_minuto(HASH_A) is True
    relogio.set(T0 + timedelta(seconds=4))

    assert await service.registrar_mensagem_no_minuto(HASH_A) is False

    # a recusada não entra na janela, então não a prolonga
    assert len(repo.mensagens) == 3
    relogio.set(T0 + timedelta(seconds=64))
    assert await service.registrar_mensagem_no_minuto(HASH_A) is True
    assert len(repo.mensagens) == 1  # as 3 antigas já saíram da janela (enviada_em <= agora - 60 s)


@pytest.mark.asyncio
async def test_janela_desliza_na_fronteira_exata_de_60_s() -> None:
    service, _, relogio = _montar()
    for _ in range(3):
        await service.registrar_mensagem_no_minuto(HASH_A)  # as 3 em T0
    relogio.set(T0 + timedelta(seconds=59))
    assert await service.registrar_mensagem_no_minuto(HASH_A) is False
    relogio.set(T0 + timedelta(seconds=60))

    assert await service.registrar_mensagem_no_minuto(HASH_A) is True


@pytest.mark.asyncio
async def test_limite_por_minuto_e_por_ip_e_vem_da_configuracao() -> None:
    service, _, _ = _montar(demo_questions_per_minute=5)
    for _ in range(5):
        assert await service.registrar_mensagem_no_minuto(HASH_A) is True
    assert await service.registrar_mensagem_no_minuto(HASH_A) is False

    assert await service.registrar_mensagem_no_minuto(HASH_B) is True


@pytest.mark.asyncio
async def test_reservar_pergunta_conta_ate_o_limite_e_encerra_na_ultima() -> None:
    service, repo, _ = _montar()
    sessao = await _criar(service)

    respondidas = [await service.reservar_pergunta(sessao.sessao_id, f"pergunta {i}") for i in range(10)]

    assert respondidas == list(range(1, 11))
    registro = repo.sessoes[sessao.sessao_id]
    assert registro.encerrada_em == T0
    assert registro.ultima_mensagem_normalizada == "pergunta 9"
    assert await service.reservar_pergunta(sessao.sessao_id, "11a") is None


@pytest.mark.asyncio
async def test_devolver_pergunta_desfaz_a_reserva() -> None:
    service, repo, _ = _montar()
    sessao = await _criar(service)
    for i in range(10):
        await service.reservar_pergunta(sessao.sessao_id, f"p{i}")

    await service.devolver_pergunta(sessao.sessao_id)

    registro = repo.sessoes[sessao.sessao_id]
    assert (registro.perguntas_respondidas, registro.encerrada_em) == (9, None)


@pytest.mark.asyncio
async def test_devolver_pergunta_que_falha_registra_e_nao_levanta(caplog: pytest.LogCaptureFixture) -> None:
    # destino: a devolução roda dentro do tratamento de outra falha; se ela própria falhar, o erro original é o que
    # precisa chegar ao handler global
    service, repo, _ = _montar()
    sessao = await _criar(service)

    async def quebrar(*args: object, **kwargs: object) -> None:
        raise OSError("banco caiu")

    repo.devolver_pergunta = quebrar  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR):
        await service.devolver_pergunta(sessao.sessao_id)

    assert "devolver" in caplog.text.lower()
    assert HASH_A not in caplog.text


@pytest.mark.asyncio
async def test_obter_sessao_expoe_os_dados_que_f04_consome() -> None:
    service, _, _ = _montar()
    sessao = await _criar(service)
    await service.reservar_pergunta(sessao.sessao_id, "como cancelo minha conta")

    info = await service.obter_sessao(sessao.sessao_id)

    assert info == SessaoChatInfo(
        id=sessao.sessao_id,
        ip_hash=HASH_A,
        perguntas_respondidas=1,
        ultima_mensagem_normalizada="como cancelo minha conta",
        encerrada=False,
    )
    assert await service.obter_sessao(uuid.UUID("3f2b8c1e-9d4a-4e7b-8a6c-1b2d3e4f5a60")) is None


@pytest.mark.asyncio
async def test_registrar_ultima_mensagem_nao_conta_pergunta() -> None:
    service, _, _ = _montar()
    sessao = await _criar(service)
    await service.reservar_pergunta(sessao.sessao_id, "como cancelo minha conta")

    await service.registrar_ultima_mensagem(sessao.sessao_id, "asudhasudhas")

    info = await service.obter_sessao(sessao.sessao_id)
    assert info is not None
    assert (info.perguntas_respondidas, info.ultima_mensagem_normalizada) == (1, "asudhasudhas")


@pytest.mark.asyncio
async def test_bloquear_ip_encerra_sessao_e_ciclo() -> None:
    service, repo, relogio = _montar()
    sessao = await _criar(service)
    relogio.advance(timedelta(minutes=5))

    bloqueio = await service.bloquear_ip(HASH_A, "entradas_invalidas", sessao.sessao_id)

    agora = T0 + timedelta(minutes=5)
    assert bloqueio == BloqueioInfo(ip_hash=HASH_A, motivo="entradas_invalidas", inicio=agora, fim=agora + DIAS_7)
    assert repo.sessoes[sessao.sessao_id].encerrada_em == agora
    assert repo.ciclos[0].fim == agora
    assert isinstance(await service.verificar_bloqueio(HASH_A), BloqueioInfo)
    # o fim do bloqueio sempre abre um ciclo novo com 2 sessões
    relogio.set(agora + DIAS_7)
    await _criar(service)
    await _criar(service)
    assert [c.sessoes_criadas for c in repo.ciclos] == [1, 2]


@pytest.mark.asyncio
@pytest.mark.parametrize("motivo", ["outro", "", "SESSOES_ESGOTADAS", "sessoes_esgotadas ", "entradas-invalidas"])
async def test_bloquear_ip_motivo_invalido_levanta_e_nao_grava(motivo: str) -> None:
    service, repo, _ = _montar()
    sessao = await _criar(service)
    commits = repo.commits

    with pytest.raises(ValueError):
        await service.bloquear_ip(HASH_A, motivo, sessao.sessao_id)

    assert repo.bloqueios == []
    assert repo.sessoes[sessao.sessao_id].encerrada_em is None
    assert repo.commits == commits


@pytest.mark.asyncio
async def test_bloquear_ip_ja_bloqueado_nao_estende() -> None:
    service, repo, relogio = _montar()
    sessao = await _criar(service)
    primeiro = await service.bloquear_ip(HASH_A, "entradas_invalidas", sessao.sessao_id)
    relogio.advance(timedelta(days=2))

    segundo = await service.bloquear_ip(HASH_A, "entradas_invalidas", sessao.sessao_id)

    assert segundo.fim == primeiro.fim
    assert len(repo.bloqueios) == 1


@pytest.mark.asyncio
async def test_resposta_bloqueio_usa_o_contato_da_configuracao() -> None:
    service, _, _ = _montar()
    assert await service.resposta_bloqueio() == RespostaBloqueio(
        bloqueado=True,
        mensagem=(
            "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. "
            "Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com."
        ),
        contato="ranalisesaldanha@gmail.com",
    )
    outro, _, _ = _montar(demo_contact_email="contato.teste@exemplo.test")
    resposta = await outro.resposta_bloqueio()
    assert resposta.contato == "contato.teste@exemplo.test"
    assert resposta.mensagem.endswith("escreva para contato.teste@exemplo.test.")


@pytest.mark.asyncio
async def test_falha_do_banco_na_criacao_desfaz_e_propaga_sem_gravar() -> None:
    # destino: o banco. Nenhuma sessão fica contada quando a criação falha (PRD: "nenhuma sessão é contada")
    service, repo, _ = _montar()
    await _criar(service)
    repo.erro_ao_travar_sessoes = OSError("conexão recusada")
    commits = repo.commits

    with pytest.raises(OSError):
        await service.criar_sessao(HASH_A)

    assert repo.rollbacks >= 1
    assert repo.commits == commits
    assert repo.ciclos[0].sessoes_criadas == 1


@pytest.mark.asyncio
async def test_falha_ao_desfazer_nao_mascara_o_erro_original() -> None:
    service, repo, _ = _montar()
    repo.erro_ao_travar_sessoes = TimeoutError("sem resposta")
    repo.erro_no_rollback = OSError("o rollback também falhou")

    with pytest.raises(TimeoutError):
        await service.criar_sessao(HASH_A)


@pytest.mark.asyncio
async def test_encerrar_sessao_encerra_so_a_sessao_e_nao_bloqueia() -> None:
    # F04, D-14: a operação de bloqueio falhou, então a sessão é encerrada sem bloqueio e sem tocar no ciclo
    service, repo, relogio = _montar()
    sessao = await _criar(service)
    relogio.advance(timedelta(minutes=5))

    await service.encerrar_sessao(sessao.sessao_id)

    assert repo.sessoes[sessao.sessao_id].encerrada_em == T0 + timedelta(minutes=5)
    assert repo.bloqueios == []
    assert repo.ciclos[0].fim == T0 + DIAS_7
    assert await service.carregar_sessao_ativa(sessao.sessao_id, HASH_A) is None


@pytest.mark.asyncio
async def test_encerrar_sessao_que_falha_desfaz_e_propaga() -> None:
    service, repo, _ = _montar()
    sessao = await _criar(service)
    commits = repo.commits

    async def quebra(*args: object, **kwargs: object) -> None:
        raise RuntimeError("banco caiu")

    repo.encerrar_sessao = quebra  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="banco caiu"):
        await service.encerrar_sessao(sessao.sessao_id)

    assert repo.commits == commits
    assert repo.rollbacks == 1
