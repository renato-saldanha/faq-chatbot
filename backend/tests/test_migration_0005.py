import importlib.util
from pathlib import Path
from types import ModuleType
from typing import cast
from unittest.mock import MagicMock

import pytest
from sqlalchemy import CHAR, CheckConstraint, DateTime, ForeignKeyConstraint, Identity, String, Table, Uuid

from app.models import TentativaInvalida

VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
REGEX_HASH = "ip_hash ~ '^[0-9a-f]{64}$'"
CHECK_TIPO = "tipo IN ('vazia', 'repetida', 'sem_sentido')"


def _migration_0005() -> ModuleType:
    arquivos = sorted(VERSOES.glob("0005_*.py"))
    assert len(arquivos) == 1, f"esperava uma migration 0005 em {VERSOES}, achei {len(arquivos)}"
    especificacao = importlib.util.spec_from_file_location("migration_0005", arquivos[0])
    assert especificacao is not None and especificacao.loader is not None
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def _tabela() -> Table:
    return cast(Table, TentativaInvalida.__table__)  # type: ignore[attr-defined]


def test_revisao_segue_0004() -> None:
    migration = _migration_0005()

    assert migration.revision == "0005"
    assert migration.down_revision == "0004"


def test_upgrade_cria_a_tabela_com_as_constraints_e_os_indices(monkeypatch: pytest.MonkeyPatch) -> None:
    migration = _migration_0005()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    migration.upgrade()

    (criacao,) = op_falso.create_table.call_args_list
    nome, *itens = criacao.args
    assert nome == "tentativa_invalida"
    colunas = [i.name for i in itens if hasattr(i, "type") and not isinstance(i, CheckConstraint)]
    assert colunas == ["id", "sessao_id", "ip_hash", "tipo", "criada_em"]
    checks = {i.name: str(i.sqltext) for i in itens if isinstance(i, CheckConstraint)}
    assert checks == {"ck_tentativa_invalida_ip_hash_hex": REGEX_HASH, "ck_tentativa_invalida_tipo": CHECK_TIPO}
    (fk,) = [i for i in itens if isinstance(i, ForeignKeyConstraint)]
    assert (fk.name, [e.target_fullname for e in fk.elements]) == (
        "fk_tentativa_invalida_sessao",
        ["sessao_chat.id"],
    )
    indices = [(c.args[0], c.args[1], c.args[2]) for c in op_falso.create_index.call_args_list]
    assert indices == [
        ("ix_tentativa_invalida_sessao_id", "tentativa_invalida", ["sessao_id"]),
        ("ix_tentativa_invalida_criada_em", "tentativa_invalida", ["criada_em"]),
    ]


def test_downgrade_apaga_a_tabela(monkeypatch: pytest.MonkeyPatch) -> None:
    migration = _migration_0005()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    migration.downgrade()

    assert [c.args[0] for c in op_falso.drop_table.call_args_list] == ["tentativa_invalida"]


def test_modelo_espelha_a_tabela_e_nao_guarda_ip_nem_texto() -> None:
    tabela = _tabela()

    assert [c.name for c in tabela.columns] == ["id", "sessao_id", "ip_hash", "tipo", "criada_em"]
    assert isinstance(tabela.c.sessao_id.type, Uuid)
    assert isinstance(tabela.c.ip_hash.type, CHAR) and tabela.c.ip_hash.type.length == 64
    assert isinstance(tabela.c.tipo.type, String) and tabela.c.tipo.type.length == 20
    assert isinstance(tabela.c.criada_em.type, DateTime) and tabela.c.criada_em.type.timezone
    assert isinstance(tabela.c.id.identity, Identity)
    assert all(not c.nullable for c in tabela.columns)
