import uuid
from datetime import datetime

from sqlalchemy import CHAR, CheckConstraint, DateTime, ForeignKey, Identity, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TentativaInvalida(Base):
    """Uma entrada inválida de uma sessão do modo demonstração (PRD §6 F04). Lida pelo painel de abuso (F06).

    Guarda só o hash do IP (Regra 4) e nunca o texto da mensagem: a última mensagem fica na sessão.
    """

    __tablename__ = "tentativa_invalida"
    __table_args__ = (
        CheckConstraint("ip_hash ~ '^[0-9a-f]{64}$'", name="ck_tentativa_invalida_ip_hash_hex"),
        CheckConstraint("tipo IN ('vazia', 'repetida', 'sem_sentido')", name="ck_tentativa_invalida_tipo"),
        Index("ix_tentativa_invalida_sessao_id", "sessao_id"),
        Index("ix_tentativa_invalida_criada_em", "criada_em"),
    )

    id: Mapped[int] = mapped_column(Identity(always=False), primary_key=True)
    sessao_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("sessao_chat.id", name="fk_tentativa_invalida_sessao"), nullable=False
    )
    ip_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
