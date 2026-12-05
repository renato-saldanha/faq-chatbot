from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from openai import AsyncOpenAI

from app.services.embedding_generator import EmbeddingBatchGenerator
from scripts import gerar_embeddings


class _SessaoFalsa:
    async def __aenter__(self) -> "_SessaoFalsa":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


def _item(id_: int, pergunta: str, com_vetor: bool = False, resposta: str = "Resposta.") -> SimpleNamespace:
    return SimpleNamespace(id=id_, pergunta=pergunta, resposta=resposta, embedding=[0.1] if com_vetor else None)


def _preparar(
    monkeypatch: pytest.MonkeyPatch, itens: list[SimpleNamespace], stub: Any = None, chave: str = "sk-test-stub"
) -> tuple[MagicMock, AsyncMock]:
    monkeypatch.setattr(gerar_embeddings, "get_settings", lambda: SimpleNamespace(openai_api_key=chave))
    repositorio = AsyncMock()
    repositorio.list_all.return_value = itens
    fabrica_repositorio = MagicMock(return_value=repositorio)
    monkeypatch.setattr(gerar_embeddings, "FaqRepository", fabrica_repositorio)
    monkeypatch.setattr(gerar_embeddings, "async_session_maker", lambda: _SessaoFalsa())
    gerador: Any = MagicMock(name="gerador")
    if stub is not None:
        cliente = AsyncOpenAI(api_key="sk-test-stub", base_url=stub.base_url, timeout=10.0, max_retries=0)
        gerador = EmbeddingBatchGenerator(cliente, "text-embedding-3-small")
    monkeypatch.setattr(gerar_embeddings, "get_embedding_generator", lambda: gerador)
    return fabrica_repositorio, repositorio


@pytest.mark.asyncio
async def test_primeira_execucao_gera_todos(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory()
    itens = [_item(i, f"Pergunta número {i}?") for i in range(1, 51)]
    _, repositorio = _preparar(monkeypatch, itens, stub)

    codigo = await gerar_embeddings.run()

    captura = capsys.readouterr()
    assert codigo == 0
    assert "50 embeddings gerados, 0 já existiam" in captura.out.splitlines()
    assert captura.err == ""
    assert len(stub.requests()) == 1
    assert stub.requests()[0]["input"] == [f"pergunta numero {i} resposta" for i in range(1, 51)]
    repositorio.save_embedding_batch.assert_awaited_once()
    assert len(repositorio.save_embedding_batch.await_args.args[0]) == 50


@pytest.mark.asyncio
async def test_segunda_execucao_nao_gera(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory()
    itens = [_item(i, f"Pergunta número {i}?", com_vetor=True) for i in range(1, 51)]
    _, repositorio = _preparar(monkeypatch, itens, stub)

    codigo = await gerar_embeddings.run()

    assert codigo == 0
    assert "0 embeddings gerados, 50 já existiam" in capsys.readouterr().out.splitlines()
    assert stub.requests() == []
    repositorio.save_embedding_batch.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("chave", ["", "   "])
async def test_sem_chave_sai_com_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], chave: str
) -> None:
    fabrica_repositorio, _ = _preparar(monkeypatch, [_item(1, "p")], chave=chave)

    codigo = await gerar_embeddings.run()

    captura = capsys.readouterr()
    assert codigo == 1
    assert "OPENAI_API_KEY não definida: nada foi gerado" in captura.err
    assert captura.out == ""
    fabrica_repositorio.assert_not_called()


@pytest.mark.asyncio
async def test_falha_no_meio_mantem_lotes(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory(fail_from_call=2, fail_disconnect=True)
    itens = [_item(i, f"Pergunta número {i}?") for i in range(1, 151)]
    _, repositorio = _preparar(monkeypatch, itens, stub)

    codigo = await gerar_embeddings.run()

    captura = capsys.readouterr()
    assert codigo == 1
    assert "100 gerados antes da falha; rode de novo para concluir" in captura.err
    assert "Motivo: APIConnectionError" in captura.err
    assert captura.out == ""
    repositorio.save_embedding_batch.assert_awaited_once()
    assert len(repositorio.save_embedding_batch.await_args.args[0]) == 100


@pytest.mark.asyncio
async def test_falha_http_informa_o_status_sem_a_mensagem_da_api(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory(fail_from_call=1, fail_status=429, fail_code="api_key_spend_limit_exceeded")
    _preparar(monkeypatch, [_item(1, "Pergunta?")], stub)

    codigo = await gerar_embeddings.run()

    erro = capsys.readouterr().err
    assert codigo == 1
    assert "0 gerados antes da falha; rode de novo para concluir" in erro
    assert "Motivo: RateLimitError (HTTP 429)" in erro
    assert "simulated failure" not in erro


@pytest.mark.asyncio
async def test_pendentes_vao_ordenados_por_id_e_existentes_sao_contados(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory()
    itens = [_item(3, "Terceira?"), _item(2, "Segunda?", com_vetor=True), _item(1, "Primeira?")]
    _preparar(monkeypatch, itens, stub)

    codigo = await gerar_embeddings.run()

    assert codigo == 0
    assert stub.requests()[0]["input"] == ["primeira resposta", "terceira resposta"]
    assert "2 embeddings gerados, 1 já existiam" in capsys.readouterr().out.splitlines()


@pytest.mark.asyncio
async def test_envia_pergunta_e_resposta(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory()
    itens = [
        _item(
            1, "Qual o prazo de entrega?", resposta="O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região."
        )
    ]
    _preparar(monkeypatch, itens, stub)

    codigo = await gerar_embeddings.run()

    assert codigo == 0
    assert stub.requests()[0]["input"] == [
        "qual o prazo de entrega o prazo padrao e de 5 a 10 dias uteis dependendo da sua regiao"
    ]


@pytest.mark.asyncio
async def test_base_vazia(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _preparar(monkeypatch, [])

    codigo = await gerar_embeddings.run()

    assert codigo == 0
    assert "0 embeddings gerados, 0 já existiam" in capsys.readouterr().out.splitlines()
