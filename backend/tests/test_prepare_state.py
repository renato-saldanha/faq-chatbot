from types import SimpleNamespace

import pytest

from tests.fakes import prepare_state
from tests.fakes.openai_embeddings_stub import vetor_para
from tests.fakes.prepare_state import (
    ESTADOS,
    exigir_banco_local,
    perguntas_extras,
    preparar,
    vetor_da_parafrase,
    vetor_do_item,
)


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
        "base-vazia",
        "base-sem-parafrases",
        "demo-sem-vetor",
    }


def test_vetor_da_parafrase_e_o_que_o_duble_devolveria_para_o_texto_normalizado() -> None:
    vetor = vetor_da_parafrase("  Quanto tempo LEVA pra entregar?!")

    assert vetor == vetor_para("quanto tempo leva pra entregar")
    assert len(vetor) == 1536


def _registrar_passos(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    passos: list[str] = []

    async def passo(nome: str) -> None:
        passos.append(nome)

    async def resumo(estado: str) -> str:
        return estado

    def sufixo(com_parafrases: bool) -> str:
        return "" if com_parafrases else " sem paráfrases"

    url_local = "postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot"
    monkeypatch.setattr(prepare_state, "get_settings", lambda: SimpleNamespace(database_url=url_local))
    monkeypatch.setattr(prepare_state, "_alembic", lambda *args: passos.append("alembic " + " ".join(args)))
    monkeypatch.setattr(
        prepare_state, "_recriar_seed", lambda com_parafrases=True: passo("recriar seed" + sufixo(com_parafrases))
    )
    monkeypatch.setattr(
        prepare_state,
        "_gravar_vetores_do_duble",
        lambda com_parafrases=True: passo("gravar vetores" + sufixo(com_parafrases)),
    )
    monkeypatch.setattr(prepare_state, "_acrescentar_extras", lambda: passo("extras"))
    monkeypatch.setattr(prepare_state, "_esvaziar", lambda: passo("esvaziar"))
    monkeypatch.setattr(prepare_state, "_editar_resposta_do_prazo", lambda: passo("editar resposta do prazo"))
    monkeypatch.setattr(prepare_state, "_resumo", resumo)
    return passos


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("estado", "esperado"),
    [
        # A 0001 não tem a tabela de paráfrases: o estado desce antes e grava só os itens.
        (
            "base-0001-com-vetor",
            ["alembic downgrade 0001", "recriar seed sem paráfrases", "gravar vetores sem paráfrases"],
        ),
        ("seed-50-com-vetor", ["recriar seed", "gravar vetores"]),
        ("seed-50-sem-vetor", ["recriar seed"]),
        ("base-150-sem-vetor", ["recriar seed", "extras"]),
        ("base-vazia", ["esvaziar"]),
        ("base-sem-parafrases", ["recriar seed sem paráfrases", "editar resposta do prazo"]),
    ],
)
async def test_passos_de_cada_estado(monkeypatch: pytest.MonkeyPatch, estado: str, esperado: list[str]) -> None:
    passos = _registrar_passos(monkeypatch)

    await preparar(estado)

    assert passos == esperado
