from collections.abc import AsyncGenerator
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from openai import APIError

from app.services.embedding_generator import BATCH_SIZE, EmbeddingBatch, EmbeddingBatchGenerator

MODELO = "text-embedding-3-small"
DIM = 1536


def _vetor(texto: str) -> list[float]:
    base = float(sum(texto.encode("utf-8")) % 997)
    return [base] + [0.0] * (DIM - 1)


def _resposta(textos: list[str], embaralhar: bool = False) -> SimpleNamespace:
    data = [SimpleNamespace(index=i, embedding=_vetor(t)) for i, t in enumerate(textos)]
    if embaralhar:
        data = list(reversed(data))
    return SimpleNamespace(data=data)


def _client(falhar_na_chamada: int | None = None, embaralhar: bool = False) -> AsyncMock:
    client = AsyncMock()
    chamadas = {"n": 0}

    async def create(model: str, input: list[str]) -> SimpleNamespace:
        chamadas["n"] += 1
        if falhar_na_chamada is not None and chamadas["n"] >= falhar_na_chamada:
            raise APIError("falha simulada", request=MagicMock(), body=None)
        return _resposta(input, embaralhar)

    client.embeddings.create.side_effect = create
    return client


def test_batch_size_e_100() -> None:
    assert BATCH_SIZE == 100


@pytest.mark.asyncio
async def test_generate_um_lote_preserva_ordem() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = ["qual o prazo de entrega", "como recupero minha senha", "qual o prazo de entrega"]

    batch = await generator.generate(textos)

    client.embeddings.create.assert_awaited_once_with(model=MODELO, input=textos)
    assert batch.modelo == MODELO
    assert batch.textos == tuple(textos)
    assert len(batch.vetores) == 3
    assert all(len(v) == DIM for v in batch.vetores)
    assert batch.vetores[0] == batch.vetores[2]
    assert batch.vetores[0] != batch.vetores[1]


@pytest.mark.asyncio
async def test_generate_150_textos_faz_dois_lotes() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = [f"texto {i:03d}" for i in range(1, 151)]

    batch = await generator.generate(textos)

    entradas = [c.kwargs["input"] for c in client.embeddings.create.await_args_list]
    assert [len(e) for e in entradas] == [100, 50]
    assert entradas[0] == textos[:100]
    assert entradas[1] == textos[100:]
    assert batch.textos == tuple(textos)
    assert len(batch.vetores) == 150


@pytest.mark.asyncio
async def test_generate_lista_vazia_nao_chama_api() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)

    batch = await generator.generate([])

    client.embeddings.create.assert_not_awaited()
    assert batch == EmbeddingBatch(modelo=MODELO, textos=(), vetores=())


@pytest.mark.asyncio
async def test_iter_batches_entrega_lote_antes_da_falha() -> None:
    client = _client(falhar_na_chamada=2)
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = [f"texto {i:03d}" for i in range(1, 151)]
    entregues: list[EmbeddingBatch] = []

    with pytest.raises(APIError):
        async for lote in generator.iter_batches(textos):
            entregues.append(lote)

    assert len(entregues) == 1
    assert entregues[0].textos == tuple(textos[:100])
    assert len(entregues[0].vetores) == 100


@pytest.mark.asyncio
async def test_iter_batches_nao_pede_o_proximo_lote_antes_de_o_consumidor_voltar() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = [f"texto {i:03d}" for i in range(1, 151)]

    iterador = cast(AsyncGenerator[EmbeddingBatch, None], generator.iter_batches(textos))
    primeiro = await anext(iterador)

    assert len(primeiro.textos) == 100
    assert client.embeddings.create.await_count == 1
    await iterador.aclose()


@pytest.mark.asyncio
async def test_ordena_resposta_por_index() -> None:
    client = _client(embaralhar=True)
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = ["a", "bb", "ccc"]

    batch = await generator.generate(textos)

    assert batch.vetores == tuple(_vetor(t) for t in textos)
