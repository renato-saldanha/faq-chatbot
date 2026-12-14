import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/lib/api";
import { renderWithClient } from "@/lib/test-utils";
import { resetDemoSessionForTests } from "@/lib/use-demo-session";
import type { ChatAskResponse, ChatSessionResponse } from "@/types/api";
import { ChatWindow } from "./chat-window";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } };
});
vi.mock("sonner");

const mockedApi = vi.mocked(api);
const mockedToastError = vi.mocked(toast.error);

function fakeResponse(overrides: Partial<ChatAskResponse> = {}): ChatAskResponse {
  return {
    resposta: "Resposta qualquer",
    faq_item_id: 1,
    categoria: "Geral",
    sem_resposta: false,
    score: 0.9,
    ...overrides,
  };
}

function renderChatWindow() {
  return renderWithClient(<ChatWindow />);
}

async function askQuestion(pergunta: string) {
  const user = userEvent.setup();
  const input = screen.getByPlaceholderText("Digite sua pergunta...");
  await user.type(input, pergunta);
  await user.click(screen.getByRole("button", { name: "Enviar" }));
  return user;
}

describe("ChatWindow", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("mostra o estado vazio inicial", () => {
    renderChatWindow();

    expect(screen.getByText(/Faça uma pergunta para começar/)).toBeInTheDocument();
  });

  it("clicar numa sugestão envia a pergunta correspondente", async () => {
    mockedApi.post.mockResolvedValueOnce(fakeResponse());
    const user = userEvent.setup();
    renderChatWindow();

    await user.click(screen.getByRole("button", { name: "Como recupero minha senha?" }));

    expect(screen.getByText("Como recupero minha senha?")).toBeInTheDocument();
    expect(mockedApi.post).toHaveBeenCalledWith("/api/chat/ask", {
      pergunta: "Como recupero minha senha?",
    });
  });

  it("envia a pergunta digitada e chama api.post com o payload correto", async () => {
    mockedApi.post.mockResolvedValueOnce(fakeResponse());

    renderChatWindow();
    await askQuestion("Qual o horário de funcionamento?");

    expect(screen.getByText("Qual o horário de funcionamento?")).toBeInTheDocument();
    expect(mockedApi.post).toHaveBeenCalledWith("/api/chat/ask", {
      pergunta: "Qual o horário de funcionamento?",
    });
  });

  it("limpa o campo de input após o envio", async () => {
    mockedApi.post.mockResolvedValueOnce(fakeResponse());

    renderChatWindow();
    await askQuestion("Alguma pergunta");

    const input = screen.getByPlaceholderText("Digite sua pergunta...") as HTMLInputElement;
    expect(input.value).toBe("");
  });

  it("exibe a resposta do bot após sucesso da mutation", async () => {
    mockedApi.post.mockResolvedValueOnce(
      fakeResponse({ resposta: "Nosso horário é das 9h às 18h.", faq_item_id: 5, categoria: "Atendimento", score: 0.95 }),
    );

    renderChatWindow();
    await askQuestion("Qual o horário de funcionamento?");

    expect(await screen.findByText("Nosso horário é das 9h às 18h.")).toBeInTheDocument();
  });

  it("exibe o badge 'Sem resposta encontrada' quando sem_resposta é true", async () => {
    mockedApi.post.mockResolvedValueOnce(
      fakeResponse({
        resposta: "Não encontrei uma resposta para isso.",
        faq_item_id: null,
        categoria: null,
        sem_resposta: true,
        score: null,
      }),
    );

    renderChatWindow();
    await askQuestion("Pergunta sem resposta na base");

    expect(await screen.findByText("Sem resposta encontrada")).toBeInTheDocument();
    expect(screen.getByText("Não encontrei uma resposta para isso.")).toBeInTheDocument();
  });

  it("chama toast.error, marca a pergunta como falha e não quebra quando a API falha", async () => {
    mockedApi.post.mockRejectedValueOnce(new Error("Erro 500: falha interna"));

    renderChatWindow();
    await askQuestion("Pergunta que vai falhar");

    await waitFor(() => {
      expect(mockedToastError).toHaveBeenCalledWith(
        "Não foi possível enviar. Toque em Enviar para tentar de novo.",
      );
    });
    expect(screen.getByText("Pergunta que vai falhar")).toBeInTheDocument();
    expect(screen.getByText("Não foi possível enviar. Toque em Enviar para tentar de novo.")).toBeInTheDocument();
  });

  it("mostra mensagem específica de rate limit no toast e na bolha quando a API retorna 429", async () => {
    mockedApi.post.mockRejectedValueOnce(new ApiError(429, "Muitas requisições"));

    renderChatWindow();
    await askQuestion("Pergunta enviada rápido demais");

    await waitFor(() => {
      expect(mockedToastError).toHaveBeenCalledWith(
        "Muitas perguntas em pouco tempo. Aguarde um instante antes de tentar de novo.",
      );
    });
    expect(
      screen.getByText("Muitas perguntas em pouco tempo. Aguarde um instante antes de tentar de novo."),
    ).toBeInTheDocument();
  });

  it("desabilita input e botão enquanto o envio está pendente", async () => {
    let resolvePromise: (value: ChatAskResponse) => void;
    const pending = new Promise<ChatAskResponse>((resolve) => {
      resolvePromise = resolve;
    });
    mockedApi.post.mockReturnValueOnce(pending);

    renderChatWindow();
    const user = userEvent.setup();
    const input = screen.getByPlaceholderText("Digite sua pergunta...");
    await user.type(input, "Pergunta pendente");
    await user.click(screen.getByRole("button", { name: "Enviar" }));

    expect(input).toBeDisabled();
    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
    expect(screen.getByText("Digitando...")).toBeInTheDocument();

    resolvePromise!(fakeResponse({ resposta: "Resposta finalmente", faq_item_id: 2, score: 0.8 }));

    await waitFor(() => {
      expect(input).not.toBeDisabled();
    });
  });

  it("não envia pergunta vazia (botão desabilitado sem texto)", () => {
    renderChatWindow();

    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
    expect(mockedApi.post).not.toHaveBeenCalled();
  });
});

