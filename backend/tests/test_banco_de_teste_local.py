"""Guarda do `DROP SCHEMA public CASCADE` dos testes com Postgres real (achado 4 da revisão da PR #43).

O conftest de `tests/integration` apaga o schema do banco de `TEST_DATABASE_URL`. Só o host local não basta: o banco
de desenvolvimento também costuma estar em `localhost`. O nome do banco precisa conter `test`.
"""

import random
import string

from tests.integration.conftest import motivo_para_recusar_banco_de_teste

_SEMENTE = 20261210
_HOSTS_LOCAIS = ["127.0.0.1", "localhost", "[::1]"]


def _url(host: str, banco: str) -> str:
    return f"postgresql+asyncpg://postgres:postgres@{host}:5432/{banco}"


def _nome_sem_test(gerador: random.Random) -> str:
    while True:
        nome = "".join(gerador.choice(string.ascii_lowercase + "_") for _ in range(gerador.randint(1, 20)))
        if "test" not in nome:
            return nome


def test_banco_local_com_test_no_nome_e_aceito() -> None:
    gerador = random.Random(_SEMENTE)
    nomes = ["faq_test", "test", "FAQ_TEST", "faq_teste", "test_faq"]
    nomes += [_nome_sem_test(gerador) + "test" + _nome_sem_test(gerador) for _ in range(30)]
    for host in _HOSTS_LOCAIS:
        for nome in nomes:
            assert motivo_para_recusar_banco_de_teste(_url(host, nome)) is None, (host, nome)


def test_banco_local_sem_test_no_nome_e_recusado() -> None:
    gerador = random.Random(_SEMENTE + 1)
    nomes = ["faq", "faq_dev", "postgres", "faq_chatbot", "producao"]
    nomes += [_nome_sem_test(gerador) for _ in range(50)]
    for host in _HOSTS_LOCAIS:
        for nome in nomes:
            motivo = motivo_para_recusar_banco_de_teste(_url(host, nome))
            assert motivo is not None, (host, nome)
            assert "test" in motivo


def test_url_sem_nome_de_banco_e_recusada() -> None:
    assert motivo_para_recusar_banco_de_teste("postgresql+asyncpg://postgres:postgres@localhost:5432") is not None
    assert motivo_para_recusar_banco_de_teste("postgresql+asyncpg://postgres:postgres@localhost:5432/") is not None


def test_host_remoto_e_recusado_mesmo_com_test_no_nome() -> None:
    for host in ("db.exemplo.test", "10.0.0.5", "ep-x-pooler.neon.tech"):
        motivo = motivo_para_recusar_banco_de_teste(_url(host, "faq_test"))
        assert motivo is not None, host
        assert "local" in motivo


def test_motivo_nao_leva_a_senha_da_url() -> None:
    senha = "senha-sintetica-que-nao-pode-vazar"
    for url in (
        f"postgresql+asyncpg://postgres:{senha}@db.exemplo.test:5432/faq_test",
        f"postgresql+asyncpg://postgres:{senha}@localhost:5432/faq_dev",
    ):
        motivo = motivo_para_recusar_banco_de_teste(url)
        assert motivo is not None
        assert senha not in motivo
