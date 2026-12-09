# Technical Specification: Atualização de dependências do frontend

## 1. Technical Overview

**What:** a feature atualiza o manifesto do frontend. O `next` sobe de `16.4.3` para `16.4.6`, com versão fixa (sem prefixo), e o `eslint-config-next` acompanha na mesma versão. O `zod` sai de `dependencies`, e o `frontend/package-lock.json` é regenerado e versionado. Nenhum arquivo de código, estilo ou configuração do frontend muda: a entrega se resume a `frontend/package.json` e `frontend/package-lock.json`, mais o registro dos alertas restantes na descrição do PR.

**Why:** a auditoria de 27/11 apontou 7 alertas moderados no `next` 16.4.3 e 1 alerta alto no `zod`, que está declarado sem nenhum `import`. Em 04/12, o `npm audit` do frontend lista 17 alertas (11 moderados, 3 altos, 3 críticos). Os 7 do `next` valem para a faixa `16.0.0 - 16.4.4`, e a 16.4.6 já está fora dela. A remoção do `zod` tira o único alerta alto das dependências de produção. Os demais altos e críticos vêm de devDependencies. Parte some quando o lockfile é regenerado (`cross-spawn`, `ws`, `minimatch`, o `zod` transitivo). A outra parte é a cadeia do `vitest` 2.x, que fica fora do escopo (ver Seção 3, Assumptions).

**Scope:**

**Included:**
- `frontend/package.json`: `next` em `16.4.6` e `eslint-config-next` em `16.4.6`, os dois sem prefixo `^`/`~`, como hoje. O `eslint-config-next` continua em `devDependencies`. O `zod` sai de `dependencies` e não aparece em nenhuma outra seção.
- `frontend/package-lock.json`: regenerado do zero com `npm install` a partir do manifesto atualizado, e versionado.
- Verificação:
  - `npm audit --omit=dev` em `frontend/` sem alertas altos nem críticos. É a redação aprovada pelo dono do projeto em 04/12/2026 no lugar do texto do PRD; ver Assumptions.
  - `npm audit` completo sem nenhum alerta do `next` (os 7 de 27/11) nem do `zod`.
  - `next build` com a 16.4.6 sem o aviso de versão vulnerável.
  - Os jobs `backend`, `frontend` e `e2e` do CI verdes na branch da mudança.
- Registro na descrição do PR, com a decisão tomada, de cada alerta do `npm audit` completo que não existia em 27/11. Em 04/12, são os alertas da cadeia do `vitest` 2.x.

**Excluded / Deferred:**
- Upgrade do `vitest` para a major 5, junto com `vite` e `@vitejs/plugin-react`, que eliminaria os alertas restantes da auditoria completa. O PRD limita a F08 a `next`, `eslint-config-next`, `zod` e lockfile.
  - Atualização em 08/12/2026: feito depois da F08, na PR #41. O `vitest` foi para a 5.1.2, com `vite` 8.4.2 e `@vitejs/plugin-react` 5.2.0, e a auditoria completa ficou sem alertas.
    - O `vitest` 5 exige Node 22.12 ou mais novo, então o CI e a imagem do frontend passaram para Node 24.
    - A imagem passou a instalar com `npm ci` a partir do lockfile. O `npm install` sem lockfile, no npm 10 do Node 20, quebrava com o conjunto novo.
    - Fica um aviso do `vite` 8: ele carrega o `vitest.config.ts`, que é ESM, como CJS. O aviso só informa. Renomear o arquivo para `.mts` tiraria o arquivo da checagem de tipos e mexeria no contrato da F03. Resolver quando chegar a atualização para o `vite` 9 ou quando o aviso virar erro.
- Upgrade do `next` para a `16.5.0` (a `latest` no registro em 04/12): o PRD fixa a `16.4.6`.
- Mudanças no `frontend/Dockerfile`, no `.github/workflows/ci.yml` ou em qualquer arquivo de `frontend/src`, `frontend/e2e` e da configuração do frontend.
- Qualquer mudança de aparência ou de comportamento da demo.

### Regras de negócio (PRD Capabilities)