const SESSAO_ID = "6f1c2d3e-4b5a-4c7d-9e8f-0a1b2c3d4e5f";
const CONTATO = "ranalisesaldanha@gmail.com";
const M_BLOQUEIO =
  "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com.";
const M_LIMITE_DEMO =
  "Você chegou ao limite de perguntas desta demonstração. Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com.";
const M_LIMITE_SESSAO = "Você chegou ao limite de 10 perguntas desta conversa. Recarregue a página para começar uma nova.";
const M_EXPIROU = "Sua conversa expirou. Recarregue a página para começar uma nova.";
const M_RAPIDO = "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo.";
const M_INDISPONIVEL = "O chat está indisponível no momento. Tente novamente em alguns minutos.";
const M_ENTENDER =
  'Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: "Como cancelo minha conta?"';
const PROXIMA = "Como recupero minha senha?";

function sessaoCriada(): ChatSessionResponse {
  return { sessao_id: SESSAO_ID, perguntas_restantes: 10 };
}

function respostaDemo(overrides: Partial<ChatAskResponse> = {}): ChatAskResponse {
  return {
    ...fakeResponse(),
    perguntas_restantes: 9,
    sessao_encerrada: false,
    aviso_encerramento: null,
    contato: null,
    ...overrides,
  };
}

function chamadasDe(caminho: string) {
  return mockedApi.post.mock.calls.filter(([path]) => path === caminho);
}

/** Simula o backend: a criação da sessão e as perguntas respondem como cada teste manda. */
function simularBackend(opcoes: {
  sessao?: () => Promise<ChatSessionResponse>;
  pergunta?: () => Promise<ChatAskResponse>;
}) {
  mockedApi.post.mockImplementation((async (path: string) => {
    if (path === "/api/chat/session") return (opcoes.sessao ?? (async () => sessaoCriada()))();
    return (opcoes.pergunta ?? (async () => respostaDemo()))();
  }) as never);
}

function erroDeApi(status: number, corpo: unknown = {}) {
  return new ApiError(status, JSON.stringify(corpo));
}

async function aguardarSessaoPronta() {
  await waitFor(() => expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeEnabled());
}

