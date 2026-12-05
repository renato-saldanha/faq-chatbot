"""Dublê local da API da OpenAI (`POST /v1/embeddings` e `POST /v1/chat/completions`), só com a biblioteca padrão.

Uso como processo:  python -m tests.fakes.openai_embeddings_stub --port 8765 --log requisicoes.jsonl [opções]
O backend chega até ele com `OPENAI_BASE_URL=http://127.0.0.1:8765/v1` (variável que o SDK da OpenAI já lê), o que
vale para os embeddings e para a confirmação.

Os vetores têm 1.536 dimensões, norma 1 e vêm do SHA-256 do texto: textos iguais dão vetores iguais e textos
diferentes ficam quase ortogonais. Não há semântica nenhuma: serve para exercitar lotes, gravação e fallback. Com
`--similares`, um texto listado recebe um vetor com o cosseno exato dado em relação ao vetor de um alvo, para pôr uma
pergunta na faixa de score que o teste quer. A confirmação devolve o conteúdo de `--confirm-answer`, ou falha, ou
espera. Cada requisição vira uma linha JSONL no arquivo de log, com o `endpoint` e um `n` contado por endpoint.
"""

import argparse
import hashlib
import json
import math
import random
import select
import socket
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

DIMENSOES = 1536
ENDPOINT_EMBEDDINGS = "embeddings"
ENDPOINT_CONFIRMACAO = "chat/completions"


def vetor_para(texto: str) -> list[float]:
    rng = random.Random(hashlib.sha256(texto.encode("utf-8")).digest())
    valores = [rng.gauss(0.0, 1.0) for _ in range(DIMENSOES)]
    norma = sum(v * v for v in valores) ** 0.5
    return [v / norma for v in valores]


def vetor_com_cosseno(texto: str, alvo: str, cosseno: float) -> list[float]:
    """Vetor de norma 1 cujo cosseno com `vetor_para(alvo)` é exatamente `cosseno` (spec da F01, D26).

    É `c·u + √(1−c²)·w`, com `u` o vetor do alvo e `w` o vetor do próprio texto tornado ortogonal a `u` e
    normalizado: o texto continua determinístico e quase ortogonal aos demais.
    """
    u = vetor_para(alvo)
    h = vetor_para(texto)
    projecao = sum(a * b for a, b in zip(h, u, strict=True))
    w = [a - projecao * b for a, b in zip(h, u, strict=True)]
    norma_w = math.sqrt(sum(a * a for a in w))
    w = [a / norma_w for a in w]
    seno = math.sqrt(1.0 - cosseno * cosseno)
    return [cosseno * a + seno * b for a, b in zip(u, w, strict=True)]


def carregar_similares(caminho: Path | str | None) -> dict[str, tuple[str, float]]:
    if caminho is None:
        return {}
    programados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    return {str(p["texto"]): (str(p["alvo"]), float(p["cosseno"])) for p in programados}


@dataclass
class StubServer:
    """Dublê em execução numa thread."""

    httpd: ThreadingHTTPServer
    thread: threading.Thread
    log_path: Path

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def _linhas(self) -> list[dict[str, Any]]:
        texto = self.log_path.read_text(encoding="utf-8")
        return [json.loads(linha) for linha in texto.splitlines() if linha.strip()]

    def requests(self) -> list[dict[str, Any]]:
        """As linhas das requisições de embeddings, na ordem em que chegaram."""
        return [linha for linha in self._linhas() if linha.get("endpoint") == ENDPOINT_EMBEDDINGS]

    def confirmations(self) -> list[dict[str, Any]]:
        """As linhas das requisições de confirmação (`/v1/chat/completions`)."""
        return [linha for linha in self._linhas() if linha.get("endpoint") == ENDPOINT_CONFIRMACAO]

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


@dataclass
class _Opcoes:
    fail_from_call: int = 0
    fail_status: int = 500
    fail_code: str = ""
    fail_disconnect: bool = False
    similares: dict[str, tuple[str, float]] | None = None
    confirm_answer: str = "SIM"
    confirm_fail_status: int = 0
    confirm_fail_code: str = ""
    confirm_delay: float = 0.0


