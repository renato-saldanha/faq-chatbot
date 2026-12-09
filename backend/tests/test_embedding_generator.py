import base64
import copy
import json
import math
import random
import struct
import sys
from collections.abc import AsyncGenerator
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from openai import APIError, AsyncOpenAI

from app.services.embedding_generator import (
    BATCH_SIZE,
    EmbeddingBatch,
    EmbeddingBatchGenerator,
    RespostaForaDoFormato,
)

MODELO = "text-embedding-3-small"
DIM = 1536


def _vetor(texto: str) -> list[float]:
    base = float(sum(texto.encode("utf-8")) % 997)
    return [base] + [0.0] * (DIM - 1)


def _resposta(textos: list[str], embaralhar: bool = False) -> SimpleNamespace:
    data = [SimpleNamespace(index=i, embedding=_vetor(t)) for i, t in enumerate(textos)]
    if embaralhar:
        data = list(reversed(data))
    return SimpleNamespace(data=data)


def _client(falhar_na_chamada: int | None = None, embaralhar: bool = False) -> AsyncMock:
    client = AsyncMock()
    chamadas = {"n": 0}

    async def create(model: str, input: list[str]) -> SimpleNamespace:
        chamadas["n"] += 1
        if falhar_na_chamada is not None and chamadas["n"] >= falhar_na_chamada:
            raise APIError("falha simulada", request=MagicMock(), body=None)
        return _resposta(input, embaralhar)

    client.embeddings.create.side_effect = create
    return client


def test_batch_size_e_100() -> None:
    assert BATCH_SIZE == 100


@pytest.mark.asyncio
async def test_generate_um_lote_preserva_ordem() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = ["qual o prazo de entrega", "como recupero minha senha", "qual o prazo de entrega"]

    batch = await generator.generate(textos)

    client.embeddings.create.assert_awaited_once_with(model=MODELO, input=textos)
    assert batch.modelo == MODELO
    assert batch.textos == tuple(textos)
    assert len(batch.vetores) == 3
    assert all(len(v) == DIM for v in batch.vetores)
    assert batch.vetores[0] == batch.vetores[2]
    assert batch.vetores[0] != batch.vetores[1]


@pytest.mark.asyncio
async def test_generate_150_textos_faz_dois_lotes() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = [f"texto {i:03d}" for i in range(1, 151)]

    batch = await generator.generate(textos)

    entradas = [c.kwargs["input"] for c in client.embeddings.create.await_args_list]
    assert [len(e) for e in entradas] == [100, 50]
    assert entradas[0] == textos[:100]
    assert entradas[1] == textos[100:]
    assert batch.textos == tuple(textos)
    assert len(batch.vetores) == 150


@pytest.mark.asyncio
async def test_generate_lista_vazia_nao_chama_api() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)

    batch = await generator.generate([])

    client.embeddings.create.assert_not_awaited()
    assert batch == EmbeddingBatch(modelo=MODELO, textos=(), vetores=())


@pytest.mark.asyncio
async def test_iter_batches_entrega_lote_antes_da_falha() -> None:
    client = _client(falhar_na_chamada=2)
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = [f"texto {i:03d}" for i in range(1, 151)]
    entregues: list[EmbeddingBatch] = []

    with pytest.raises(APIError):
        async for lote in generator.iter_batches(textos):
            entregues.append(lote)

    assert len(entregues) == 1
    assert entregues[0].textos == tuple(textos[:100])
    assert len(entregues[0].vetores) == 100


@pytest.mark.asyncio
async def test_iter_batches_nao_pede_o_proximo_lote_antes_de_o_consumidor_voltar() -> None:
    client = _client()
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = [f"texto {i:03d}" for i in range(1, 151)]

    iterador = cast(AsyncGenerator[EmbeddingBatch, None], generator.iter_batches(textos))
    primeiro = await anext(iterador)

    assert len(primeiro.textos) == 100
    assert client.embeddings.create.await_count == 1
    await iterador.aclose()


@pytest.mark.asyncio
async def test_ordena_resposta_por_index() -> None:
    client = _client(embaralhar=True)
    generator = EmbeddingBatchGenerator(client, MODELO)
    textos = ["a", "bb", "ccc"]

    batch = await generator.generate(textos)

    assert batch.vetores == tuple(_vetor(t) for t in textos)


