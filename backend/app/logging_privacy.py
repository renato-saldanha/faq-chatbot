"""Privacidade no log de acesso do servidor (Regra 4, PRD §6 F03).

O uvicorn escreve o endereço do cliente em cada linha de `uvicorn.access`. Com `DEMO_MODE=1`, o filtro abaixo troca esse
endereço por `-` antes de o registro chegar a qualquer handler; o método, a rota e o status ficam.
"""

import logging

ENDERECO_REDIGIDO = "-"
LOGGER_DE_ACESSO = "uvicorn.access"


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
