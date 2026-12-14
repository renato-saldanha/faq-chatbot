import { execSync } from "node:child_process";
import { expect, test, type Page } from "@playwright/test";

// Stack: docker compose -f docker-compose.yml -f docker-compose.demo.yml up -d --build (modo demonstração, fuzzy).
// Todos os testes partem do mesmo IP, então cada um começa com as tabelas de F03 e F04 vazias.
const COMPOSE = "docker compose -f docker-compose.yml -f docker-compose.demo.yml";
const CONTATO = "ranalisesaldanha@gmail.com";
const M_ENTENDER =
  'Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: "Como cancelo minha conta?"';
const M_BLOQUEIO = `Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para ${CONTATO}.`;
const CONTADOR_10 = "Perguntas restantes nesta conversa: 10";

function sql(comando: string): string {
  return execSync(`${COMPOSE} exec -T postgres psql -U postgres -d faq_chatbot -At -c "${comando}"`, {
    cwd: "..",
    stdio: "pipe",
  })
    .toString()
    .trim();
}

test.beforeEach(() => {
  sql("TRUNCATE tentativa_invalida, sessao_chat, ciclo_sessao, bloqueio_ip, mensagem_ip CASCADE");
});

async function enviar(page: Page, texto: string) {
  const campo = page.getByPlaceholder("Digite sua pergunta...");
  await expect(campo).toBeEnabled({ timeout: 10_000 });
  await campo.fill(texto);
  await page.getByRole("button", { name: "Enviar" }).click();
}

test.describe("Modo demonstração: entradas inválidas", () => {
  test("três entradas inválidas mostram o cartão de bloqueio", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByText(CONTADOR_10)).toBeVisible({ timeout: 10_000 });

    await enviar(page, "😀😀😀");
    await expect(page.getByText(M_ENTENDER)).toHaveCount(1);
    await enviar(page, "asudhasudhas");
    await expect(page.getByText(M_ENTENDER)).toHaveCount(2);
    await expect(page.getByText("Sem resposta encontrada")).toHaveCount(0);
    await expect(page.getByText(CONTADOR_10)).toBeVisible();

    await enviar(page, "asudhasudhas");

    const cartao = page.locator(".chat-blocked-card"); // o Next também tem um role="alert" (anunciador de rotas)
    await expect(cartao).toHaveText(M_BLOQUEIO);
    await expect(cartao.getByRole("link")).toHaveAttribute("href", `mailto:${CONTATO}`);
    await expect(page.getByPlaceholder("Digite sua pergunta...")).toHaveCount(0);
    expect(sql("SELECT tipo FROM tentativa_invalida ORDER BY id").split("\n")).toEqual([
      "vazia",
      "sem_sentido",
      "repetida",
    ]);
    expect(sql("SELECT motivo FROM bloqueio_ip")).toBe("entradas_invalidas");
    expect(sql("SELECT count(*) FROM interacao WHERE pergunta_usuario IN ('😀😀😀', 'asudhasudhas')")).toBe("0");
  });

  test("uma pergunta legítima fora da base não é penalizada", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByText(CONTADOR_10)).toBeVisible({ timeout: 10_000 });

    await enviar(page, "Vocês vendem carros usados?");

    await expect(page.getByText("Sem resposta encontrada")).toHaveCount(1);
    await expect(page.getByText("Perguntas restantes nesta conversa: 9")).toBeVisible();
    expect(sql("SELECT count(*) FROM tentativa_invalida")).toBe("0");
  });
});
