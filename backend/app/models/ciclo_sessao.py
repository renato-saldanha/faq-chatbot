from datetime import datetime

from sqlalchemy import CHAR, CheckConstraint, DateTime, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CicloSessao(Base):
    """Ciclo de sessões de um IP (hash): começa na 1ª sessão sem ciclo aberto e dura DEMO_CYCLE_DAYS."""

    __tablename__ = "ciclo_sessao"
    __table_args__ = (
        CheckConstraint("ip_hash ~ '^[0-9a-f]{64}$'", name="ck_ciclo_sessao_ip_hash_hex"),
        CheckConstraint("sessoes_criadas >= 0", name="ck_ciclo_sessao_sessoes"),
        Index("ix_ciclo_sessao_ip_hash_fim", "ip_hash", "fim"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ip_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fim: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sessoes_criadas: Mapped[int] = mapped_column(nullable=False, default=0)
