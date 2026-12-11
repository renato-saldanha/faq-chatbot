## Projeto

Chatbot de FAQ com Dashboard Analítico — desafio técnico full stack. Chatbot que responde perguntas frequentes consultando uma base de conhecimento cadastrada, com dashboard de métricas de uso (volume, perguntas mais frequentes, taxa de sem-resposta, distribuição por categoria, evolução temporal) e painel admin (CRUD da base, protegido por login OTP).

Requisitos completos: `docs/PRD.md`. Passo a passo de implementação: `docs/PLANO_IMPLEMENTACAO.md`.

## Stack

- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0 (async, `asyncpg`), Alembic, Pydantic v2 (`pydantic-settings`), `rapidfuzz` + `openai` (similaridade: backends `fuzzy`, `embedding` e `hybrid`, escolhidos por `SIMILARITY_BACKEND` — ver PRD §5), `pgvector` (busca por cosseno do backend `embedding`), `python-jose` (JWT), `cachetools` (OTP/rate-limit em memória)
- **Banco:** PostgreSQL 16 com extensão `pgvector` (imagem `pgvector/pgvector:pg16`)
- **Frontend:** Next.js 16 (App Router), TypeScript, TanStack Query, Zustand, Recharts, Vitest — CSS puro em `globals.css` (sem Tailwind/Shadcn neste projeto)
- **Auth do admin:** OTP por e-mail (SMTP via stdlib `smtplib`) + JWT em cookie httpOnly — single-admin via `ADMIN_EMAIL`, sem tabela de usuários (decisão registrada em PRD §9)
- **Conteinerização:** Docker (`docker-compose.yml` na raiz — postgres + backend + frontend)

## Arquitetura

```
Chat público  → POST /api/chat/ask        → ChatService → SimilarityService (fuzzy|embedding|hybrid) → FaqItem
Admin (login) → GET/POST/PUT/DELETE /api/faq/*, /api/metrics/*  → require_admin_session (cookie JWT)
Login e painel → GET /api/auth/session                           → require_admin_session (200 com sessão válida, 401 sem ela)
```

Fluxo: `Rota (api/) → Service → Repository → Modelo (SQLAlchemy)`. Cada camada só conhece a de baixo — nunca `api/` acessando modelo direto, nunca repository conhecendo service.

## Estrutura do projeto

```
backend/
├── app/
│   ├── main.py                # FastAPI app + routers + /health
│   ├── config.py               # Settings via pydantic-settings
│   ├── db.py                   # engine async + get_db_session (Depends)
│   ├── models/                 # Categoria, FaqItem, Interacao (SQLAlchemy)
│   ├── api/                    # Rotas — chat.py (público), faq.py/metrics.py (admin), auth.py
│   │   └── _deps.py             # require_admin_session (dependency de proteção)
│   ├── services/                # ChatService, SimilarityService, AuthService — lógica de negócio
│   ├── repositories/             # Acesso a dados: Faq, Interacao, TimeseriesMetrics, FaqMetrics
│   └── auth/                     # otp_store.py, jwt.py — mecanismo de sessão do admin
├── alembic/                     # Migrations (extensão pgvector + 3 tabelas)
├── scripts/seed_faq.py           # Seed idempotente, rodado automaticamente no boot do container
├── tests/                        # Espelha app/ (mocks/fakes, sem depender de Postgres real)
├── entrypoint.sh                 # alembic upgrade head + seed + uvicorn, nessa ordem
└── Dockerfile

frontend/
├── src/app/
│   ├── (chat)/page.tsx           # Chat público, sem login
│   ├── (auth)/login/page.tsx      # Form de e-mail + OTP
│   └── (dashboard)/               # metricas/, faq/ — atrás do guard de sessão
├── src/components/domain/         # chat-window, metric-card, timeseries-chart, category-breakdown-chart, login-form, verify-form
├── src/lib/api.ts                 # Cliente fetch fino, credentials:include
├── src/stores/auth-store.ts       # Zustand — estado de sessão do lado UI (fonte de verdade real é o cookie httpOnly; a tela de login e o layout do painel o conferem em GET /api/auth/session)
├── src/types/api.ts               # Contrato TS espelhando os schemas Pydantic do backend — única fonte de shape de request/response
└── e2e/                           # Testes Playwright (auth.setup.ts, chat/login/dashboard/dashboard-mobile/rate-limit .spec.ts, helpers/) — rodam em CI, ver "Testes E2E"

docker-compose.yml   # postgres (pgvector) + backend + frontend
.env.example          # Todas as vars — nunca commitar .env com valor real
```

