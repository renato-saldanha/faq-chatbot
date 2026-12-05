import importlib.util
from pathlib import Path
from types import ModuleType
from typing import cast
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa
from sqlalchemy import Table

from app.models import FaqParafrase

VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _migration_0003() -> ModuleType:
    arquivos = sorted(VERSOES.glob("0003_*.py"))
    assert len(arquivos) == 1, f"esperava uma migration 0003 em {VERSOES}, achei {len(arquivos)}"
    especificacao = importlib.util.spec_from_file_location("migration_0003", arquivos[0])
    assert especificacao is not None and especificacao.loader is not None
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def test_revisao_segue_0002() -> None:
    migration = _migration_0003()

    assert migration.revision == "0003"
    assert migration.down_revision == "0002"


def test_upgrade_cria_tabela_e_indice(monkeypatch: pytest.MonkeyPatch) -> None:
    migration = _migration_0003()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    migration.upgrade()

    assert op_falso.create_table.call_count == 1
    nome, *colunas = op_falso.create_table.call_args.args
    assert nome == "faq_parafrase"
    por_nome = {coluna.name: coluna for coluna in colunas}
    assert list(por_nome) == ["id", "faq_item_id", "texto", "embedding"]
    assert por_nome["id"].primary_key
    assert not por_nome["faq_item_id"].nullable
    chaves = list(por_nome["faq_item_id"].foreign_keys)
    assert len(chaves) == 1
    assert chaves[0].target_fullname == "faq_item.id"
    assert chaves[0].ondelete == "CASCADE"
    assert not por_nome["texto"].nullable
    assert isinstance(por_nome["texto"].type, sa.Text)
    assert por_nome["embedding"].nullable
    assert por_nome["embedding"].type.dim == 1536
    op_falso.create_index.assert_called_once_with("ix_faq_parafrase_faq_item_id", "faq_parafrase", ["faq_item_id"])
    op_falso.execute.assert_not_called()


def test_downgrade_remove_indice_e_tabela(monkeypatch: pytest.MonkeyPatch) -> None:
    migration = _migration_0003()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    migration.downgrade()

    nomes = [chamada[0] for chamada in op_falso.method_calls]
    assert nomes == ["drop_index", "drop_table"]
    op_falso.drop_index.assert_called_once_with("ix_faq_parafrase_faq_item_id", table_name="faq_parafrase")
    op_falso.drop_table.assert_called_once_with("faq_parafrase")


def test_modelo_espelha_a_tabela_sem_relacao() -> None:
    tabela = cast(Table, FaqParafrase.__table__)

    assert tabela.name == "faq_parafrase"
    assert [coluna.name for coluna in tabela.columns] == ["id", "faq_item_id", "texto", "embedding"]
    chave = next(iter(tabela.c.faq_item_id.foreign_keys))
    assert chave.target_fullname == "faq_item.id"
    assert chave.ondelete == "CASCADE"
    assert tabela.c.embedding.nullable
    assert not FaqParafrase.__mapper__.relationships
