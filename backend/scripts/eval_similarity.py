"""Roda um gabarito de similaridade (docs/PRD.md §5) contra o SimilarityService ativo.

Mede acurácia por categoria de caso (caso_facil, parafrase, typo, sem_match) usando
o mesmo mecanismo do chat real (find_best_match do backend selecionado via
SIMILARITY_BACKEND) — não reimplementa a lógica de match, só chama a fronteira
pública do service.

Uso (de backend/):
    python -m scripts.eval_similarity [--dataset <caminho>]

Sem --dataset, usa o gabarito atual (scripts/similarity_eval_dataset.json). Além da acurácia, o resumo traz
"Item errado": respostas com um item diferente do esperado (em sem_match, qualquer resposta conta).
Código de saída: 0 quando a rodada termina; 2 quando o arquivo do dataset não existe.
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from sqlalchemy import select

from app.api.chat import get_similarity_service
from app.db import async_session_maker
from app.models import FaqItem
from app.repositories.faq_repository import FaqRepository

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATASET_PATH = Path(__file__).parent / "similarity_eval_dataset.json"
LARGURA_RESUMO = 48


def resolve_dataset_path(dado: str) -> Path | None:
    """O caminho vale como foi dado; se não existir e começar com `backend/`, resolve a partir da raiz do backend."""
    caminho = Path(dado)
    if caminho.is_file():
        return caminho
    normalizado = dado.replace("\\", "/")
    if normalizado.startswith("backend/"):
        alternativo = BACKEND_DIR / normalizado[len("backend/") :]
        if alternativo.is_file():
            return alternativo
    return None


async def resolve_expected_id(session, pergunta_esperada: str | None) -> int | None:
    if pergunta_esperada is None:
        return None
    result = await session.execute(select(FaqItem.id).where(FaqItem.pergunta == pergunta_esperada))
    row = result.scalar_one_or_none()
    return row


async def run(dataset: Path | None = None) -> int:
    caminho = dataset if dataset is not None else DATASET_PATH
    with open(caminho, encoding="utf-8") as f:
        casos = json.load(f)

    service = get_similarity_service()
    resultados = []

    async with async_session_maker() as session:
        faq_repository = FaqRepository(session)
        for caso in casos:
            expected_id = await resolve_expected_id(session, caso["faq_pergunta_esperada"])

            start = time.perf_counter()
            match = await service.find_best_match(caso["pergunta"], faq_repository)
            elapsed_ms = (time.perf_counter() - start) * 1000

            got_id = match.faq_item_id if match else None
            acertou = got_id == expected_id
            item_errado = got_id is not None and got_id != expected_id

            resultados.append(
                {
                    "tipo": caso["tipo"],
                    "pergunta": caso["pergunta"],
                    "esperado": caso["faq_pergunta_esperada"],
                    "obtido": match.resposta[:50] if match else None,
                    "score": round(match.score, 3) if match else None,
                    "acertou": acertou,
                    "item_errado": item_errado,
                    "latencia_ms": round(elapsed_ms, 2),
                }
            )

    print(f"Dataset: {caminho.name} ({len(casos)} casos)")
    print(f"{'Tipo':<12} {'Acerto':<7} {'Score':<7} {'Latência':<10} Pergunta")
    print("-" * 90)
    for r in resultados:
        marca = "OK" if r["acertou"] else "FALHOU"
        score = f"{r['score']:.2f}" if r["score"] is not None else "-"
        print(f"{r['tipo']:<12} {marca:<7} {score:<7} {r['latencia_ms']:>7.2f}ms  {r['pergunta'][:45]}")

    print()
    por_tipo: dict[str, list[dict]] = {}
    for r in resultados:
        por_tipo.setdefault(r["tipo"], []).append(r)

    total_acertos = sum(r["acertou"] for r in resultados)
    total_errados = sum(r["item_errado"] for r in resultados)
    total_latencia = sum(r["latencia_ms"] for r in resultados)

    print(f"{'Categoria':<15} {'Acurácia':<12} {'Casos':<8}Item errado")
    print("-" * LARGURA_RESUMO)
    for tipo, linhas in por_tipo.items():
        acertos = sum(r["acertou"] for r in linhas)
        errados = sum(r["item_errado"] for r in linhas)
        acc = acertos / len(linhas) * 100
        print(f"{tipo:<15} {acc:>6.1f}%      {f'{acertos}/{len(linhas)}':<8}{errados}/{len(linhas)}")

    print("-" * LARGURA_RESUMO)
    total = len(resultados)
    acc_total = total_acertos / total * 100
    print(f"{'TOTAL':<15} {acc_total:>6.1f}%      {f'{total_acertos}/{total}':<8}{total_errados}/{total}")
    print(f"Latência média: {total_latencia / total:.2f}ms")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.eval_similarity", description=__doc__.split("\n")[0])
    parser.add_argument("--dataset", help="caminho do JSON de casos (padrão: scripts/similarity_eval_dataset.json)")
    args = parser.parse_args(argv)

    caminho: Path | None = None
    if args.dataset is not None:
        caminho = resolve_dataset_path(args.dataset)
        if caminho is None:
            print(f"Arquivo de dataset não encontrado: {args.dataset}", file=sys.stderr)
            return 2
    return asyncio.run(run(caminho))


if __name__ == "__main__":
    sys.exit(main())
