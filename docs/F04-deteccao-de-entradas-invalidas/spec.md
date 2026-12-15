# Technical Specification: Detecção de entradas inválidas

## 1. Technical Overview

**What:** No modo demonstração (`DEMO_MODE=1`), `POST /api/chat/ask` passa a classificar cada mensagem antes da busca. Uma mensagem `vazia`, `repetida` ou `sem_sentido` recebe uma resposta de reescrita, não consome pergunta da sessão, não vira interação e é gravada como tentativa inválida. A 3ª entrada inválida da mesma sessão bloqueia o IP pela operação de bloqueio da F03, com o motivo `entradas_invalidas`.

**Why:** Toda mensagem que chega à busca pode gerar uma chamada paga à OpenAI (embedding e confirmação da F01). A classificação roda depois do limite por minuto e antes da busca, então uma entrada inválida nunca chega à OpenAI nem ao cache da F02, que fica atrás da busca (Regra 7).

**Scope:**

- **Included:**
  - Classificação na ordem do PRD sobre o texto normalizado pela `normalize_text` existente: `vazia`, `repetida` e `sem_sentido`.
  - Vocabulário de referência: uma lista versionada de palavras comuns do português do Brasil (pelo menos 300, já normalizadas) mais as palavras das perguntas e respostas dos itens ativos, lidos a cada classificação.
  - Efeito da entrada inválida: resposta de reescrita com `invalida: true` e `sem_resposta: true`, sem consumir pergunta, sem interação, com gravação da tentativa e da última mensagem da sessão.
  - Bloqueio na 3ª entrada inválida da sessão (`DEMO_INVALID_ATTEMPTS_LIMIT=3`), com resposta 403 e a mensagem de bloqueio da F03.
  - Tratamento das falhas do PRD: falha ao gravar a tentativa e falha da operação de bloqueio.
  - Frontend: a mensagem de reescrita aparece como mensagem do bot, sem o selo "Sem resposta encontrada", e o contador não muda.
  - Frontend: o indicador "Perguntas restantes nesta conversa: N", em uma linha abaixo do campo de digitação, lido de `perguntasRestantes` (o contador que a F03 já guarda, sem endpoint novo). Ele estava em Deferred na spec da F03 e foi mantido nesta feature por decisão do dono em 2026-12-14 (D-23).
  - Conjunto de 10 entradas sem sentido versionado com os testes, e verificação das 60 perguntas legítimas da F01.
  - Variável nova no `.env.example` e na tabela de variáveis do README.
- **Input contracts (Consumes, F03):**
  - Sessão de chat: `SessaoChatInfo` (`id`, `ip_hash`, `perguntas_respondidas`, `ultima_mensagem_normalizada`, `encerrada`) e `LimitesDemoService.registrar_ultima_mensagem`.
  - Operação de bloqueio: `LimitesDemoService.bloquear_ip(ip_hash, motivo, sessao_id)` e `resposta_bloqueio()`.
- **Output contracts (Provides):**
  - Registros de tentativas inválidas na tabela `tentativa_invalida` (data e hora, tipo, hash do IP, sessão), para F06.
  - Função pública de classificação, para F05: com o token de isenção, a entrada inválida recebe a resposta de reescrita, mas não conta para o bloqueio.
- **Excluded:**
  - Fora do modo demonstração nada muda.
  - O painel que conta as tentativas (F06), a isenção por token (F05) e o cache de embedding (F02).

### Regras de negócio (PRD Capabilities)

- **Ordem em `/ask` (demo):** bloqueio (403) → sessão (410) → limite por minuto (429) → **classificação (F04)** → reserva da pergunta → busca. A mensagem recusada pelo limite por minuto não chega à classificação.
- **Palavra:** sequência máxima de letras do texto normalizado. Dígitos e `_` não são letras. Contam só as palavras de 2 ou mais letras.
- **`vazia`:** o texto normalizado não tem nenhuma letra (vazio, só emojis, símbolos, pontuação, dígitos ou `_`).
- **`repetida`:** o texto normalizado é igual a `ultima_mensagem_normalizada` da sessão. A última mensagem é a da mensagem anterior que passou do limite por minuto nesta sessão, válida ou inválida. Uma sessão nova começa sem última mensagem.
- **`sem_sentido`:** nenhuma palavra de 2 ou mais letras pertence ao vocabulário, ou o texto tem letras mas nenhuma palavra de 2 ou mais letras.
- **Contagem:** por sessão. O número de tentativas gravadas da sessão, contado sob trava da linha da sessão, decide o bloqueio quando chega a `DEMO_INVALID_ATTEMPTS_LIMIT`.

