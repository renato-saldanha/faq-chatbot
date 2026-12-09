from unittest.mock import AsyncMock, MagicMock

import pytest

from app.main import app


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    """Garante que app.dependency_overrides nunca vaza de um teste de rota HTTP para outro."""
    yield
    app.dependency_overrides.clear()


def make_session_with_scalars(items: list) -> AsyncMock:
    """Mock de AsyncSession cujo `execute(...)` retorna uma lista via `.scalars().all()`.

    Padrão usado pelos repositories que fazem `select(Model)` simples
    (FaqRepository.list_all/get_by_id e similares).
    """
    session = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = items
    session.execute.return_value = result
    return session


@pytest.fixture
def stub_factory(tmp_path):
    """Sobe o dublê da API de embeddings numa porta efêmera; todos os dublês criados param no fim do teste."""
    from tests.fakes.openai_embeddings_stub import start_stub

    servidores = []

    def criar(**opcoes):
        servidor = start_stub(log_path=tmp_path / f"stub-{len(servidores)}.jsonl", **opcoes)
        servidores.append(servidor)
        return servidor

    yield criar
    for servidor in servidores:
        servidor.stop()


JWT_SECRET_DE_TESTE = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"
IP_HASH_SECRET_DE_TESTE = "f03-segredo-de-teste"


@pytest.fixture
def ligar_modo_demo(monkeypatch: pytest.MonkeyPatch):
    """Liga o modo demonstração pelas variáveis de ambiente, como no deploy, e zera o cache do `get_settings`.

    Assim a rota, o limitador atual e o serviço enxergam os mesmos valores (contrato, Prerequisites > Configuration).
    Devolve uma função: `ligar_modo_demo(DEMO_QUESTIONS_PER_MINUTE="100")` troca ou acrescenta variáveis.
    """
    from app.config import get_settings

    def ligar(**variaveis: str):
        padrao = {
            "DEMO_MODE": "1",
            "IP_HASH_SECRET": IP_HASH_SECRET_DE_TESTE,
            "JWT_SECRET_KEY": JWT_SECRET_DE_TESTE,
            "SIMILARITY_BACKEND": "fuzzy",
        }
        for nome, valor in {**padrao, **variaveis}.items():
            monkeypatch.setenv(nome, valor)
        get_settings.cache_clear()
        return get_settings()

    yield ligar
    get_settings.cache_clear()
