import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ContactMessage } from "./contact-message";

describe("ContactMessage", () => {
  it("transforma o e-mail do contato num link mailto, com o e-mail como texto do link", () => {
    render(<ContactMessage texto="Escreva para contato.teste@exemplo.test e saiba mais." contato="contato.teste@exemplo.test" />);

    const link = screen.getByRole("link", { name: "contato.teste@exemplo.test" });
    expect(link).toHaveAttribute("href", "mailto:contato.teste@exemplo.test");
  });

  it("deixa a pontuação depois do e-mail fora do link", () => {
    const { container } = render(<ContactMessage texto="Escreva para a@b.test." contato="a@b.test" />);

    expect(screen.getByRole("link")).toHaveTextContent(/^a@b\.test$/);
    expect(container).toHaveTextContent("Escreva para a@b.test.");
  });

  it("mantém o texto inteiro, na ordem, em volta do link", () => {
    const { container } = render(<ContactMessage texto="Antes x@y.test depois." contato="x@y.test" />);

    expect(container.textContent).toBe("Antes x@y.test depois.");
  });

  it.each([null, undefined, ""])("sem contato (%s) mostra só o texto, sem link", (contato) => {
    const { container } = render(<ContactMessage texto="Recarregue a página." contato={contato} />);

    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(container.textContent).toBe("Recarregue a página.");
  });

  it("contato que não aparece no texto não cria link", () => {
    render(<ContactMessage texto="Sem e-mail aqui." contato="a@b.test" />);

    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("nunca monta um href a partir de um contato com caracteres de script", () => {
    const { container } = render(<ContactMessage texto="x javascript:alert(1) y" contato="javascript:alert(1)" />);

    expect(container.querySelector("a")?.getAttribute("href") ?? "mailto:").toMatch(/^mailto:/);
  });
});
