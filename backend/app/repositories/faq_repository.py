from collections.abc import Sequence
from typing import cast

from sqlalchemy import Table, bindparam, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Categoria, FaqItem


class FaqRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self, only_active: bool = True) -> list[FaqItem]:
        query = select(FaqItem).options(selectinload(FaqItem.categoria))
        if only_active:
            query = query.where(FaqItem.ativo.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_by_id(self, faq_item_id: int) -> FaqItem | None:
        query = select(FaqItem).options(selectinload(FaqItem.categoria)).where(FaqItem.id == faq_item_id)
        result = await self._session.execute(query)
        return result.scalar_one_or_none()

    async def create(self, categoria_id: int, pergunta: str, resposta: str, ativo: bool = True) -> FaqItem:
        item = FaqItem(categoria_id=categoria_id, pergunta=pergunta, resposta=resposta, ativo=ativo)
        self._session.add(item)
        await self._session.commit()
        await self._session.refresh(item, attribute_names=["categoria"])
        return item

    async def update(
        self, faq_item_id: int, categoria_id: int, pergunta: str, resposta: str, ativo: bool
    ) -> FaqItem | None:
        item = await self.get_by_id(faq_item_id)
        if item is None:
            return None
        if item.pergunta != pergunta:
            # O embedding é o vetor do texto antigo; zerar faz o backend embedding/hybrid recalcular
            # na próxima consulta (ensure_embeddings só preenche itens com embedding None).
            item.embedding = None
        item.categoria_id = categoria_id
        item.pergunta = pergunta
        item.resposta = resposta
        item.ativo = ativo
        await self._session.commit()
        await self._session.refresh(item, attribute_names=["categoria"])
        return item

    async def delete(self, faq_item_id: int) -> bool:
        item = await self.get_by_id(faq_item_id)
        if item is None:
            return False
        await self._session.delete(item)
        await self._session.commit()
        return True

    async def save_embeddings(self, itens: list[FaqItem]) -> None:
        """Persiste o `embedding` já atribuído em memória a cada item (não recalcula nada)."""
        if itens:
            await self._session.commit()

    async def save_embedding_batch(self, pares: Sequence[tuple[int, list[float]]]) -> None:
        """Grava os vetores de um lote (`(faq_item_id, vetor)`) com um UPDATE por id e confirma a transação.

        Um item apagado entre a leitura e a gravação afeta 0 linhas, sem erro; lista vazia não toca o banco.
        """
        if not pares:
            return
        tabela = cast(Table, FaqItem.__table__)
        statement = update(tabela).where(tabela.c.id == bindparam("alvo_id")).values(embedding=bindparam("vetor"))
        await self._session.execute(
            statement, [{"alvo_id": faq_item_id, "vetor": vetor} for faq_item_id, vetor in pares]
        )
        await self._session.commit()

    async def find_nearest_by_embedding(
        self, query_vector: list[float], candidate_ids: list[int]
    ) -> tuple[FaqItem, float] | None:
        """Retorna o FaqItem mais próximo do vetor por distância de cosseno (pgvector), entre `candidate_ids`."""
        query = (
            select(FaqItem, FaqItem.embedding.cosine_distance(query_vector).label("distance"))
            .where(FaqItem.id.in_(candidate_ids))
            .order_by("distance")
            .limit(1)
        )
        row = (await self._session.execute(query)).first()
        if row is None:
            return None
        best_item, distance = row
        return best_item, distance

    async def list_categorias(self) -> list[Categoria]:
        result = await self._session.execute(select(Categoria))
        return list(result.scalars().all())

    async def create_categoria(self, nome: str, slug: str) -> Categoria:
        categoria = Categoria(nome=nome, slug=slug)
        self._session.add(categoria)
        await self._session.commit()
        await self._session.refresh(categoria)
        return categoria
