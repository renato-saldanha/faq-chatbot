from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.api import chat
from app.services.similarity_service import (
    ConfirmingSimilarityService,
    EmbeddingSimilarityService,
    FallbackSimilarityService,
    FuzzySimilarityService,
    HybridSimilarityService,
)


@pytest.fixture(autouse=True)
def _limpar_cache():
    chat.get_similarity_service.cache_clear()
    yield
    chat.get_similarity_service.cache_clear()


def _configurar(
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    chave: str = "sk-test",
    limiar: float = 0.55,
    limiar_fallback: float = 0.72,
    limiar_direto: float = 0.70,
) -> MagicMock:
    configuracao = SimpleNamespace(
        similarity_backend=backend,
        similarity_threshold=limiar,
        fallback_similarity_threshold=limiar_fallback,
        direct_answer_threshold=limiar_direto,
        openai_api_key=chave,
    )
    monkeypatch.setattr(chat, "get_settings", lambda: configuracao)
    gerador = MagicMock(name="gerador")
    fabrica = MagicMock(return_value=gerador)
    monkeypatch.setattr(chat, "get_embedding_generator", fabrica)
    fabrica_do_verificador = MagicMock(return_value=MagicMock(name="verificador"))
    monkeypatch.setattr(chat, "get_answer_verifier", fabrica_do_verificador)
    fabrica.verificador = fabrica_do_verificador
    return fabrica


def test_fuzzy_usa_similarity_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    fabrica = _configurar(monkeypatch, "fuzzy", limiar=0.65, limiar_fallback=0.72)

    service = chat.get_similarity_service()

    assert isinstance(service, FuzzySimilarityService)
    assert service._threshold == 0.65
    fabrica.assert_not_called()
    fabrica.verificador.assert_not_called()


def test_embedding_com_chave_confirma_e_usa_fallback_072(monkeypatch: pytest.MonkeyPatch) -> None:
    fabrica = _configurar(monkeypatch, "embedding")

    service = chat.get_similarity_service()

    assert isinstance(service, FallbackSimilarityService)
    assert isinstance(service._primary, ConfirmingSimilarityService)
    assert isinstance(service._primary._primary, EmbeddingSimilarityService)
    assert service._primary._verifier is fabrica.verificador.return_value
    assert service._primary._direct_answer_threshold == 0.70
    assert service._fuzzy._threshold == 0.72


def test_hybrid_com_chave_confirma_e_usa_fallback_072(monkeypatch: pytest.MonkeyPatch) -> None:
    fabrica = _configurar(monkeypatch, "hybrid", limiar=0.55)

    service = chat.get_similarity_service()

    assert isinstance(service, FallbackSimilarityService)
    assert isinstance(service._primary, ConfirmingSimilarityService)
    assert isinstance(service._primary._primary, HybridSimilarityService)
    assert service._primary._verifier is fabrica.verificador.return_value
    assert service._primary._direct_answer_threshold == 0.70
    assert service._fuzzy._threshold == 0.72


def test_direct_answer_threshold_configuravel(monkeypatch: pytest.MonkeyPatch) -> None:
    _configurar(monkeypatch, "embedding", limiar_direto=0.80)

    service = chat.get_similarity_service()

    assert isinstance(service, FallbackSimilarityService)
    assert isinstance(service._primary, ConfirmingSimilarityService)
    assert service._primary._direct_answer_threshold == 0.80


@pytest.mark.parametrize("backend", ["embedding", "hybrid"])
@pytest.mark.parametrize("chave", ["", "   "])
def test_chave_vazia_nao_cria_cliente_e_usa_fuzzy_072(
    monkeypatch: pytest.MonkeyPatch, backend: str, chave: str
) -> None:
    fabrica = _configurar(monkeypatch, backend, chave=chave)

    service = chat.get_similarity_service()

    assert isinstance(service, FuzzySimilarityService)
    assert service._threshold == 0.72
    fabrica.assert_not_called()
    fabrica.verificador.assert_not_called()


def test_fallback_threshold_configuravel(monkeypatch: pytest.MonkeyPatch) -> None:
    _configurar(monkeypatch, "embedding", limiar_fallback=0.65)

    service = chat.get_similarity_service()

    assert isinstance(service, FallbackSimilarityService)
    assert service._fuzzy._threshold == 0.65


def test_backend_invalido_levanta_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _configurar(monkeypatch, "xyz")

    with pytest.raises(ValueError, match="SIMILARITY_BACKEND inválido"):
        chat.get_similarity_service()