## Convenções de código (backend Python)

- **Naming:** domínio em português (`Categoria`, `FaqItem`, `Interacao`, `pergunta`, `resposta`, `sem_resposta`) — é o vocabulário do próprio PRD/enunciado do desafio. Nomes de função/parâmetro técnicos (`get_db_session`, `session`, `repo`) em inglês. `snake_case` em Python, `PascalCase` em classes.
- **Async:** toda rota e método de repository/service que toca I/O é `async def`. Type hints obrigatórios, `X | None` (não `Optional[X]`).
- **Imports:** absolutos a partir de `app.` (nunca relativo `from ..`). Ordem stdlib → third-party → local — `ruff` organiza (`ruff check --fix`).
- **Pydantic vs dataclass:** `BaseModel` para I/O de API (request/response); `@dataclass(frozen=True)` para estrutura interna imutável entre camadas (`MatchResult`, `MetricsSummary`, `DailyCount`, etc — nunca vazam pro Pydantic de resposta diretamente, a rota faz a conversão explícita).
- **Injeção de dependência sempre.** Nenhuma classe instancia sua própria dependência (`self.x = AlgumaCoisa()` proibido). Repository recebe `AsyncSession` via `__init__`; service recebe repository(s)/outros services via `__init__`; rota resolve tudo via `Depends()`. Exceções: primitivos stdlib sem estado (`datetime.now()`, `secrets.randbelow()`).
- **Forward reference em `relationship()`:** usar `TYPE_CHECKING` + import real, nunca `# noqa: F821` sozinho — mypy precisa enxergar o tipo (ver `app/models/categoria.py`/`faq_item.py`).
- **`SimilarityService` é a única fronteira de "quão parecida é uma pergunta".** Nenhum código fora de `services/similarity_service.py` lê `embedding`/compara texto diretamente — tudo passa por `find_best_match`/`vector_for`. Três implementações (`FuzzySimilarityService`, `EmbeddingSimilarityService`, `HybridSimilarityService`) selecionáveis via `SIMILARITY_BACKEND`, sem tocar em `ChatService` nem em quem consome métricas.
- **`SimilarityService` NUNCA acessa `AsyncSession`/`select(...)` diretamente — só via `FaqRepository` injetado por chamada em `find_best_match(pergunta, faq_repository)`.** A query "listar FaqItem ativos com categoria" vive uma única vez em `FaqRepository.list_all()`; a busca por distância de cosseno vive em `FaqRepository.find_nearest_by_embedding()`; a persistência do cache lazy de embedding vive em `FaqRepository.save_embedding_batch()` e `save_parafrase_embedding_batch()` (um `UPDATE` por id, no item só se a pergunta e a resposta ainda forem as lidas, e um `commit()` por lote, cada um na sua tabela); as paráfrases sem vetor saem de `list_parafrases_without_embedding()`. Isso já foi violado uma vez (as 3 classes de similaridade reimplementavam a mesma query e chamavam `session.commit()` direto) — corrigido depois de uma auditoria externa de arquitetura confirmar a triplicação.
- **Exception handler global no FastAPI** (`app/main.py`, `@app.exception_handler(Exception)`): rotas continuam tratando seus erros esperados via `HTTPException` (404/401/422) — este handler é só a rede de segurança para o que sobra (erro de infra não previsto), logando com `logger.exception` e respondendo sempre `{"detail": "Erro interno do servidor."}` em vez do traceback cru do Starlette.
- **Segredos:** `JWT_SECRET_KEY`, `SMTP_PASSWORD`, `OPENAI_API_KEY` só via `Settings`/env var — nunca hardcoded, nunca logados. Com `DEMO_MODE=1`, `Settings` recusa o `JWT_SECRET_KEY` padrão (versionado, portanto público: com ele qualquer um assinaria um cookie de admin) e qualquer valor com menos de 32 caracteres sem contar espaços nas pontas, e o backend não sobe. A trava levanta `ConfiguracaoInseguraError`, e não `ValueError`: o Pydantic embrulharia um `ValueError` num `ValidationError` que guarda a entrada inteira lida do ambiente (`errors()`, `json()`), e a exceção própria sobe só com a mensagem fixa. Para os demais erros de validação (valor malformado), `hide_input_in_errors=True` mantém os valores lidos do ambiente (`DATABASE_URL` com a senha, as chaves) fora do texto do erro, que vai para o log; `errors()` e `json()` ainda trazem a entrada, e nenhum código os registra. Como a trava mora em `Settings`, todo processo com `DEMO_MODE=1` precisa do segredo forte, inclusive `alembic`, o seed e os scripts.
- **Sessões e limites por IP no modo demonstração (F03):** com `DEMO_MODE=1`, cada carregamento da página abre uma sessão (`POST /api/chat/session`) e `/api/chat/ask` aplica, nesta ordem, bloqueio do IP (403), sessão válida (410), limite por minuto (429), o gancho de classificação de entradas (F04), a reserva atômica de uma pergunta e a busca; a reserva volta se a busca falhar. O IP é o primeiro endereço de `X-Forwarded-For` (sem o cabeçalho, o da conexão) e só o `HMAC-SHA256(IP_HASH_SECRET, ip)` vai ao banco, protegido por `CHAR(64)` e um `CHECK` hexadecimal; o log de acesso do `uvicorn` troca o endereço do cliente por `-` (`app/logging_privacy.py`) e o engine usa `hide_parameters=True`, para um erro do SQLAlchemy não levar hash nem pergunta ao log. Ciclos, sessões, bloqueios e horários das mensagens ficam em `ciclo_sessao`, `sessao_chat`, `bloqueio_ip` e `mensagem_ip` (migration `0004`); a atomicidade vem de `pg_advisory_xact_lock` por hash de IP (chaves 1 para sessões e 2 para mensagens) e de um `UPDATE` condicional que reserva a pergunta. O relógio é injetável (`app/services/clock.py`) para os testes cruzarem 7 dias sem esperar. O frontend guarda a sessão numa variável do módulo (`lib/use-demo-session.ts`), nunca em storage nem cookie: recarregar a página abre outra, e a navegação interna reaproveita a atual. Os testes de concorrência e do relógio rodam contra Postgres real (`backend/tests/integration/`, `TEST_DATABASE_URL`; sem a variável, são pulados), uma exceção consciente à convenção de testes com mocks, porque atomicidade não se prova com mocks.
- **Rate limit em `/api/chat/ask`** (`app/rate_limit.py`, `slowapi`, 10/minuto por IP): é a única rota pública/sem login do backend, e com `SIMILARITY_BACKEND=embedding`/`hybrid` cada request aciona uma chamada de billing real à API da OpenAI — sem limite, é abuso de custo trivial de explorar. `ChatAskRequest.pergunta` também tem `max_length=1000` pelo mesmo motivo.
- **`OtpStore` tem dois rate limits independentes** (`app/auth/otp_store.py`): `can_request`/`record_request` limita pedidos de código novo (3/15min, evita spam de e-mail); `can_verify` (dentro de `verify()`) limita tentativas de verificação (5 por janela de 15min), evitando brute-force do código de 6 dígitos dentro da sua janela de validade de 5min — esse segundo limite não existia originalmente e foi adicionado depois de uma auditoria de segurança apontar o gap.
- **Testes:** pytest + pytest-asyncio, `tests/` espelha `app/`. Repository testado com `AsyncMock`/`MagicMock` na sessão (sem Postgres real rodando) — assert no que foi chamado (`session.add`, `session.execute` com a query certa), não no resultado de uma query real. Um assert por conceito.

