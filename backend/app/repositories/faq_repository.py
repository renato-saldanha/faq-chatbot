from collections.abc import Sequence
from typing import NamedTuple, cast

from sqlalchemy import Table, bindparam, delete, func, select, union_all, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.models import Categoria, FaqItem, FaqParafrase


class VetorDoItem(NamedTuple):
    """O vetor de um item e a pergunta e a resposta lidas antes de gerá-lo: o texto de onde ele saiu."""

    faq_item_id: int
    pergunta: str
    resposta: str
    vetor: list[float]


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
        if item.pergunta != pergunta or item.resposta != resposta:
            # O embedding vem da pergunta seguida da resposta (PRD §6 F01); com o texto antigo ele fica errado.
            # Zerar faz o backend embedding/hybrid recalcular na próxima consulta (ensure_embeddings só preenche
            # itens com embedding None).
            item.embedding = None
            # Lido sem vetor (pendente), `embedding = None` não muda o atributo e o ORM o deixaria fora do UPDATE: um
            # lote do texto antigo gravado depois da leitura (a guarda de `save_embedding_batch` ainda vê o texto
            # antigo) ficaria no texto novo. Marcar força `embedding = NULL` no UPDATE (spec da F01, Assumption 44).
            flag_modified(item, "embedding")
            # As paráfrases foram escritas para o texto antigo; com o novo, podem apontar a pergunta errada para o
            # item. Saem na mesma transação da edição (spec da F01, D21).
            await self._session.execute(delete(FaqParafrase).where(FaqParafrase.faq_item_id == faq_item_id))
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

    async def save_embedding_batch(self, vetores: Sequence[VetorDoItem]) -> None:
        """Grava os vetores de um lote de itens com um UPDATE por id e confirma a transação.

        Só grava se a pergunta e a resposta do item ainda forem as lidas antes da geração: uma edição no meio dela
        já zerou o vetor (`update`), e o vetor do texto antigo não pode voltar ao item (spec da F01, D21). A
        comparação é com o texto cru, como a da edição. Item apagado ou editado afeta 0 linhas, sem erro, e a
        consulta seguinte gera o vetor do texto novo; lista vazia não toca o banco.
        """
        if not vetores:
            return
        tabela = cast(Table, FaqItem.__table__)
        statement = (
            update(tabela)
            .where(
                tabela.c.id == bindparam("alvo_id"),
                tabela.c.pergunta == bindparam("pergunta_lida"),
                tabela.c.resposta == bindparam("resposta_lida"),
            )
            .values(embedding=bindparam("vetor"))
        )
        await self._session.execute(
            statement,
            [
                {"alvo_id": v.faq_item_id, "pergunta_lida": v.pergunta, "resposta_lida": v.resposta, "vetor": v.vetor}
                for v in vetores
            ],
        )
        await self._session.commit()

    async def save_parafrase_embedding_batch(self, pares: Sequence[tuple[int, list[float]]]) -> None:
        """Grava os vetores de um lote de paráfrases (`(faq_parafrase_id, vetor)`), como `save_embedding_batch`."""
        await self._gravar_vetores(cast(Table, FaqParafrase.__table__), pares)

    async def _gravar_vetores(self, tabela: Table, pares: Sequence[tuple[int, list[float]]]) -> None:
        if not pares:
            return
        statement = update(tabela).where(tabela.c.id == bindparam("alvo_id")).values(embedding=bindparam("vetor"))
        await self._session.execute(statement, [{"alvo_id": alvo_id, "vetor": vetor} for alvo_id, vetor in pares])
        await self._session.commit()

    async def list_parafrases_without_embedding(self, faq_item_ids: Sequence[int]) -> list[FaqParafrase]:
        """Paráfrases sem vetor dos itens dados, em ordem de `id` (a ordem em que entram nos lotes)."""
        if not faq_item_ids:
            return []
        query = (
            select(FaqParafrase)
            .where(FaqParafrase.faq_item_id.in_(faq_item_ids), FaqParafrase.embedding.is_(None))
            .order_by(FaqParafrase.id)
        )
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def count_parafrases_with_embedding(self, faq_item_ids: Sequence[int]) -> int:
        """Quantas paráfrases dos itens dados já têm vetor."""
        if not faq_item_ids:
            return 0
        query = select(func.count(FaqParafrase.embedding)).where(FaqParafrase.faq_item_id.in_(faq_item_ids))
        return int((await self._session.execute(query)).scalar_one())

    async def find_nearest_by_embedding(
        self, query_vector: list[float], candidate_ids: list[int]
    ) -> tuple[FaqItem, float] | None:
        """Retorna o item mais próximo do vetor entre `candidate_ids` e a distância de cosseno (pgvector).

        A distância de um item é a menor entre a do vetor dele e as dos vetores das paráfrases dele, num único
        cálculo no Postgres: o score é o maior cosseno (spec da F01, D22). Vetores ainda nulos ficam de fora.
        """
        do_item = select(
            FaqItem.id.label("faq_item_id"), FaqItem.embedding.cosine_distance(query_vector).label("distancia")
        ).where(FaqItem.id.in_(candidate_ids), FaqItem.embedding.is_not(None))
        das_parafrases = select(
            FaqParafrase.faq_item_id.label("faq_item_id"),
            FaqParafrase.embedding.cosine_distance(query_vector).label("distancia"),
        ).where(FaqParafrase.faq_item_id.in_(candidate_ids), FaqParafrase.embedding.is_not(None))
        distancias = union_all(do_item, das_parafrases).subquery("d")
        query = (
            select(FaqItem, distancias.c.distancia)
            .join(distancias, FaqItem.id == distancias.c.faq_item_id)
            .order_by(distancias.c.distancia)
            .limit(1)
        )
        row = (await self._session.execute(query)).first()
        if row is None:
            return None
        best_item, distance = row
        return best_item, distance

    async def rank_by_embedding(
        self, query_vector: list[float], candidate_ids: list[int], limit: int
    ) -> list[tuple[int, float]]:
        """Os `limit` itens mais próximos do vetor entre `candidate_ids`: pares (`faq_item_id`, menor distância).

        Mesma subconsulta de `find_nearest_by_embedding` (a distância de um item é a menor entre a do vetor dele e
        as das paráfrases dele), agrupada por item e ordenada por distância e `faq_item_id`. Só a avaliação usa
        (spec da F01, D30 e D31); o chat continua na consulta do melhor item. O `limit` vai como parâmetro.
        """
        do_item = select(
            FaqItem.id.label("faq_item_id"), FaqItem.embedding.cosine_distance(query_vector).label("distancia")
        ).where(FaqItem.id.in_(candidate_ids), FaqItem.embedding.is_not(None))
        das_parafrases = select(
            FaqParafrase.faq_item_id.label("faq_item_id"),
            FaqParafrase.embedding.cosine_distance(query_vector).label("distancia"),
        ).where(FaqParafrase.faq_item_id.in_(candidate_ids), FaqParafrase.embedding.is_not(None))
        distancias = union_all(do_item, das_parafrases).subquery("d")
        menor_distancia = func.min(distancias.c.distancia)
        query = (
            select(distancias.c.faq_item_id, menor_distancia.label("distancia"))
            .group_by(distancias.c.faq_item_id)
            .order_by(menor_distancia, distancias.c.faq_item_id)
            .limit(limit)
        )
        rows = (await self._session.execute(query)).all()
        return [(int(faq_item_id), float(distancia)) for faq_item_id, distancia in rows]

    async def list_categorias(self) -> list[Categoria]:
        result = await self._session.execute(select(Categoria))
        return list(result.scalars().all())

    async def create_categoria(self, nome: str, slug: str) -> Categoria:
        categoria = Categoria(nome=nome, slug=slug)
        self._session.add(categoria)
        await self._session.commit()
        await self._session.refresh(categoria)
        return categoria
