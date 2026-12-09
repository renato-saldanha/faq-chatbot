---
name: limites-criticos
description: Limites operacionais numéricos do produto (tamanhos, prazos, quantidades, latência). Carregado sempre.
---

## Limites críticos

Constante com limite de domínio é nomeada no topo do módulo (nunca `if x > 50:`). Mudou um número aqui, mudou na especificação de origem na mesma entrega.

| Recurso | Limite | Ação / origem |
|---|---|---|
| Sessões por IP por ciclo | 2 (`DEMO_SESSIONS_PER_IP`) | a tentativa além do permitido bloqueia o IP por `DEMO_BLOCK_DAYS` e responde 403 / PRD §6 F03 |
| Ciclo e bloqueio | 7 dias cada (`DEMO_CYCLE_DAYS`, `DEMO_BLOCK_DAYS`) | novas tentativas durante o bloqueio não o estendem / PRD §6 F03 |
| Perguntas por sessão | 10 (`DEMO_QUESTIONS_PER_SESSION`) | a 10ª traz `sessao_encerrada: true`; a 11ª responde 410 / PRD §6 F03 |
| Mensagens por IP por minuto (demo) | 3 (`DEMO_QUESTIONS_PER_MINUTE`), janela deslizante de 60 s | 429, sem consumir pergunta / PRD §6 F03 |
| Mensagens por IP por minuto (fora da demo) | 10 | 429, como hoje / PRD §6 F03 |
| Entradas inválidas por sessão | 3 (`DEMO_INVALID_ATTEMPTS_LIMIT`) | bloqueia o IP com o motivo `entradas_invalidas` e responde 403 / PRD §6 F04 |
| Lote de embeddings | até 100 textos por chamada | cada lote é gravado assim que retorna / PRD §6 F01 |
| Limiar da busca | 0,55 (`SIMILARITY_THRESHOLD`); 0,72 no fallback (`FALLBACK_SIMILARITY_THRESHOLD`) | abaixo dele, "não encontrei" / PRD §6 F01 |
| Resposta direta | 0,70 (`DIRECT_ANSWER_THRESHOLD`) | de 0,55 até ele, o chat só responde com a confirmação do modelo de linguagem / PRD §6 F01 |
| Paráfrases por item do seed | 5 | cada uma com vetor próprio; o score do item é o maior cosseno / PRD §6 F01 |
| Latência | primeira consulta com 50 itens pendentes: até 5 s; mediana com embeddings prontos: até 1,5 s | metas medidas na demo e pelo script de F05 / PRD §6 F01 |
| Gasto da chave da demo | US$ 1 por mês | teto fixo configurado na OpenAI / PRD §6 F01 |
| Cadastro de item | pergunta de 5 a 300 caracteres; resposta de 1 a 2.000 | 422 com a mensagem do campo / PRD §6 F07 |
| Itens na demo | 100 (`DEMO_MAX_FAQ_ITEMS`), ativos e inativos | 409 / PRD §6 F07 |
| Cache de embedding | 5.000 entradas (`EMBEDDING_CACHE_MAX_ENTRIES`) | apaga as 500 de uso mais antigo / PRD §6 F02 |
| Token de isenção | pelo menos 32 caracteres aleatórios | vazio desliga a isenção / PRD §6 F05 |
| Segredo do JWT do admin na demo | pelo menos 32 caracteres sem contar espaços nas pontas (`JWT_SECRET_KEY_MIN_CARACTERES`), diferente do padrão | com `DEMO_MODE=1`, o backend não sobe / `docs/ARQUITETURA.md` §Convenções de código (backend Python) |
