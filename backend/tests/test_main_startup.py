"""A subida do backend com DEMO_MODE=1 (CLI-STARTUP-01 e CLI-STARTUP-02): processo de verdade, não importação."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ_DO_BACKEND = Path(__file__).resolve().parent.parent
MENSAGEM = "IP_HASH_SECRET é obrigatório com DEMO_MODE=1"
JWT = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"


def _subir(**variaveis: str | None) -> subprocess.CompletedProcess[str]:
    ambiente = {k: v for k, v in os.environ.items() if k not in ("DEMO_MODE", "IP_HASH_SECRET", "JWT_SECRET_KEY")}
    ambiente.update(
        {
            "JWT_SECRET_KEY": JWT,
            "DATABASE_URL": "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/faq_chatbot",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )
    for nome, valor in variaveis.items():
        if valor is None:
            ambiente.pop(nome, None)
        else:
            ambiente[nome] = valor
    return subprocess.run(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", "0"],
        cwd=RAIZ_DO_BACKEND,
        env=ambiente,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        stdin=subprocess.DEVNULL,
    )


@pytest.mark.parametrize(
    "segredo",
    ["", None, "   ", "\t\n"],
    ids=["vazio", "ausente", "so-espacos", "so-espacos-e-quebras"],
)
def test_uvicorn_nao_sobe_sem_ip_hash_secret(segredo: str | None) -> None:
    processo = _subir(DEMO_MODE="1", IP_HASH_SECRET=segredo)

    saida = processo.stdout + processo.stderr
    assert processo.returncode != 0
    assert MENSAGEM in saida
    assert "Uvicorn running" not in saida


def test_mensagem_de_falha_nao_traz_o_jwt_secret() -> None:
    # Regra 22: a falha vai para o log da plataforma, e o segredo do JWT não pode ir junto
    processo = _subir(DEMO_MODE="1", IP_HASH_SECRET="")

    assert JWT not in processo.stdout + processo.stderr
