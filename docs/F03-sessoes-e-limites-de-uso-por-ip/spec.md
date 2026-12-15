# Technical Specification: Sessões e limites de uso por IP

## 1. Technical Overview

**What:** No modo demonstração (`DEMO_MODE=1`), o chat público passa a funcionar por sessões. Cada carregamento da página cria uma sessão em `POST /api/chat/session`. Cada IP, identificado só por `HMAC-SHA256(IP_HASH_SECRET, ip)`, tem um ciclo de `DEMO_CYCLE_DAYS` dias com `DEMO_SESSIONS_PER_IP` sessões, cada sessão aceita `DEMO_QUESTIONS_PER_SESSION` perguntas e o IP envia no máximo `DEMO_QUESTIONS_PER_MINUTE` mensagens numa janela deslizante de 60 s. A tentativa de abrir uma sessão além do ciclo bloqueia o IP por `DEMO_BLOCK_DAYS` dias. Sessões, ciclos, bloqueios e horários das mensagens ficam no Postgres, com operações atômicas por IP. O frontend cria exatamente uma sessão por carregamento, guarda o identificador só na memória da página e mostra os estados de preparação, limite, bloqueio, expiração e indisponibilidade.

**Why:** O limite atual (`slowapi`, 10/min por IP) fica na memória de cada instância e não vale entre as instâncias serverless da Vercel. Com a busca semântica (F01) ligada na demo, cada pergunta é uma chamada paga à OpenAI. F03 troca o limite em memória por contadores no Postgres, que valem entre instâncias, e fixa um teto por IP (20 perguntas por ciclo de 7 dias). O IP nunca é gravado nem registrado em log em texto puro.

**Scope:**

**Included:**
- Core Scope do PRD: sessão por carregamento de página, ciclo de 2 sessões, 10 perguntas por sessão, 3 perguntas por minuto, bloqueio de 7 dias, mensagens de limite e de bloqueio, contadores no Postgres e IP gravado só como hash.
- Ativação só com `DEMO_MODE=1`. Fora dele, `/api/chat/ask` continua sem sessão e com o limite atual de 10/min do `slowapi`, e `POST /api/chat/session` responde 404.
- Contrato de API do modo demonstração: `POST /api/chat/session` (201 ou 403) e os campos `perguntas_restantes` e `sessao_encerrada` acrescentados à resposta de `/api/chat/ask`, com a ordem de verificações do PRD (403, 410, 429, gancho de F04, busca).
- Recusa de subir com `DEMO_MODE=1` sem `IP_HASH_SECRET`.
- Redação do endereço do cliente no log de acesso do servidor em modo demonstração, e isenção do `slowapi` em `/api/chat/ask` nesse modo (ver Baseline probes).
- Relógio injetável, com um relógio controlável para verificação (Preparation Pattern para os critérios de "relógio avançado 7 dias").
- Estado "Preparando o chat..." no frontend, cartão de bloqueio, avisos de fim de conversa, de conversa expirada (410), de pergunta rápida demais (429) e de chat indisponível (503).
- Ambiente local de demonstração: `docker-compose.demo.yml` e argumento de build `NEXT_PUBLIC_DEMO` no `frontend/Dockerfile`.
- Variáveis novas no `.env.example` e na tabela de variáveis do README (`DEMO_BLOCK_DAYS` e `DEMO_CYCLE_DAYS` sem os valores usados na demo).
- Output contracts (Provides), preparados para os consumidores:
  - Sessão de chat (identificador, hash do IP, perguntas respondidas, texto normalizado da última mensagem) com leitura e registro da última mensagem, para F04.
  - Operação de bloqueio de IP (hash, motivo, `DEMO_BLOCK_DAYS`, encerra a sessão atual) e montagem do corpo de bloqueio, para F04.
  - Registros de bloqueio (hash, motivo `sessoes_esgotadas` ou `entradas_invalidas`, início e fim) na tabela `bloqueio_ip`, para F06.
  - Gancho de classificação de entrada entre o limite por minuto e a busca, que em F03 aceita toda entrada. F04 substitui a implementação.
- Input contracts: nenhum (F03 não tem bloco Consumes).

**Deferred (Full Scope additions, fora do Core):**
- Criação da chave da OpenAI e alteração das variáveis da Vercel, feitas pelo dono do projeto, fora do produto (o plano lista em Prerequisites o que precisa estar definido no deploy).

**Fora do Deferred, entregue na F04:** o indicador "Perguntas restantes nesta conversa: N" na tela do chat (os passos 2 e 3 do Experience que mostram e decrementam o contador), por decisão do dono em 2026-12-14 (`docs/F04-deteccao-de-entradas-invalidas/spec.md` §3, D-23). Esta feature segue sem a tela do contador; o campo `perguntas_restantes` da API continua incluído e é o que a F04 lê.

**Excluded (PRD §7):** captcha, cadastro ou login no chat; identificação por usuário; informar a duração do bloqueio; desbloqueio manual pelo painel; expurgo automático dos registros de sessão, bloqueio e tentativas inválidas.

### Regras de negócio (PRD Capabilities)

- **Identificação do IP:** primeiro endereço do cabeçalho `X-Forwarded-For` recebido pelo backend, sem espaços nas pontas. Sem o cabeçalho, vale o endereço da conexão (`request.client.host`). O valor gravado é `HMAC-SHA256(IP_HASH_SECRET, ip)` em hexadecimal minúsculo de 64 caracteres.
- **Sessão:** identificador UUID v4 gerado no backend. Conta no momento da criação, mesmo sem pergunta. Não expira por tempo. Fica encerrada ao responder a `DEMO_QUESTIONS_PER_SESSION`-ésima pergunta ou quando a operação de bloqueio a encerra.
- **Ciclo:** começa na primeira sessão criada sem ciclo aberto e dura `DEMO_CYCLE_DAYS` dias. Está aberto enquanto `agora < fim`. Ao bloquear o IP, o ciclo aberto é encerrado (`fim = agora`), então a primeira sessão depois do bloqueio sempre abre um ciclo novo com `DEMO_SESSIONS_PER_IP` sessões.
- **Bloqueio:** ativo enquanto `agora < fim`. Criar sessão com o ciclo cheio cria o bloqueio `sessoes_esgotadas` com `inicio = agora` e `fim = agora + DEMO_BLOCK_DAYS`. Tentativas durante o bloqueio respondem 403 e não alteram nada.
- **Perguntas por sessão:** contam as respondidas e as de "não encontrei". Não contam as recusadas por 403, 410 ou 429, nem as que o gancho de F04 classificar como inválidas.
- **Limite por minuto:** no máximo `DEMO_QUESTIONS_PER_MINUTE` mensagens por IP com `enviada_em > agora − 60 s`, somando todas as sessões. Só a mensagem que passa nessa verificação é gravada na janela, então uma mensagem recusada com 429 não prolonga a janela nem consome pergunta.
- **Última mensagem da sessão:** guardada como `normalize_text` (função existente em `app/services/similarity_service.py`) de toda mensagem que passa no limite por minuto. Uma mensagem recusada com 403, 410 ou 429 não altera esse texto.
- **Atomicidade:** criação de sessão e limite por minuto rodam numa transação com `pg_advisory_xact_lock` por hash de IP (chaves separadas para sessão e para mensagens), o que vale entre instâncias e é compatível com o pooler em modo transação do Neon. A reserva da pergunta na sessão é um `UPDATE` condicional atômico.
- **Mensagens:** nenhuma mensagem de bloqueio informa duração ou data. O contato vem de `DEMO_CONTACT_EMAIL`.

### Fluxos de UX (PRD Experience, Core)

1. Ao abrir a página com `NEXT_PUBLIC_DEMO=1`, o campo de pergunta fica desabilitado com o placeholder "Preparando o chat...". O botão "Enviar" e as sugestões também ficam desabilitados. A página chama `POST /api/chat/session` uma única vez. A meta de tempo é de até 2 s, mas ela não é verificada no contrato.
2. Com 201, o campo é liberado com o placeholder atual "Digite sua pergunta...". O indicador do contador na tela não é desta feature: foi entregue na F04, por decisão do dono em 2026-12-14 (ver Deferred).
3. Com 429 numa pergunta, a bolha da pergunta mostra "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo." e o campo volta a ficar habilitado.
4. Na resposta que encerra a sessão, a bolha do bot mostra a resposta e, abaixo das mensagens, aparece o `aviso_encerramento`: o de limite da conversa, ou o de limite da demonstração com o e-mail como link `mailto:`. A digitação fica desabilitada.
5. Com 403 (na criação da sessão ou numa pergunta), o formulário é substituído pelo cartão de bloqueio com a `mensagem` do backend e o `contato` como link `mailto:`.
6. Com 410, aparece "Sua conversa expirou. Recarregue a página para começar uma nova." e a digitação fica desabilitada.
7. Se a criação da sessão falhar com outro status ou erro de rede, aparece "O chat está indisponível no momento. Tente novamente em alguns minutos." e a digitação continua desabilitada.
8. Sem `NEXT_PUBLIC_DEMO=1`, a tela fica como hoje: sem chamada de sessão e com a mensagem atual de 429.

## 2. Architecture Impact

**Affected components:**
- Backend: `backend/app/config.py`, `backend/app/main.py`, `backend/app/api/chat.py`, `backend/app/models/`, `backend/app/repositories/limites_demo_repository.py`, `backend/app/services/limites_demo_service.py`, `backend/app/services/clock.py`, `backend/app/services/client_ip.py`, `backend/app/services/mensagens_demo.py`, `backend/app/services/classificador_entrada.py`, `backend/app/logging_privacy.py`, `backend/alembic/versions/0004_sessoes_e_limites_demo.py`.
- Frontend: `frontend/src/components/domain/chat-window.tsx`, `frontend/src/lib/use-demo-session.ts`, `frontend/src/components/domain/chat-blocked-card.tsx`, `frontend/src/components/domain/contact-message.tsx`, `frontend/src/lib/api.ts`, `frontend/src/types/api.ts`, `frontend/src/app/globals.css`.
- Infra e documentação: `docker-compose.demo.yml`, `frontend/Dockerfile`, `frontend/playwright.config.ts`, `frontend/playwright.demo.config.ts`, `.github/workflows/ci.yml`, `.env.example`, `README.md`.

```mermaid
graph TD
    V[Visitante] --> P["ChatWindow (frontend/src/components/domain/chat-window.tsx)"]
    P --> H["useDemoSession (frontend/src/lib/use-demo-session.ts)"]
    H -->|"POST /api/chat/session"| R["Rotas de chat (backend/app/api/chat.py)"]
    P -->|"POST /api/chat/ask com sessao_id"| R
    R --> IP["client_ip (backend/app/services/client_ip.py)"]
    R --> S["LimitesDemoService (backend/app/services/limites_demo_service.py)"]
    S --> CK["Relógio injetável (backend/app/services/clock.py)"]
    S --> RP["LimitesDemoRepository (backend/app/repositories/limites_demo_repository.py)"]
    RP --> DB[("Postgres: sessao_chat, ciclo_sessao, bloqueio_ip, mensagem_ip")]
    R --> G["Gancho de classificação (backend/app/services/classificador_entrada.py)"]
    R --> CS[ChatService]
    CS --> SIM[SimilarityService]
    F04["F04 (consumidor futuro)"] -.-> S
    F06["F06 (consumidor futuro)"] -.-> DB
```

## 3. Technical Decisions

