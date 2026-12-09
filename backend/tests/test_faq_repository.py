import random
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import make_transient_to_detached

from app.models import Categoria, FaqItem, FaqParafrase
from app.repositories.faq_repository import FaqRepository, VetorDoItem
from tests.conftest import make_session_with_scalars


@pytest.mark.asyncio
async def test_list_all_retorna_itens():
    item = FaqItem(id=1, categoria_id=1, pergunta="p", resposta="r", ativo=True)
    session = make_session_with_scalars([item])
    repo = FaqRepository(session)

    result = await repo.list_all()

    assert result == [item]


@pytest.mark.asyncio
async def test_get_by_id_encontrado():
    item = FaqItem(id=1, categoria_id=1, pergunta="p", resposta="r", ativo=True)
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = item
    session.execute.return_value = result
    repo = FaqRepository(session)

    found = await repo.get_by_id(1)

    assert found is item


@pytest.mark.asyncio
async def test_get_by_id_nao_encontrado():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result
    repo = FaqRepository(session)

    found = await repo.get_by_id(999)

    assert found is None


@pytest.mark.asyncio
async def test_create_adiciona_e_commita():
    session = AsyncMock()
    repo = FaqRepository(session)

    await repo.create(categoria_id=1, pergunta="p", resposta="r")

    session.add.assert_called_once()
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_respeita_ativo_false():
    session = AsyncMock()
    session.add = MagicMock()
    repo = FaqRepository(session)

    item = await repo.create(categoria_id=1, pergunta="p", resposta="r", ativo=False)

    assert item.ativo is False


def _session_com_item(item: FaqItem) -> AsyncMock:
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = item
    session.execute.return_value = result
    return session


def _sql_executados(session: AsyncMock) -> list[str]:
    return [str(chamada.args[0]) for chamada in session.execute.await_args_list]


def _apagou_parafrases_antes_do_commit(session: AsyncMock, faq_item_id: int) -> bool:
    ordem = [nome for nome, _args, _kwargs in session.mock_calls if nome in ("execute", "commit")]
    deletes = [
        posicao
        for posicao, chamada in enumerate(session.execute.await_args_list)
        if str(chamada.args[0]).startswith("DELETE FROM faq_parafrase")
    ]
    if len(deletes) != 1:
        return False
    statement = session.execute.await_args_list[deletes[0]].args[0]
    parametros = statement.compile().params
    posicao_do_delete = [i for i, nome in enumerate(ordem) if nome == "execute"][deletes[0]]
    return list(parametros.values()) == [faq_item_id] and "commit" in ordem[posicao_do_delete + 1 :]


@pytest.mark.asyncio
async def test_update_com_pergunta_nova_zera_embedding_e_apaga_parafrases():
    """Regressão: editar o texto mantinha o vetor do texto antigo e o chat seguia casando com ele."""
    item = FaqItem(id=7, categoria_id=1, pergunta="antiga", resposta="r", ativo=True, embedding=[0.1, 0.2])
    session = _session_com_item(item)
    repo = FaqRepository(session)

    await repo.update(7, categoria_id=1, pergunta="nova", resposta="r", ativo=True)

    assert item.pergunta == "nova"
    assert item.embedding is None
    # As paráfrases do seed foram escritas para o texto antigo (PRD §6 F01): ficam erradas com o novo.
    assert _apagou_parafrases_antes_do_commit(session, 7)


@pytest.mark.asyncio
async def test_update_com_resposta_nova_zera_embedding_e_apaga_parafrases():
    # O vetor do item vem da pergunta seguida da resposta (PRD §6 F01): resposta nova, vetor velho.
    item = FaqItem(id=7, categoria_id=1, pergunta="igual", resposta="r", ativo=True, embedding=[0.1, 0.2])
    session = _session_com_item(item)
    repo = FaqRepository(session)

    await repo.update(7, categoria_id=1, pergunta="igual", resposta="outra resposta", ativo=True)

    assert item.resposta == "outra resposta"
    assert item.embedding is None
    assert _apagou_parafrases_antes_do_commit(session, 7)


