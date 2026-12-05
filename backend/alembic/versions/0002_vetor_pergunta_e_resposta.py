"""vetor de pergunta e resposta

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04

Migration só de dados. Os vetores gravados até a 0001 vieram só da pergunta; a partir daqui o vetor de um item vem da
pergunta seguida da resposta (PRD §6 F01). Zerar todos faz a busca embedding/hybrid, ou `scripts/gerar_embeddings.py`,
gerar de novo com o texto certo. A descida zera também: o código anterior gera os seus a partir só da pergunta.
`interacao.embedding` não muda: guarda o vetor da pergunta do visitante, que continua indo sozinha ao gerador.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE faq_item SET embedding = NULL")


def downgrade() -> None:
    op.execute("UPDATE faq_item SET embedding = NULL")