### Fluxos de UX (PRD Experience)

1. "😀😀😀": o bot responde "Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: \"Como cancelo minha conta?\"" e o contador não muda.
2. "Como cancelo minha conta?" e depois "como cancelo minha conta": o bot responde "Você acabou de enviar essa mesma pergunta. Tente escrever de outro jeito."
3. "asudhasudhas": a mesma resposta do passo 1.
4. A 3ª entrada inválida da sessão: no lugar da área de digitação aparece o cartão de bloqueio da F03, já implementado para o 403 de uma pergunta.
5. "Vocês vendem carros usados?": o "não encontrei" normal, sem penalidade.

## 2. Architecture Impact

Camadas como em `docs/ARQUITETURA.md`: rota → serviço → repositório → modelo. A classificação fica no gancho que a F03 preparou (`backend/app/services/classificador_entrada.py`). A rota de `/ask` passa a tratar o desfecho da classificação.

```mermaid
graph TD
    A["Visitante"] --> B["ChatWindow (frontend)"]
    B --> C["POST /api/chat/ask"]
    C --> D["LimitesDemoService: bloqueio, sessão, limite por minuto"]
    D --> E["ClassificadorEntrada: classificar_texto"]
    E --> F["FaqRepository.list_all (itens ativos)"]
    E --> G["palavras_comuns.txt"]
    E -->|válida| H["reservar_pergunta e ChatService.ask (busca, OpenAI)"]
    E -->|inválida| I["EntradasInvalidasService"]
    I --> J["TentativasInvalidasRepository: tentativa e última mensagem"]
    I -->|3ª da sessão| K["LimitesDemoService.bloquear_ip (F03)"]
    J --> L[("Postgres: tentativa_invalida, sessao_chat")]
    K --> L
```

## 3. Technical Decisions

**Decisions and assumptions**

