import pytest

from tests.fakes.openai_embeddings_stub import vetor_para
from tests.fakes.prepare_state import ESTADOS, exigir_banco_local, perguntas_extras, vetor_do_item


def test_perguntas_extras_sao_as_100_do_contrato() -> None:
    extras = perguntas_extras()

    assert len(extras) == 100
    assert extras[0] == "Pergunta extra de teste 001?"
    assert extras[-1] == "Pergunta extra de teste 100?"
    assert len(set(extras)) == 100


def test_vetor_do_item_e_o_que_o_duble_devolveria_para_o_texto_normalizado() -> None:
    assert vetor_do_item("Qual o prazo de entrega?") == vetor_para("qual o prazo de entrega")
    assert len(vetor_do_item("Qual o prazo de entrega?")) == 1536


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
    assert set(ESTADOS) == {"seed-50-sem-vetor", "seed-50-com-vetor", "base-150-sem-vetor", "demo-sem-vetor"}