# --- contra o dublê HTTP da API (o mesmo caminho do backend real: SDK -> OPENAI_BASE_URL) ---


def _gerador_contra(stub, monkeypatch: pytest.MonkeyPatch) -> EmbeddingBatchGenerator:
    from app.api import _deps

    monkeypatch.setenv("OPENAI_BASE_URL", stub.base_url)
    monkeypatch.setattr(
        _deps, "get_settings", lambda: SimpleNamespace(openai_api_key="sk-test-stub", openai_model=MODELO)
    )
    _deps.get_openai_client.cache_clear()
    _deps.get_embedding_generator.cache_clear()
    try:
        return _deps.get_embedding_generator()
    finally:
        _deps.get_openai_client.cache_clear()
        _deps.get_embedding_generator.cache_clear()


@pytest.mark.asyncio
async def test_dubla_tres_textos_num_lote_com_a_ordem_preservada(stub_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = stub_factory()
    gerador = _gerador_contra(stub, monkeypatch)
    textos = ["qual o prazo de entrega", "como recupero minha senha", "qual o prazo de entrega"]

    batch = await gerador.generate(textos)

    assert batch.modelo == MODELO
    assert len(batch.vetores) == 3
    assert all(len(v) == DIM for v in batch.vetores)
    assert batch.vetores[0] == batch.vetores[2]
    assert batch.vetores[0] != batch.vetores[1]
    assert [r["input"] for r in stub.requests()] == [textos]


@pytest.mark.asyncio
async def test_dubla_150_textos_viram_dois_lotes_consecutivos(stub_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = stub_factory()
    gerador = _gerador_contra(stub, monkeypatch)
    textos = [f"texto {i:03d}" for i in range(1, 151)]

    batch = await gerador.generate(textos)

    assert [r["input"] for r in stub.requests()] == [textos[:100], textos[100:]]
    assert batch.textos == tuple(textos)
    assert len(batch.vetores) == 150


@pytest.mark.asyncio
async def test_dubla_lote_concluido_e_entregue_antes_da_falha_do_seguinte(
    stub_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub = stub_factory(fail_from_call=2, fail_status=500)
    gerador = _gerador_contra(stub, monkeypatch)
    textos = [f"texto {i:03d}" for i in range(1, 151)]
    entregues: list[EmbeddingBatch] = []

    with pytest.raises(APIError):
        async for lote in gerador.iter_batches(textos):
            entregues.append(lote)

    assert len(entregues) == 1
    assert entregues[0].textos == tuple(textos[:100])
    assert all(len(v) == DIM for v in entregues[0].vetores)


@pytest.mark.asyncio
async def test_dubla_lista_vazia_nao_chama_a_api(stub_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = stub_factory()
    gerador = _gerador_contra(stub, monkeypatch)

    batch = await gerador.generate([])

    assert batch == EmbeddingBatch(modelo=MODELO, textos=(), vetores=())
    assert stub.requests() == []


@pytest.mark.asyncio
async def test_fabrica_sem_novas_tentativas(stub_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = stub_factory(fail_from_call=1, fail_status=500)
    gerador = _gerador_contra(stub, monkeypatch)

    with pytest.raises(APIError):
        await gerador.generate(["a"])

    assert len(stub.requests()) == 1


# Corpo de resposta fora do formato da API (Regra 1). Um proxy ou gateway pode responder HTTP 200 com uma página HTML
# ou com JSON de outro formato, e o SDK não valida o corpo: devolve o texto, levanta um erro de leitura ou monta um
# objeto incompleto. O gerador tem de transformar isso em RespostaForaDoFormato, que a busca trata como falha da API e
# responde pelo fuzzy, em vez de deixar o erro virar 500 adiante, ao ler, gravar ou comparar o vetor.

_SEMENTE = 20261205
_SEGREDO_NO_CORPO = "sk-proj-sintetico-do-corpo"


def _corpo_valido(k: int, rng: random.Random) -> dict[str, Any]:
    return {
        "object": "list",
        "model": MODELO,
        "data": [
            {"object": "embedding", "index": i, "embedding": [round(rng.uniform(-1, 1), 3)] + [0.0] * (DIM - 1)}
            for i in range(k)
        ],
        "usage": {"prompt_tokens": k, "total_tokens": k},
    }


def _corromper(corpo: dict[str, Any], k: int, rng: random.Random) -> object:
    """Uma alteração do corpo: a maioria o tira do formato; embaralhar e acrescentar campos o mantêm válido."""
    dados = corpo.get("data")
    elementos = [d for d in dados if isinstance(d, dict)] if isinstance(dados, list) else []
    opcao = rng.randrange(10)
    if opcao == 0:
        return rng.choice([None, 7, "ok", [], [copy.deepcopy(corpo)], {"error": {"message": _SEGREDO_NO_CORPO}}])
    if opcao == 1:
        corpo.pop("data", None)
    elif opcao == 2:
        corpo["data"] = rng.choice([None, "x", {"0": 1}, 3])
    elif opcao == 3 and isinstance(dados, list):
        if dados and rng.random() < 0.5:
            dados.pop()
        else:
            dados.append(copy.deepcopy(elementos[0]) if elementos else {})
    elif opcao == 4 and isinstance(dados, list) and dados:
        dados[rng.randrange(len(dados))] = rng.choice([None, 1, "x", [0.1]])
    elif opcao == 5 and elementos:
        alvo = rng.choice(elementos)
        if rng.random() < 0.2:
            alvo.pop("index", None)
        else:
            alvo["index"] = rng.choice(["0", True, 0.0, -1, k, None, rng.randrange(k)])
    elif opcao == 6 and elementos:
        alvo = rng.choice(elementos)
        atual = alvo.get("embedding")
        vetor: list[Any] = atual if isinstance(atual, list) else [0.0] * DIM
        if rng.random() < 0.2:
            alvo.pop("embedding", None)
        else:
            alvo["embedding"] = rng.choice([None, "0.5", {"x": 1}, [], vetor[:-1], vetor + [0.0]])
    elif opcao == 7 and elementos:
        alvo = rng.choice(elementos)
        if isinstance(alvo.get("embedding"), list) and alvo["embedding"]:
            posicao = rng.randrange(len(alvo["embedding"]))
            alvo["embedding"][posicao] = rng.choice(
                [None, "0.5", [0.1], {"x": 1}, math.nan, math.inf, -math.inf, 10**400]
            )
    elif opcao == 8 and isinstance(dados, list):
        rng.shuffle(dados)
    elif opcao == 9:
        corpo["extra"] = {"campo": "novo"}
        for elemento in elementos:
            elemento["outro"] = 1
    return corpo


def _caso(rng: random.Random) -> tuple[int, bytes, str | None]:
    """Quantidade de textos do lote, corpo da resposta e Content-Type (None: sem o cabeçalho)."""
    k = rng.randint(1, 3)
    tipo = rng.choices(["json", "html", "texto", "truncado", "profundo", "vazio"], weights=[20, 1, 1, 1, 1, 1])[0]
    if tipo == "html":
        return k, f"<html><body>502 Bad Gateway {_SEGREDO_NO_CORPO}</body></html>".encode(), "text/html"
    if tipo == "texto":
        return k, b"OK", "text/plain"
    if tipo == "truncado":
        return k, json.dumps(_corpo_valido(k, rng)).encode()[:-7], "application/json"
    if tipo == "profundo":
        return k, b"[" * 100_000 + b"]" * 100_000, "application/json"
    if tipo == "vazio":
        return k, b"", "application/json"
    corpo: object = _corpo_valido(k, rng)
    for _ in range(rng.choice([0, 1, 1, 2])):
        if isinstance(corpo, dict):
            corpo = _corromper(corpo, k, rng)
    cabecalho = rng.choice(["application/json", "application/json; charset=utf-8", "text/html", None])
    return k, json.dumps(corpo).encode(), cabecalho


def _numero_finito(valor: object) -> bool:
    if type(valor) is float:
        return math.isfinite(valor)
    return type(valor) is int and abs(valor) <= sys.float_info.max


def _vetores_esperados(corpo: bytes, k: int) -> list[list[float]] | None:
    """Oráculo, do corpo bruto e da definição do formato: os vetores na ordem dos índices, ou None fora do formato."""
    try:
        bruto = json.loads(corpo)
    except (ValueError, RecursionError):
        return None
    if not isinstance(bruto, dict) or not isinstance(bruto.get("data"), list) or len(bruto["data"]) != k:
        return None
    por_indice: dict[int, list[float]] = {}
    for dado in bruto["data"]:
        if not isinstance(dado, dict):
            return None
        indice, vetor = dado.get("index"), dado.get("embedding")
        if type(indice) is not int or not 0 <= indice < k or indice in por_indice:
            return None
        if not isinstance(vetor, list) or len(vetor) != DIM or not all(_numero_finito(v) for v in vetor):
            return None
        por_indice[indice] = vetor
    return [por_indice[i] for i in range(k)]


def _casos_da_definicao() -> list[tuple[int, bytes, str | None]]:
    """Cada caso da definição do formato, para 1 e 3 textos: o corpo fora do formato em cada nível e as variações
    que continuam válidas (ordem embaralhada, campos a mais, Content-Type de HTML ou ausente com corpo JSON)."""
    rng = random.Random(_SEMENTE)
    html = f"<html><body>502 Bad Gateway {_SEGREDO_NO_CORPO}</body></html>".encode()
    casos: list[tuple[int, bytes, str | None]] = []
    for k in (1, 3):
        valido = _corpo_valido(k, rng)
        bruto = json.dumps(valido).encode()
        casos += [
            (k, html, "text/html"),
            (k, b"OK", "text/plain"),
            (k, bruto[:-7], "application/json"),
            (k, b"", "application/json"),
            (k, b"[" * 100_000 + b"]" * 100_000, "application/json"),
        ]
        corpos: list[object] = [None, 7, "ok", [], [valido], {"error": {"message": _SEGREDO_NO_CORPO}}]

        def alterado(alterar: Any, valido: dict[str, Any] = valido) -> dict[str, Any]:
            corpo = copy.deepcopy(valido)
            alterar(corpo)
            return corpo

        corpos.append(alterado(lambda c: c.pop("data")))
        corpos += [alterado(lambda c, v=v: c.update(data=v)) for v in (None, "x", {"0": 1}, 3)]
        corpos.append(alterado(lambda c: c["data"].pop()))
        corpos.append(alterado(lambda c: c["data"].append(copy.deepcopy(c["data"][0]))))
        corpos += [alterado(lambda c, v=v: c["data"].__setitem__(0, v)) for v in (None, 1, "x", [0.1])]
        corpos.append(alterado(lambda c: c["data"][0].pop("index")))
        corpos += [alterado(lambda c, v=v: c["data"][0].update(index=v)) for v in ("0", True, 0.0, -1, k, None)]
        if k > 1:
            corpos.append(alterado(lambda c: c["data"][1].update(index=0)))
            corpos.append(alterado(lambda c: c["data"][k - 1].update(index=k)))
        corpos.append(alterado(lambda c: c["data"][0].pop("embedding")))
        corpos += [
            alterado(lambda c, v=v: c["data"][0].update(embedding=v))
            for v in (None, "0.5", {"x": 1}, [], [0.0] * (DIM - 1), [0.0] * (DIM + 1))
        ]
        corpos += [
            alterado(lambda c, v=v: c["data"][0]["embedding"].__setitem__(DIM // 2, v))
            for v in (None, "0.5", [0.1], {"x": 1}, math.nan, math.inf, -math.inf, 10**400)
        ]
        casos += [(k, json.dumps(corpo).encode(), "application/json") for corpo in corpos]
        embaralhado = alterado(lambda c: c["data"].reverse())
        a_mais = alterado(lambda c: (c.update(extra={"campo": "novo"}), c["data"][0].update(outro=1)))
        casos += [
            (k, json.dumps(embaralhado).encode(), "application/json"),
            (k, json.dumps(a_mais).encode(), "application/json; charset=utf-8"),
            (k, bruto, "text/html"),
            (k, bruto, None),
        ]
    return casos


class _ServidorProgramado:
    """Dublê da rede para o SDK real: responde HTTP 200 com o corpo e o Content-Type programados."""

    def __init__(self) -> None:
        self.corpo = b""
        self.tipo: str | None = None
        self.formatos_pedidos: list[object] = []

    def responder(self, request: httpx.Request) -> httpx.Response:
        self.formatos_pedidos.append(json.loads(request.content).get("encoding_format"))
        cabecalhos = {"content-type": self.tipo} if self.tipo else {}
        return httpx.Response(200, content=self.corpo, headers=cabecalhos)


@pytest.mark.asyncio
async def test_corpos_fora_do_formato_com_semente_fixa() -> None:
    rng = random.Random(_SEMENTE)
    casos = _casos_da_definicao() + [_caso(rng) for _ in range(200)]
    validos = sum(_vetores_esperados(corpo, k) is not None for k, corpo, _ in casos)
    assert 40 <= validos <= len(casos) - 100, "a amostra precisa ter corpos dentro e fora do formato"

    servidor = _ServidorProgramado()
    http = httpx.AsyncClient(transport=httpx.MockTransport(servidor.responder))
    cliente = AsyncOpenAI(api_key="sk-test-stub", base_url="http://openai.invalid/v1", max_retries=0, http_client=http)
    gerador = EmbeddingBatchGenerator(cliente, MODELO)
    divergentes: list[str] = []
    try:
        for numero, (k, corpo, tipo) in enumerate(casos):
            servidor.corpo, servidor.tipo = corpo, tipo
            esperado = _vetores_esperados(corpo, k)
            try:
                obtido: object = list((await gerador.generate([f"texto {i}" for i in range(k)])).vetores)
            except RespostaForaDoFormato:
                obtido = None
            except Exception as exc:  # qualquer outro erro sobe pela busca e vira 500
                obtido = type(exc).__name__
            if obtido != esperado:
                descricao = "fora do formato" if esperado is None else "válido"
                recebido = obtido if obtido is None or isinstance(obtido, str) else "outros vetores"
                divergentes.append(f"caso {numero} ({descricao}, {tipo}): {recebido}")
    finally:
        await http.aclose()

    assert not divergentes, f"{len(divergentes)} de {len(casos)} casos divergem: {divergentes[:8]}"


@pytest.mark.asyncio
async def test_resposta_fora_do_formato_nao_leva_o_corpo_na_mensagem() -> None:
    servidor = _ServidorProgramado()
    servidor.corpo = f"<html><body>{_SEGREDO_NO_CORPO}</body></html>".encode()
    servidor.tipo = "text/html"
    http = httpx.AsyncClient(transport=httpx.MockTransport(servidor.responder))
    cliente = AsyncOpenAI(api_key="sk-test-stub", base_url="http://openai.invalid/v1", max_retries=0, http_client=http)
    try:
        with pytest.raises(RespostaForaDoFormato) as erro:
            await EmbeddingBatchGenerator(cliente, MODELO).generate(["texto"])
    finally:
        await http.aclose()

    assert _SEGREDO_NO_CORPO not in str(erro.value)


# Formato real da OpenAI. Com o numpy instalado (o pgvector o traz), o SDK pede `encoding_format=base64` e decodifica
# cada vetor de float32 em little-endian. Definição: cada `embedding` é uma string base64 de exatamente 1.536 float32
# finitos. O oráculo decodifica com `base64` estrito e `struct`, sem numpy e sem o código sob teste. Os corpos ficam
# longe das entradas que o decodificador leniente do SDK aceita e o estrito recusa (caracteres fora do alfabeto).


def _base64_de(valores: list[float], formato: str = "f") -> str:
    return base64.b64encode(struct.pack(f"<{len(valores)}{formato}", *valores)).decode("ascii")


def _corpo_base64(embeddings: list[str], ordem: list[int] | None = None) -> dict[str, Any]:
    indices = ordem if ordem is not None else list(range(len(embeddings)))
    return {
        "object": "list",
        "model": MODELO,
        "data": [{"object": "embedding", "index": i, "embedding": embeddings[i]} for i in indices],
        "usage": {"prompt_tokens": len(embeddings), "total_tokens": len(embeddings)},
    }


def _vetor_base64_corrompido(acao: str, rng: random.Random) -> str:
    valores = [rng.uniform(-1, 1) for _ in range(DIM)]
    if acao == "um-a-menos":
        return _base64_de(valores[:-1])
    if acao == "um-a-mais":
        return _base64_de(valores + [0.5])
    if acao in ("nan", "inf", "-inf"):
        valores[rng.randrange(DIM)] = float(acao)
        return _base64_de(valores)
    bruto = struct.pack(f"<{DIM}f", *valores)
    if acao == "bytes-a-menos":
        return base64.b64encode(bruto[: -rng.randint(1, 3)]).decode("ascii")
    if acao == "bytes-a-mais":
        return base64.b64encode(bruto + bytes(rng.randint(1, 3))).decode("ascii")
    texto = base64.b64encode(bruto).decode("ascii")
    if acao == "string-cortada":
        return texto[: -rng.randint(1, 3)]
    if acao == "nao-ascii":
        posicao = rng.randrange(len(texto))
        return texto[:posicao] + "é" + texto[posicao + 1 :]
    assert acao == "vazio"
    return ""


_ACOES_BASE64 = [
    "um-a-menos", "um-a-mais", "nan", "inf", "-inf", "bytes-a-menos", "bytes-a-mais", "string-cortada", "nao-ascii",
    "vazio",
]  # fmt: skip


def _casos_base64_da_definicao() -> list[dict[str, Any]]:
    rng = random.Random(_SEMENTE + 1)
    casos = [
        _corpo_base64([_base64_de([rng.uniform(-1, 1) for _ in range(DIM)])]),
        _corpo_base64([_base64_de([rng.uniform(-1, 1) for _ in range(DIM)]) for _ in range(3)], ordem=[2, 0, 1]),
    ]
    for acao in _ACOES_BASE64:
        casos.append(_corpo_base64([_vetor_base64_corrompido(acao, rng)]))
        validos = [_base64_de([rng.uniform(-1, 1) for _ in range(DIM)]) for _ in range(2)]
        casos.append(_corpo_base64(validos + [_vetor_base64_corrompido(acao, rng)]))
    return casos


def _caso_base64(rng: random.Random) -> dict[str, Any]:
    k = rng.randint(1, 3)
    embeddings = [_base64_de([rng.uniform(-1, 1) for _ in range(DIM)]) for _ in range(k)]
    if rng.random() < 0.6:
        embeddings[rng.randrange(k)] = _vetor_base64_corrompido(rng.choice(_ACOES_BASE64), rng)
    ordem = list(range(k))
    rng.shuffle(ordem)
    return _corpo_base64(embeddings, ordem)


def _vetores_base64_esperados(corpo: dict[str, Any]) -> list[list[float]] | None:
    vetores: list[list[float]] = []
    for dado in sorted(corpo["data"], key=lambda d: d["index"]):
        try:
            bruto = base64.b64decode(dado["embedding"], validate=True)
        except ValueError:  # binascii.Error é subclasse; texto que não é ASCII levanta ValueError
            return None
        if len(bruto) != DIM * 4:
            return None
        valores = list(struct.unpack(f"<{DIM}f", bruto))
        if not all(math.isfinite(v) for v in valores):
            return None
        vetores.append(valores)
    return vetores


@pytest.mark.asyncio
async def test_vetores_em_base64_com_semente_fixa() -> None:
    pytest.importorskip("numpy", reason="sem o numpy, o SDK pede os vetores como floats e não há o caminho do base64")
    rng = random.Random(_SEMENTE)
    casos = _casos_base64_da_definicao() + [_caso_base64(rng) for _ in range(200)]
    validos = sum(_vetores_base64_esperados(corpo) is not None for corpo in casos)
    assert 40 <= validos <= len(casos) - 100, "a amostra precisa ter corpos dentro e fora do formato"

    servidor = _ServidorProgramado()
    http = httpx.AsyncClient(transport=httpx.MockTransport(servidor.responder))
    cliente = AsyncOpenAI(api_key="sk-test-stub", base_url="http://openai.invalid/v1", max_retries=0, http_client=http)
    gerador = EmbeddingBatchGenerator(cliente, MODELO)
    divergentes: list[str] = []
    try:
        for numero, corpo in enumerate(casos):
            servidor.corpo, servidor.tipo = json.dumps(corpo).encode(), "application/json"
            esperado = _vetores_base64_esperados(corpo)
            try:
                obtido: object = list(
                    (await gerador.generate([f"texto {i}" for i in range(len(corpo["data"]))])).vetores
                )
            except RespostaForaDoFormato:
                obtido = None
            except Exception as exc:  # qualquer outro erro sobe pela busca e vira 500
                obtido = type(exc).__name__
            if obtido != esperado:
                descricao = "fora do formato" if esperado is None else "válido"
                recebido = obtido if obtido is None or isinstance(obtido, str) else "outros vetores"
                divergentes.append(f"caso {numero} ({descricao}): {recebido}")
    finally:
        await http.aclose()

    assert set(servidor.formatos_pedidos) == {"base64"}, "o SDK precisa pedir os vetores em base64"
    assert not divergentes, f"{len(divergentes)} de {len(casos)} casos divergem: {divergentes[:8]}"