1. **`next`:** sobe de `16.4.3` para `16.4.6`, com versão fixa, no mesmo formato atual (string exata, sem prefixo).
2. **`eslint-config-next`:** acompanha a mesma versão do `next` (`16.4.6`, sem prefixo).
3. **`zod`:** sai de `dependencies`. Não há nenhum `import` de `zod` em `frontend/src` nem em nenhum outro arquivo versionado do frontend (probe na Seção 3).
4. **`package-lock.json`:** é regenerado com `npm install` e versionado.
5. **Verificação:** a auditoria não aponta alertas altos nem críticos nas dependências de produção (redação aprovada) nem os 7 alertas moderados do `next` de 27/11. Os gates do CI passam: `lint`, `typecheck`, `test`, `build` e o job de e2e.
6. **Alertas novos:** todo alerta do `npm audit` que não existia em 27/11 é registrado na descrição do PR, com a decisão tomada.

### Fluxos (PRD Experience)

1. O dono do projeto roda `npm ci && npm audit --omit=dev` em `frontend/` e não vê nenhum alerta `high` nem `critical`. O PRD descrevia `npm ci && npm audit` com `0 high, 0 critical`; a redação aprovada restringe a afirmação às dependências de produção (ver Assumptions).
2. A demo continua com a mesma aparência e o mesmo comportamento depois do deploy, e o e2e confirma chat, login e painel.

## 2. Architecture Impact

**Componentes afetados:**
- `frontend/package.json` (modificado): manifesto de dependências.
- `frontend/package-lock.json` (regenerado): árvore resolvida e versionada.

**Consumidores, sem modificação:**
- `.github/workflows/ci.yml`: os jobs `frontend` e `e2e` instalam o frontend com `npm ci` a partir do lockfile. O job `backend` não lê nada do frontend.
- `frontend/Dockerfile`: a imagem usada pelo job `e2e` (via `docker-compose.yml`) copia só o `package.json` e roda `npm install` sem lockfile. As duas versões fixas valem também ali; as demais dependências com `^` resolvem para a versão mais nova da faixa no momento do build, como já acontece hoje.
- `frontend/eslint.config.mjs`: importa `eslint-config-next/core-web-vitals`, entrada que continua existindo na 16.4.6 (o lint passa nas cópias de probe).
- O build do frontend na Vercel, que instala a partir do lockfile versionado.

```mermaid
graph TD
    A["frontend/package.json"] --> B["frontend/package-lock.json (regenerado)"]
    B --> C["CI job frontend: npm ci, lint, typecheck, test, build"]
    B --> D["CI job e2e: npm ci para o Playwright"]
    A --> E["frontend/Dockerfile: npm install sem lockfile"]
    E --> F["CI job e2e: docker compose"]
    D --> F
    B --> G["npm audit e npm audit --omit=dev"]
    B --> H["Build do frontend na Vercel"]
```

## 3. Technical Decisions

| Decision | Chosen Approach | Alternative Considered | Trade-off |
|----------|----------------|----------------------|-----------|
| Formato das versões no manifesto | `npm install --save-exact next@16.4.6 eslint-config-next@16.4.6`, que grava `"16.4.6"` sem prefixo nas duas seções atuais | `npm install next@16.4.6 eslint-config-next@16.4.6` sem `--save-exact` | Sem `--save-exact`, o npm grava `^16.4.6` e quebra a regra de versão fixa do PRD. A versão fixa exige atualização manual a cada patch |
| Como regenerar o lockfile | Depois de atualizar o manifesto e remover o `zod` (`npm uninstall zod`), apagar `frontend/node_modules` e `frontend/package-lock.json` e rodar `npm install` com npm 9 ou mais novo (lockfileVersion 3, como hoje) | Atualização incremental sobre o lock atual (só `npm install --save-exact ...` e `npm uninstall zod`) | A atualização incremental mantém o `zod` 3.25.76 transitivo (via `eslint-plugin-react-hooks@7.1.1`, ainda com o alerta alto) e também `cross-spawn` (crítico) e `ws` (alto). A regeneração completa elimina os três, mas troca as versões transitivas dentro das faixas atuais e gera um diff maior no lockfile. Lint, typecheck, test e build passaram com o lock regenerado |
| Alertas restantes da auditoria completa | Manter a cadeia do `vitest` 2.x e registrar cada alerta e a decisão na descrição do PR | Subir o `vitest` para a 5 | O `npm install -D vitest@5.1.2` falha com `ERESOLVE` (dependência par `vite@"^6.4.0 \|\| ^7.0.0 \|\| ^8.0.0"`) e exigiria subir também `vite` e `@vitejs/plugin-react`, fora do escopo da F08 |

