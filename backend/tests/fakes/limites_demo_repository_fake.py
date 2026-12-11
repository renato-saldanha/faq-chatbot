"""Repositório de limites em memória, com a mesma interface do `LimitesDemoRepository` (testes do serviço).

Guarda o estado como o banco guardaria (mesmos campos, mesmas comparações de tempo) e registra `commits` e
`rollbacks`, para o teste conferir que nada é gravado quando a regra recusa. As travas consultivas são no-ops: a
atomicidade de verdade é provada contra o Postgres (`tests/integration`).
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from app.config import Settings
from app.services.clock import Clock
from app.services.limites_demo_service import LimitesDemoService


@dataclass
class CicloFalso:
    id: int
    ip_hash: str
    inicio: datetime
    fim: datetime
    sessoes_criadas: int = 0


@dataclass
class SessaoFalsa:
    id: uuid.UUID
    ip_hash: str
    ciclo_id: int
    criada_em: datetime
    perguntas_respondidas: int = 0
    ultima_mensagem_normalizada: str | None = None
    encerrada_em: datetime | None = None


@dataclass
class BloqueioFalso:
    id: int
    ip_hash: str
    motivo: str
    inicio: datetime
    fim: datetime


@dataclass
class LimitesDemoRepositoryFalso:
    ciclos: list[CicloFalso] = field(default_factory=list)
    sessoes: dict[uuid.UUID, SessaoFalsa] = field(default_factory=dict)
    bloqueios: list[BloqueioFalso] = field(default_factory=list)
    mensagens: list[tuple[str, datetime]] = field(default_factory=list)
    commits: int = 0
    rollbacks: int = 0
    erro_ao_travar_sessoes: BaseException | None = None
    erro_no_rollback: BaseException | None = None

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1
        if self.erro_no_rollback is not None:
            raise self.erro_no_rollback

    async def travar_sessoes(self, ip_hash: str) -> None:
        if self.erro_ao_travar_sessoes is not None:
            raise self.erro_ao_travar_sessoes

    async def travar_mensagens(self, ip_hash: str) -> None:
        return None

    async def obter_ciclo_aberto(self, ip_hash: str, agora: datetime) -> CicloFalso | None:
        abertos = [c for c in self.ciclos if c.ip_hash == ip_hash and c.fim > agora]
        return max(abertos, key=lambda c: c.inicio) if abertos else None

    async def criar_ciclo(self, ip_hash: str, inicio: datetime, fim: datetime) -> CicloFalso:
        ciclo = CicloFalso(id=len(self.ciclos) + 1, ip_hash=ip_hash, inicio=inicio, fim=fim)
        self.ciclos.append(ciclo)
        return ciclo

    async def criar_sessao(self, ip_hash: str, ciclo: CicloFalso, criada_em: datetime) -> SessaoFalsa:
        sessao = SessaoFalsa(id=uuid.uuid4(), ip_hash=ip_hash, ciclo_id=ciclo.id, criada_em=criada_em)
        self.sessoes[sessao.id] = sessao
        ciclo.sessoes_criadas += 1
        return sessao

    async def encerrar_ciclos_abertos(self, ip_hash: str, agora: datetime) -> None:
        for ciclo in self.ciclos:
            if ciclo.ip_hash == ip_hash and ciclo.fim > agora:
                ciclo.fim = agora

    async def obter_bloqueio_ativo(self, ip_hash: str, agora: datetime) -> BloqueioFalso | None:
        ativos = [b for b in self.bloqueios if b.ip_hash == ip_hash and b.fim > agora]
        return max(ativos, key=lambda b: b.fim) if ativos else None

    async def criar_bloqueio(self, ip_hash: str, motivo: str, inicio: datetime, fim: datetime) -> BloqueioFalso:
        bloqueio = BloqueioFalso(id=len(self.bloqueios) + 1, ip_hash=ip_hash, motivo=motivo, inicio=inicio, fim=fim)
        self.bloqueios.append(bloqueio)
        return bloqueio

    async def obter_sessao(self, sessao_id: uuid.UUID) -> SessaoFalsa | None:
        return self.sessoes.get(sessao_id)

    async def encerrar_sessao(self, sessao_id: uuid.UUID, agora: datetime) -> None:
        sessao = self.sessoes.get(sessao_id)
        if sessao is not None and sessao.encerrada_em is None:
            sessao.encerrada_em = agora

    async def atualizar_ultima_mensagem(self, sessao_id: uuid.UUID, texto_normalizado: str) -> None:
        sessao = self.sessoes.get(sessao_id)
        if sessao is not None:
            sessao.ultima_mensagem_normalizada = texto_normalizado

    async def contar_mensagens_desde(self, ip_hash: str, desde: datetime) -> int:
        return sum(1 for h, quando in self.mensagens if h == ip_hash and quando > desde)

    async def registrar_mensagem(self, ip_hash: str, enviada_em: datetime) -> None:
        self.mensagens.append((ip_hash, enviada_em))

    async def apagar_mensagens_antigas(self, ip_hash: str, desde: datetime) -> None:
        self.mensagens = [(h, q) for h, q in self.mensagens if not (h == ip_hash and q <= desde)]

    async def reservar_pergunta(
        self, sessao_id: uuid.UUID, limite: int, texto_normalizado: str, agora: datetime
    ) -> int | None:
        sessao = self.sessoes.get(sessao_id)
        if sessao is None or sessao.encerrada_em is not None or sessao.perguntas_respondidas >= limite:
            return None
        sessao.perguntas_respondidas += 1
        sessao.ultima_mensagem_normalizada = texto_normalizado
        if sessao.perguntas_respondidas >= limite:
            sessao.encerrada_em = agora
        return sessao.perguntas_respondidas

    async def devolver_pergunta(self, sessao_id: uuid.UUID, limite: int) -> None:
        sessao = self.sessoes.get(sessao_id)
        if sessao is not None and sessao.perguntas_respondidas > 0:
            if sessao.perguntas_respondidas >= limite:
                sessao.encerrada_em = None
            sessao.perguntas_respondidas -= 1


def montar_servico(repo: LimitesDemoRepositoryFalso, relogio: Clock, settings: Settings) -> LimitesDemoService:
    """O serviço de verdade sobre o repositório em memória (o mypy não sabe que o falso tem a mesma interface)."""
    return LimitesDemoService(cast(Any, repo), relogio, settings)
