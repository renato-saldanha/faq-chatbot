import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api.chat import get_chat_service, get_classificador_entrada, get_limites_demo_service
from app.config import get_settings
from app.main import app
from app.rate_limit import limiter
from app.services.chat_service import ChatResponse
from app.services.clock import ControllableClock
from app.services.limites_demo_service import SessaoChatInfo
from tests.fakes.limites_demo_repository_fake import LimitesDemoRepositoryFalso, montar_servico

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
IP_A = "203.0.113.7"
IP_B = "198.51.100.9"
HASH_A = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
HASH_B = "55270e048aacfcb69f2e70965853351ead0b1bcd0b30ed8090cbd01b9112b693"
M_BLOQUEIO = (
    "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. "
    "Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com."
)
M_LIMITE_DEMO = (
    "Você chegou ao limite de perguntas desta demonstração. Para continuar a conversa ou saber mais sobre o "
    "projeto, escreva para ranalisesaldanha@gmail.com."
)
M_LIMITE_SESSAO = "Você chegou ao limite de 10 perguntas desta conversa. Recarregue a página para começar uma nova."
M_EXPIROU = "Sua conversa expirou. Recarregue a página para começar uma nova."
M_RAPIDO = "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo."
M_INDISPONIVEL = "O chat está indisponível no momento. Tente novamente em alguns minutos."
CONTATO = "ranalisesaldanha@gmail.com"


@dataclass
class Mundo:
    client: TestClient
    repo: LimitesDemoRepositoryFalso
    relogio: ControllableClock
    chat: AsyncMock
    classificador: AsyncMock

    def criar_sessao(self, ip: str = IP_A) -> str:
        resposta = self.client.post("/api/chat/session", headers={"X-Forwarded-For": ip})
        assert resposta.status_code == 201, resposta.text
        return resposta.json()["sessao_id"]

    def perguntar(self, sessao_id: str | None, pergunta: str = "Como recupero minha senha?", ip: str = IP_A):
        corpo: dict[str, object] = {"pergunta": pergunta}
        if sessao_id is not None:
            corpo["sessao_id"] = sessao_id
        return self.client.post("/api/chat/ask", json=corpo, headers={"X-Forwarded-For": ip})


@pytest.fixture(autouse=True)
def _limitador_zerado():
    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture
def mundo(ligar_modo_demo) -> Mundo:
    settings = ligar_modo_demo()
    repo = LimitesDemoRepositoryFalso()
    relogio = ControllableClock(T0)
    chat = AsyncMock()
    chat.ask.return_value = ChatResponse(
        resposta="Clique em 'Esqueci minha senha' na tela de login e siga as instruções enviadas por e-mail.",
        faq_item_id=2,
        categoria="Conta",
        sem_resposta=False,
        score=1.0,
    )
    classificador = AsyncMock()
    classificador.classificar.return_value = None  # entrada válida: segue para a reserva e a busca
    app.dependency_overrides[get_limites_demo_service] = lambda: montar_servico(repo, relogio, settings)
    app.dependency_overrides[get_chat_service] = lambda: chat
    app.dependency_overrides[get_classificador_entrada] = lambda: classificador
    return Mundo(TestClient(app, raise_server_exceptions=False), repo, relogio, chat, classificador)


# --- POST /api/chat/session ---------------------------------------------------------------------------------------


def test_session_fora_do_modo_demo_404() -> None:
    settings = get_settings()
    assert not settings.demo_mode
    repo = LimitesDemoRepositoryFalso()
    app.dependency_overrides[get_limites_demo_service] = lambda: montar_servico(repo, ControllableClock(T0), settings)

    resposta = TestClient(app).post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Not Found"}
    assert (repo.ciclos, repo.sessoes, repo.mensagens) == ([], {}, [])


def test_session_201_corpo_exato(mundo: Mundo) -> None:
    resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 201
    corpo = resposta.json()
    assert set(corpo) == {"sessao_id", "perguntas_restantes"}
    assert uuid.UUID(corpo["sessao_id"]).version == 4
    assert corpo["perguntas_restantes"] == 10
    (sessao,) = mundo.repo.sessoes.values()
    assert str(sessao.id) == corpo["sessao_id"]
    assert sessao.ip_hash == HASH_A


