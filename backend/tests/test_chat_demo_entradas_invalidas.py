"""`POST /api/chat/ask` no modo demonstração com a classificação de F04 (contrato: HTTP API, itens API-*).

A rota, o classificador de verdade e os serviços de F03 e F04 rodam sobre repositórios em memória e o relógio
controlável; a busca é um dublê que registra as chamadas (Regra 7: entrada inválida nunca chega a ela). O Postgres de
verdade está em `tests/integration/test_entradas_invalidas_pg.py`.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from app.api.chat import (
    get_chat_service,
    get_classificador_entrada,
    get_entradas_invalidas_service,
    get_limites_demo_service,
)
from app.main import app
from app.models import FaqItem
from app.rate_limit import limiter
from app.services.chat_service import FALLBACK_MESSAGE, ChatResponse
from app.services.classificador_entrada import ClassificadorEntradasDemo
from app.services.clock import ControllableClock
from app.services.entradas_invalidas_service import EntradasInvalidasService
from app.services.similarity_service import normalize_text
from scripts.seed_faq import SEED
from tests.fakes.limites_demo_repository_fake import LimitesDemoRepositoryFalso, montar_servico
from tests.fakes.tentativas_invalidas_repository_fake import TentativasInvalidasRepositoryFalso

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
IP_A = "203.0.113.7"
IP_B = "198.51.100.9"
HASH_A = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
CONTATO = "ranalisesaldanha@gmail.com"
M_ENTENDER = (
    'Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: "Como cancelo minha conta?"'
)
M_REPETIDA = "Você acabou de enviar essa mesma pergunta. Tente escrever de outro jeito."
M_BLOQUEIO = (
    "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. "
    f"Para continuar a conversa ou saber mais sobre o projeto, escreva para {CONTATO}."
)
M_EXPIROU = "Sua conversa expirou. Recarregue a página para começar uma nova."
M_RAPIDO = "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo."
CAMPOS_DA_RESPOSTA = {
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
RESPOSTAS_DO_SEED = {normalize_text(p): r for _, _, itens in SEED for p, r in itens}


class BuscaDeSeed:
    """Dublê da busca: responde a pergunta exata do seed e "não encontrei" ao resto; registra cada chamada."""

    def __init__(self) -> None:
        self.chamadas: list[str] = []

    async def ask(self, pergunta: str) -> ChatResponse:
        self.chamadas.append(pergunta)
        resposta = RESPOSTAS_DO_SEED.get(normalize_text(pergunta))
        if resposta is None:
            return ChatResponse(
                resposta=FALLBACK_MESSAGE, faq_item_id=None, categoria=None, sem_resposta=True, score=None
            )
        return ChatResponse(resposta=resposta, faq_item_id=1, categoria="Conta", sem_resposta=False, score=1.0)


class RepositorioDeItensDoSeed:
    def __init__(self, itens: list[FaqItem]) -> None:
        self._itens = itens

    async def list_all(self, only_active: bool = True) -> list[FaqItem]:
        return [i for i in self._itens if i.ativo or not only_active]


@dataclass
class Mundo:
    client: TestClient
    repo: LimitesDemoRepositoryFalso
    tentativas: TentativasInvalidasRepositoryFalso
    relogio: ControllableClock
    busca: BuscaDeSeed

    def criar_sessao(self, ip: str = IP_A) -> str:
        resposta = self.client.post("/api/chat/session", headers={"X-Forwarded-For": ip})
        assert resposta.status_code == 201, resposta.text
        return str(resposta.json()["sessao_id"])

    def perguntar(self, sessao_id: str | None, pergunta: str, em: int | None = None, ip: str = IP_A) -> Response:
        if em is not None:
            self.relogio.set(T0 + timedelta(seconds=em))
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
    settings = ligar_modo_demo(DEMO_INVALID_ATTEMPTS_LIMIT="3")
    repo = LimitesDemoRepositoryFalso()
    tentativas = TentativasInvalidasRepositoryFalso(repo)
    relogio = ControllableClock(T0)
    busca = BuscaDeSeed()
    itens = [FaqItem(categoria_id=1, pergunta=p, resposta=r, ativo=True) for _, _, lista in SEED for p, r in lista]
    classificador = ClassificadorEntradasDemo(RepositorioDeItensDoSeed(itens))
    limites = montar_servico(repo, relogio, settings)
    entradas = EntradasInvalidasService(tentativas, limites, relogio, settings)  # type: ignore[arg-type]
    app.dependency_overrides[get_limites_demo_service] = lambda: limites
    app.dependency_overrides[get_entradas_invalidas_service] = lambda: entradas
    app.dependency_overrides[get_classificador_entrada] = lambda: classificador
    app.dependency_overrides[get_chat_service] = lambda: busca
    return Mundo(TestClient(app, raise_server_exceptions=False), repo, tentativas, relogio, busca)


def _tipos(mundo: Mundo, sessao_id: str) -> list[str]:
    return [t.tipo for t in mundo.tentativas.tentativas if str(t.sessao_id) == sessao_id]


# --- API-ORDER ----------------------------------------------------------------------------------------------------


def test_vazia_nao_chega_a_busca_nem_gera_interacao(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()

    resposta = mundo.perguntar(sessao_id, "😀😀😀", em=10)

    assert resposta.status_code == 200
    assert resposta.json()["invalida"] is True
    assert mundo.busca.chamadas == []
    assert _tipos(mundo, sessao_id) == ["vazia"]


def test_429_vem_antes_da_classificacao(mundo: Mundo) -> None:
    # API-ORDER-02
    sessao_id = mundo.criar_sessao()
    assert mundo.perguntar(sessao_id, "Qual o prazo de entrega?", em=0).status_code == 200
    assert mundo.perguntar(sessao_id, "😀😀😀", em=10).json()["invalida"] is True
    assert mundo.perguntar(sessao_id, "Como rastreio meu pedido?", em=20).status_code == 200

    resposta = mundo.perguntar(sessao_id, "😀😀", em=30)

    assert (resposta.status_code, resposta.json()) == (429, {"detail": M_RAPIDO})
    assert _tipos(mundo, sessao_id) == ["vazia"]
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].ultima_mensagem_normalizada == "como rastreio meu pedido"


def test_bloqueio_e_sessao_vem_antes_da_classificacao(mundo: Mundo) -> None:
    assert mundo.perguntar(None, "😀😀😀", em=1).status_code == 410
    assert mundo.perguntar(str(uuid.uuid4()), "😀😀😀", em=2).status_code == 410
    assert mundo.tentativas.tentativas == []


# --- API-EFFECT ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "mensagem", "tipo"),
    [
        ("😀😀😀", M_ENTENDER, "vazia"),
        ("COMO CANCELO MINHA CONTA!!!", M_REPETIDA, "repetida"),
        ("asudhasudhas", M_ENTENDER, "sem_sentido"),
    ],
)
def test_corpo_por_tipo(mundo: Mundo, texto: str, mensagem: str, tipo: str) -> None:
    sessao_id = mundo.criar_sessao()
    assert mundo.perguntar(sessao_id, "Como cancelo minha conta?", em=0).status_code == 200

    resposta = mundo.perguntar(sessao_id, texto, em=10)

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert (corpo["invalida"], corpo["sem_resposta"], corpo["resposta"]) == (True, True, mensagem)
    assert (corpo["faq_item_id"], corpo["categoria"], corpo["score"]) == (None, None, None)
    assert _tipos(mundo, sessao_id) == [tipo]


def test_nao_consome_pergunta_nem_cria_interacao(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    mundo.perguntar(sessao_id, "Como cancelo minha conta?", em=0)

    resposta = mundo.perguntar(sessao_id, "😀😀😀", em=10)

    corpo = resposta.json()
    assert (corpo["perguntas_restantes"], corpo["sessao_encerrada"]) == (9, False)
    assert (corpo["aviso_encerramento"], corpo["contato"]) == (None, None)
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].perguntas_respondidas == 1
    assert mundo.busca.chamadas == ["Como cancelo minha conta?"]


def test_a_tentativa_e_gravada_so_com_o_hash_a_hora_e_a_ultima_mensagem(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()

    mundo.perguntar(sessao_id, "asudhasudhas", em=10)

    (tentativa,) = mundo.tentativas.tentativas
    assert (str(tentativa.sessao_id), tentativa.ip_hash, tentativa.tipo) == (sessao_id, HASH_A, "sem_sentido")
    assert tentativa.criada_em == T0 + timedelta(seconds=10)
    assert IP_A not in repr(tentativa)
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].ultima_mensagem_normalizada == "asudhasudhas"


@pytest.mark.parametrize("anteriores", [0, 1])
def test_a_resposta_nunca_informa_a_contagem(mundo: Mundo, anteriores: int) -> None:
    sessao_id = mundo.criar_sessao()
    if anteriores:
        mundo.perguntar(sessao_id, "asudhasudhas", em=5)

    resposta = mundo.perguntar(sessao_id, "😀😀😀", em=10)

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert set(corpo) == CAMPOS_DA_RESPOSTA
    assert (corpo["resposta"], corpo["perguntas_restantes"]) == (M_ENTENDER, 10)


def test_pergunta_legitima_fora_da_base_recebe_o_nao_encontrei_normal(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()

    resposta = mundo.perguntar(sessao_id, "Vocês vendem carros usados?", em=10)

    corpo = resposta.json()
    assert (resposta.status_code, corpo["invalida"], corpo["sem_resposta"]) == (200, False, True)
    assert (corpo["resposta"], corpo["perguntas_restantes"]) == (FALLBACK_MESSAGE, 9)
    assert mundo.tentativas.tentativas == []


def test_resposta_valida_da_demo_traz_invalida_falso(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()

    corpo = mundo.perguntar(sessao_id, "Como cancelo minha conta?", em=0).json()

    assert corpo["invalida"] is False
    assert set(corpo) == CAMPOS_DA_RESPOSTA


# --- API-REPEAT ---------------------------------------------------------------------------------------------------


def test_a_primeira_mensagem_de_uma_sessao_nova_nao_e_repetida(mundo: Mundo) -> None:
    s1 = mundo.criar_sessao()
    mundo.perguntar(s1, "Como cancelo minha conta?", em=0)
    mundo.relogio.set(T0 + timedelta(seconds=5))
    s2 = mundo.criar_sessao()

    resposta = mundo.perguntar(s2, "Como cancelo minha conta?", em=10)

    corpo = resposta.json()
    assert (resposta.status_code, corpo["invalida"]) == (200, False)
    assert corpo["resposta"] == "Entre em contato pelo suporte para solicitar o encerramento do cadastro."
    assert corpo["perguntas_restantes"] == 9
    assert mundo.tentativas.tentativas == []


def test_texto_da_outra_sessao_nao_e_repetida(mundo: Mundo) -> None:
    s1, s2 = mundo.criar_sessao(), mundo.criar_sessao()
    mundo.perguntar(s2, "Como cancelo minha conta?", em=0)
    mundo.perguntar(s1, "Qual o prazo de entrega?", em=5)

    resposta = mundo.perguntar(s1, "como cancelo minha conta", em=10)

    assert resposta.json()["invalida"] is False
    assert mundo.tentativas.tentativas == []


def test_mensagem_recusada_com_429_nao_e_a_anterior(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    mundo.perguntar(sessao_id, "Qual o prazo de entrega?", em=0)
    mundo.perguntar(sessao_id, "Como rastreio meu pedido?", em=10)
    mundo.perguntar(sessao_id, "Como cancelo minha conta?", em=20)
    assert mundo.perguntar(sessao_id, "Posso parcelar minha compra?", em=30).status_code == 429

    resposta = mundo.perguntar(sessao_id, "Posso parcelar minha compra?", em=61)

    corpo = resposta.json()
    assert (resposta.status_code, corpo["invalida"]) == (200, False)
    assert corpo["resposta"] == "Sim, em até 12x no cartão de crédito."
    assert corpo["perguntas_restantes"] == 6


def test_a_pergunta_igual_a_anterior_valida_e_repetida(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    mundo.perguntar(sessao_id, "Como cancelo minha conta?", em=0)

    resposta = mundo.perguntar(sessao_id, "como cancelo minha conta", em=10)

    assert resposta.json()["resposta"] == M_REPETIDA
    assert mundo.busca.chamadas == ["Como cancelo minha conta?"]


# --- API-BLOCK ----------------------------------------------------------------------------------------------------


def test_a_3a_entrada_invalida_da_sessao_bloqueia_o_ip(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    assert mundo.perguntar(sessao_id, "😀😀😀", em=0).json()["invalida"] is True
    assert mundo.perguntar(sessao_id, "asudhasudhas", em=20).json()["invalida"] is True

    resposta = mundo.perguntar(sessao_id, "kkkkkkkk", em=40)

    assert resposta.status_code == 403
    assert resposta.json() == {"bloqueado": True, "mensagem": M_BLOQUEIO, "contato": CONTATO}
    (bloqueio,) = mundo.repo.bloqueios
    assert (bloqueio.ip_hash, bloqueio.motivo) == (HASH_A, "entradas_invalidas")
    assert (bloqueio.inicio, bloqueio.fim) == (T0 + timedelta(seconds=40), T0 + timedelta(seconds=40, days=7))
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].encerrada_em == T0 + timedelta(seconds=40)
    assert _tipos(mundo, sessao_id) == ["vazia", "sem_sentido", "sem_sentido"]


def test_a_mensagem_de_bloqueio_nao_da_prazo(mundo: Mundo) -> None:
    # Regra 6
    sessao_id = mundo.criar_sessao()
    for segundo, texto in enumerate(("😀😀😀", "asudhasudhas", "kkkkkkkk")):
        resposta = mundo.perguntar(sessao_id, texto, em=segundo * 20)

    assert set(resposta.json()) == {"bloqueado", "mensagem", "contato"}
    assert not any(c.isdigit() for c in resposta.json()["mensagem"])


def test_a_contagem_e_por_sessao_nao_por_sequencia(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    mundo.perguntar(sessao_id, "😀😀😀", em=0)
    mundo.perguntar(sessao_id, "asudhasudhas", em=10)
    assert mundo.perguntar(sessao_id, "Como cancelo minha conta?", em=20).json()["invalida"] is False

    resposta = mundo.perguntar(sessao_id, "kkkkkkkk", em=61)

    assert resposta.status_code == 403
    assert resposta.json()["mensagem"] == M_BLOQUEIO
    assert [b.motivo for b in mundo.repo.bloqueios] == ["entradas_invalidas"]
    assert len(_tipos(mundo, sessao_id)) == 3


def test_a_contagem_e_por_sessao_nao_por_ip(mundo: Mundo) -> None:
    s1 = mundo.criar_sessao()
    mundo.perguntar(s1, "😀😀😀", em=0)
    mundo.perguntar(s1, "asudhasudhas", em=10)
    mundo.relogio.set(T0 + timedelta(seconds=15))
    s2 = mundo.criar_sessao()

    resposta = mundo.perguntar(s2, "kkkkkkkk", em=20)

    assert (resposta.status_code, resposta.json()["invalida"]) == (200, True)
    assert mundo.repo.bloqueios == []
    assert len(_tipos(mundo, s2)) == 1


def test_depois_do_bloqueio_a_criacao_de_sessao_do_mesmo_ip_responde_403(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    for segundo, texto in ((0, "😀😀😀"), (20, "asudhasudhas"), (40, "kkkkkkkk")):
        mundo.perguntar(sessao_id, texto, em=segundo)
    mundo.relogio.set(T0 + timedelta(seconds=50))

    resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 403
    assert resposta.json() == {"bloqueado": True, "mensagem": M_BLOQUEIO, "contato": CONTATO}
    assert len(mundo.repo.bloqueios) == 1 and len(mundo.repo.sessoes) == 1


def test_o_bloqueio_de_um_ip_nao_atinge_outro(mundo: Mundo) -> None:
    sessao_id = mundo.criar_sessao()
    for segundo, texto in ((0, "😀😀😀"), (20, "asudhasudhas"), (40, "kkkkkkkk")):
        mundo.perguntar(sessao_id, texto, em=segundo)

    assert mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_B}).status_code == 201


# --- API-FAIL -----------------------------------------------------------------------------------------------------


def _duas_invalidas(mundo: Mundo) -> str:
    sessao_id = mundo.criar_sessao()
    mundo.perguntar(sessao_id, "😀😀😀", em=0)
    mundo.perguntar(sessao_id, "asudhasudhas", em=10)
    return sessao_id


def test_falha_ao_gravar_entrega_a_reescrita_e_nao_conta(mundo: Mundo, caplog: pytest.LogCaptureFixture) -> None:
    sessao_id = _duas_invalidas(mundo)
    mundo.tentativas.erro_ao_registrar = OSError("conexão perdida")

    with caplog.at_level(logging.DEBUG):
        resposta = mundo.perguntar(sessao_id, "kkkkkkkk", em=20)

    corpo = resposta.json()
    assert (resposta.status_code, corpo["invalida"], corpo["resposta"]) == (200, True, M_ENTENDER)
    assert len(_tipos(mundo, sessao_id)) == 2
    assert mundo.repo.bloqueios == []
    assert "Falha ao registrar tentativa inválida" in caplog.text
    assert IP_A not in caplog.text and HASH_A not in caplog.text


def test_falha_da_operacao_de_bloqueio_encerra_a_sessao_com_410(mundo: Mundo, caplog: pytest.LogCaptureFixture) -> None:
    sessao_id = _duas_invalidas(mundo)
    mundo.repo.erro_ao_travar_sessoes = OSError("conexão perdida")

    with caplog.at_level(logging.DEBUG):
        resposta = mundo.perguntar(sessao_id, "kkkkkkkk", em=20)

    assert (resposta.status_code, resposta.json()) == (410, {"detail": M_EXPIROU})
    assert mundo.repo.sessoes[uuid.UUID(sessao_id)].encerrada_em is not None
    assert mundo.repo.bloqueios == []
    assert "Falha ao bloquear IP" in caplog.text
    assert IP_A not in caplog.text and HASH_A not in caplog.text


def test_depois_da_falha_do_bloqueio_a_criacao_de_sessao_segue_as_regras_da_f03(mundo: Mundo) -> None:
    sessao_id = _duas_invalidas(mundo)
    mundo.repo.erro_ao_travar_sessoes = OSError("conexão perdida")
    assert mundo.perguntar(sessao_id, "kkkkkkkk", em=20).status_code == 410
    mundo.repo.erro_ao_travar_sessoes = None
    mundo.relogio.set(T0 + timedelta(seconds=30))

    resposta = mundo.client.post("/api/chat/session", headers={"X-Forwarded-For": IP_A})

    assert resposta.status_code == 201
    assert resposta.json()["perguntas_restantes"] == 10
    assert mundo.repo.bloqueios == []


# --- fora do modo demonstração ------------------------------------------------------------------------------------


def test_fora_do_modo_demo_nada_muda(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.delenv("DEMO_MODE", raising=False)
    get_settings.cache_clear()
    busca = BuscaDeSeed()

    class ClassificadorQueNaoPodeRodar:
        async def classificar(self, *args: object) -> None:
            raise AssertionError("fora da demo ninguém classifica")

    app.dependency_overrides[get_chat_service] = lambda: busca
    app.dependency_overrides[get_classificador_entrada] = lambda: ClassificadorQueNaoPodeRodar()
    try:
        resposta = TestClient(app).post("/api/chat/ask", json={"pergunta": "😀😀😀"})
    finally:
        get_settings.cache_clear()

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert (corpo["sem_resposta"], corpo["resposta"]) == (True, FALLBACK_MESSAGE)
    assert "invalida" not in corpo
    assert busca.chamadas == ["😀😀😀"]
