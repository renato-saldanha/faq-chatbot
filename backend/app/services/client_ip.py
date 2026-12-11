"""Identificação do visitante (Regra 4: o IP nunca é gravado nem registrado em log em texto puro).

O IP é o primeiro endereço do `X-Forwarded-For`; sem ele (ou com o primeiro item vazio), o endereço da conexão. O que
o banco guarda é só `HMAC-SHA256(IP_HASH_SECRET, ip)` em hexadecimal.
"""

import hmac
from hashlib import sha256

from starlette.requests import Request

# Sem cabeçalho utilizável e sem endereço de conexão (não acontece sob o uvicorn), todos caem na mesma chave estável,
# em vez de uma chave vazia ou de um erro que deixaria a requisição sem limite.
ENDERECO_DESCONHECIDO = "desconhecido"


def get_client_ip(request: Request) -> str:
    cabecalho = request.headers.get("x-forwarded-for", "")
    primeiro = cabecalho.split(",", 1)[0].strip()
    if primeiro:
        return primeiro
    if request.client is not None and request.client.host:
        return request.client.host
    return ENDERECO_DESCONHECIDO


def hash_client_ip(ip: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), ip.encode("utf-8"), sha256).hexdigest()
