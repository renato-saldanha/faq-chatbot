import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ChatBlockedCard } from "./chat-blocked-card";

const MENSAGEM =
  "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com.";

describe("ChatBlockedCard", () => {
  it("mostra só a mensagem do backend, como alerta, com o contato em link mailto", () => {
    render(<ChatBlockedCard mensagem={MENSAGEM} contato="ranalisesaldanha@gmail.com" />);

    const cartao = screen.getByRole("alert");
    expect(cartao.textContent).toBe(MENSAGEM);
    expect(screen.getByRole("link", { name: "ranalisesaldanha@gmail.com" })).toHaveAttribute(
      "href",
      "mailto:ranalisesaldanha@gmail.com",
    );
  });

  it("não acrescenta nenhum texto próprio (prazo ou data) à mensagem", () => {
    render(<ChatBlockedCard mensagem="Acesso pausado. Escreva para a@b.test." contato="a@b.test" />);

    expect(screen.getByRole("alert").textContent).toBe("Acesso pausado. Escreva para a@b.test.");
  });
});
