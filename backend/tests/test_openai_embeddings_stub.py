import json
import math

import httpx
import pytest

URL = "/v1/embeddings"


def _post(stub, corpo: dict) -> httpx.Response:
    return httpx.post(f"http://127.0.0.1:{stub.port}{URL}", json=corpo, timeout=5.0)


def test_responde_vetor_deterministico_1536(stub_factory) -> None:
    stub = stub_factory()

    r1 = _post(stub, {"model": "m", "input": ["qual o prazo de entrega", "outro texto"]})
    r2 = _post(stub, {"model": "m", "input": "qual o prazo de entrega"})

    assert r1.status_code == 200
    corpo = r1.json()
    assert corpo["object"] == "list"
    assert corpo["model"] == "m"
    assert [d["index"] for d in corpo["data"]] == [0, 1]
    vetores = [d["embedding"] for d in corpo["data"]]
    assert all(len(v) == 1536 for v in vetores)
    assert math.isclose(sum(x * x for x in vetores[0]), 1.0, rel_tol=1e-9)
    assert vetores[0] != vetores[1]
    assert r2.json()["data"][0]["embedding"] == vetores[0]


def test_log_registra_input_como_lista(stub_factory) -> None:
    stub = stub_factory()

    _post(stub, {"model": "m", "input": "texto solto"})
    _post(stub, {"model": "m", "input": ["a", "b"]})

    linhas = [json.loads(linha) for linha in stub.log_path.read_text(encoding="utf-8").splitlines()]
    assert linhas == [
        {"n": 1, "model": "m", "input": ["texto solto"], "status": 200},
        {"n": 2, "model": "m", "input": ["a", "b"], "status": 200},
    ]
    assert stub.requests() == linhas


def test_log_e_esvaziado_na_inicializacao(stub_factory, tmp_path) -> None:
    caminho = tmp_path / "antigo.jsonl"
    caminho.write_text('{"n": 1}\n', encoding="utf-8")
    from tests.fakes.openai_embeddings_stub import start_stub

    stub = start_stub(log_path=caminho)
    try:
        assert stub.requests() == []
    finally:
        stub.stop()


def test_fail_from_call_com_status_e_codigo(stub_factory) -> None:
    stub = stub_factory(fail_from_call=2, fail_status=429, fail_code="api_key_spend_limit_exceeded")

    primeira = _post(stub, {"model": "m", "input": ["a"]})
    segunda = _post(stub, {"model": "m", "input": ["b"]})
    terceira = _post(stub, {"model": "m", "input": ["c"]})

    assert primeira.status_code == 200
    assert segunda.status_code == 429
    assert terceira.status_code == 429
    assert segunda.json() == {
        "error": {"message": "simulated failure", "type": "insufficient_quota", "code": "api_key_spend_limit_exceeded"}
    }
    assert [r["status"] for r in stub.requests()] == [200, 429, 429]


def test_fail_disconnect_fecha_conexao(stub_factory) -> None:
    stub = stub_factory(fail_from_call=1, fail_disconnect=True)

    with pytest.raises(httpx.TransportError):
        _post(stub, {"model": "m", "input": ["a"]})

    assert stub.requests() == [{"n": 1, "model": "m", "input": ["a"], "status": "disconnect"}]


def test_caminho_desconhecido_devolve_404(stub_factory) -> None:
    stub = stub_factory()

    resposta = httpx.post(f"http://127.0.0.1:{stub.port}/v1/outra-coisa", json={}, timeout=5.0)

    assert resposta.status_code == 404
    assert resposta.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("corpo", [{"model": "m"}, {"model": "m", "input": []}, {"model": "m", "input": ""}])
def test_corpo_sem_input_devolve_400(stub_factory, corpo) -> None:
    stub = stub_factory()

    resposta = _post(stub, corpo)

    assert resposta.status_code == 400
    assert resposta.json()["error"]["code"] == "invalid_request"
