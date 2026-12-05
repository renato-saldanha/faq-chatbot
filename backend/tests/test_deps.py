from app.api import _deps
from app.services.embedding_generator import EmbeddingBatchGenerator


def test_get_openai_client_usa_timeout_curto_e_sem_novas_tentativas(monkeypatch) -> None:
    _deps.get_openai_client.cache_clear()
    monkeypatch.setattr(_deps, "get_settings", lambda: _FakeSettings())

    client = _deps.get_openai_client()

    assert client.max_retries == 0
    assert client.timeout == 10.0
    assert _deps.get_openai_client() is client
    _deps.get_openai_client.cache_clear()


def test_get_embedding_generator_usa_o_modelo_configurado_e_e_unico(monkeypatch) -> None:
    _deps.get_openai_client.cache_clear()
    _deps.get_embedding_generator.cache_clear()
    monkeypatch.setattr(_deps, "get_settings", lambda: _FakeSettings())

    generator = _deps.get_embedding_generator()

    assert isinstance(generator, EmbeddingBatchGenerator)
    assert generator._modelo == "modelo-x"
    assert _deps.get_embedding_generator() is generator
    _deps.get_openai_client.cache_clear()
    _deps.get_embedding_generator.cache_clear()


class _FakeSettings:
    openai_api_key = "sk-test"
    openai_model = "modelo-x"