@pytest.mark.asyncio
@pytest.mark.parametrize("lido", [None, [0.1, 0.2]], ids=["lido-sem-vetor", "lido-com-vetor"])
@pytest.mark.parametrize("mudanca", ["pergunta", "resposta", "as-duas", "so-categoria-e-ativo"])
async def test_update_leva_embedding_nulo_ao_update_so_quando_o_texto_muda(lido, mudanca):
    # O ORM só põe no UPDATE o atributo com histórico. Com o item lido sem vetor (pendente), `embedding = None` não
    # muda nada, e um lote do texto antigo gravado entre a leitura e o commit da edição (a guarda de
    # `save_embedding_batch` ainda vê o texto antigo) deixaria o vetor antigo no texto novo (spec da F01,
    # Assumption 44). O UPDATE da edição precisa levar `embedding = NULL` sempre que o texto muda.
    item = FaqItem(id=7, categoria_id=1, pergunta="antiga", resposta="r", ativo=True, embedding=lido)
    make_transient_to_detached(item)
    pergunta = "nova" if mudanca in ("pergunta", "as-duas") else "antiga"
    resposta = "outra" if mudanca in ("resposta", "as-duas") else "r"
    repo = FaqRepository(_session_com_item(item))

    await repo.update(7, categoria_id=2, pergunta=pergunta, resposta=resposta, ativo=mudanca != "so-categoria-e-ativo")

    historico = inspect(item).attrs.embedding.history
    if mudanca == "so-categoria-e-ativo":
        assert not historico.has_changes()
        assert item.embedding == lido
    else:
        assert list(historico.added) == [None]
        assert item.embedding is None


@pytest.mark.asyncio
async def test_update_so_de_categoria_e_ativo_mantem_embedding_e_parafrases():
    item = FaqItem(id=7, categoria_id=1, pergunta="igual", resposta="r", ativo=True, embedding=[0.1, 0.2])
    session = _session_com_item(item)
    repo = FaqRepository(session)

    await repo.update(7, categoria_id=2, pergunta="igual", resposta="r", ativo=False)

    assert item.categoria_id == 2
    assert item.embedding == [0.1, 0.2]
    assert not [sql for sql in _sql_executados(session) if "faq_parafrase" in sql]


@pytest.mark.asyncio
async def test_delete_item_inexistente_retorna_false():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result
    repo = FaqRepository(session)

    deleted = await repo.delete(999)

    assert deleted is False
    session.delete.assert_not_called()


@pytest.mark.asyncio
async def test_find_nearest_by_embedding_retorna_item_e_distancia():
    item = FaqItem(id=1, categoria_id=1, pergunta="p", resposta="r", ativo=True)
    session = AsyncMock()
    result = MagicMock()
    result.first.return_value = (item, 0.05)
    session.execute.return_value = result
    repo = FaqRepository(session)

    nearest = await repo.find_nearest_by_embedding([1.0, 0.0], [1])

    assert nearest == (item, 0.05)


@pytest.mark.asyncio
async def test_find_nearest_by_embedding_sem_candidatos_retorna_none():
    session = AsyncMock()
    result = MagicMock()
    result.first.return_value = None
    session.execute.return_value = result
    repo = FaqRepository(session)

    nearest = await repo.find_nearest_by_embedding([1.0, 0.0], [])

    assert nearest is None


@pytest.mark.asyncio
async def test_create_categoria():
    session = AsyncMock()
    repo = FaqRepository(session)

    await repo.create_categoria(nome="Suporte", slug="suporte")

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert isinstance(added, Categoria)
    assert added.nome == "Suporte"
    assert added.slug == "suporte"


