import importlib.util
from pathlib import Path
from types import ModuleType
from typing import cast
from unittest.mock import MagicMock

import pytest
from sqlalchemy import CHAR, BigInteger, CheckConstraint, DateTime, Table, Uuid

from app.models import BloqueioIp, CicloSessao, MensagemIp, SessaoChat

VERSOES = Path(__file__).resolve().parent.parent / "alembic" / "versions"
TABELAS = ["ciclo_sessao", "sessao_chat", "bloqueio_ip", "mensagem_ip"]
INDICES = [
    ("ix_ciclo_sessao_ip_hash_fim", "ciclo_sessao", ["ip_hash", "fim"]),
    ("ix_sessao_chat_ip_hash", "sessao_chat", ["ip_hash"]),
    ("ix_bloqueio_ip_ip_hash_fim", "bloqueio_ip", ["ip_hash", "fim"]),
    ("ix_bloqueio_ip_inicio", "bloqueio_ip", ["inicio"]),
    ("ix_mensagem_ip_ip_hash_enviada_em", "mensagem_ip", ["ip_hash", "enviada_em"]),
]
REGEX_HASH = "ip_hash ~ '^[0-9a-f]{64}$'"


def _migration_0004() -> ModuleType:
    arquivos = sorted(VERSOES.glob("0004_*.py"))
    assert len(arquivos) == 1, f"esperava uma migration 0004 em {VERSOES}, achei {len(arquivos)}"
    especificacao = importlib.util.spec_from_file_location("migration_0004", arquivos[0])
    assert especificacao is not None and especificacao.loader is not None
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def _tabela(modelo: type) -> Table:
    return cast(Table, modelo.__table__)  # type: ignore[attr-defined]


def test_revisao_segue_0003() -> None:
    migration = _migration_0004()

    assert migration.revision == "0004"
    assert migration.down_revision == "0003"


def test_upgrade_cria_as_quatro_tabelas_e_os_indices(monkeypatch: pytest.MonkeyPatch) -> None:
    migration = _migration_0004()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    migration.upgrade()

    assert [chamada.args[0] for chamada in op_falso.create_table.call_args_list] == TABELAS
    criados = [(c.args[0], c.args[1], c.args[2]) for c in op_falso.create_index.call_args_list]
    assert criados == INDICES


def test_upgrade_aplica_check_de_formato_do_hash_nas_quatro_tabelas(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regra 4: o banco só aceita um hash hexadecimal de 64 caracteres, nunca um IP
    migration = _migration_0004()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    migration.upgrade()

    for chamada in op_falso.create_table.call_args_list:
        nome, *itens = chamada.args
        checks = {i.name: str(i.sqltext) for i in itens if isinstance(i, CheckConstraint)}
        assert checks[f"ck_{nome}_ip_hash_hex"] == REGEX_HASH, nome


def test_downgrade_remove_tudo_na_ordem_inversa(monkeypatch: pytest.MonkeyPatch) -> None:
    migration = _migration_0004()
    op_falso = MagicMock()
    monkeypatch.setattr(migration, "op", op_falso)

    migration.downgrade()

    removidas = [c.args[0] for c in op_falso.drop_table.call_args_list]
    assert removidas == list(reversed(TABELAS))


@pytest.mark.parametrize("modelo", [CicloSessao, SessaoChat, BloqueioIp, MensagemIp])
def test_modelos_nao_tem_coluna_de_ip_em_texto_puro(modelo: type) -> None:
    colunas = [c.name for c in _tabela(modelo).columns]

    assert "ip" not in colunas
    assert "ip_hash" in colunas
    tipo = _tabela(modelo).c.ip_hash.type
    assert isinstance(tipo, CHAR)
    assert tipo.length == 64


def test_modelos_espelham_as_tabelas() -> None:
    assert [c.name for c in _tabela(CicloSessao).columns] == ["id", "ip_hash", "inicio", "fim", "sessoes_criadas"]
    assert [c.name for c in _tabela(SessaoChat).columns] == [
        "id",
        "ip_hash",
        "ciclo_id",
        "criada_em",
        "perguntas_respondidas",
        "ultima_mensagem_normalizada",
        "encerrada_em",
    ]
    assert [c.name for c in _tabela(BloqueioIp).columns] == ["id", "ip_hash", "motivo", "inicio", "fim"]
    assert [c.name for c in _tabela(MensagemIp).columns] == ["id", "ip_hash", "enviada_em"]
    assert isinstance(_tabela(SessaoChat).c.id.type, Uuid)
    assert isinstance(_tabela(MensagemIp).c.id.type, BigInteger)
    for modelo, coluna in ((CicloSessao, "inicio"), (SessaoChat, "criada_em"), (MensagemIp, "enviada_em")):
        tipo = _tabela(modelo).c[coluna].type
        assert isinstance(tipo, DateTime) and tipo.timezone, f"{modelo.__name__}.{coluna} precisa de fuso"