def test_session_vários_enderecos_usa_o_primeiro_e_sem_cabecalho_usa_a_conexao(mundo: Mundo) -> None:
    mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": f"{IP_A}, 10.0.0.1"})
    mundo.client.post("/api/chat/session")

    hashes = sorted(s.ip_hash for s in mundo.repo.sessoes.values())
    assert HASH_A in hashes
    (outro,) = [h for h in hashes if h != HASH_A]
    assert len(outro) == 64 and all(c in "0123456789abcdef" for c in outro)


def test_session_403_corpo_de_bloqueio(mundo: Mundo) -> None:
    mundo.criar_sessao()
    mundo.criar_sessao()

    resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 403
    assert resposta.json() == {"bloqueado": True, "mensagem": M_BLOQUEIO, "contato": CONTATO}
    assert [b.motivo for b in mundo.repo.bloqueios] == ["sessoes_esgotadas"]


def test_session_403_nunca_informa_prazo_nem_data(mundo: Mundo) -> None:
    # Regra 6: o corpo do 403 só tem as 3 chaves do contrato, e nenhum valor de data ou duração do bloqueio vai nele
    mundo.criar_sessao()
    mundo.criar_sessao()
    resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})
    fim = mundo.repo.bloqueios[0].fim

    assert set(resposta.json()) == {"bloqueado", "mensagem", "contato"}
    assert fim.isoformat() not in resposta.text
    assert str(fim.year) not in resposta.text
    assert "dia" not in resposta.text.lower().split()


@pytest.mark.parametrize("erro", [OSError("recusada"), TimeoutError("lento"), SQLAlchemyError("falha")])
def test_session_banco_indisponivel_503_e_log_sem_ip_nem_hash(
    mundo: Mundo, erro: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    mundo.repo.erro_ao_travar_sessoes = erro

    with caplog.at_level(logging.DEBUG):
        resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 503
    assert resposta.json() == {"detail": M_INDISPONIVEL}
    assert "Banco indisponível ao criar sessão de chat" in caplog.text
    assert IP_A not in caplog.text
    assert HASH_A not in caplog.text
    assert mundo.repo.sessoes == {}


def test_session_a_tentativa_que_recebeu_503_nao_conta(mundo: Mundo) -> None:
    mundo.repo.erro_ao_travar_sessoes = OSError("recusada")
    assert mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A}).status_code == 503
    mundo.repo.erro_ao_travar_sessoes = None

    mundo.criar_sessao()
    resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 201
    assert mundo.repo.ciclos[0].sessoes_criadas == 2
    assert mundo.repo.bloqueios == []


def test_session_erro_que_nao_e_de_banco_nao_vira_503(mundo: Mundo) -> None:
    mundo.repo.erro_ao_travar_sessoes = ValueError("bug")

    resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 500


# --- POST /api/chat/ask (modo demonstração) -------------------------------------------------------------------------


def test_ask_primeira_pergunta_traz_os_campos_do_modo_demo(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    mundo.relogio.advance(timedelta(seconds=21))

    resposta = mundo.perguntar(sessao_id, "Como Cancelo minha CONTA?")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert set(corpo) == {
        "resposta",
        "faq_item_id",
        "categoria",
        "sem_resposta",
        "score",
        "perguntas_restantes",
        "sessao_encerrada",
        "aviso_encerramento",
        "contato",
        "invalida",
    }
    assert corpo["invalida"] is False
    assert (corpo["perguntas_restantes"], corpo["sessao_encerrada"]) == (9, False)
    assert (corpo["aviso_encerramento"], corpo["contato"]) == (None, None)
    sessao = mundo.repo.sessoes[uuid.UUID(sessao_id)]
    assert sessao.perguntas_respondidas == 1
    assert sessao.ultima_mensagem_normalizada == "como cancelo minha conta"
    mundo.chat.ask.assert_awaited_once_with("Como Cancelo minha CONTA?")


def test_ask_ordem_403_antes_de_410(mundo: Mundo) -> None:
    mundo.criar_sessao()
    mundo.criar_sessao()
    mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})  # 3ª: bloqueia

    resposta = mundo.perguntar(None)

    assert resposta.status_code == 403
    assert resposta.json() == {"bloqueado": True, "mensagem": M_BLOQUEIO, "contato": CONTATO}
    mundo.chat.ask.assert_not_awaited()


