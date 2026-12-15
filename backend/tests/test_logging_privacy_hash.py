"""Regra 4, classe: nenhuma linha de log, com ou sem pilha, leva o hash do IP (zona vermelha, F04 C1).

O hash chega ao log por onde o código não escreve: a mensagem do erro do Postgres (`DETAIL: Failing row contains (...)`)
entra na pilha de qualquer `logger.*(..., exc_info=True)`. A guarda fica na fábrica de registros, e não em cada ponto de
log, para valer também para o log do uvicorn e para pontos que ainda vão existir. Entrada hostil gerada com semente
fixa; a falha da própria guarda vale como destino que falha.
"""

import io
import logging
import random
import re
from collections.abc import Iterator
from types import TracebackType

import pytest

from app.logging_privacy import install_ip_hash_redaction

SEMENTE = 20261214
HEX = "0123456789abcdef"


@pytest.fixture
def fabrica_original() -> Iterator[object]:
    """Devolve a fábrica de registros do processo ao que era, para a guarda não vazar para outros testes."""
    original = logging.getLogRecordFactory()
    logging.setLogRecordFactory(logging.LogRecord)  # outros testes reimportam `app.main` com a demo e deixam a guarda
    yield original
    logging.setLogRecordFactory(original)


@pytest.fixture
def saida(fabrica_original: object) -> Iterator[tuple[logging.Logger, io.StringIO]]:
    """Um logger próprio com handler de formatação padrão: o que o handler escreve é o que o log guarda."""
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    logger = logging.getLogger("teste.hash_do_ip")
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    yield logger, buffer
    logger.handlers[:] = []


def _hash(gerador: random.Random) -> str:
    maiusculo = gerador.random() < 0.3
    texto = "".join(gerador.choice(HEX) for _ in range(64))
    return texto.upper() if maiusculo else texto


def _erro_do_driver(hash_do_ip: str) -> Exception:
    """O texto do asyncpg para uma linha recusada por CHECK: o Postgres lista os valores da linha."""
    return RuntimeError(
        f'new row for relation "tentativa_invalida" violates check constraint "ck"\n'
        f"DETAIL:  Failing row contains (1, 7c9f0a1e-0000-4000-8000-000000000000, {hash_do_ip}, sem_sentido)."
    )


def test_sem_a_guarda_o_hash_do_erro_do_driver_chega_ao_log(saida: tuple[logging.Logger, io.StringIO]) -> None:
    # controle negativo: prova que o cenário do teste é o vazamento real e não um erro sintético inofensivo
    logger, buffer = saida
    hash_do_ip = _hash(random.Random(SEMENTE))

    try:
        raise _erro_do_driver(hash_do_ip)
    except RuntimeError:
        logger.error("Falha ao registrar tentativa inválida", exc_info=True)

    assert hash_do_ip in buffer.getvalue()


def test_a_pilha_do_erro_do_driver_sai_sem_o_hash_e_mantem_o_diagnostico(
    saida: tuple[logging.Logger, io.StringIO],
) -> None:
    logger, buffer = saida
    install_ip_hash_redaction()
    gerador = random.Random(SEMENTE)

    for _ in range(100):
        hash_do_ip = _hash(gerador)
        buffer.truncate(0)
        buffer.seek(0)
        try:
            raise _erro_do_driver(hash_do_ip)
        except RuntimeError:
            logger.error("Falha ao registrar tentativa inválida", exc_info=True)

        log = buffer.getvalue()
        assert hash_do_ip not in log
        assert hash_do_ip.lower() not in log.lower()
        assert "Traceback (most recent call last)" in log  # a pilha continua no log
        assert "violates check constraint" in log  # o motivo do erro também
        assert "Falha ao registrar tentativa inválida" in log


