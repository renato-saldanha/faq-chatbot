import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api import auth, chat, faq, metrics
from app.config import DemoConfigError, get_settings, validate_demo_settings
from app.logging_privacy import install_access_log_redaction, install_ip_hash_redaction
from app.rate_limit import limiter

logger = logging.getLogger(__name__)

# Na importação, e não no lifespan: a importação falha em qualquer runtime (uvicorn, Vercel, TestClient), e o lifespan
# pode não rodar no runtime Python da Vercel (spec da F03, Seção 3).
try:
    validate_demo_settings(get_settings())
except DemoConfigError as erro:
    logger.error(str(erro))
    raise
if get_settings().demo_mode:
    install_access_log_redaction()
    install_ip_hash_redaction()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.similarity_backend in ("embedding", "hybrid") and not settings.openai_api_key.strip():
        logger.warning("OPENAI_API_KEY vazia: o chat vai operar no fallback fuzzy")
    yield


app = FastAPI(title="Chatbot de FAQ com Dashboard Analítico", lifespan=lifespan)

app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)
app.include_router(faq.router)
app.include_router(metrics.router)
app.include_router(auth.router)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(status_code=429, content={"detail": "Muitas requisições. Tente novamente em instantes."})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Rede de segurança para erro não previsto (ex.: falha de conexão com o banco).

    Rotas já tratam seus erros esperados via HTTPException (404/401/422) — este
    handler só cobre o que sobra, para nunca vazar traceback/detalhe interno ao
    cliente e sempre responder no mesmo formato {"detail": ...} do FastAPI.
    """
    logger.exception("Erro não tratado em %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Erro interno do servidor."})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
