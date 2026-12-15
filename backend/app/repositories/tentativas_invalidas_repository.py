"""Acesso a dados de F04: as tentativas de entrada inválida por sessão (PRD §6 F04).

Só SQL e modelos: quando bloquear fica em `EntradasInvalidasService`. O controle da transação é do serviço
(`commit`/`rollback`), porque a trava da linha da sessão vale até o fim da transação (Regra 5). Todo `ip_hash` é o
HMAC do IP (Regra 4); nenhum método recebe nem devolve um IP, nem o texto da mensagem fica gravado.
"""

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SessaoChat, TentativaInvalida


class TentativasInvalidasRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def registrar(
        self, sessao_id: uuid.UUID, ip_hash: str, tipo: str, texto_normalizado: str, agora: datetime
    ) -> int:
        """Grava a tentativa e a última mensagem da sessão e devolve quantas tentativas a sessão tem.

        Trava a linha da sessão (`SELECT ... FOR UPDATE`) antes de gravar e contar: requisições simultâneas da mesma
        sessão se serializam, cada uma vê a contagem das anteriores e só uma chega ao limite (Regra 5). A trava vale
        até o `commit` ou o `rollback` de quem chama; nada é gravado se qualquer passo falha.
        """
        await self._session.execute(select(SessaoChat.id).where(SessaoChat.id == sessao_id).with_for_update())
        self._session.add(TentativaInvalida(sessao_id=sessao_id, ip_hash=ip_hash, tipo=tipo, criada_em=agora))
        await self._session.flush()
        consulta = select(func.count()).select_from(TentativaInvalida).where(TentativaInvalida.sessao_id == sessao_id)
        total = (await self._session.execute(consulta)).scalar_one()
        # Depois da contagem de propósito: o UPDATE também trava a linha da sessão, e se viesse antes ele esconderia
        # a falta da trava explícita acima (o teste de simultaneidade não perceberia a diferença).
        await self._session.execute(
            update(SessaoChat)
            .where(SessaoChat.id == sessao_id)
            .values(ultima_mensagem_normalizada=texto_normalizado)
            .execution_options(synchronize_session=False)
        )
        return total

    async def listar_por_sessao(self, sessao_id: uuid.UUID) -> list[TentativaInvalida]:
        consulta = (
            select(TentativaInvalida).where(TentativaInvalida.sessao_id == sessao_id).order_by(TentativaInvalida.id)
        )
        return list((await self._session.execute(consulta)).scalars().all())
