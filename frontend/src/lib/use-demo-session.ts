"use client";

import { useEffect, useSyncExternalStore } from "react";
import { api, ApiError } from "@/lib/api";
import type { ChatBlockedResponse, ChatSessionResponse } from "@/types/api";

export type EstadoSessao = "preparando" | "pronta" | "bloqueada" | "encerrada" | "expirada" | "indisponivel";

export interface Bloqueio {
  mensagem: string;
  contato: string | null;
}

export interface AvisoDaSessao {
  texto: string;
  contato: string | null;
}

export interface SessaoDemo {
  estado: EstadoSessao;
  sessaoId: string | null;
  perguntasRestantes: number | null;
  bloqueio: Bloqueio | null;
  aviso: AvisoDaSessao | null;
}

const MENSAGEM_BLOQUEIO_PADRAO = "O acesso a esta demonstração está pausado para o seu endereço.";
const INICIAL: SessaoDemo = {
  estado: "preparando",
  sessaoId: null,
  perguntasRestantes: null,
  bloqueio: null,
  aviso: null,
};

// Uma sessão por carga da página (spec da F03, Seção 3): a criação em andamento e o último estado vivem numa variável
// do módulo, só em memória (nunca em storage nem cookie). A navegação interna do Next mantém o módulo, então voltar do
// painel ao chat reaproveita a sessão; recarregar a página, abrir outra aba ou uma URL nova recria o módulo.
let snapshot: SessaoDemo = INICIAL;
let criacao: Promise<void> | null = null;
const ouvintes = new Set<() => void>();

function atualizar(parcial: Partial<SessaoDemo>) {
  snapshot = { ...snapshot, ...parcial };
  ouvintes.forEach((ouvinte) => ouvinte());
}

function lerBloqueio(erro: ApiError): Bloqueio {
  try {
    const corpo = JSON.parse(erro.body) as Partial<ChatBlockedResponse>;
    if (typeof corpo.mensagem === "string") {
      return { mensagem: corpo.mensagem, contato: typeof corpo.contato === "string" ? corpo.contato : null };
    }
  } catch {
    // corpo que não é JSON (ex.: página de erro de um proxy): cai na mensagem padrão, sem inventar contato
  }
  return { mensagem: MENSAGEM_BLOQUEIO_PADRAO, contato: null };
}

function garantirSessao(): Promise<void> {
  if (criacao) return criacao;
  atualizar({ ...INICIAL });
  criacao = api
    .post<ChatSessionResponse>("/api/chat/session")
    .then((sessao) => {
      atualizar({ estado: "pronta", sessaoId: sessao.sessao_id, perguntasRestantes: sessao.perguntas_restantes });
    })
    .catch((erro: unknown) => {
      if (erro instanceof ApiError && erro.status === 403) {
        atualizar({ estado: "bloqueada", bloqueio: lerBloqueio(erro) });
        return;
      }
      // Uma criação que falhou não fica guardada: a próxima montagem tenta de novo.
      criacao = null;
      atualizar({ estado: "indisponivel" });
    });
  return criacao;
}

function assinar(ouvinte: () => void): () => void {
  ouvintes.add(ouvinte);
  return () => {
    ouvintes.delete(ouvinte);
  };
}

export interface UseDemoSession extends SessaoDemo {
  registrarResposta: (resposta: { perguntasRestantes?: number; encerrada?: boolean; aviso?: AvisoDaSessao | null }) => void;
  marcarBloqueada: (erro: ApiError) => void;
  marcarExpirada: () => void;
}

/** Abre a sessão do carregamento da página e expõe o estado dela. Com `ativo` falso (modo normal), não chama nada. */
export function useDemoSession(ativo: boolean): UseDemoSession {
  const sessao = useSyncExternalStore(
    assinar,
    () => snapshot,
    () => INICIAL,
  );
  useEffect(() => {
    if (ativo) void garantirSessao();
  }, [ativo]);

  return {
    ...sessao,
    registrarResposta: ({ perguntasRestantes, encerrada, aviso }) => {
      atualizar({
        perguntasRestantes: perguntasRestantes ?? snapshot.perguntasRestantes,
        ...(encerrada ? { estado: "encerrada" as const, aviso: aviso ?? null } : {}),
      });
    },
    marcarBloqueada: (erro) => atualizar({ estado: "bloqueada", bloqueio: lerBloqueio(erro) }),
    marcarExpirada: () => atualizar({ estado: "expirada" }),
  };
}

/** Só para os testes: volta o módulo ao estado de uma página recém-carregada. */
export function resetDemoSessionForTests() {
  snapshot = INICIAL;
  criacao = null;
  ouvintes.clear();
}
