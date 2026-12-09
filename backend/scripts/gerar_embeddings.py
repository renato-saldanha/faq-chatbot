"""Pré-gera o embedding dos itens ativos do FAQ e das paráfrases deles que ainda não têm (idempotente).

Uso (de backend/):
    python -m scripts.gerar_embeddings

Lê OPENAI_API_KEY, OPENAI_MODEL, DATABASE_URL e, se presente, OPENAI_BASE_URL. Não depende de SIMILARITY_BACKEND.
Os itens vão primeiro, por `id`, e as paráfrases depois, nos mesmos lotes. Cada lote de até 100 textos é gravado
assim que volta; se a API falhar no meio ou responder fora do formato dela, os lotes concluídos continuam no banco e
uma nova execução conclui só os pendentes.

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
from app.services.embedding_generator import RespostaForaDoFormato
from app.services.similarity_service import _motivo_da_falha, gravar_lote, vetores_pendentes


async def run() -> int:
    if not get_settings().openai_api_key.strip():
        print("OPENAI_API_KEY não definida: nada foi gerado", file=sys.stderr)
        return 1

    generator = get_embedding_generator()
    async with async_session_maker() as session:
        repository = FaqRepository(session)
        itens = await repository.list_all(only_active=True)
        ids_ativos = [item.id for item in itens]
        parafrases = await repository.list_parafrases_without_embedding(ids_ativos)
        existentes = sum(1 for item in itens if item.embedding is not None)
        existentes += await repository.count_parafrases_with_embedding(ids_ativos)
        pendentes = vetores_pendentes(itens, parafrases)

        gerados = 0
        try:
            async for lote in generator.iter_batches([pendente.texto for pendente in pendentes]):
                fim = gerados + len(lote.vetores)
                await gravar_lote(repository, pendentes[gerados:fim], lote.vetores)
                gerados = fim
        except (APIError, RespostaForaDoFormato) as exc:
            print(f"{gerados} gerados antes da falha; rode de novo para concluir", file=sys.stderr)
            print(f"Motivo: {_motivo_da_falha(exc)}", file=sys.stderr)
            return 1

    print(f"{gerados} embeddings gerados, {existentes} já existiam")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
