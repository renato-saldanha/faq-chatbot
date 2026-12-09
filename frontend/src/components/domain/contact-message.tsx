interface ContactMessageProps {
  texto: string;
  /** E-mail de contato que aparece no texto; vira um link `mailto:`. Sem ele (ou fora do texto), o texto fica puro. */
  contato?: string | null;
}

/** Mostra um texto do backend e transforma a ocorrência do contato num link `mailto:`, com a pontuação fora do link. */
export function ContactMessage({ texto, contato }: ContactMessageProps) {
  const posicao = contato ? texto.indexOf(contato) : -1;
  if (!contato || posicao === -1) {
    return <>{texto}</>;
  }
  return (
    <>
      {texto.slice(0, posicao)}
      <a href={`mailto:${contato}`}>{contato}</a>
      {texto.slice(posicao + contato.length)}
    </>
  );
}
