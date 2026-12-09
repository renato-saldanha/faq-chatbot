from functools import lru_cache

from fastapi import Cookie, Depends, HTTPException
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import decode_session_token
from app.config import get_settings
from app.db import get_db_session
from app.repositories.faq_repository import FaqRepository
from app.services.answer_verifier import AnswerVerifier
from app.services.embedding_generator import EmbeddingBatchGenerator

OPENAI_TIMEOUT_SECONDS = 10.0
OPENAI_MAX_RETRIES = 0


def require_admin_session(session: str | None = Cookie(default=None)) -> str:
    """Dependency que protege rotas de admin (/api/faq, /api/metrics).

    Valida o cookie httpOnly de sessão; 401 se ausente/inválido.
    """
    if session is None:
        raise HTTPException(status_code=401, detail="Sessão ausente")
    email = decode_session_token(session)
    if email is None:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada")
    return email


def get_faq_repository(session: AsyncSession = Depends(get_db_session)) -> FaqRepository:
    return FaqRepository(session)


@lru_cache
def get_openai_client() -> AsyncOpenAI:
    """Cliente único por processo. Sem novas tentativas (1 chamada por lote, falha vira fallback) e com timeout curto.

    O endereço da API vem de OPENAI_BASE_URL, que o próprio SDK lê (o dublê dos testes usa isso).
    """
    return AsyncOpenAI(
        api_key=get_settings().openai_api_key,
        timeout=OPENAI_TIMEOUT_SECONDS,
        max_retries=OPENAI_MAX_RETRIES,
    )


@lru_cache
def get_embedding_generator() -> EmbeddingBatchGenerator:
    """Gerador em lote único por processo; ponto de montagem que F02 (cache) e F07 vão reaproveitar."""
    return EmbeddingBatchGenerator(get_openai_client(), get_settings().openai_model)


@lru_cache
def get_answer_verifier() -> AnswerVerifier:
    """Confirmação única por processo, com o mesmo cliente dos embeddings e o modelo de VERIFICATION_MODEL."""
    return AnswerVerifier(get_openai_client(), get_settings().verification_model)
