"""Classificação de entradas inválidas (PRD §6 F04; contrato: SVC-CLASSIFY-01 a 07 e REPO-VOCAB-01).

Zona vermelha (Regra 7): cada caso da definição de `vazia`, `repetida` e `sem_sentido` tem a linha do contrato, e as
duas classes inteiras são atacadas com entradas hostis geradas com semente fixa.
"""

import json
import random
import re
import string
import unicodedata
import uuid
from collections.abc import Iterable
from pathlib import Path

import pytest

from app.models import FaqItem
from app.services.classificador_entrada import (
    ClassificadorEntradasDemo,
    TipoEntradaInvalida,
    carregar_palavras_comuns,
    classificar_texto,
    palavras_do_texto,
    vocabulario_de_textos,
)
from app.services.limites_demo_service import SessaoChatInfo
from app.services.similarity_service import normalize_text
from scripts.seed_faq import SEED

RAIZ_DO_BACKEND = Path(__file__).resolve().parent.parent
LISTA_COMUM = RAIZ_DO_BACKEND / "app" / "services" / "palavras_comuns.txt"
SEM_SENTIDO_JSON = RAIZ_DO_BACKEND / "tests" / "fakes" / "entradas_sem_sentido.json"
DATASETS_DA_F01 = (
    "similarity_eval_dataset.json",
    "similarity_demo_0412_dataset.json",
    "similarity_holdout_v3_dataset.json",
)
VAZIA = TipoEntradaInvalida.VAZIA
REPETIDA = TipoEntradaInvalida.REPETIDA
SEM_SENTIDO = TipoEntradaInvalida.SEM_SENTIDO


def _textos_do_seed() -> list[str]:
    return [texto for _, _, itens in SEED for pergunta, resposta in itens for texto in (pergunta, resposta)]


def _vocabulario(textos: Iterable[str]) -> frozenset[str]:
    return carregar_palavras_comuns() | vocabulario_de_textos(textos)


VOCABULARIO_DO_SEED = _vocabulario(_textos_do_seed())


def _tipo(valor: str | None) -> TipoEntradaInvalida | None:
    return None if valor is None else TipoEntradaInvalida(valor)


# --- SVC-CLASSIFY-01 ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("😀😀😀", "vazia"),
        ("???", "vazia"),
        ("123456", "vazia"),
        ("@#$%&*", "vazia"),
        ("😀 123 !!", "vazia"),
        ("___", "vazia"),
        ("１２３", "vazia"),
        ("➡️⬅️", "vazia"),
        ("a", "sem_sentido"),
        ("Ç", "sem_sentido"),
        ("😀 Como cancelo minha conta?", None),
    ],
)
def test_vazia_caso_a_caso(texto: str, esperado: str | None) -> None:
    assert classificar_texto(texto, None, VOCABULARIO_DO_SEED) == _tipo(esperado)


# --- SVC-CLASSIFY-02 ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("anterior", "texto", "esperado"),
    [
        ("como cancelo minha conta", "como cancelo minha conta", "repetida"),
        ("como cancelo minha conta", "COMO CANCELO MINHA CONTA", "repetida"),
        ("como cancelo minha conta", "Cómo cancêlo minha conta?", "repetida"),
        ("como cancelo minha conta", "como cancelo, minha conta!!!", "repetida"),
        ("como cancelo minha conta", "Como  cancelo minha conta ?", "repetida"),
        ("como cancelo minha conta", "Ｃｏｍｏ cancelo minha conta", "repetida"),
        ("como cancelo minha conta", "como cancelar minha conta", None),
        ("como cancelo minha conta", "como cancelo minha conta agora", None),
        ("como cancelo minha conta", "minha conta como cancelo", None),
        (None, "Como cancelo minha conta?", None),
        ("asudhasudhas", "ASUDHASUDHAS!", "repetida"),
        ("", "😀😀", "vazia"),
        ("kkkkkkkk", "asudhasudhas", "sem_sentido"),
    ],
)
def test_repetida_caso_a_caso(anterior: str | None, texto: str, esperado: str | None) -> None:
    assert classificar_texto(texto, anterior, VOCABULARIO_DO_SEED) == _tipo(esperado)


# --- SVC-CLASSIFY-03 ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("asudhasudhas", "sem_sentido"),
        ("kkkkkkkk", "sem_sentido"),
        ("qwertyuiop asdfghjkl", "sem_sentido"),
        ("x y z", "sem_sentido"),
        ("😀 kkkk", "sem_sentido"),
        ("zxcvbnm 123", "sem_sentido"),
        ("A", "sem_sentido"),
        ("asudhasudhas como", None),
        ("Pix", None),
        ("Vocês vendem carros usados?", None),
        ("Qual a previsão do tempo amanhã em Marte?", None),
        ("quero", None),
        ("Gostaria?", None),
        ("Você", None),
        ("ｑｕｅｒｏ", None),
    ],
)
def test_sem_sentido_caso_a_caso(texto: str, esperado: str | None) -> None:
    assert classificar_texto(texto, None, VOCABULARIO_DO_SEED) == _tipo(esperado)


