"""Regras de F03: sessão, ciclo, bloqueio, perguntas por sessão e limite por minuto (PRD §6 F03).

Os limites vêm de `Settings` (`DEMO_*`) e a hora vem do relógio injetado (`Clock`). O serviço só fala com o
repositório, que guarda tudo no Postgres (Regra 5). Todo identificador de visitante aqui é o hash do IP (Regra 4).
A interface pública para F04 e F06 (`obter_sessao`, `registrar_ultima_mensagem`, `bloquear_ip`, `resposta_bloqueio`)
está documentada na spec da F03, Seção 5.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.config import Settings
from app.models import BloqueioIp, SessaoChat
from app.repositories.limites_demo_repository import LimitesDemoRepository
from app.services.clock import Clock
from app.services.mensagens_demo import mensagem_bloqueio

logger = logging.getLogger(__name__)

# Janela deslizante do limite por minuto (limites-criticos.md §Limites críticos).
JANELA_POR_MINUTO = timedelta(seconds=60)
MOTIVO_SESSOES_ESGOTADAS = "sessoes_esgotadas"
MOTIVO_ENTRADAS_INVALIDAS = "entradas_invalidas"
MOTIVOS_DE_BLOQUEIO = (MOTIVO_SESSOES_ESGOTADAS, MOTIVO_ENTRADAS_INVALIDAS)


@dataclass(frozen=True)
class SessaoCriada:
    sessao_id: uuid.UUID
    perguntas_restantes: int


@dataclass(frozen=True)
class SessaoChatInfo:
    id: uuid.UUID
    ip_hash: str
    perguntas_respondidas: int
    ultima_mensagem_normalizada: str | None
    encerrada: bool


@dataclass(frozen=True)
class BloqueioInfo:
    ip_hash: str
    motivo: str
    inicio: datetime
    fim: datetime


@dataclass(frozen=True)
class RespostaBloqueio:
    bloqueado: bool
    mensagem: str
    contato: str


def _info_do_bloqueio(bloqueio: BloqueioIp) -> BloqueioInfo:
    return BloqueioInfo(ip_hash=bloqueio.ip_hash, motivo=bloqueio.motivo, inicio=bloqueio.inicio, fim=bloqueio.fim)


def _info_da_sessao(sessao: SessaoChat) -> SessaoChatInfo:
    return SessaoChatInfo(
        id=sessao.id,
        ip_hash=sessao.ip_hash,
        perguntas_respondidas=sessao.perguntas_respondidas,
        ultima_mensagem_normalizada=sessao.ultima_mensagem_normalizada,
        encerrada=sessao.encerrada_em is not None,
    )


class LimitesDemoService:
    def __init__(self, repository: LimitesDemoRepository, clock: Clock, settings: Settings) -> None:
        self._repo = repository
        self._clock = clock
        self._settings = settings

    async def _desfazer(self) -> None:
        # Roda dentro do tratamento de outro erro: se o próprio rollback falhar (conexão caída), o erro original é o
        # que precisa chegar a quem chamou, e esta falha fica registrada.
        try:
            await self._repo.rollback()
        except Exception:
            logger.warning("Falha ao desfazer a transação dos limites de uso", exc_info=True)

    async def criar_sessao(self, ip_hash: str) -> SessaoCriada | BloqueioInfo:
        """Cria a sessão do IP, ou bloqueia o IP se o ciclo já está cheio (Regra 5: atômico por IP)."""
        agora = self._clock.now()
        try:
            await self._repo.travar_sessoes(ip_hash)
            bloqueio = await self._repo.obter_bloqueio_ativo(ip_hash, agora)
            if bloqueio is not None:
                info = _info_do_bloqueio(bloqueio)
                await self._repo.rollback()  # nada a gravar; solta a trava
                return info
            ciclo = await self._repo.obter_ciclo_aberto(ip_hash, agora)
            if ciclo is None:
                ciclo = await self._repo.criar_ciclo(
                    ip_hash, agora, agora + timedelta(days=self._settings.demo_cycle_days)
                )
            elif ciclo.sessoes_criadas >= self._settings.demo_sessions_per_ip:
                novo = await self._repo.criar_bloqueio(
                    ip_hash,
                    MOTIVO_SESSOES_ESGOTADAS,
                    agora,
                    agora + timedelta(days=self._settings.demo_block_days),
                )
                # o fim do bloqueio sempre abre um ciclo novo com todas as sessões (spec da F03, Assumption 8)
                await self._repo.encerrar_ciclos_abertos(ip_hash, agora)
                info = _info_do_bloqueio(novo)
                await self._repo.commit()
                return info
            sessao = await self._repo.criar_sessao(ip_hash, ciclo, agora)
            criada = SessaoCriada(sessao.id, self._settings.demo_questions_per_session)
            await self._repo.commit()
            return criada
        except Exception:
            await self._desfazer()
            raise

    async def verificar_bloqueio(self, ip_hash: str) -> BloqueioInfo | None:
        bloqueio = await self._repo.obter_bloqueio_ativo(ip_hash, self._clock.now())
        return _info_do_bloqueio(bloqueio) if bloqueio is not None else None

    async def carregar_sessao_ativa(self, sessao_id: uuid.UUID | None, ip_hash: str) -> SessaoChatInfo | None:
        """A sessão, só se existe, foi criada por este IP e não está encerrada; senão `None` (vira 410)."""
        if sessao_id is None:
            return None
        sessao = await self._repo.obter_sessao(sessao_id)
        if sessao is None or sessao.ip_hash != ip_hash or sessao.encerrada_em is not None:
            return None
        return _info_da_sessao(sessao)

    async def registrar_mensagem_no_minuto(self, ip_hash: str) -> bool:
        """Aceita a mensagem se o IP tem menos de `DEMO_QUESTIONS_PER_MINUTE` nos últimos 60 s (soma as sessões).

        Só a aceita é gravada na janela: uma recusada não a prolonga (spec da F03, Assumption 6).
        """
        agora = self._clock.now()
        desde = agora - JANELA_POR_MINUTO
        try:
            await self._repo.travar_mensagens(ip_hash)
            await self._repo.apagar_mensagens_antigas(ip_hash, desde)
            aceita = await self._repo.contar_mensagens_desde(ip_hash, desde) < self._settings.demo_questions_per_minute
            if aceita:
                await self._repo.registrar_mensagem(ip_hash, agora)
            await self._repo.commit()
            return aceita
        except Exception:
            await self._desfazer()
            raise

    async def reservar_pergunta(self, sessao_id: uuid.UUID, texto_normalizado: str) -> int | None:
        """Reserva uma pergunta da sessão; devolve o total respondido, ou `None` se a sessão não aceita mais."""
        try:
            respondidas = await self._repo.reservar_pergunta(
                sessao_id, self._settings.demo_questions_per_session, texto_normalizado, self._clock.now()
            )
            await self._repo.commit()
            return respondidas
        except Exception:
            await self._desfazer()
            raise

    async def devolver_pergunta(self, sessao_id: uuid.UUID) -> None:
        """Desfaz a reserva de uma pergunta cuja busca falhou. Nunca levanta: quem a chama já está tratando um erro."""
        try:
            await self._desfazer()
            await self._repo.devolver_pergunta(sessao_id, self._settings.demo_questions_per_session)
            await self._repo.commit()
        except Exception:
            logger.error("Falha ao devolver a pergunta reservada da sessão", exc_info=True)
            await self._desfazer()

    async def ip_tem_sessao_disponivel(self, ip_hash: str) -> bool:
        """Verdadeiro se uma criação de sessão agora seria aceita: sem bloqueio ativo e com ciclo livre ou vaga."""
        agora = self._clock.now()
        if await self._repo.obter_bloqueio_ativo(ip_hash, agora) is not None:
            return False
        ciclo = await self._repo.obter_ciclo_aberto(ip_hash, agora)
        return ciclo is None or ciclo.sessoes_criadas < self._settings.demo_sessions_per_ip

    # --- interface pública para F04 e F06 ---

    async def obter_sessao(self, sessao_id: uuid.UUID) -> SessaoChatInfo | None:
        sessao = await self._repo.obter_sessao(sessao_id)
        return _info_da_sessao(sessao) if sessao is not None else None

    async def registrar_ultima_mensagem(self, sessao_id: uuid.UUID, texto_normalizado: str) -> None:
        """Atualiza só o texto da última mensagem, sem contar pergunta (F04: entrada inválida também é "anterior")."""
        try:
            await self._repo.atualizar_ultima_mensagem(sessao_id, texto_normalizado)
            await self._repo.commit()
        except Exception:
            await self._desfazer()
            raise

    async def encerrar_sessao(self, sessao_id: uuid.UUID) -> None:
        """Encerra só a sessão, sem bloqueio nem mexer no ciclo (F04: a operação de bloqueio falhou, PRD §6 F04)."""
        try:
            await self._repo.encerrar_sessao(sessao_id, self._clock.now())
            await self._repo.commit()
        except Exception:
            await self._desfazer()
            raise

    async def bloquear_ip(self, ip_hash: str, motivo: str, sessao_id: uuid.UUID) -> BloqueioInfo:
        """Bloqueia o IP por `DEMO_BLOCK_DAYS` dias e encerra a sessão e o ciclo abertos (F04, 3ª entrada inválida).

        Um IP já bloqueado não tem o bloqueio estendido: devolve o que está ativo.
        """
        if motivo not in MOTIVOS_DE_BLOQUEIO:
            raise ValueError(f"motivo de bloqueio inválido: {motivo!r}")
        agora = self._clock.now()
        try:
            await self._repo.travar_sessoes(ip_hash)
            bloqueio = await self._repo.obter_bloqueio_ativo(ip_hash, agora)
            if bloqueio is None:
                bloqueio = await self._repo.criar_bloqueio(
                    ip_hash, motivo, agora, agora + timedelta(days=self._settings.demo_block_days)
                )
            await self._repo.encerrar_sessao(sessao_id, agora)
            await self._repo.encerrar_ciclos_abertos(ip_hash, agora)
            info = _info_do_bloqueio(bloqueio)
            await self._repo.commit()
            return info
        except Exception:
            await self._desfazer()
            raise

    async def resposta_bloqueio(self) -> RespostaBloqueio:
        contato = self._settings.demo_contact_email
        return RespostaBloqueio(bloqueado=True, mensagem=mensagem_bloqueio(contato), contato=contato)
