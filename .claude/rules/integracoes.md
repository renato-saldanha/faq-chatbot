---
name: integracoes
description: Integrações externas — webhooks, APIs de terceiros, idempotência, limites e falhas.
paths:
  - "backend/app/services/similarity_service.py"
  - "backend/app/services/*embedding*"
  - "backend/scripts/gerar_embeddings.py"
  - "frontend/next.config.mjs"
  - "frontend/vercel.json"
---

## Integrações externas

- **Assinatura de webhook** é conferida sobre o corpo bruto, com comparação em tempo constante (nunca `==`).
- **Toda escrita externa é idempotente** (chave de idempotência ou deduplicação pelo id da origem).
- **Chamada externa tem timeout, número limitado de tentativas e espera crescente.** Falha esgotada é registrada e visível, não engolida.
- **Endpoint público tem limite de taxa.**
- **Corpo de resposta de terceiro nunca entra em mensagem de erro ou log** sem passar por filtro; só tipo de erro, status e campos sabidamente seguros.
- **Falhar fechado:** se uma dependência crítica está ausente ou a identidade é ambígua, recusar com mensagem clara, não seguir com valor padrão.
- **API de embeddings da OpenAI.** Lotes de até 100 textos por chamada, cada lote gravado assim que retorna; uma falha cai no fallback `fuzzy` e registra `Falha na API OpenAI em find_best_match, usando fallback fuzzy` (Regra 1) (fonte: PRD §6 F01).
- **Modelo de linguagem da confirmação.** `VERIFICATION_MODEL` (padrão `gpt-4.1-mini`), temperatura 0, timeout curto e sem novas tentativas; a resposta aceita é `SIM` ou `NAO`, e uma falha responde "não encontrei" e registra só o tipo e o status (Regra 1) (fonte: PRD §6 F01).
- **Chave da demo.** Exclusiva, com teto mensal fixo de US$ 1 configurado na OpenAI, na variável `OPENAI_API_KEY` do projeto `faq-chatbot-api`; criar a chave e mudar variáveis da Vercel é do dono (fonte: PRD §6 F01, §7).
- **Agendamento da Vercel.** O `vercel.json` do `faq-chatbot-api` chama a restauração uma vez por dia, às 06:00 UTC, com `Authorization: Bearer {CRON_SECRET}` (fonte: PRD §6 F07).
- **Origem do visitante.** O frontend repassa `/api` ao backend por um rewrite do Next; o IP é o primeiro endereço de `X-Forwarded-For` (Regra 4) (fonte: PRD §6 F03).