| ID | Decision or assumption | Source | Status | Depends on |
|----|------------------------|--------|--------|------------|
| D-01 | A feature inteira está no escopo: o PRD não separa Core e Full para a F04 | PRD §6 F04 | decided | PRD §6 F04 |
| D-02 | Superfícies do contrato: Service (consumidor externo: F05, que aplica a classificação ao tráfego com isenção), HTTP API, UI, E2E e Repository (a lista versionada de palavras) | PRD §6 F04, F05 | decided | PRD §6 F04, F05 |
| D-03 | Palavra é uma sequência máxima de letras do texto normalizado (`[^\W\d_]+`), e só contam as de 2 ou mais letras. `e-mail` vira `email` pela normalização existente | `backend/app/services/similarity_service.py` (`normalize_text`); probe P1 | decided | PRD §6 F04 Capabilities |
| D-04 | Um texto só com espaços continua recebendo o 422 da validação do corpo, antes das regras da demo, e não conta como tentativa. O frontend não envia texto vazio | `ChatAskRequest` (probe P5); precedente F03 `API-CONTRACT-04` | assumed | PRD §6 F04 Capabilities |
| D-05 | A mensagem recusada com 429 não vira a "anterior": ela não chega à classificação, e a F03 manda o visitante repetir ("Aguarde alguns segundos e tente de novo") | PRD §6 F03 Experience 4; probe P4 | assumed | PRD §6 F03, F04 |
| D-06 | Uma pergunta cuja busca falhou (pergunta devolvida pela F03) continua sendo a anterior, como o PRD diz: "qualquer que tenha sido o resultado dela" | PRD §6 F04 Capabilities; `LimitesDemoService.devolver_pergunta` | assumed | PRD §6 F04 |
| D-07 | A entrada inválida também grava a última mensagem normalizada da sessão, mesmo vazia, na mesma transação da tentativa | PRD §6 F04 (`repetida`); interface da F03 (`registrar_ultima_mensagem`) | decided | PRD §6 F03 Provides |
| D-08 | O vocabulário da base são as palavras das perguntas e respostas dos itens ativos, sem as paráfrases, lidas por `FaqRepository.list_all(only_active=True)` a cada classificação | PRD §6 F04 (vocabulário) | decided | PRD §6 F04 |
| D-09 | A lista de palavras comuns fica em `backend/app/services/palavras_comuns.txt`, uma palavra normalizada por linha, com pelo menos 300 palavras. Ela é escrita a partir de categorias gramaticais gerais (pronomes, artigos, preposições, interrogativos, auxiliares, verbos de pedido e palavras frequentes) e **nunca** a partir dos conjuntos de avaliação da F01 (Regra 2). A probe P2 mostra que o vocabulário do seed já cobre as 60 perguntas legítimas, então a lista não precisa ser ajustada para elas | PRD §6 F04; Regra 2; probe P2 | decided | PRD §6 F01, F04 |
| D-10 | As 10 entradas sem sentido ficam em `backend/tests/fakes/entradas_sem_sentido.json`, na mesma pasta das entradas estáticas de teste da F01 | contrato da F01 (`backend/tests/fakes/`); probe P3 | decided | PRD §6 F04 |
| D-11 | A entrada inválida responde 200 com o corpo da demo e mais `invalida: true`: `sem_resposta: true`, item, categoria e score nulos, `perguntas_restantes` sem mudança, `sessao_encerrada: false`, sem aviso nem contato. As respostas válidas da demo passam a ter `invalida: false`. Fora da demo o corpo não muda | PRD §6 F04 (Efeito) | decided | PRD §6 F03, F04 |
| D-12 | As tentativas ficam na tabela `tentativa_invalida` (migration `0005`), sem o texto da mensagem. A gravação trava a linha da sessão (`SELECT ... FOR UPDATE`), grava a tentativa e a última mensagem e conta as tentativas da sessão numa transação, então requisições simultâneas não passam do limite | Regra 5; PRD §6 F04 Provides | decided | PRD §6 F03, F04 |
| D-13 | Falha ao gravar a tentativa: a transação é desfeita (nem tentativa nem última mensagem), o log registra `Falha ao registrar tentativa inválida` com a stack e sem IP nem hash (a mensagem do erro do Postgres lista a linha recusada, com o hash: `install_ip_hash_redaction` troca todo hexadecimal de 64 caracteres por `[hash-redigido]` em qualquer registro de log, mensagem ou pilha, com `DEMO_MODE=1`), e a resposta de reescrita é entregue | PRD §6 F04 Error Handling; Regra 4 | decided | PRD §6 F04 |
| D-14 | Falha da operação de bloqueio: o log registra `Falha ao bloquear IP`, a sessão é encerrada numa operação separada (`LimitesDemoService.encerrar_sessao`, acrescentado à interface da F03) e a resposta é 410 com a mensagem de conversa expirada. "A tentativa seguinte de criar sessão volta a avaliar o bloqueio" quer dizer que ela segue as regras da F03 sem nenhum bloqueio gravado | PRD §6 F04 Error Handling | assumed | PRD §6 F03, F04 |
| D-15 | No frontend, a mensagem com `invalida: true` aparece sem o selo "Sem resposta encontrada", porque ela não é um "não encontrei". O 403 de uma pergunta já mostra o cartão de bloqueio (F03, `UI-BLOCK-03`) | PRD §6 F04 Experience 1, 4; `frontend/src/components/domain/chat-window.tsx` | assumed | PRD §6 F04 Experience |
| D-16 | O cache da F02 fica atrás da busca. O contrato prova "nenhuma chamada à OpenAI nem ao cache" pelo log vazio do dublê da OpenAI e pela ausência de interação: a busca não é alcançada. A F02 está fora do fecho de dependências da F04 | PRD §6 F02, F04; PRD §8 | decided | PRD §8 |
| D-17 | O contrato reaproveita as convenções da F03 (relógio controlável a partir de `T0`, `X-Forwarded-For` com os hashes calculados, segredos sintéticos, stack `docker-compose.demo.yml`, `playwright.demo.config.ts`) e da F01 (dublê da OpenAI por `OPENAI_BASE_URL`) | `docs/F03-sessoes-e-limites-de-uso-por-ip/contract.md`, `docs/F01-busca-semantica-na-demo/contract.md` | decided | — |
| D-18 | As falhas dos itens de Error Handling são injetadas em processo: a gravação da tentativa ou a operação de bloqueio levantam um erro de banco. O mecanismo é entrega desta feature (Preparation Pattern) | PRD §6 F04 Error Handling | decided | PRD §6 F04 |
| D-19 | O E2E de navegador usa 3 entradas inválidas seguidas, dentro do limite de 3 por minuto. A sequência com uma pergunta válida no meio fica nos itens HTTP com o relógio controlável, para o teste não esperar 60 s | PRD §6 F04 Experience | decided | PRD §6 F04 |
| D-20 | Quality gates: os 9 da F03 (lint, formatação, tipos e testes do backend; lint, tipos, testes e build do frontend; e2e) | `CLAUDE.md` §Comandos; contrato da F03 | decided | — |
| D-21 | Nível `medium`. Zonas vermelhas: Entradas inválidas; Limites por IP e bloqueio; Privacidade do IP | `.claude/rules/zonas-vermelhas.md` | decided | — |
| D-22 | A spec é commitada na branch da feature `feat/F04-deteccao-de-entradas-invalidas` | Regra 16 | decided | — |
| D-23 | O indicador "Perguntas restantes nesta conversa: N" (linha abaixo do campo de digitação, lido de `perguntasRestantes`, o contador que a F03 já guarda) é entregue nesta feature. A spec da F03 o deixou em Deferred (Core only); em 2026-12-14 o dono decidiu mantê-lo na F04. Não muda o contrato nem o PRD; a entrada inválida não consome pergunta, então o número não muda nela (Experience 1) | Decisão do dono em 2026-12-14; `docs/F03-sessoes-e-limites-de-uso-por-ip/spec.md` §1 (Deferred) | decided | F03 |