def test_a_ordem_e_vazia_repetida_sem_sentido() -> None:
    # "asudhasudhas" repetida também é sem sentido: vence `repetida`. "" repetido também é vazia: vence `vazia`.
    assert classificar_texto("asudhasudhas", "asudhasudhas", VOCABULARIO_DO_SEED) == REPETIDA
    assert classificar_texto("!!!", "", VOCABULARIO_DO_SEED) == VAZIA


def test_palavras_do_texto_conta_so_sequencias_de_letras_com_duas_ou_mais() -> None:
    assert palavras_do_texto("como cancelo minha conta") == ["como", "cancelo", "minha", "conta"]
    assert palavras_do_texto("a b2c xy_zw 12 ab") == ["xy", "zw", "ab"]
    assert palavras_do_texto("") == []
    assert palavras_do_texto("e-mail".replace("-", "")) == ["email"]


# --- SVC-CLASSIFY-04 ----------------------------------------------------------------------------------------------


class _RepositorioDeItens:
    """Faz o que `FaqRepository.list_all` faz: devolve só os ativos quando `only_active` é verdadeiro."""

    def __init__(self, itens: list[FaqItem]) -> None:
        self._itens = itens

    async def list_all(self, only_active: bool = True) -> list[FaqItem]:
        return [i for i in self._itens if i.ativo or not only_active]


def _item(pergunta: str, resposta: str, ativo: bool = True) -> FaqItem:
    return FaqItem(categoria_id=1, pergunta=pergunta, resposta=resposta, ativo=ativo)


def _itens_do_seed() -> list[FaqItem]:
    return [_item(p, r) for _, _, itens in SEED for p, r in itens]


def _sessao(ultima: str | None = None) -> SessaoChatInfo:
    return SessaoChatInfo(
        id=uuid.uuid4(), ip_hash="0" * 64, perguntas_respondidas=0, ultima_mensagem_normalizada=ultima, encerrada=False
    )


ZABUMBAS = ("Vocês alugam zabumbas?", "Sim, alugamos zabumbas para eventos.")


@pytest.mark.parametrize(
    ("itens", "texto", "esperado"),
    [
        (_itens_do_seed() + [_item(*ZABUMBAS, ativo=True)], "zabumbas", None),
        (_itens_do_seed() + [_item(*ZABUMBAS, ativo=False)], "zabumbas", "sem_sentido"),
        (_itens_do_seed(), "zabumbas", "sem_sentido"),
        ([], "Como cancelo minha conta?", None),
        ([], "Qual o horário de atendimento?", None),
        ([], "asudhasudhas", "sem_sentido"),
        ([], "😀😀😀", "vazia"),
    ],
    ids=[
        "zabumbas-ativo",
        "zabumbas-inativo",
        "base-seed",
        "vazia-como-cancelo",
        "vazia-horario",
        "vazia-asudha",
        "vazia-emojis",
    ],
)
@pytest.mark.asyncio
async def test_o_vocabulario_da_base_acompanha_os_itens_ativos(
    itens: list[FaqItem], texto: str, esperado: str | None
) -> None:
    classificador = ClassificadorEntradasDemo(_RepositorioDeItens(itens))

    assert await classificador.classificar(texto, _sessao()) == _tipo(esperado)


@pytest.mark.asyncio
async def test_o_classificador_usa_a_ultima_mensagem_da_sessao() -> None:
    classificador = ClassificadorEntradasDemo(_RepositorioDeItens(_itens_do_seed()))

    assert (
        await classificador.classificar("COMO CANCELO MINHA CONTA!!!", _sessao("como cancelo minha conta")) == REPETIDA
    )
    assert await classificador.classificar("Como cancelo minha conta?", _sessao()) is None


@pytest.mark.asyncio
async def test_o_vocabulario_e_lido_a_cada_classificacao() -> None:
    itens = _itens_do_seed()
    classificador = ClassificadorEntradasDemo(_RepositorioDeItens(itens))
    assert await classificador.classificar("zabumbas", _sessao()) == SEM_SENTIDO

    itens.append(_item(*ZABUMBAS))

    assert await classificador.classificar("zabumbas", _sessao()) is None


