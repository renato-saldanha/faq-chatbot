"""Gancho de classificação de entrada (PRD §6 F04), preparado por F03.

A rota chama o gancho depois do limite por minuto e antes de qualquer chamada à OpenAI ou ao cache (Regra 7). Em F03,
nenhuma entrada é recusada. F04 troca a implementação em `get_classificador_entrada` e define o que a rota responde a
uma entrada inválida; a rota de F03 não precisa mudar para receber a nova implementação.
"""

from typing import Protocol

from app.services.limites_demo_service import SessaoChatInfo


class ClassificadorEntrada(Protocol):
    async def classificar(self, pergunta: str, sessao: SessaoChatInfo) -> None: ...


class AceitaTodasEntradas:
    async def classificar(self, pergunta: str, sessao: SessaoChatInfo) -> None:
        return None


def get_classificador_entrada() -> ClassificadorEntrada:
    return AceitaTodasEntradas()
