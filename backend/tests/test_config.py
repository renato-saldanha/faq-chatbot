import random
import string
import traceback
from typing import Any

import pytest
from pydantic import ValidationError

from app import config
from app.config import ConfiguracaoInseguraError, DemoConfigError, Settings, validate_demo_settings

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


# Os padrões e as mensagens da F03, escritos aqui e não importados do código (spec da F03, Seção 7).
_JWT_DEMO = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"
_MENSAGEM_SEM_SEGREDO = "IP_HASH_SECRET é obrigatório com DEMO_MODE=1"


def _settings(**campos: Any) -> Settings:
    """Settings sem ler o .env do diretório. O mypy não enxerga o `_env_file` do BaseSettings."""
    return Settings(_env_file=None, **campos)  # type: ignore[call-arg]


class TestConfiguracaoDoModoDemonstracao:
    def test_padroes_dos_limites_demo(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for nome in (
            "DEMO_SESSIONS_PER_IP",
            "DEMO_QUESTIONS_PER_SESSION",
            "DEMO_QUESTIONS_PER_MINUTE",
            "DEMO_CYCLE_DAYS",
            "DEMO_BLOCK_DAYS",
            "DEMO_INVALID_ATTEMPTS_LIMIT",
            "DEMO_CONTACT_EMAIL",
            "IP_HASH_SECRET",
        ):
            monkeypatch.delenv(nome, raising=False)

        settings = _settings()

        assert settings.demo_sessions_per_ip == 2
        assert settings.demo_questions_per_session == 10
        assert settings.demo_questions_per_minute == 3
        assert settings.demo_cycle_days == 7
        assert settings.demo_block_days == 7
        assert settings.demo_invalid_attempts_limit == 3
        assert settings.demo_contact_email == "ranalisesaldanha@gmail.com"
        assert settings.ip_hash_secret == ""

    def test_limites_vem_das_variaveis_de_ambiente(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_SESSIONS_PER_IP", "5")
        monkeypatch.setenv("DEMO_QUESTIONS_PER_SESSION", "20")
        monkeypatch.setenv("DEMO_QUESTIONS_PER_MINUTE", "4")
        monkeypatch.setenv("DEMO_CYCLE_DAYS", "3")
        monkeypatch.setenv("DEMO_BLOCK_DAYS", "9")
        monkeypatch.setenv("DEMO_INVALID_ATTEMPTS_LIMIT", "5")
        monkeypatch.setenv("DEMO_CONTACT_EMAIL", "contato.teste@exemplo.test")
        monkeypatch.setenv("IP_HASH_SECRET", "segredo-sintetico")

        settings = _settings()

        assert (settings.demo_sessions_per_ip, settings.demo_questions_per_session) == (5, 20)
        assert (settings.demo_questions_per_minute, settings.demo_cycle_days, settings.demo_block_days) == (4, 3, 9)
        assert settings.demo_invalid_attempts_limit == 5
        assert settings.demo_contact_email == "contato.teste@exemplo.test"
        assert settings.ip_hash_secret == "segredo-sintetico"

    @pytest.mark.parametrize(
        "campo",
        [
            "demo_sessions_per_ip",
            "demo_questions_per_session",
            "demo_questions_per_minute",
            "demo_cycle_days",
            "demo_block_days",
            "demo_invalid_attempts_limit",
        ],
    )
    @pytest.mark.parametrize("valor", [0, -1, -30])
    def test_limite_abaixo_de_1_e_recusado(self, campo: str, valor: int) -> None:
        # limite 0 bloquearia todos os visitantes; negativo não tem sentido (spec da F03, Seção 4, config.py)
        with pytest.raises(ValidationError):
            _settings(**{campo: valor})

    def test_demo_sem_ip_hash_secret_levanta_erro(self) -> None:
        settings = Settings(demo_mode=True, jwt_secret_key=_JWT_DEMO, ip_hash_secret="")

        with pytest.raises(DemoConfigError, match=_MENSAGEM_SEM_SEGREDO):
            validate_demo_settings(settings)

    def test_demo_com_segredo_so_de_espacos_levanta_erro(self) -> None:
        # classe: todo segredo que fica vazio depois de tirar as pontas (Assumption 15), com semente fixa
        gerador = random.Random(_SEMENTE)
        casos = [" ", "   ", "\t", "\n", "\r\n", " \t \n "]
        casos += ["".join(gerador.choice(" \t\n\r") for _ in range(gerador.randint(1, 40))) for _ in range(50)]
        for segredo in casos:
            settings = Settings(demo_mode=True, jwt_secret_key=_JWT_DEMO, ip_hash_secret=segredo)
            with pytest.raises(DemoConfigError, match=_MENSAGEM_SEM_SEGREDO):
                validate_demo_settings(settings)

    def test_demo_aceita_segredo_com_conteudo(self) -> None:
        gerador = random.Random(_SEMENTE)
        for segredo in ("f03-segredo-de-teste", " x ", _segredo(64, gerador), "a"):
            settings = Settings(demo_mode=True, jwt_secret_key=_JWT_DEMO, ip_hash_secret=segredo)

            validate_demo_settings(settings)

    def test_sem_demo_mode_nao_exige_segredo(self) -> None:
        for segredo in ("", "   "):
            validate_demo_settings(Settings(demo_mode=False, ip_hash_secret=segredo))

    def test_ausente_do_ambiente_vale_como_vazio(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "1")
        monkeypatch.setenv("JWT_SECRET_KEY", _JWT_DEMO)
        monkeypatch.delenv("IP_HASH_SECRET", raising=False)

        with pytest.raises(DemoConfigError, match=_MENSAGEM_SEM_SEGREDO):
            validate_demo_settings(_settings())

    def test_erro_nao_leva_nenhum_valor_da_configuracao(self) -> None:
        # destino: o traceback que a plataforma registra quando o backend não sobe (Regra 22). Mensagem fixa.
        sensiveis = _valores_sensiveis(random.Random(_SEMENTE + 2))
        settings = Settings(
            demo_mode=True,
            jwt_secret_key=_JWT_DEMO,
            ip_hash_secret="  ",
            database_url=sensiveis["DATABASE_URL"],
            openai_api_key=sensiveis["OPENAI_API_KEY"],
        )

        with pytest.raises(DemoConfigError) as erro:
            validate_demo_settings(settings)

        texto = _texto_completo(erro.value)
        for valor in (_JWT_DEMO, sensiveis["DATABASE_URL"], sensiveis["OPENAI_API_KEY"]):
            assert valor not in texto
        assert not isinstance(erro.value, ValueError)


_MENSAGEM_SEM_CONTATO = "DEMO_CONTACT_EMAIL é obrigatório com DEMO_MODE=1"
_SEGREDO_DE_IP = "f03-segredo-de-teste"


class TestContatoDoModoDemonstracao:
    """Sem contato, a mensagem de bloqueio terminaria em "escreva para ." (achado 3 da revisão da PR #43)."""

    def test_demo_sem_contato_levanta_erro(self) -> None:
        # classe: todo contato que fica vazio depois de tirar as pontas, com semente fixa
        gerador = random.Random(_SEMENTE + 3)
        casos = ["", " ", "   ", "\t", "\n", "\r\n", " \t \n "]
        casos += ["".join(gerador.choice(" \t\n\r") for _ in range(gerador.randint(1, 40))) for _ in range(50)]
        for contato in casos:
            settings = Settings(
                demo_mode=True, jwt_secret_key=_JWT_DEMO, ip_hash_secret=_SEGREDO_DE_IP, demo_contact_email=contato
            )
            with pytest.raises(DemoConfigError, match=_MENSAGEM_SEM_CONTATO):
                validate_demo_settings(settings)

    def test_demo_aceita_contato_com_conteudo(self) -> None:
        for contato in ("contato.teste@exemplo.test", " contato.teste@exemplo.test ", "x"):
            settings = Settings(
                demo_mode=True, jwt_secret_key=_JWT_DEMO, ip_hash_secret=_SEGREDO_DE_IP, demo_contact_email=contato
            )

            validate_demo_settings(settings)

    def test_sem_demo_mode_nao_exige_contato(self) -> None:
        for contato in ("", "   "):
            validate_demo_settings(Settings(demo_mode=False, demo_contact_email=contato))

    def test_contato_vazio_no_ambiente_levanta_erro(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "1")
        monkeypatch.setenv("JWT_SECRET_KEY", _JWT_DEMO)
        monkeypatch.setenv("IP_HASH_SECRET", _SEGREDO_DE_IP)
        monkeypatch.setenv("DEMO_CONTACT_EMAIL", "")

        with pytest.raises(DemoConfigError, match=_MENSAGEM_SEM_CONTATO):
            validate_demo_settings(_settings())

    def test_sem_segredo_e_sem_contato_o_segredo_vem_primeiro(self) -> None:
        settings = Settings(demo_mode=True, jwt_secret_key=_JWT_DEMO, ip_hash_secret="", demo_contact_email="")

        with pytest.raises(DemoConfigError, match=_MENSAGEM_SEM_SEGREDO):
            validate_demo_settings(settings)

    def test_erro_do_contato_nao_leva_nenhum_valor_da_configuracao(self) -> None:
        # destino: o traceback que a plataforma registra quando o backend não sobe (Regra 22). Mensagem fixa.
        sensiveis = _valores_sensiveis(random.Random(_SEMENTE + 4))
        segredo_de_ip = _segredo(48, random.Random(_SEMENTE + 5))
        settings = Settings(
            demo_mode=True,
            jwt_secret_key=_JWT_DEMO,
            ip_hash_secret=segredo_de_ip,
            demo_contact_email=" ",
            database_url=sensiveis["DATABASE_URL"],
            openai_api_key=sensiveis["OPENAI_API_KEY"],
        )

        with pytest.raises(DemoConfigError) as erro:
            validate_demo_settings(settings)

        texto = _texto_completo(erro.value)
        for valor in (_JWT_DEMO, segredo_de_ip, sensiveis["DATABASE_URL"], sensiveis["OPENAI_API_KEY"]):
            assert valor not in texto
