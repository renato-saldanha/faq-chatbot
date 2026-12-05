"""Prepara no banco local os estados de `Persistent state` do contrato da F01.

Uso (de backend/, com DATABASE_URL apontando para o Postgres migrado):
    python -m tests.fakes.prepare_state <estado>

Estados:
  seed-50-sem-vetor   apaga o conteúdo do banco local e recria as 6 categorias e os 50 itens do seed, sem embedding
  seed-50-com-vetor   igual ao anterior, com o embedding que o dublê da API devolveria para o texto de cada item
                      (a pergunta seguida da resposta, normalizadas)
  base-150-sem-vetor  seed-50-sem-vetor mais 100 itens ativos em Suporte Técnico (`Pergunta extra de teste NNN?`)
  base-0001-com-vetor desce o banco para a revisão 0001 do Alembic (a anterior à migration que zera os vetores) e
                      prepara nele o seed-50-com-vetor; é o ponto de partida do CLI-MIGRATE-01
  demo-sem-vetor      só zera o `embedding` de todos os itens (é o que se faz no banco da demo antes do E2E-DEMO-01)

Os quatro primeiros apagam dados e por isso só rodam contra banco local (127.0.0.1, localhost ou o serviço `postgres`
do Docker Compose). `demo-sem-vetor` não apaga nada e roda contra qualquer banco.
"""

import asyncio
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select, text

from app.config import get_settings
from app.db import async_session_maker
from app.models import Categoria, FaqItem
from app.repositories.faq_repository import FaqRepository
from app.services.similarity_service import texto_do_item
from scripts.seed_faq import seed
from tests.fakes.openai_embeddings_stub import vetor_para

ESTADOS = ("seed-50-sem-vetor", "seed-50-com-vetor", "base-150-sem-vetor", "base-0001-com-vetor", "demo-sem-vetor")
COM_VETOR = ("seed-50-com-vetor", "base-0001-com-vetor")
REVISAO_ANTERIOR = "0001"
RAIZ_DO_BACKEND = Path(__file__).resolve().parents[2]
HOSTS_LOCAIS = {"127.0.0.1", "localhost", "postgres"}
CATEGORIA_EXTRAS = "Suporte Técnico"
RESPOSTA_EXTRA = "Resposta extra de teste."


def perguntas_extras() -> list[str]:
    return [f"Pergunta extra de teste {n:03d}?" for n in range(1, 101)]


def vetor_do_item(pergunta: str, resposta: str) -> list[float]:
    return vetor_para(texto_do_item(pergunta, resposta))


def exigir_banco_local(url: str) -> None:
    host = urlsplit(url).hostname
    if host not in HOSTS_LOCAIS:
        print(f"Recusado: este estado apaga dados e só roda em banco local (host atual: {host})", file=sys.stderr)
        raise SystemExit(2)


def _alembic(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", *args], cwd=RAIZ_DO_BACKEND, check=True)


async def _recriar_seed() -> None:
    async with async_session_maker() as session:
        await session.execute(text("TRUNCATE interacao, faq_item, categoria RESTART IDENTITY CASCADE"))
        await session.commit()
    await seed()


async def _acrescentar_extras() -> None:
    async with async_session_maker() as session:
        categoria_id = (
            await session.execute(select(Categoria.id).where(Categoria.nome == CATEGORIA_EXTRAS))
        ).scalar_one()
        session.add_all(
            FaqItem(categoria_id=categoria_id, pergunta=pergunta, resposta=RESPOSTA_EXTRA, ativo=True)
            for pergunta in perguntas_extras()
        )
        await session.commit()


async def _gravar_vetores_do_duble() -> None:
    async with async_session_maker() as session:
        repository = FaqRepository(session)
        itens = await repository.list_all(only_active=True)
        await repository.save_embedding_batch(
            [(item.id, vetor_do_item(item.pergunta, item.resposta)) for item in itens]
        )


async def _zerar_vetores() -> None:
    async with async_session_maker() as session:
        await session.execute(text("UPDATE faq_item SET embedding = NULL"))
        await session.commit()


async def preparar(estado: str) -> str:
    if estado != "demo-sem-vetor":
        exigir_banco_local(get_settings().database_url)
        if estado == "base-0001-com-vetor":
            # Descer antes de gravar: a descida da migration seguinte também zera os vetores.
            _alembic("downgrade", REVISAO_ANTERIOR)
        await _recriar_seed()
        if estado == "base-150-sem-vetor":
            await _acrescentar_extras()
        if estado in COM_VETOR:
            await _gravar_vetores_do_duble()
    else:
        await _zerar_vetores()
    return await _resumo(estado)


async def _resumo(estado: str) -> str:
    async with async_session_maker() as session:
        total, com_vetor = (
            await session.execute(text("SELECT count(*), count(embedding) FROM faq_item WHERE ativo"))
        ).one()
    return f"{estado}: {total} itens ativos, {com_vetor} com embedding"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in ESTADOS:
        print(f"Uso: python -m tests.fakes.prepare_state <{'|'.join(ESTADOS)}>", file=sys.stderr)
        return 2
    print(asyncio.run(preparar(args[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
