import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/lib/api";
import { renderWithClient } from "@/lib/test-utils";
import { LoginForm } from "@/components/domain/login-form";
import { useAuthStore } from "@/stores/auth-store";

// o ApiError real fica, para o teste da sessão vencida devolver um 401 de verdade
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner");
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => router,
}));

describe("LoginForm", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renderiza campo de e-mail e botão de enviar código", () => {
    renderWithClient(<LoginForm />);

    expect(screen.getByLabelText("E-mail")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enviar código" })).toBeInTheDocument();
  });

  it("preenche e-mail e submete chamando api.post com o e-mail informado", async () => {
    vi.mocked(api.post).mockResolvedValueOnce(undefined);
    const user = userEvent.setup();
    renderWithClient(<LoginForm />);

    await user.type(screen.getByLabelText("E-mail"), "usuario@example.com");
    await user.click(screen.getByRole("button", { name: "Enviar código" }));

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith("/api/auth/otp/request", {
        email: "usuario@example.com",
      });
    });
  });

  it("em caso de sucesso, troca para exibir o VerifyForm", async () => {
    vi.mocked(api.post).mockResolvedValueOnce(undefined);
    const user = userEvent.setup();
    renderWithClient(<LoginForm />);

    await user.type(screen.getByLabelText("E-mail"), "usuario@example.com");
    await user.click(screen.getByRole("button", { name: "Enviar código" }));

    expect(await screen.findByLabelText("Código de 6 dígitos")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Verificar" })).toBeInTheDocument();
  });

  it("no modo demonstração, exibe o código devolvido pela API", async () => {
    vi.mocked(api.post).mockResolvedValueOnce({ authenticated: false, codigo_demo: "123456" });
    const user = userEvent.setup();
    renderWithClient(<LoginForm />);

    await user.type(screen.getByLabelText("E-mail"), "admin@demo.test");
    await user.click(screen.getByRole("button", { name: "Enviar código" }));

    expect(await screen.findByText("Modo demonstração: seu código é 123456")).toBeInTheDocument();
  });

  it("em caso de erro, chama toast.error e mantém o formulário de e-mail visível", async () => {
    vi.mocked(api.post).mockRejectedValueOnce(new Error("Erro 500: falha"));
    const user = userEvent.setup();
    renderWithClient(<LoginForm />);

    await user.type(screen.getByLabelText("E-mail"), "usuario@example.com");
    await user.click(screen.getByRole("button", { name: "Enviar código" }));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith("Erro ao solicitar código. Tente novamente.");
    });
    expect(screen.getByLabelText("E-mail")).toBeInTheDocument();
    expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument();
  });
});

describe("LoginForm com sessão guardada no navegador", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAuthStore.setState({ isAuthenticated: true, hasHydrated: true });
  });

  afterEach(() => {
    useAuthStore.setState({ isAuthenticated: false, hasHydrated: false });
  });

  it("com a sessão ainda válida no backend, leva direto ao painel", async () => {
    vi.mocked(api.get).mockResolvedValueOnce({ authenticated: true });
    renderWithClient(<LoginForm />);

    await waitFor(() => {
      expect(router.replace).toHaveBeenCalledWith("/faq");
    });
    expect(api.get).toHaveBeenCalledWith("/api/auth/session");
  });

  it("com a sessão vencida (401), desliga o estado de autenticado e fica no formulário", async () => {
    vi.mocked(api.get).mockRejectedValueOnce(new ApiError(401, "Sessão inválida ou expirada"));
    renderWithClient(<LoginForm />);

    await waitFor(() => {
      expect(useAuthStore.getState().isAuthenticated).toBe(false);
    });
    expect(router.replace).not.toHaveBeenCalled();
    expect(screen.getByLabelText("E-mail")).toBeInTheDocument();
  });

  it("com o backend fora do ar, fica no formulário sem apagar o estado de autenticado", async () => {
    const falha = Promise.reject(new TypeError("Failed to fetch"));
    falha.catch(() => undefined);
    vi.mocked(api.get).mockReturnValueOnce(falha);
    renderWithClient(<LoginForm />);

    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith("/api/auth/session");
    });
    // deixa o tratamento da falha rodar antes de conferir que nada mudou
    await act(async () => {
      await falha.catch(() => undefined);
    });
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
    expect(router.replace).not.toHaveBeenCalled();
    expect(screen.getByLabelText("E-mail")).toBeInTheDocument();
  });

  it("um 401 que chega depois de o código ser pedido não desfaz a autenticação", async () => {
    let rejeitar: (motivo: unknown) => void = () => undefined;
    const pendente = new Promise<never>((_, reject) => {
      rejeitar = reject;
    });
    pendente.catch(() => undefined);
    vi.mocked(api.get).mockReturnValueOnce(pendente);
    vi.mocked(api.post).mockResolvedValueOnce(undefined);
    const user = userEvent.setup();
    renderWithClient(<LoginForm />);

    await user.type(screen.getByLabelText("E-mail"), "usuario@example.com");
    await user.click(screen.getByRole("button", { name: "Enviar código" }));
    expect(await screen.findByLabelText("Código de 6 dígitos")).toBeInTheDocument();

    // o VerifyForm pode ter autenticado nesse meio-tempo: a resposta velha não pode apagar isso
    await act(async () => {
      rejeitar(new ApiError(401, "Sessão inválida ou expirada"));
      await pendente.catch(() => undefined);
    });
    expect(useAuthStore.getState().isAuthenticated).toBe(true);
  });

  it("sem estado de autenticado guardado, não consulta a sessão", () => {
    useAuthStore.setState({ isAuthenticated: false });
    renderWithClient(<LoginForm />);

    expect(api.get).not.toHaveBeenCalled();
    expect(screen.getByLabelText("E-mail")).toBeInTheDocument();
  });
});
