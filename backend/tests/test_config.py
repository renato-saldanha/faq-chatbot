from app.config import Settings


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
