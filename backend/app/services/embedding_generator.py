import math
from collections.abc import AsyncIterator, Awaitable, Sequence
from dataclasses import dataclass
from typing import TypeGuard, TypeVar

from openai import APIError, AsyncOpenAI

BATCH_SIZE = 100
# Dimensão do vetor de text-embedding-3-small, a das colunas `Vector(1536)` (Regra 3).
EMBEDDING_DIMENSIONS = 1536

T = TypeVar("T")


class RespostaForaDoFormato(Exception):
    """A API respondeu sem erro, mas com um corpo fora do formato dela (por exemplo, a página HTML de um proxy)."""


async def aguardar_a_api(chamada: Awaitable[T]) -> T:
    """Aguarda uma chamada do SDK da OpenAI; um erro que não é `APIError` vira `RespostaForaDoFormato`.

    O SDK não valida o corpo de uma resposta 200: um corpo que não é JSON levanta `JSONDecodeError`, um aninhamento
    fundo levanta `RecursionError` e um número grande demais levanta `OverflowError`. Quem chama trata
    `RespostaForaDoFormato` como falha da API, sem erro 500 (Regra 1). A mensagem leva só o tipo do erro, nunca o
    corpo (Regra 22).
    """
    try:
        return await chamada
    except APIError:
        raise
    except Exception as exc:
        raise RespostaForaDoFormato(f"a leitura da resposta falhou com {type(exc).__name__}") from exc


@dataclass(frozen=True)
class EmbeddingBatch:
    """Resultado de um lote: os textos enviados e um vetor por texto, na mesma ordem."""

    modelo: str
    textos: tuple[str, ...]
    vetores: tuple[list[float], ...]


class EmbeddingBatchGenerator:
    """Gera embeddings em lotes de até BATCH_SIZE textos por chamada à API.

    Serviço público (consumido por F02 e F07): recebe textos já normalizados e não guarda nada entre chamadas.
    `openai.APIError` é propagada sem embrulhar; uma resposta fora do formato da API levanta `RespostaForaDoFormato`.
    """

    def __init__(self, client: AsyncOpenAI, modelo: str) -> None:
        self._client = client
        self._modelo = modelo

    async def iter_batches(self, textos: Sequence[str]) -> AsyncIterator[EmbeddingBatch]:
        """Entrega cada lote assim que a chamada volta; o próximo só é pedido quando o consumidor volta ao laço."""
        for inicio in range(0, len(textos), BATCH_SIZE):
            lote = list(textos[inicio : inicio + BATCH_SIZE])
            response = await aguardar_a_api(self._client.embeddings.create(model=self._modelo, input=lote))
            yield EmbeddingBatch(
                modelo=self._modelo,
                textos=tuple(lote),
                vetores=_vetores_da_resposta(response, len(lote)),
            )

    async def generate(self, textos: Sequence[str]) -> EmbeddingBatch:
        """Consome todos os lotes e devolve um único EmbeddingBatch, na ordem da entrada."""
        todos_textos: list[str] = []
        todos_vetores: list[list[float]] = []
        async for lote in self.iter_batches(textos):
            todos_textos.extend(lote.textos)
            todos_vetores.extend(lote.vetores)
        return EmbeddingBatch(modelo=self._modelo, textos=tuple(todos_textos), vetores=tuple(todos_vetores))


def _vetores_da_resposta(response: object, quantidade: int) -> tuple[list[float], ...]:
    """Os vetores na ordem dos textos, conferidos contra o formato da API, que o SDK não confere.

    Um vetor por texto, índices de 0 a `quantidade - 1` sem repetição e `EMBEDDING_DIMENSIONS` números finitos em cada
    vetor. Fora disso, `RespostaForaDoFormato`, em vez de um erro adiante, ao gravar ou comparar o vetor no Postgres.
    """
    dados = getattr(response, "data", None)
    if not isinstance(dados, list) or len(dados) != quantidade:
        raise RespostaForaDoFormato("a resposta não traz um vetor por texto")
    por_indice: dict[int, list[float]] = {}
    for dado in dados:
        indice = getattr(dado, "index", None)
        vetor = getattr(dado, "embedding", None)
        if type(indice) is not int or not 0 <= indice < quantidade or indice in por_indice:
            raise RespostaForaDoFormato("a resposta traz um índice inválido")
        if not _e_vetor_valido(vetor):
            raise RespostaForaDoFormato("a resposta traz um vetor inválido")
        por_indice[indice] = list(vetor)
    return tuple(por_indice[i] for i in range(quantidade))


def _e_vetor_valido(vetor: object) -> TypeGuard[list[float]]:
    # O SDK converte em float todo inteiro do JSON (um inteiro grande demais já levanta OverflowError ali); o que não é
    # float, como texto, null ou lista, e o NaN e o infinito, que o pgvector recusa, ficam fora.
    return (
        isinstance(vetor, list)
        and len(vetor) == EMBEDDING_DIMENSIONS
        and all(type(v) is float and math.isfinite(v) for v in vetor)
    )
