import { ContactMessage } from "./contact-message";

interface ChatBlockedCardProps {
  mensagem: string;
  contato?: string | null;
}

/** Substitui o formulário quando o IP está bloqueado. Só a mensagem do backend: ela nunca traz prazo (Regra 6). */
export function ChatBlockedCard({ mensagem, contato }: ChatBlockedCardProps) {
  return (
    <div className="chat-blocked-card" role="alert">
      <ContactMessage texto={mensagem} contato={contato} />
    </div>
  );
}
