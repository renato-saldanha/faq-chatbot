import os
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings

settings = get_settings()

# hide_parameters: o texto de um erro do SQLAlchemy traz os valores da consulta (aqui, o hash do IP e as perguntas), e
# ele vai para o log (Regra 4: o log dos limites não leva IP nem hash).
_engine_kwargs: dict[str, Any] = {"echo": False, "hide_parameters": True}
if os.environ.get("VERCEL"):
    # Serverless: sem pool entre invocações; o pooler do provedor (pgbouncer) não aceita prepared statements.
    _engine_kwargs["poolclass"] = NullPool
    _engine_kwargs["connect_args"] = {"statement_cache_size": 0}
else:
    _engine_kwargs["pool_pre_ping"] = True

engine = create_async_engine(settings.database_url, **_engine_kwargs)
async_session_maker = async_sessionmaker(engine, expire_on_commit=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session