describe("ChatWindow no modo demonstração", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubEnv("NEXT_PUBLIC_DEMO", "1");
    resetDemoSessionForTests();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    resetDemoSessionForTests();
  });

  it("mostra Preparando o chat... e desabilita campo, botão e sugestões enquanto a sessão é criada", () => {
    simularBackend({ sessao: () => new Promise(() => {}) });

    renderChatWindow();

    const campo = screen.getByPlaceholderText("Preparando o chat...");
    expect(campo).toBeDisabled();
    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
    for (const sugestao of screen.getAllByRole("button").filter((b) => b.className.includes("chat-suggestion-chip"))) {
      expect(sugestao).toBeDisabled();
    }
    expect(screen.getAllByRole("button").filter((b) => b.className.includes("chat-suggestion-chip"))).toHaveLength(3);
  });

  it("libera o campo, o botão (com texto) e as sugestões depois do 201", async () => {
    simularBackend({});

    renderChatWindow();
    await aguardarSessaoPronta();

    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText("Digite sua pergunta..."), "oi");
    expect(screen.getByRole("button", { name: "Enviar" })).toBeEnabled();
    for (const sugestao of screen.getAllByRole("button").filter((b) => b.className.includes("chat-suggestion-chip"))) {
      expect(sugestao).toBeEnabled();
    }
  });

  it("cria uma única sessão em StrictMode e não guarda o identificador em storage nem cookie", async () => {
    simularBackend({});

    renderWithClient(
      <StrictMode>
        <ChatWindow />
      </StrictMode>,
    );
    await aguardarSessaoPronta();

    expect(chamadasDe("/api/chat/session")).toHaveLength(1);
    for (const storage of [window.localStorage, window.sessionStorage]) {
      for (let i = 0; i < storage.length; i++) {
        const chave = storage.key(i) as string;
        expect(chave).not.toContain(SESSAO_ID);
        expect(storage.getItem(chave)).not.toContain(SESSAO_ID);
      }
    }
    expect(document.cookie).not.toContain(SESSAO_ID);
  });

  it("envia sessao_id junto com a pergunta e volta a habilitar o campo", async () => {
    simularBackend({});

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion(PROXIMA);

    expect(await screen.findByText("Resposta qualquer")).toBeInTheDocument();
    expect(chamadasDe("/api/chat/ask")).toEqual([["/api/chat/ask", { pergunta: PROXIMA, sessao_id: SESSAO_ID }]]);
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeEnabled();
  });

  it("clicar numa sugestão também leva o sessao_id", async () => {
    simularBackend({});
    const user = userEvent.setup();

    renderChatWindow();
    await aguardarSessaoPronta();
    await user.click(screen.getByRole("button", { name: PROXIMA }));

    await screen.findByText("Resposta qualquer");
    expect(chamadasDe("/api/chat/ask")).toEqual([["/api/chat/ask", { pergunta: PROXIMA, sessao_id: SESSAO_ID }]]);
  });

  it("montar a janela de novo na mesma carga reaproveita a sessão", async () => {
    simularBackend({});

    const primeira = renderChatWindow();
    await aguardarSessaoPronta();
    primeira.unmount();
    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion(PROXIMA);

    expect(await screen.findByText("Resposta qualquer")).toBeInTheDocument();
    expect(chamadasDe("/api/chat/session")).toHaveLength(1);
    expect(chamadasDe("/api/chat/ask")).toEqual([["/api/chat/ask", { pergunta: PROXIMA, sessao_id: SESSAO_ID }]]);
  });

  it("montar a janela de novo enquanto a criação ainda está em andamento não abre outra sessão", async () => {
    let resolver: (valor: ChatSessionResponse) => void = () => {};
    simularBackend({ sessao: () => new Promise((resolve) => (resolver = resolve)) });

    const primeira = renderChatWindow();
    primeira.unmount();
    renderChatWindow();
    await act(async () => resolver(sessaoCriada()));
    await aguardarSessaoPronta();

    expect(chamadasDe("/api/chat/session")).toHaveLength(1);
  });

  it("uma criação que falhou não fica guardada: a próxima montagem tenta de novo", async () => {
    let chamadas = 0;
    simularBackend({
      sessao: async () => {
        chamadas += 1;
        if (chamadas === 1) throw erroDeApi(503, { detail: M_INDISPONIVEL });
        return sessaoCriada();
      },
    });

    const primeira = renderChatWindow();
    expect(await screen.findByText(M_INDISPONIVEL)).toBeInTheDocument();
    primeira.unmount();
    renderChatWindow();
    await aguardarSessaoPronta();

    expect(chamadasDe("/api/chat/session")).toHaveLength(2);
    expect(screen.queryByText(M_INDISPONIVEL)).not.toBeInTheDocument();
  });

  it("um bloqueio na criação continua valendo ao montar de novo, sem nova chamada", async () => {
    simularBackend({ sessao: async () => Promise.reject(erroDeApi(403, { bloqueado: true, mensagem: M_BLOQUEIO, contato: CONTATO })) });

    const primeira = renderChatWindow();
    await screen.findByRole("alert");
    primeira.unmount();
    renderChatWindow();

    expect(await screen.findByRole("alert")).toHaveTextContent(M_BLOQUEIO);
    expect(chamadasDe("/api/chat/session")).toHaveLength(1);
  });

  it("mostra o aviso de limite da conversa e desabilita a digitação", async () => {
    simularBackend({
      pergunta: async () =>
        respostaDemo({
          resposta: "Resposta da décima pergunta.",
          perguntas_restantes: 0,
          sessao_encerrada: true,
          aviso_encerramento: M_LIMITE_SESSAO,
        }),
    });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("Existe suporte por telefone?");

    expect(await screen.findByText("Resposta da décima pergunta.")).toBeInTheDocument();
    expect(screen.getByText(M_LIMITE_SESSAO)).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
  });

  it("mostra o aviso de limite da demonstração com o e-mail em link mailto", async () => {
    simularBackend({
      pergunta: async () =>
        respostaDemo({
          perguntas_restantes: 0,
          sessao_encerrada: true,
          aviso_encerramento: M_LIMITE_DEMO,
          contato: CONTATO,
        }),
    });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("Existe suporte por telefone?");

    const aviso = (await screen.findByRole("status")).closest(".chat-notice") as HTMLElement;
    expect(aviso.textContent).toBe(M_LIMITE_DEMO);
    const link = within(aviso).getByRole("link", { name: CONTATO });
    expect(link).toHaveAttribute("href", `mailto:${CONTATO}`);
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeDisabled();
  });

  it("429 usa o texto do modo demonstração na bolha e volta a habilitar o campo", async () => {
    simularBackend({ pergunta: async () => Promise.reject(erroDeApi(429, { detail: M_RAPIDO })) });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("Qual o prazo de entrega?");

    const bolha = (await screen.findByText("Qual o prazo de entrega?")).closest(".chat-bubble") as HTMLElement;
    await waitFor(() => expect(within(bolha).getByText(M_RAPIDO)).toBeInTheDocument());
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeEnabled();
    expect(screen.queryByText(/Aguarde um instante/)).not.toBeInTheDocument();
  });

  it("403 na criação mostra o cartão de bloqueio no lugar do formulário", async () => {
    simularBackend({
      sessao: async () => Promise.reject(erroDeApi(403, { bloqueado: true, mensagem: M_BLOQUEIO, contato: CONTATO })),
    });

    renderChatWindow();

    const cartao = await screen.findByRole("alert");
    expect(cartao.textContent).toBe(M_BLOQUEIO);
    expect(within(cartao).getByRole("link", { name: CONTATO })).toHaveAttribute("href", `mailto:${CONTATO}`);
    expect(screen.queryByPlaceholderText(/pergunta/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviar" })).not.toBeInTheDocument();
    expect(cartao.textContent).not.toMatch(/\d|\b(dias?|semanas?|horas?|minutos?|data|prazo|até)\b/i);
  });

  it("o e-mail do cartão vem do contato da resposta", async () => {
    const mensagem =
      "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para contato.teste@exemplo.test.";
    simularBackend({
      sessao: async () => Promise.reject(erroDeApi(403, { bloqueado: true, mensagem, contato: "contato.teste@exemplo.test" })),
    });

    renderChatWindow();

    const cartao = await screen.findByRole("alert");
    expect(cartao.textContent).toBe(mensagem);
    expect(within(cartao).getByRole("link")).toHaveAttribute("href", "mailto:contato.teste@exemplo.test");
  });

  it("403 numa pergunta também mostra o cartão e some com o formulário", async () => {
    simularBackend({
      pergunta: async () => Promise.reject(erroDeApi(403, { bloqueado: true, mensagem: M_BLOQUEIO, contato: CONTATO })),
    });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("Qual o prazo de entrega?");

    expect((await screen.findByRole("alert")).textContent).toBe(M_BLOQUEIO);
    expect(screen.queryByPlaceholderText(/pergunta/i)).not.toBeInTheDocument();
    expect(mockedToastError).not.toHaveBeenCalled();
  });

  it("mostra o contador de perguntas restantes e o decrementa a cada resposta", async () => {
    simularBackend({ pergunta: async () => respostaDemo({ perguntas_restantes: 9 }) });

    renderChatWindow();
    await aguardarSessaoPronta();
    expect(screen.getByText("Perguntas restantes nesta conversa: 10")).toBeInTheDocument();
    await askQuestion(PROXIMA);

    expect(await screen.findByText("Perguntas restantes nesta conversa: 9")).toBeInTheDocument();
    expect(screen.queryByText("Perguntas restantes nesta conversa: 10")).not.toBeInTheDocument();
  });

  it("mensagem inválida sem selo e com o contador igual", async () => {
    simularBackend({
      pergunta: async () =>
        respostaDemo({
          resposta: M_ENTENDER,
          faq_item_id: null,
          categoria: null,
          score: null,
          sem_resposta: true,
          invalida: true,
          perguntas_restantes: 10,
        }),
    });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("😀😀😀");

    expect(await screen.findByText(M_ENTENDER)).toBeInTheDocument();
    expect(screen.queryByText("Sem resposta encontrada")).not.toBeInTheDocument();
    expect(screen.getByText("Perguntas restantes nesta conversa: 10")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeEnabled();
  });

  it("um \"não encontrei\" de pergunta válida continua com o selo", async () => {
    simularBackend({
      pergunta: async () => respostaDemo({ sem_resposta: true, invalida: false, perguntas_restantes: 9 }),
    });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("Vocês vendem carros usados?");

    expect(await screen.findByText("Sem resposta encontrada")).toBeInTheDocument();
  });

  it("403 na terceira entrada mostra o cartão", async () => {
    simularBackend({
      pergunta: async () => Promise.reject(erroDeApi(403, { bloqueado: true, mensagem: M_BLOQUEIO, contato: CONTATO })),
    });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("asudhasudhas");

    const cartao = await screen.findByRole("alert");
    expect(cartao.textContent).toBe(M_BLOQUEIO);
    expect(within(cartao).getByRole("link")).toHaveAttribute("href", `mailto:${CONTATO}`);
    expect(screen.queryByPlaceholderText(/pergunta/i)).not.toBeInTheDocument();
    expect(screen.queryByText(M_ENTENDER)).not.toBeInTheDocument();
    expect(screen.queryByText(/Perguntas restantes/)).not.toBeInTheDocument();
  });

  it("403 com corpo que não é o de bloqueio ainda mostra o cartão, sem inventar o e-mail", async () => {
    simularBackend({ sessao: async () => Promise.reject(new ApiError(403, "<html>proxy</html>")) });

    renderChatWindow();

    const cartao = await screen.findByRole("alert");
    expect(within(cartao).queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviar" })).not.toBeInTheDocument();
  });

  it("410 mostra que a conversa expirou e desabilita a digitação", async () => {
    simularBackend({ pergunta: async () => Promise.reject(erroDeApi(410, { detail: M_EXPIROU })) });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("Qual o prazo de entrega?");

    expect(await screen.findByText(M_EXPIROU)).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
  });

  it("503 na criação mostra chat indisponível e mantém a digitação desabilitada", async () => {
    simularBackend({ sessao: async () => Promise.reject(erroDeApi(503, { detail: M_INDISPONIVEL })) });

    renderChatWindow();

    expect(await screen.findByText(M_INDISPONIVEL)).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
  });

  it("erro de rede na criação também mostra chat indisponível", async () => {
    simularBackend({ sessao: async () => Promise.reject(new TypeError("Failed to fetch")) });

    renderChatWindow();

    expect(await screen.findByText(M_INDISPONIVEL)).toBeInTheDocument();
  });

  it("outros erros de pergunta seguem com a mensagem genérica", async () => {
    simularBackend({ pergunta: async () => Promise.reject(erroDeApi(500, { detail: "x" })) });

    renderChatWindow();
    await aguardarSessaoPronta();
    await askQuestion("Pergunta que vai falhar");

    await waitFor(() => expect(mockedToastError).toHaveBeenCalledWith("Não foi possível enviar. Toque em Enviar para tentar de novo."));
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeEnabled();
  });
});

describe("ChatWindow sem o modo demonstração", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.unstubAllEnvs();
    resetDemoSessionForTests();
  });

  it("não cria sessão, deixa o campo habilitado e manda a pergunta sem sessao_id", async () => {
    mockedApi.post.mockResolvedValue(fakeResponse());

    renderChatWindow();
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeEnabled();
    await askQuestion(PROXIMA);

    await screen.findByText("Resposta qualquer");
    expect(mockedApi.post.mock.calls).toEqual([["/api/chat/ask", { pergunta: PROXIMA }]]);
  });

  it("NEXT_PUBLIC_DEMO diferente de 1 não liga o modo demonstração", () => {
    vi.stubEnv("NEXT_PUBLIC_DEMO", "0");

    renderChatWindow();

    expect(mockedApi.post).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText("Digite sua pergunta...")).toBeEnabled();
    vi.unstubAllEnvs();
  });
});
