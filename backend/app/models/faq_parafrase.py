from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FaqParafrase(Base):
    """Outra forma de perguntar o que um item responde; o score do item é o maior cosseno entre o dele e os delas.

    Sem `relationship` com `FaqItem`: a busca e a geração pendente leem as paráfrases por consulta própria, e a
    exclusão do item as apaga pelo `ON DELETE CASCADE` do banco (spec da F01, D17).
    """

    __tablename__ = "faq_parafrase"

    id: Mapped[int] = mapped_column(primary_key=True)
    faq_item_id: Mapped[int] = mapped_column(ForeignKey("faq_item.id", ondelete="CASCADE"), nullable=False, index=True)
    texto: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)
