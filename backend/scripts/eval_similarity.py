"""Roda um gabarito de similaridade (docs/PRD.md §5) contra o SimilarityService ativo.

Mede acurácia por categoria de caso (caso_facil, parafrase, typo, sem_match) usando
o mesmo mecanismo do chat real (find_best_match do backend selecionado via
SIMILARITY_BACKEND) — não reimplementa a lógica de match, só chama a fronteira
pública do service.

Uso (de backend/):
    python -m scripts.eval_similarity [--dataset <caminho>]

Sem --dataset, usa o gabarito atual (scripts/similarity_eval_dataset.json). Além da acurácia, o resumo traz
"Item errado": respostas com um item diferente do esperado (em sem_match, qualquer resposta conta).
A coluna "Posição" mostra onde o item esperado ficou entre os 5 de maior score do backend configurado, sem limiar
nem confirmação (`posição 1` a `posição 5`, `fora dos 5`, ou `-` sem item esperado), e a linha `Hit@1 · Hit@5`
conta, entre os casos com item esperado, os que o têm em 1º e entre os 5 primeiros.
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
# Quantos itens o ranking da avaliação traz; também o k do Hit@k final (spec da F01, D32).
TAMANHO_DO_RANKING = 5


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


def posicao_do_item(candidatos: list, expected_id: int | None) -> int | None:
    """A posição (1 a `TAMANHO_DO_RANKING`) do item esperado no ranking; `None` se ficou de fora ou não há esperado."""
    if expected_id is None:
        return None
    for posicao, candidato in enumerate(candidatos, start=1):
        if candidato.faq_item_id == expected_id:
            return posicao
    return None


def texto_da_posicao(expected_id: int | None, posicao: int | None) -> str:
    if expected_id is None:
        return "-"
    return f"posição {posicao}" if posicao is not None else f"fora dos {TAMANHO_DO_RANKING}"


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
            # Depois da resposta e fora do cronômetro: a latência mede só o que o chat faz.
            ranking = await service.ranking(caso["pergunta"], faq_repository, TAMANHO_DO_RANKING)
            posicao = posicao_do_item(ranking, expected_id)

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
                    "com_esperado": expected_id is not None,
                    "posicao": posicao,
                    "posicao_texto": texto_da_posicao(expected_id, posicao),
                    "latencia_ms": round(elapsed_ms, 2),
                }
            )

    print(f"Dataset: {caminho.name} ({len(casos)} casos)")
    print(f"{'Tipo':<12} {'Acerto':<7} {'Score':<7} {'Posição':<11} {'Latência':<10} Pergunta")
    print("-" * 90)
    for r in resultados:
        marca = "OK" if r["acertou"] else "FALHOU"
        score = f"{r['score']:.2f}" if r["score"] is not None else "-"
        print(
            f"{r['tipo']:<12} {marca:<7} {score:<7} {r['posicao_texto']:<11} "
            f"{r['latencia_ms']:>7.2f}ms  {r['pergunta'][:45]}"
        )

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
    com_esperado = [r for r in resultados if r["com_esperado"]]
    hit_1 = sum(r["posicao"] == 1 for r in com_esperado)
    hit_k = sum(r["posicao"] is not None for r in com_esperado)
    print(f"Hit@1: {hit_1}/{len(com_esperado)} · Hit@{TAMANHO_DO_RANKING}: {hit_k}/{len(com_esperado)}")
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
