"""Efeito de uma entrada inválida no modo demonstração (PRD §6 F04).

Recebe o tipo já classificado e decide o que a rota responde: a reescrita (as duas primeiras da sessão), o bloqueio do
IP (a 3ª, `DEMO_INVALID_ATTEMPTS_LIMIT`) ou a sessão encerrada (a operação de bloqueio falhou). A tentativa e a última
mensagem da sessão são gravadas numa transação só, com a linha da sessão travada (Regra 5). Nada aqui chama a OpenAI
(Regra 7), e nenhum log leva IP, hash ou texto da mensagem (Regra 4): o engine esconde os parâmetros das consultas
(`hide_parameters`), e as mensagens de log são fixas.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.config import Settings
from app.services.classificador_entrada import TipoEntradaInvalida
from app.services.clock import Clock
from app.services.limites_demo_service import MOTIVO_ENTRADAS_INVALIDAS, LimitesDemoService, SessaoChatInfo
from app.services.mensagens_demo import MENSAGEM_ENTRADA_INCOMPREENSIVEL, MENSAGEM_ENTRADA_REPETIDA

logger = logging.getLogger(__name__)

MENSAGEM_POR_TIPO = {
    TipoEntradaInvalida.VAZIA: MENSAGEM_ENTRADA_INCOMPREENSIVEL,
    TipoEntradaInvalida.SEM_SENTIDO: MENSAGEM_ENTRADA_INCOMPREENSIVEL,
    TipoEntradaInvalida.REPETIDA: MENSAGEM_ENTRADA_REPETIDA,
}


@dataclass(frozen=True)
class Reescrita:
    """A mensagem que pede ao visitante para escrever de novo; a rota a devolve com 200 e `invalida: true`."""

    mensagem: str


@dataclass(frozen=True)
class Bloqueado:
    """A 3ª entrada inválida da sessão bloqueou o IP; a rota responde 403 com a mensagem de bloqueio de F03."""


@dataclass(frozen=True)
class SessaoEncerrada:
    """A operação de bloqueio falhou e a sessão foi encerrada; a rota responde 410."""


DesfechoEntradaInvalida = Reescrita | Bloqueado | SessaoEncerrada


class _RepositorioDeTentativas(Protocol):
    async def registrar(
        self, sessao_id: uuid.UUID, ip_hash: str, tipo: str, texto_normalizado: str, agora: datetime
    ) -> int: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class EntradasInvalidasService:
    def __init__(
        self, repository: _RepositorioDeTentativas, limites: LimitesDemoService, clock: Clock, settings: Settings
    ) -> None:
        self._repo = repository
        self._limites = limites
        self._clock = clock
        self._settings = settings

    async def tratar(
        self, tipo: TipoEntradaInvalida, texto_normalizado: str, sessao: SessaoChatInfo
    ) -> DesfechoEntradaInvalida:
        reescrita = Reescrita(MENSAGEM_POR_TIPO[tipo])
        try:
            tentativas = await self._repo.registrar(
                sessao.id, sessao.ip_hash, tipo.value, texto_normalizado, self._clock.now()
            )
            await self._repo.commit()
        except Exception:
            # PRD §6 F04, Error Handling: a tentativa não vale e a reescrita é entregue. Nem a tentativa nem a última
            # mensagem ficam gravadas, então a contagem da sessão não anda.
            logger.error("Falha ao registrar tentativa inválida", exc_info=True)
            await self._desfazer()
            return reescrita
        if tentativas < self._settings.demo_invalid_attempts_limit:
            return reescrita
        try:
            await self._limites.bloquear_ip(sessao.ip_hash, MOTIVO_ENTRADAS_INVALIDAS, sessao.id)
        except Exception:
            # PRD §6 F04, Error Handling: sem bloqueio gravado, a sessão é encerrada em operação separada, e a próxima
            # criação de sessão do IP segue as regras de F03.
            logger.error("Falha ao bloquear IP", exc_info=True)
            await self._encerrar_sessao(sessao)
            return SessaoEncerrada()
        return Bloqueado()

    async def _desfazer(self) -> None:
        # Roda dentro do tratamento de outro erro: o erro original é o que fica no log.
        try:
            await self._repo.rollback()
        except Exception:
            logger.warning("Falha ao desfazer a transação das tentativas inválidas", exc_info=True)

    async def _encerrar_sessao(self, sessao: SessaoChatInfo) -> None:
        try:
            await self._limites.encerrar_sessao(sessao.id)
        except Exception:
            logger.error("Falha ao encerrar a sessão depois da falha do bloqueio", exc_info=True)
