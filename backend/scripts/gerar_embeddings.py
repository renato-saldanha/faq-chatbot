"""Pré-gera o embedding de todos os itens ativos do FAQ que ainda não têm (idempotente).

Uso (de backend/):
    python -m scripts.gerar_embeddings

Lê OPENAI_API_KEY, OPENAI_MODEL, DATABASE_URL e, se presente, OPENAI_BASE_URL. Não depende de SIMILARITY_BACKEND.
Cada lote de até 100 textos é gravado assim que volta; se a API falhar no meio, os lotes concluídos continuam no
banco e uma nova execução conclui só os pendentes.

Saída: `N embeddings gerados, M já existiam` (stdout, código 0); `OPENAI_API_KEY não definida: nada foi gerado` ou
`N gerados antes da falha; rode de novo para concluir` (stderr, código 1).
"""

import asyncio
import sys

from openai import APIError

from app.api._deps import get_embedding_generator
from app.config import get_settings
from app.db import async_session_maker
from app.repositories.faq_repository import FaqRepository
from app.services.similarity_service import texto_do_item


async def run() -> int:
    if not get_settings().openai_api_key.strip():
        print("OPENAI_API_KEY não definida: nada foi gerado", file=sys.stderr)
        return 1

    generator = get_embedding_generator()
    async with async_session_maker() as session:
        repository = FaqRepository(session)
        itens = await repository.list_all(only_active=True)
        existentes = sum(1 for item in itens if item.embedding is not None)
        pendentes = sorted((item for item in itens if item.embedding is None), key=lambda item: item.id)
        ids = [item.id for item in pendentes]
        textos = [texto_do_item(item.pergunta, item.resposta) for item in pendentes]

        gerados = 0
        try:
            async for lote in generator.iter_batches(textos):
                fim = gerados + len(lote.vetores)
                await repository.save_embedding_batch(list(zip(ids[gerados:fim], lote.vetores, strict=True)))
                gerados = fim
        except APIError as exc:
            print(f"{gerados} gerados antes da falha; rode de novo para concluir", file=sys.stderr)
            status = getattr(exc, "status_code", None)
            motivo = f"{type(exc).__name__} (HTTP {status})" if status else type(exc).__name__
            print(f"Motivo: {motivo}", file=sys.stderr)
            return 1

    print(f"{gerados} embeddings gerados, {existentes} já existiam")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