| Decision | Chosen Approach | Alternative Considered | Trade-off |
|----------|----------------|----------------------|-----------|
| Atomicidade por IP entre instâncias | Transação com `pg_advisory_xact_lock(1, hashtext(ip_hash))` para criação de sessão e `pg_advisory_xact_lock(2, hashtext(ip_hash))` para o limite por minuto; reserva da pergunta por `UPDATE ... WHERE perguntas_respondidas < limite AND encerrada_em IS NULL RETURNING` | Linha por IP com `SELECT ... FOR UPDATE` ou nível `SERIALIZABLE` com nova tentativa | Colisão de `hashtext` só serializa dois IPs sem necessidade. O lock de transação funciona com o pooler em modo transação do Neon, ao contrário do lock de sessão |
| Fonte da hora | Relógio injetável (`Clock`), lido pelo serviço e gravado nas colunas por parâmetro; `SystemClock` (UTC) em produção; `ControllableClock` só por substituição em processo | `now()` do Postgres | Permite verificar os critérios de 7 dias sem esperar. A hora vem da instância, e uma diferença de relógio entre instâncias da Vercel é desprezível para janelas de 60 s e de dias |
| Verificação de `IP_HASH_SECRET` | Na importação de `app/main.py`: registra `IP_HASH_SECRET é obrigatório com DEMO_MODE=1` com `logger.error` e levanta `RuntimeError`. A mesma verificação recusa `DEMO_CONTACT_EMAIL` vazio (`DEMO_CONTACT_EMAIL é obrigatório com DEMO_MODE=1`), checado depois do segredo | `lifespan` do FastAPI | A importação falha em qualquer runtime (uvicorn, Vercel, TestClient). O `lifespan` pode não rodar no runtime Python da Vercel. O probe mostra que o uvicorn sai com código 1 nos dois casos |
| Limite em memória no modo demonstração | `@limiter.limit("10/minute", exempt_when=...)` isenta `/api/chat/ask` com `DEMO_MODE=1`; o limite de F03 no Postgres substitui o do `slowapi` | Manter os dois limites | Com os dois, o 429 do `slowapi` passaria na frente do 403 e do 410 (quebrando a ordem do PRD) e o `slowapi` registraria o IP em log (probe) |
| Privacidade no log | Filtro em `logging.getLogger("uvicorn.access")`, instalado só com `DEMO_MODE=1`, que troca o endereço do cliente por `-` | Desligar o log de acesso no `entrypoint.sh` | O filtro vale para qualquer forma de subir o uvicorn e mantém o resto da linha (método, rota, status) |
| Mensagens de fim de sessão | O backend monta `aviso_encerramento` e `contato` na resposta de `/ask`, como já faz com `mensagem` e `contato` no 403 | O frontend monta os textos a partir de um campo `ultima_sessao` | O texto que depende de `DEMO_CONTACT_EMAIL` fica num lugar só (backend). O frontend só transforma o `contato` em link |
| Modo demonstração no frontend | `process.env.NEXT_PUBLIC_DEMO === "1"` (padrão existente em `demo-banner.tsx` e `login-form.tsx`) | Descobrir em tempo de execução chamando `/api/chat/session` | Exige que frontend e backend da demo tenham as duas variáveis. Em troca, fora do modo demonstração não há nenhuma chamada nem estado de preparação |
| Uma sessão por carga da página (decisão do dono em 09/12/2026) | Cache em módulo em `use-demo-session.ts`: a criação em andamento (a promessa) e o último estado da sessão ficam numa variável do módulo, só em memória. A navegação interna do Next (`<Link>`, `router`) mantém o módulo, então voltar do painel ao chat reaproveita a sessão. Recarregar (F5), abrir uma URL nova ou outra aba recria o módulo e abre outra sessão. O histórico de mensagens não é guardado: a janela volta vazia, com a mesma sessão | Efeito protegido por `useRef`, com o identificador só em estado React | O `useRef` abria uma sessão por montagem da janela: quem alterna entre chat e painel gastaria uma sessão por volta e seria bloqueado na 2ª volta ("Riscos registrados"). O PRD §6 F03 ("abrir, recarregar com F5, voltar depois") é lido como carga da página, e "voltar depois" como voltar ao site mais tarde. A promessa compartilhada também cobre a dupla execução de efeitos do `StrictMode` |
| Corpo de erro no frontend | `ApiError` passa a guardar o corpo (`body`), e o 403 é lido como `{bloqueado, mensagem, contato}` | Ler o corpo em cada chamada | Mantém a convenção de diferenciar por `status` (ARQUITETURA.md) e dá acesso ao corpo de bloqueio |

**Changes from the previous version:** a versão anterior é a primeira geração desta pasta, em 04/12/2026.

| Previous choice | New choice | Input that changed it |
|-----------------|-----------|-----------------------|
| `sessao_id` fora do formato UUID respondia 410, validado na rota (Assumption 11, `API-CONTRACT-04`) | O campo passa a ser `UUID \| None` no modelo do corpo, e um valor fora do formato recebe o 422 padrão do FastAPI, antes das verificações de F03 | Decisão do dono do projeto em 04/12/2026 |
| `DEMO_CONTACT_EMAIL` vazio era aceito, e a mensagem de bloqueio terminava em "escreva para ." | Com `DEMO_MODE=1`, o backend não sobe com o contato vazio ou só de espaços, como com `IP_HASH_SECRET` | Achado 3 da revisão da PR #43; decisão do dono em 10/12/2026 |
| Os ids de `ciclo_sessao`, `bloqueio_ip` e `mensagem_ip` usavam `Identity` na migration 0004, e os modelos não: o `alembic check` acusava divergência | A migration 0004 usa `primary_key=True` sem `Identity`, como as migrations 0001 a 0003, e `test_migracoes_pg.py` confere as tabelas da F03 com o `alembic check` | Achado 2 da revisão da PR #43; decisão do dono em 10/12/2026 |
| Os testes com Postgres real apagavam o schema de qualquer banco em host local | O nome do banco de `TEST_DATABASE_URL` também precisa conter `test` (critério substituído na linha seguinte) | Achado 4 da revisão da PR #43; decisão do dono em 10/12/2026 |
| A guarda aceitava `test` em qualquer ponto do nome (`latest_prod` passava) e lia o host com `urlsplit`, sem olhar a query: `?host=` e `?database=` trocavam o destino da conexão | O nome do banco precisa ter `test`, `tests`, `teste` ou `testes` como palavra, separada por `_`, `-` ou outro sinal (`faq_test`). A URL é lida com o `make_url` do SQLAlchemy e é recusada se tiver qualquer parâmetro na query | Achados 1 e 2 da revisão do commit d694a9d, corrigidos na mesma entrega (Regra 13), em 10/12/2026 |
| Os riscos do `X-Forwarded-For` na Vercel ficavam em aberto, e o de falsificação afirmava que "a Vercel documenta que sobrescreve" o cabeçalho | Os dois riscos citam o que a documentação diz de fato e registram o teste na demo publicada: o backend recebe o IP real do visitante, e cabeçalhos forjados não chegam | Documentação da Vercel e teste com a rota temporária do PR #31, em 04/12/2026 (ver Riscos registrados e Baseline probes) |

### Assumptions and Decisions (Auto-Accept Policy)

Cada item abaixo é uma decisão que o PRD não fixou. Entre parênteses está a linha da Auto-Accept Policy que a produziu. Todas podem ser revistas pelo dono do projeto.

1. **Escopo Core only** (Scope). O indicador "Perguntas restantes nesta conversa: N" ficou em Deferred nesta feature e foi entregue na F04, por decisão do dono em 2026-12-14 (`docs/F04-deteccao-de-entradas-invalidas/spec.md` §3, D-23). O campo `perguntas_restantes` da API continua.
2. **Corpo do 429 do modo demonstração** é `{"detail": "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo."}`, o mesmo texto da bolha (Partial PRD specifications).
3. **Corpo do 410** é `{"detail": "Sua conversa expirou. Recarregue a página para começar uma nova."}` e o **do 503** é `{"detail": "O chat está indisponível no momento. Tente novamente em alguns minutos."}` (Partial PRD specifications).
4. **Campos extras na resposta de `/ask` no modo demonstração:** `aviso_encerramento` (texto ou `null`) e `contato` (e-mail ou `null`, preenchido só quando a sessão encerrada era a última disponível). "Ainda tem sessão no ciclo" significa que uma criação de sessão naquele momento seria aceita: sem bloqueio ativo e com ciclo expirado, ausente ou com vaga (Technical decisions with a clear recommendation).
5. **O número do aviso de limite da conversa** vem de `DEMO_QUESTIONS_PER_SESSION`. Com o padrão 10, o texto é o do PRD (Partial PRD specifications).
6. **Uma mensagem recusada com 429 não entra na janela** e não altera a última mensagem da sessão. Assim, reenviar a mesma pergunta depois de esperar não vira `repetida` em F04 (Partial PRD specifications).
7. **Limites de tempo inclusivos no fim:** bloqueio e ciclo estão ativos enquanto `agora < fim`. Exatamente 7 dias depois do início, a próxima sessão é aceita, como pedem os critérios de aceite (Partial PRD specifications).
8. **Ao bloquear (por qualquer motivo), o ciclo aberto do IP é encerrado**, para que o fim do bloqueio sempre abra um ciclo novo com 2 sessões, mesmo com `DEMO_BLOCK_DAYS` menor que o resto do ciclo (Technical decisions with a clear recommendation).
9. **Sessões não expiram por tempo.** Só encerram pelo limite de perguntas ou pela operação de bloqueio (Partial PRD specifications).
10. **`POST /api/chat/session` responde 404 com `DEMO_MODE` desligado**, como o endpoint de restauração de F07 (Technical decisions with a clear recommendation).
11. **`sessao_id` fora do formato UUID recebe o 422 padrão do FastAPI.** O campo é `UUID | None` no modelo do corpo, então a validação acontece antes da rota e antes das verificações de F03, como a de `pergunta` (item 12). Um `sessao_id` ausente ou `null` passa pela validação e cai no 410. O PRD manda 410 para um `sessao_id` "inexistente, forjado ou criado por outro IP". Aqui, "forjado" significa um UUID bem formado que o servidor não emitiu (decisão do dono do projeto em 04/12/2026).
12. **A validação do corpo (422 de pergunta vazia ou com mais de 1.000 caracteres) continua antes das verificações de F03**, porque o FastAPI valida o corpo antes de executar a rota (No codebase patterns found → comportamento atual mantido).
13. **Banco indisponível em `/ask` no modo demonstração** continua no handler global (500). Só a criação de sessão tem 503, como o PRD pede (Partial PRD specifications).
14. **Erros que viram 503 na criação de sessão:** `sqlalchemy.exc.SQLAlchemyError`, `OSError` e `TimeoutError`. O probe mostrou que o asyncpg levanta `ConnectionRefusedError` (um `OSError`) sem embrulho do SQLAlchemy (Technical decisions with a clear recommendation).
15. **`IP_HASH_SECRET` só com espaços conta como vazia** (Partial PRD specifications).
16. **Valores de teste:** `IP_HASH_SECRET=f03-segredo-de-teste`, IPs de documentação `203.0.113.7` e `198.51.100.9` (RFC 5737), `T0 = 2026-12-04T12:00:00Z` e `SIMILARITY_BACKEND=fuzzy` com `SIMILARITY_THRESHOLD=0.55` (valores do `.env.example`), para nenhum teste chamar a OpenAI (Greenfield / no convention found → padrão da stack).
17. **Convenções de Prerequisites:** o projeto não tem pasta de fixtures nem contratos anteriores. O estado persistente vem das migrations e do seed existente (`python -m scripts.seed_faq`), a configuração vem de variáveis de ambiente lidas pelo `Settings` e os mocks de frontend seguem `vi.mock("@/lib/api")`. F03 não tem Static inputs (No codebase patterns found → convenção existente).
18. **Testes com Postgres real:** os testes de atomicidade e de relógio precisam de Postgres. Ficam em `backend/tests/integration/`, marcados com `postgres` e pulados sem `TEST_DATABASE_URL`. O job `backend` do CI ganha um serviço `pgvector/pgvector:pg16` e a variável `TEST_DATABASE_URL`. Como os testes apagam o schema, a URL precisa apontar para um host local e para um banco com `test` como palavra no nome (como `faq_test`), sem parâmetros na query. Isso diverge da convenção de testes só com mocks (ARQUITETURA.md), porque concorrência não se verifica com mocks (Feature requires new technology → auto-confirmado e documentado).
19. **Teste de navegador do modo demonstração fora do CI:** `frontend/e2e/demo/` roda com `playwright.demo.config.ts` contra a stack `docker-compose.demo.yml`. O `playwright.config.ts` padrão ignora `demo/`, então o job `e2e` atual não muda (Technical decisions with a clear recommendation).
20. **Superfícies do contrato:** Service (consumidores F04 e F06 nomeados na Seção 8 do PRD), HTTP API, CLI (subida do backend), UI, E2E e a extensão Deploy (código `DEP` nos IDs, verificação manual depois do deploy) para o critério da demo publicada (Contract surface set ambiguous → todas as superfícies com sinal no PRD).
21. **Quality gates incluídos automaticamente** (Quality gates clarification → detected gates), detectados em `.github/workflows/ci.yml`, `backend/pyproject.toml`, `backend/requirements.txt` e `frontend/package.json`: `ruff check .`, `ruff format --check .`, `mypy .`, `pytest -v` (backend); `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build` (frontend); `npx playwright test` com a stack padrão (e2e). Não existe script que agregue os gates.
22. **Migration `0004`** (`down_revision = "0003"`): quando a F03 foi implementada, a cadeia já ia até a `0003`. Se outra feature da mesma onda criar uma `0004` antes, a cadeia é refeita no merge (Multiple conflicting patterns → mais recente).

