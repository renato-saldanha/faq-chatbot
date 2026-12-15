"""Repositório de tentativas inválidas em memória, com a mesma interface do `TentativasInvalidasRepository` (F04).

Compartilha o estado com `LimitesDemoRepositoryFalso`: gravar a tentativa atualiza a última mensagem da mesma sessão,
como a transação do banco. A trava da linha da sessão é no-op: a atomicidade de verdade é provada contra o Postgres
(`tests/integration/test_entradas_invalidas_pg.py`).
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from tests.fakes.limites_demo_repository_fake import LimitesDemoRepositoryFalso


@dataclass
class TentativaFalsa:
    sessao_id: uuid.UUID
    ip_hash: str
    tipo: str
    criada_em: datetime


@dataclass
class TentativasInvalidasRepositoryFalso:
    limites: LimitesDemoRepositoryFalso
    tentativas: list[TentativaFalsa] = field(default_factory=list)
    commits: int = 0
    rollbacks: int = 0
    erro_ao_registrar: BaseException | None = None
    erro_no_rollback: BaseException | None = None

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1
        if self.erro_no_rollback is not None:
            raise self.erro_no_rollback

    async def registrar(
        self, sessao_id: uuid.UUID, ip_hash: str, tipo: str, texto_normalizado: str, agora: datetime
    ) -> int:
        if self.erro_ao_registrar is not None:
            raise self.erro_ao_registrar
        self.tentativas.append(TentativaFalsa(sessao_id, ip_hash, tipo, agora))
        await self.limites.atualizar_ultima_mensagem(sessao_id, texto_normalizado)
        return sum(1 for t in self.tentativas if t.sessao_id == sessao_id)

    async def listar_por_sessao(self, sessao_id: uuid.UUID) -> list[TentativaFalsa]:
        return [t for t in self.tentativas if t.sessao_id == sessao_id]
