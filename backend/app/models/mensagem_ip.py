from datetime import datetime

from sqlalchemy import CHAR, BigInteger, CheckConstraint, DateTime, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MensagemIp(Base):
    """Horário de uma mensagem aceita pelo limite por minuto: a janela deslizante de 60 s por IP (hash)."""

    __tablename__ = "mensagem_ip"
    __table_args__ = (
        CheckConstraint("ip_hash ~ '^[0-9a-f]{64}$'", name="ck_mensagem_ip_ip_hash_hex"),
        Index("ix_mensagem_ip_ip_hash_enviada_em", "ip_hash", "enviada_em"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ip_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    enviada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
