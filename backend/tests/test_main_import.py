"""A validação da demo roda na importação de `app.main` e registra a mensagem antes de propagar o erro."""

import importlib
import logging
import sys

import pytest

from app.config import DemoConfigError

MENSAGEM = "IP_HASH_SECRET é obrigatório com DEMO_MODE=1"


def _importar_main() -> None:
    sys.modules.pop("app.main", None)
    importlib.import_module("app.main")


@pytest.fixture(autouse=True)
def _restaurar_app_main():
    """Reimportar `app.main` troca o objeto `app`; devolve o original para os outros testes."""
    original = sys.modules.get("app.main")
    yield
    if original is not None:
        sys.modules["app.main"] = original


def test_importar_com_demo_sem_segredo_registra_o_erro_e_propaga(
    ligar_modo_demo, caplog: pytest.LogCaptureFixture
) -> None:
    ligar_modo_demo(IP_HASH_SECRET="")

    with caplog.at_level(logging.ERROR), pytest.raises(DemoConfigError, match=MENSAGEM):
        _importar_main()

    assert MENSAGEM in caplog.text


def test_importar_com_demo_e_segredo_instala_a_redacao_do_log(ligar_modo_demo) -> None:
    from app.logging_privacy import RedactClientAddressFilter

    logger = logging.getLogger("uvicorn.access")
    antes = list(logger.filters)
    ligar_modo_demo()
    try:
        _importar_main()

        assert sum(isinstance(f, RedactClientAddressFilter) for f in logger.filters) == 1
    finally:
        logger.filters[:] = antes


def test_importar_fora_da_demo_nao_instala_a_redacao(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings
    from app.logging_privacy import RedactClientAddressFilter

    monkeypatch.delenv("DEMO_MODE", raising=False)
    get_settings.cache_clear()
    logger = logging.getLogger("uvicorn.access")
    antes = list(logger.filters)
    try:
        _importar_main()

        assert not any(isinstance(f, RedactClientAddressFilter) for f in logger.filters)
    finally:
        logger.filters[:] = antes
        get_settings.cache_clear()