### Assumptions and Decisions (Auto-Accept Policy)

Cada item abaixo é uma decisão que o PRD não fixou ou uma divergência aprovada. Entre parênteses está a origem (a linha da Auto-Accept Policy ou a aprovação do dono). Todas podem ser revistas pelo dono do projeto.

1. **Divergência do PRD aprovada.** O dono do projeto aprovou em 04/12/2026 esta redação para o critério "`npm audit` em `frontend/` não aponta alertas altos nem críticos.": "`npm audit --omit=dev` em `frontend/` não aponta alertas altos nem críticos." (Baseline probe `out-of-reach`, redação aprovada pelo dono). O motivo: os alertas altos e críticos restantes da auditoria completa vêm da cadeia do `vitest` 2.x, devDependency direta (`^2.1.8`) que a F08 não altera:
   - `vitest`, crítico: GHSA-5xrq-8626-4rwp;
   - `tinypool`, crítico: GHSA-5gmw-xhrv-c9v3 e GHSA-85c8-ppgw-ccpr;
   - `vite`, alto: GHSA-587h-7wmj-h5pm;
   - além dos moderados de `esbuild`, `@vitest/mocker` e `vite-node`.

   A correção exigiria o `vitest` 5 (o `npm audit` indica `vitest@5.1.2`, semver major) e também `vite` e `@vitejs/plugin-react`, o que está fora do escopo da F08. O contrato usa a redação aprovada em `CLI-AUDIT-01`. O Coverage Manifest mantém o texto do PRD.
2. **Versões gravadas com `npm install --save-exact`** (Technical decisions with a clear recommendation). É a única forma de o npm gravar `"16.4.6"` sem prefixo, como o PRD pede ("versão fixa, no mesmo formato atual").
3. **Lockfile regenerado do zero**, apagando `node_modules` e `package-lock.json` antes do `npm install` (Technical decisions with a clear recommendation). O PRD diz "regenerado com `npm install`". A regeneração completa é a leitura que tira o `zod` vulnerável também da árvore de desenvolvimento: ele passa a resolver para `4.6.7`, fora da faixa `<4.6.6` do alerta. Ela também tira `cross-spawn` e `ws`. A regeneração deve usar npm 9 ou mais novo, para manter o lockfileVersion 3.
4. **Os 7 alertas do `next` de 27/11** são os 7 que a auditoria de 04/12 lista para `next 16.0.0 - 16.4.4` (Partial PRD specifications): GHSA-mfr8-8qww-v76h, GHSA-vc7v-qv4w-wrv8, GHSA-7qx7-33qx-rqx2, GHSA-f3mh-rxg3-f5g2, GHSA-pc58-hwjq-p385, GHSA-rhh4-g77r-r9qj e GHSA-vvgp-ww4w-46vf. `CLI-AUDIT-02` verifica que nenhum alerta aponta o pacote `next`, o que cobre os 7.
5. **Conteúdo do registro de alertas novos no PR** (Partial PRD specifications). A descrição do PR lista cada pacote da auditoria completa com severidade, GHSA e decisão. Em 04/12, com o lock regenerado, ficam `vitest` e `tinypool` (críticos), `vite` (alto) e `esbuild`, `@vitest/mocker` e `vite-node` (moderados). Decisão: mantidos; a correção exige o `vitest` 5 com `vite` e `@vitejs/plugin-react`, fora do escopo da F08. Esse registro não vira item de contrato, porque depende de a entrega abrir um PR.
6. **Quality gates incluídos sem consulta** (Quality gates clarification, detected gates), a partir de `.github/workflows/ci.yml`, `backend/pyproject.toml` e `frontend/package.json`:
   - backend: `ruff check .`, `ruff format --check .`, `mypy .`, `pytest -v`;
   - frontend: `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`;
   - e2e: `npx playwright test` com a stack do Docker Compose.

   O projeto não tem script que agrupe os gates.
