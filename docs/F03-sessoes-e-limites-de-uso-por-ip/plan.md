# Implementation Plan: Sessões e limites de uso por IP

**Prerequisites:**
- Python 3.11 com `backend/requirements.txt` (nenhuma dependência nova no backend: `sqlalchemy`, `asyncpg`, `alembic`, `slowapi` e `uvicorn` já estão fixados).
- Node 24 (a versão do CI e da imagem do frontend desde a PR #41) com as dependências atuais do frontend (nenhuma dependência nova).
- Postgres 16 com pgvector (imagem `pgvector/pgvector:pg16`) para as migrations e para os testes de integração (`TEST_DATABASE_URL`).
- Variáveis novas do backend: `IP_HASH_SECRET` (obrigatória com `DEMO_MODE=1`), `DEMO_SESSIONS_PER_IP`, `DEMO_QUESTIONS_PER_SESSION`, `DEMO_QUESTIONS_PER_MINUTE`, `DEMO_CYCLE_DAYS`, `DEMO_BLOCK_DAYS` e `DEMO_CONTACT_EMAIL`, com os padrões do PRD.
- Frontend: `NEXT_PUBLIC_DEMO=1` liga o fluxo de sessão (flag existente).
- No deploy, fora do produto: a migration nova é aplicada no Neon pela máquina local (`alembic upgrade head`, como já documentado no README), e o dono do projeto define `IP_HASH_SECRET` no projeto `faq-chatbot-api` antes do deploy, senão o backend não sobe. Depois do deploy, o dono confere DEP-NETWORKS-01 (duas redes na demo publicada; item `owner-executed` do contrato).

### Stage 1: Configuração, identidade e persistência

**1. Configuração do modo demonstração** - Acrescentar ao `Settings` os limites, o contato e o segredo do hash, com os padrões do PRD, e a validação que recusa `DEMO_MODE=1` sem `IP_HASH_SECRET`. Ver spec, Seção 4 (Backend) e Seção 3 (Decisions).

**2. Relógio injetável** - Criar a fonte única de hora usada por todas as regras de F03, com o relógio do sistema em produção e um relógio controlável que só entra por substituição em processo. Ver spec, Seção 3.

**3. Identificação e hash do visitante** - Criar a extração do IP (primeiro endereço do `X-Forwarded-For` ou endereço da conexão) e o HMAC-SHA256 que é o único valor gravado. Ver spec, Seção 1 (Regras de negócio).

**4. Modelos e migration** - Criar os modelos e a migration das tabelas de ciclos, sessões, bloqueios e horários de mensagens, com os índices e as restrições de formato do hash. Ver spec, Seção 6.

**5. Repositório de limites** - Implementar o acesso a dados de F03: locks consultivos por IP, ciclo aberto, criação de ciclo, sessão e bloqueio, janela de mensagens e reserva atômica de pergunta. Ver spec, Seções 3 e 6.

### Stage 2: Regras e API

**6. Textos do modo demonstração** - Centralizar as mensagens de bloqueio, de limite da conversa, de limite da demonstração, de 429, de 410 e de 503, com a substituição de `DEMO_CONTACT_EMAIL`. Ver spec, Seção 5.

**7. Serviço de sessões e limites** - Implementar as regras de sessão, ciclo, bloqueio, perguntas por sessão e limite por minuto sobre o repositório e o relógio, incluindo a interface pública que F04 e F06 vão consumir e o ponto de extensão de classificação de entrada, que em F03 aceita tudo. Ver spec, Seção 5 (Interface de serviço) e Seção 4.

**8. Rotas de chat** - Criar a criação de sessão e adaptar a rota de pergunta à ordem de verificações do PRD no modo demonstração, mantendo o modo normal intacto e isentando o limite em memória quando o modo demonstração está ligado. Ver spec, Seção 5.

**9. Inicialização e privacidade do log** - Fazer o backend recusar a subida sem o segredo do hash no modo demonstração e esconder o endereço do cliente no log de acesso do servidor nesse modo. Ver spec, Seção 3 (Baseline probes) e Seção 4.

### Stage 3: Frontend

**10. Tipos e cliente HTTP** - Acrescentar os tipos de sessão, de bloqueio e dos campos novos da resposta, e expor o corpo da resposta nos erros de API. Ver spec, Seção 4 (Frontend).

**11. Sessão por carregamento** - Criar o hook que abre exatamente uma sessão por carga da página, com a criação em andamento e o último estado guardados numa variável do módulo, só na memória, reaproveitados quando a janela de chat monta de novo na mesma carga (decisão do dono em 09/12/2026; spec, Seção 3, "Uma sessão por carga da página"). Uma criação que falhou não fica guardada. O hook expõe os estados de preparação, bloqueio, encerramento, expiração e indisponibilidade. Ver spec, Seção 1 (Fluxos de UX).

**12. Janela de chat e cartão de bloqueio** - Ligar o hook à janela de chat no modo demonstração e criar o cartão de bloqueio e o texto com e-mail clicável, com estilos nos temas claro e escuro. Fora do modo demonstração, a tela continua como hoje. Ver spec, Seção 1 (Fluxos de UX) e Seção 4.

### Stage 4: Ambiente de demonstração e documentação

**13. Stack local do modo demonstração** - Criar a sobreposição do Docker Compose com o backend em modo demonstração e o build do frontend com a flag de demonstração, permitir o argumento de build no Dockerfile do frontend e separar a configuração do Playwright do modo demonstração da padrão. Ver spec, Seção 4 (Infra e documentação).

**14. Pipeline de CI** - Dar ao job de backend um Postgres de serviço e a variável de conexão de teste, para que as verificações que dependem de banco real rodem no CI. Ver spec, Seção 3 (Assumptions and Decisions) e Seção 4.

**15. Variáveis documentadas** - Acrescentar as variáveis novas ao `.env.example` e à tabela de variáveis do README, sem informar os prazos usados na demo publicada. Ver spec, Seção 4 (Infra e documentação).
