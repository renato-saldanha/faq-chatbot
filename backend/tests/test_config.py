import random
import string

import pytest
from pydantic import ValidationError

from app.config import Settings

# Valores da regra, escritos aqui e não importados do código: o padrão versionado e o mínimo de 32 caracteres
# (limites-criticos.md §Limites críticos).
_PADRAO = "change-me-in-production"
_MINIMO = 32
_SEMENTE = 20261208
_ALFABETO = string.ascii_letters + string.digits + string.punctuation


def _segredo(tamanho: int, gerador: random.Random) -> str:
    return "".join(gerador.choice(_ALFABETO) for _ in range(tamanho))


def test_database_url_do_provedor_e_adaptada_ao_asyncpg():
    settings = Settings(database_url="postgres://u:p@host-pooler.neon.tech/db?sslmode=require&channel_binding=require")

    assert settings.database_url == "postgresql+asyncpg://u:p@host-pooler.neon.tech/db?ssl=require"


def test_database_url_asyncpg_permanece_inalterada():
    url = "postgresql+asyncpg://postgres:postgres@postgres:5432/faq_chatbot"

    assert Settings(database_url=url).database_url == url


def test_cors_origins_aceita_lista_separada_por_virgula():
    settings = Settings(cors_origins="https://a.example, https://b.example")

    assert settings.cors_origins_list == ["https://a.example", "https://b.example"]


class TestSegredoDoJwtNaDemo:
    """Com DEMO_MODE ligado, a demo é pública: o backend não sobe com o segredo padrão nem com um segredo curto."""

    def test_demo_recusa_o_segredo_padrao(self) -> None:
        with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
            Settings(demo_mode=True, jwt_secret_key=_PADRAO)

    def test_demo_recusa_segredo_de_cada_tamanho_abaixo_do_minimo(self) -> None:
        gerador = random.Random(_SEMENTE)
        for tamanho in range(_MINIMO):
            for _ in range(5):
                with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
                    Settings(demo_mode=True, jwt_secret_key=_segredo(tamanho, gerador))

    def test_demo_aceita_segredo_a_partir_do_minimo(self) -> None:
        gerador = random.Random(_SEMENTE)
        for tamanho in (_MINIMO, _MINIMO + 1, 48, 64):
            segredo = _segredo(tamanho, gerador)
            assert Settings(demo_mode=True, jwt_secret_key=segredo).jwt_secret_key == segredo

    def test_demo_aceita_o_formato_do_readme_openssl_rand_hex_32(self) -> None:
        segredo = random.Random(_SEMENTE).randbytes(32).hex()

        assert Settings(demo_mode=True, jwt_secret_key=segredo).jwt_secret_key == segredo

    def test_fora_da_demo_o_segredo_padrao_continua_aceito(self) -> None:
        # ambiente local e CI sobem com o .env.example, que traz o padrão
        assert Settings(demo_mode=False, jwt_secret_key=_PADRAO).jwt_secret_key == _PADRAO

    def test_demo_lida_das_variaveis_de_ambiente_tambem_e_conferida(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # na Vercel os valores chegam por variável de ambiente, não por argumento
        monkeypatch.setenv("DEMO_MODE", "1")
        monkeypatch.setenv("JWT_SECRET_KEY", _PADRAO)

        with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
            Settings()

    def test_erro_nao_mostra_o_segredo_nem_outros_valores_da_configuracao(self) -> None:
        # o texto do erro vai para o log da Vercel quando o backend não sobe (Regra 22)
        gerador = random.Random(_SEMENTE)
        sensiveis = {
            "jwt_secret_key": _segredo(20, gerador),
            "database_url": f"postgresql+asyncpg://u:{_segredo(16, gerador).replace('@', 'a')}@h/db",
            "openai_api_key": "sk-" + _segredo(24, gerador),
            "smtp_password": _segredo(18, gerador),
        }
        with pytest.raises(ValidationError) as erro:
            Settings(
                demo_mode=True,
                jwt_secret_key=sensiveis["jwt_secret_key"],
                database_url=sensiveis["database_url"],
                openai_api_key=sensiveis["openai_api_key"],
                smtp_password=sensiveis["smtp_password"],
            )

        texto = str(erro.value) + repr(erro.value)
        for campo, valor in sensiveis.items():
            assert valor not in texto, campo
        assert "senha" not in texto
