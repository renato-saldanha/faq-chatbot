# Fragmento de documentos vivos: F01 Busca semântica na demo

## Diário

Ciclos de correção: 1 (sem commit: a correção abortou porque o README é documento vivo); avaliação final: pending — 24 PASS · 1 FAIL · 4 BLOCKED · 0 MANUAL · 0 SKIPPED (eval-report-2026-12-04T21-32-44Z.md)

## README

Duas edições em `README.md`, que a execução não fez porque o README é documento vivo da onda:

1. Na tabela "Variáveis de ambiente", logo depois da linha de `SIMILARITY_THRESHOLD`, acrescentar:

```
| `FALLBACK_SIMILARITY_THRESHOLD` | Score mínimo (0 a 1) do `fuzzy` quando ele atua como fallback de `embedding` ou `hybrid` (OpenAI indisponível ou chave vazia). Padrão `0.72`. O `fuzzy` puro continua usando `SIMILARITY_THRESHOLD` |
```

2. Na seção "Deploy na Vercel", no item "Banco", depois da frase sobre migrations e seed, acrescentar a pré-geração dos vetores (rodada da máquina local contra o Neon, com `OPENAI_API_KEY` e `DATABASE_URL` definidos):

```
Para não pagar a geração dos vetores na primeira pergunta, rode também `python -m scripts.gerar_embeddings` (de `backend/`): ele gera, em lotes de até 100 textos, o embedding dos itens ativos que ainda não têm e pode ser repetido sem custo (`0 embeddings gerados, 50 já existiam`). Sem `OPENAI_API_KEY` ele termina com código 1 e não altera o banco.
```

## CHECKLIST

nada

## Progresso

```json
{"status": "implemented", "failure_reason": "circuit breaker: same FAIL set across cycles 0 and 1, no PASS delta", "cycles": 1, "report_path": "docs/F01-busca-semantica-na-demo/eval-report-2026-12-04T21-32-44Z.md", "completed_at": null}
```
