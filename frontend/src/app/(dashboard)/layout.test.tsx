import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/lib/api";
import { useAuthStore } from "@/stores/auth-store";
import DashboardLayout from "./layout";

// o ApiError real fica, para o teste do cookie vencido devolver um 401 de verdade
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => router,
}));
// o ThemeToggle lê window.matchMedia, que o jsdom não tem; o tema não é o assunto deste teste
vi.mock("@/components/ui/theme-toggle", () => ({ ThemeToggle: () => null }));

describe("DashboardLayout", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.get).mockResolvedValue({ authenticated: true });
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

  it("com o cookie de sessão vencido (401), desliga o estado de autenticado e leva ao login sem empilhar o painel", async () => {
    vi.mocked(api.get).mockRejectedValueOnce(new ApiError(401, "Sessão inválida ou expirada"));
    render(
      <DashboardLayout>
        <p>conteúdo</p>
      </DashboardLayout>,
    );

    // replace: o Voltar do navegador na tela de login não cai de novo no painel, que mandaria ao login outra vez
    await waitFor(() => {
      expect(router.replace).toHaveBeenCalledWith("/login");
    });
    expect(api.get).toHaveBeenCalledWith("/api/auth/session");
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
    expect(screen.queryByText("conteúdo")).not.toBeInTheDocument();
  });

  it("com o backend fora do ar, mantém o painel", async () => {
    const falha = Promise.reject(new TypeError("Failed to fetch"));
    falha.catch(() => undefined);
    vi.mocked(api.get).mockReturnValueOnce(falha);
    render(
      <DashboardLayout>
        <p>conteúdo</p>
      </DashboardLayout>,
    );

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith("/api/auth/session");
    });
    // deixa o tratamento da falha rodar antes de conferir que nada mudou
    await act(async () => {
      await falha.catch(() => undefined);
    });
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(router.replace).not.toHaveBeenCalled();
    expect(screen.getByText("conteúdo")).toBeInTheDocument();
  });
});
