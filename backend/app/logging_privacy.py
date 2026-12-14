"""Privacidade nos logs do servidor (Regra 4, PRD §6 F03 e F04).

O uvicorn escreve o endereço do cliente em cada linha de `uvicorn.access`. Com `DEMO_MODE=1`, o filtro abaixo troca esse
endereço por `-` antes de o registro chegar a qualquer handler; o método, a rota e o status ficam.

O hash do IP também pode chegar ao log por onde o código não escreve: a mensagem de erro do Postgres lista a linha
recusada (`DETAIL: Failing row contains (...)`), e ela entra na pilha de qualquer `logger.*(..., exc_info=True)`. Com
`DEMO_MODE=1`, `install_ip_hash_redaction` troca o hash por `[hash-redigido]` em todo registro, e a pilha segue no log.
"""

import logging
import re
from typing import Any

ENDERECO_REDIGIDO = "-"
LOGGER_DE_ACESSO = "uvicorn.access"
# O banco guarda `HMAC-SHA256(IP_HASH_SECRET, ip)` em 64 hexadecimais (Regra 4). Qualquer sequência desse tamanho sai do
# log, em minúsculas ou maiúsculas, mesmo colada a outros caracteres.
PADRAO_DE_HASH_DO_IP = re.compile(r"[0-9a-fA-F]{64}")
HASH_REDIGIDO = "[hash-redigido]"
REGISTRO_OMITIDO = "[registro omitido: falha ao redigir o hash do IP]"
MARCA_DA_GUARDA = "_redige_hash_do_ip"


class RedactClientAddressFilter(logging.Filter):
    """Troca o 1º argumento do registro (o endereço do cliente no formato do uvicorn) por `-`.

    Nunca levanta e nunca descarta o registro: o log roda dentro da requisição, e um filtro que falhasse derrubaria
    o atendimento. Um registro sem argumentos em tupla não traz o endereço nesse formato e passa como está.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        argumentos = record.args
        if isinstance(argumentos, tuple) and argumentos:
            record.args = (ENDERECO_REDIGIDO, *argumentos[1:])
        return True


def install_access_log_redaction() -> None:
    """Instala o filtro no log de acesso, uma única vez, mesmo se chamada de novo."""
    logger = logging.getLogger(LOGGER_DE_ACESSO)
    if not any(isinstance(f, RedactClientAddressFilter) for f in logger.filters):
        logger.addFilter(RedactClientAddressFilter())


def _redigir(texto: str) -> str:
    return PADRAO_DE_HASH_DO_IP.sub(HASH_REDIGIDO, texto)


def _redigir_registro(registro: logging.LogRecord) -> None:
    """Troca o hash na mensagem, nos argumentos, na pilha e na pilha pedida; o resto do registro fica como está."""
    mensagem = registro.getMessage()
    redigida = _redigir(mensagem)
    if redigida != mensagem:
        # só então os argumentos saem: o formatador do uvicorn lê `args` do log de acesso e quebraria sem eles
        registro.msg = redigida
        registro.args = ()
    if registro.exc_info is not None and registro.exc_info[0] is not None:
        # o `Formatter` usa `exc_text` quando ele existe; sem `exc_info`, nada renderiza a pilha original de novo
        registro.exc_text = _redigir(logging.Formatter().formatException(registro.exc_info))
    elif registro.exc_text:
        registro.exc_text = _redigir(registro.exc_text)
    registro.exc_info = None
    if registro.stack_info:
        registro.stack_info = _redigir(registro.stack_info)


def install_ip_hash_redaction() -> None:
    """Instala a guarda na fábrica de registros do processo, uma única vez, mesmo se chamada de novo.

    Roda na criação do registro, antes de qualquer handler (o do uvicorn, o da Vercel, o do teste), então vale para todo
    logger, também para pontos de log que ainda vão existir. Nunca levanta: se a redação falhar, o registro sai sem o
    texto original (fecha por padrão), porque o log roda dentro da requisição e um erro aqui a derrubaria.
    """
    anterior = logging.getLogRecordFactory()
    if getattr(anterior, MARCA_DA_GUARDA, False):
        return

    def fabrica(*args: Any, **kwargs: Any) -> logging.LogRecord:
        registro = anterior(*args, **kwargs)
        try:
            _redigir_registro(registro)
        except Exception:
            registro.msg = REGISTRO_OMITIDO
            registro.args = ()
            registro.exc_info = None
            registro.exc_text = None
            registro.stack_info = None
        return registro

    setattr(fabrica, MARCA_DA_GUARDA, True)
    logging.setLogRecordFactory(fabrica)