**Project rules applied**

| Rule | Component | How this spec honors it | Contract item |
|------|-----------|-------------------------|---------------|
| `regras-inviolaveis.md` Regra 7 (entrada inválida nunca chama a OpenAI) | rota `/ask`, `ClassificadorEntrada` | A classificação roda depois do 429 e antes da reserva e da busca, e a resposta não traz contagem | API-ORDER-01, API-ORDER-02, API-EFFECT-04 |
| Regra 4 (IP nunca em texto puro) | `tentativa_invalida`, logs de falha | A tabela guarda só o hash, e os logs de falha não levam IP nem hash | API-EFFECT-03, API-FAIL-01 |
| Regra 5 (limites no Postgres e atômicos) | `TentativasInvalidasRepository` | Contagem por sessão sob trava da linha da sessão, numa transação | API-BLOCK-05 |
| Regra 6 (mensagem de bloqueio sem prazo) | 403 da 3ª entrada inválida | Reusa `resposta_bloqueio()` da F03 | API-BLOCK-01 |
| Regra 2 (o conjunto inédito nunca calibra) | `palavras_comuns.txt` | A lista não é derivada dos conjuntos da F01. Eles só verificam o resultado | SVC-CLASSIFY-05 |
| `limites-criticos.md` (`DEMO_INVALID_ATTEMPTS_LIMIT=3`, constante nomeada) | `Settings` | Campo `demo_invalid_attempts_limit` com `ge=1`, lido pelo serviço | API-BLOCK-01 |
| `zonas-vermelhas.md` (classe inteira, entrada hostil com semente, falha do destino) | classificação, bloqueio, logs | Itens com `cases:` por definição, entradas geradas com semente fixa e falhas injetadas | SVC-CLASSIFY-01, SVC-CLASSIFY-07, API-FAIL-01, API-FAIL-02 |
| `core.md` §Arquitetura (rota → serviço → repositório → modelo) | backend | Rota → `EntradasInvalidasService` → `TentativasInvalidasRepository` → `TentativaInvalida` | — verificado na revisão; nenhuma superfície observa as camadas |
| `convencoes-python.md` (tipos, constantes, logs com stack, `raise ... from`) | backend | Funções públicas anotadas, `exc_info=True` nos logs de falha | — verificado por mypy, ruff e revisão |
| Regra 15 (TDD) e Regra 11 (evidência) | todos os componentes | Testes vermelhos antes do código, gates do contrato | — processo; verificado na revisão |
| Regra 18 e `documentacao.md` (documentação no mesmo ciclo) | README, `.env.example`, `docs/ARQUITETURA.md` | Passo do plano | — documento vivo; passo do plano |
| Regra 23 (dado sintético) | testes e contrato | IPs de documentação (203.0.113.0/24, 198.51.100.0/24), segredos sintéticos | — verificado na revisão |

