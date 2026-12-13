import uuid
from datetime import datetime

from sqlalchemy import CHAR, CheckConstraint, DateTime, ForeignKey, Index, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SessaoChat(Base):
    """Sessão de chat do modo demonstração: uma por carregamento da página (PRD §6 F03)."""

    __tablename__ = "sessao_chat"
    __table_args__ = (
        CheckConstraint("ip_hash ~ '^[0-9a-f]{64}$'", name="ck_sessao_chat_ip_hash_hex"),
        CheckConstraint("perguntas_respondidas >= 0", name="ck_sessao_chat_perguntas"),
        Index("ix_sessao_chat_ip_hash", "ip_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ip_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    ciclo_id: Mapped[int] = mapped_column(ForeignKey("ciclo_sessao.id", name="fk_sessao_chat_ciclo"), nullable=False)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    perguntas_respondidas: Mapped[int] = mapped_column(nullable=False, default=0)
    ultima_mensagem_normalizada: Mapped[str | None] = mapped_column(Text, nullable=True)
    encerrada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
