"""Infraestrutura dos testes com Postgres real (spec da F03, Assumption 18).

Sem TEST_DATABASE_URL, tudo aqui é pulado com o motivo. Com ela, a base de teste é recriada do zero (schema público
apagado), recebe `alembic upgrade head` e o seed versionado, e as tabelas da F03 e da F04 são esvaziadas antes de
cada teste.
O teste apaga o schema: o host precisa ser local, o nome do banco precisa ter `test` como palavra (`faq_test`) e a URL
não pode ter parâmetros na query, que trocam o host ou o banco da conexão.
"""

import asyncio
import os
import re
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import Settings

RAIZ_DO_BACKEND = Path(__file__).resolve().parents[2]
HOSTS_LOCAIS = {"127.0.0.1", "localhost", "::1"}
PALAVRAS_DE_BANCO_DE_TESTE = {"test", "tests", "teste", "testes"}
TABELAS_F03 = "tentativa_invalida, mensagem_ip, bloqueio_ip, sessao_chat, ciclo_sessao"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    pasta = Path(__file__).parent
    for item in items:
        if pasta in Path(str(item.path)).parents:
            item.add_marker(pytest.mark.postgres)


def _ambiente_do_subprocesso(url: str) -> dict[str, str]:
    ambiente = {nome: valor for nome, valor in os.environ.items() if nome not in ("DEMO_MODE", "IP_HASH_SECRET")}
    ambiente["DATABASE_URL"] = url
    ambiente["PYTHONUTF8"] = "1"
    return ambiente


def motivo_para_recusar_banco_de_teste(url: str) -> str | None:
    """Por que a URL não serve para os testes que apagam o schema, ou None se serve.

    Lê a URL com o mesmo parser do SQLAlchemy, para a guarda ver o host e o banco que a conexão vai usar.
    """
    try:
        lida = make_url(url)
    except (ArgumentError, ValueError):
        # a mensagem do erro pode trazer a URL inteira, com a senha
        return "TEST_DATABASE_URL não é uma URL de banco que o SQLAlchemy consiga ler"
    # o asyncpg do SQLAlchemy junta a query aos argumentos da conexão: `?host=` ou `?database=` venceriam a URL
    if lida.query:
        return f"TEST_DATABASE_URL não pode ter parâmetros na query (apaga o schema); parâmetros: {sorted(lida.query)}"
    if lida.host not in HOSTS_LOCAIS:
        return f"TEST_DATABASE_URL precisa apontar para um banco local (apaga o schema); host atual: {lida.host}"
    # o banco de desenvolvimento também costuma estar em localhost: só o nome separa um do outro
    banco = lida.database or ""
    if not PALAVRAS_DE_BANCO_DE_TESTE & set(re.split(r"[^a-z0-9]+", banco.lower())):
        return f"TEST_DATABASE_URL precisa de um banco com 'test' como palavra no nome; banco atual: {banco!r}"
    return None


async def _recriar_schema(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as conexao:
        await conexao.execute(text("DROP SCHEMA public CASCADE"))
        await conexao.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


@pytest.fixture(scope="session")
def url_banco_de_teste() -> Iterator[str]:
    bruta = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not bruta:
        pytest.skip("TEST_DATABASE_URL não definida: testes com Postgres real pulados")
    url = Settings.normalize_database_url(bruta)
    motivo = motivo_para_recusar_banco_de_teste(url)
    if motivo is not None:
        pytest.fail(motivo)
    asyncio.run(_recriar_schema(url))
    ambiente = _ambiente_do_subprocesso(url)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=RAIZ_DO_BACKEND, env=ambiente, check=True)
    subprocess.run([sys.executable, "-m", "scripts.seed_faq"], cwd=RAIZ_DO_BACKEND, env=ambiente, check=True)
    yield url


@pytest_asyncio.fixture
async def engine_de_teste(url_banco_de_teste: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(url_banco_de_teste, poolclass=NullPool)
    async with engine.begin() as conexao:
        await conexao.execute(text(f"TRUNCATE {TABELAS_F03} RESTART IDENTITY CASCADE"))
    yield engine
    await engine.dispose()


@pytest.fixture
def fabrica_de_sessoes(engine_de_teste: AsyncEngine) -> Callable[[], AsyncSession]:
    """Cada chamada abre uma sessão de banco própria (conexões independentes, como duas instâncias da Vercel)."""
    return async_sessionmaker(engine_de_teste, expire_on_commit=False)
