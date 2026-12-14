"""Sondas de base da F04 (spec, Seção 3, Baseline probes). Rodar de `backend/`: python ../docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py p1

Não chama a OpenAI nem o banco. A p2 lê os três conjuntos de F01 só para contar quantas perguntas o vocabulário do seed
cobre: não imprime o texto de nenhuma pergunta, e o resultado não alimenta a lista de palavras comuns (Regra 2).
"""

import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

from app.services.similarity_service import normalize_text  # noqa: E402
from scripts.seed_faq import SEED  # noqa: E402

PALAVRA = re.compile(r"[^\W\d_]+")


def palavras(texto: str) -> list[str]:
    """Palavras de 2 ou mais letras do texto normalizado (sequências máximas de letras)."""
    return [p for p in PALAVRA.findall(normalize_text(texto)) if len(p) >= 2]


def vocabulario_do_seed() -> set[str]:
    vocab: set[str] = set()
    for _slug, _nome, itens in SEED:
        for pergunta, resposta in itens:
            vocab.update(palavras(pergunta))
            vocab.update(palavras(resposta))
    return vocab


def p1() -> None:
    entradas = [
        "😀😀😀", "???", "123456", "@#$%&*", "😀 123 !!", "___", "１２３", "➡️⬅️",
        "a", "Ç", "x y z",
        "Como cancelo minha conta?", "como cancelo minha conta", "COMO CANCELO MINHA CONTA",
        "Cómo cancêlo minha conta?", "como cancelo, minha conta!!!", "Como  cancelo minha conta ?",
        "Ｃｏｍｏ cancelo minha conta", "como cancelar minha conta", "e-mail",
    ]
    for e in entradas:
        n = normalize_text(e)
        tem_letra = bool(re.search(r"[^\W\d_]", n))
        print(f"{e!r} -> {n!r} | letras: {tem_letra} | palavras>=2: {palavras(e)}")


def p2() -> None:
    vocab = vocabulario_do_seed()
    print(f"vocabulário do seed: {len(vocab)} palavras")
    total = 0
    descobertas = []
    for nome in ("similarity_eval_dataset", "similarity_demo_0412_dataset", "similarity_holdout_v3_dataset"):
        casos = json.loads(Path(f"scripts/{nome}.json").read_text(encoding="utf-8"))
        cobertas = 0
        for i, caso in enumerate(casos):
            if vocab & set(palavras(caso["pergunta"])):
                cobertas += 1
            else:
                descobertas.append(f"{nome}[{i}]")
        total += len(casos)
        print(f"{nome}: {cobertas}/{len(casos)} com ao menos uma palavra do vocabulário do seed")
    print(f"total: {total} perguntas; sem nenhuma palavra do seed: {descobertas or 'nenhuma'}")


def p3() -> None:
    vocab = vocabulario_do_seed()
    candidatas = [
        "asudhasudhas", "kkkkkkkk", "qwertyuiop", "asdfghjkl", "zxcvbnm", "rsrsrsrs", "jsjsjsjsjs",
        "hdhdhdhd", "fdsfdsfds", "lkjlkjlkj qwe", "zabumbas", "voces", "pix", "como", "qual", "marte", "carros",
    ]
    for c in candidatas:
        print(f"{c!r}: palavras {palavras(c)} | no vocabulário do seed: {sorted(vocab & set(palavras(c))) or 'não'}")


def p4() -> None:
    linhas = Path("app/api/chat.py").read_text(encoding="utf-8").splitlines()
    marcas = ("verificar_bloqueio(", "carregar_sessao_ativa(", "registrar_mensagem_no_minuto(", "classificador.classificar(",
              "reservar_pergunta(", "chat_service.ask(body.pergunta)")
    inicio = next(i for i, linha in enumerate(linhas) if "async def _perguntar_no_modo_demo" in linha)
    for marca in marcas:
        n = next(i for i in range(inicio, len(linhas)) if marca in linhas[i])
        print(f"linha {n + 1}: {linhas[n].strip()}")


def p5() -> None:
    from pydantic import ValidationError

    from app.api.chat import ChatAskRequest

    for pergunta in ("   ", "\t\n", "😀😀😀", "x" * 1000, "x" * 1001):
        try:
            ChatAskRequest(pergunta=pergunta)
            print(f"{pergunta[:12]!r} (len {len(pergunta)}): aceita")
        except ValidationError as erro:
            print(f"{pergunta[:12]!r} (len {len(pergunta)}): 422 ({erro.errors()[0]['type']})")


def p6() -> None:
    from app.services.similarity_service import FuzzySimilarityService

    class Item:
        def __init__(self, i: int, pergunta: str, resposta: str) -> None:
            self.id, self.pergunta, self.resposta = i, pergunta, resposta
            self.categoria_id = 1
            self.categoria = type("Categoria", (), {"nome": "seed"})()

    itens = [Item(i, p, r) for i, (p, r) in enumerate((p, r) for _s, _n, its in SEED for p, r in its)]

    class Repo:
        async def list_all(self, only_active: bool = True) -> list[Item]:
            return itens

    servico = FuzzySimilarityService(threshold=0.55)
    for pergunta in ("Vocês vendem carros usados?", "Qual a previsão do tempo amanhã em Marte?", "Como cancelo minha conta?"):
        resultado = asyncio.run(servico.find_best_match(pergunta, Repo()))  # type: ignore[arg-type]
        print(f"{pergunta!r}: {'não encontrei' if resultado is None else f'item {resultado.faq_item_id} score {resultado.score:.2f}'}")


if __name__ == "__main__":
    {"p1": p1, "p2": p2, "p3": p3, "p4": p4, "p5": p5, "p6": p6}[sys.argv[1]]()
