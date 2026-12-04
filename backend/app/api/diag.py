"""Rota temporária de diagnóstico: mostra a quem chama o endereço que o backend recebeu.

Serve para conferir, na demo publicada, se o rewrite do frontend na Vercel entrega ao backend o
IP do visitante, premissa da F03 (limites de uso por IP). A resposta traz só os dados da própria
requisição, para quem a fez. Nada é gravado nem registrado em log. Remover depois do teste.
"""

from fastapi import APIRouter, Request, Response

router = APIRouter(prefix="/api/diag", tags=["diag"])

_CABECALHOS = ("x-forwarded-for", "x-real-ip", "x-vercel-forwarded-for", "forwarded", "x-forwarded-host")


@router.get("/ip")
async def ip_recebido(request: Request, response: Response) -> dict[str, str | None]:
    # Sem cache: a resposta de um visitante nunca pode ser servida a outro.
    response.headers["Cache-Control"] = "no-store"
    dados: dict[str, str | None] = {nome: request.headers.get(nome) for nome in _CABECALHOS}
    dados["client_host"] = request.client.host if request.client else None
    return dados
