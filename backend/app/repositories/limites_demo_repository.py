"""Acesso a dados de F03: ciclos, sessões, bloqueios e a janela de mensagens por IP (PRD §6 F03).

Só SQL e modelos: as regras (quando bloquear, quanto vale o limite) ficam em `LimitesDemoService`. O controle da
transação é do serviço (`commit`/`rollback`), porque as travas consultivas valem até o fim da transação (Regra 5).
Todo `ip_hash` é o HMAC do IP (Regra 4); nenhum método recebe nem devolve um IP.
"""

import uuid
from datetime import datetime

from sqlalchemy import case, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BloqueioIp, CicloSessao, MensagemIp, SessaoChat

# Chaves separadas: a criação de sessão e o limite por minuto do mesmo IP não se esperam (spec da F03, Seção 3).
CHAVE_TRAVA_SESSOES = 1
CHAVE_TRAVA_MENSAGENS = 2


class LimitesDemoRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def _travar(self, chave: int, ip_hash: str) -> None:
        # Trava de transação por IP, no Postgres: vale entre instâncias e com o pooler em modo transação do Neon.
        # Colisão de hashtext só serializa dois IPs sem necessidade.
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(:chave, hashtext(:ip_hash))"), {"chave": chave, "ip_hash": ip_hash}
        )

    async def travar_sessoes(self, ip_hash: str) -> None:
        await self._travar(CHAVE_TRAVA_SESSOES, ip_hash)

    async def travar_mensagens(self, ip_hash: str) -> None:
        await self._travar(CHAVE_TRAVA_MENSAGENS, ip_hash)

    async def obter_ciclo_aberto(self, ip_hash: str, agora: datetime) -> CicloSessao | None:
        consulta = (
            select(CicloSessao)
            .where(CicloSessao.ip_hash == ip_hash, CicloSessao.fim > agora)
            .order_by(CicloSessao.inicio.desc())
            .limit(1)
        )
        return (await self._session.execute(consulta)).scalar_one_or_none()

    async def criar_ciclo(self, ip_hash: str, inicio: datetime, fim: datetime) -> CicloSessao:
        ciclo = CicloSessao(ip_hash=ip_hash, inicio=inicio, fim=fim, sessoes_criadas=0)
        self._session.add(ciclo)
        await self._session.flush()
        return ciclo

    async def criar_sessao(self, ip_hash: str, ciclo: CicloSessao, criada_em: datetime) -> SessaoChat:
        sessao = SessaoChat(id=uuid.uuid4(), ip_hash=ip_hash, ciclo_id=ciclo.id, criada_em=criada_em)
        self._session.add(sessao)
        ciclo.sessoes_criadas += 1
        await self._session.flush()
        return sessao

    async def encerrar_ciclos_abertos(self, ip_hash: str, agora: datetime) -> None:
        await self._session.execute(
            update(CicloSessao).where(CicloSessao.ip_hash == ip_hash, CicloSessao.fim > agora).values(fim=agora)
        )

    async def obter_bloqueio_ativo(self, ip_hash: str, agora: datetime) -> BloqueioIp | None:
        consulta = (
            select(BloqueioIp)
            .where(BloqueioIp.ip_hash == ip_hash, BloqueioIp.fim > agora)
            .order_by(BloqueioIp.fim.desc())
            .limit(1)
        )
        return (await self._session.execute(consulta)).scalar_one_or_none()

    async def criar_bloqueio(self, ip_hash: str, motivo: str, inicio: datetime, fim: datetime) -> BloqueioIp:
        bloqueio = BloqueioIp(ip_hash=ip_hash, motivo=motivo, inicio=inicio, fim=fim)
        self._session.add(bloqueio)
        await self._session.flush()
        return bloqueio

    async def obter_sessao(self, sessao_id: uuid.UUID) -> SessaoChat | None:
        return await self._session.get(SessaoChat, sessao_id, populate_existing=True)

    async def encerrar_sessao(self, sessao_id: uuid.UUID, agora: datetime) -> None:
        await self._session.execute(
            update(SessaoChat)
            .where(SessaoChat.id == sessao_id, SessaoChat.encerrada_em.is_(None))
            .values(encerrada_em=agora)
        )

    async def atualizar_ultima_mensagem(self, sessao_id: uuid.UUID, texto_normalizado: str) -> None:
        await self._session.execute(
            update(SessaoChat).where(SessaoChat.id == sessao_id).values(ultima_mensagem_normalizada=texto_normalizado)
        )

    async def contar_mensagens_desde(self, ip_hash: str, desde: datetime) -> int:
        consulta = (
            select(func.count())
            .select_from(MensagemIp)
            .where(MensagemIp.ip_hash == ip_hash, MensagemIp.enviada_em > desde)
        )
        return (await self._session.execute(consulta)).scalar_one()

    async def registrar_mensagem(self, ip_hash: str, enviada_em: datetime) -> None:
        self._session.add(MensagemIp(ip_hash=ip_hash, enviada_em=enviada_em))
        await self._session.flush()

    async def apagar_mensagens_antigas(self, ip_hash: str, desde: datetime) -> None:
        """Apaga as do IP que já saíram da janela (`enviada_em <= desde`), para a tabela ficar pequena."""
        await self._session.execute(
            delete(MensagemIp).where(MensagemIp.ip_hash == ip_hash, MensagemIp.enviada_em <= desde)
        )

    async def reservar_pergunta(
        self, sessao_id: uuid.UUID, limite: int, texto_normalizado: str, agora: datetime
    ) -> int | None:
        """Reserva uma pergunta da sessão num `UPDATE` condicional atômico (Regra 5).

        Devolve o total de perguntas respondidas depois da reserva, ou `None` se a sessão não existe, já está
        encerrada ou já chegou ao limite (sem linha afetada: corrida com outra requisição). Ao chegar ao limite, o
        próprio `UPDATE` encerra a sessão.
        """
        novo_total = SessaoChat.perguntas_respondidas + 1
        consulta = (
            update(SessaoChat)
            .where(
                SessaoChat.id == sessao_id,
                SessaoChat.perguntas_respondidas < limite,
                SessaoChat.encerrada_em.is_(None),
            )
            .values(
                perguntas_respondidas=novo_total,
                ultima_mensagem_normalizada=texto_normalizado,
                encerrada_em=case((novo_total >= limite, agora), else_=None),
            )
            .returning(SessaoChat.perguntas_respondidas)
            .execution_options(synchronize_session=False)
        )
        return (await self._session.execute(consulta)).scalar_one_or_none()

    async def devolver_pergunta(self, sessao_id: uuid.UUID, limite: int) -> None:
        """Desfaz uma reserva cuja busca falhou. Reabre a sessão só se foi a própria reserva que a encerrou."""
        await self._session.execute(
            update(SessaoChat)
            .where(SessaoChat.id == sessao_id, SessaoChat.perguntas_respondidas > 0)
            .values(
                perguntas_respondidas=SessaoChat.perguntas_respondidas - 1,
                encerrada_em=case((SessaoChat.perguntas_respondidas >= limite, None), else_=SessaoChat.encerrada_em),
            )
            .execution_options(synchronize_session=False)
        )
