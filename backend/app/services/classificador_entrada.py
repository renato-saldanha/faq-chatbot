"""Classificação de entradas inválidas do modo demonstração (PRD §6 F04).

A rota chama o classificador depois do limite por minuto e antes da reserva da pergunta e de qualquer chamada à OpenAI
ou ao cache (Regra 7): uma entrada inválida nunca chega à busca. A ordem das três definições é a do PRD: `vazia`,
`repetida`, `sem_sentido`; a primeira que vale decide.

`classificar_texto` é pura e pública: a F05 a reaproveita para aplicar a mesma classificação às requisições com o token
de isenção. O vocabulário de referência é a lista versionada `palavras_comuns.txt` (categorias gramaticais gerais do
português do Brasil, nunca derivada dos conjuntos de avaliação da F01: Regra 2) mais as palavras das perguntas e
respostas dos itens ativos, lidas a cada classificação.
"""

import itertools
from collections.abc import Iterable
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db_session
from app.models import FaqItem
from app.repositories.faq_repository import FaqRepository
from app.services.limites_demo_service import SessaoChatInfo
from app.services.similarity_service import normalize_text

# Só contam as palavras com pelo menos 2 letras (PRD §6 F04): "a", "e" e "x" não decidem se o texto faz sentido.
TAMANHO_MINIMO_DA_PALAVRA = 2
ARQUIVO_DE_PALAVRAS_COMUNS = Path(__file__).with_name("palavras_comuns.txt")


class TipoEntradaInvalida(StrEnum):
    """Os valores são os gravados em `tentativa_invalida.tipo` (CHECK `ck_tentativa_invalida_tipo`)."""

    VAZIA = "vazia"
    REPETIDA = "repetida"
    SEM_SENTIDO = "sem_sentido"


class _RepositorioDeItens(Protocol):
    async def list_all(self, only_active: bool = True) -> list[FaqItem]: ...


def palavras_do_texto(texto_normalizado: str) -> list[str]:
    """As palavras do texto já normalizado: sequências máximas de letras, só as de 2 ou mais letras.

    Dígitos e `_` não são letras e separam palavras. `str.isalpha` (categorias L*) deixa de fora os numerais de outros
    alfabetos que o texto normalizado ainda traz (por exemplo, "৴"), que não são letras.
    """
    sequencias = (
        "".join(letras) for e_letra, letras in itertools.groupby(texto_normalizado, key=str.isalpha) if e_letra
    )
    return [palavra for palavra in sequencias if len(palavra) >= TAMANHO_MINIMO_DA_PALAVRA]


def vocabulario_de_textos(textos: Iterable[str]) -> frozenset[str]:
    """As palavras de todos os textos, já normalizados com a mesma `normalize_text` da busca."""
    return frozenset(palavra for texto in textos for palavra in palavras_do_texto(normalize_text(texto)))


@lru_cache
def carregar_palavras_comuns() -> frozenset[str]:
    """A lista versionada de palavras comuns, lida uma vez por processo."""
    linhas = ARQUIVO_DE_PALAVRAS_COMUNS.read_text(encoding="utf-8").splitlines()
    return frozenset(linha.strip() for linha in linhas if linha.strip())


def classificar_texto(
    texto: str, ultima_mensagem_normalizada: str | None, vocabulario: frozenset[str] | set[str]
) -> TipoEntradaInvalida | None:
    """O tipo da entrada inválida, ou `None` se a entrada é válida.

    `ultima_mensagem_normalizada` é a da mensagem anterior da mesma sessão (`None` numa sessão nova). `vocabulario` é a
    lista comum mais as palavras dos itens ativos, todas normalizadas.
    """
    normalizado = normalize_text(texto)
    if not any(caractere.isalpha() for caractere in normalizado):
        return TipoEntradaInvalida.VAZIA
    if ultima_mensagem_normalizada is not None and normalizado == ultima_mensagem_normalizada:
        return TipoEntradaInvalida.REPETIDA
    if not any(palavra in vocabulario for palavra in palavras_do_texto(normalizado)):
        return TipoEntradaInvalida.SEM_SENTIDO
    return None


class ClassificadorEntrada(Protocol):
    async def classificar(self, pergunta: str, sessao: SessaoChatInfo) -> TipoEntradaInvalida | None: ...


class ClassificadorEntradasDemo:
    """Monta o vocabulário a cada classificação (os itens ativos mudam pelo painel do admin) e classifica."""

    def __init__(self, faq_repository: _RepositorioDeItens) -> None:
        self._faq_repository = faq_repository

    async def classificar(self, pergunta: str, sessao: SessaoChatInfo) -> TipoEntradaInvalida | None:
        itens = await self._faq_repository.list_all(only_active=True)
        vocabulario = carregar_palavras_comuns() | vocabulario_de_textos(
            texto for item in itens for texto in (item.pergunta, item.resposta)
        )
        return classificar_texto(pergunta, sessao.ultima_mensagem_normalizada, vocabulario)


def get_classificador_entrada(session: AsyncSession = Depends(get_db_session)) -> ClassificadorEntrada:
    return ClassificadorEntradasDemo(FaqRepository(session))