def test_ask_ip_bloqueado_com_sessao_valida_recebe_403_e_nao_consome(mundo: Mundo) -> None:
    primeira = mundo.criar_sessao()
    mundo.criar_sessao()
    mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})
    mundo.relogio.advance(timedelta(seconds=21))

    resposta = mundo.perguntar(primeira)

    assert resposta.status_code == 403
    assert mundo.repo.sessoes[uuid.UUID(primeira)].perguntas_respondidas == 0


def test_ask_ordem_410_antes_de_429(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    for segundo in (1, 2, 3):
        mundo.relogio.set(T0 + timedelta(seconds=segundo))
        assert mundo.perguntar(sessao_id).status_code == 200
    mundo.relogio.set(T0 + timedelta(seconds=4))

    resposta = mundo.perguntar(None, "Qual o prazo de entrega?")

    assert resposta.status_code == 410
    assert resposta.json() == {"detail": M_EXPIROU}


@pytest.mark.parametrize(
    "sessao",
    [None, "3f2b8c1e-9d4a-4e7b-8a6c-1b2d3e4f5a60"],
    ids=["ausente", "inexistente"],
)
def test_ask_sessao_ausente_ou_inexistente_410(mundo: Mundo, sessao: str | None) -> None:
    mundo.criar_sessao()
    mundo.relogio.advance(timedelta(seconds=21))

    resposta = mundo.perguntar(sessao)

    assert resposta.status_code == 410
    assert resposta.json() == {"detail": M_EXPIROU}
    mundo.chat.ask.assert_not_awaited()


def test_ask_sessao_criada_por_outro_ip_410_e_nao_consome(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao(IP_A)
    mundo.relogio.advance(timedelta(seconds=21))

    resposta = mundo.perguntar(sessao_id, ip=IP_B)

    assert resposta.status_code == 410
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].perguntas_respondidas == 0
    assert mundo.repo.mensagens == []


@pytest.mark.parametrize("valor", ["nao-e-um-uuid", 12345, "", "6f1c2d3e-4b5a-4c7d-9e8f-0a1b2c3d4e5"])
def test_ask_sessao_id_fora_do_formato_422_antes_das_regras_de_f03(mundo: Mundo, valor: object) -> None:
    mundo.criar_sessao()

    resposta = mundo.client.post(
        "/api/chat/ask",
        json={"pergunta": "Como recupero minha senha?", "sessao_id": valor},
        headers={"X-Forwarded-For": IP_A},
    )

    assert resposta.status_code == 422
    (erro,) = resposta.json()["detail"]
    assert erro["loc"] == ["body", "sessao_id"]
    assert mundo.repo.mensagens == []
    mundo.chat.ask.assert_not_awaited()


def test_ask_429_nao_reserva_pergunta_nem_mexe_na_ultima_mensagem(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    perguntas = ["Como recupero minha senha?", "Quais formas de pagamento são aceitas?", "Qual o prazo de entrega?"]
    for segundo, pergunta in enumerate(perguntas, start=1):
        mundo.relogio.set(T0 + timedelta(seconds=segundo))
        assert mundo.perguntar(sessao_id, pergunta).status_code == 200
    mundo.relogio.set(T0 + timedelta(seconds=4))

    resposta = mundo.perguntar(sessao_id, "Como rastreio meu pedido?")

    assert resposta.status_code == 429
    assert resposta.json() == {"detail": M_RAPIDO}
    sessao = mundo.repo.sessoes[uuid.UUID(sessao_id)]
    assert sessao.perguntas_respondidas == 3
    assert sessao.ultima_mensagem_normalizada == "qual o prazo de entrega"
    assert len(mundo.repo.mensagens) == 3
    assert mundo.chat.ask.await_count == 3
    mundo.relogio.set(T0 + timedelta(seconds=64))
    depois = mundo.perguntar(sessao_id, "Como rastreio meu pedido?")
    assert (depois.status_code, depois.json()["perguntas_restantes"]) == (200, 6)


def test_ask_limite_por_minuto_soma_as_sessoes_do_ip(mundo: Mundo) -> None:
    sa = mundo.criar_sessao()
    sb = mundo.criar_sessao()
    for segundo, sessao in ((1, sa), (2, sa), (3, sb)):
        mundo.relogio.set(T0 + timedelta(seconds=segundo))
        assert mundo.perguntar(sessao).status_code == 200
    mundo.relogio.set(T0 + timedelta(seconds=4))

    assert mundo.perguntar(sb, "Qual o prazo de entrega?").status_code == 429
    assert mundo.repo.sessoes[uuid.UUID(sb)].perguntas_respondidas == 1


def test_ask_limite_por_minuto_de_um_ip_nao_afeta_outro(mundo: Mundo) -> None:
    sessao_a = mundo.criar_sessao(IP_A)
    sessao_c = mundo.criar_sessao(IP_B)
    for segundo in (1, 2, 3):
        mundo.relogio.set(T0 + timedelta(seconds=segundo))
        mundo.perguntar(sessao_a)
    mundo.relogio.set(T0 + timedelta(seconds=4))

    resposta = mundo.perguntar(sessao_c, "Qual o prazo de entrega?", ip=IP_B)

    assert (resposta.status_code, resposta.json()["perguntas_restantes"]) == (200, 9)


def _perguntar_ate(mundo: Mundo, sessao_id: str, quantas: int) -> None:
    for _ in range(quantas):
        mundo.relogio.advance(timedelta(seconds=21))
        assert mundo.perguntar(sessao_id).status_code == 200


def test_ask_decima_pergunta_aviso_de_sessao_quando_o_ip_ainda_tem_sessao(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    _perguntar_ate(mundo, sessao_id, 9)
    mundo.relogio.advance(timedelta(seconds=21))

    resposta = mundo.perguntar(sessao_id)

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert (corpo["perguntas_restantes"], corpo["sessao_encerrada"]) == (0, True)
    assert (corpo["aviso_encerramento"], corpo["contato"]) == (M_LIMITE_SESSAO, None)
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].encerrada_em is not None


def test_ask_decima_pergunta_aviso_da_demo_na_ultima_sessao_do_ciclo(mundo: Mundo) -> None:
    mundo.criar_sessao()
    ultima = mundo.criar_sessao()
    _perguntar_ate(mundo, ultima, 9)
    mundo.relogio.advance(timedelta(seconds=21))

    corpo = mundo.perguntar(ultima).json()

    assert (corpo["sessao_encerrada"], corpo["aviso_encerramento"], corpo["contato"]) == (
        True,
        M_LIMITE_DEMO,
        CONTATO,
    )


def test_ask_a_11a_requisicao_na_sessao_encerrada_410(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    _perguntar_ate(mundo, sessao_id, 10)
    mundo.relogio.advance(timedelta(seconds=21))

    resposta = mundo.perguntar(sessao_id, "Como solicito reembolso?")

    assert resposta.status_code == 410
    assert resposta.json() == {"detail": M_EXPIROU}
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].perguntas_respondidas == 10


def test_ask_nao_encontrei_tambem_consome_pergunta(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    mundo.chat.ask.return_value = ChatResponse(
        resposta="Não encontrei uma resposta para sua pergunta. Tente reformular ou entre em contato com o suporte.",
        faq_item_id=None,
        categoria=None,
        sem_resposta=True,
        score=None,
    )

    corpo = mundo.perguntar(sessao_id, "Qual a velocidade de rotação de Júpiter?").json()

    assert (corpo["sem_resposta"], corpo["perguntas_restantes"]) == (True, 9)


def test_ask_falha_na_busca_devolve_reserva_e_responde_500(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    mundo.chat.ask.side_effect = RuntimeError("busca quebrou")

    resposta = mundo.perguntar(sessao_id)

    assert resposta.status_code == 500
    sessao = mundo.repo.sessoes[uuid.UUID(sessao_id)]
    assert (sessao.perguntas_respondidas, sessao.encerrada_em) == (0, None)


def test_ask_gancho_de_classificacao_roda_so_depois_do_limite_por_minuto_e_antes_da_busca(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    ordem: list[str] = []

    async def classificar(*args: object, **kwargs: object) -> None:
        ordem.append("classificar")

    async def buscar(*args: object, **kwargs: object) -> ChatResponse:
        ordem.append("buscar")
        return ChatResponse(resposta="ok", faq_item_id=1, categoria="Conta", sem_resposta=False, score=0.9)

    mundo.classificador.classificar.side_effect = classificar
    mundo.chat.ask.side_effect = buscar
    mundo.perguntar(sessao_id, "Como recupero minha senha?")

    assert ordem == ["classificar", "buscar"]
    pergunta, sessao = mundo.classificador.classificar.await_args.args
    assert pergunta == "Como recupero minha senha?"
    assert isinstance(sessao, SessaoChatInfo) and str(sessao.id) == sessao_id


def test_ask_gancho_nao_roda_quando_a_requisicao_e_recusada(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    for segundo in (1, 2, 3):
        mundo.relogio.set(T0 + timedelta(seconds=segundo))
        mundo.perguntar(sessao_id)
    chamadas = mundo.classificador.classificar.await_count
    mundo.relogio.set(T0 + timedelta(seconds=4))

    assert mundo.perguntar(sessao_id).status_code == 429
    assert mundo.perguntar(None).status_code == 410
    assert mundo.classificador.classificar.await_count == chamadas


def test_ask_modo_demo_isenta_o_slowapi(ligar_modo_demo, mundo: Mundo) -> None:
    # com os limites de F03 folgados, 12 perguntas num minuto passam: o 429 do slowapi (10/min) não vale na demo
    settings = ligar_modo_demo(DEMO_QUESTIONS_PER_MINUTE="100", DEMO_QUESTIONS_PER_SESSION="100")
    app.dependency_overrides[get_limites_demo_service] = lambda: montar_servico(mundo.repo, mundo.relogio, settings)
    sessao_id = mundo.criar_sessao()

    codigos = [mundo.perguntar(sessao_id).status_code for _ in range(12)]

    assert codigos == [200] * 12


def test_ask_o_ip_nunca_chega_ao_estado_gravado(mundo: Mundo) -> None:
    # Regra 4: depois de um fluxo completo, nenhum valor guardado contém o endereço
    sessao_id = mundo.criar_sessao()
    mundo.perguntar(sessao_id)
    mundo.criar_sessao()
    mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    guardado = repr((mundo.repo.ciclos, list(mundo.repo.sessoes.values()), mundo.repo.bloqueios, mundo.repo.mensagens))

    assert IP_A not in guardado
    assert HASH_A in guardado


# --- modo normal ----------------------------------------------------------------------------------------------------


def test_ask_fora_do_modo_demo_corpo_de_5_chaves_e_sem_sessao() -> None:
    chat = AsyncMock()
    chat.ask.return_value = ChatResponse(resposta="ok", faq_item_id=1, categoria="Conta", sem_resposta=False, score=0.9)
    app.dependency_overrides[get_chat_service] = lambda: chat

    resposta = TestClient(app).post("/api/chat/ask", json={"pergunta": "Como recupero minha senha?"})

    assert resposta.status_code == 200
    assert sorted(resposta.json()) == ["categoria", "faq_item_id", "resposta", "score", "sem_resposta"]


def test_ask_fora_do_modo_demo_ignora_sessao_id() -> None:
    chat = AsyncMock()
    chat.ask.return_value = ChatResponse(resposta="ok", faq_item_id=1, categoria="Conta", sem_resposta=False, score=0.9)
    app.dependency_overrides[get_chat_service] = lambda: chat

    resposta = TestClient(app).post(
        "/api/chat/ask", json={"pergunta": "Como recupero minha senha?", "sessao_id": str(uuid.uuid4())}
    )

    assert resposta.status_code == 200
    assert sorted(resposta.json()) == ["categoria", "faq_item_id", "resposta", "score", "sem_resposta"]
