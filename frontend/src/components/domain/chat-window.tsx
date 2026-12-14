"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api";
import { useDemoSession } from "@/lib/use-demo-session";
import type { ChatAskRequest, ChatAskResponse } from "@/types/api";
import { ChatBlockedCard } from "./chat-blocked-card";
import { ContactMessage } from "./contact-message";

interface Message {
  role: "user" | "bot";
  text: string;
  semResposta?: boolean;
  invalida?: boolean;
  erro?: string;
}

const ERRO_RATE_LIMIT = "Muitas perguntas em pouco tempo. Aguarde um instante antes de tentar de novo.";
const ERRO_GENERICO = "Não foi possível enviar. Toque em Enviar para tentar de novo.";
// Modo demonstração (NEXT_PUBLIC_DEMO=1): o limite por minuto é o de F03, com texto próprio (spec da F03, Seção 1).
const ERRO_RATE_LIMIT_DEMO = "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo.";
const AVISO_EXPIROU = "Sua conversa expirou. Recarregue a página para começar uma nova.";
const AVISO_INDISPONIVEL = "O chat está indisponível no momento. Tente novamente em alguns minutos.";
const PLACEHOLDER_PRONTO = "Digite sua pergunta...";
const PLACEHOLDER_PREPARANDO = "Preparando o chat...";

const SUGESTOES = [
  "Como recupero minha senha?",
  "Quais formas de pagamento são aceitas?",
  "Como falo com um atendente humano?",
];

export function ChatWindow() {
  const demo = process.env.NEXT_PUBLIC_DEMO === "1";
  const sessao = useDemoSession(demo);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const digitacaoLiberada = !demo || sessao.estado === "pronta";

  const mutation = useMutation({
    mutationFn: (pergunta: string) => {
      const corpo: ChatAskRequest = demo ? { pergunta, sessao_id: sessao.sessaoId ?? undefined } : { pergunta };
      return api.post<ChatAskResponse>("/api/chat/ask", corpo);
    },
    onSuccess: (data) => {
      setMessages((prev) => [
        ...prev,
        { role: "bot", text: data.resposta, semResposta: data.sem_resposta, invalida: data.invalida === true },
      ]);
      if (demo) {
        sessao.registrarResposta({
          perguntasRestantes: data.perguntas_restantes,
          encerrada: data.sessao_encerrada,
          aviso: data.aviso_encerramento ? { texto: data.aviso_encerramento, contato: data.contato ?? null } : null,
        });
      }
    },
    onError: (error) => {
      if (demo && error instanceof ApiError) {
        if (error.status === 403) {
          sessao.marcarBloqueada(error);
          return;
        }
        if (error.status === 410) {
          sessao.marcarExpirada();
          return;
        }
      }
      const limiteDeUso = demo ? ERRO_RATE_LIMIT_DEMO : ERRO_RATE_LIMIT;
      const mensagemErro = error instanceof ApiError && error.status === 429 ? limiteDeUso : ERRO_GENERICO;
      setMessages((prev) => {
        const next = [...prev];
        const lastUserIndex = next.map((m) => m.role).lastIndexOf("user");
        if (lastUserIndex !== -1) {
          next[lastUserIndex] = { ...next[lastUserIndex], erro: mensagemErro };
        }
        return next;
      });
      toast.error(mensagemErro);
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const pergunta = input.trim();
    if (!pergunta) return;
    setMessages((prev) => [...prev, { role: "user", text: pergunta }]);
    setInput("");
    mutation.mutate(pergunta);
  }

  function handleSuggestionClick(pergunta: string) {
    setMessages((prev) => [...prev, { role: "user", text: pergunta }]);
    mutation.mutate(pergunta);
  }

  const aviso = avisoDaTela();

  function avisoDaTela(): { texto: string; contato: string | null } | null {
    if (!demo) return null;
    if (sessao.estado === "encerrada") return sessao.aviso;
    if (sessao.estado === "expirada") return { texto: AVISO_EXPIROU, contato: null };
    if (sessao.estado === "indisponivel") return { texto: AVISO_INDISPONIVEL, contato: null };
    return null;
  }

  const bloqueada = demo && sessao.estado === "bloqueada";
  const mostraContador = demo && sessao.estado === "pronta" && sessao.perguntasRestantes !== null;

  return (
    <div className="chat-window">
      <div className="chat-messages">
        {messages.length === 0 && !bloqueada && (
          <div className="chat-empty">
            <p>Faça uma pergunta para começar. Alguns exemplos:</p>
            <div className="chat-suggestions">
              {SUGESTOES.map((sugestao) => (
                <button
                  key={sugestao}
                  type="button"
                  className="chat-suggestion-chip"
                  disabled={!digitacaoLiberada}
                  onClick={() => handleSuggestionClick(sugestao)}
                >
                  {sugestao}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`chat-bubble chat-bubble-${m.role}`}>
            {m.semResposta && !m.invalida && <span className="chat-badge">Sem resposta encontrada</span>}
            <p>{m.text}</p>
            {m.erro && <span className="chat-bubble-error">{m.erro}</span>}
          </div>
        ))}
        {mutation.isPending && <div className="chat-bubble chat-bubble-bot chat-typing">Digitando...</div>}
        {aviso && (
          <div className="chat-notice" role="status">
            <ContactMessage texto={aviso.texto} contato={aviso.contato} />
          </div>
        )}
      </div>
      {bloqueada && sessao.bloqueio ? (
        <ChatBlockedCard mensagem={sessao.bloqueio.mensagem} contato={sessao.bloqueio.contato} />
      ) : (
        <form onSubmit={handleSubmit} className="chat-form">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={demo && sessao.estado === "preparando" ? PLACEHOLDER_PREPARANDO : PLACEHOLDER_PRONTO}
            aria-label="Digite sua pergunta"
            className="chat-input"
            disabled={mutation.isPending || !digitacaoLiberada}
          />
          <button type="submit" className="chat-send" disabled={mutation.isPending || !digitacaoLiberada || !input.trim()}>
            Enviar
          </button>
        </form>
      )}
      {mostraContador && <p className="chat-counter">Perguntas restantes nesta conversa: {sessao.perguntasRestantes}</p>}
    </div>
  );
}
