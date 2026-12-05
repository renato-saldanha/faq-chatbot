from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

from openai import AsyncOpenAI

BATCH_SIZE = 100


@dataclass(frozen=True)
class EmbeddingBatch:
    """Resultado de um lote: os textos enviados e um vetor por texto, na mesma ordem."""

    modelo: str
    textos: tuple[str, ...]
    vetores: tuple[list[float], ...]


class EmbeddingBatchGenerator:
    """Gera embeddings em lotes de até BATCH_SIZE textos por chamada à API.

    Serviço público (consumido por F02 e F07): recebe textos já normalizados e não guarda nada entre chamadas.
    `openai.APIError` é propagada sem embrulhar.
    """

    def __init__(self, client: AsyncOpenAI, modelo: str) -> None:
        self._client = client
        self._modelo = modelo

    async def iter_batches(self, textos: Sequence[str]) -> AsyncIterator[EmbeddingBatch]:
        """Entrega cada lote assim que a chamada volta; o próximo só é pedido quando o consumidor volta ao laço."""
        for inicio in range(0, len(textos), BATCH_SIZE):
            lote = list(textos[inicio : inicio + BATCH_SIZE])
            response = await self._client.embeddings.create(model=self._modelo, input=lote)
            ordenados = sorted(response.data, key=lambda d: d.index)
            yield EmbeddingBatch(
                modelo=self._modelo,
                textos=tuple(lote),
                vetores=tuple(list(d.embedding) for d in ordenados),
            )

    async def generate(self, textos: Sequence[str]) -> EmbeddingBatch:
        """Consome todos os lotes e devolve um único EmbeddingBatch, na ordem da entrada."""
        todos_textos: list[str] = []
        todos_vetores: list[list[float]] = []
        async for lote in self.iter_batches(textos):
            todos_textos.extend(lote.textos)
            todos_vetores.extend(lote.vetores)
        return EmbeddingBatch(modelo=self._modelo, textos=tuple(todos_textos), vetores=tuple(todos_vetores))
