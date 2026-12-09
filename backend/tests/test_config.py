import random
import string
import traceback

import pytest
from pydantic import ValidationError

from app import config
from app.config import ConfiguracaoInseguraError, Settings

# Valores da regra, escritos aqui e não importados do código: o padrão versionado e o mínimo de 32 caracteres
# (limites-criticos.md §Limites críticos).
_PADRAO = "change-me-in-production"
_MINIMO = 32
_SEMENTE = 20261208
_ALFABETO = string.ascii_letters + string.digits + string.punctuation


def _segredo(tamanho: int, gerador: random.Random) -> str:
    return "".join(gerador.choice(_ALFABETO) for _ in range(tamanho))


def _valores_sensiveis(gerador: random.Random) -> dict[str, str]:
    """Valores sintéticos para as variáveis que nunca podem aparecer num erro (Regra 22)."""
    senha = "".join(gerador.choice(string.ascii_letters + string.digits) for _ in range(16))
    return {
        "JWT_SECRET_KEY": _segredo(20, gerador),
        "DATABASE_URL": f"postgresql+asyncpg://u:{senha}@h/db",
        "OPENAI_API_KEY": "sk-" + _segredo(24, gerador),
        "SMTP_PASSWORD": _segredo(18, gerador),
    }


def _texto_completo(erro: BaseException) -> str:
    """Tudo o que um log costuma registrar de uma exceção: mensagem, repr e traceback."""
    return str(erro) + repr(erro) + "".join(traceback.format_exception(erro))


def test_database_url_do_provedor_e_adaptada_ao_asyncpg():
    settings = Settings(database_url="postgres://u:p@host-pooler.neon.tech/db?sslmode=require&channel_binding=require")

    assert settings.database_url == "postgresql+asyncpg://u:p@host-pooler.neon.tech/db?ssl=require"


def test_database_url_asyncpg_permanece_inalterada():
    url = "postgresql+asyncpg://postgres:postgres@postgres:5432/faq_chatbot"

    assert Settings(database_url=url).database_url == url


def test_cors_origins_aceita_lista_separada_por_virgula():
    settings = Settings(cors_origins="https://a.example, https://b.example")

    assert settings.cors_origins_list == ["https://a.example", "https://b.example"]


def test_fallback_similarity_threshold_padrao_e_072(monkeypatch):
    monkeypatch.delenv("FALLBACK_SIMILARITY_THRESHOLD", raising=False)

    assert Settings(_env_file=None).fallback_similarity_threshold == 0.72


def test_fallback_similarity_threshold_vem_da_variavel_de_ambiente(monkeypatch):
    monkeypatch.setenv("FALLBACK_SIMILARITY_THRESHOLD", "0.65")

    assert Settings(_env_file=None).fallback_similarity_threshold == 0.65


def test_direct_answer_threshold_padrao_e_070(monkeypatch):
    monkeypatch.delenv("DIRECT_ANSWER_THRESHOLD", raising=False)

    assert Settings(_env_file=None).direct_answer_threshold == 0.70


def test_direct_answer_threshold_vem_da_variavel_de_ambiente(monkeypatch):
    monkeypatch.setenv("DIRECT_ANSWER_THRESHOLD", "0.80")

    assert Settings(_env_file=None).direct_answer_threshold == 0.80


def test_verification_model_padrao_e_gpt_4_1_mini(monkeypatch):
    monkeypatch.delenv("VERIFICATION_MODEL", raising=False)

    assert Settings(_env_file=None).verification_model == "gpt-4.1-mini"


def test_verification_model_vem_da_variavel_de_ambiente(monkeypatch):
    monkeypatch.setenv("VERIFICATION_MODEL", "modelo-sintetico")

    assert Settings(_env_file=None).verification_model == "modelo-sintetico"


class TestSegredoDoJwtNaDemo:
    """Com DEMO_MODE ligado, a demo é pública: o backend não sobe com o segredo padrão nem com um segredo curto."""

    def test_demo_recusa_o_segredo_padrao(self) -> None:
        with pytest.raises(ConfiguracaoInseguraError, match="JWT_SECRET_KEY"):
            Settings(demo_mode=True, jwt_secret_key=_PADRAO)

    def test_demo_recusa_segredo_de_cada_tamanho_abaixo_do_minimo(self) -> None:
        gerador = random.Random(_SEMENTE)
        for tamanho in range(_MINIMO):
            for _ in range(5):
                with pytest.raises(ConfiguracaoInseguraError, match="JWT_SECRET_KEY"):
                    Settings(demo_mode=True, jwt_secret_key=_segredo(tamanho, gerador))

    def test_demo_recusa_segredo_que_so_alcanca_o_minimo_com_espacos(self) -> None:
        # espaços nas pontas não contam, como em IP_HASH_SECRET (spec da F03, Assumption 15)
        gerador = random.Random(_SEMENTE)
        casos = [
            " " * _MINIMO,
            "\t" * _MINIMO,
            " " * 10 + _segredo(_MINIMO - 1, gerador) + " " * 10,
            "\n" + _segredo(_MINIMO - 1, gerador) + "\n",
        ]
        for segredo in casos:
            with pytest.raises(ConfiguracaoInseguraError, match="JWT_SECRET_KEY"):
                Settings(demo_mode=True, jwt_secret_key=segredo)

    def test_demo_recusa_o_padrao_mesmo_que_um_padrao_futuro_seja_longo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # o padrão de hoje já cai pelo tamanho; a comparação explícita protege um padrão futuro com 32 ou mais
        padrao_longo = "padrao-futuro-versionado-" + "x" * _MINIMO
        monkeypatch.setattr(config, "JWT_SECRET_KEY_PADRAO", padrao_longo)

        for segredo in (padrao_longo, " " + padrao_longo + " "):
            with pytest.raises(ConfiguracaoInseguraError, match="JWT_SECRET_KEY"):
                Settings(demo_mode=True, jwt_secret_key=segredo)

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

        with pytest.raises(ConfiguracaoInseguraError, match="JWT_SECRET_KEY"):
            Settings()

    def test_falha_da_trava_nao_leva_nenhum_valor_da_configuracao(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # destino: o traceback que a Vercel registra quando o backend não sobe (Regra 22). A exceção não é um
        # ValidationError, então também não guarda a entrada para errors() ou json().
        sensiveis = _valores_sensiveis(random.Random(_SEMENTE))
        monkeypatch.setenv("DEMO_MODE", "1")
        for nome, valor in sensiveis.items():
            monkeypatch.setenv(nome, valor)

        with pytest.raises(ConfiguracaoInseguraError) as erro:
            Settings()

        texto = _texto_completo(erro.value)
        for nome, valor in sensiveis.items():
            assert valor not in texto, nome
        assert not hasattr(erro.value, "errors")


class TestErroDeValidacaoDaConfiguracao:
    def test_texto_do_erro_nao_mostra_os_valores_lidos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # hide_input_in_errors: um valor malformado (aqui, SMTP_PORT) não leva ao log os demais valores lidos.
        # Limite conhecido: errors() e json() do ValidationError ainda trazem a entrada; nenhum código os registra.
        sensiveis = _valores_sensiveis(random.Random(_SEMENTE + 1))
        for nome, valor in sensiveis.items():
            monkeypatch.setenv(nome, valor)
        monkeypatch.setenv("SMTP_PORT", "porta-que-nao-e-numero")

        with pytest.raises(ValidationError) as erro:
            Settings()

        texto = _texto_completo(erro.value)
        for nome, valor in sensiveis.items():
            assert valor not in texto, nome
        assert "porta-que-nao-e-numero" not in texto
