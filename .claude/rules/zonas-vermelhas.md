---
name: zonas-vermelhas
description: Áreas em que um erro vira vazamento, número errado ou perda de dado e que exigem revisão humana. Carregado sempre.
---

## Zonas vermelhas (revisão humana obrigatória)

Mexer em qualquer item abaixo exige: (1) dizer **antes** que é zona vermelha e qual regra de `regras-inviolaveis.md` está em jogo; (2) a menor mudança possível; (3) teste que cobre a classe que a regra alcança, não um exemplo só: cada caso da definição escrita na spec ou na regra, entrada hostil gerada com semente fixa e, quando a guarda escreve num destino (log, resposta, arquivo), a falha desse destino; o teste reprova a versão sem a guarda, e achado de revisão nessa área ganha teste na classe, não na instância; (4) a entrega marcada "zona vermelha", com o que foi provado e o comando que mostra o teste reprovando sem a guarda. O agente **nunca aprova a própria mudança** nessas áreas, e uma suíte verde não substitui a revisão.

| Zona | Onde fica | Risco |
|---|---|---|
| Busca e fallback (limiar, lote de embeddings, paráfrases, confirmação na faixa intermediária, fallback `fuzzy`) | `backend/app/services/similarity_service.py` e o componente da confirmação de F01 | o avaliador recebe a resposta de outro item; Regras 1, 2 |
| Privacidade do IP (hash, logs, cabeçalho de origem) | sessões e limites de F03, em `backend/app/` | IP em texto puro gravado ou registrado em log; Regra 4 |
| Limites por IP e bloqueio | sessões e limites de F03 (hoje, `backend/app/rate_limit.py`) | custo da OpenAI sem teto, ou visitante bloqueado sem motivo; Regras 5, 6 |
| Entradas inválidas | classificação de F04, em `backend/app/` | chamada paga à OpenAI para lixo, ou pergunta legítima barrada; Regra 7 |
| Token de isenção | `DEMO_BYPASS_TOKEN` no backend (F05) | os limites da demo ficam abertos a quem tiver o token; Regra 8 |
| Restauração da base | `/api/maintenance/restore-seed` (F07) | itens apagados numa instalação real ou base deixada pela metade; Regra 9 |
| Chave da OpenAI e demais segredos | `.env*` e variáveis da Vercel | gasto na conta do dono; Regra 22 |