# --- SVC-CLASSIFY-05 ----------------------------------------------------------------------------------------------


def test_perguntas_legitimas_da_f01() -> None:
    perguntas: list[str] = []
    for nome in DATASETS_DA_F01:
        casos = json.loads((RAIZ_DO_BACKEND / "scripts" / nome).read_text(encoding="utf-8"))
        perguntas.extend(caso["pergunta"] for caso in casos)

    assert len(perguntas) == 60
    invalidas = [p for p in perguntas if classificar_texto(p, None, VOCABULARIO_DO_SEED) is not None]
    assert invalidas == []


# --- SVC-CLASSIFY-06 ----------------------------------------------------------------------------------------------


def test_conjunto_sem_sentido() -> None:
    entradas = json.loads(SEM_SENTIDO_JSON.read_text(encoding="utf-8"))

    assert len(entradas) == 10
    tipos = [classificar_texto(e, None, VOCABULARIO_DO_SEED) for e in entradas]
    assert sum(1 for t in tipos if t == SEM_SENTIDO) >= 9


# --- SVC-CLASSIFY-07 ----------------------------------------------------------------------------------------------

ALFABETO_HOSTIL = [
    "😀",
    "🚀",
    "❤️",
    "➡️",
    "✅",
    *string.punctuation,
    *"0123456789",
    *"０１２３４５６７８９",
    " ",
    "_",
]
CONSOANTES = "bcdfghjklmnpqrstvwxz"


def _conjunto_a() -> list[str]:
    rng = random.Random(20261213)
    return ["".join(rng.choice(ALFABETO_HOSTIL) for _ in range(rng.randint(1, 40))) for _ in range(500)]


def _conjunto_b() -> list[str]:
    rng = random.Random(20261214)
    return [
        " ".join("".join(rng.choice(CONSOANTES) for _ in range(rng.randint(6, 20))) for _ in range(rng.randint(1, 3)))
        for _ in range(500)
    ]


def test_entradas_hostis_com_semente() -> None:
    a, b = _conjunto_a(), _conjunto_b()

    assert len(a) == len(b) == 500
    assert {classificar_texto(t, None, VOCABULARIO_DO_SEED) for t in a} == {VAZIA}
    assert {classificar_texto(t, None, VOCABULARIO_DO_SEED) for t in b} == {SEM_SENTIDO}


def test_entradas_hostis_nao_dependem_da_ultima_mensagem_nem_da_base() -> None:
    # a mesma classe, contra a base vazia (só a lista comum) e com uma última mensagem qualquer
    vocabulario = carregar_palavras_comuns()

    assert {classificar_texto(t, "como cancelo minha conta", vocabulario) for t in _conjunto_a()} == {VAZIA}
    assert {classificar_texto(t, "como cancelo minha conta", vocabulario) for t in _conjunto_b()} == {SEM_SENTIDO}


# --- REPO-VOCAB-01 ------------------------------------------------------------------------------------------------


def test_lista_de_palavras_comuns() -> None:
    linhas = LISTA_COMUM.read_text(encoding="utf-8").splitlines()

    assert len(set(linhas)) >= 300
    assert len(linhas) == len(set(linhas)), "linha repetida"
    for linha in linhas:
        assert re.fullmatch(r"[a-z]{2,}", linha), linha
        assert linha == normalize_text(linha), linha
    obrigatorias = {
        "quero", "preciso", "posso", "consigo", "gostaria", "voce", "voces", "qual", "como", "onde", "quando",
        "que", "de", "do", "da", "em", "para", "com", "meu", "minha",
    }  # fmt: skip
    assert obrigatorias <= set(linhas)
    sem_sentido = set(json.loads(SEM_SENTIDO_JSON.read_text(encoding="utf-8")))
    assert not sem_sentido & set(linhas)


def test_carregar_palavras_comuns_devolve_a_mesma_lista_do_arquivo() -> None:
    linhas = {linha for linha in LISTA_COMUM.read_text(encoding="utf-8").splitlines() if linha}

    assert carregar_palavras_comuns() == linhas


def test_numeral_de_outro_alfabeto_nao_e_letra() -> None:
    # categoria Unicode "No" (numerais que não são dígitos decimais): o texto continua sem letras, logo `vazia`.
    # Só entram os que a normalização não transforma em letra.
    numerais = [
        chr(cp)
        for cp in range(0x110000)
        if unicodedata.category(chr(cp)) == "No" and not any(c.isalpha() for c in normalize_text(chr(cp)))
    ]

    assert len(numerais) > 100
    assert {classificar_texto(n * 3, None, VOCABULARIO_DO_SEED) for n in numerais} == {VAZIA}
