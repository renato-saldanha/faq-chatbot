import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from openai import AsyncOpenAI

from app.services.embedding_generator import EmbeddingBatchGenerator
from scripts import gerar_embeddings


class _SessaoFalsa:
    async def __aenter__(self) -> "_SessaoFalsa":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


def _item(
    id_: int, pergunta: str, com_vetor: bool = False, resposta: str = "Resposta.", ativo: bool = True
) -> SimpleNamespace:
    return SimpleNamespace(
        id=id_, pergunta=pergunta, resposta=resposta, ativo=ativo, embedding=[0.1] if com_vetor else None
    )


def _parafrase(id_: int, faq_item_id: int, texto: str, com_vetor: bool = False) -> SimpleNamespace:
    return SimpleNamespace(id=id_, faq_item_id=faq_item_id, texto=texto, embedding=[0.1] if com_vetor else None)


def _seed_com_parafrases(com_vetor: bool = False) -> tuple[list[SimpleNamespace], list[SimpleNamespace]]:
    itens = [_item(i, f"Pergunta número {i}?", com_vetor=com_vetor) for i in range(1, 51)]
    parafrases = [_parafrase(p, (p - 1) // 5 + 1, f"Paráfrase {p}?", com_vetor=com_vetor) for p in range(1, 251)]
    return itens, parafrases


def _preparar(
    monkeypatch: pytest.MonkeyPatch,
    itens: list[SimpleNamespace],
    stub: Any = None,
    chave: str = "sk-test-stub",
    parafrases: list[SimpleNamespace] | None = None,
) -> tuple[MagicMock, AsyncMock]:
    monkeypatch.setattr(gerar_embeddings, "get_settings", lambda: SimpleNamespace(openai_api_key=chave))
    todas = parafrases or []
    repositorio = AsyncMock()
    # Responde como o banco: só itens ativos e só as paráfrases dos itens pedidos.
    repositorio.list_all.side_effect = lambda only_active=True: [i for i in itens if i.ativo or not only_active]
    repositorio.list_parafrases_without_embedding.side_effect = lambda ids: [
        p for p in todas if p.faq_item_id in ids and p.embedding is None
    ]
    repositorio.count_parafrases_with_embedding.side_effect = lambda ids: sum(
        1 for p in todas if p.faq_item_id in ids and p.embedding is not None
    )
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
    itens, parafrases = _seed_com_parafrases()
    _, repositorio = _preparar(monkeypatch, itens, stub, parafrases=parafrases)

    codigo = await gerar_embeddings.run()

    captura = capsys.readouterr()
    assert codigo == 0
    assert "300 embeddings gerados, 0 já existiam" in captura.out.splitlines()
    assert captura.err == ""
    assert [len(requisicao["input"]) for requisicao in stub.requests()] == [100, 100, 100]
    textos = [texto for requisicao in stub.requests() for texto in requisicao["input"]]
    assert textos == [f"pergunta numero {i} resposta" for i in range(1, 51)] + [f"parafrase {p}" for p in range(1, 251)]
    repositorio.save_embedding_batch.assert_awaited_once()
    assert len(repositorio.save_embedding_batch.await_args.args[0]) == 50
    assert [len(c.args[0]) for c in repositorio.save_parafrase_embedding_batch.await_args_list] == [50, 100, 100]


@pytest.mark.asyncio
async def test_segunda_execucao_nao_gera(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory()
    itens, parafrases = _seed_com_parafrases(com_vetor=True)
    _, repositorio = _preparar(monkeypatch, itens, stub, parafrases=parafrases)

    codigo = await gerar_embeddings.run()

    assert codigo == 0
    assert "0 embeddings gerados, 300 já existiam" in capsys.readouterr().out.splitlines()
    assert stub.requests() == []
    repositorio.save_embedding_batch.assert_not_awaited()
    repositorio.save_parafrase_embedding_batch.assert_not_awaited()


@pytest.mark.asyncio
async def test_parafrases_de_itens_inativos_ficam_de_fora(
    stub_factory, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stub = stub_factory()
    itens = [_item(1, "Ativo?"), _item(2, "Inativo?", ativo=False)]
    parafrases = [_parafrase(p, 2, f"Do inativo {p}") for p in range(1, 6)]
    parafrases += [_parafrase(6, 2, "Do inativo com vetor", com_vetor=True), _parafrase(7, 1, "Do ativo")]
    _preparar(monkeypatch, itens, stub, parafrases=parafrases)

    codigo = await gerar_embeddings.run()

    assert codigo == 0
    assert stub.requests()[0]["input"] == ["ativo resposta", "do ativo"]
    assert "2 embeddings gerados, 0 já existiam" in capsys.readouterr().out.splitlines()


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


_SEGREDO_NO_CORPO = "sk-proj-sintetico-do-corpo"


def _corpo_de_embeddings(quantidade: int, dimensao: int = 1536) -> dict[str, Any]:
    return {
        "object": "list",
        "model": "text-embedding-3-small",
        "usage": {"prompt_tokens": 1, "total_tokens": 1},
        "data": [{"object": "embedding", "index": i, "embedding": [0.01] * dimensao} for i in range(quantidade)],
    }


def _resposta_fora_do_formato(tipo: str, quantidade: int) -> httpx.Response:
    """Resposta HTTP 200 fora do formato da API, como a de um proxy ou gateway, com um segredo sintético no corpo."""
    if tipo == "html":
        html = f"<html><body>502 Bad Gateway {_SEGREDO_NO_CORPO}</body></html>"
        return httpx.Response(200, content=html.encode(), headers={"content-type": "text/html"})
    if tipo == "json-quebrado":
        corpo = '{"data": [' + _SEGREDO_NO_CORPO
        return httpx.Response(200, content=corpo.encode(), headers={"content-type": "application/json"})
    return httpx.Response(200, json=_corpo_de_embeddings(quantidade, dimensao=1535))


@pytest.mark.asyncio
@pytest.mark.parametrize("tipo", ["html", "json-quebrado", "vetor-curto"])
async def test_resposta_fora_do_formato_mantem_lotes_e_informa_o_tipo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tipo: str
) -> None:
    lotes: list[int] = []

    def responder(requisicao: httpx.Request) -> httpx.Response:
        quantidade = len(json.loads(requisicao.content)["input"])
        lotes.append(quantidade)
        if len(lotes) == 1:
            return httpx.Response(200, json=_corpo_de_embeddings(quantidade))
        return _resposta_fora_do_formato(tipo, quantidade)

    itens = [_item(i, f"Pergunta número {i}?") for i in range(1, 151)]
    _, repositorio = _preparar(monkeypatch, itens)
    cliente = AsyncOpenAI(
        api_key="sk-test-stub",
        base_url="http://openai.invalid/v1",
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(responder)),
    )
    gerador = EmbeddingBatchGenerator(cliente, "text-embedding-3-small")
    monkeypatch.setattr(gerar_embeddings, "get_embedding_generator", lambda: gerador)

    codigo = await gerar_embeddings.run()

    captura = capsys.readouterr()
    assert codigo == 1
    assert lotes == [100, 50]
    assert "100 gerados antes da falha; rode de novo para concluir" in captura.err
    assert "Motivo: RespostaForaDoFormato" in captura.err
    assert _SEGREDO_NO_CORPO not in captura.err
    assert captura.out == ""
    repositorio.save_embedding_batch.assert_awaited_once()
    assert len(repositorio.save_embedding_batch.await_args.args[0]) == 100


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
