import importlib.util
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest

VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
ZERA_VETORES_DOS_ITENS = "UPDATE faq_item SET embedding = NULL"


def _migration_0002() -> ModuleType:
    arquivos = sorted(VERSOES.glob("0002_*.py"))
    assert len(arquivos) == 1, f"esperava uma migration 0002 em {VERSOES}, achei {len(arquivos)}"
    especificacao = importlib.util.spec_from_file_location("migration_0002", arquivos[0])
    assert especificacao is not None and especificacao.loader is not None
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def test_revisao_segue_0001() -> None:
    migration = _migration_0002()

    assert migration.revision == "0002"
    assert migration.down_revision == "0001"


@pytest.mark.parametrize("passo", ["upgrade", "downgrade"])
def test_zera_so_os_vetores_dos_itens(passo: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # Os vetores gravados antes vieram só da pergunta; o código de cada lado da migration gera os seus de novo.
    migration = _migration_0002()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    getattr(migration, passo)()

    assert [str(chamada.args[0]) for chamada in op_falso.execute.call_args_list] == [ZERA_VETORES_DOS_ITENS]
