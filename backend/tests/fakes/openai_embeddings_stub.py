"""Dublê local da API de embeddings da OpenAI (`POST /v1/embeddings`), só com a biblioteca padrão.

Uso como processo:  python -m tests.fakes.openai_embeddings_stub --port 8765 --log requisicoes.jsonl [opções]
O backend chega até ele com `OPENAI_BASE_URL=http://127.0.0.1:8765/v1` (variável que o SDK da OpenAI já lê).

Os vetores têm 1.536 dimensões, norma 1 e vêm do SHA-256 do texto: textos iguais dão vetores iguais e textos
diferentes ficam quase ortogonais. Não há semântica nenhuma: serve para exercitar lotes, gravação e fallback.
Cada requisição a `/v1/embeddings` vira uma linha JSONL no arquivo de log.
"""

import argparse
import hashlib
import json
import random
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

DIMENSOES = 1536


def vetor_para(texto: str) -> list[float]:
    rng = random.Random(hashlib.sha256(texto.encode("utf-8")).digest())
    valores = [rng.gauss(0.0, 1.0) for _ in range(DIMENSOES)]
    norma = sum(v * v for v in valores) ** 0.5
    return [v / norma for v in valores]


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

    def requests(self) -> list[dict[str, Any]]:
        texto = self.log_path.read_text(encoding="utf-8")
        return [json.loads(linha) for linha in texto.splitlines() if linha.strip()]

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class _State:
    def __init__(
        self,
        log_path: Path,
        fail_from_call: int,
        fail_status: int,
        fail_code: str,
        fail_disconnect: bool,
    ) -> None:
        self.log_path = log_path
        self.fail_from_call = fail_from_call
        self.fail_status = fail_status
        self.fail_code = fail_code
        self.fail_disconnect = fail_disconnect
        self.lock = threading.Lock()
        self.count = 0

    def next_call(self) -> int:
        with self.lock:
            self.count += 1
            return self.count

    def log(self, n: int, model: Any, entrada: list[Any], status: int | str) -> None:
        linha = json.dumps({"n": n, "model": model, "input": entrada, "status": status}, ensure_ascii=False)
        with self.lock, self.log_path.open("a", encoding="utf-8") as f:
            f.write(linha + "\n")


def _make_handler(state: _State) -> type[BaseHTTPRequestHandler]:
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

        def do_POST(self) -> None:
            tamanho = int(self.headers.get("Content-Length") or 0)
            bruto = self.rfile.read(tamanho) if tamanho else b""
            if self.path.split("?")[0] != "/v1/embeddings":
                self._erro(404, "not_found", f"caminho desconhecido: {self.path}")
                return
            try:
                corpo = json.loads(bruto or b"{}")
            except json.JSONDecodeError:
                corpo = {}
            entrada = corpo.get("input") if isinstance(corpo, dict) else None
            if isinstance(entrada, str):
                entrada = [entrada] if entrada else []
            if not isinstance(entrada, list) or not entrada:
                self._erro(400, "invalid_request", "input ausente ou vazio")
                return

            modelo = corpo.get("model")
            n = state.next_call()
            if state.fail_from_call and n >= state.fail_from_call:
                if state.fail_disconnect:
                    state.log(n, modelo, entrada, "disconnect")
                    self.close_connection = True
                    return
                state.log(n, modelo, entrada, state.fail_status)
                self._send_json(
                    state.fail_status,
                    {"error": {"message": "simulated failure", "type": "insufficient_quota", "code": state.fail_code}},
                )
                return

            state.log(n, modelo, entrada, 200)
            data = [{"object": "embedding", "index": i, "embedding": vetor_para(str(t))} for i, t in enumerate(entrada)]
            usage = {"prompt_tokens": len(entrada), "total_tokens": len(entrada)}
            self._send_json(200, {"object": "list", "data": data, "model": modelo, "usage": usage})

    return Handler


def start_stub(
    log_path: Path | str,
    port: int = 0,
    host: str = "127.0.0.1",
    fail_from_call: int = 0,
    fail_status: int = 500,
    fail_code: str = "",
    fail_disconnect: bool = False,
) -> StubServer:
    """Sobe o dublê numa thread (porta 0 = efêmera) com o log esvaziado."""
    caminho = Path(log_path)
    caminho.write_text("", encoding="utf-8")
    state = _State(caminho, fail_from_call, fail_status, fail_code, fail_disconnect)
    httpd = ThreadingHTTPServer((host, port), _make_handler(state))
    httpd.daemon_threads = True
    thread = threading.Thread(target=lambda: httpd.serve_forever(poll_interval=0.05), daemon=True)
    thread.start()
    return StubServer(httpd=httpd, thread=thread, log_path=caminho)


def main() -> None:
    parser = argparse.ArgumentParser(description="Dublê local da API de embeddings da OpenAI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--log", required=True, help="arquivo JSONL, esvaziado na inicialização")
    parser.add_argument("--fail-from-call", type=int, default=0, help="a N-ésima requisição e as seguintes falham")
    parser.add_argument("--fail-status", type=int, default=500)
    parser.add_argument("--fail-code", default="")
    parser.add_argument("--fail-disconnect", action="store_true", help="as que falham têm a conexão fechada")
    args = parser.parse_args()

    stub = start_stub(
        log_path=args.log,
        port=args.port,
        host=args.host,
        fail_from_call=args.fail_from_call,
        fail_status=args.fail_status,
        fail_code=args.fail_code,
        fail_disconnect=args.fail_disconnect,
    )
    print(f"dublê ouvindo em http://{args.host}:{stub.port}/v1 (log: {args.log})", flush=True)
    try:
        stub.thread.join()
    except KeyboardInterrupt:
        stub.stop()


if __name__ == "__main__":
    main()
