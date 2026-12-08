import { expect, test } from "@playwright/test";
import { STORAGE_STATE } from "./helpers/storage-state";

test.use({ storageState: STORAGE_STATE });

// Quem testa a demo chega ao painel pelo "Painel interno" (README.md §Abrir a demo) e acessa pelo navegador, no desktop
// ou no celular (docs/prd-demo/PRD.md §Behavioral Profile): a barra cabe na tela estreita.
for (const largura of [320, 360, 390, 430]) {
  test(`barra do painel cabe em ${largura} px, sem rolagem horizontal nem link quebrado`, async ({ page }) => {
    await page.setViewportSize({ width: largura, height: 740 });
    await page.goto("/faq");

    const sair = page.getByRole("button", { name: "Sair" });
    await expect(sair).toBeVisible();
    const caixaSair = await sair.boundingBox();
    expect(caixaSair).not.toBeNull();
    expect(caixaSair!.x + caixaSair!.width).toBeLessThanOrEqual(largura);

    const larguras = await page.evaluate(() => ({
      rolavel: document.documentElement.scrollWidth,
      visivel: document.documentElement.clientWidth,
    }));
    expect(larguras.rolavel).toBeLessThanOrEqual(larguras.visivel);

    // "FAQ" ocupa uma linha só: "Voltar ao chat" não pode ficar mais alto que ele.
    const alturaFaq = (await page.getByRole("link", { name: "FAQ" }).boundingBox())!.height;
    const alturaVoltar = (await page.getByRole("link", { name: "Voltar ao chat" }).boundingBox())!.height;
    expect(alturaVoltar).toBeLessThanOrEqual(alturaFaq);
  });
}
