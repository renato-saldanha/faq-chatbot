import logging
import random
import socket
import threading
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from openai import AsyncOpenAI

from app.services import answer_verifier
from app.services.answer_verifier import AnswerVerifier

MODELO = "gpt-4.1-mini"
PERGUNTA = "Quanto tempo leva pra entregar?"
ITEM = "Qual o prazo de entrega?"
RESPOSTA = "O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região."
MENSAGEM_DE_FALHA = "Falha na confirmação da resposta, respondendo não encontrei:"

# Oráculo escrito à mão a partir da spec (seção 5.8), sem ler as constantes do módulo.
SISTEMA_ESPERADO = (
    "Você confere as respostas de um chatbot de FAQ de uma loja online. Você recebe a mensagem de um cliente e um "
    "item do FAQ, com pergunta e resposta. Responda só SIM se a resposta do item responde ao que o cliente quer "
    "saber, ou só NAO se não responde, inclusive quando o item é do mesmo assunto mas não cobre o que foi perguntado."
)
USUARIO_ESPERADO = (
    f"Mensagem do cliente: {PERGUNTA}\n\nItem do FAQ\nPergunta: {ITEM}\nResposta: {RESPOSTA}\n\n"
    "A resposta do item responde ao que o cliente quer saber? Responda SIM ou NAO."
)

# Pedaços das respostas hostis: o que um modelo poderia devolver em vez de só SIM ou NAO, mais ruído.
_PEDACOS = ["SIM", "sim", "Sim", "S", "IM", "NAO", "NÃO", "não", "SIMPLES", "TALVEZ", "Sim, responde", ".", "!", "?"]
_ESPACOS = ["", " ", "  ", "\n", "\t", " ", "\r\n"]


def _conteudo_hostil(rng: random.Random) -> str:
    partes = [rng.choice(_ESPACOS)]
    for _ in range(rng.randint(0, 3)):
        partes.append(rng.choice(_PEDACOS))
        partes.append(rng.choice(_ESPACOS))
    return "".join(partes)


class _ClienteFalso:
    """Cliente da OpenAI escrito à mão: devolve o conteúdo programado e guarda os argumentos de cada chamada."""

    def __init__(self, resposta: Any) -> None:
        self.resposta = resposta
        self.chamadas: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        self.chamadas.append(kwargs)
        return self.resposta


def _resposta_com(conteudo: str | None) -> SimpleNamespace:
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=conteudo))])


def _verificador_falso(conteudo: str | None) -> tuple[AnswerVerifier, _ClienteFalso]:
    cliente = _ClienteFalso(_resposta_com(conteudo))
    return AnswerVerifier(cliente, MODELO), cliente  # type: ignore[arg-type]


def _cliente_real(base_url: str) -> AsyncOpenAI:
    # Como o cliente de produção (app/api/_deps.py): timeout de 10 s e nenhuma nova tentativa.
    return AsyncOpenAI(api_key="sk-test-stub", base_url=base_url, timeout=10.0, max_retries=0)


@pytest.fixture
def servidor_que_desconecta() -> Iterator[SimpleNamespace]:
    """Aceita a conexão e a fecha sem responder (erro de rede); conta as conexões recebidas."""
    escuta = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    escuta.bind(("127.0.0.1", 0))
    escuta.listen()
    estado = SimpleNamespace(conexoes=0, base_url=f"http://127.0.0.1:{escuta.getsockname()[1]}/v1")
    parar = threading.Event()

    def atender() -> None:
        escuta.settimeout(0.05)
        while not parar.is_set():
            try:
                conexao, _ = escuta.accept()
            except (TimeoutError, OSError):
                continue
            estado.conexoes += 1
            conexao.recv(65536)
            conexao.close()

    thread = threading.Thread(target=atender, daemon=True)
    thread.start()
    yield estado
    parar.set()
    thread.join(timeout=2)
    escuta.close()


@pytest.mark.asyncio
async def test_envia_modelo_temperatura_tokens_e_prompts(stub_factory) -> None:
    stub = stub_factory()
    verificador = AnswerVerifier(_cliente_real(stub.base_url), MODELO)

    assert await verificador.verify(PERGUNTA, ITEM, RESPOSTA) is True

    assert stub.requests() == []
    [linha] = stub.confirmations()
    assert linha["model"] == MODELO
    assert linha["temperature"] == 0
    assert linha["max_tokens"] == 3
    assert linha["messages"] == [
        {"role": "system", "content": SISTEMA_ESPERADO},
        {"role": "user", "content": USUARIO_ESPERADO},
    ]


