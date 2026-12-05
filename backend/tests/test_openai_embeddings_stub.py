import json
import math
import time
from pathlib import Path

import httpx
import pytest

from tests.fakes.openai_embeddings_stub import vetor_para

URL = "/v1/embeddings"
URL_CONFIRMACAO = "/v1/chat/completions"
SIMILARES = Path(__file__).resolve().parent / "fakes" / "similares_confirmacao.json"
CORPO_CONFIRMACAO = {
    "model": "gpt-4.1-mini",
    "temperature": 0,
    "max_tokens": 3,
    "messages": [{"role": "system", "content": "sistema"}, {"role": "user", "content": "usuario"}],
}


def _post(stub, corpo: dict) -> httpx.Response:
    return httpx.post(f"http://127.0.0.1:{stub.port}{URL}", json=corpo, timeout=5.0)


def _confirmar(stub, corpo: dict | None = None, timeout: float = 5.0) -> httpx.Response:
    return httpx.post(
        f"http://127.0.0.1:{stub.port}{URL_CONFIRMACAO}", json=corpo or CORPO_CONFIRMACAO, timeout=timeout
    )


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
        {"n": 1, "endpoint": "embeddings", "model": "m", "input": ["texto solto"], "status": 200},
        {"n": 2, "endpoint": "embeddings", "model": "m", "input": ["a", "b"], "status": 200},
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

    assert stub.requests() == [{"n": 1, "endpoint": "embeddings", "model": "m", "input": ["a"], "status": "disconnect"}]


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


def _cosseno(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (
        math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    )


def test_similares_da_o_cosseno_exato(stub_factory) -> None:
    programados = json.loads(SIMILARES.read_text(encoding="utf-8"))
    stub = stub_factory(similares=SIMILARES)

    resposta = _post(stub, {"model": "m", "input": [p["texto"] for p in programados] + ["texto fora da lista"]})

    vetores = [d["embedding"] for d in resposta.json()["data"]]
    for programado, vetor in zip(programados, vetores, strict=False):
        # Oráculo: o vetor do alvo calculado aqui, pelo mesmo hash que o dublê usa para qualquer texto.
        assert abs(_cosseno(vetor, vetor_para(programado["alvo"])) - programado["cosseno"]) < 1e-9
        assert math.isclose(sum(x * x for x in vetor), 1.0, rel_tol=1e-9)
    assert vetores[-1] == vetor_para("texto fora da lista")


def test_confirmacao_responde_conteudo_configurado(stub_factory) -> None:
    padrao = stub_factory()
    talvez = stub_factory(confirm_answer="TALVEZ")

    corpo = _confirmar(padrao).json()

    assert corpo["object"] == "chat.completion"
    assert corpo["model"] == "gpt-4.1-mini"
    assert corpo["choices"][0]["message"] == {"role": "assistant", "content": "SIM"}
    assert corpo["choices"][0]["finish_reason"] == "stop"
    assert _confirmar(talvez).json()["choices"][0]["message"]["content"] == "TALVEZ"


def test_confirmacao_falha_com_status_e_codigo(stub_factory) -> None:
    stub = stub_factory(confirm_fail_status=429, confirm_fail_code="insufficient_quota")

    resposta = _confirmar(stub)

    assert resposta.status_code == 429
    assert resposta.json() == {
        "error": {"message": "simulated failure", "type": "insufficient_quota", "code": "insufficient_quota"}
    }
    assert [linha["status"] for linha in stub.confirmations()] == [429]


def test_confirmacao_com_espera(stub_factory) -> None:
    stub = stub_factory(confirm_delay=0.3)

    inicio = time.monotonic()
    resposta = _confirmar(stub)
    decorrido = time.monotonic() - inicio

    assert resposta.status_code == 200
    assert decorrido >= 0.3


def test_confirmacao_sem_espera_do_cliente_registra_timeout(stub_factory) -> None:
    stub = stub_factory(confirm_delay=0.5)

    with pytest.raises(httpx.TimeoutException):
        _confirmar(stub, timeout=0.1)

    prazo = time.monotonic() + 3.0
    while not stub.confirmations() and time.monotonic() < prazo:
        time.sleep(0.05)
    assert [linha["status"] for linha in stub.confirmations()] == ["timeout"]


def test_log_separa_endpoints(stub_factory) -> None:
    stub = stub_factory()

    _post(stub, {"model": "m", "input": ["a"]})
    _confirmar(stub)
    _post(stub, {"model": "m", "input": ["b"]})
    _confirmar(stub)

    assert [(linha["endpoint"], linha["n"]) for linha in stub.requests()] == [("embeddings", 1), ("embeddings", 2)]
    assert stub.confirmations() == [
        {"n": n, "endpoint": "chat/completions", **CORPO_CONFIRMACAO, "status": 200} for n in (1, 2)
    ]


def test_fail_from_call_nao_afeta_confirmacao(stub_factory) -> None:
    stub = stub_factory(fail_from_call=1, fail_status=500)

    assert _post(stub, {"model": "m", "input": ["a"]}).status_code == 500
    assert _confirmar(stub).status_code == 200


def test_confirmacao_sem_messages_devolve_400(stub_factory) -> None:
    stub = stub_factory()

    resposta = _confirmar(stub, {"model": "gpt-4.1-mini"})

    assert resposta.status_code == 400
    assert resposta.json()["error"]["code"] == "invalid_request"
