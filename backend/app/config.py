from functools import lru_cache
from typing import Self
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# O padrão está versionado (é público): com ele, qualquer um assina um cookie de admin válido. A demo é pública, então
# com DEMO_MODE ligado o backend não sobe com o padrão nem com um segredo curto (limites-criticos.md §Limites críticos).
JWT_SECRET_KEY_PADRAO = "change-me-in-production"
JWT_SECRET_KEY_MIN_CARACTERES = 32


class Settings(BaseSettings):
    # hide_input_in_errors: o texto de um erro de validação iria para o log com os valores lidos do ambiente
    # (DATABASE_URL com a senha, OPENAI_API_KEY, JWT_SECRET_KEY); sem ele, a falha da trava abaixo vazaria segredos.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str = "postgresql+asyncpg://postgres:postgres@postgres:5432/faq_chatbot"

    similarity_backend: str = "fuzzy"
    similarity_threshold: float = 0.55

    openai_api_key: str = ""
    openai_model: str = "text-embedding-3-small"

    admin_email: str = "admin@example.com"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""

    jwt_secret_key: str = JWT_SECRET_KEY_PADRAO
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 8

    cors_origins: str = "http://localhost:3000"
    cookie_secure: bool = True

    # Modo demonstração (ex.: deploy na Vercel): OTP stateless e código devolvido na resposta.
    demo_mode: bool = False

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        """Aceita a URL no formato do provedor (postgres://...?sslmode=require) e a adapta ao asyncpg."""
        url = urlsplit(v)
        scheme = url.scheme
        if scheme in ("postgres", "postgresql"):
            scheme = "postgresql+asyncpg"
        query = []
        for key, value in parse_qsl(url.query, keep_blank_values=True):
            if key == "sslmode":
                query.append(("ssl", value))
            elif key not in ("channel_binding",):
                query.append((key, value))
        return urlunsplit((scheme, url.netloc, url.path, urlencode(query), url.fragment))

    @model_validator(mode="after")
    def exigir_segredo_forte_na_demo(self) -> Self:
        segredo_fraco = (
            self.jwt_secret_key == JWT_SECRET_KEY_PADRAO or len(self.jwt_secret_key) < JWT_SECRET_KEY_MIN_CARACTERES
        )
        if self.demo_mode and segredo_fraco:
            raise ValueError(
                f"JWT_SECRET_KEY precisa ter pelo menos {JWT_SECRET_KEY_MIN_CARACTERES} caracteres aleatórios, "
                "diferente do padrão, com DEMO_MODE ligado (gere com `openssl rand -hex 32`)"
            )
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