7. **Superfícies do contrato: `CLI` e `E2E`** (Contract surface set ambiguous). A feature não tem endpoint nem tela nova. Os sinais do PRD são comandos (`npm ci && npm audit`, os jobs do CI) e a confirmação do e2e de que chat, login e painel continuam funcionando.
8. **Verificação dos jobs do CI pelo `gh`** (Partial PRD specifications). O workflow `CI` roda em `push` para o `master` e em `pull_request`. Na branch da mudança, ele só roda com um PR aberto. `CLI-GATES-02` filtra a execução pelo commit atual (`gh run list --commit`) e só pode ser exercitado depois do push e da abertura do PR.
9. **Aviso de segurança do `next build`** (Technical decisions with a clear recommendation). Com a 16.4.3, o `next build` consulta os alertas do registro do npm. Na cópia de probe, a primeira execução parou com `Error [SecurityFatalError]: Your version of Next.js is affected by a known security vulnerability.` (exit 1), e a segunda terminou com o aviso. Com a 16.4.6, não há aviso. `CLI-GATES-01` registra essa ausência.
10. **Risco: base de alertas viva.** `npm audit` e o aviso do `next build` dependem da base de alertas do registro do npm no momento da execução. Os resultados acima são de 04/12/2026. Um alerta publicado depois para uma dependência de produção, ou para o próprio `next` 16.4.6, torna `CLI-AUDIT-01`, `CLI-AUDIT-02` ou `CLI-GATES-01` falsos sem mudança no código.
11. **Risco: versões do Node.** Os probes rodaram com Node 24.11.1 e npm 11.6.2; o CI usa Node 20. O lockfile regenerado é lockfileVersion 3, lido sem problema pelo npm 10 do Node 20. Atualização em 08/12/2026: desde a PR #41, o CI e a imagem do frontend usam Node 24.
12. **Itens sem probe com a mudança** (Baseline probe `unprobed`). O job `e2e` e `E2E-COMPORTAMENTO-01` exigem `docker compose` com portas fixas (5432, 8000, 3000), proibido no ambiente em que este documento foi gerado. O job `e2e` passou no último CI do `master` (commit `f92247c`). O job `backend` não é afetado: a F08 não altera nada em `backend/`, e ele também passou no mesmo CI.
13. **Base do E2E** (Persistent-state seeding convention). A `base-seed` do contrato vem do entrypoint do backend (`alembic upgrade head` e `python -m scripts.seed_faq`), como no job `e2e` atual. Nenhum dado novo é necessário.

### Baseline probes

Os resultados "com a mudança" vieram de cópias descartáveis dos arquivos versionados de `frontend/` (`git archive HEAD frontend`), nunca do `frontend/` do repositório. O script `probe-f08-upgrade.sh`, reproduzido abaixo da tabela, recria a cópia, aplica a mudança e roda os probes:
- `bash probe-f08-upgrade.sh` faz a atualização incremental sobre o lock atual. Em 04/12, os mesmos passos foram executados um a um.
- `REGEN=1 bash probe-f08-upgrade.sh` regenera o lockfile do zero, que é a abordagem escolhida. Em 04/12, o script rodou exatamente assim.
- `SKIP_CHANGE=1 bash probe-f08-upgrade.sh` mostra o estado atual sem escrever `.next/` nem `tsconfig.tsbuildinfo` no repositório. Os gates "atual" foram medidos assim, com passos equivalentes.

Os comandos `npm --prefix frontend audit`, `npm --prefix frontend pkg get`, `npm --prefix frontend ls`, `git grep`, `npm view` e `gh` rodaram direto da raiz do repositório.

