"""paráfrases do item

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-05

Cria `faq_parafrase`: cada item pode ter paráfrases, e o score do item na busca embedding é o maior cosseno entre a
pergunta e os vetores do item e das paráfrases dele (PRD §6 F01). Excluir o item apaga as paráfrases pela cascata.
A tabela nasce vazia; o seed acrescenta as paráfrases dos itens iguais aos dele, sem vetor.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "faq_parafrase",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("faq_item_id", sa.Integer(), sa.ForeignKey("faq_item.id", ondelete="CASCADE"), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
    )
    op.create_index("ix_faq_parafrase_faq_item_id", "faq_parafrase", ["faq_item_id"])


def downgrade() -> None:
    op.drop_index("ix_faq_parafrase_faq_item_id", table_name="faq_parafrase")
    op.drop_table("faq_parafrase")
