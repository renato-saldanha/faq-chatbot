import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scripts import eval_similarity
from scripts.eval_similarity import main, resolve_dataset_path

BACKEND = Path(__file__).resolve().parent.parent


class _SessaoFalsa:
    async def __aenter__(self) -> "_SessaoFalsa":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


class _ServicoFalso:
    """Responde pelo mapa pergunta -> id do item (ou None); registra as perguntas e a ordem das chamadas.

    `rankings` programa o ranking de cada pergunta (lista de ids do maior score para o menor).
    """

    def __init__(self, respostas: dict[str, int | None], rankings: dict[str, list[int]] | None = None) -> None:
        self.respostas = respostas
        self.rankings = rankings if rankings is not None else {}
        self.perguntas: list[str] = []
        self.eventos: list[tuple[Any, ...]] = []

    async def find_best_match(self, pergunta: str, faq_repository: object) -> Any:
        self.perguntas.append(pergunta)
        self.eventos.append(("find_best_match", pergunta))
        item_id = self.respostas.get(pergunta)
        if item_id is None:
            return None
        return SimpleNamespace(faq_item_id=item_id, resposta=f"resposta {item_id}", score=0.9)

    async def ranking(self, pergunta: str, faq_repository: object, k: int) -> list[Any]:
        self.eventos.append(("ranking", pergunta, k))
        ids = self.rankings.get(pergunta, [])[:k]
        return [SimpleNamespace(faq_item_id=item_id, score=1.0 - 0.1 * posicao) for posicao, item_id in enumerate(ids)]


@pytest.fixture
def sem_banco(monkeypatch: pytest.MonkeyPatch):
    """Troca banco e serviço por falsos; o id esperado de cada pergunta do seed é o hash estável do texto."""

    def instalar(respostas: dict[str, int | None], rankings: dict[str, list[int]] | None = None) -> _ServicoFalso:
        servico = _ServicoFalso(respostas, rankings)
        monkeypatch.setattr(eval_similarity, "get_similarity_service", lambda: servico)
        monkeypatch.setattr(eval_similarity, "async_session_maker", lambda: _SessaoFalsa())

        async def resolver(session: object, esperada: str | None) -> int | None:
            return None if esperada is None else sum(esperada.encode("utf-8")) % 100000

        monkeypatch.setattr(eval_similarity, "resolve_expected_id", resolver)
        return servico

    return instalar


def _id_do(texto: str) -> int:
    return sum(texto.encode("utf-8")) % 100000


def test_sem_dataset_usa_gabarito(sem_banco, capsys: pytest.CaptureFixture[str]) -> None:
    sem_banco({})

    codigo = main([])

    saida = capsys.readouterr().out
    assert codigo == 0
    assert saida.splitlines()[0] == "Dataset: similarity_eval_dataset.json (21 casos)"


