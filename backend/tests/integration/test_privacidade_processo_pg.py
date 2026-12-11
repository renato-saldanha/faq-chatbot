"""E2E-PRIVACY-01: o backend como processo de servidor (`uvicorn app.main:app`), com o log de acesso ligado.

Depois de um fluxo completo, nem o banco nem a saída do processo (stdout e stderr) contêm o IP em texto puro (Regra 4).
Há um controle negativo: sem `DEMO_MODE=1`, o log de acesso do uvicorn mostra o IP, então a ausência no teste principal
vem do filtro e não de o uvicorn nunca escrever o endereço.
"""

import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

RAIZ_DO_BACKEND = Path(__file__).resolve().parents[2]
IP = "203.0.113.7"
HASH_ESPERADO = "b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805"
JWT = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"
PERGUNTAS = [
    "Como recupero minha senha?",
    "Quais formas de pagamento são aceitas?",
    "Como falo com um atendente humano?",
    "Qual o prazo de entrega?",
    "Como cancelo minha conta?",
    "Como rastreio meu pedido?",
    "Posso parcelar minha compra?",
    "Como reporto um bug?",
    "Qual o horário de atendimento?",
    "Existe suporte por telefone?",
    "Como solicito reembolso?",
]


def _porta_livre() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def _servidor(url_banco: str, tmp_path: Path, modo_demo: bool) -> Iterator[tuple[str, Path]]:
    import os

    ambiente = {k: v for k, v in os.environ.items() if k not in ("DEMO_MODE", "IP_HASH_SECRET")}
    ambiente.update(
        {
            "DATABASE_URL": url_banco,
            "JWT_SECRET_KEY": JWT,
            "SIMILARITY_BACKEND": "fuzzy",
            "PYTHONUTF8": "1",
            "PYTHONUNBUFFERED": "1",
        }
    )
    if modo_demo:
        ambiente.update({"DEMO_MODE": "1", "IP_HASH_SECRET": "f03-segredo-de-teste"})
    porta = _porta_livre()
    saida = tmp_path / "saida.log"
    with saida.open("wb") as arquivo:
        processo = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(porta)],
            cwd=RAIZ_DO_BACKEND,
            env=ambiente,
            stdout=arquivo,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        base = f"http://127.0.0.1:{porta}"
        try:
            for _ in range(100):
                try:
                    if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                        break
                except httpx.TransportError:
                    time.sleep(0.2)
            else:
                pytest.fail("o backend não subiu a tempo:\n" + saida.read_text(encoding="utf-8", errors="replace"))
            yield base, saida
        finally:
            processo.terminate()
            processo.wait(timeout=20)


def _log(saida: Path) -> str:
    return saida.read_text(encoding="utf-8", errors="replace")


def test_nem_o_banco_nem_o_log_do_servidor_guardam_o_ip(
    url_banco_de_teste: str, engine_de_teste, tmp_path: Path
) -> None:
    import asyncio

    cabecalhos = {"X-Forwarded-For": IP}
    with _servidor(url_banco_de_teste, tmp_path, modo_demo=True) as (base, saida):
        with httpx.Client(base_url=base, headers=cabecalhos, timeout=30) as client:
            s1 = client.post("/api/chat/session")
            assert s1.status_code == 201
            codigos = [
                client.post("/api/chat/ask", json={"pergunta": p, "sessao_id": s1.json()["sessao_id"]}).status_code
                for p in PERGUNTAS
            ]
            assert codigos == [200] * 3 + [429] * 8
            assert client.post("/api/chat/session").status_code == 201
            ultima = client.post("/api/chat/session")
            assert ultima.status_code == 403
        log = _log(saida)

    async def varrer() -> tuple[list[str], set[str]]:
        engine = create_async_engine(url_banco_de_teste, poolclass=NullPool)
        async with engine.connect() as conexao:
            tabelas = [
                r[0] for r in (await conexao.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")))
            ]
            achados = []
            for tabela in tabelas:
                for (linha,) in await conexao.execute(text(f'SELECT t::text FROM "{tabela}" t')):
                    if IP in linha:
                        achados.append(tabela)
            hashes: set[str] = set()
            for tabela in ("sessao_chat", "ciclo_sessao", "bloqueio_ip", "mensagem_ip"):
                hashes |= {r[0] for r in await conexao.execute(text(f"SELECT DISTINCT ip_hash FROM {tabela}"))}
        await engine.dispose()
        return achados, hashes

    achados, hashes = asyncio.run(varrer())
    assert achados == []
    assert hashes == {HASH_ESPERADO}
    assert IP not in log
    assert "POST /api/chat/session" in log  # o log de acesso estava ligado: a ausência do IP vem do filtro


def test_controle_sem_o_modo_demo_o_log_de_acesso_do_uvicorn_mostra_o_ip(
    url_banco_de_teste: str, engine_de_teste, tmp_path: Path
) -> None:
    with _servidor(url_banco_de_teste, tmp_path, modo_demo=False) as (base, saida):
        httpx.get(f"{base}/health", headers={"X-Forwarded-For": IP}, timeout=10)
        time.sleep(0.5)
        log = _log(saida)

    assert IP in log
