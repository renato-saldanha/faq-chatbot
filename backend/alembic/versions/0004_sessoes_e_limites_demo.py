"""sessões e limites de uso por IP

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09

Cria as tabelas de F03 (PRD §6 F03): `ciclo_sessao`, `sessao_chat`, `bloqueio_ip` e `mensagem_ip`. Nenhuma guarda o IP:
só o HMAC-SHA256 dele em hexadecimal, e o CHECK `ck_*_ip_hash_hex` recusa qualquer outro valor (Regra 4).
Sessões, ciclos e bloqueios não têm expurgo (PRD §7); `mensagem_ip` é podada na própria verificação do limite.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REGEX_HASH = "ip_hash ~ '^[0-9a-f]{64}$'"


def _ip_hash(tabela: str) -> sa.Column:
    return sa.Column("ip_hash", sa.CHAR(64), nullable=False)


def _check_hash(tabela: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(REGEX_HASH, name=f"ck_{tabela}_ip_hash_hex")


def upgrade() -> None:
    op.create_table(
        "ciclo_sessao",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), primary_key=True),
        _ip_hash("ciclo_sessao"),
        sa.Column("inicio", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fim", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sessoes_criadas", sa.Integer(), nullable=False, server_default="0"),
        _check_hash("ciclo_sessao"),
        sa.CheckConstraint("sessoes_criadas >= 0", name="ck_ciclo_sessao_sessoes"),
    )
    op.create_table(
        "sessao_chat",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _ip_hash("sessao_chat"),
        sa.Column("ciclo_id", sa.Integer(), nullable=False),
        sa.Column("criada_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("perguntas_respondidas", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ultima_mensagem_normalizada", sa.Text(), nullable=True),
        sa.Column("encerrada_em", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["ciclo_id"], ["ciclo_sessao.id"], name="fk_sessao_chat_ciclo"),
        _check_hash("sessao_chat"),
        sa.CheckConstraint("perguntas_respondidas >= 0", name="ck_sessao_chat_perguntas"),
    )
    op.create_table(
        "bloqueio_ip",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), primary_key=True),
        _ip_hash("bloqueio_ip"),
        sa.Column("motivo", sa.String(length=30), nullable=False),
        sa.Column("inicio", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fim", sa.DateTime(timezone=True), nullable=False),
        _check_hash("bloqueio_ip"),
        sa.CheckConstraint("motivo IN ('sessoes_esgotadas', 'entradas_invalidas')", name="ck_bloqueio_ip_motivo"),
    )
    op.create_table(
        "mensagem_ip",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        _ip_hash("mensagem_ip"),
        sa.Column("enviada_em", sa.DateTime(timezone=True), nullable=False),
        _check_hash("mensagem_ip"),
    )
    op.create_index("ix_ciclo_sessao_ip_hash_fim", "ciclo_sessao", ["ip_hash", "fim"])
    op.create_index("ix_sessao_chat_ip_hash", "sessao_chat", ["ip_hash"])
    op.create_index("ix_bloqueio_ip_ip_hash_fim", "bloqueio_ip", ["ip_hash", "fim"])
    op.create_index("ix_bloqueio_ip_inicio", "bloqueio_ip", ["inicio"])
    op.create_index("ix_mensagem_ip_ip_hash_enviada_em", "mensagem_ip", ["ip_hash", "enviada_em"])


def downgrade() -> None:
    # ordem inversa à da criação; `sessao_chat` depende de `ciclo_sessao`
    op.drop_table("mensagem_ip")
    op.drop_table("bloqueio_ip")
    op.drop_table("sessao_chat")
    op.drop_table("ciclo_sessao")