| Item | Claim | Command | Observed (copied) | Verdict |
|------|-------|---------|-------------------|---------|
| CLI-VERSOES-01 (pré-condição) | `next@16.4.6` e `eslint-config-next@16.4.6` estão publicados no npm | `npm view next@16.4.6 version` e `npm view eslint-config-next@16.4.6 version` | `16.4.6` e `16.4.6` | holds |
| CLI-VERSOES-01 | Remover o `zod` não quebra código: nenhum arquivo versionado do frontend além do manifesto cita `zod` | `git grep -n "zod" -- frontend ':!frontend/package-lock.json'` | `frontend/package.json:24:    "zod": "^3.24.1",` (única linha) | holds |
| CLI-VERSOES-01 | O `npm pkg get` mostra as duas versões em `16.4.6` e omite as chaves de `zod` | `npm --prefix frontend pkg get dependencies.next devDependencies.eslint-config-next dependencies.zod devDependencies.zod` | Atual: `"dependencies.next": "16.4.3"`, `"devDependencies.eslint-config-next": "16.4.3"`, `"dependencies.zod": "^3.24.1"`, sem `devDependencies.zod`. Com a mudança (`REGEN=1`): `"dependencies.next": "16.4.6"`, `"devDependencies.eslint-config-next": "16.4.6"`, nenhuma chave de `zod` | changed-by-feature (`frontend/package.json`) |
| CLI-VERSOES-02 | A árvore instalada pelo lockfile tem as duas versões, sem marcação de inconsistência | `npm --prefix frontend ls next eslint-config-next --depth=0` | Atual: `+-- eslint-config-next@16.4.3` e `` `-- next@16.4.3 ``, exit 0. Com a mudança (`REGEN=1`): `+-- eslint-config-next@16.4.6` e `` `-- next@16.4.6 ``, sem `invalid` nem `missing` | changed-by-feature (`frontend/package-lock.json`) |
| CLI-AUDIT-01 (redação aprovada) | `npm audit --omit=dev` não aponta alertas altos nem críticos | `npm --prefix frontend audit --omit=dev` e `REGEN=1 bash probe-f08-upgrade.sh` | Atual: `2 vulnerabilities (1 moderate, 1 high)` (`next` moderado, `zod` alto). Incremental (cópia): `found 0 vulnerabilities`. Lock regenerado (`REGEN=1`): `found 0 vulnerabilities` | changed-by-feature (remoção do `zod` e `next` 16.4.6 em `frontend/package.json`) |
| CLI-AUDIT-01 (texto do PRD) | `npm audit` completo não aponta alertas altos nem críticos | `npm --prefix frontend audit`, `bash probe-f08-upgrade.sh` e `REGEN=1 bash probe-f08-upgrade.sh` | Atual: `17 vulnerabilities (11 moderate, 3 high, 3 critical)`. Incremental: `16 vulnerabilities (10 moderate, 3 high, 3 critical)`. Lock regenerado: `6 vulnerabilities (3 moderate, 1 high, 2 critical)`, com `critical tinypool`, `high vite` e `critical vitest` | out-of-reach (cadeia do `vitest` 2.x, devDependency que a F08 não altera; redação aprovada pelo dono em 04/12/2026: "`npm audit --omit=dev` em `frontend/` não aponta alertas altos nem críticos.", linha anterior) |
| CLI-AUDIT-02 | Nenhum alerta aponta o pacote `next` | `npm --prefix frontend audit` e `REGEN=1 bash probe-f08-upgrade.sh` | Atual: bloco `next  16.0.0 - 16.4.4` com `Severity: moderate` e os 7 GHSAs. Incremental e lock regenerado: nenhum bloco `next` | changed-by-feature (`next` 16.4.6) |
| CLI-AUDIT-02 | Nenhum alerta aponta o pacote `zod` | `npm --prefix frontend audit` e `REGEN=1 bash probe-f08-upgrade.sh` | Atual: `zod  <4.6.6` com `Severity: high` (direto, 3.25.76). Incremental: continua, com `zod@3.25.76` transitivo via `eslint-plugin-react-hooks@7.1.1`. Lock regenerado: ausente (`zod` resolve para 4.6.7) | changed-by-feature (regeneração completa do lockfile) |
| CLI-GATES-01 e quality gates do frontend | `lint`, `typecheck` e `test` passam | `SKIP_CHANGE=1 bash probe-f08-upgrade.sh`, `bash probe-f08-upgrade.sh` e `REGEN=1 bash probe-f08-upgrade.sh` | Atual, incremental e regenerado: lint `exit=0`, typecheck `exit=0`, `Test Files  9 passed (9)`, `Tests  38 passed (38)` | holds |
| CLI-GATES-01 | O `next build` termina com exit 0, anuncia `Next.js 16.4.6` e não mostra o aviso de versão vulnerável | `SKIP_CHANGE=1 bash probe-f08-upgrade.sh`, `bash probe-f08-upgrade.sh` e `REGEN=1 bash probe-f08-upgrade.sh` | Atual: a 1ª execução mostra `Error [SecurityFatalError]: Your version of Next.js is affected by a known security vulnerability.` com exit 1; a 2ª, `▲ Next.js 16.4.3 (Turbopack)` e `⚠ Your version of Next.js is affected by a known security vulnerability. This command is continuing after the upgrade reminder.` com exit 0. Incremental e regenerado: `exit=0`, `▲ Next.js 16.4.6 (Turbopack)`, sem linha de vulnerabilidade | changed-by-feature (`next` 16.4.6) |
| CLI-GATES-02 (pré-condição) | O comando lê os três jobs de uma execução do `CI` filtrada por commit, e eles passam hoje | `gh run view "$(gh run list --workflow ci.yml --commit f92247c049b9475a20e5b0d46b451e7afad3f4bc --limit 1 --json databaseId --jq '.[0].databaseId')" --json jobs --jq '.jobs[] \| "\(.name)\t\(.conclusion)"'` | `e2e (docker compose + playwright)	success`, `backend (lint + typecheck + test)	success`, `frontend (lint + typecheck + test + build)	success` (último CI do `master`, commit `f92247c`) | holds (atual). Com a mudança: unprobed (exige push da branch e PR aberto) |
| E2E-COMPORTAMENTO-01 (pré-condição) | A suíte Playwright tem os 9 testes, em 5 arquivos, que o item observa | `cd frontend && npx playwright test --list` | `Total: 9 tests in 5 files`: `auth.setup.ts` (1), `chat.spec.ts` (2), `dashboard.spec.ts` (3), `login.spec.ts` (2), `zz-chat-rate-limit.spec.ts` (1) | holds. Execução com a mudança: unprobed (exige `docker compose` com portas fixas, proibido no ambiente de geração; o job `e2e` passou no último CI do `master`) |

