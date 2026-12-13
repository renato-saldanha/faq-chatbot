import { defineConfig, devices } from "@playwright/test";

// Testes do modo demonstração (F03): rodam contra a stack local do docker-compose.demo.yml, fora do job `e2e` do CI.
//   docker compose -f docker-compose.yml -f docker-compose.demo.yml up -d --build
//   npx playwright test -c playwright.demo.config.ts
export default defineConfig({
  testDir: "./e2e/demo",
  fullyParallel: false,
  workers: 1,
  timeout: 30_000,
  reporter: "line",
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
