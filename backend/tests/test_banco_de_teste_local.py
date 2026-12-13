"""Guarda do `DROP SCHEMA public CASCADE` dos testes com Postgres real (achado 4 da revisão da PR #43).

O conftest de `tests/integration` apaga o schema do banco de `TEST_DATABASE_URL`. Só o host local não basta: o banco
de desenvolvimento também costuma estar em `localhost`. O nome do banco precisa ter `test` como palavra (`faq_test`,
não `latest_prod`), e a URL não pode ter parâmetros na query, que trocam o host ou o banco da conexão (revisão de
d694a9d, achados 1 e 2).
"""

import random
import string

from tests.integration.conftest import motivo_para_recusar_banco_de_teste

_SEMENTE = 20261210
_HOSTS_LOCAIS = ["127.0.0.1", "localhost", "[::1]"]
_LETRAS = string.ascii_lowercase


def _url(host: str, banco: str, query: str = "") -> str:
    return f"postgresql+asyncpg://postgres:postgres@{host}:5432/{banco}" + (f"?{query}" if query else "")


def _nome_sem_test(gerador: random.Random) -> str:
    while True:
        nome = "".join(gerador.choice(_LETRAS + "_") for _ in range(gerador.randint(1, 20)))
        if "test" not in nome:
            return nome


def _letras(gerador: random.Random) -> str:
    return "".join(gerador.choice(_LETRAS) for _ in range(gerador.randint(1, 8)))


def test_banco_local_com_test_como_palavra_no_nome_e_aceito() -> None:
    gerador = random.Random(_SEMENTE)
    nomes = ["faq_test", "test", "FAQ_TEST", "faq_teste", "test_faq", "faq-test", "faq_tests", "faq_testes"]
    nomes += ["eval_f03_20261210t003502z_test", "rev_f03_test"]
    separadores = ["_", "-"]
    for _ in range(30):
        separador = gerador.choice(separadores)
        palavra = gerador.choice(["test", "tests", "teste", "testes"])
        nomes.append(f"{_nome_sem_test(gerador)}{separador}{palavra}{separador}{_nome_sem_test(gerador)}")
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


def test_test_colado_em_outra_palavra_e_recusado() -> None:
    gerador = random.Random(_SEMENTE + 2)
    nomes = ["latest_prod", "contest", "faqtest", "testdb", "atestado", "protestos", "faq_latest"]
    for _ in range(40):
        # `test` encostado em letras de pelo menos um lado: substring, não palavra
        antes, depois = gerador.choice([(_letras(gerador), ""), ("", _letras(gerador)), (_letras(gerador),) * 2])
        if depois in ("s", "e", "es"):
            depois += "x"
        nomes.append(f"{antes}test{depois}")
    for host in _HOSTS_LOCAIS:
        for nome in nomes:
            motivo = motivo_para_recusar_banco_de_teste(_url(host, nome))
            assert motivo is not None, (host, nome)
            assert "test" in motivo


def test_url_sem_nome_de_banco_e_recusada() -> None:
    assert motivo_para_recusar_banco_de_teste("postgresql+asyncpg://postgres:postgres@localhost:5432") is not None
    assert motivo_para_recusar_banco_de_teste("postgresql+asyncpg://postgres:postgres@localhost:5432/") is not None


def test_host_que_nao_e_local_e_recusado_mesmo_com_test_no_nome() -> None:
    # só as três grafias de HOSTS_LOCAIS passam: variações de localhost também são recusadas (falha fechada)
    gerador = random.Random(_SEMENTE + 4)
    hosts = ["db.exemplo.test", "10.0.0.5", "ep-x-pooler.neon.tech", "0.0.0.0", "127.1", "LOCALHOST", "localhost."]
    hosts += [f"{_letras(gerador)}.{_letras(gerador)}.invalid" for _ in range(20)]
    for _ in range(20):
        ip = ".".join(str(gerador.randint(0, 255)) for _ in range(4))
        if ip != "127.0.0.1":
            hosts.append(ip)
    for host in hosts:
        motivo = motivo_para_recusar_banco_de_teste(_url(host, "faq_test"))
        assert motivo is not None, host
        assert "local" in motivo


def test_url_sem_host_e_recusada() -> None:
    # sem host, o asyncpg usa o PGHOST do ambiente, que pode apontar para outro servidor
    for url in ("postgresql+asyncpg:///faq_test", "postgresql+asyncpg://postgres:postgres@:5432/faq_test"):
        motivo = motivo_para_recusar_banco_de_teste(url)
        assert motivo is not None, url
        assert "local" in motivo


def test_parametro_na_query_e_recusado() -> None:
    # o asyncpg do SQLAlchemy junta a query aos argumentos da conexão: `?host=` e `?database=` vencem a URL
    gerador = random.Random(_SEMENTE + 3)
    queries = [
        "host=remoto.exemplo.invalid",
        "hostaddr=10.0.0.5",
        "database=faq_dev",
        "dbname=faq_dev",
        "dsn=postgresql://remoto.exemplo.invalid/faq",
        "service=producao",
        "ssl=disable",
    ]
    queries += [f"{_letras(gerador)}={_letras(gerador)}" for _ in range(30)]
    for host in _HOSTS_LOCAIS:
        for query in queries:
            motivo = motivo_para_recusar_banco_de_teste(_url(host, "faq_test", query))
            assert motivo is not None, (host, query)
            assert "query" in motivo


def test_url_que_nao_se_le_e_recusada() -> None:
    for url in ("isso-nao-e-url", "postgresql+asyncpg://postgres:postgres@localhost:porta/faq_test"):
        assert motivo_para_recusar_banco_de_teste(url) is not None, url


def test_motivo_nao_leva_a_senha_da_url() -> None:
    senha = "senha-sintetica-que-nao-pode-vazar"
    for url in (
        f"postgresql+asyncpg://postgres:{senha}@db.exemplo.test:5432/faq_test",
        f"postgresql+asyncpg://postgres:{senha}@localhost:5432/faq_dev",
        f"postgresql+asyncpg://postgres@localhost:5432/faq_test?password={senha}",
        f"postgresql+asyncpg://postgres:{senha}@localhost:porta/faq_test",
    ):
        motivo = motivo_para_recusar_banco_de_teste(url)
        assert motivo is not None, url
        assert senha not in motivo
