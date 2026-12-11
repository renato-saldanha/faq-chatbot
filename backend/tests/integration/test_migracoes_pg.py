"""As tabelas da F03 têm o mesmo schema na migration 0004 e nos modelos (achado 2 da revisão da PR #43).

Com divergência, a próxima `alembic revision --autogenerate` (F04 e F06 mexem nessas tabelas) proporia `ALTER`s que
ninguém pediu. O `alembic check` compara o banco depois de `upgrade head` (feito pelo conftest) com os modelos.

O teste olha só as tabelas da F03: `faq_item` e `interacao` já divergiam antes dela (colunas de data anuláveis na
migration 0001 e obrigatórias nos modelos, e dois índices que os modelos não declaram), o que fica registrado à parte.
"""

import os
import subprocess
import sys
from pathlib import Path

RAIZ_DO_BACKEND = Path(__file__).resolve().parents[2]
TABELAS_DA_F03 = ("ciclo_sessao", "sessao_chat", "bloqueio_ip", "mensagem_ip")


def test_alembic_check_nao_acha_divergencia_nas_tabelas_da_f03(url_banco_de_teste: str) -> None:
    ambiente = {nome: valor for nome, valor in os.environ.items() if nome not in ("DEMO_MODE", "IP_HASH_SECRET")}
    ambiente["DATABASE_URL"] = url_banco_de_teste
    ambiente["PYTHONUTF8"] = "1"

    resultado = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=RAIZ_DO_BACKEND,
        env=ambiente,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )

    saida = resultado.stdout + resultado.stderr
    if resultado.returncode != 0:
        # o alembic escreve cada operação proposta com o nome da tabela entre aspas simples
        assert "New upgrade operations detected" in saida, saida
        divergentes = [tabela for tabela in TABELAS_DA_F03 if f"'{tabela}'" in saida]
        assert divergentes == [], saida
