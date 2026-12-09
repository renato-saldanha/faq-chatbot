# Revisão dos rótulos da terceira rodada (F01)

Registro da revisão de `backend/scripts/similarity_holdout_v3_dataset.json`, conforme a decisão D28 da spec da F01 (`spec.md §3`). Data: 2026-12-05.

- **Escrita:** um agente de contexto novo escreveu os 30 casos a partir só da lista dos 50 itens do seed (categoria, pergunta e resposta), sem acesso às paráfrases dos itens, ao conjunto de calibração nem às rodadas anteriores.
- **Revisão:** um segundo agente de contexto novo conferiu cada caso: numa `parafrase`, se a resposta do item esperado responde à mensagem (reprovando também rótulo ambíguo ou item melhor); numa `sem_match`, se nenhum dos 50 itens responde. Reprovados na primeira revisão: 0, então nenhum caso voltou ao primeiro agente.
- **Isolamento:** quem implementou a busca não leu as perguntas. Este registro não traz o texto de nenhuma delas, e os testes do conjunto mostram só contagens (Regra 2).

| caso | tipo | veredito |
|---|---|---|
| 1 | parafrase | responde |
| 2 | parafrase | responde |
| 3 | parafrase | responde |
| 4 | parafrase | responde |
| 5 | parafrase | responde |
| 6 | parafrase | responde |
| 7 | parafrase | responde |
| 8 | parafrase | responde |
| 9 | parafrase | responde |
| 10 | parafrase | responde |
| 11 | parafrase | responde |
| 12 | parafrase | responde |
| 13 | parafrase | responde |
| 14 | parafrase | responde |
| 15 | parafrase | responde |
| 16 | parafrase | responde |
| 17 | parafrase | responde |
| 18 | parafrase | responde |
| 19 | parafrase | responde |
| 20 | parafrase | responde |
| 21 | sem_match | nenhum item responde |
| 22 | sem_match | nenhum item responde |
| 23 | sem_match | nenhum item responde |
| 24 | sem_match | nenhum item responde |
| 25 | sem_match | nenhum item responde |
| 26 | sem_match | nenhum item responde |
| 27 | sem_match | nenhum item responde |
| 28 | sem_match | nenhum item responde |
| 29 | sem_match | nenhum item responde |
| 30 | sem_match | nenhum item responde |
