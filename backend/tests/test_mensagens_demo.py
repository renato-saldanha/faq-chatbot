import random
import re
import string

from app.services import mensagens_demo as m

# Palavras que dariam prazo ou data ao visitante (Regra 6); a lista do contrato (UI-BLOCK-01), escrita aqui.
PALAVRAS_DE_PRAZO = [
    "dia",
    "dias",
    "semana",
    "semanas",
    "hora",
    "horas",
    "minuto",
    "minutos",
    "data",
    "prazo",
    "até",
]
BLOQUEIO_PADRAO = (
    "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. "
    "Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com."
)


def _sem_prazo(texto: str) -> bool:
    if re.search(r"\d", texto):
        return False
    palavras = re.findall(r"\w+", texto.lower())
    return not any(p in palavras for p in PALAVRAS_DE_PRAZO)


def test_mensagem_bloqueio_usa_contato() -> None:
    assert m.mensagem_bloqueio("ranalisesaldanha@gmail.com") == BLOQUEIO_PADRAO
    assert m.mensagem_bloqueio("contato.teste@exemplo.test").endswith("escreva para contato.teste@exemplo.test.")


def test_mensagem_bloqueio_sem_prazo_para_qualquer_contato() -> None:
    # Regra 6, classe: o texto não informa duração nem data, seja qual for o e-mail configurado. O e-mail é tirado
    # antes da conferência (pode ter dígito), e o resto do texto vem do modelo, sem número nem palavra de prazo.
    gerador = random.Random(20261209)
    contatos = ["ranalisesaldanha@gmail.com", "contato.teste@exemplo.test"]
    contatos += [
        "".join(gerador.choice(string.ascii_lowercase) for _ in range(gerador.randint(3, 12))) + "@exemplo.test"
        for _ in range(50)
    ]
    for contato in contatos:
        texto = m.mensagem_bloqueio(contato)
        assert contato in texto
        assert _sem_prazo(texto.replace(contato, "")), contato


def test_aviso_limite_sessao_usa_numero() -> None:
    assert m.aviso_limite_sessao(10) == (
        "Você chegou ao limite de 10 perguntas desta conversa. Recarregue a página para começar uma nova."
    )
    assert "limite de 25 perguntas" in m.aviso_limite_sessao(25)


def test_aviso_limite_demo_usa_contato() -> None:
    assert m.aviso_limite_demo("ranalisesaldanha@gmail.com") == (
        "Você chegou ao limite de perguntas desta demonstração. Para continuar a conversa ou saber mais sobre o "
        "projeto, escreva para ranalisesaldanha@gmail.com."
    )


def test_avisos_de_limite_nao_informam_prazo() -> None:
    assert _sem_prazo(m.aviso_limite_demo("x@y.test").replace("x@y.test", ""))


def test_constantes_de_erro() -> None:
    assert m.MENSAGEM_SESSAO_EXPIRADA == "Sua conversa expirou. Recarregue a página para começar uma nova."
    assert m.MENSAGEM_RAPIDO_DEMAIS == ("Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo.")
    assert m.MENSAGEM_CHAT_INDISPONIVEL == "O chat está indisponível no momento. Tente novamente em alguns minutos."


def test_mensagens_de_reescrita_da_entrada_invalida() -> None:
    assert m.MENSAGEM_ENTRADA_INCOMPREENSIVEL == (
        "Não consegui entender sua mensagem. Escreva sua pergunta com palavras, "
        'por exemplo: "Como cancelo minha conta?"'
    )
    assert m.MENSAGEM_ENTRADA_REPETIDA == ("Você acabou de enviar essa mesma pergunta. Tente escrever de outro jeito.")


def test_mensagens_de_reescrita_nao_trazem_numero_nem_contagem() -> None:
    # Regra 7: a resposta nunca revela a contagem de tentativas
    for texto in (m.MENSAGEM_ENTRADA_INCOMPREENSIVEL, m.MENSAGEM_ENTRADA_REPETIDA):
        assert not re.search(r"\d", texto)
        assert not re.search(r"tentativa|restam|restante|bloque", texto.lower())
