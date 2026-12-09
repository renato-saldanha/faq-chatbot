# Implementation Plan: Atualização de dependências do frontend

**Prerequisites:**
- Node 20 (a versão do CI na F08; desde a PR #41, o CI usa Node 24) ou mais novo, com npm 9 ou mais novo, para manter o `frontend/package-lock.json` em lockfileVersion 3.
- Acesso ao registro público do npm (`registry.npmjs.org`) para instalar `next@16.4.6` e `eslint-config-next@16.4.6` e rodar `npm audit`.
- CLI `gh` autenticada no repositório, para abrir o PR e conferir os jobs do CI na branch da mudança.
- Docker com Docker Compose, opcional, para rodar o e2e localmente antes do CI (o `.env` da raiz igual ao `.env.example`, como no job `e2e`).
- Nenhuma variável de ambiente nova e nenhuma mudança na Vercel.

### Stage 1: Atualização das dependências do frontend

**1. Manifesto do frontend** - Atualizar `next` e `eslint-config-next` para `16.4.6` no `frontend/package.json`, com versão fixa no mesmo formato atual, e remover `zod` das dependências, conforme a Seção 3 da spec (Technical Decisions e Assumption 2).

**2. Lockfile regenerado** - Regenerar o `frontend/package-lock.json` do zero a partir do manifesto atualizado e versioná-lo junto com ele, seguindo a abordagem da Seção 3 da spec (Assumption 3).

**3. Registro dos alertas restantes** - Comparar a auditoria completa do frontend com a de 27/11 e registrar na descrição do PR cada alerta novo, com a decisão tomada, inclusive a cadeia do `vitest` 2.x mantida fora do escopo, conforme as Assumptions 1 e 5 da spec.
