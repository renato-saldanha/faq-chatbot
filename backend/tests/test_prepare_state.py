from types import SimpleNamespace

import pytest

from tests.fakes import prepare_state
from tests.fakes.openai_embeddings_stub import vetor_para
from tests.fakes.prepare_state import ESTADOS, exigir_banco_local, perguntas_extras, preparar, vetor_do_item


def test_perguntas_extras_sao_as_100_do_contrato() -> None:
    extras = perguntas_extras()

    assert len(extras) == 100
    assert extras[0] == "Pergunta extra de teste 001?"
    assert extras[-1] == "Pergunta extra de teste 100?"
    assert len(set(extras)) == 100


def test_vetor_do_item_e_o_que_o_duble_devolveria_para_a_pergunta_seguida_da_resposta() -> None:
    vetor = vetor_do_item(
        "Qual o prazo de entrega?", "O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região."
    )

    assert vetor == vetor_para("qual o prazo de entrega o prazo padrao e de 5 a 10 dias uteis dependendo da sua regiao")
    assert len(vetor) == 1536


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/faq_chatbot",
        "postgresql+asyncpg://postgres:postgres@localhost:5432/faq_chatbot",
        "postgresql+asyncpg://postgres:postgres@postgres:5432/faq_chatbot",
    ],
)
def test_banco_local_e_aceito(url: str) -> None:
    exigir_banco_local(url)


def test_banco_remoto_e_recusado() -> None:
    with pytest.raises(SystemExit) as erro:
        exigir_banco_local("postgresql+asyncpg://u:p@ep-x.neon.tech/db?ssl=require")

    assert erro.value.code == 2


def test_estados_conhecidos() -> None:
    assert set(ESTADOS) == {
        "seed-50-sem-vetor",
        "seed-50-com-vetor",
        "base-150-sem-vetor",
        "base-0001-com-vetor",
        "demo-sem-vetor",
    }


def _registrar_passos(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    passos: list[str] = []

    async def passo(nome: str) -> None:
        passos.append(nome)

    async def resumo(estado: str) -> str:
        return estado

    url_local = "postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot"
    monkeypatch.setattr(prepare_state, "get_settings", lambda: SimpleNamespace(database_url=url_local))
    monkeypatch.setattr(prepare_state, "_alembic", lambda *args: passos.append("alembic " + " ".join(args)))
    monkeypatch.setattr(prepare_state, "_recriar_seed", lambda: passo("recriar seed"))
    monkeypatch.setattr(prepare_state, "_gravar_vetores_do_duble", lambda: passo("gravar vetores"))
    monkeypatch.setattr(prepare_state, "_resumo", resumo)
    return passos


@pytest.mark.asyncio
async def test_base_0001_com_vetor_desce_para_0001_antes_de_recriar_e_gravar(monkeypatch: pytest.MonkeyPatch) -> None:
    passos = _registrar_passos(monkeypatch)

    await preparar("base-0001-com-vetor")

    assert passos == ["alembic downgrade 0001", "recriar seed", "gravar vetores"]


@pytest.mark.asyncio
async def test_seed_50_com_vetor_nao_mexe_na_revisao(monkeypatch: pytest.MonkeyPatch) -> None:
    passos = _registrar_passos(monkeypatch)

    await preparar("seed-50-com-vetor")

    assert passos == ["recriar seed", "gravar vetores"]