@pytest.mark.asyncio
async def test_respostas_hostis_com_semente_fixa() -> None:
    rng = random.Random(20261205)
    conteudos = [_conteudo_hostil(rng) for _ in range(500)] + ["SIM", " sim\n", "NAO", "TALVEZ", "SIM.", ""]
    assert sum(c.strip().upper() == "SIM" for c in conteudos) >= 20, "a amostra precisa ter confirmações"

    for conteudo in conteudos:
        verificador, _ = _verificador_falso(conteudo)
        # Definição do PRD §6 F01: só SIM (sem diferença de caixa nem espaços em volta) confirma.
        assert await verificador.verify(PERGUNTA, ITEM, RESPOSTA) is (conteudo.strip().upper() == "SIM"), repr(conteudo)


@pytest.mark.asyncio
async def test_chama_o_cliente_com_o_timeout_e_o_modelo() -> None:
    verificador, cliente = _verificador_falso("SIM")

    await verificador.verify(PERGUNTA, ITEM, RESPOSTA)

    [chamada] = cliente.chamadas
    assert chamada["model"] == MODELO
    assert chamada["timeout"] == 5.0
    assert chamada["temperature"] == 0
    assert chamada["max_tokens"] == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("resposta", [_resposta_com(None), SimpleNamespace(choices=[])], ids=["nulo", "sem-choices"])
async def test_conteudo_nulo_ou_sem_choices(resposta: Any) -> None:
    verificador = AnswerVerifier(_ClienteFalso(resposta), MODELO)  # type: ignore[arg-type]

    assert await verificador.verify(PERGUNTA, ITEM, RESPOSTA) is False


def _avisos(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "motivo"),
    [
        (429, "RateLimitError (HTTP 429)"),
        (401, "AuthenticationError (HTTP 401)"),
        (403, "PermissionDeniedError (HTTP 403)"),
        (404, "NotFoundError (HTTP 404)"),
        (500, "InternalServerError (HTTP 500)"),
    ],
)
async def test_falhas_da_api_dao_false_e_logam_tipo_e_status(
    stub_factory, caplog: pytest.LogCaptureFixture, status: int, motivo: str
) -> None:
    stub = stub_factory(confirm_fail_status=status, confirm_fail_code="insufficient_quota")
    verificador = AnswerVerifier(_cliente_real(stub.base_url), MODELO)

    with caplog.at_level(logging.WARNING, logger=answer_verifier.__name__):
        assert await verificador.verify(PERGUNTA, ITEM, RESPOSTA) is False

    assert len(stub.confirmations()) == 1
    assert _avisos(caplog) == [f"{MENSAGEM_DE_FALHA} {motivo}"]
    assert "simulated failure" not in caplog.text


@pytest.mark.asyncio
async def test_desconexao_da_false_e_loga_o_tipo(
    servidor_que_desconecta: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    verificador = AnswerVerifier(_cliente_real(servidor_que_desconecta.base_url), MODELO)

    with caplog.at_level(logging.WARNING, logger=answer_verifier.__name__):
        assert await verificador.verify(PERGUNTA, ITEM, RESPOSTA) is False

    assert servidor_que_desconecta.conexoes == 1
    assert _avisos(caplog) == [f"{MENSAGEM_DE_FALHA} APIConnectionError"]


@pytest.mark.asyncio
async def test_timeout_por_chamada(
    stub_factory, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    espera = 1.0
    stub = stub_factory(confirm_delay=espera)
    monkeypatch.setattr(answer_verifier, "VERIFICATION_TIMEOUT_SECONDS", 0.2)
    verificador = AnswerVerifier(_cliente_real(stub.base_url), MODELO)

    inicio = time.monotonic()
    with caplog.at_level(logging.WARNING, logger=answer_verifier.__name__):
        confirmado = await verificador.verify(PERGUNTA, ITEM, RESPOSTA)
    decorrido = time.monotonic() - inicio

    assert confirmado is False
    assert decorrido < espera
    assert _avisos(caplog) == [f"{MENSAGEM_DE_FALHA} APITimeoutError"]
    prazo = time.monotonic() + 3.0
    while not stub.confirmations() and time.monotonic() < prazo:
        time.sleep(0.05)
    assert [linha["status"] for linha in stub.confirmations()] == ["timeout"]


class _HandlerQueFalha(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        raise RuntimeError("destino do log fora do ar")


@pytest.mark.asyncio
async def test_falha_do_destino_do_log(stub_factory, capsys: pytest.CaptureFixture[str]) -> None:
    stub = stub_factory(confirm_fail_status=429, confirm_fail_code="insufficient_quota")
    verificador = AnswerVerifier(_cliente_real(stub.base_url), MODELO)
    logger = logging.getLogger(answer_verifier.__name__)
    handler = _HandlerQueFalha()
    logger.addHandler(handler)
    try:
        assert await verificador.verify(PERGUNTA, ITEM, RESPOSTA) is False
    finally:
        logger.removeHandler(handler)

    erro = capsys.readouterr().err
    assert f"{MENSAGEM_DE_FALHA} RateLimitError (HTTP 429)" in erro
    assert "simulated failure" not in erro