def test_o_hash_sai_de_todo_lugar_do_registro(saida: tuple[logging.Logger, io.StringIO]) -> None:
    # mensagem, argumentos, causa encadeada, contexto implícito, erro do erro e pilha pedida (`stack_info`)
    logger, buffer = saida
    install_ip_hash_redaction()
    gerador = random.Random(SEMENTE + 1)

    for _ in range(100):
        h1, h2, h3, h4 = (_hash(gerador) for _ in range(4))
        buffer.truncate(0)
        buffer.seek(0)
        try:
            try:
                raise _erro_do_driver(h1)
            except RuntimeError as causa:
                raise ValueError(f"outro erro com {h2}") from causa
        except ValueError:
            logger.error("falha com %s e %s", h3, "texto", exc_info=True, stack_info=True)
        logger.warning("hash solto %s no texto", h4)
        logger.info("sem argumentos %s", h4.lower())

        log = buffer.getvalue()
        for hash_do_ip in (h1, h2, h3, h4):
            assert hash_do_ip not in log
            assert hash_do_ip.lower() not in log.lower()
        assert "falha com" in log and "texto" in log
        assert "The above exception was the direct cause" in log


def test_texto_sem_hash_passa_intacto(saida: tuple[logging.Logger, io.StringIO]) -> None:
    logger, buffer = saida
    install_ip_hash_redaction()
    uuid_e_sha_curto = "sessao 7c9f0a1e-0000-4000-8000-000000000000 commit 8c21d3b28a10a6f4 porta 55471"

    logger.info("%s", uuid_e_sha_curto)

    assert uuid_e_sha_curto in buffer.getvalue()


def test_a_instalacao_e_idempotente(fabrica_original: object) -> None:
    install_ip_hash_redaction()
    primeira = logging.getLogRecordFactory()
    install_ip_hash_redaction()

    assert logging.getLogRecordFactory() is primeira
    assert primeira is not fabrica_original


def test_se_a_guarda_falhar_o_registro_sai_sem_o_texto_original_e_o_chamador_nao_quebra(
    saida: tuple[logging.Logger, io.StringIO],
) -> None:
    # destino que falha: argumentos que não formatam fazem o `getMessage` levantar dentro da guarda; o log roda
    # dentro da requisição e não pode derrubá-la, e o texto original (que pode ter o hash) não pode sair
    logger, buffer = saida
    install_ip_hash_redaction()
    hash_do_ip = _hash(random.Random(SEMENTE + 2))

    logger.error("valor %d com " + hash_do_ip, "não é número", exc_info=_erro_do_driver_com_pilha(hash_do_ip))

    log = buffer.getvalue()
    assert hash_do_ip not in log
    assert "registro omitido" in log  # a falha da guarda fica visível no log, e nada do texto original sai


def _erro_do_driver_com_pilha(hash_do_ip: str) -> tuple[type[BaseException], BaseException, TracebackType | None]:
    try:
        raise _erro_do_driver(hash_do_ip)
    except RuntimeError as erro:
        return type(erro), erro, erro.__traceback__


def test_entrada_hostil_com_semente_fixa_nunca_deixa_o_hash_passar(saida: tuple[logging.Logger, io.StringIO]) -> None:
    # hash colado a texto, quebrado por separadores, repetido, junto de UUID, em maiúsculas e em 128 hexadecimais
    logger, buffer = saida
    install_ip_hash_redaction()
    gerador = random.Random(SEMENTE + 3)
    padrao = re.compile(r"[0-9a-fA-F]{64}")

    for _ in range(300):
        partes = [
            _hash(gerador) if gerador.random() < 0.6 else gerador.choice(["", " ", "-", "=(", "[", "x", "\n"])
            for _ in range(gerador.randint(1, 6))
        ]
        texto = "".join(partes)
        buffer.truncate(0)
        buffer.seek(0)
        try:
            raise RuntimeError(texto)
        except RuntimeError:
            logger.error("falha %s", texto, exc_info=True)

        assert padrao.search(buffer.getvalue()) is None


def test_registro_sem_hash_fica_intacto_e_o_formatador_do_uvicorn_ainda_le_os_argumentos(
    fabrica_original: object,
) -> None:
    # o log de acesso do uvicorn desempacota `record.args`; trocá-los quebraria a linha de log (e o filtro do endereço)
    from uvicorn.logging import AccessFormatter

    install_ip_hash_redaction()
    argumentos = ("127.0.0.1:50321", "POST", "/api/chat/ask", "1.1", 200)

    registro = logging.getLogRecordFactory()(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', argumentos, None
    )

    assert registro.args == argumentos
    assert "POST /api/chat/ask" in AccessFormatter(use_colors=False).format(registro)
