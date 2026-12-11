import io
import logging
import random
from collections.abc import Iterator

import pytest

from app.logging_privacy import RedactClientAddressFilter, install_access_log_redaction

SEMENTE = 20261209
FORMATO_UVICORN = '%s - "%s %s HTTP/%s" %d'


def _registro(args: object) -> logging.LogRecord:
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, FORMATO_UVICORN, args, None)  # type: ignore[arg-type]


@pytest.fixture
def access_logger() -> Iterator[logging.Logger]:
    logger = logging.getLogger("uvicorn.access")
    filtros, handlers = list(logger.filters), list(logger.handlers)
    nivel, propagate = logger.level, logger.propagate
    logger.setLevel(logging.INFO)
    try:
        yield logger
    finally:
        logger.filters[:] = filtros
        logger.handlers[:] = handlers
        logger.setLevel(nivel)
        logger.propagate = propagate


def test_filtro_troca_endereco_do_cliente() -> None:
    registro = _registro(("203.0.113.7:0", "GET", "/health", "1.1", 200))

    assert RedactClientAddressFilter().filter(registro) is True
    texto = registro.getMessage()
    assert "203.0.113.7" not in texto
    assert "/health" in texto
    assert texto == '- - "GET /health HTTP/1.1" 200'


def test_filtro_nunca_deixa_o_endereco_passar_nem_barra_o_registro() -> None:
    # Regra 4, classe: qualquer endereço (IPv4, IPv6, com porta, lixo) no primeiro argumento sai do texto final.
    gerador = random.Random(SEMENTE)
    enderecos = [
        f"{gerador.randint(1, 223)}.{gerador.randint(0, 255)}.{gerador.randint(0, 255)}.{gerador.randint(1, 254)}"
        for _ in range(100)
    ]
    enderecos += ["2001:db8::1", "[2001:db8::7334]:443", "::1", "127.0.0.1:50321", "desconhecido", ""]
    for endereco in enderecos:
        registro = _registro((f"{endereco}:0", "POST", "/api/chat/ask", "1.1", 429))

        assert RedactClientAddressFilter().filter(registro) is True
        assert endereco not in registro.getMessage() or endereco == ""
        assert "/api/chat/ask" in registro.getMessage()


@pytest.mark.parametrize("args", [None, (), ("so-um-argumento",), ({"a": 1},), "texto", ("a", "b")])
def test_filtro_com_formato_inesperado_nao_levanta_erro(args: object) -> None:
    # destino: o log roda dentro da requisição; um filtro que levantasse derrubaria o atendimento
    registro = _registro(args)

    assert RedactClientAddressFilter().filter(registro) is True


def test_instalacao_poe_o_filtro_uma_unica_vez_e_o_log_sai_sem_ip(access_logger: logging.Logger) -> None:
    saida = io.StringIO()
    handler = logging.StreamHandler(saida)
    access_logger.handlers[:] = [handler]
    access_logger.propagate = False

    install_access_log_redaction()
    install_access_log_redaction()
    access_logger.info(FORMATO_UVICORN, "203.0.113.7:51000", "POST", "/api/chat/session", "1.1", 201)

    assert sum(isinstance(f, RedactClientAddressFilter) for f in access_logger.filters) == 1
    assert "203.0.113.7" not in saida.getvalue()
    assert "/api/chat/session" in saida.getvalue()


def test_sem_instalacao_o_log_de_acesso_mostra_o_endereco(access_logger: logging.Logger) -> None:
    # a prova de que o filtro é o que esconde: fora do modo demonstração o log fica como o uvicorn o escreve
    saida = io.StringIO()
    access_logger.handlers[:] = [logging.StreamHandler(saida)]
    access_logger.propagate = False

    access_logger.info(FORMATO_UVICORN, "203.0.113.7:51000", "GET", "/health", "1.1", 200)

    assert "203.0.113.7" in saida.getvalue()