Tentativa registrada para a Assumption 1: numa cópia com a mudança, `npm install -D --no-audit --no-fund vitest@5.1.2` terminou com `Conflicting peer dependency: vite@8.4.1` e `peer vite@"^6.4.0 || ^7.0.0 || ^8.0.0" from vitest@5.1.2` (ERESOLVE). Na mesma cópia, `npm audit fix` sem `--force` levou a auditoria completa a `6 vulnerabilities (3 moderate, 1 high, 2 critical)`, o mesmo resultado do lock regenerado.

`probe-f08-upgrade.sh`:

```bash
#!/usr/bin/env bash
# probe-f08-upgrade.sh: rode da raiz do repositório.
# Cria uma cópia descartável dos arquivos versionados de frontend/ (git archive HEAD),
# aplica nela a mudança da F08 e roda os probes. Nunca altera o frontend/ do repositório.
#   SKIP_CHANGE=1  só instala o lockfile atual (estado de hoje), sem a mudança
#   REGEN=1        depois da mudança, apaga node_modules e package-lock.json e regenera o lockfile do zero
set -u
unset BACKEND_URL
export NEXT_TELEMETRY_DISABLED=1
COPY="$(mktemp -d)"
trap 'rm -rf "$COPY"' EXIT
git archive HEAD frontend | tar -x -C "$COPY"
cd "$COPY/frontend" || exit 1
npm ci --no-audit --no-fund > /dev/null 2>&1 || { echo "npm ci falhou"; exit 1; }
if [ "${SKIP_CHANGE:-0}" != "1" ]; then
  npm install --save-exact --no-audit --no-fund next@16.4.6 eslint-config-next@16.4.6 > /dev/null 2>&1
  npm uninstall --no-audit --no-fund zod > /dev/null 2>&1
  if [ "${REGEN:-0}" = "1" ]; then
    rm -rf node_modules package-lock.json
    npm install --no-audit --no-fund > /dev/null 2>&1
  fi
fi
echo "== package.json"
npm pkg get dependencies.next devDependencies.eslint-config-next dependencies.zod devDependencies.zod
echo "== npm ls --depth=0"
npm ls next eslint-config-next --depth=0
echo "== npm audit (resumo)"
npm audit 2>&1 | grep -E "vulnerabilit"
echo "== npm audit (pacotes por severidade)"
npm audit --json 2>/dev/null | node -e 'let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{const v=JSON.parse(s).vulnerabilities;for(const k in v)console.log(v[k].severity, k)})'
echo "== npm audit --omit=dev"
npm audit --omit=dev 2>&1 | grep -E "vulnerabilit"
echo "== lint";      npm run lint > /dev/null 2>&1;      echo "exit=$?"
echo "== typecheck"; npm run typecheck > /dev/null 2>&1; echo "exit=$?"
echo "== test";      npm run test 2>&1 | grep -E "Test Files|Tests "
echo "== build";     npm run build > build.log 2>&1;     echo "exit=$?"
grep -E "Next.js 16|security vulnerability" build.log
```

### PRD traceability