**Baseline probes**

Script: `docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py`, executado de `backend/` com o ambiente do backend instalado.

| Item | Claim | Command | Observed (copied) | Verdict |
|------|-------|---------|-------------------|---------|
| SVC-CLASSIFY-01, SVC-CLASSIFY-02 | P1: a `normalize_text` atual leva emojis, símbolos, dígitos e `_` a um texto sem letras, e iguala as variantes de maiúsculas, acentos, pontuação, espaços e largura total | `cd backend && python ../docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py p1` | `'😀😀😀' -> ''` / `'___' -> '___' \| letras: False` / `'１２３' -> '123'` / `'Cómo cancêlo minha conta?' -> 'como cancelo minha conta'` / `'Ｃｏｍｏ cancelo minha conta' -> 'como cancelo minha conta'` / `'a' -> 'a' \| letras: True \| palavras>=2: []` | holds |
| SVC-CLASSIFY-05 | P2: cada uma das 60 perguntas legítimas da F01 tem pelo menos uma palavra de 2 ou mais letras no vocabulário do seed | `cd backend && python ../docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py p2` | `vocabulário do seed: 343 palavras` / `similarity_eval_dataset: 21/21` / `similarity_demo_0412_dataset: 9/9` / `similarity_holdout_v3_dataset: 30/30` / `sem nenhuma palavra do seed: nenhuma` | holds (com a base do seed; a lista comum não decide estas 60) |
| SVC-CLASSIFY-03, SVC-CLASSIFY-04, SVC-CLASSIFY-06 | P3: nenhuma das 10 entradas sem sentido nem `zabumbas` está no vocabulário do seed; `voces`, `pix`, `como` e `qual` estão | `cd backend && python ../docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py p3` | `'asudhasudhas' ... não` (as 10) / `'zabumbas' ... não` / `'voces' ... ['voces']` / `'pix' ... ['pix']` | holds |
| API-ORDER-01, API-ORDER-02 | P4: a rota da demo verifica o limite por minuto antes do gancho de classificação, e o gancho vem antes da reserva e da busca | `cd backend && python ../docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py p4` | `linha 184: if not await service.registrar_mensagem_no_minuto(ip_hash):` / `linha 186: await classificador.classificar(body.pergunta, sessao)` / `linha 187: respondidas = await service.reservar_pergunta(...)` / `linha 191: resposta = await chat_service.ask(body.pergunta)` | holds (o gancho hoje aceita tudo: changed-by-feature para a recusa) |
| SVC-CLASSIFY-01 | P5: texto só com espaços recebe 422 do corpo; "😀😀😀" passa da validação | `cd backend && python ../docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py p5` | `'   ' (len 3): 422 (value_error)` / `'😀😀😀' (len 3): aceita` / `(len 1001): 422 (string_too_long)` | holds |
| API-EFFECT-05 | P6: com o seed e o `fuzzy` a 0,55, "Vocês vendem carros usados?" recebe "não encontrei" e "Como cancelo minha conta?" é respondida | `cd backend && python ../docs/F04-deteccao-de-entradas-invalidas/probes/sondas.py p6` | `'Vocês vendem carros usados?': não encontrei` / `'Qual a previsão do tempo amanhã em Marte?': não encontrei` / `'Como cancelo minha conta?': item 2 score 1.00` | holds |

### PRD traceability

| PRD block | Destino nesta spec |
|-----------|--------------------|
| Consumes | Seção 1 (Input contracts) |
| Provides | Seção 1 (Output contracts), Seção 6 |
| Capabilities | Seção 1 (Regras de negócio), Seção 5 |
| Experience | Seção 1 (Fluxos de UX), Seção 4 (frontend) |
| Error Handling | Seção 5 (Erros), D-13, D-14 |

