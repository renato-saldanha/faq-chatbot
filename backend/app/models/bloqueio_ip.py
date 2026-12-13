from datetime import datetime

from sqlalchemy import CHAR, CheckConstraint, DateTime, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class BloqueioIp(Base):
    """Bloqueio de um IP (hash). Lido pelo painel de abuso (F06): nenhum IP, só o hash (Regra 4)."""

    __tablename__ = "bloqueio_ip"
    __table_args__ = (
        CheckConstraint("ip_hash ~ '^[0-9a-f]{64}$'", name="ck_bloqueio_ip_ip_hash_hex"),
        CheckConstraint("motivo IN ('sessoes_esgotadas', 'entradas_invalidas')", name="ck_bloqueio_ip_motivo"),
        Index("ix_bloqueio_ip_ip_hash_fim", "ip_hash", "fim"),
        Index("ix_bloqueio_ip_inicio", "inicio"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ip_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    motivo: Mapped[str] = mapped_column(String(30), nullable=False)
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fim: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
