"""Regra 6: a documentação pública não informa os prazos usados na demo (README, tabela de variáveis, e .env.example)."""

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
VARIAVEIS_DE_PRAZO = ("DEMO_BLOCK_DAYS", "DEMO_CYCLE_DAYS")


def _linhas_de_prazo(arquivo: str) -> list[tuple[str, str]]:
    caminho = RAIZ / arquivo
    if not caminho.exists():
        pytest.skip(f"{arquivo} fora do pacote de testes")
    achadas = [
        (variavel, linha)
        for linha in caminho.read_text(encoding="utf-8").splitlines()
        for variavel in VARIAVEIS_DE_PRAZO
        if variavel in linha
    ]
    return achadas


def test_readme_lista_as_duas_variaveis_de_prazo() -> None:
    nomes = {v for v, _ in _linhas_de_prazo("README.md")}

    assert nomes == set(VARIAVEIS_DE_PRAZO)


@pytest.mark.parametrize("arquivo", ["README.md", ".env.example"])
def test_nenhuma_linha_das_variaveis_de_prazo_traz_numero_de_dias(arquivo: str) -> None:
    for variavel, linha in _linhas_de_prazo(arquivo):
        depois_do_nome = linha.split(variavel, 1)[1]
        assert not re.search(r"\d", depois_do_nome), (arquivo, linha)