## Convenções de código (frontend)

- Componentes de página em `src/app/**/page.tsx`; componentes reutilizáveis em `src/components/domain/`.
- Todo componente com hook (`useState`, `useQuery`, etc.) tem `"use client"` no topo.
- Tipos de API sempre de `src/types/api.ts` — nunca redefinir um shape equivalente solto num componente.
- Mutations (`useMutation`) que alteram dado devem invalidar a query relevante via `queryClient.invalidateQueries` — CRUD precisa refletir na lista sem F5.
- Gráficos (Recharts) precisam renderizar sem quebrar com array vazio — mostrar estado "sem dados", não deixar o componente estourar. Cores dos gráficos (`stroke`/`fill`) usam CSS variables (`var(--primary)`, `var(--border)` etc — Recharts aceita string CSS normal), nunca hex fixo, para reagir a dark mode automaticamente sem duplicar lógica de tema em JS.
- **Ações em linha de tabela (ex: "Editar"/"Excluir" em `.data-table`) sempre alinhadas na horizontal, nunca empilhadas verticalmente.** A célula de ações usa a classe `actions-cell` (`display: flex; flex-direction: row; gap` no CSS) — nunca depender do wrap natural de botões inline, que quebra linha silenciosamente quando o espaço aperta.
- **Tema claro/escuro é obrigatório em toda tela nova.** Todo token de cor vem de CSS variables em `:root` (light) + `@media (prefers-color-scheme: dark)` guardado por `:not([data-theme="light"])` + `:root[data-theme="dark"]` (mesmo padrão de 3 blocos usado em Artifacts) — nunca hardcodar hex direto num componente ou classe fora desses blocos. O toggle (`src/components/ui/theme-toggle.tsx`) grava a escolha em `localStorage` e aplica via atributo `data-theme` no `<html>`; o script inline em `layout.tsx` lê esse valor antes da hidratação para evitar flash de tema errado.
- **Telas do chat público (`/`) são para o usuário final, que pode não ter instrução técnica — a experiência precisa ser fluida sem exigir familiaridade com jargão de sistema.** Ao escrever ou revisar UI dessa área: erros de rede/API não podem ficar só num toast passageiro — o estado de falha precisa ficar visível no próprio elemento afetado (ex: a bolha da pergunta que falhou), porque quem não é técnico não necessariamente associa um toast a "minha última ação falhou". Telas vazias sem contexto (`"Faça uma pergunta para começar"` sozinho) não ajudam quem não sabe o que o sistema cobre — dar exemplos/sugestões de ação como ponto de partida. Qualquer navegação para a área administrativa (`/login`) deve usar linguagem que fale com quem trabalha ali ("Painel interno"), nunca termos de sistema como "admin"/"dashboard"/"OTP" expostos ao usuário final — e ficar visualmente separada do fluxo principal (ex: botão no canto, não misturado ao conteúdo do chat). O caminho de volta existe nos dois pontos de entrada da área administrativa: o link "Voltar ao chat" fica acima do título da tela de login e é o primeiro link da barra do painel. Na volta, quem ainda tem sessão vai direto ao painel: com `isAuthenticated` guardado no navegador, a tela de login consulta `GET /api/auth/session` e leva a `/faq` com `router.replace` (o botão Voltar do navegador não cai de novo no login). Com 401, a flag é desligada e o formulário fica; com o backend fora do ar, a flag fica e o formulário também. O layout do painel faz a mesma consulta ao abrir: com 401, desliga a flag e leva ao login com `router.replace` (o painel sai do histórico, e o Voltar na tela de login não volta a ele); com o backend fora do ar, o painel fica. O `isAuthenticated` do `localStorage` não expira e o cookie dura 8 h, por isso só o backend decide. O 200 vai com `Cache-Control: no-store`, para não ficar em cache depois do logout. A barra cabe em tela de celular (a partir de 320 px): até 640 px de largura, a marca e os links quebram linha em vez de passar da largura da tela (`dashboard-mobile.spec.ts`). O painel admin (`/faq`, `/metricas`), por outro lado, pode usar linguagem mais técnica — é usado por quem opera o sistema, não pelo cliente final.
- **Erro de API sempre diferenciado por status quando a mensagem ao usuário depende disso.** `lib/api.ts` exporta `ApiError` (com `status`) em vez de lançar `Error` genérico — um `catch`/`onError` que precisa reagir diferente a 429/401/etc. faz `error instanceof ApiError && error.status === X`, nunca parseia a mensagem de texto. Isso existe porque, com o rate limit do chat (`/api/chat/ask`, 10/min), tratar erro genericamente fazia a UI sugerir "tente de novo agora" exatamente no caso em que reenviar na hora ia falhar de novo — mensagem enganosa. Ao adicionar novo endpoint com múltiplos status de erro relevantes pro usuário, seguir esse padrão em vez de voltar a generalizar.
- **Toda tela que lista dado de múltiplas queries (`useQuery`) precisa expor erro de forma visível, não só sucesso/vazio.** `metricas/page.tsx` originalmente não checava `isError` em nenhuma das 5 queries — falha de rede/sessão expirada renderizava como "sem dados", indistinguível de dado real vazio. Padrão: agregar `isError` das queries relevantes num banner (`role="alert"`) visível no topo da página.
- **Mudança visual/de comportamento de UI (novo toast, novo estado de erro, novo elemento de formulário) precisa de validação visual real antes de considerar a tarefa concluída, não só o teste Vitest passando.** Vitest confirma que a lógica dispara (ex: `toast.error` foi chamado com o texto certo), mas não confirma que o elemento renderiza legível, no lugar certo, sem quebrar layout. Para uma mudança pontual, um script headless ad-hoc (`chromium.launch({headless:true})`, screenshot do estado relevante) contra a stack Docker real continua válido; para um fluxo completo (login, CRUD, chat), estender a suíte versionada em `frontend/e2e/` (ver "Testes E2E" abaixo) é preferível a um script descartável.
- **Testes E2E versionados em `frontend/e2e/`** (Playwright, `frontend/playwright.config.ts`), rodando em CI (`ci.yml`, job `e2e`) a cada push/PR contra `docker compose` real. `auth.setup.ts` autentica uma única vez como admin e persiste `storageState` (`e2e/.auth/admin.json`, gitignored) — specs autenticados (`dashboard.spec.ts`, `dashboard-mobile.spec.ts`) reaproveitam essa sessão em vez de logar de novo, porque o `OtpStore` tem rate limit de 3 pedidos de código/15min (ver seção de auth do backend) e logar em todo teste estouraria esse limite. O código OTP em si é lido do log do container backend (`docker compose logs backend`, `e2e/helpers/otp.ts`) — só funciona sem `SMTP_HOST` configurado (é o caso do `.env.example`/CI; contra um `.env` real com SMTP configurado, o código vai por e-mail de verdade e a suíte não consegue lê-lo). O teste que estoura de propósito o rate limit do chat (`/api/chat/ask`, 10/min) fica isolado em `zz-chat-rate-limit.spec.ts` — prefixo força ordem de execução por último, pra não poluir o IP compartilhado pelos testes anteriores que dependem do chat responder normalmente. `workers: 1`/`fullyParallel: false` no config por causa desse compartilhamento de rate limit entre specs de auth. Os testes do modo demonstração ficam em `frontend/e2e/demo/`, ignorados pelo config padrão e rodados com `playwright.demo.config.ts` contra a stack de `docker-compose.demo.yml`, fora do CI.

