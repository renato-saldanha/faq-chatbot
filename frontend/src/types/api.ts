export interface Categoria {
  id: number;
  nome: string;
  slug: string;
}

export interface FaqItem {
  id: number;
  categoria_id: number;
  categoria_nome: string;
  pergunta: string;
  resposta: string;
  ativo: boolean;
}

export interface ChatAskRequest {
  pergunta: string;
  /** Só no modo demonstração (NEXT_PUBLIC_DEMO=1): a sessão aberta no carregamento da página. */
  sessao_id?: string;
}

export interface ChatAskResponse {
  resposta: string;
  faq_item_id: number | null;
  categoria: string | null;
  sem_resposta: boolean;
  score: number | null;
  // Campos do modo demonstração (ausentes no modo normal).
  perguntas_restantes?: number;
  sessao_encerrada?: boolean;
  aviso_encerramento?: string | null;
  contato?: string | null;
  // Verdadeiro na reescrita de uma entrada inválida (F04): não é um "não encontrei" e não gasta pergunta.
  invalida?: boolean;
}

export interface ChatSessionResponse {
  sessao_id: string;
  perguntas_restantes: number;
}

/** Corpo do 403 de `/api/chat/session` e `/api/chat/ask`: sem prazo nem data (Regra 6). */
export interface ChatBlockedResponse {
  bloqueado: boolean;
  mensagem: string;
  contato: string;
}

export interface OtpRequestResponse {
  authenticated: boolean;
  codigo_demo?: string;
}

export interface MetricsSummary {
  total_conversas: number;
  total_sem_resposta: number;
  taxa_sem_resposta: number;
}

export interface DailyCount {
  data: string;
  quantidade: number;
}

export interface TopQuestion {
  faq_item_id: number;
  pergunta: string;
  quantidade: number;
}

export interface CategoryBreakdown {
  categoria: string;
  quantidade: number;
}

export interface UnansweredQuestion {
  id: number;
  pergunta_usuario: string;
  criado_em: string;
}
