---
name: core
description: Visão geral do produto, stack, arquitetura, estrutura e comandos do projeto. Carregado sempre.
---

## Projeto

Demo pública do FAQ Chatbot na Vercel (frontend `faq-chatbot-psi.vercel.app`, backend `faq-chatbot-api.vercel.app`, banco Neon com pgvector). Esta versão liga a busca semântica (`embedding`, OpenAI `text-embedding-3-small`) e acrescenta as proteções de uma IA paga exposta ao público: sessões e limites por IP, entradas inválidas barradas antes da API, restauração diária da base e um teste da demo no ar.
Público: recrutadores e avaliadores técnicos que testam a demo em poucos minutos, e o dono do projeto, que paga a API e mantém a demo no ar.
Fonte da verdade: `docs/prd-demo/PRD.md`, com o progresso em `docs/prd-demo/prd_progress.json`. O PRD original do projeto é `docs/PRD.md`.

## Arquitetura

- Chat público: `POST /api/chat/ask` → serviço de chat → busca por similaridade (`fuzzy`, `embedding` ou `hybrid`) → item de FAQ. A similaridade do embedding é calculada no Postgres, contra o vetor do item e os das paráfrases dele; na faixa intermediária, um modelo de linguagem confirma o item antes da resposta; com a OpenAI indisponível, a busca cai para o `fuzzy` com limiar próprio (PRD §1, §6 F01).
- No modo demonstração (`DEMO_MODE=1`), cada carregamento da página abre uma sessão (`POST /api/chat/session`), e os limites por IP valem antes da busca (PRD §6 F03).
- Painel do admin: `/api/faq/*` e `/api/metrics/*`, protegidos pela sessão de admin (OTP por e-mail e JWT em cookie httpOnly) (`docs/ARQUITETURA.md`).
- Backend em camadas: rota → serviço → repositório → modelo; cada camada só conhece a de baixo (`docs/ARQUITETURA.md`).
- O frontend repassa `/api/*` ao backend por `rewrites` do Next, na mesma origem (README, "Deploy na Vercel").

## Stack

- Backend: Python 3.11, FastAPI, SQLAlchemy 2.0 assíncrono (asyncpg), Alembic, Pydantic v2; similaridade com `rapidfuzz` e `openai`.
- Banco: PostgreSQL 16 com pgvector (Neon na demo).
- Frontend: Next.js 16 (App Router), TypeScript, TanStack Query, Zustand, Vitest e Playwright.
- IA: OpenAI `text-embedding-3-small`, vetor de 1.536 dimensões; `gpt-4.1-mini` na confirmação da faixa intermediária.
- Deploy: Vercel (dois projetos); Docker Compose para rodar localmente.

## Estrutura

- `backend/app/api/` — rotas: `chat.py` (público), `faq.py`, `metrics.py` e `auth.py` (admin), `_deps.py` (proteção da sessão de admin).
- `backend/app/services/` — regra de negócio (chat, similaridade, autenticação).
- `backend/app/repositories/` — acesso a dados.
- `backend/app/models/` — modelos SQLAlchemy.
- `backend/app/auth/` — OTP e JWT do admin.
- `backend/alembic/` — migrations.
- `backend/scripts/` — seed, avaliação de similaridade e conjuntos de avaliação.
- `backend/tests/` — testes do backend (pytest).
- `frontend/src/` — app Next (`app`, `components`, `lib`, `stores`, `types`).
- `frontend/e2e/` — testes de ponta a ponta (Playwright).
- `docs/` — PRDs, arquitetura, checklist e uma pasta por funcionalidade com spec, plano e contrato.

## Comandos

- Rodar tudo localmente: `docker compose up --build` na raiz (o backend aplica as migrations e o seed no primeiro boot).
- Backend: instalar com `cd backend && pip install -r requirements.txt`; verificar com `cd backend && ruff check . && ruff format --check . && mypy . && pytest -v`.
- Frontend: instalar com `cd frontend && npm ci`; verificar com `cd frontend && npm run lint && npm run typecheck && npm run test && npm run build`.
- Ponta a ponta: `cd frontend && npx playwright test`, com a stack do Compose de pé.

## Fluxo de trabalho

Código novo e bugfix seguem as regras de processo de `regras-inviolaveis.md` (Regras 11, 14). Ao introduzir elemento novo (biblioteca, padrão, convenção ou camada), e antes de finalizar, avalie se uma regra inviolável, uma regra por caminho, o `CLAUDE.md` ou a documentação precisam mudar.
