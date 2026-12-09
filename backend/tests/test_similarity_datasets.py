import json
from collections import Counter
from pathlib import Path

import pytest

from app.services.similarity_service import normalize_text
from scripts.seed_faq import PARAFRASES_DO_SEED, SEED

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
CHAVES = {"pergunta", "faq_pergunta_esperada", "tipo"}


def _carregar(nome: str) -> list[dict]:
    return json.loads((SCRIPTS / nome).read_text(encoding="utf-8"))


def _categoria_por_pergunta() -> dict[str, str]:
    return {pergunta: nome for _slug, nome, itens in SEED for pergunta, _resposta in itens}


# As três rodadas do conjunto inédito seguem as mesmas regras (PRD §6 F01). As falhas destes testes mostram só
# contagens: quem implementa a busca não lê as perguntas de um conjunto inédito antes da medição (Regra 2, D28).
@pytest.fixture(
    scope="module",
    params=[
        "similarity_holdout_dataset.json",
        "similarity_holdout_v2_dataset.json",
        "similarity_holdout_v3_dataset.json",
    ],
    ids=["primeira-rodada", "segunda-rodada", "terceira-rodada"],
)
def holdout(request: pytest.FixtureRequest) -> list[dict]:
    return _carregar(request.param)


def _normalizadas(nome: str) -> set[str]:
    return {normalize_text(c["pergunta"]) for c in _carregar(nome)}


def test_holdout_tem_30_casos_e_tipos(holdout: list[dict]) -> None:
    total = len(holdout)
    com_chaves_erradas = sum(set(caso) != CHAVES for caso in holdout)
    tipos = dict(Counter(caso["tipo"] for caso in holdout))
    vazias = sum(not (isinstance(caso["pergunta"], str) and caso["pergunta"].strip()) for caso in holdout)

    assert (total, com_chaves_erradas, tipos, vazias) == (30, 0, {"parafrase": 20, "sem_match": 10}, 0)


def test_holdout_esperados_existem_no_seed(holdout: list[dict]) -> None:
    perguntas_do_seed = set(_categoria_por_pergunta())
    parafrases_sem_item = sum(
        c["faq_pergunta_esperada"] not in perguntas_do_seed for c in holdout if c["tipo"] == "parafrase"
    )
    sem_match_com_item = sum(c["faq_pergunta_esperada"] is not None for c in holdout if c["tipo"] == "sem_match")

    assert (parafrases_sem_item, sem_match_com_item) == (0, 0)


def test_holdout_tres_parafrases_por_categoria(holdout: list[dict]) -> None:
    categorias = _categoria_por_pergunta()
    por_categoria = Counter(
        categorias.get(c["faq_pergunta_esperada"], "?") for c in holdout if c["tipo"] == "parafrase"
    )

    assert set(por_categoria) == {nome for _slug, nome, _itens in SEED}
    assert all(total >= 3 for total in por_categoria.values()), por_categoria


def test_holdout_sem_repetir_gabarito_nem_0412(holdout: list[dict]) -> None:
    usadas = _normalizadas("similarity_eval_dataset.json") | _normalizadas("similarity_demo_0412_dataset.json")

    assert sum(normalize_text(c["pergunta"]) in usadas for c in holdout) == 0


def test_holdout_sem_duplicatas(holdout: list[dict]) -> None:
    distintas = len({normalize_text(c["pergunta"]) for c in holdout})

    assert distintas == 30


def test_holdout_nao_repete_perguntas_do_seed(holdout: list[dict]) -> None:
    do_seed = {normalize_text(p) for p in _categoria_por_pergunta()}

    assert sum(normalize_text(c["pergunta"]) in do_seed for c in holdout) == 0


def test_segunda_rodada_nao_repete_a_primeira() -> None:
    primeira = _normalizadas("similarity_holdout_dataset.json")
    segunda = [normalize_text(c["pergunta"]) for c in _carregar("similarity_holdout_v2_dataset.json")]

    # Só a contagem: o texto das perguntas do conjunto inédito não vai para a saída do teste.
    assert sum(pergunta in primeira for pergunta in segunda) == 0


def _parafrases_normalizadas() -> set[str]:
    return {normalize_text(texto) for parafrases in PARAFRASES_DO_SEED.values() for texto in parafrases}


def test_calibracao_formato_e_originalidade() -> None:
    casos = _carregar("similarity_calibration_dataset.json")
    categorias = _categoria_por_pergunta()

    assert len(casos) == 64
    assert all(set(caso) == CHAVES for caso in casos)
    assert Counter(caso["tipo"] for caso in casos) == {"parafrase": 48, "sem_match": 16}
    assert all(caso["faq_pergunta_esperada"] is None for caso in casos if caso["tipo"] == "sem_match")
    por_categoria = Counter(categorias[c["faq_pergunta_esperada"]] for c in casos if c["tipo"] == "parafrase")
    assert por_categoria == {nome: 8 for _slug, nome, _itens in SEED}
    normalizadas = [normalize_text(c["pergunta"]) for c in casos]
    assert len(set(normalizadas)) == 64
    # Só a contagem: a calibração não pode repetir um texto que já está na base como paráfrase.
    assert sum(pergunta in _parafrases_normalizadas() for pergunta in normalizadas) == 0


def test_terceira_rodada_nao_repete_rodadas_calibracao_nem_parafrases() -> None:
    terceira = [normalize_text(c["pergunta"]) for c in _carregar("similarity_holdout_v3_dataset.json")]
    rodadas = _normalizadas("similarity_holdout_dataset.json") | _normalizadas("similarity_holdout_v2_dataset.json")
    calibracao = _normalizadas("similarity_calibration_dataset.json")
    parafrases = _parafrases_normalizadas()

    repetidas = {
        "rodadas anteriores": sum(p in rodadas for p in terceira),
        "calibração": sum(p in calibracao for p in terceira),
        "paráfrases dos itens": sum(p in parafrases for p in terceira),
    }

    assert repetidas == {"rodadas anteriores": 0, "calibração": 0, "paráfrases dos itens": 0}


REGISTRO_DA_REVISAO = (
    Path(__file__).resolve().parents[2] / "docs" / "F01-busca-semantica-na-demo" / "revisao-rotulos-v3.md"
)
VEREDITO_FINAL = {"parafrase": "responde", "sem_match": "nenhum item responde"}


def _linhas_da_tabela(texto: str) -> list[list[str]]:
    linhas = []
    for linha in texto.splitlines():
        celulas = [celula.strip() for celula in linha.strip().strip("|").split("|")]
        if linha.lstrip().startswith("|") and len(celulas) == 3 and celulas[0].isdigit():
            linhas.append(celulas)
    return linhas


def test_revisao_v3_cobre_os_30_casos() -> None:
    casos = _carregar("similarity_holdout_v3_dataset.json")
    texto = REGISTRO_DA_REVISAO.read_text(encoding="utf-8")
    linhas = _linhas_da_tabela(texto)

    assert "| caso | tipo | veredito |" in texto
    assert [int(caso) for caso, _tipo, _veredito in linhas] == list(range(1, 31))
    tipos_diferentes = sum(tipo != caso["tipo"] for (_n, tipo, _v), caso in zip(linhas, casos, strict=True))
    vereditos_errados = sum(veredito != VEREDITO_FINAL.get(tipo) for _n, tipo, veredito in linhas)
    texto_normalizado = normalize_text(texto)
    perguntas_expostas = sum(normalize_text(caso["pergunta"]) in texto_normalizado for caso in casos)

    assert (tipos_diferentes, vereditos_errados, perguntas_expostas) == (0, 0, 0)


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
