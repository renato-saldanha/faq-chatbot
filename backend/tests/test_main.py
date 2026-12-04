import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import lifespan, unhandled_exception_handler


def _make_app_with_broken_route() -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(Exception, unhandled_exception_handler)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("falha inesperada")

    return app


def test_excecao_nao_tratada_retorna_500_com_detail_generico() -> None:
    client = TestClient(_make_app_with_broken_route(), raise_server_exceptions=False)

    response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Erro interno do servidor."}


AVISO = "OPENAI_API_KEY vazia: o chat vai operar no fallback fuzzy"


async def _subir(monkeypatch: pytest.MonkeyPatch, backend: str, chave: str) -> None:
    configuracao = SimpleNamespace(similarity_backend=backend, openai_api_key=chave)
    monkeypatch.setattr("app.main.get_settings", lambda: configuracao)
    async with lifespan(FastAPI()):
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["embedding", "hybrid"])
@pytest.mark.parametrize("chave", ["", "   "])
async def test_lifespan_avisa_chave_vazia(
    backend: str, chave: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        await _subir(monkeypatch, backend, chave)

    assert AVISO in caplog.text
    assert caplog.text.count(AVISO) == 1


@pytest.mark.asyncio
async def test_lifespan_sem_aviso_com_fuzzy(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        await _subir(monkeypatch, "fuzzy", "")

    assert AVISO not in caplog.text


@pytest.mark.asyncio
async def test_lifespan_sem_aviso_com_chave_preenchida(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        await _subir(monkeypatch, "embedding", "sk-test")

    assert AVISO not in caplog.text
