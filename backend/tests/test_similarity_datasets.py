import json
from collections import Counter
from pathlib import Path

import pytest

from app.services.similarity_service import normalize_text
from scripts.seed_faq import SEED

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
CHAVES = {"pergunta", "faq_pergunta_esperada", "tipo"}


def _carregar(nome: str) -> list[dict]:
    return json.loads((SCRIPTS / nome).read_text(encoding="utf-8"))


def _categoria_por_pergunta() -> dict[str, str]:
    return {pergunta: nome for _slug, nome, itens in SEED for pergunta, _resposta in itens}


# As duas rodadas do conjunto inédito seguem as mesmas regras (PRD §6 F01).
@pytest.fixture(
    scope="module",
    params=["similarity_holdout_dataset.json", "similarity_holdout_v2_dataset.json"],
    ids=["primeira-rodada", "segunda-rodada"],
)
def holdout(request: pytest.FixtureRequest) -> list[dict]:
    return _carregar(request.param)


def test_holdout_tem_30_casos_e_tipos(holdout: list[dict]) -> None:
    assert len(holdout) == 30
    assert all(set(caso) == CHAVES for caso in holdout)
    assert Counter(caso["tipo"] for caso in holdout) == {"parafrase": 20, "sem_match": 10}
    assert all(isinstance(caso["pergunta"], str) and caso["pergunta"].strip() for caso in holdout)


def test_holdout_esperados_existem_no_seed(holdout: list[dict]) -> None:
    perguntas_do_seed = set(_categoria_por_pergunta())

    for caso in holdout:
        if caso["tipo"] == "parafrase":
            assert caso["faq_pergunta_esperada"] in perguntas_do_seed
        else:
            assert caso["faq_pergunta_esperada"] is None


def test_holdout_tres_parafrases_por_categoria(holdout: list[dict]) -> None:
    categorias = _categoria_por_pergunta()
    por_categoria = Counter(categorias[c["faq_pergunta_esperada"]] for c in holdout if c["tipo"] == "parafrase")

    assert set(por_categoria) == {nome for _slug, nome, _itens in SEED}
    assert all(total >= 3 for total in por_categoria.values()), por_categoria


def test_holdout_sem_repetir_gabarito_nem_0412(holdout: list[dict]) -> None:
    usadas = {
        normalize_text(c["pergunta"])
        for nome in ("similarity_eval_dataset.json", "similarity_demo_0412_dataset.json")
        for c in _carregar(nome)
    }

    repetidas = [c["pergunta"] for c in holdout if normalize_text(c["pergunta"]) in usadas]

    assert repetidas == []


def test_holdout_sem_duplicatas(holdout: list[dict]) -> None:
    normalizadas = [normalize_text(c["pergunta"]) for c in holdout]

    assert len(set(normalizadas)) == len(normalizadas) == 30


def test_holdout_nao_repete_perguntas_do_seed(holdout: list[dict]) -> None:
    do_seed = {normalize_text(p) for p in _categoria_por_pergunta()}

    assert [c["pergunta"] for c in holdout if normalize_text(c["pergunta"]) in do_seed] == []


def test_segunda_rodada_nao_repete_a_primeira() -> None:
    primeira = {normalize_text(c["pergunta"]) for c in _carregar("similarity_holdout_dataset.json")}
    segunda = [normalize_text(c["pergunta"]) for c in _carregar("similarity_holdout_v2_dataset.json")]

    # Só a contagem: o texto das perguntas do conjunto inédito não vai para a saída do teste.
    assert sum(pergunta in primeira for pergunta in segunda) == 0


def test_demo_0412_tem_os_9_casos() -> None:
    casos = _carregar("similarity_demo_0412_dataset.json")

    assert [(c["pergunta"], c["faq_pergunta_esperada"], c["tipo"]) for c in casos] == [
        ("Quero encerrar meu cadastro, como faço?", "Como cancelo minha conta?", "parafrase"),
        ("Esqueci minha senha, e agora?", "Como recupero minha senha?", "parafrase"),
        ("Vocês aceitam boleto?", "Quais formas de pagamento são aceitas?", "parafrase"),
        ("Quanto tempo demora pra chegar meu produto?", "Qual o prazo de entrega?", "parafrase"),
        ("Quero falar com uma pessoa de verdade, não um robô", "Como falo com um atendente humano?", "parafrase"),
        ("Como recupero minha cenha?", "Como recupero minha senha?", "typo"),
        ("Qual a previsão do tempo amanhã em Marte?", None, "sem_match"),
        ("Quais formas de pagamento vocês aceitam?", "Quais formas de pagamento são aceitas?", "caso_facil"),
        ("Vocês vendem carros usados?", None, "sem_match"),
    ]
    assert all(set(c) == CHAVES for c in casos)