@pytest.mark.asyncio
async def test_save_embedding_batch_executa_update_e_commita():
    session = AsyncMock()
    repo = FaqRepository(session)

    await repo.save_embedding_batch(
        [
            VetorDoItem(1, "Pergunta 1?", "Resposta 1.", [0.1, 0.2]),
            VetorDoItem(2, "Pergunta 2?", "Resposta 2.", [0.3, 0.4]),
        ]
    )

    session.execute.assert_awaited_once()
    statement, params = session.execute.await_args.args
    assert str(statement).startswith("UPDATE faq_item SET embedding=")
    assert len(params) == 2
    assert sorted(p["alvo_id"] for p in params) == [1, 2]
    assert {p["alvo_id"]: p["vetor"] for p in params} == {1: [0.1, 0.2], 2: [0.3, 0.4]}
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_save_embedding_batch_vazio_nao_toca_sessao():
    session = AsyncMock()
    repo = FaqRepository(session)

    await repo.save_embedding_batch([])

    session.execute.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_save_parafrase_embedding_batch_executa_update_e_commita():
    session = AsyncMock()
    repo = FaqRepository(session)

    await repo.save_parafrase_embedding_batch([(11, [0.1, 0.2]), (12, [0.3, 0.4])])

    session.execute.assert_awaited_once()
    statement, params = session.execute.await_args.args
    assert str(statement).startswith("UPDATE faq_parafrase SET embedding=")
    assert {p["alvo_id"]: p["vetor"] for p in params} == {11: [0.1, 0.2], 12: [0.3, 0.4]}
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_save_parafrase_embedding_batch_vazio_nao_toca_sessao():
    session = AsyncMock()
    repo = FaqRepository(session)

    await repo.save_parafrase_embedding_batch([])

    session.execute.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_list_parafrases_without_embedding_filtra_itens_e_ordena_por_id():
    parafrase = FaqParafrase(id=3, faq_item_id=1, texto="t")
    session = make_session_with_scalars([parafrase])
    repo = FaqRepository(session)

    result = await repo.list_parafrases_without_embedding([1, 2])

    assert result == [parafrase]
    sql = str(session.execute.await_args.args[0].compile(compile_kwargs={"literal_binds": True}))
    assert "faq_parafrase.embedding IS NULL" in sql
    assert "faq_parafrase.faq_item_id IN (1, 2)" in sql
    assert sql.rstrip().endswith("ORDER BY faq_parafrase.id")


@pytest.mark.asyncio
async def test_list_parafrases_without_embedding_sem_itens_nao_consulta():
    session = AsyncMock()
    repo = FaqRepository(session)

    assert await repo.list_parafrases_without_embedding([]) == []
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_count_parafrases_with_embedding_conta_so_dos_itens():
    session = AsyncMock()
    result = MagicMock()
    result.scalar_one.return_value = 250
    session.execute.return_value = result
    repo = FaqRepository(session)

    total = await repo.count_parafrases_with_embedding([1, 2])

    assert total == 250
    sql = str(session.execute.await_args.args[0].compile(compile_kwargs={"literal_binds": True}))
    assert "count(faq_parafrase.embedding)" in sql
    assert "faq_parafrase.faq_item_id IN (1, 2)" in sql


@pytest.mark.asyncio
async def test_count_parafrases_with_embedding_sem_itens_e_zero():
    session = AsyncMock()
    repo = FaqRepository(session)

    assert await repo.count_parafrases_with_embedding([]) == 0
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_busca_considera_parafrases():
    # O score do item é o maior cosseno entre a pergunta e os vetores do item e das paráfrases dele (PRD §6 F01).
    session = AsyncMock()
    result = MagicMock()
    result.first.return_value = None
    session.execute.return_value = result
    repo = FaqRepository(session)

    await repo.find_nearest_by_embedding([0.5] * 1536, [1, 2])

    sql = " ".join(str(session.execute.await_args.args[0].compile(compile_kwargs={"literal_binds": True})).split())
    assert "UNION ALL" in sql
    parte_do_item, parte_da_parafrase = sql.split("UNION ALL")
    assert "FROM faq_item WHERE faq_item.id IN (1, 2) AND faq_item.embedding IS NOT NULL" in parte_do_item
    assert (
        "FROM faq_parafrase WHERE faq_parafrase.faq_item_id IN (1, 2) AND faq_parafrase.embedding IS NOT NULL"
        in parte_da_parafrase
    )
    assert sql.endswith("LIMIT 1")
    assert "ORDER BY" in parte_da_parafrase


