import { execSync } from "node:child_process";
import { expect, test, type BrowserContext, type Page, type Response } from "@playwright/test";

// Stack: docker compose -f docker-compose.yml -f docker-compose.demo.yml up -d --build (modo demonstração, fuzzy).
// Todos os testes partem do mesmo IP, então cada um começa com as tabelas de F03 vazias.
const SESSION_URL = /\/api\/chat\/session$/;
const ASK_URL = /\/api\/chat\/ask$/;
const COMPOSE = "docker compose -f docker-compose.yml -f docker-compose.demo.yml";
const CONTATO = "ranalisesaldanha@gmail.com";
const M_BLOQUEIO = `Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para ${CONTATO}.`;

test.beforeEach(() => {
  execSync(
    `${COMPOSE} exec -T postgres psql -U postgres -d faq_chatbot -c "TRUNCATE sessao_chat, ciclo_sessao, bloqueio_ip, mensagem_ip CASCADE"`,
    { cwd: "..", stdio: "pipe" },
  );
});

function contarSessoes(page: Page): () => number {
  let total = 0;
  page.on("request", (req) => {
    if (req.method() === "POST" && SESSION_URL.test(new URL(req.url()).pathname)) total += 1;
  });
  return () => total;
}

async function abrirChat(page: Page): Promise<Response> {
  const resposta = page.waitForResponse((r) => SESSION_URL.test(new URL(r.url()).pathname));
  await page.goto("/");
  return resposta;
}

async function campoHabilitado(page: Page) {
  await expect(page.getByPlaceholder("Digite sua pergunta...")).toBeEnabled({ timeout: 10_000 });
}

async function semIdNoNavegador(page: Page, context: BrowserContext, sessaoId: string) {
  const armazenamento = await page.evaluate(() => JSON.stringify({ ...window.localStorage, ...window.sessionStorage }));
  expect(armazenamento).not.toContain(sessaoId);
  expect(JSON.stringify(await context.cookies())).not.toContain(sessaoId);
}

test.describe("Modo demonstração: sessões", () => {
  test("um carregamento cria uma sessão e não guarda o id", async ({ page, context }) => {
    const sessoes = contarSessoes(page);

    const resposta = await abrirChat(page);
    await campoHabilitado(page);

    expect(sessoes()).toBe(1);
    expect(resposta.status()).toBe(201);
    const corpo = await resposta.json();
    expect(corpo.perguntas_restantes).toBe(10);
    await semIdNoNavegador(page, context, corpo.sessao_id);
  });

  test("recarregar a página abre uma sessão nova", async ({ page }) => {
    const primeira = await (await abrirChat(page)).json();
    await campoHabilitado(page);
    const sessoes = contarSessoes(page);

    const segunda = page.waitForResponse((r) => SESSION_URL.test(new URL(r.url()).pathname));
    await page.reload();
    const corpo = await (await segunda).json();
    await campoHabilitado(page);

    expect(sessoes()).toBe(1);
    expect(corpo.sessao_id).not.toBe(primeira.sessao_id);
  });

  test("duas abas são duas sessões", async ({ context }) => {
    const abas = [await context.newPage(), await context.newPage()];
    const ids: string[] = [];
    let chamadas = 0;
    for (const aba of abas) {
      aba.on("request", (req) => {
        if (req.method() === "POST" && SESSION_URL.test(new URL(req.url()).pathname)) chamadas += 1;
      });
    }
    for (const aba of abas) {
      ids.push((await (await abrirChat(aba)).json()).sessao_id);
      await campoHabilitado(aba);
    }

    expect(chamadas).toBe(2);
    expect(ids[0]).not.toBe(ids[1]);
  });

  test("voltar do painel reaproveita a sessão", async ({ page }) => {
    const sessoes = contarSessoes(page);
    const sessao = await (await abrirChat(page)).json();
    await campoHabilitado(page);

    await page.getByRole("link", { name: "Painel interno" }).click();
    await expect(page.getByLabel("E-mail")).toBeVisible();
    await page.getByRole("link", { name: "Voltar ao chat" }).click();
    await campoHabilitado(page);
    const pedido = page.waitForRequest((r) => r.method() === "POST" && ASK_URL.test(new URL(r.url()).pathname));
    const resposta = page.waitForResponse((r) => ASK_URL.test(new URL(r.url()).pathname));
    await page.getByPlaceholder("Digite sua pergunta...").fill("Como recupero minha senha?");
    await page.getByRole("button", { name: "Enviar" }).click();

    expect(sessoes()).toBe(1);
    expect((await pedido).postDataJSON().sessao_id).toBe(sessao.sessao_id);
    const corpo = await (await resposta).json();
    expect(corpo.perguntas_restantes).toBe(9);
  });

  test("terceiro carregamento mostra o cartão de bloqueio", async ({ page }) => {
    await abrirChat(page);
    await abrirChat(page);

    const terceira = await abrirChat(page);

    expect(terceira.status()).toBe(403);
    const cartao = page.locator(".chat-blocked-card"); // o Next também tem um role="alert" (anunciador de rotas)
    await expect(cartao).toHaveText(M_BLOQUEIO);
    await expect(cartao.getByRole("link")).toHaveAttribute("href", `mailto:${CONTATO}`);
    await expect(page.getByPlaceholder("Digite sua pergunta...")).toHaveCount(0);
  });
});