def test_dataset_com_prefixo_backend_resolve(
    sem_banco, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sem_banco({})
    monkeypatch.chdir(BACKEND)

    codigo = main(["--dataset", "backend/scripts/similarity_demo_0412_dataset.json"])

    assert codigo == 0
    assert capsys.readouterr().out.splitlines()[0] == "Dataset: similarity_demo_0412_dataset.json (9 casos)"


def test_resolve_dataset_path_prefere_o_caminho_dado_e_aceita_prefixo_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arquivo = tmp_path / "meu.json"
    arquivo.write_text("[]", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert resolve_dataset_path("meu.json") == Path("meu.json")
    assert resolve_dataset_path(str(arquivo)) == arquivo
    assert resolve_dataset_path("backend/scripts/similarity_eval_dataset.json") == (
        BACKEND / "scripts" / "similarity_eval_dataset.json"
    )
    assert resolve_dataset_path("scripts/nao_existe.json") is None


def test_dataset_inexistente_sai_com_2(sem_banco, capsys: pytest.CaptureFixture[str]) -> None:
    servico = sem_banco({})

    codigo = main(["--dataset", "backend/scripts/nao_existe.json"])

    captura = capsys.readouterr()
    assert codigo == 2
    assert "Arquivo de dataset não encontrado: backend/scripts/nao_existe.json" in captura.err
    assert captura.out == ""
    assert servico.perguntas == []


def test_conta_item_errado_por_tipo(sem_banco, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    dataset = tmp_path / "casos.json"
    dataset.write_text(
        '[{"pergunta": "p1", "faq_pergunta_esperada": "A", "tipo": "parafrase"},'
        ' {"pergunta": "p2", "faq_pergunta_esperada": "B", "tipo": "parafrase"},'
        ' {"pergunta": "p3", "faq_pergunta_esperada": null, "tipo": "sem_match"},'
        ' {"pergunta": "p4", "faq_pergunta_esperada": null, "tipo": "sem_match"}]',
        encoding="utf-8",
    )
    sem_banco({"p1": _id_do("A"), "p2": 999, "p3": 123, "p4": None})

    codigo = main(["--dataset", str(dataset)])

    linhas = capsys.readouterr().out.splitlines()
    assert codigo == 0
    assert linhas[0] == "Dataset: casos.json (4 casos)"
    resumo = {
        linha.split()[0]: linha.split()
        for linha in linhas
        if linha.split()[:1] in (["parafrase"], ["sem_match"], ["TOTAL"]) and "%" in linha
    }
    assert resumo["parafrase"][-2:] == ["1/2", "1/2"]  # acertou 1 de 2; 1 item errado
    assert resumo["sem_match"][-2:] == ["1/2", "1/2"]  # acertou 1 de 2 (p4); p3 respondeu algo
    assert resumo["TOTAL"][-2:] == ["2/4", "2/4"]
    assert any(
        linha.split()[:3] == ["Categoria", "Acurácia", "Casos"] and linha.endswith("Item errado") for linha in linhas
    )


# Cinco casos: o item esperado fica em 1º, 2º, 5º, 6º (fora dos 5) e um sem_match (spec da F01, D32).
_CASOS_DE_POSICAO: list[dict[str, Any]] = [
    {"pergunta": "q1", "faq_pergunta_esperada": "A", "tipo": "parafrase"},
    {"pergunta": "q2", "faq_pergunta_esperada": "B", "tipo": "parafrase"},
    {"pergunta": "q3", "faq_pergunta_esperada": "C", "tipo": "typo"},
    {"pergunta": "q4", "faq_pergunta_esperada": "D", "tipo": "parafrase"},
    {"pergunta": "q5", "faq_pergunta_esperada": None, "tipo": "sem_match"},
]
_LINHA_DA_TABELA = re.compile(
    r"^(?P<tipo>\S+)\s+(?P<acerto>OK|FALHOU)\s+(?P<score>\S+)\s+"
    r"(?P<posicao>posição \d|fora dos 5|-)\s+(?P<latencia>[\d.]+)ms\s+(?P<pergunta>.*)$"
)


def _rankings_de_posicao() -> dict[str, list[int]]:
    ids = {nome: _id_do(nome) for nome in "ABCDE"}
    return {
        "q1": [ids["A"], ids["E"]],
        "q2": [ids["E"], ids["B"]],
        "q3": [ids["E"], ids["E"] + 1, ids["E"] + 2, ids["E"] + 3, ids["C"]],
        "q4": [ids["E"], ids["E"] + 1, ids["E"] + 2, ids["E"] + 3, ids["E"] + 4],
        "q5": [ids["E"]],
    }


def _rodar_casos(sem_banco, capsys, tmp_path: Path, casos: list[dict[str, Any]], **instalar: Any):
    dataset = tmp_path / "casos.json"
    dataset.write_text(json.dumps(casos), encoding="utf-8")
    servico = sem_banco(instalar.get("respostas", {}), instalar.get("rankings"))
    codigo = main(["--dataset", str(dataset)])
    return servico, codigo, capsys.readouterr().out.splitlines()


def test_posicao_por_caso(sem_banco, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    _, codigo, linhas = _rodar_casos(
        sem_banco, capsys, tmp_path, _CASOS_DE_POSICAO, rankings=_rankings_de_posicao(), respostas={}
    )

    tabela = {m["pergunta"]: m["posicao"] for m in map(_LINHA_DA_TABELA.match, linhas) if m}
    assert codigo == 0
    assert tabela == {
        "q1": "posição 1",
        "q2": "posição 2",
        "q3": "posição 5",
        "q4": "fora dos 5",
        "q5": "-",
    }
    cabecalho = next(linha for linha in linhas if linha.startswith("Tipo"))
    assert cabecalho.split()[:6] == ["Tipo", "Acerto", "Score", "Posição", "Latência", "Pergunta"]


def test_hit_conta_so_casos_com_item_esperado(sem_banco, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    _, _, linhas = _rodar_casos(
        sem_banco, capsys, tmp_path, _CASOS_DE_POSICAO, rankings=_rankings_de_posicao(), respostas={}
    )

    # Hit@1: só q1; Hit@5: q1, q2 e q3; o sem_match fica fora dos dois e do denominador.
    assert "Hit@1: 1/4 · Hit@5: 3/4" in linhas
    assert linhas.index("Hit@1: 1/4 · Hit@5: 3/4") > next(
        i for i, linha in enumerate(linhas) if linha.startswith("Latência média")
    )


def test_hit_sem_casos_com_item_esperado(sem_banco, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    casos = [{"pergunta": "q5", "faq_pergunta_esperada": None, "tipo": "sem_match"}]

    _, codigo, linhas = _rodar_casos(sem_banco, capsys, tmp_path, casos, respostas={})

    assert codigo == 0
    assert "Hit@1: 0/0 · Hit@5: 0/0" in linhas


def test_pergunta_esperada_fora_do_banco_nao_tem_posicao(
    sem_banco, capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = tmp_path / "casos.json"
    dataset.write_text(json.dumps(_CASOS_DE_POSICAO[:1]), encoding="utf-8")
    sem_banco({}, {"q1": [1]})

    async def nao_existe(session: object, esperada: str | None) -> int | None:
        return None

    monkeypatch.setattr(eval_similarity, "resolve_expected_id", nao_existe)

    main(["--dataset", str(dataset)])

    linhas = capsys.readouterr().out.splitlines()
    assert next(m for m in map(_LINHA_DA_TABELA.match, linhas) if m)["posicao"] == "-"
    assert "Hit@1: 0/0 · Hit@5: 0/0" in linhas


def test_ranking_pedido_depois_da_resposta_com_k_5(
    sem_banco, capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Relógio controlado: a busca custa 10 ms e o ranking 500 ms; a latência da tabela só pode contar a busca.
    agora = [0.0]
    monkeypatch.setattr(eval_similarity, "time", SimpleNamespace(perf_counter=lambda: agora[0]))
    dataset = tmp_path / "casos.json"
    dataset.write_text(json.dumps(_CASOS_DE_POSICAO[:2]), encoding="utf-8")
    servico = sem_banco({})
    busca, ranking = servico.find_best_match, servico.ranking

    async def busca_com_custo(*args: Any) -> Any:
        agora[0] += 0.010
        return await busca(*args)

    async def ranking_com_custo(*args: Any, **kwargs: Any) -> Any:
        agora[0] += 0.500
        return await ranking(*args, **kwargs)

    monkeypatch.setattr(servico, "find_best_match", busca_com_custo)
    monkeypatch.setattr(servico, "ranking", ranking_com_custo)

    main(["--dataset", str(dataset)])

    linhas = capsys.readouterr().out.splitlines()
    assert servico.eventos == [
        ("find_best_match", "q1"),
        ("ranking", "q1", 5),
        ("find_best_match", "q2"),
        ("ranking", "q2", 5),
    ]
    assert [m["latencia"] for m in map(_LINHA_DA_TABELA.match, linhas) if m] == ["10.00", "10.00"]
