# Implementation Plan: Detecção de entradas inválidas

**Prerequisites:**
- Python 3.11 com `backend/requirements.txt` (nenhuma dependência nova: a classificação usa a `normalize_text` existente e a biblioteca padrão).
- Node 24 com as dependências atuais do frontend (nenhuma dependência nova).
- Postgres 16 com pgvector (imagem `pgvector/pgvector:pg16`) para a migration nova e os testes de integração (`TEST_DATABASE_URL`, banco local com `test` no nome).
- A F03 implantada: sessão de chat, operação de bloqueio, relógio injetável, `docker-compose.demo.yml` e `playwright.demo.config.ts`.
- Variável nova do backend: `DEMO_INVALID_ATTEMPTS_LIMIT` (padrão 3).
- No deploy: a migration `0005` precisa estar aplicada no Neon de produção quando o backend novo entrar no ar. O deploy não aplica migrations sozinho (Stage 4).

### Stage 1: Classificação

**1. Vocabulário comum e conjunto de entradas sem sentido** - Escrever a lista versionada de palavras comuns do português do Brasil a partir de categorias gramaticais gerais, sem consultar os conjuntos de avaliação da F01, e o conjunto de 10 entradas sem sentido usado pelos testes. Ver spec, Seção 3 (D-09, D-10).

**2. Classificação e vocabulário de referência** - Trocar o gancho que a F03 deixou por uma classificação pura, que aplica os três tipos na ordem do PRD sobre o texto normalizado, e por um classificador que junta a lista comum ao vocabulário dos itens ativos a cada consulta. Ver spec, Seção 1 (Regras de negócio) e Seção 4.

### Stage 2: Efeito, persistência e rota

**3. Configuração e mensagens** - Acrescentar o limite de entradas inválidas ao objeto de configuração e as duas mensagens de reescrita aos textos da demo. Ver spec, Seção 4 e Seção 5.

**4. Tabela de tentativas inválidas** - Criar o modelo e a migration da tabela que guarda cada tentativa, com o hash do IP e sem o texto. Ver spec, Seção 6.

**5. Repositório de tentativas** - Gravar a tentativa e a última mensagem da sessão e contar as tentativas da sessão numa transação, com a linha da sessão travada, para que requisições simultâneas não passem do limite. Ver spec, Seção 3 (D-12).

**6. Encerramento de sessão na interface da F03** - Expor no serviço de limites da demo o encerramento de uma sessão sem bloqueio, usado quando a operação de bloqueio falha. Ver spec, Seção 3 (D-14).

**7. Efeito da entrada inválida** - Criar o serviço que grava a tentativa, decide o bloqueio na 3ª entrada da sessão e trata as duas falhas do PRD, com os logs sem IP nem hash. Ver spec, Seção 3 (D-13, D-14).

**8. Rota de perguntas no modo demonstração** - Ligar o classificador e o serviço novo à rota depois do limite por minuto, devolvendo a resposta de reescrita, o 403 de bloqueio ou o 410, e acrescentar o campo de entrada inválida ao corpo da demo. Ver spec, Seção 5.

### Stage 3: Frontend, E2E e documentação

**9. Janela de chat** - Mostrar a resposta de reescrita como mensagem do bot sem o selo de "sem resposta", mantendo o contador que vem na resposta. Ver spec, Seção 3 (D-15).

**10. E2E da demo** - Acrescentar ao conjunto de testes da stack de demonstração o fluxo em que três entradas inválidas levam ao cartão de bloqueio. Ver spec, Seção 3 (D-19).

**11. Documentação** - Acrescentar a variável nova ao `.env.example` e à tabela de variáveis do README, e o passo de classificação ao fluxo de `/ask` em `docs/ARQUITETURA.md`. Ver spec, Seção 4 (Documentação).

### Stage 4: Migration no Neon de produção (owner)

**12. Aplicar a migration 0005 no Neon** - Depois do merge, aplicar `alembic upgrade head` contra o banco de produção e conferir com `alembic current` que ele está na `0005`. Sem isso, a primeira entrada inválida na demo publicada falha por falta da tabela.
