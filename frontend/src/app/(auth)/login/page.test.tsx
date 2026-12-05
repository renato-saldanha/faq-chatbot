import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { renderWithClient } from "@/lib/test-utils";
import LoginPage from "./page";

vi.mock("@/lib/api");
vi.mock("sonner");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

describe("LoginPage", () => {
  it("mostra um link de volta para o chat", () => {
    renderWithClient(<LoginPage />);

    expect(screen.getByRole("link", { name: "Voltar ao chat" })).toHaveAttribute("href", "/");
  });
});