## 4. Component Overview

**Backend:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `backend/app/services/classificador_entrada.py` | Modified | Classificação | `TipoEntradaInvalida`, `palavras_do_texto`, `classificar_texto` (pura, consumida por F05), `ClassificadorEntradasDemo` (monta o vocabulário e classifica) e a nova `get_classificador_entrada` |
| `backend/app/services/palavras_comuns.txt` | New | Vocabulário comum | Pelo menos 300 palavras normalizadas, uma por linha, carregadas uma vez por processo |
| `backend/app/services/entradas_invalidas_service.py` | New | Efeito da entrada inválida | Grava tentativa e última mensagem, decide o bloqueio na 3ª, trata as duas falhas do PRD e devolve o desfecho (reescrita, bloqueio ou sessão encerrada) |
| `backend/app/services/mensagens_demo.py` | Modified | Textos | `MENSAGEM_ENTRADA_INCOMPREENSIVEL` e `MENSAGEM_ENTRADA_REPETIDA` |
| `backend/app/services/limites_demo_service.py` | Modified | Interface da F03 | `encerrar_sessao(sessao_id)` para a falha do bloqueio |
| `backend/app/repositories/tentativas_invalidas_repository.py` | New | Persistência | `registrar(sessao_id, ip_hash, tipo, texto_normalizado, agora) -> int` com trava da sessão e contagem; leitura por sessão para os testes e a F06 |
| `backend/app/models/tentativa_invalida.py` | New | Modelo | Tabela `tentativa_invalida` |
| `backend/app/models/__init__.py` | Modified | Registro do modelo | Exporta `TentativaInvalida` |
| `backend/alembic/versions/0005_tentativas_invalidas.py` | New | Migration | Cria a tabela e os índices; a descida a apaga |
| `backend/app/config.py` | Modified | Configuração | `demo_invalid_attempts_limit: int = Field(default=3, ge=1)` (`DEMO_INVALID_ATTEMPTS_LIMIT`) |
| `backend/app/api/chat.py` | Modified | Rota | `invalida` em `ChatAskDemoResponse`; trata o desfecho da classificação (200, 403 ou 410) |
| `backend/app/logging_privacy.py` | Modified | Privacidade do log | `install_ip_hash_redaction`: guarda na fábrica de registros que tira o hash do IP da mensagem e da pilha de todo log, também do erro do Postgres (D-13; Regra 4) |
| `backend/app/main.py` | Modified | Ligação | Liga a guarda do hash com `DEMO_MODE=1`, junto da redação do log de acesso |

**Frontend:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `frontend/src/types/api.ts` | Modified | Tipos | `invalida?: boolean` na resposta de `/ask` |
| `frontend/src/components/domain/chat-window.tsx` | Modified | Janela de chat | Mensagem com `invalida: true` sem o selo "Sem resposta encontrada"; indicador "Perguntas restantes nesta conversa: N" abaixo do campo de digitação, só no modo demonstração com a sessão pronta, lido de `perguntasRestantes` (D-23) |
| `frontend/src/app/globals.css` | Modified | Estilo | Classe `.chat-counter` do indicador de perguntas restantes (D-23) |
| `frontend/e2e/demo/entradas-invalidas.spec.ts` | New | E2E da demo | Três entradas inválidas levam ao cartão de bloqueio |

**Database:**

| Migration File | Tables Affected | Operation | Notes |
|----------------|-----------------|-----------|-------|
| `0005_tentativas_invalidas.py` | `tentativa_invalida` | CREATE | Depende da `0004` (FK para `sessao_chat`) |

**Documentação:** `.env.example` e a tabela de variáveis do README (`DEMO_INVALID_ATTEMPTS_LIMIT`); `docs/ARQUITETURA.md` (passo de classificação em `/ask`).

## 5. API Contracts

**Endpoint: Perguntar (modo demonstração)**
- **Method:** POST
- **Path:** `/api/chat/ask`
- **Authentication:** nenhuma; exige `sessao_id` da F03