class _State:
    def __init__(self, log_path: Path, opcoes: _Opcoes) -> None:
        self.log_path = log_path
        self.opcoes = opcoes
        self.similares = opcoes.similares or {}
        self.lock = threading.Lock()
        self.contagem: dict[str, int] = {}

    def next_call(self, endpoint: str) -> int:
        with self.lock:
            self.contagem[endpoint] = self.contagem.get(endpoint, 0) + 1
            return self.contagem[endpoint]

    def log(self, campos: dict[str, Any]) -> None:
        linha = json.dumps(campos, ensure_ascii=False)
        with self.lock, self.log_path.open("a", encoding="utf-8") as f:
            f.write(linha + "\n")

    def vetor(self, texto: str) -> list[float]:
        if texto in self.similares:
            alvo, cosseno = self.similares[texto]
            return vetor_com_cosseno(texto, alvo, cosseno)
        return vetor_para(texto)


_ERRO_SIMULADO = {"message": "simulated failure", "type": "insufficient_quota"}


def _make_handler(state: _State) -> type[BaseHTTPRequestHandler]:
    opcoes = state.opcoes

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # silencia o log padrão do http.server
            return

        def _send_json(self, status: int, corpo: dict[str, Any]) -> None:
            dados = json.dumps(corpo).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def _erro(self, status: int, code: str, mensagem: str, tipo: str = "invalid_request_error") -> None:
            self._send_json(status, {"error": {"message": mensagem, "type": tipo, "code": code}})

        def _cliente_desistiu(self) -> bool:
            # O cliente que estourou o próprio timeout fecha a conexão: o socket fica legível sem dados (ou com RST).
            try:
                legivel, _, _ = select.select([self.connection], [], [], 0)
                return bool(legivel) and self.connection.recv(1, socket.MSG_PEEK) == b""
            except OSError:
                return True

        def do_POST(self) -> None:
            tamanho = int(self.headers.get("Content-Length") or 0)
            bruto = self.rfile.read(tamanho) if tamanho else b""
            caminho = self.path.split("?")[0]
            if caminho not in ("/v1/embeddings", "/v1/chat/completions"):
                self._erro(404, "not_found", f"caminho desconhecido: {self.path}")
                return
            try:
                corpo = json.loads(bruto or b"{}")
            except json.JSONDecodeError:
                corpo = {}
            if not isinstance(corpo, dict):
                corpo = {}
            if caminho == "/v1/embeddings":
                self._embeddings(corpo)
            else:
                self._confirmacao(corpo)

        def _embeddings(self, corpo: dict[str, Any]) -> None:
            entrada = corpo.get("input")
            if isinstance(entrada, str):
                entrada = [entrada] if entrada else []
            if not isinstance(entrada, list) or not entrada:
                self._erro(400, "invalid_request", "input ausente ou vazio")
                return

            modelo = corpo.get("model")
            n = state.next_call(ENDPOINT_EMBEDDINGS)
            linha = {"n": n, "endpoint": ENDPOINT_EMBEDDINGS, "model": modelo, "input": entrada}
            if opcoes.fail_from_call and n >= opcoes.fail_from_call:
                if opcoes.fail_disconnect:
                    state.log({**linha, "status": "disconnect"})
                    self.close_connection = True
                    return
                state.log({**linha, "status": opcoes.fail_status})
                self._send_json(opcoes.fail_status, {"error": {**_ERRO_SIMULADO, "code": opcoes.fail_code}})
                return

            state.log({**linha, "status": 200})
            data = [
                {"object": "embedding", "index": i, "embedding": state.vetor(str(t))} for i, t in enumerate(entrada)
            ]
            usage = {"prompt_tokens": len(entrada), "total_tokens": len(entrada)}
            self._send_json(200, {"object": "list", "data": data, "model": modelo, "usage": usage})

        def _confirmacao(self, corpo: dict[str, Any]) -> None:
            mensagens = corpo.get("messages")
            if not isinstance(mensagens, list) or not mensagens:
                self._erro(400, "invalid_request", "messages ausente ou vazio")
                return

            modelo = corpo.get("model")
            n = state.next_call(ENDPOINT_CONFIRMACAO)
            linha = {
                "n": n,
                "endpoint": ENDPOINT_CONFIRMACAO,
                "model": modelo,
                "temperature": corpo.get("temperature"),
                "max_tokens": corpo.get("max_tokens"),
                "messages": mensagens,
            }
            if opcoes.confirm_delay > 0:
                time.sleep(opcoes.confirm_delay)
                if self._cliente_desistiu():
                    state.log({**linha, "status": "timeout"})
                    self.close_connection = True
                    return
            if opcoes.confirm_fail_status:
                state.log({**linha, "status": opcoes.confirm_fail_status})
                self._send_json(
                    opcoes.confirm_fail_status, {"error": {**_ERRO_SIMULADO, "code": opcoes.confirm_fail_code}}
                )
                return

            state.log({**linha, "status": 200})
            escolha = {
                "index": 0,
                "message": {"role": "assistant", "content": opcoes.confirm_answer},
                "finish_reason": "stop",
            }
            usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
            self._send_json(
                200,
                {
                    "id": "chatcmpl-stub",
                    "object": "chat.completion",
                    "created": 0,
                    "model": modelo,
                    "choices": [escolha],
                    "usage": usage,
                },
            )

    return Handler


