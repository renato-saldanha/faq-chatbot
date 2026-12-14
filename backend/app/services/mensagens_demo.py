"""Textos do modo demonstração (PRD §6 F03, Error Handling).

Regra 6: nenhuma mensagem de bloqueio informa a duração do bloqueio nem quando o acesso volta. O contato vem de
`DEMO_CONTACT_EMAIL`; o frontend só transforma o `contato` num link `mailto:`.
"""

MENSAGEM_SESSAO_EXPIRADA = "Sua conversa expirou. Recarregue a página para começar uma nova."
MENSAGEM_RAPIDO_DEMAIS = "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo."
MENSAGEM_CHAT_INDISPONIVEL = "O chat está indisponível no momento. Tente novamente em alguns minutos."
# Reescrita da entrada inválida (PRD §6 F04). Nenhuma traz número nem a contagem de tentativas (Regra 7).
MENSAGEM_ENTRADA_INCOMPREENSIVEL = (
    'Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: "Como cancelo minha conta?"'
)
MENSAGEM_ENTRADA_REPETIDA = "Você acabou de enviar essa mesma pergunta. Tente escrever de outro jeito."


def mensagem_bloqueio(contato: str) -> str:
    return (
        "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. "
        f"Para continuar a conversa ou saber mais sobre o projeto, escreva para {contato}."
    )


def aviso_limite_sessao(perguntas_por_sessao: int) -> str:
    return (
        f"Você chegou ao limite de {perguntas_por_sessao} perguntas desta conversa. "
        "Recarregue a página para começar uma nova."
    )


def aviso_limite_demo(contato: str) -> str:
    return (
        "Você chegou ao limite de perguntas desta demonstração. "
        f"Para continuar a conversa ou saber mais sobre o projeto, escreva para {contato}."
    )