**Riscos registrados:**
- **Cabeçalho `X-Forwarded-For` na Vercel (verificado em 04/12/2026 numa rede; DEP-NETWORKS-01 confere duas redes no deploy):** o PRD fixa o primeiro endereço do `X-Forwarded-For`. A documentação da Vercel não resolvia se o rewrite do Next entrega ao backend o IP do visitante ou um IP da própria infraestrutura:
  - a página de rewrites (https://vercel.com/docs/routing/rewrites) diz que "Vercel forwards request headers that identify the original visitor to your external origin";
  - a página de cabeçalhos (https://vercel.com/docs/headers/request-headers) diz: "If you are trying to use Vercel behind a proxy, we currently overwrite the X-Forwarded-For header and do not forward external IPs";
  - nenhuma das duas trata do caso da demo, em que a origem externa é outro projeto da Vercel.

  Uma rota temporária de diagnóstico (`GET /api/diag/ip`, PR #31, a ser removida depois do teste) mostrou que, pelo frontend, o backend recebe o IP público do visitante como único endereço do `x-forwarded-for`, igual ao `x-real-ip`, ao `x-vercel-forwarded-for` e a `request.client.host`, com `x-forwarded-host: faq-chatbot-psi.vercel.app` (ver Baseline probes). A premissa do PRD vale.
- **Falsificação do cabeçalho (verificado em 04/12/2026):** `X-Forwarded-For`, `X-Real-IP` e `X-Vercel-Forwarded-For` forjados com `203.0.113.7` não chegaram ao backend, nem pelo frontend nem na chamada direta ao backend: a Vercel os substituiu pelo IP real. No `docker compose` local, o cabeçalho é confiado como chega.
- **Logs da plataforma:** "linha de log" foi interpretada como a saída do processo do backend (logs da aplicação e do servidor). Os logs de requisição da própria Vercel ficam fora do produto e não foram sondados.
- Nenhum limite numérico do contrato tem folga abaixo de 20% (o contrato não afirma limites de tempo).
- **Volta do painel ao chat consome sessões (registrado em 08/12/2026; resolvido pelo dono em 09/12/2026 com a opção 1, já refletida na decisão "Uma sessão por carga da página", no plano e nos itens `UI-SESSION-05`, `UI-SESSION-06` e `E2E-SESSION-04` do contrato):**
  - Desde as PRs #37 e #39, a tela de login e a barra do painel têm o link "Voltar ao chat", e quem ainda tem sessão de admin vai direto do "Painel interno" ao painel. Os links são navegação do Next (`<Link>`), sem recarregar a página, mas a página `/` monta de novo.
  - Com a decisão anterior (identificador só em estado React, cache em módulo descartado), cada volta ao chat abriria uma sessão nova. Quem avalia a demo e alterna entre chat e painel gasta uma sessão por volta. Com 2 sessões por ciclo, a segunda volta já é a 3ª criação, que bloqueia o IP por `DEMO_BLOCK_DAYS`.
  - O PRD §6 F03 diz: "Cada carregamento da página do chat (abrir, recarregar com F5, voltar depois) chama `POST /api/chat/session`". "Voltar depois" é ambíguo: pode ser voltar ao site mais tarde ou voltar pela navegação interna. Opções:
    1. Guardar o identificador em módulo, a alternativa então descartada na tabela (a escolhida). A sessão sobrevive à navegação interna e só uma carga completa (F5, URL nova) abre outra. Muda a decisão "Uma sessão por carregamento", e o contrato precisa de um item E2E novo que cubra a volta do painel, ao lado de `E2E-SESSION-01` a `03`. O `UI-SESSION-03` só cobre a dupla execução do `StrictMode`.
    2. Manter a decisão e aceitar o consumo, avisando no painel que voltar ao chat abre uma conversa nova. A carga inicial usa a 1ª sessão, a 1ª volta usa a 2ª e última do ciclo, e a 2ª volta bloqueia o IP. Então o aviso precisa aparecer antes da 1ª volta.
    3. Não contar sessão para quem tem sessão de admin válida. Muda a regra do PRD §6 F03 e passa pela regeneração do PRD. Risco: o login da demo é aberto. O formulário já traz `admin@demo.test` e o código vem na resposta (`codigo_demo`), então qualquer visitante teria uma sessão de admin em dois cliques e escaparia do limite de sessões por IP e do bloqueio, deixando a cota da OpenAI sem teto por IP. Só valeria com o login da demo restrito.

### Baseline probes

Ambiente dos probes: Python 3.11 com `backend/requirements.txt` instalado (como no job `backend` do CI) e `frontend/node_modules` instalado com `npm ci`. Os scripts Python rodam a partir de `backend/`, porque o `Settings` lê o `.env` do diretório atual, e definem as variáveis de que precisam. Os probes de backend foram executados com `PYTHONDONTWRITEBYTECODE=1` e o de pytest com `-p no:cacheprovider`, para não gravar arquivos no repositório. O de vitest roda com `--no-cache` pelo mesmo motivo.

| Item | Claim | Command | Observed (copied) | Verdict |
|------|-------|---------|-------------------|---------|
| API-ACTIVATION-01, API-ACTIVATION-02, API-ACTIVATION-03 | Sem `DEMO_MODE`, `/api/chat/ask` sem `sessao_id` responde 200 com exatamente 5 chaves, a 11ª pergunta no minuto responde 429 com o `detail` atual e `POST /api/chat/session` responde 404 | `cd backend && PYTHONUTF8=1 python f03_probe_nodemo.py` | `10 primeiras (sem sessao_id): [200, 200, 200, 200, 200, 200, 200, 200, 200, 200]` / `chaves da resposta: ['categoria', 'faq_item_id', 'resposta', 'score', 'sem_resposta']` / `11a: 429 {'detail': 'Muitas requisições. Tente novamente em instantes.'}` / `POST /api/chat/session hoje: 404` | holds |
| API-ACTIVATION-01, API-ACTIVATION-02 | Testes atuais da rota de chat (resposta sem sessão e 429 na 11ª) passam | `cd backend && pytest tests/test_chat.py -v -p no:cacheprovider` | `test_ask_com_match_retorna_200_e_resposta PASSED` ... `test_ask_acima_do_limite_retorna_429 PASSED` / `5 passed, 1 warning in 0.13s` | holds |
| API-ACTIVATION-01, API-QUESTIONS-01..05, API-MINUTE-01..04, API-CONTRACT-07, API-ATOMIC-02, SVC-SESSION-01, SVC-SESSION-02, E2E-PRIVACY-01 (precondição) | A busca `fuzzy` atual com `SIMILARITY_THRESHOLD=0.55` sobre o seed conclui sem erro para as perguntas literais Q1–Q11 e "Como Cancelo minha CONTA?", e responde "não encontrei" para "Qual a velocidade de rotação de Júpiter?" | `cd backend && PYTHONUTF8=1 python f03_probe_values.py` | `seed items: 50` / `search ok \| Como recupero minha senha? -> item 2 score 1.00` ... `search ok \| Existe suporte por telefone? -> item 29 score 1.00` / `search ok \| Qual a velocidade de rotação de Júpiter? -> sem_resposta` / `search ok \| Como Cancelo minha CONTA? -> item 3 score 1.00` | holds |
| API-SESSION-01, API-SESSION-03, API-BLOCK-04, SVC-BLOCK-01, SVC-SESSION-01, E2E-PRIVACY-01 (valor derivado) | `HMAC-SHA256("f03-segredo-de-teste", ip)` em hexadecimal para os IPs de teste | `cd backend && PYTHONUTF8=1 python f03_probe_values.py` | `hmac[203.0.113.7] = b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805 (len=64)` / `hmac[198.51.100.9] = 55270e048aacfcb69f2e70965853351ead0b1bcd0b30ed8090cbd01b9112b693 (len=64)` | holds (valor derivado) |
| SVC-SESSION-01, API-MINUTE-01 (valor derivado) | `normalize_text` atual de "Como Cancelo minha CONTA?" e de "Como falo com um atendente humano?" | `cd backend && PYTHONUTF8=1 python f03_probe_values.py` | `normalize[Como Cancelo minha CONTA?] = 'como cancelo minha conta'` / `normalize[Como falo com um atendente humano?] = 'como falo com um atendente humano'` | holds (valor derivado) |
| E2E-PRIVACY-01, API-SESSION-01 | Nenhuma tabela atual tem coluna que guarde o endereço do cliente | `cd backend && PYTHONUTF8=1 python f03_probe_values.py` | `table categoria ['id', 'nome', 'slug']` / `table faq_item ['id', 'categoria_id', 'pergunta', 'resposta', 'ativo', 'embedding', 'criado_em', 'atualizado_em']` / `table interacao ['id', 'pergunta_usuario', 'faq_item_id', 'categoria_id', 'score_similaridade', 'sem_resposta', 'embedding', 'criado_em']` | holds (as tabelas novas são de F03 e guardam só o hash, com `CHECK` de formato) |
| E2E-PRIVACY-01 | Com `DEMO_MODE=1`, a saída de log do backend não contém o IP do visitante | `cd backend && PYTHONUTF8=1 python f03_probe_logs.py` | `11x POST /api/chat/ask -> [500, 500, 500, 500, 500, 500, 500, 500, 500, 500, 429]` / `linhas de log com 203.0.113.7: 13` / `por logger: {'uvicorn.access': 12, 'slowapi': 1}` / `slowapi: ratelimit 10 per 1 minute (203.0.113.7) exceeded at endpoint: /api/chat/ask` | changed-by-feature (filtro de redação do log de acesso do uvicorn com `DEMO_MODE=1`, em `backend/app/logging_privacy.py`, instalado por `backend/app/main.py`; isenção do `slowapi` em `/api/chat/ask` com `DEMO_MODE=1`, em `backend/app/api/chat.py`) |
| CLI-STARTUP-01, CLI-STARTUP-02 | Com `DEMO_MODE=1` e `IP_HASH_SECRET` vazia, o backend não sobe | `cd backend && PYTHONUTF8=1 python f03_probe_startup.py` | `app real hoje, DEMO_MODE=1 e IP_HASH_SECRET vazia: startup ok, /health -> 200` | changed-by-feature (`validate_demo_settings` em `backend/app/config.py`, chamada na importação de `backend/app/main.py`) |
| CLI-STARTUP-01, CLI-STARTUP-02 | Uvicorn 0.34.0: um app que registra um erro e levanta exceção na importação ou no startup faz o processo sair com código diferente de 0, a mensagem aparece no stderr e "Uvicorn running" nunca aparece | `cd backend && PYTHONUTF8=1 python f03_probe_startup.py` | `f03_fake_import: exit=1 mensagem_no_stderr=True 'Uvicorn running' no stderr=False` / `f03_fake_lifespan: exit=3 mensagem_no_stderr=True 'Uvicorn running' no stderr=False` | holds |
| API-SESSION-05, API-SESSION-06 (precondição) | Com o banco inacessível, o app importa normalmente e a primeira consulta levanta exceção | `cd backend && PYTHONUTF8=1 python f03_probe_db_down.py` | `import de app.main com banco inacessível: ok` / `consulta levantou: ['builtins.ConnectionRefusedError', 'builtins.ConnectionError', 'builtins.OSError', 'builtins.Exception']` | holds (a rota captura `OSError` além de `SQLAlchemyError`) |
| UI-ACTIVATION-01, UI-ACTIVATION-02, UI-ACTIVATION-03 | Sem `NEXT_PUBLIC_DEMO`, o campo começa habilitado, a pergunta vai com `{pergunta}` e o 429 mostra "Muitas perguntas em pouco tempo. Aguarde um instante antes de tentar de novo." na bolha | `cd frontend && npx vitest run --no-cache src/components/domain/chat-window.test.tsx` | `✓ src/components/domain/chat-window.test.tsx (10 tests)` / `✓ ChatWindow > mostra mensagem específica de rate limit no toast e na bolha quando a API retorna 429` / `Tests  10 passed (10)` | holds |
| UI-ACTIVATION-01, E2E-ACTIVATION-01 | Hoje o frontend não faz nenhuma chamada a `/api/chat/session` | `grep -rn "chat/session" frontend/src` | nenhuma linha (código de saída 1) | holds (com F03, a chamada só existe no hook `useDemoSession`, ativo apenas com `NEXT_PUBLIC_DEMO=1`) |
| API-CONTRACT-04 | Com `sessao_id: UUID \| None` acrescentado ao `ChatAskRequest` atual, o FastAPI instalado devolve 422 com `loc` `["body", "sessao_id"]` para um valor fora do formato UUID, sem executar a rota, e aceita `sessao_id` ausente ou `null` | `cd backend && PYTHONUTF8=1 python f03_probe_uuid.py` | `fastapi 0.115.6 / pydantic 2.10.4` / `malformado: 422 rota_executada=False [(['body', 'sessao_id'], 'uuid_parsing')]` / `numero: 422 rota_executada=False [(['body', 'sessao_id'], 'uuid_type')]` / `ausente: 200 rota_executada=True {'sessao_id': None}` / `null: 200 rota_executada=True {'sessao_id': None}` / `uuid_v4: 200 rota_executada=True {'sessao_id': '3f2b8c1e-9d4a-4e7b-8a6c-1b2d3e4f5a60'}` | holds |
| E2E-ACTIVATION-01 | Na stack padrão, a 11ª pergunta pelo navegador mostra "Aguarde um instante" na bolha (e2e atual) | `gh run view 46091230423 --json headSha,jobs -q '.headSha[0:7], (.jobs[] \| "\(.name): \(.conclusion)")'` | `f92247c` / `e2e (docker compose + playwright): success` / `backend (lint + typecheck + test): success` / `frontend (lint + typecheck + test + build): success`. No log do job e2e: `[9/9] [chromium] › e2e/zz-chat-rate-limit.spec.ts:6:5 › estourar o rate limit do chat mostra erro específico de 429 na bolha da pergunta` / `9 passed (9.0s)` | holds (execução do CI na `master`, em `f92247c`, o mesmo commit desta geração, em 28/11/2026) |
| DEP-NETWORKS-01 (precondição) | Pelo rewrite do frontend na Vercel, o backend recebe o IP público do visitante como primeiro endereço do `X-Forwarded-For`, e cabeçalhos de origem forjados pelo cliente não chegam ao backend | `python -I probe_f03_diag_ip.py` (só enquanto a rota temporária do PR #31 estiver publicada; IP público mascarado como `<SEU_IP>`) | `via frontend, sem cabeçalhos extras: x-forwarded-for=<SEU_IP> \| x-real-ip=<SEU_IP> \| x-vercel-forwarded-for=<SEU_IP> \| x-forwarded-host=faq-chatbot-psi.vercel.app \| client_host=<SEU_IP>` / `direto no backend, sem cabeçalhos extras: x-forwarded-for=<SEU_IP> \| ... \| x-forwarded-host=faq-chatbot-api.vercel.app \| client_host=<SEU_IP>` / `via frontend, com cabeçalhos forjados (203.0.113.7): x-forwarded-for=<SEU_IP> \| x-real-ip=<SEU_IP> \| x-vercel-forwarded-for=<SEU_IP> \| x-forwarded-host=faq-chatbot-psi.vercel.app \| client_host=<SEU_IP>` / `direto no backend, com cabeçalhos forjados (203.0.113.7): x-forwarded-for=<SEU_IP> \| ... \| client_host=<SEU_IP>` | holds (uma rede, em 04/12/2026) |
| DEP-NETWORKS-01 | Duas redes diferentes recebem ciclos independentes na demo publicada | n/a (verificação manual na demo publicada, com a F03 implantada) | não executado | unprobed (exige a F03 publicada e um segundo aparelho em outra rede; a precondição acima vale) |

`backend/f03_probe_values.py`
```python
"""Probe F03: valores derivados e precondições sobre código que já existe (roda de backend/)."""

import asyncio
import hashlib
import hmac
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.getcwd())
os.environ["SIMILARITY_BACKEND"] = "fuzzy"
os.environ["SIMILARITY_THRESHOLD"] = "0.55"

from app.models import Base  # noqa: E402
from app.services.similarity_service import FuzzySimilarityService, normalize_text  # noqa: E402
from scripts.seed_faq import SEED  # noqa: E402

# 1) HMAC-SHA256(IP_HASH_SECRET, ip) em hexadecimal, com os valores de teste do contrato
for ip in ("203.0.113.7", "198.51.100.9"):
    digest = hmac.new(b"f03-segredo-de-teste", ip.encode(), hashlib.sha256).hexdigest()
    print(f"hmac[{ip}] = {digest} (len={len(digest)})")

# 2) Texto normalizado pela função que já existe
for texto in ("Como Cancelo minha CONTA?", "Como falo com um atendente humano?"):
    print(f"normalize[{texto}] =", repr(normalize_text(texto)))

# 3) Colunas das tabelas atuais (nenhuma guarda endereço de cliente)
for table in Base.metadata.sorted_tables:
    print("table", table.name, [c.name for c in table.columns])


# 4) A busca fuzzy atual conclui sem erro para as perguntas literais dos itens do contrato
class FakeRepo:
    def __init__(self) -> None:
        self.items = []
        next_id = 1
        for cat_id, (_slug, nome, itens) in enumerate(SEED, start=1):
            for pergunta, resposta in itens:
                self.items.append(
                    SimpleNamespace(
                        id=next_id,
                        categoria_id=cat_id,
                        pergunta=pergunta,
                        resposta=resposta,
                        categoria=SimpleNamespace(nome=nome),
                    )
                )
                next_id += 1

    async def list_all(self, only_active: bool = True):
        return self.items


PERGUNTAS = [
    "Como recupero minha senha?",
    "Quais formas de pagamento são aceitas?",
    "Como falo com um atendente humano?",
    "Qual o prazo de entrega?",
    "Como cancelo minha conta?",
    "Como rastreio meu pedido?",
    "Posso parcelar minha compra?",
    "Como reporto um bug?",
    "Qual o horário de atendimento?",
    "Qual a velocidade de rotação de Júpiter?",
    "Como solicito reembolso?",
    "Existe suporte por telefone?",
    "Como Cancelo minha CONTA?",
]


async def main() -> None:
    service = FuzzySimilarityService()
    repo = FakeRepo()
    print("seed items:", len(repo.items))
    for pergunta in PERGUNTAS:
        match = await service.find_best_match(pergunta, repo)  # type: ignore[arg-type]
        if match is None:
            print(f"search ok | {pergunta} -> sem_resposta")
        else:
            print(f"search ok | {pergunta} -> item {match.faq_item_id} score {match.score:.2f}")


asyncio.run(main())
```

`backend/f03_probe_nodemo.py`
```python
"""Probe F03: comportamento atual de /api/chat/ask sem DEMO_MODE (roda de backend/)."""

import os
import sys
from unittest.mock import AsyncMock

sys.path.insert(0, os.getcwd())
os.environ.pop("DEMO_MODE", None)

from fastapi.testclient import TestClient  # noqa: E402

from app.api.chat import get_chat_service  # noqa: E402
from app.main import app  # noqa: E402
from app.rate_limit import limiter  # noqa: E402
from app.services.chat_service import ChatResponse  # noqa: E402

service = AsyncMock()
service.ask.return_value = ChatResponse(
    resposta="ok", faq_item_id=1, categoria="Conta", sem_resposta=False, score=0.9
)
app.dependency_overrides[get_chat_service] = lambda: service
limiter.reset()
client = TestClient(app)

statuses = []
for i in range(10):
    r = client.post("/api/chat/ask", json={"pergunta": f"Como recupero minha senha {i}?"})
    statuses.append(r.status_code)
print("10 primeiras (sem sessao_id):", statuses)
print("chaves da resposta:", sorted(r.json().keys()))
r11 = client.post("/api/chat/ask", json={"pergunta": "Como recupero minha senha 10?"})
print("11a:", r11.status_code, r11.json())
r_session = client.post("/api/chat/session")
print("POST /api/chat/session hoje:", r_session.status_code)
```

`backend/f03_probe_logs.py`
```python
"""Probe F03: o IP aparece em texto puro nos logs do backend hoje? (roda de backend/)

Sobe o app real (DEMO_MODE=1) no uvicorn, numa porta efêmera de 127.0.0.1, com o banco
apontando para uma porta fechada, e envia requisições com X-Forwarded-For: 203.0.113.7.
"""

import logging
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.getcwd())
os.environ["DEMO_MODE"] = "1"
os.environ["IP_HASH_SECRET"] = "f03-segredo-de-teste"
os.environ["JWT_SECRET_KEY"] = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"  # exigido com DEMO_MODE=1 desde a PR #40
os.environ["DATABASE_URL"] = "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/faq_chatbot"
os.environ["SIMILARITY_BACKEND"] = "fuzzy"

import uvicorn  # noqa: E402

IP = "203.0.113.7"
captured: list[str] = []


class Capture(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        captured.append(f"{record.name}: {record.getMessage()}")


sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]
config = uvicorn.Config("app.main:app", log_level="info")
server = uvicorn.Server(config)
for name in ("uvicorn.access", "uvicorn.error", ""):
    logging.getLogger(name).addHandler(Capture())
thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
thread.start()
while not server.started:
    time.sleep(0.05)


def call(method: str, path: str, body: bytes | None = None) -> int:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=body,
        method=method,
        headers={"X-Forwarded-For": IP, "Content-Type": "application/json"},
    )
    try:
        return urllib.request.urlopen(req, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


print("GET /health ->", call("GET", "/health"))
codes = [call("POST", "/api/chat/ask", b'{"pergunta": "Como recupero minha senha?"}') for _ in range(11)]
print("11x POST /api/chat/ask ->", codes)
server.should_exit = True
thread.join(timeout=10)
hits = [line for line in captured if IP in line]
print(f"linhas de log com {IP}: {len(hits)}")
by_logger: dict[str, int] = {}
for line in hits:
    by_logger[line.split(":", 1)[0]] = by_logger.get(line.split(":", 1)[0], 0) + 1
print("por logger:", by_logger)
for line in hits:
    if not line.startswith("uvicorn.access"):
        print("  ", line)
```

`backend/f03_probe_startup.py`
```python
"""Probe F03: o backend recusa subir com DEMO_MODE=1 e IP_HASH_SECRET vazia? E como o uvicorn
se comporta quando o app registra um erro e levanta exceção no import ou no startup (roda de backend/)."""

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.getcwd())
os.environ["DEMO_MODE"] = "1"
os.environ["IP_HASH_SECRET"] = ""
os.environ["JWT_SECRET_KEY"] = "f03-jwt-segredo-de-teste-com-mais-de-32-caracteres"  # exigido com DEMO_MODE=1 desde a PR #40
os.environ["DATABASE_URL"] = "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/faq_chatbot"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

with TestClient(app) as client:
    print("app real hoje, DEMO_MODE=1 e IP_HASH_SECRET vazia: startup ok, /health ->", client.get("/health").status_code)

MSG = "IP_HASH_SECRET é obrigatório com DEMO_MODE=1"
FAKE_IMPORT = f"""
import logging
logging.getLogger("app.main").error({MSG!r})
raise RuntimeError({MSG!r})
"""
FAKE_LIFESPAN = f"""
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI

@asynccontextmanager
async def lifespan(app):
    logging.getLogger("app.main").error({MSG!r})
    raise RuntimeError({MSG!r})
    yield

app = FastAPI(lifespan=lifespan)
"""
tmp = tempfile.mkdtemp()
for name, source in (("f03_fake_import", FAKE_IMPORT), ("f03_fake_lifespan", FAKE_LIFESPAN)):
    with open(os.path.join(tmp, f"{name}.py"), "w", encoding="utf-8") as f:
        f.write(source)
    proc = subprocess.run(
        [sys.executable, "-m", "uvicorn", f"{name}:app", "--app-dir", tmp, "--port", "0"],
        capture_output=True,
        timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    stderr = proc.stderr.decode("utf-8", "replace")
    print(f"{name}: exit={proc.returncode} mensagem_no_stderr={MSG in stderr} 'Uvicorn running' no stderr={'Uvicorn running' in stderr}")
```

`backend/f03_probe_db_down.py`
```python
"""Probe F03: com o banco inacessível, o app importa e a primeira consulta levanta qual exceção? (roda de backend/)"""

import asyncio
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ["DATABASE_URL"] = "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/faq_chatbot"

from sqlalchemy import text  # noqa: E402

import app.main  # noqa: E402, F401
from app.db import async_session_maker  # noqa: E402

print("import de app.main com banco inacessível: ok")


async def main() -> None:
    try:
        async with async_session_maker() as session:
            await session.execute(text("select 1"))
        print("consulta: ok (inesperado)")
    except Exception as exc:  # noqa: BLE001
        mro = [cls.__module__ + "." + cls.__name__ for cls in type(exc).__mro__[:4]]
        print("consulta levantou:", mro)


asyncio.run(main())
```

`backend/f03_probe_uuid.py`
```python
"""Probe F03: com `sessao_id: UUID | None` no corpo de /ask, o FastAPI instalado devolve o 422
padrão para um valor fora do formato UUID, antes de executar a rota? (roda de backend/)

Usa o `ChatAskRequest` real e acrescenta o campo como F03 vai acrescentar. A rota do probe só
conta quantas vezes foi executada; nenhuma rede, banco ou OpenAI é usada.
"""

import os
import uuid

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/faq_chatbot")

import fastapi
import pydantic
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.chat import ChatAskRequest


class ChatAskRequestF03(ChatAskRequest):
    sessao_id: uuid.UUID | None = None


app = FastAPI()
execucoes = {"n": 0}


@app.post("/api/chat/ask")
async def ask(body: ChatAskRequestF03) -> dict[str, str | None]:
    execucoes["n"] += 1
    return {"sessao_id": str(body.sessao_id) if body.sessao_id else None}


client = TestClient(app)
print(f"fastapi {fastapi.__version__} / pydantic {pydantic.VERSION}")
casos = [
    ("malformado", {"pergunta": "Como recupero minha senha?", "sessao_id": "nao-e-um-uuid"}),
    ("numero", {"pergunta": "Como recupero minha senha?", "sessao_id": 12345}),
    ("ausente", {"pergunta": "Como recupero minha senha?"}),
    ("null", {"pergunta": "Como recupero minha senha?", "sessao_id": None}),
    ("uuid_v4", {"pergunta": "Como recupero minha senha?", "sessao_id": "3f2b8c1e-9d4a-4e7b-8a6c-1b2d3e4f5a60"}),
]
for nome, corpo in casos:
    antes = execucoes["n"]
    r = client.post("/api/chat/ask", json=corpo)
    detalhe = r.json().get("detail")
    resumo = [(d["loc"], d["type"]) for d in detalhe] if isinstance(detalhe, list) else r.json()
    print(f"{nome}: {r.status_code} rota_executada={execucoes['n'] > antes} {resumo}")
```

`probe_f03_diag_ip.py` (colocado na raiz do repositório)
```python
"""Probe F03: na demo publicada, o backend recebe o IP do visitante pelo rewrite do frontend, e um
X-Forwarded-For forjado pelo cliente chega ao backend?

Só funciona enquanto a rota temporária `GET /api/diag/ip` (PR #31) estiver publicada. Usa só a
biblioteca padrão (`python -I probe_f03_diag_ip.py`). O IP público da rede é mascarado na saída.
"""

import json
import urllib.request


def get(url: str, headers: dict[str, str] | None = None) -> str:
    h = {"User-Agent": "diag-check", **(headers or {})}
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=20) as r:
        return r.read().decode()


publico = get("https://api.ipify.org").strip()
forjado = {"X-Forwarded-For": "203.0.113.7", "X-Real-IP": "203.0.113.7", "X-Vercel-Forwarded-For": "203.0.113.7"}
urls = (
    ("via frontend", "https://faq-chatbot-psi.vercel.app/api/diag/ip"),
    ("direto no backend", "https://faq-chatbot-api.vercel.app/api/diag/ip"),
)
for cabecalhos, rotulo in ((None, "sem cabeçalhos extras"), (forjado, "com cabeçalhos forjados (203.0.113.7)")):
    for nome, url in urls:
        d = json.loads(get(url, cabecalhos))
        campos = ("x-forwarded-for", "x-real-ip", "x-vercel-forwarded-for", "x-forwarded-host", "client_host")
        valores = " | ".join(f"{k}={(d.get(k) or '').replace(publico, '<SEU_IP>')}" for k in campos)
        print(f"{nome}, {rotulo}: {valores}")
```

### PRD traceability

| PRD block | Spec destination |
|-----------|------------------|
| Provides (sessão, operação de bloqueio, registros de bloqueio) | Seção 1 (Scope, output contracts), Seção 5 (Interface de serviço para F04 e F06), Seção 6 (`sessao_chat`, `bloqueio_ip`) |
| Core Scope | Seção 1 (Included) |
| Full Scope additions | Seção 1 (Deferred) |
| Capabilities | Seção 1 (Regras de negócio), Seções 5 e 6 |
| Experience | Seção 1 (Fluxos de UX), Seção 4 (frontend) |
| Error Handling | Seção 5 (Error Codes e Tratamento de erros) |

## 4. Component Overview

**Frontend:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `frontend/src/lib/use-demo-session.ts` | New | Ciclo de vida da sessão de chat no modo demonstração | Chamar `POST /api/chat/session` uma vez por carga da página: a criação em andamento e o último estado da sessão ficam numa variável do módulo, nunca em storage nem cookie, e são reaproveitados quando a janela de chat monta de novo na mesma carga; atualizar esse estado a cada resposta (`perguntas_restantes`, encerramento, expiração, bloqueio); uma criação que falhou (503, erro de rede) não fica guardada, e a próxima montagem tenta de novo; exportar um reset do cache só para os testes; expor o estado `preparando`, `pronta`, `bloqueada`, `encerrada`, `expirada` ou `indisponivel`, mais o bloqueio (`mensagem`, `contato`) e o aviso (`texto`, `contato`) |
| `frontend/src/components/domain/chat-window.tsx` | Modified | Janela do chat | Com `NEXT_PUBLIC_DEMO=1`: usar o hook, desabilitar campo, botão e sugestões fora do estado `pronta`, placeholder "Preparando o chat...", enviar `{pergunta, sessao_id}`, tratar `sessao_encerrada`/`aviso_encerramento`, 403 (cartão), 410 (aviso de expiração), 429 (texto do modo demonstração na bolha). Sem a flag: comportamento atual inalterado |
| `frontend/src/components/domain/contact-message.tsx` | New | Texto com e-mail clicável | Renderizar um texto e transformar a ocorrência de `contato` num link `mailto:` (texto do link = e-mail), deixando a pontuação fora do link |
| `frontend/src/components/domain/chat-blocked-card.tsx` | New | Cartão de bloqueio | Substituir o formulário; mostrar só a `mensagem` do backend com `ContactMessage`; `role="alert"` |
| `frontend/src/lib/api.ts` | Modified | Cliente HTTP | `ApiError` passa a expor `body` (texto bruto da resposta), sem mudar `status` nem a mensagem atual |
| `frontend/src/types/api.ts` | Modified | Tipos de API | `ChatAskRequest.sessao_id?`, `ChatAskResponse` com campos opcionais do modo demonstração, `ChatSessionResponse`, `ChatBlockedResponse` |
| `frontend/src/app/globals.css` | Modified | Estilos | Classes `.chat-blocked-card` e `.chat-notice` com tokens de cor nos três blocos de tema (claro, escuro por preferência, escuro forçado) |
| `frontend/Dockerfile` | Modified | Build da imagem | `ARG NEXT_PUBLIC_DEMO` e `ENV` correspondente no estágio de build (vazio por padrão, então a imagem atual não muda) |
| `frontend/playwright.config.ts` | Modified | Config e2e padrão | `testIgnore` para `**/demo/**`, para o job `e2e` atual não rodar os testes do modo demonstração |
| `frontend/playwright.demo.config.ts` | New | Config e2e do modo demonstração | `testDir: ./e2e/demo`, `baseURL` `http://localhost:3000`, `workers: 1` |

**Backend:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `backend/app/config.py` | Modified | Settings | Campos `demo_sessions_per_ip=2`, `demo_questions_per_session=10`, `demo_questions_per_minute=3`, `demo_cycle_days=7`, `demo_block_days=7` (todos `>= 1`), `demo_contact_email="ranalisesaldanha@gmail.com"`, `ip_hash_secret=""`; função `validate_demo_settings(settings)` que levanta `DemoConfigError` com a mensagem do PRD |
| `backend/app/main.py` | Modified | App FastAPI | Na importação: chamar `validate_demo_settings`, registrar `logger.error("IP_HASH_SECRET é obrigatório com DEMO_MODE=1")` e propagar a exceção; com `demo_mode`, instalar a redação do log de acesso |
| `backend/app/logging_privacy.py` | New | Privacidade no log | `RedactClientAddressFilter` (troca o 1º argumento do registro de `uvicorn.access` por `-`) e `install_access_log_redaction()` |
| `backend/app/services/clock.py` | New | Fonte da hora | `Clock` (protocolo `now() -> datetime` UTC), `SystemClock`, `ControllableClock(start)` com `advance(timedelta)` e `set(datetime)`, dependência `get_clock()` |
| `backend/app/services/client_ip.py` | New | Identificação do visitante | `get_client_ip(request)` (1º endereço do `X-Forwarded-For` ou `request.client.host`) e `hash_client_ip(ip, secret)` (HMAC-SHA256 hexadecimal) |
| `backend/app/services/mensagens_demo.py` | New | Textos do modo demonstração | `mensagem_bloqueio(contato)`, `aviso_limite_sessao(n)`, `aviso_limite_demo(contato)` e as constantes de 429, 410 e 503 |
| `backend/app/services/limites_demo_service.py` | New | Regras de F03 | `criar_sessao`, `verificar_bloqueio`, `carregar_sessao_ativa`, `registrar_mensagem_no_minuto`, `reservar_pergunta`, `devolver_pergunta`, `ip_tem_sessao_disponivel`, e a interface pública para F04/F06: `obter_sessao`, `registrar_ultima_mensagem`, `bloquear_ip`, `resposta_bloqueio`; dataclasses congeladas `SessaoChatInfo`, `BloqueioInfo`, `RespostaBloqueio` |
| `backend/app/services/classificador_entrada.py` | New | Gancho para F04 (preparação) | Protocolo `ClassificadorEntrada`, implementação `AceitaTodasEntradas` e dependência `get_classificador_entrada()`; F04 troca a implementação sem mexer na rota |
| `backend/app/repositories/limites_demo_repository.py` | New | Acesso a dados de F03 | Locks consultivos por IP, ciclo aberto, criação de ciclo/sessão/bloqueio, bloqueio ativo, janela de mensagens (contar, gravar, apagar antigas), `UPDATE` condicional de reserva, leitura de sessão |
| `backend/app/models/sessao_chat.py` | New | Modelo `SessaoChat` | Tabela `sessao_chat` |
| `backend/app/models/ciclo_sessao.py` | New | Modelo `CicloSessao` | Tabela `ciclo_sessao` |
| `backend/app/models/bloqueio_ip.py` | New | Modelo `BloqueioIp` | Tabela `bloqueio_ip` (lida por F06) |
| `backend/app/models/mensagem_ip.py` | New | Modelo `MensagemIp` | Tabela `mensagem_ip` |
| `backend/app/models/__init__.py` | Modified | Exportação dos modelos | Incluir os 4 modelos novos em `__all__` |
| `backend/app/api/chat.py` | Modified | Rotas de chat | `POST /api/chat/session`; fluxo do modo demonstração em `/ask` na ordem do PRD; `ChatAskRequest.sessao_id: UUID | None` (opcional); modelos `ChatSessionResponse`, `ChatBlockedResponse`, `ChatAskDemoResponse`; `exempt_when` no `slowapi`; dependência `get_limites_demo_service` |
| `backend/pyproject.toml` | Modified | Config de ferramentas | Registrar o marcador `postgres` do pytest |

**Database:**

| Migration File | Tables Affected | Operation | Notes |
|----------------|-----------------|-----------|-------|
| `backend/alembic/versions/0004_sessoes_e_limites_demo.py` | `ciclo_sessao`, `sessao_chat`, `bloqueio_ip`, `mensagem_ip` | CREATE | Revisão `0004`, `down_revision = "0003"` (as migrations `0002` e `0003` de F01 e F02 já existiam); `downgrade` remove as 4 tabelas |

**Infra e documentação:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `docker-compose.demo.yml` | New | Stack local do modo demonstração | Sobrepõe o `docker-compose.yml`: backend com `DEMO_MODE=1`, `IP_HASH_SECRET=f03-segredo-de-teste`, `JWT_SECRET_KEY=f03-jwt-segredo-de-teste-com-mais-de-32-caracteres` (exigido com `DEMO_MODE=1` desde a PR #40), `SIMILARITY_BACKEND=fuzzy`, `SIMILARITY_THRESHOLD=0.55`; frontend com build arg `NEXT_PUBLIC_DEMO=1` |
| `.github/workflows/ci.yml` | Modified | CI | Job `backend`: serviço `pgvector/pgvector:pg16` e `TEST_DATABASE_URL` para os testes de integração |
| `.env.example` | Modified | Variáveis de exemplo | Bloco comentado com `IP_HASH_SECRET` e as variáveis `DEMO_*` |
| `README.md` | Modified | Tabela de variáveis | Linhas de `IP_HASH_SECRET`, `DEMO_CONTACT_EMAIL`, `DEMO_SESSIONS_PER_IP`, `DEMO_QUESTIONS_PER_SESSION`, `DEMO_QUESTIONS_PER_MINUTE`, `DEMO_CYCLE_DAYS` e `DEMO_BLOCK_DAYS`, sem informar os valores usados na demo publicada para `DEMO_CYCLE_DAYS` e `DEMO_BLOCK_DAYS` |

## 5. API Contracts

**Endpoint: Criar sessão de chat**
- **Method:** POST
- **Path:** `/api/chat/session`
- **Authentication:** nenhuma (rota pública). Existe só com `DEMO_MODE=1`; fora dele responde 404 `{"detail": "Not Found"}`.

**Request:** sem corpo. O IP vem do `X-Forwarded-For` (1º endereço) ou da conexão.

**Response (Success - 201):**

| Field | Type | Description |
|-------|------|-------------|
| `sessao_id` | `string` (UUID v4) | Identificador da sessão, guardado só na memória da página |
| `perguntas_restantes` | `integer` | Sempre `DEMO_QUESTIONS_PER_SESSION` (10) na criação |

**Response Example:**
```json
{
  "sessao_id": "6f1c2d3e-4b5a-4c7d-9e8f-0a1b2c3d4e5f",
  "perguntas_restantes": 10
}
```

**Response (Bloqueado - 403):**

| Field | Type | Description |
|-------|------|-------------|
| `bloqueado` | `boolean` | Sempre `true` |
| `mensagem` | `string` | "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para {DEMO_CONTACT_EMAIL}." |
| `contato` | `string` | `DEMO_CONTACT_EMAIL` |

```json
{
  "bloqueado": true,
  "mensagem": "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com.",
  "contato": "ranalisesaldanha@gmail.com"
}
```

**Endpoint: Perguntar ao chat (mudanças de F03)**
- **Method:** POST
- **Path:** `/api/chat/ask`
- **Authentication:** nenhuma. Com `DEMO_MODE` desligado, nada muda (corpo `{pergunta}`, resposta com 5 campos, `slowapi` 10/min).

**Request:**

| Field | Type | Required | Validation | Description |
|-------|------|----------|------------|-------------|
| `pergunta` | `string` | Yes | `strip()` não vazia, até 1.000 caracteres (atual; 422 antes de qualquer verificação de F03) | Pergunta do visitante |
| `sessao_id` | `string (UUID) \| null` | Modo demonstração | UUID, validado pelo modelo do corpo. Fora do formato → 422 padrão do FastAPI, antes de qualquer verificação de F03 | Sessão criada no carregamento da página |

**Request Example:**
```json
{
  "pergunta": "Como recupero minha senha?",
  "sessao_id": "6f1c2d3e-4b5a-4c7d-9e8f-0a1b2c3d4e5f"
}
```

**Ordem das verificações (modo demonstração):**
1. Bloqueio ativo para o hash do IP → 403 com o corpo de bloqueio.
2. `sessao_id` ausente, inexistente, de outro hash de IP ou de sessão encerrada → 410. Um `sessao_id` fora do formato UUID nem chega aqui: a validação do corpo já o recusou com 422.
3. Limite por minuto (lock consultivo por IP; conta mensagens com `enviada_em > agora − 60 s`; grava só a aceita) → 429.
4. Gancho de classificação de entrada (F04). Em F03, aceita tudo.
5. Reserva atômica da pergunta (`UPDATE` condicional que incrementa `perguntas_respondidas`, grava `ultima_mensagem_normalizada` e preenche `encerrada_em` quando chega ao limite). Sem linha afetada (corrida com outra requisição) → 410.
6. Busca (`ChatService.ask`, que grava a interação como hoje). Se ela levantar exceção, a reserva é devolvida e a exceção segue para o handler global.
7. Resposta com os campos acrescentados.

**Response (Success - 200, modo demonstração):**

| Field | Type | Description |
|-------|------|-------------|
| `resposta`, `faq_item_id`, `categoria`, `sem_resposta`, `score` | atuais | Campos atuais, inalterados |
| `perguntas_restantes` | `integer` | `DEMO_QUESTIONS_PER_SESSION − perguntas_respondidas` |
| `sessao_encerrada` | `boolean` | `true` quando esta resposta atingiu o limite da sessão |
| `aviso_encerramento` | `string \| null` | Com `sessao_encerrada`: "Você chegou ao limite de {N} perguntas desta conversa. Recarregue a página para começar uma nova." se o IP ainda pode criar sessão; senão "Você chegou ao limite de perguntas desta demonstração. Para continuar a conversa ou saber mais sobre o projeto, escreva para {DEMO_CONTACT_EMAIL}." Sem `sessao_encerrada`: `null` |
| `contato` | `string \| null` | `DEMO_CONTACT_EMAIL` só no aviso de limite da demonstração; senão `null` |

**Response Example (10ª pergunta, última sessão do ciclo):**
```json
{
  "resposta": "No momento o atendimento é feito por chat e e-mail — não oferecemos suporte telefônico.",
  "faq_item_id": 29,
  "categoria": "Suporte Técnico",
  "sem_resposta": false,
  "score": 1.0,
  "perguntas_restantes": 0,
  "sessao_encerrada": true,
  "aviso_encerramento": "Você chegou ao limite de perguntas desta demonstração. Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com.",
  "contato": "ranalisesaldanha@gmail.com"
}
```

A resposta fora do modo demonstração continua com exatamente as 5 chaves atuais. A rota não deve deixar o `response_model` acrescentar nem remover chaves em nenhum dos dois modos. Por exemplo: `response_model=None`, devolvendo explicitamente `ChatResponse` ou `ChatAskDemoResponse`, com os dois modelos documentados em `responses=`.

**Error Codes:**

| Code | HTTP Status | Description |
|------|-------------|-------------|
| `IP_BLOQUEADO` | 403 | `/session` ou `/ask` com bloqueio ativo. Corpo `{bloqueado: true, mensagem, contato}` |
| `CORPO_INVALIDO` | 422 | Validação padrão do FastAPI, antes das verificações de F03: `pergunta` vazia ou com mais de 1.000 caracteres (atual), ou `sessao_id` fora do formato UUID. Corpo padrão `{"detail": [{"loc": ["body", "<campo>"], ...}]}` |
| `SESSAO_INVALIDA` | 410 | `/ask` com `sessao_id` ausente, inexistente, de outro IP ou encerrado. Corpo `{"detail": "Sua conversa expirou. Recarregue a página para começar uma nova."}` |
| `LIMITE_POR_MINUTO` | 429 | `/ask` acima de `DEMO_QUESTIONS_PER_MINUTE` em 60 s. Corpo `{"detail": "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo."}` |
| `LIMITE_POR_MINUTO_ATUAL` | 429 | Fora do modo demonstração, `slowapi` 10/min. Corpo atual `{"detail": "Muitas requisições. Tente novamente em instantes."}` |
| `BANCO_INDISPONIVEL` | 503 | `/session` sem acesso ao Postgres. Corpo `{"detail": "O chat está indisponível no momento. Tente novamente em alguns minutos."}`; nenhuma sessão é contada |
| `FORA_DO_MODO_DEMO` | 404 | `/session` com `DEMO_MODE` desligado |

Os códigos acima nomeiam as condições. O corpo não traz campo de código, seguindo o formato `{"detail": ...}` atual do projeto.

**Tratamento de erros (PRD Error Handling):**
- **Banco indisponível ao criar a sessão:** `SQLAlchemyError`, `OSError` ou `TimeoutError` dentro da criação → rollback, `logger.warning("Banco indisponível ao criar sessão de chat", exc_info=True)` sem IP nem hash, 503. Nenhuma linha é gravada.
- **`sessao_id` inexistente, forjado ou de outro IP:** 410. A tela mostra "Sua conversa expirou. Recarregue a página para começar uma nova."
- **Três criações simultâneas do mesmo IP com ciclo zerado:** o lock consultivo serializa as três. Duas criam sessão e a terceira cria o bloqueio `sessoes_esgotadas`.
- **`DEMO_MODE=1` sem `IP_HASH_SECRET`:** o backend não sobe e registra `IP_HASH_SECRET é obrigatório com DEMO_MODE=1`.
- **`DEMO_MODE=1` com `DEMO_CONTACT_EMAIL` vazio:** o backend não sobe e registra `DEMO_CONTACT_EMAIL é obrigatório com DEMO_MODE=1`. Sem o contato, a mensagem de bloqueio terminaria em "escreva para .". Essa verificação não tem item no `contract.md`: os itens do contrato cobrem os critérios de aceite do PRD, e ela não é um deles (veio do achado 3 da revisão da PR #43). A prova é `TestContatoDoModoDemonstracao` e a subida do `uvicorn` com o contato vazio ou só de espaços, que sai com código 1 sem chegar a "Uvicorn running" (revisão do commit d694a9d, achado 3).
- **Quatro perguntas simultâneas do mesmo IP:** o lock consultivo de mensagens serializa a verificação da janela. No máximo 3 passam e as demais recebem 429.

**Interface de serviço para F04 e F06** (métodos públicos de `LimitesDemoService`, com o relógio injetado):

| Operação | Entrada | Saída / efeito | Consumidor |
|----------|---------|----------------|------------|
| `obter_sessao` | `sessao_id: UUID` | `SessaoChatInfo(id, ip_hash, perguntas_respondidas, ultima_mensagem_normalizada, encerrada)` ou `None` | F04 (regra `repetida`) |
| `registrar_ultima_mensagem` | `sessao_id`, `texto_normalizado` | Atualiza só `ultima_mensagem_normalizada`, sem contar pergunta | F04 (entradas inválidas também são "mensagem anterior") |
| `bloquear_ip` | `ip_hash`, `motivo` (`sessoes_esgotadas` ou `entradas_invalidas`; outro valor → `ValueError`), `sessao_id` | Grava `bloqueio_ip` com `inicio = agora` e `fim = agora + DEMO_BLOCK_DAYS`, encerra a sessão e o ciclo aberto, devolve `BloqueioInfo` | F04 (3ª entrada inválida) |
| `resposta_bloqueio` | nenhuma | `RespostaBloqueio(bloqueado=True, mensagem, contato)` com `DEMO_CONTACT_EMAIL` | F04 (403 da 3ª entrada inválida) |
| Registros de bloqueio | tabela `bloqueio_ip` | `ip_hash`, `motivo`, `inicio`, `fim` (índice em `inicio`) | F06 (card "Uso abusivo") |

## 6. Data Model

**Table: `ciclo_sessao`**

| Column | Type | Nullable | Default | Description |
|--------|------|----------|---------|-------------|
| `id` | `integer` | No | identity | Chave primária |
| `ip_hash` | `char(64)` | No | - | HMAC-SHA256 do IP, hexadecimal minúsculo |
| `inicio` | `timestamptz` | No | - | Hora do relógio na 1ª sessão do ciclo |
| `fim` | `timestamptz` | No | - | `inicio + DEMO_CYCLE_DAYS`, ou a hora do bloqueio que encerrou o ciclo |
| `sessoes_criadas` | `integer` | No | `0` | Sessões criadas no ciclo |

**Table: `sessao_chat`**

| Column | Type | Nullable | Default | Description |
|--------|------|----------|---------|-------------|
| `id` | `uuid` | No | gerado no app (`uuid4`) | Identificador público da sessão |
| `ip_hash` | `char(64)` | No | - | Hash do IP que criou a sessão |
| `ciclo_id` | `integer` | No | - | Ciclo em que a sessão foi criada |
| `criada_em` | `timestamptz` | No | - | Hora do relógio na criação |
| `perguntas_respondidas` | `integer` | No | `0` | Perguntas respondidas ou com "não encontrei" |
| `ultima_mensagem_normalizada` | `text` | Yes | `NULL` | `normalize_text` da última mensagem que passou no limite por minuto |
| `encerrada_em` | `timestamptz` | Yes | `NULL` | Preenchida ao atingir o limite de perguntas ou ao bloquear |

**Table: `bloqueio_ip`**

| Column | Type | Nullable | Default | Description |
|--------|------|----------|---------|-------------|
| `id` | `integer` | No | identity | Chave primária |
| `ip_hash` | `char(64)` | No | - | Hash do IP bloqueado |
| `motivo` | `varchar(30)` | No | - | `sessoes_esgotadas` ou `entradas_invalidas` |
| `inicio` | `timestamptz` | No | - | Hora da tentativa que bloqueou |
| `fim` | `timestamptz` | No | - | `inicio + DEMO_BLOCK_DAYS`; nunca é estendido |

**Table: `mensagem_ip`**

| Column | Type | Nullable | Default | Description |
|--------|------|----------|---------|-------------|
| `id` | `bigint` | No | identity | Chave primária |
| `ip_hash` | `char(64)` | No | - | Hash do IP |
| `enviada_em` | `timestamptz` | No | - | Hora da mensagem aceita pelo limite por minuto |

**Indexes:**

| Index Name | Columns | Type | Purpose |
|------------|---------|------|---------|
| `ix_ciclo_sessao_ip_hash_fim` | `ip_hash, fim` | btree | Ciclo aberto do IP |
| `ix_sessao_chat_ip_hash` | `ip_hash` | btree | Sessões do IP (verificações e testes) |
| `ix_bloqueio_ip_ip_hash_fim` | `ip_hash, fim` | btree | Bloqueio ativo do IP |
| `ix_bloqueio_ip_inicio` | `inicio` | btree | Filtro por período em F06 |
| `ix_mensagem_ip_ip_hash_enviada_em` | `ip_hash, enviada_em` | btree | Janela deslizante por IP |

**Constraints:**

| Constraint | Type | Definition | Purpose |
|------------|------|------------|---------|
| `pk_*` | PRIMARY KEY | `id` em cada tabela | Identificador |
| `fk_sessao_chat_ciclo` | FOREIGN KEY | `ciclo_id REFERENCES ciclo_sessao(id)` | Integridade sessão-ciclo |
| `ck_*_ip_hash_hex` | CHECK | `ip_hash ~ '^[0-9a-f]{64}$'` nas 4 tabelas | Garante que só um hash hexadecimal de 64 caracteres é gravado |
| `ck_bloqueio_ip_motivo` | CHECK | `motivo IN ('sessoes_esgotadas', 'entradas_invalidas')` | Motivos do PRD |
| `ck_sessao_chat_perguntas` | CHECK | `perguntas_respondidas >= 0` | Contador coerente |
| `ck_ciclo_sessao_sessoes` | CHECK | `sessoes_criadas >= 0` | Contador coerente |

**Cross-Database Notes:**
- Só Postgres. Os locks consultivos (`pg_advisory_xact_lock`) e o `CHECK` com regex dependem dele, e o projeto já depende de Postgres por causa do pgvector.
- Com `VERCEL` definido, o engine usa `NullPool` e `statement_cache_size=0` (atual). O lock consultivo de transação é compatível com o pooler em modo transação.
- Nenhuma coluna guarda IP. A tabela `interacao` não muda.

**Migration Example:**
```sql
CREATE TABLE ciclo_sessao (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    ip_hash CHAR(64) NOT NULL CONSTRAINT ck_ciclo_sessao_ip_hash_hex CHECK (ip_hash ~ '^[0-9a-f]{64}$'),
    inicio TIMESTAMPTZ NOT NULL,
    fim TIMESTAMPTZ NOT NULL,
    sessoes_criadas INTEGER NOT NULL DEFAULT 0 CONSTRAINT ck_ciclo_sessao_sessoes CHECK (sessoes_criadas >= 0)
);
CREATE INDEX ix_ciclo_sessao_ip_hash_fim ON ciclo_sessao (ip_hash, fim);

CREATE TABLE sessao_chat (
    id UUID PRIMARY KEY,
    ip_hash CHAR(64) NOT NULL CONSTRAINT ck_sessao_chat_ip_hash_hex CHECK (ip_hash ~ '^[0-9a-f]{64}$'),
    ciclo_id INTEGER NOT NULL CONSTRAINT fk_sessao_chat_ciclo REFERENCES ciclo_sessao (id),
    criada_em TIMESTAMPTZ NOT NULL,
    perguntas_respondidas INTEGER NOT NULL DEFAULT 0 CONSTRAINT ck_sessao_chat_perguntas CHECK (perguntas_respondidas >= 0),
    ultima_mensagem_normalizada TEXT,
    encerrada_em TIMESTAMPTZ
);
CREATE INDEX ix_sessao_chat_ip_hash ON sessao_chat (ip_hash);

CREATE TABLE bloqueio_ip (
    id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    ip_hash CHAR(64) NOT NULL CONSTRAINT ck_bloqueio_ip_ip_hash_hex CHECK (ip_hash ~ '^[0-9a-f]{64}$'),
    motivo VARCHAR(30) NOT NULL CONSTRAINT ck_bloqueio_ip_motivo CHECK (motivo IN ('sessoes_esgotadas', 'entradas_invalidas')),
    inicio TIMESTAMPTZ NOT NULL,
    fim TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_bloqueio_ip_ip_hash_fim ON bloqueio_ip (ip_hash, fim);
CREATE INDEX ix_bloqueio_ip_inicio ON bloqueio_ip (inicio);

CREATE TABLE mensagem_ip (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    ip_hash CHAR(64) NOT NULL CONSTRAINT ck_mensagem_ip_ip_hash_hex CHECK (ip_hash ~ '^[0-9a-f]{64}$'),
    enviada_em TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_mensagem_ip_ip_hash_enviada_em ON mensagem_ip (ip_hash, enviada_em);
```

As linhas de `mensagem_ip` do mesmo IP mais antigas que 60 s são apagadas na própria verificação do limite por minuto, então a tabela fica pequena. Sessões, ciclos e bloqueios não têm expurgo (fora do escopo no PRD §7).

## 7. Testing Strategy

**Test File Structure:**

| Test File | Test Type | Target | Coverage Goal |
|-----------|-----------|--------|---------------|
| `backend/tests/test_config.py` (modified) | Unit | `validate_demo_settings`, campos novos | 100% da validação |
| `backend/tests/test_client_ip.py` | Unit | `get_client_ip`, `hash_client_ip` | 100% |
| `backend/tests/test_mensagens_demo.py` | Unit | `mensagens_demo` | 100% |
| `backend/tests/test_logging_privacy.py` | Unit | `RedactClientAddressFilter` | 100% |
| `backend/tests/test_limites_demo_service.py` | Unit | `LimitesDemoService` com repositório falso e `ControllableClock` | 90% |
| `backend/tests/test_chat_demo.py` | Integration (rota, mocks) | `/api/chat/session` e `/api/chat/ask` no modo demonstração, com serviços substituídos por `dependency_overrides` | 90% |
| `backend/tests/test_chat.py` (inalterado) | Integration (rota, mocks) | Modo normal | Continua passando |
| `backend/tests/test_main_startup.py` | Integration (processo) | Subida do uvicorn com `DEMO_MODE=1` sem `IP_HASH_SECRET` | 100% |
| `backend/tests/integration/test_limites_demo_pg.py` | Integration (Postgres real, marcador `postgres`) | Atomicidade, relógio de 7 dias, janela por minuto, `CHECK` de hash | Cenários do PRD |
| `backend/tests/integration/test_migracoes_pg.py` | Integration (Postgres real, marcador `postgres`) | `alembic check` sem divergência nas tabelas da F03 | As 4 tabelas |
| `backend/tests/test_banco_de_teste_local.py` | Unit | Guarda de `TEST_DATABASE_URL` no `conftest` de `tests/integration` (host local e presente, `test` como palavra no nome e URL sem query) | 100% da guarda |
| `frontend/src/components/domain/chat-window.test.tsx` (modified) | Component | Estados do modo demonstração e modo normal | 90% |
| `frontend/src/components/domain/contact-message.test.tsx` | Component | Link `mailto:` | 100% |
| `frontend/src/components/domain/chat-blocked-card.test.tsx` | Component | Cartão de bloqueio | 100% |
| `frontend/e2e/demo/sessao.spec.ts` | E2E (stack `docker-compose.demo.yml`) | Sessão por carregamento, recarga, duas abas, volta do painel, cartão de bloqueio | Fluxos principais |

**`backend/tests/test_config.py` (novas funções):** nas funções com `demo_mode=True`, o `Settings` recebe também `jwt_secret_key` sintético com 32 caracteres ou mais. Sem ele, desde a PR #40, a construção falha antes com `ConfiguracaoInseguraError`.

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_demo_mode_sem_ip_hash_secret_levanta_erro` | `Settings(demo_mode=True, ip_hash_secret="")` | `DemoConfigError` com "IP_HASH_SECRET é obrigatório com DEMO_MODE=1" |
| `test_demo_mode_com_segredo_so_espacos_levanta_erro` | Segredo `"   "` | Mesmo erro |
| `test_sem_demo_mode_nao_exige_segredo` | `demo_mode=False`, segredo vazio | Não levanta |
| `TestContatoDoModoDemonstracao` | Contato vazio ou só de espaços (gerado com semente fixa), contato com conteúdo, sem `DEMO_MODE`, contato vazio lido do ambiente, segredo e contato vazios juntos | `DemoConfigError` com "DEMO_CONTACT_EMAIL é obrigatório com DEMO_MODE=1"; o segredo vazio é recusado primeiro; o erro não leva nenhum valor da configuração |
| `test_padroes_dos_limites_demo` | Valores padrão | 2, 10, 3, 7, 7 e o e-mail padrão |

**`backend/tests/test_client_ip.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_usa_primeiro_endereco_do_x_forwarded_for` | `"203.0.113.7, 10.0.0.1"` | `"203.0.113.7"` |
| `test_sem_cabecalho_usa_endereco_da_conexao` | Request sem cabeçalho | `request.client.host` |
| `test_hash_hmac_sha256_hex` | `("203.0.113.7", "f03-segredo-de-teste")` | `b6011a9e2819a70f4aeaa22875fe1aa9eb4527ff0f8c01b50e44dcb7ec8d6805` |
| `test_hash_muda_com_o_segredo` | Outro segredo | Hash diferente |

**`backend/tests/test_mensagens_demo.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_mensagem_bloqueio_usa_contato` | `contato.teste@exemplo.test` | Texto do PRD com o e-mail no fim |
| `test_mensagem_bloqueio_sem_prazo` | Texto padrão | Nenhum dígito, nenhuma palavra de tempo da lista do contrato |
| `test_aviso_limite_sessao_usa_numero` | `n=10` | Texto do PRD |
| `test_aviso_limite_demo_usa_contato` | E-mail padrão | Texto do PRD |

**`backend/tests/test_logging_privacy.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_filtro_troca_endereco_do_cliente` | Registro com args `("203.0.113.7:0", "GET", "/health", "1.1", 200)` | Mensagem formatada sem "203.0.113.7" e com "/health" |
| `test_instalacao_so_em_modo_demo` | `install_access_log_redaction` | Filtro presente uma única vez em `uvicorn.access` |

**`backend/tests/test_limites_demo_service.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_criar_sessao_sem_ciclo_abre_ciclo` | IP novo | Sessão criada, ciclo com fim em +7 dias e 1 sessão |
| `test_terceira_sessao_bloqueia_e_encerra_ciclo` | Ciclo com 2 sessões | Bloqueio `sessoes_esgotadas`, ciclo com `fim = agora` |
| `test_tentativa_durante_bloqueio_nao_estende` | Bloqueio ativo | Nenhuma escrita, `fim` igual |
| `test_bloqueio_termina_exatamente_em_7_dias` | Relógio em `inicio + 7 dias` | Sessão criada num ciclo novo |
| `test_ciclo_termina_exatamente_em_7_dias` | Ciclo com 2 sessões, relógio em +7 dias | Sessão criada num ciclo novo |
| `test_um_segundo_antes_do_fim_do_ciclo_bloqueia` | +7 dias − 1 s | Bloqueio |
| `test_ip_tem_sessao_disponivel` | Combinações de bloqueio e ciclo | Booleano esperado |
| `test_bloquear_ip_motivo_invalido` | `motivo="outro"` | `ValueError`, nada gravado |
| `test_bloquear_ip_encerra_sessao_e_ciclo` | `entradas_invalidas` | Bloqueio, sessão encerrada, ciclo encerrado |
| `test_registrar_ultima_mensagem_nao_conta_pergunta` | Sessão com 1 pergunta | Texto atualizado, contagem 1 |

**`backend/tests/test_chat_demo.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_session_fora_do_modo_demo_404` | `DEMO_MODE` desligado | 404 |
| `test_session_201_corpo_exato` | Serviço devolve sessão | 201, chaves `sessao_id` e `perguntas_restantes` |
| `test_session_403_corpo_de_bloqueio` | Serviço devolve bloqueio | 403, `{bloqueado, mensagem, contato}` |
| `test_session_banco_indisponivel_503` | Serviço levanta `OSError` | 503 com o `detail` do PRD |
| `test_ask_ordem_403_antes_de_410` | IP bloqueado sem `sessao_id` | 403 |
| `test_ask_ordem_410_antes_de_429` | Sem `sessao_id` e janela cheia | 410 |
| `test_ask_sessao_id_malformado_422` | `"nao-e-um-uuid"` | 422 com `loc` `["body", "sessao_id"]`; serviço de limites não chamado |
| `test_ask_429_nao_reserva_pergunta` | Janela cheia | 429, `reservar_pergunta` não chamado |
| `test_ask_decima_pergunta_aviso_sessao` | Reserva devolve 10, IP com sessão disponível | `sessao_encerrada`, aviso de limite da conversa, `contato` nulo |
| `test_ask_decima_pergunta_aviso_demo` | Reserva devolve 10, sem sessão disponível | Aviso de limite da demonstração, `contato` preenchido |
| `test_ask_falha_na_busca_devolve_reserva` | `ChatService.ask` levanta exceção | `devolver_pergunta` chamado, 500 |
| `test_ask_modo_demo_isenta_slowapi` | 12 perguntas no modo demonstração com o serviço substituído | Nenhum 429 do `slowapi` |
| `test_ask_fora_do_modo_demo_corpo_de_5_chaves` | Modo normal | Chaves exatas atuais |

**`backend/tests/test_main_startup.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_uvicorn_nao_sobe_sem_ip_hash_secret` | `subprocess` de `uvicorn app.main:app --port 0` com `DEMO_MODE=1`, `IP_HASH_SECRET=""` e `JWT_SECRET_KEY=f03-jwt-segredo-de-teste-com-mais-de-32-caracteres`, `cwd=backend/` | Código ≠ 0, saída com a mensagem, sem "Uvicorn running" |

**`backend/tests/integration/test_limites_demo_pg.py`** (pula sem `TEST_DATABASE_URL`; aplica `alembic upgrade head` na base de teste; `ControllableClock` via `app.dependency_overrides[get_clock]`; cliente `httpx.AsyncClient` com `ASGITransport` e `get_db_session` apontado para a base de teste):

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_tres_criacoes_simultaneas` | `asyncio.gather` de 3 POSTs | Dois 201, um 403, 2 sessões e 1 bloqueio no banco |
| `test_quatro_perguntas_simultaneas` | `asyncio.gather` de 4 asks | No máximo três 200, contagem igual aos 200 |
| `test_bloqueio_7_dias_abre_ciclo_novo` | Relógio +7 dias | 201 e ciclo novo; depois mais um 201 |
| `test_janela_por_minuto_soma_sessoes` | 2 + 1 mensagens em sessões diferentes | 4ª → 429 |
| `test_nenhuma_coluna_contem_ip` | Varredura de todas as tabelas após o fluxo completo | Nenhum valor contém "203.0.113.7" |
| `test_check_rejeita_hash_invalido` | Inserção direta de `ip_hash` com IP | `IntegrityError` |

**Frontend (`chat-window.test.tsx`, novo bloco `describe("modo demonstração")` com `vi.stubEnv("NEXT_PUBLIC_DEMO", "1")`):**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `mostra Preparando o chat... enquanto a sessão é criada` | Criação pendente | Campo, botão e sugestões desabilitados; placeholder |
| `libera o campo depois do 201` | Criação resolvida | Campo habilitado com o placeholder atual |
| `cria uma única sessão em StrictMode` | Renderização dentro de `React.StrictMode` | `api.post("/api/chat/session")` chamado 1 vez; storage e cookie sem o id |
| `montar de novo na mesma carga reaproveita a sessão` | Desmontar e montar de novo a janela | `api.post("/api/chat/session")` chamado 1 vez; a pergunta seguinte leva o mesmo `sessao_id` |
| `criação que falhou não fica guardada` | 503 na 1ª criação, desmontar e montar de novo | `api.post("/api/chat/session")` chamado 2 vezes; campo habilitado |
| `envia sessao_id junto com a pergunta` | Pergunta digitada | Corpo `{pergunta, sessao_id}` |
| `mostra aviso de limite da conversa e desabilita a digitação` | `sessao_encerrada` | Texto e campo desabilitado |
| `mostra aviso de limite da demonstração com mailto` | `contato` preenchido | Link `mailto:` |
| `429 no modo demonstração usa o texto novo` | `ApiError(429)` | Texto na bolha |
| `403 mostra o cartão de bloqueio` | `ApiError(403, corpo)` na criação e na pergunta | Cartão e ausência do formulário |
| `410 mostra conversa expirada` | `ApiError(410)` | Texto e campo desabilitado |
| `503 na criação mostra indisponível` | `ApiError(503)` | Texto e campo desabilitado |

Cada teste do bloco começa com o cache do módulo limpo, pelo reset exportado só para os testes. Os testes atuais de `chat-window.test.tsx` continuam como estão e cobrem o modo normal.

**E2E (`frontend/e2e/demo/sessao.spec.ts`, `npx playwright test -c playwright.demo.config.ts` com `docker compose -f docker-compose.yml -f docker-compose.demo.yml up -d --build`):** um `beforeEach` esvazia as tabelas de F03 (`docker compose exec -T postgres psql -U postgres -d faq_chatbot -c "TRUNCATE sessao_chat, ciclo_sessao, bloqueio_ip, mensagem_ip"`).

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `um carregamento cria uma sessão e não guarda o id` | `page.waitForResponse` em `/api/chat/session` | 1 POST, 201; `localStorage`, `sessionStorage` e `context.cookies()` sem o id |
| `recarregar abre uma sessão nova` | `page.reload()` | Novo POST com outro id |
| `duas abas são duas sessões` | Duas páginas no mesmo contexto | Dois POSTs, ids diferentes |
| `voltar do painel reaproveita a sessão` | "Painel interno" e "Voltar ao chat" pela navegação interna | Nenhum POST novo de sessão; a pergunta seguinte leva o mesmo id e devolve `perguntas_restantes: 9` |
| `terceiro carregamento mostra o cartão de bloqueio` | Três `page.goto("/")` | 403, cartão com o texto e o `mailto:` |
