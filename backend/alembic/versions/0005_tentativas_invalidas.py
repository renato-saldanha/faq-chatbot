"""tentativas de entrada inválida

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-14

Cria a tabela de F04 (PRD §6 F04): `tentativa_invalida`, uma linha por entrada inválida de uma sessão. Guarda só o
HMAC-SHA256 do IP em hexadecimal, e o CHECK `ck_tentativa_invalida_ip_hash_hex` recusa qualquer outro valor (Regra 4);
o texto da mensagem não é guardado. Sem expurgo (PRD §7). A descida apaga a tabela e as tentativas gravadas com ela.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tentativa_invalida",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), primary_key=True),
        sa.Column("sessao_id", sa.Uuid(), nullable=False),
        sa.Column("ip_hash", sa.CHAR(64), nullable=False),
        sa.Column("tipo", sa.String(length=20), nullable=False),
        sa.Column("criada_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["sessao_id"], ["sessao_chat.id"], name="fk_tentativa_invalida_sessao"),
        sa.CheckConstraint("ip_hash ~ '^[0-9a-f]{64}$'", name="ck_tentativa_invalida_ip_hash_hex"),
        sa.CheckConstraint("tipo IN ('vazia', 'repetida', 'sem_sentido')", name="ck_tentativa_invalida_tipo"),
    )
    op.create_index("ix_tentativa_invalida_sessao_id", "tentativa_invalida", ["sessao_id"])
    op.create_index("ix_tentativa_invalida_criada_em", "tentativa_invalida", ["criada_em"])


def downgrade() -> None:
    op.drop_table("tentativa_invalida")