def start_stub(
    log_path: Path | str,
    port: int = 0,
    host: str = "127.0.0.1",
    fail_from_call: int = 0,
    fail_status: int = 500,
    fail_code: str = "",
    fail_disconnect: bool = False,
    similares: Path | str | None = None,
    confirm_answer: str = "SIM",
    confirm_fail_status: int = 0,
    confirm_fail_code: str = "",
    confirm_delay: float = 0.0,
) -> StubServer:
    """Sobe o dublê numa thread (porta 0 = efêmera) com o log esvaziado.

    As opções `fail_*` valem só para os embeddings; as `confirm_*`, só para a confirmação.
    """
    caminho = Path(log_path)
    caminho.write_text("", encoding="utf-8")
    opcoes = _Opcoes(
        fail_from_call=fail_from_call,
        fail_status=fail_status,
        fail_code=fail_code,
        fail_disconnect=fail_disconnect,
        similares=carregar_similares(similares),
        confirm_answer=confirm_answer,
        confirm_fail_status=confirm_fail_status,
        confirm_fail_code=confirm_fail_code,
        confirm_delay=confirm_delay,
    )
    httpd = ThreadingHTTPServer((host, port), _make_handler(_State(caminho, opcoes)))
    httpd.daemon_threads = True
    thread = threading.Thread(target=lambda: httpd.serve_forever(poll_interval=0.05), daemon=True)
    thread.start()
    return StubServer(httpd=httpd, thread=thread, log_path=caminho)


def main() -> None:
    parser = argparse.ArgumentParser(description="Dublê local da API da OpenAI (embeddings e confirmação).")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--log", required=True, help="arquivo JSONL, esvaziado na inicialização")
    parser.add_argument(
        "--fail-from-call", type=int, default=0, help="a N-ésima requisição de embeddings e as seguintes falham"
    )
    parser.add_argument("--fail-status", type=int, default=500)
    parser.add_argument("--fail-code", default="")
    parser.add_argument("--fail-disconnect", action="store_true", help="as que falham têm a conexão fechada")
    parser.add_argument("--similares", default=None, help="JSON com {texto, alvo, cosseno} para vetores programados")
    parser.add_argument("--confirm-answer", default="SIM", help="conteúdo devolvido por /v1/chat/completions")
    parser.add_argument("--confirm-fail-status", type=int, default=0, help="toda confirmação falha com esse status")
    parser.add_argument("--confirm-fail-code", default="")
    parser.add_argument("--confirm-delay", type=float, default=0.0, help="segundos de espera antes de confirmar")
    args = parser.parse_args()

    stub = start_stub(
        log_path=args.log,
        port=args.port,
        host=args.host,
        fail_from_call=args.fail_from_call,
        fail_status=args.fail_status,
        fail_code=args.fail_code,
        fail_disconnect=args.fail_disconnect,
        similares=args.similares,
        confirm_answer=args.confirm_answer,
        confirm_fail_status=args.confirm_fail_status,
        confirm_fail_code=args.confirm_fail_code,
        confirm_delay=args.confirm_delay,
    )
    print(f"dublê ouvindo em http://{args.host}:{stub.port}/v1 (log: {args.log})", flush=True)
    try:
        stub.thread.join()
    except KeyboardInterrupt:
        stub.stop()


if __name__ == "__main__":
    main()