@pytest.mark.asyncio
async def test_rank_by_embedding_agrupa_por_item_e_limita():
    # O ranking da avaliação usa a mesma subconsulta da busca (o maior cosseno entre o item e as paráfrases dele),
    # agrupada por item, e o limite chega como parâmetro, nunca interpolado no SQL (spec da F01, D31).
    session = AsyncMock()
    result = MagicMock()
    result.all.return_value = [(3, 0.1), (1, 0.25)]
    session.execute.return_value = result
    repo = FaqRepository(session)

    ranking = await repo.rank_by_embedding([0.5] * 1536, [1, 2, 3], 5)

    consulta = session.execute.await_args.args[0]
    sql = " ".join(str(consulta.compile(compile_kwargs={"literal_binds": True})).split())
    parametrizado = " ".join(str(consulta.compile()).split())
    assert ranking == [(3, 0.1), (1, 0.25)]
    assert "UNION ALL" in sql
    assert "GROUP BY" in sql
    assert "min(" in sql
    assert "FROM faq_item WHERE faq_item.id IN (1, 2, 3) AND faq_item.embedding IS NOT NULL" in sql
    assert "faq_parafrase.faq_item_id IN (1, 2, 3) AND faq_parafrase.embedding IS NOT NULL" in sql
    assert sql.endswith("LIMIT 5")
    assert "LIMIT :param_1" in parametrizado or "LIMIT %(param_1)s" in parametrizado


# Alfabeto das entradas hostis: acentos, maiúsculas, pontuação, espaços de vários tipos (inclusive nas pontas),
# marca combinante, emoji e letras de outras escritas. A guarda compara o texto cru, como a edição.
_ALFABETO_HOSTIL = "abcxyzÁÉÍÓÚÃÕÇáéíóúãõç?!.,;:-'\"()% \t\n\xa0\u2028\u0301ﬁ😀0123456789ΩЖ"


def _texto_hostil(rng: random.Random) -> str:
    return "".join(rng.choice(_ALFABETO_HOSTIL) for _ in range(rng.randint(0, 40)))


@pytest.mark.asyncio
async def test_save_embedding_batch_so_grava_se_a_pergunta_e_a_resposta_ainda_sao_as_lidas():
    # Uma edição da pergunta ou da resposta durante a geração já zerou o vetor (`update`); o vetor do texto
    # antigo não pode voltar ao item (spec da F01, D21). Os valores vão crus: a edição compara o texto cru.
    rng = random.Random(20261207)
    vetores = [VetorDoItem(i, _texto_hostil(rng), _texto_hostil(rng), [0.1 * i]) for i in range(1, 51)]
    session = AsyncMock()
    repo = FaqRepository(session)

    await repo.save_embedding_batch(vetores)

    statement, params = session.execute.await_args.args
    sql = " ".join(str(statement).split())
    assert sql.startswith("UPDATE faq_item SET embedding=:vetor")
    assert sql.split(" WHERE ", 1)[1] == (
        "faq_item.id = :alvo_id AND faq_item.pergunta = :pergunta_lida AND faq_item.resposta = :resposta_lida"
    )
    assert [(p["alvo_id"], p["pergunta_lida"], p["resposta_lida"], p["vetor"]) for p in params] == [
        tuple(vetor) for vetor in vetores
    ]
    session.commit.assert_awaited_once()
