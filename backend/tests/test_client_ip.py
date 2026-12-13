import hmac
import ipaddress
import random
import re
from hashlib import sha256

from starlette.requests import Request

from app.services.client_ip import get_client_ip, hash_client_ip

SEGREDO = "f03-segredo-de-teste"
IP_DOC = "203.0.113.7"
HASH_ESPERADO = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
SEMENTE = 20261209


def _request(cabecalhos: dict[str, str] | None = None, host: str | None = "testclient") -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (cabecalhos or {}).items()],
        "client": (host, 50000) if host is not None else None,
    }
    return Request(scope)


def test_usa_primeiro_endereco_do_x_forwarded_for() -> None:
    assert get_client_ip(_request({"X-Forwarded-For": "203.0.113.7, 10.0.0.1"})) == IP_DOC


def test_tira_espacos_das_pontas() -> None:
    assert get_client_ip(_request({"X-Forwarded-For": "   203.0.113.7   ,10.0.0.1"})) == IP_DOC


def test_sem_cabecalho_usa_endereco_da_conexao() -> None:
    assert get_client_ip(_request(host="127.0.0.1")) == "127.0.0.1"


def test_primeiro_segmento_vazio_cai_na_conexao() -> None:
    # "X-Forwarded-For: , 10.0.0.1" ou só espaços: sem endereço, vale o da conexão (nunca uma chave vazia compartilhada)
    for valor in ("", "   ", ", 10.0.0.1", " ,"):
        assert get_client_ip(_request({"X-Forwarded-For": valor}, host="198.51.100.9")) == "198.51.100.9"


def test_sem_cabecalho_e_sem_conexao_ainda_devolve_um_valor_estavel() -> None:
    ip = get_client_ip(_request(host=None))

    assert ip
    assert ip == get_client_ip(_request(host=None))


def test_cabecalho_usa_so_o_primeiro_valor_mesmo_com_enderecos_ipv6() -> None:
    assert get_client_ip(_request({"X-Forwarded-For": "2001:db8::1, 203.0.113.7"})) == "2001:db8::1"


def test_hash_hmac_sha256_hex() -> None:
    assert hash_client_ip(IP_DOC, SEGREDO) == HASH_ESPERADO


def test_hash_confere_com_calculo_independente() -> None:
    esperado = hmac.new(SEGREDO.encode(), IP_DOC.encode(), sha256).hexdigest()

    assert hash_client_ip(IP_DOC, SEGREDO) == esperado


def test_hash_muda_com_o_segredo() -> None:
    assert hash_client_ip(IP_DOC, "outro-segredo") != hash_client_ip(IP_DOC, SEGREDO)


def test_hash_de_ips_diferentes_difere() -> None:
    assert hash_client_ip("198.51.100.9", SEGREDO) == "55270e048aacfcb69f2e70965853351ead0b1bcd0b30ed8090cbd01b9112b693"


def test_classe_do_hash_e_sempre_hexadecimal_minusculo_de_64_sem_o_ip() -> None:
    # Regra 4, classe: para qualquer entrada (IPv4, IPv6, lixo, texto longo, não ASCII), só sai um hash de 64
    # hexadecimais minúsculos, e o texto original nunca aparece nele. Entrada gerada com semente fixa.
    gerador = random.Random(SEMENTE)
    entradas = [str(ipaddress.IPv4Address(gerador.getrandbits(32))) for _ in range(100)]
    entradas += [str(ipaddress.IPv6Address(gerador.getrandbits(128))) for _ in range(100)]
    alfabeto = "abcdef0123456789.:,; \t'\"\\%_-ãé中\u0000"
    entradas += ["".join(gerador.choice(alfabeto) for _ in range(gerador.randint(0, 300))) for _ in range(100)]
    entradas += ["", "x" * 10_000]
    for entrada in entradas:
        resultado = hash_client_ip(entrada, SEGREDO)
        assert re.fullmatch(r"[0-9a-f]{64}", resultado), entrada
        if len(entrada) >= 7:
            assert entrada not in resultado


def test_extracao_nunca_devolve_o_cabecalho_inteiro_quando_ha_varios_enderecos() -> None:
    gerador = random.Random(SEMENTE + 1)
    for _ in range(100):
        enderecos = [str(ipaddress.IPv4Address(gerador.getrandbits(32))) for _ in range(gerador.randint(2, 6))]
        cabecalho = ", ".join(enderecos)

        assert get_client_ip(_request({"X-Forwarded-For": cabecalho})) == enderecos[0]
