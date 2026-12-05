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
    """Responde pelo mapa pergunta -> id do item (ou None); registra as perguntas recebidas."""

    def __init__(self, respostas: dict[str, int | None]) -> None:
        self.respostas = respostas
        self.perguntas: list[str] = []

    async def find_best_match(self, pergunta: str, faq_repository: object) -> Any:
        self.perguntas.append(pergunta)
        item_id = self.respostas.get(pergunta)
        if item_id is None:
            return None
        return SimpleNamespace(faq_item_id=item_id, resposta=f"resposta {item_id}", score=0.9)


@pytest.fixture
def sem_banco(monkeypatch: pytest.MonkeyPatch):
    """Troca banco e serviço por falsos; o id esperado de cada pergunta do seed é o hash estável do texto."""

    def instalar(respostas: dict[str, int | None]) -> _ServicoFalso:
        servico = _ServicoFalso(respostas)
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