**Request:** igual ao da F03.

| Field | Type | Required | Validation | Description |
|-------|------|----------|------------|-------------|
| `pergunta` | `string` | Yes | 1 a 1.000 caracteres depois do `strip` (422 fora disso) | Mensagem do visitante |
| `sessao_id` | `uuid` | Yes (demo) | UUID; inexistente, de outro IP ou encerrada → 410 | Sessão da F03 |

**Request Example:**
```json
{ "pergunta": "😀😀😀", "sessao_id": "550e8400-e29b-41d4-a716-446655440000" }
```

**Response (200, entrada inválida):**

| Field | Type | Description |
|-------|------|-------------|
| `resposta` | `string` | Mensagem de reescrita do tipo (abaixo) |
| `faq_item_id`, `categoria`, `score` | `null` | Sem item |
| `sem_resposta` | `boolean` | `true` |
| `invalida` | `boolean` | `true` (nas respostas válidas da demo, `false`) |
| `perguntas_restantes` | `integer` | Igual ao da resposta anterior da sessão |
| `sessao_encerrada` | `boolean` | `false` |
| `aviso_encerramento`, `contato` | `null` | Sem aviso |

**Response Example:**
```json
{
  "resposta": "Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: \"Como cancelo minha conta?\"",
  "faq_item_id": null, "categoria": null, "sem_resposta": true, "score": null,
  "perguntas_restantes": 9, "sessao_encerrada": false, "aviso_encerramento": null, "contato": null,
  "invalida": true
}
```

Mensagens por tipo: `vazia` e `sem_sentido` → `Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: "Como cancelo minha conta?"`; `repetida` → `Você acabou de enviar essa mesma pergunta. Tente escrever de outro jeito.` Nenhuma traz número.

**Error Codes (novos na F04):**

| Code | HTTP Status | Description |
|------|-------------|-------------|
| bloqueio | 403 | 3ª entrada inválida da sessão: `{bloqueado: true, mensagem, contato}` da F03 |
| sessão encerrada | 410 | A operação de bloqueio falhou na 3ª: `{detail: "Sua conversa expirou. Recarregue a página para começar uma nova."}` |

Os demais códigos (403 de IP bloqueado, 410 de sessão, 422, 429) seguem a F03.

## 6. Data Model

**Table: `tentativa_invalida`**

| Column | Type | Nullable | Default | Description |
|--------|------|----------|---------|-------------|
| `id` | `integer` | No | identity | Chave primária |
| `sessao_id` | `uuid` | No | - | Sessão da F03 |
| `ip_hash` | `char(64)` | No | - | `HMAC-SHA256(IP_HASH_SECRET, ip)` em hexadecimal (Regra 4) |
| `tipo` | `varchar(20)` | No | - | `vazia`, `repetida` ou `sem_sentido` |
| `criada_em` | `timestamptz` | No | - | Hora do relógio injetado |

O texto da mensagem não é guardado: o PRD não o pede, e a última mensagem já fica na sessão.

**Indexes:**

| Index Name | Columns | Type | Purpose |
|------------|---------|------|---------|
| `ix_tentativa_invalida_sessao_id` | `sessao_id` | btree | Contagem por sessão |
| `ix_tentativa_invalida_criada_em` | `criada_em` | btree | Contagem por período (F06) |

**Constraints:**

| Constraint | Type | Definition | Purpose |
|------------|------|------------|---------|
| `fk_tentativa_invalida_sessao` | FOREIGN KEY | `sessao_id REFERENCES sessao_chat(id)` | Tentativa de uma sessão existente |
| `ck_tentativa_invalida_ip_hash_hex` | CHECK | `ip_hash ~ '^[0-9a-f]{64}$'` | Só hash, como nas tabelas da F03 |
| `ck_tentativa_invalida_tipo` | CHECK | `tipo IN ('vazia', 'repetida', 'sem_sentido')` | Tipos do PRD |