| PRD block | Spec destination |
|-----------|------------------|
| Capabilities (`next`, `zod`, `package-lock.json`, Verificação, Alertas novos) | Seção 1 (Included e Regras de negócio), Seção 3 (Technical Decisions e Assumptions 1 a 5), Seção 4 |
| Experience | Seção 1 (Fluxos), Seção 7 (suítes de regressão) |
| Section 8 (dependências: nenhuma; Wave 1; prioridade 2) | Seção 2 (nenhum consumidor de outra feature) |

## 4. Component Overview

**Frontend:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `frontend/package.json` | Modified | Manifesto de dependências do frontend | `dependencies.next` = `"16.4.6"`; `devDependencies.eslint-config-next` = `"16.4.6"`; nenhuma entrada `zod`; scripts e demais dependências inalterados |
| `frontend/package-lock.json` | Modified (regenerado do zero) | Árvore de dependências resolvida e versionada | lockfileVersion 3; `node_modules/next` e `node_modules/eslint-config-next` em 16.4.6; `zod` presente só como dependência transitiva de desenvolvimento, em versão fora da faixa vulnerável (4.6.7 em 04/12) |

**Consumidores (sem modificação):**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `.github/workflows/ci.yml` | Unchanged | Pipeline de CI | Jobs `backend (lint + typecheck + test)`, `frontend (lint + typecheck + test + build)` e `e2e (docker compose + playwright)` |
| `frontend/Dockerfile` | Unchanged | Imagem do frontend usada pelo `docker compose` | `npm install` só com o `package.json`; `next build` com `output: "standalone"` |
| `frontend/eslint.config.mjs` | Unchanged | Configuração do ESLint | Importa `eslint-config-next/core-web-vitals` da versão nova |

## 7. Testing Strategy

A feature não cria nem altera testes. A verificação usa as suítes existentes como regressão e os comandos de auditoria.

**Test File Structure:**

| Test File | Test Type | Target | Coverage Goal |
|-----------|-----------|--------|---------------|
| `frontend/src/**/*.test.tsx`, `frontend/src/lib/utils.test.ts` (9 arquivos) | Unit/componente (Vitest + Testing Library) | Componentes e páginas do frontend com o `next` 16.4.6 | Os 38 testes atuais passam |
| `frontend/e2e/*.spec.ts`, `frontend/e2e/auth.setup.ts` (5 arquivos) | E2E (Playwright contra a stack do Docker Compose) | Chat, login e painel | Os 9 testes atuais passam |
| Lint, typecheck e build | Estático/build | ESLint com `eslint-config-next` 16.4.6, `tsc --noEmit`, `next build` | Sem erros |
| `npm audit --omit=dev` e `npm audit` | Auditoria de dependências | `frontend/package-lock.json` | Nenhum alerta alto ou crítico em produção; nenhum alerta do `next` nem do `zod` na auditoria completa |

**Testes E2E existentes (regressão):**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `autentica como admin e salva a sessão` (`auth.setup.ts`) | Login completo do admin, sessão reaproveitada pelos demais specs | Sessão salva |
| `Chat público › pergunta cadastrada retorna resposta da base de conhecimento` (`chat.spec.ts`) | Pergunta literal da base | Resposta do item exibida |
| `Chat público › pergunta fora da base retorna sem_resposta` (`chat.spec.ts`) | Pergunta fora da base | Mensagem de "não encontrei" |
| `Painel admin autenticado › CRUD de FAQ ponta a ponta e reflete no chat público` (`dashboard.spec.ts`) | Criar, editar e excluir item | Mudança refletida no chat |
| `Painel admin autenticado › métricas carregam sem erro e mostram os KPIs` (`dashboard.spec.ts`) | Tela de métricas | KPIs visíveis |
| `Painel admin autenticado › logout limpa a sessão e bloqueia o acesso ao painel` (`dashboard.spec.ts`) | Logout | Acesso ao painel bloqueado |
| `dashboard redireciona para /login quando não autenticado` (`login.spec.ts`) | Acesso sem sessão | Redireciona para `/login` |
| `código errado é rejeitado e não autentica` (`login.spec.ts`) | Código inválido | Não autentica |
| `estourar o rate limit do chat mostra erro específico de 429 na bolha da pergunta` (`zz-chat-rate-limit.spec.ts`) | 11ª pergunta em 1 minuto | Mensagem de 429 na bolha |
