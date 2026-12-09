"""Repositório de limites da F03 contra Postgres real: o que só o banco prova (travas, CHECK, UPDATE condicional)."""

import asyncio
import random
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.limites_demo_repository import LimitesDemoRepository

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
HASH_A = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
HASH_B = "55270e048aacfcb69f2e70965853351ead0b1bcd0b30ed8090cbd01b9112b693"
LIMITE = 10
Fabrica = Callable[[], AsyncSession]


async def _sessao_com_ciclo(repo: LimitesDemoRepository, ip_hash: str = HASH_A, agora: datetime = T0) -> uuid.UUID:
    ciclo = await repo.criar_ciclo(ip_hash, agora, agora + timedelta(days=7))
    sessao = await repo.criar_sessao(ip_hash, ciclo, agora)
    await repo.commit()
    return sessao.id


@pytest.mark.asyncio
async def test_criar_sessao_conta_no_ciclo_e_gera_uuid4(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        ciclo = await repo.criar_ciclo(HASH_A, T0, T0 + timedelta(days=7))
        primeira = await repo.criar_sessao(HASH_A, ciclo, T0)
        segunda = await repo.criar_sessao(HASH_A, ciclo, T0)
        await repo.commit()

        assert primeira.id.version == 4
        assert primeira.id != segunda.id
        assert ciclo.sessoes_criadas == 2
        assert (primeira.perguntas_respondidas, primeira.encerrada_em, primeira.ultima_mensagem_normalizada) == (
            0,
            None,
            None,
        )


@pytest.mark.asyncio
async def test_ciclo_aberto_enquanto_agora_menor_que_fim(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        await repo.criar_ciclo(HASH_A, T0, T0 + timedelta(days=7))
        await repo.commit()
        fim = T0 + timedelta(days=7)

        assert await repo.obter_ciclo_aberto(HASH_A, fim - timedelta(seconds=1)) is not None
        assert await repo.obter_ciclo_aberto(HASH_A, fim) is None
        assert await repo.obter_ciclo_aberto(HASH_B, T0) is None


@pytest.mark.asyncio
async def test_encerrar_ciclos_abertos_poe_o_fim_em_agora(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        await repo.criar_ciclo(HASH_A, T0, T0 + timedelta(days=7))
        await repo.criar_ciclo(HASH_B, T0, T0 + timedelta(days=7))
        agora = T0 + timedelta(minutes=1)

        await repo.encerrar_ciclos_abertos(HASH_A, agora)
        await repo.commit()

        assert await repo.obter_ciclo_aberto(HASH_A, agora) is None
        assert await repo.obter_ciclo_aberto(HASH_B, agora) is not None
        fim = (await db.execute(text("SELECT fim FROM ciclo_sessao WHERE ip_hash = :h"), {"h": HASH_A})).scalar_one()
        assert fim == agora


@pytest.mark.asyncio
async def test_bloqueio_ativo_enquanto_agora_menor_que_fim(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        fim = T0 + timedelta(days=7)
        await repo.criar_bloqueio(HASH_A, "sessoes_esgotadas", T0, fim)
        await repo.commit()

        ativo = await repo.obter_bloqueio_ativo(HASH_A, fim - timedelta(seconds=1))
        assert ativo is not None and (ativo.motivo, ativo.inicio, ativo.fim) == ("sessoes_esgotadas", T0, fim)
        assert await repo.obter_bloqueio_ativo(HASH_A, fim) is None
        assert await repo.obter_bloqueio_ativo(HASH_B, T0) is None


@pytest.mark.asyncio
async def test_janela_de_mensagens_conta_so_as_dos_ultimos_60_s(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        agora = T0 + timedelta(seconds=120)
        for segundos in (59, 60, 61, 120):
            await repo.registrar_mensagem(HASH_A, T0 + timedelta(seconds=segundos))
        await repo.registrar_mensagem(HASH_B, agora)
        await repo.commit()
        desde = agora - timedelta(seconds=60)

        # exatamente 60 s atrás já saiu da janela (enviada_em > agora - 60 s)
        assert await repo.contar_mensagens_desde(HASH_A, desde) == 2
        assert await repo.contar_mensagens_desde(HASH_B, desde) == 1


@pytest.mark.asyncio
async def test_apagar_mensagens_antigas_so_do_ip_e_so_fora_da_janela(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        agora = T0 + timedelta(seconds=120)
        for segundos in (0, 60, 61):
            await repo.registrar_mensagem(HASH_A, T0 + timedelta(seconds=segundos))
        await repo.registrar_mensagem(HASH_B, T0)
        await repo.commit()

        await repo.apagar_mensagens_antigas(HASH_A, agora - timedelta(seconds=60))
        await repo.commit()

        restantes = (await db.execute(text("SELECT ip_hash, enviada_em FROM mensagem_ip ORDER BY id"))).all()
        assert [(r.ip_hash, r.enviada_em) for r in restantes] == [
            (HASH_A, T0 + timedelta(seconds=61)),
            (HASH_B, T0),
        ]


@pytest.mark.asyncio
async def test_reservar_pergunta_incrementa_grava_texto_e_encerra_na_ultima(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        sessao_id = await _sessao_com_ciclo(repo)

        for esperado in range(1, LIMITE + 1):
            respondidas = await repo.reservar_pergunta(sessao_id, LIMITE, f"pergunta {esperado}", T0)
            await repo.commit()
            assert respondidas == esperado

        sessao = await repo.obter_sessao(sessao_id)
        assert sessao is not None
        await db.refresh(sessao)
        assert sessao.perguntas_respondidas == LIMITE
        assert sessao.encerrada_em == T0
        assert sessao.ultima_mensagem_normalizada == "pergunta 10"
        # a 11ª não encontra linha: sessão encerrada
        assert await repo.reservar_pergunta(sessao_id, LIMITE, "outra", T0) is None


@pytest.mark.asyncio
async def test_reservar_pergunta_recusa_sessao_inexistente_ou_encerrada_por_bloqueio(
    fabrica_de_sessoes: Fabrica,
) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        sessao_id = await _sessao_com_ciclo(repo)
        await repo.encerrar_sessao(sessao_id, T0)
        await repo.commit()

        assert await repo.reservar_pergunta(sessao_id, LIMITE, "x", T0) is None
        assert await repo.reservar_pergunta(uuid.uuid4(), LIMITE, "x", T0) is None


@pytest.mark.asyncio
async def test_reservar_pergunta_recusa_no_limite_mesmo_com_a_sessao_nao_encerrada(fabrica_de_sessoes: Fabrica) -> None:
    # Regra 5: o limite vale por si, sem depender de `encerrada_em` (defesa em profundidade contra uma linha inconsistente)
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        sessao_id = await _sessao_com_ciclo(repo)
        await db.execute(
            text("UPDATE sessao_chat SET perguntas_respondidas = :n, encerrada_em = NULL WHERE id = :i"),
            {"n": LIMITE, "i": sessao_id},
        )
        await repo.commit()

        assert await repo.reservar_pergunta(sessao_id, LIMITE, "x", T0) is None
        (total,) = (await db.execute(text("SELECT perguntas_respondidas FROM sessao_chat"))).one()
        assert total == LIMITE


@pytest.mark.asyncio
async def test_devolver_pergunta_desfaz_a_reserva_e_reabre_a_sessao_que_ela_encerrou(
    fabrica_de_sessoes: Fabrica,
) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        sessao_id = await _sessao_com_ciclo(repo)
        for _ in range(LIMITE):
            await repo.reservar_pergunta(sessao_id, LIMITE, "x", T0)
        await repo.commit()

        await repo.devolver_pergunta(sessao_id, LIMITE)
        await repo.commit()

        linha = (
            await db.execute(
                text("SELECT perguntas_respondidas, encerrada_em FROM sessao_chat WHERE id = :i"), {"i": sessao_id}
            )
        ).one()
        assert (linha.perguntas_respondidas, linha.encerrada_em) == (LIMITE - 1, None)


@pytest.mark.asyncio
async def test_devolver_pergunta_nunca_deixa_o_contador_negativo(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        sessao_id = await _sessao_com_ciclo(repo)

        await repo.devolver_pergunta(sessao_id, LIMITE)
        await repo.commit()

        total = (await db.execute(text("SELECT perguntas_respondidas FROM sessao_chat"))).scalar_one()
        assert total == 0


@pytest.mark.asyncio
async def test_atualizar_ultima_mensagem_nao_conta_pergunta(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        sessao_id = await _sessao_com_ciclo(repo)
        await repo.reservar_pergunta(sessao_id, LIMITE, "primeira", T0)

        await repo.atualizar_ultima_mensagem(sessao_id, "asudhasudhas")
        await repo.commit()

        consulta = text("SELECT perguntas_respondidas, ultima_mensagem_normalizada FROM sessao_chat")
        linha = (await db.execute(consulta)).one()
        assert (linha.perguntas_respondidas, linha.ultima_mensagem_normalizada) == (1, "asudhasudhas")


@pytest.mark.asyncio
async def test_reservas_simultaneas_nunca_passam_do_limite(fabrica_de_sessoes: Fabrica) -> None:
    # o UPDATE condicional é o que garante o teto: 25 reservas concorrentes de uma sessão com limite 10
    async with fabrica_de_sessoes() as db:
        sessao_id = await _sessao_com_ciclo(LimitesDemoRepository(db))

    async def reservar() -> int | None:
        async with fabrica_de_sessoes() as outra:
            repo = LimitesDemoRepository(outra)
            respondidas = await repo.reservar_pergunta(sessao_id, LIMITE, "x", T0)
            await repo.commit()
            return respondidas

    resultados = await asyncio.gather(*(reservar() for _ in range(25)))

    aceitas = sorted(r for r in resultados if r is not None)
    assert aceitas == list(range(1, LIMITE + 1))
    assert resultados.count(None) == 15


@pytest.mark.asyncio
async def test_trava_por_ip_serializa_transacoes_do_mesmo_ip_e_nao_as_de_outro(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as primeira, fabrica_de_sessoes() as segunda, fabrica_de_sessoes() as terceira:
        repo1, repo2, repo3 = (LimitesDemoRepository(s) for s in (primeira, segunda, terceira))
        await repo1.travar_sessoes(HASH_A)

        # outro IP não espera
        await asyncio.wait_for(repo3.travar_sessoes(HASH_B), timeout=5)
        # a trava de mensagens é outra chave: não espera a de sessões do mesmo IP
        await asyncio.wait_for(repo3.travar_mensagens(HASH_A), timeout=5)
        # o mesmo IP espera a primeira transação terminar
        espera = asyncio.create_task(repo2.travar_sessoes(HASH_A))
        await asyncio.sleep(0.5)
        assert not espera.done()
        await repo1.commit()
        await asyncio.wait_for(espera, timeout=5)
        await repo2.commit()
        await repo3.commit()


@pytest.mark.asyncio
async def test_check_rejeita_hash_invalido_nas_quatro_tabelas(fabrica_de_sessoes: Fabrica) -> None:
    # Regra 4 no banco: o CHECK recusa o formato e o CHAR(64) recusa o que passa de 64 caracteres.
    gerador = random.Random(20261209)
    invalidos = ["203.0.113.7", "", "A" * 64, "g" * 64, "a" * 63, "a" * 65, "2001:db8::1"]
    alfabeto = "abcdefg.:0123456789 "
    invalidos += ["".join(gerador.choice(alfabeto) for _ in range(gerador.randint(1, 80))) for _ in range(20)]
    comandos = {
        "ciclo_sessao": "INSERT INTO ciclo_sessao (ip_hash, inicio, fim) VALUES (:h, now(), now())",
        "bloqueio_ip": (
            "INSERT INTO bloqueio_ip (ip_hash, motivo, inicio, fim) VALUES (:h, 'sessoes_esgotadas', now(), now())"
        ),
        "mensagem_ip": "INSERT INTO mensagem_ip (ip_hash, enviada_em) VALUES (:h, now())",
    }
    for invalido in invalidos:
        for tabela, comando in comandos.items():
            async with fabrica_de_sessoes() as db:
                with pytest.raises((IntegrityError, DBAPIError)):
                    await db.execute(text(comando), {"h": invalido})
                    await db.commit()
                await db.rollback()
    async with fabrica_de_sessoes() as db:
        ciclo = await LimitesDemoRepository(db).criar_ciclo(HASH_A, T0, T0 + timedelta(days=7))
        await db.commit()
        with pytest.raises((IntegrityError, DBAPIError)):
            await db.execute(
                text("INSERT INTO sessao_chat (id, ip_hash, ciclo_id, criada_em) VALUES (:i, :h, :c, now())"),
                {"i": uuid.uuid4(), "h": "203.0.113.7", "c": ciclo.id},
            )
            await db.commit()


@pytest.mark.asyncio
async def test_check_rejeita_motivo_de_bloqueio_desconhecido(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        with pytest.raises((IntegrityError, DBAPIError)):
            await LimitesDemoRepository(db).criar_bloqueio(HASH_A, "outro", T0, T0 + timedelta(days=7))
            await db.commit()


@pytest.mark.asyncio
async def test_check_aceita_hash_valido_nas_quatro_tabelas(fabrica_de_sessoes: Fabrica) -> None:
    async with fabrica_de_sessoes() as db:
        repo = LimitesDemoRepository(db)
        await _sessao_com_ciclo(repo)
        await repo.criar_bloqueio(HASH_A, "entradas_invalidas", T0, T0 + timedelta(days=7))
        await repo.registrar_mensagem(HASH_A, T0)
        await repo.commit()

        for tabela in ("ciclo_sessao", "sessao_chat", "bloqueio_ip", "mensagem_ip"):
            total = (await db.execute(text(f"SELECT count(*) FROM {tabela}"))).scalar_one()
            assert total == 1, tabela