**Migration Example:**
```sql
CREATE TABLE tentativa_invalida (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    sessao_id UUID NOT NULL CONSTRAINT fk_tentativa_invalida_sessao REFERENCES sessao_chat(id),
    ip_hash CHAR(64) NOT NULL CONSTRAINT ck_tentativa_invalida_ip_hash_hex CHECK (ip_hash ~ '^[0-9a-f]{64}$'),
    tipo VARCHAR(20) NOT NULL CONSTRAINT ck_tentativa_invalida_tipo CHECK (tipo IN ('vazia', 'repetida', 'sem_sentido')),
    criada_em TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_tentativa_invalida_sessao_id ON tentativa_invalida (sessao_id);
CREATE INDEX ix_tentativa_invalida_criada_em ON tentativa_invalida (criada_em);
```

## 7. Testing Strategy

**Test File Structure:**

| Test File | Test Type | Target | Coverage Goal |
|-----------|-----------|--------|---------------|
| `backend/tests/test_classificador_entrada.py` | Unit | `classificar_texto`, `palavras_do_texto`, lista comum, conjuntos | Todos os ramos das três definições |
| `backend/tests/test_entradas_invalidas_service.py` | Unit (repositório falso) | `EntradasInvalidasService` | Desfechos e as duas falhas |
| `backend/tests/test_chat_demo_entradas_invalidas.py` | API (ASGI, relógio controlável) | `/ask` no modo demonstração | Ordem, corpo, contagem por sessão |
| `backend/tests/integration/test_entradas_invalidas_pg.py` | Integração (Postgres) | Repositório, vocabulário da base, concorrência | Trava e contagem atômica |
| `backend/tests/test_migration_0005.py` | Migration | `0005` | Subida e descida |
| `frontend/src/components/domain/chat-window.test.tsx` | Componente (Vitest) | `ChatWindow` | Mensagem inválida e 403 |
| `frontend/e2e/demo/entradas-invalidas.spec.ts` | E2E (Playwright, stack demo) | Fluxo do visitante | Cartão na 3ª |

**`test_classificador_entrada.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_vazia_caso_a_caso` | Linhas de `SVC-CLASSIFY-01` | Tipo de cada linha |
| `test_repetida_caso_a_caso` | Linhas de `SVC-CLASSIFY-02` | Tipo de cada linha |
| `test_sem_sentido_caso_a_caso` | Linhas de `SVC-CLASSIFY-03` | Tipo de cada linha |
| `test_entradas_hostis_com_semente` | 500 sem letras e 500 só com consoantes, semente 20261213 | Todas `vazia`; todas `sem_sentido` |
| `test_perguntas_legitimas_da_f01` | 60 perguntas dos três conjuntos | Nenhuma inválida |
| `test_conjunto_sem_sentido` | `entradas_sem_sentido.json` | Pelo menos 9 de 10 `sem_sentido` |
| `test_lista_de_palavras_comuns` | `palavras_comuns.txt` | 300 ou mais, normalizadas, verbos de pedido presentes |

**`test_entradas_invalidas_service.py`:** `test_primeira_e_segunda_dao_reescrita`, `test_terceira_bloqueia`, `test_falha_ao_gravar_entrega_reescrita_sem_contar`, `test_falha_do_bloqueio_encerra_a_sessao`, `test_logs_de_falha_sem_ip_nem_hash`.

**`test_chat_demo_entradas_invalidas.py`:** `test_vazia_nao_chega_ao_dublê`, `test_429_vem_antes_da_classificacao`, `test_corpo_por_tipo`, `test_nao_consome_pergunta_nem_cria_interacao`, `test_contagem_por_sessao_nao_por_sequencia`, `test_contagem_por_sessao_nao_por_ip`, `test_texto_da_outra_sessao_nao_e_repetida`, `test_mensagem_recusada_com_429_nao_e_a_anterior`, `test_fora_do_modo_demo_nada_muda`.

**`test_entradas_invalidas_pg.py`:** `test_tres_simultaneas_bloqueiam_uma_vez`, `test_vocabulario_acompanha_itens_ativos`, `test_base_vazia_usa_a_lista_comum`, `test_tentativa_grava_so_o_hash`.

**Frontend:** em `chat-window.test.tsx`, `mensagem inválida sem selo e com o contador igual` e `403 na terceira entrada mostra o cartão`. **E2E:** `três entradas inválidas mostram o cartão de bloqueio`, com a stack `docker-compose.demo.yml` e `playwright.demo.config.ts`.
