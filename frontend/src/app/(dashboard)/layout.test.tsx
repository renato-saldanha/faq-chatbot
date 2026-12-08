import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores/auth-store";
import DashboardLayout from "./layout";

vi.mock("@/lib/api");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));
// o ThemeToggle lê window.matchMedia, que o jsdom não tem; o tema não é o assunto deste teste
vi.mock("@/components/ui/theme-toggle", () => ({ ThemeToggle: () => null }));

describe("DashboardLayout", () => {
  beforeEach(() => {
    useAuthStore.setState({ isAuthenticated: true, hasHydrated: true });
  });

  afterEach(() => {
    useAuthStore.setState({ isAuthenticated: false, hasHydrated: false });
  });

  it("mostra um link de volta para o chat", () => {
    render(
      <DashboardLayout>
        <p>conteúdo</p>
      </DashboardLayout>,
    );

    expect(screen.getByRole("link", { name: "Voltar ao chat" })).toHaveAttribute("href", "/");
  });
});
