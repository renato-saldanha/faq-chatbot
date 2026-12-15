"""A guarda do hash do IP nos logs (F04 C1, Regra 4) liga com `DEMO_MODE=1`, na importação de `app.main`.

Fora da demo não há hash de IP no banco, e o log de erro continua como sempre foi.
"""

import importlib
import logging
import sys
from collections.abc import Iterator

import pytest

MARCA_DA_GUARDA = "_redige_hash_do_ip"


def _importar_main() -> None:
    sys.modules.pop("app.main", None)
    importlib.import_module("app.main")


@pytest.fixture(autouse=True)
def _restaurar_estado_global() -> Iterator[None]:
    """Reimportar `app.main` troca o objeto `app`, liga o filtro do log de acesso e troca a fábrica de registros."""
    original_main = sys.modules.get("app.main")
    fabrica = logging.getLogRecordFactory()
    logging.setLogRecordFactory(logging.LogRecord)  # outros testes reimportam `app.main` com a demo e deixam a guarda
    acesso = logging.getLogger("uvicorn.access")
    filtros = list(acesso.filters)
    yield
    logging.setLogRecordFactory(fabrica)
    acesso.filters[:] = filtros
    if original_main is not None:
        sys.modules["app.main"] = original_main


def test_importar_com_demo_liga_a_guarda_do_hash_do_ip(ligar_modo_demo) -> None:
    ligar_modo_demo()
    assert not getattr(logging.getLogRecordFactory(), MARCA_DA_GUARDA, False)

    _importar_main()

    assert getattr(logging.getLogRecordFactory(), MARCA_DA_GUARDA, False) is True


def test_importar_fora_da_demo_nao_liga_a_guarda(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.delenv("DEMO_MODE", raising=False)
    get_settings.cache_clear()
    try:
        _importar_main()

        assert not getattr(logging.getLogRecordFactory(), MARCA_DA_GUARDA, False)
    finally:
        get_settings.cache_clear()