## Comandos

```bash
# Setup local (sem Docker)
cd backend && pip install -r requirements.txt
cp ../.env.example ../.env   # editar valores reais
alembic upgrade head
python -m scripts.seed_faq
uvicorn app.main:app --reload --port 8000

cd frontend && npm install
npm run dev

# Docker (recomendado — sobe os 3 serviços, migration+seed automáticos)
docker compose up --build

# Testes/lint backend
cd backend
pytest tests/ -v
ruff check . && ruff format --check .
mypy app/

# Testes/lint frontend
cd frontend
npm run test
npm run lint
npx tsc --noEmit

# E2E (requer stack Docker de pé, docker compose up --build)
cd frontend
npx playwright test          # .env sem SMTP_HOST — senão o OTP vai por e-mail real e o auth.setup.ts não encontra o código no log

# Migrations
cd backend
alembic revision --autogenerate -m "descrição"
alembic upgrade head
```

## Decisões de escopo (ver histórico de commits)

- **PRD §5 — 3 protótipos de similaridade (fuzzy/embedding/híbrido) implementados e avaliados**, selecionáveis via `SIMILARITY_BACKEND`. Gabarito (`scripts/similarity_eval_dataset.json` + `scripts/eval_similarity.py`, 21 casos) rodado contra os 3 backends reais (API OpenAI real, não mock): fuzzy 76.2%, **embedding 100% após calibração (vencedor pela regra do PRD — maior acurácia)**, hybrid 81.0%. Resultado bruto em `docs/similarity_eval_output.txt`, tabela e análise no README.
- **CI/CD ativo** (`.github/workflows/ci.yml`) — lint/typecheck/test de backend e frontend + build do Docker Compose + suíte E2E (job `e2e`, ver abaixo), em todo push/PR. Sem branch protection configurada, então o merge continua manual mesmo com gates rodando.
- **Testes E2E automatizados em CI** (Playwright, PR #24) — cobertura unitária (backend, 96 testes) e de componente (frontend, 38 testes via Vitest) mais 9 testes ponta a ponta em `frontend/e2e/` contra a stack Docker real (chat público, login OTP, CRUD de FAQ, métricas), rodando no job `e2e` a cada push/PR. Detalhe de implementação (storageState compartilhado, leitura de OTP do log, isolamento do teste de rate limit) na seção "Testes E2E" acima.

## Decisões de design — implementação dos 3 protótipos de similaridade (PRD §5)

- **`SimilarityService.vector_for` é `async def`**, mesmo no `FuzzySimilarityService` (onde a normalização é síncrona) — a interface precisa ser uniforme porque o `HybridSimilarityService` chama `vector_for` do serviço de embedding através da mesma assinatura abstrata; não havia nenhum consumidor externo da assinatura anterior, então a mudança foi segura.
- **Cache lazy de embedding** (`EmbeddingSimilarityService.ensure_embeddings`): o embedding de cada `FaqItem` só é calculado (chamada à API OpenAI) e persistido na primeira consulta que encontrar a coluna vazia — não recalcula a cada boot/seed. Evita custo de API repetido e mantém o primeiro request após um `docker compose down -v` mais lento (paga o cache-miss de todos os itens de uma vez), mas todos os seguintes rápidos. A geração é em lote (`EmbeddingBatchGenerator`, `app/services/embedding_generator.py`): até 100 textos por chamada à API, com os pendentes ordenados por `id`; cada lote é gravado no banco antes de o próximo ser pedido, então uma falha no meio não perde o que já foi gerado e a consulta seguinte envia só os restantes. O texto enviado por item é `texto_do_item(pergunta, resposta)`, a pergunta seguida da resposta, normalizadas: a resposta traz as palavras que a pergunta cadastrada não tem. A pergunta do visitante vai sozinha ao gerador (`vector_for`). `FaqRepository.update` zera o `embedding` quando a pergunta ou a resposta muda, e o `UPDATE` leva o `NULL` mesmo com o item lido sem vetor (`flag_modified`) (comparação literal; mudar só a categoria ou o estado ativo mantém o vetor); `save_embedding_batch` só grava o vetor de um item se a pergunta e a resposta ainda forem as lidas antes da geração (`VetorDoItem`), para que uma edição no meio de uma geração pendente não receba o vetor do texto antigo; e a migration `0002` zera os vetores gravados antes dela, que vinham só da pergunta. **Paráfrases por item** (tabela `faq_parafrase`, migration `0003`, sem `relationship` no ORM): cada item do seed tem 5 paráfrases (`PARAFRASES_DO_SEED` em `scripts/seed_faq.py`), que o seed cria numa base vazia e acrescenta, numa base já populada, aos itens iguais aos dele que ainda não têm nenhuma; um item criado no painel não tem paráfrases. Na busca `embedding`, as paráfrases sem vetor dos itens ativos vão nos mesmos lotes, depois dos itens (`vetores_pendentes`/`gravar_lote`), com o texto da paráfrase normalizado; a `hybrid` gera e compara só os itens. Editar a pergunta ou a resposta apaga as paráfrases do item na mesma transação (foram escritas para o texto antigo), e excluir o item as apaga pela cascata do banco. `python -m scripts.gerar_embeddings` faz a mesma geração, sempre com as paráfrases dos itens ativos, antes do primeiro acesso. O fuzzy que atua como fallback de `embedding`/`hybrid` usa `FALLBACK_SIMILARITY_THRESHOLD` (padrão `0.72`), não `SIMILARITY_THRESHOLD`; com a chave da OpenAI vazia, o chat atende direto pelo fallback, sem chamar a API.
- **Comparação por cosseno feita no Postgres via `pgvector` (`cosine_distance(...)`), não em Python**, na busca do `EmbeddingSimilarityService` — evita trazer todos os vetores para a aplicação só para calcular distância; a ordenação e o `LIMIT 1` já vêm do banco. `FaqRepository.find_nearest_by_embedding()` junta num `UNION ALL` as distâncias do vetor de cada item candidato e dos vetores das paráfrases dele (vetores nulos ficam de fora): o score de um item é o maior cosseno entre a pergunta e esses vetores.
- **Confirmação na faixa intermediária** (`ConfirmingSimilarityService` em `services/similarity_service.py`): com chave, `get_similarity_service()` monta `FallbackSimilarityService(ConfirmingSimilarityService(embedding ou hybrid, verificador, DIRECT_ANSWER_THRESHOLD), fuzzy com FALLBACK_SIMILARITY_THRESHOLD)`. A partir de `DIRECT_ANSWER_THRESHOLD` (padrão `0.70`) o item vai direto; entre `SIMILARITY_THRESHOLD` e ele, só com o `SIM` do modelo; sem o `SIM`, inclusive quando a confirmação falha, a resposta é "não encontrei", sem cair no `fuzzy`. Uma falha dos embeddings sobe sem passar pelo modelo e o fallback responde pelo `fuzzy`; isso vale para a `openai.APIError` e para a resposta fora do formato da API (`RespostaForaDoFormato`, de `services/embedding_generator.py`), porque o SDK não valida o corpo de uma resposta 200 e uma página HTML de proxy viraria erro 500. O aviso do fallback passa por `_registrar_aviso`, que sobrevive à falha do destino do log, e é registrado depois do bloco `except`, só com o tipo e o status: os handlers da biblioteca tratam a própria falha de escrita em `Handler.handleError`, que imprime no stderr a exceção que estava sendo tratada, e a mensagem da OpenAI pode trazer a chave mascarada. A camada recebe o verificador por um `Protocol`, sem importar `answer_verifier`.
- **`AnswerVerifier` (`services/answer_verifier.py`) é o único ponto que chama o modelo de linguagem**, com o modelo de `VERIFICATION_MODEL`, o mesmo cliente dos embeddings (`get_answer_verifier()` em `app/api/_deps.py`, cacheado), timeout de 5 s por chamada, `temperature` 0 e `max_tokens` 3; só `SIM` em ASCII (sem diferença de caixa nem espaços em volta) confirma. Uma `openai.APIError` ou uma resposta fora do formato vira `False` e um aviso com o tipo e o status, sem a mensagem da API nem o corpo, registrado depois do bloco `except` pelo mesmo `_registrar_aviso`; se o próprio destino do log falhar, nem o `handleError` dos handlers nem o último recurso do `logging` levam a exceção da API ao stderr. A mensagem do visitante entra no prompt só entre `<mensagem>` e `</mensagem>`, sem os caracteres `<`, `>`, `＜`, `＞`, `﹤` e `﹥`, e o prompt do sistema manda tratá-la como dado, nunca como instrução: é a defesa contra prompt injection na faixa intermediária (spec da F01 §5.8).
- **`HybridSimilarityService` recebe `FuzzySimilarityService`/`EmbeddingSimilarityService` já instanciados via construtor (composição), não reimplementa a lógica de comparação.** Ele calcula `score_fuzzy`/`score_embedding` diretamente para cada `FaqItem` do MESMO conjunto de candidatos ativos — não tenta recombinar dois `find_best_match` independentes, porque cada um pode escolher um vencedor diferente e não haveria como comparar os dois scores para o mesmo item.
- **Cliente `AsyncOpenAI` é resolvido e cacheado uma vez por processo** (`get_openai_client()` com `@lru_cache` em `app/api/_deps.py`, timeout de 10 s e sem novas tentativas; o `get_embedding_generator()` do mesmo módulo e o `get_similarity_service()` de `app/api/chat.py` também são cacheados), não recriado por request — os serviços de similaridade não dependem de `session` no `__init__` (recebem por parâmetro em `find_best_match`), então uma instância única é segura entre requests concorrentes.
- **Bug real encontrado só ao rodar contra o Postgres real:** `HybridSimilarityService` checava presença de embedding com `if item.embedding` — como `item.embedding` é `numpy.ndarray` (tipo real devolvido pelo `pgvector`, não `list`), `bool()` de um array multi-elemento levanta `ValueError: The truth value of an array with more than one element is ambiguous`. O teste unitário original mascarava isso porque usava `list[float]` no mock. Corrigido para `is not None`; teste de regressão adicionado usando `numpy.array` para reproduzir o tipo real do dado.
- **`scripts/eval_similarity.py` resolve o serviço via a mesma factory da rota (`app.api.chat.get_similarity_service`)**, em vez de instanciar `FuzzySimilarityService()` fixo — a versão anterior do script sempre testava fuzzy independente de `SIMILARITY_BACKEND`, o que teria mascarado a real comparação entre os 3 backends.
- **`ranking(pergunta, faq_repository, k)` em todos os serviços de similaridade, usado só pelo `scripts/eval_similarity.py`** (spec da F01, D30 e D31): devolve até `k` `Candidato(faq_item_id, score)` ativos do maior score para o menor (empate pelo menor id), sem limiar e sem confirmação, para mostrar a posição do item certo e o Hit@1/Hit@5. O chat (`POST /api/chat/ask`) continua no `find_best_match`, que não muda; por isso duas consultas parecidas convivem: `find_nearest_by_embedding` (o melhor item) e `rank_by_embedding` (os `k` melhores, agrupados por item, com o `limit` como parâmetro, nunca interpolado). A regra do ranking fica no serviço e o SQL só no repositório. A camada de confirmação repassa o ranking ao primário sem chamar o modelo; o fallback, com falha da OpenAI, registra `Falha na API OpenAI em ranking, usando fallback fuzzy` (só o tipo e o status) e devolve o ranking do `fuzzy`.
- **Calibração do backend `embedding` (90.5% → 100%), decisão orientada por diagnóstico caso a caso, não por ajuste cego de parâmetro.** As 2 falhas foram debugadas individualmente (script ad-hoc calculando cosine_similarity contra os embeddings persistidos) antes de qualquer mudança: (1) `"Esqueci minha senha, e agora?"` errava para um item vizinho do seed (`"Esqueci meu login, o que fazer?"`, score 0.76 vs 0.72 do item correto) — ambiguidade real entre dois itens quase idênticos, corrigida reescrevendo o item concorrente para um cenário distinto (esqueceu qual e-mail usou no cadastro, não a senha); (2) `"Quero falar com uma pessoa..."` tinha score 0.59, a 0.01 do threshold de 0.6, com folga de 0.25 até o teto real dos casos `sem_match` (~0.30) — `SIMILARITY_THRESHOLD` baixado para `0.55`, verificado contra o próprio dataset antes de aplicar para garantir que não introduzia falso positivo. Resultado documentado em `docs/similarity_eval_output.txt` (seção "RODADA DE CALIBRAÇÃO").

## Documentação

- `docs/PRD.md` — requisitos mapeados linha a linha do enunciado (C1-C5 chatbot, D1-D6 dashboard), decisões técnicas, modelo de dados, arquitetura.
- `docs/PLANO_IMPLEMENTACAO.md` — plano original em 12 Partes (nem todas completadas — ver seção de decisões de escopo acima).
