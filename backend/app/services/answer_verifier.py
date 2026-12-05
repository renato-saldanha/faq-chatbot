"""Confirmação por modelo de linguagem na faixa intermediária da busca (PRD §6 F01).

Com score entre `SIMILARITY_THRESHOLD` e `DIRECT_ANSWER_THRESHOLD`, o item só vai ao visitante se o modelo de
`VERIFICATION_MODEL` disser que a resposta dele cobre a pergunta. Este é o único ponto do backend que chama o modelo
de linguagem. Qualquer falha da chamada vira "não confirmado" (o chat responde "não encontrei"), nunca erro 500 nem o
item sem confirmação (Regra 1).
"""

import logging

from openai import APIError, AsyncOpenAI

from app.services.similarity_service import _motivo_da_falha

logger = logging.getLogger(__name__)

VERIFICATION_TIMEOUT_SECONDS = 5.0
VERIFICATION_MAX_TOKENS = 3
RESPOSTA_QUE_CONFIRMA = "SIM"
MENSAGEM_DE_FALHA = "Falha na confirmação da resposta, respondendo não encontrei: %s"

PROMPT_SISTEMA = (
    "Você confere as respostas de um chatbot de FAQ de uma loja online. Você recebe a mensagem de um cliente e um "
    "item do FAQ, com pergunta e resposta. Responda só SIM se a resposta do item responde ao que o cliente quer "
    "saber, ou só NAO se não responde, inclusive quando o item é do mesmo assunto mas não cobre o que foi perguntado."
)
PROMPT_USUARIO = (
    "Mensagem do cliente: {pergunta}\n\nItem do FAQ\nPergunta: {item}\nResposta: {resposta}\n\n"
    "A resposta do item responde ao que o cliente quer saber? Responda SIM ou NAO."
)


class AnswerVerifier:
    """Pergunta ao modelo de linguagem se a resposta de um item responde à mensagem do visitante."""

    def __init__(self, client: AsyncOpenAI, modelo: str) -> None:
        self._client = client
        self._modelo = modelo

    async def verify(self, pergunta: str, item_pergunta: str, item_resposta: str) -> bool:
        """`True` só quando o modelo devolve `SIM` (sem diferença de caixa nem espaços em volta)."""
        try:
            resposta = await self._client.chat.completions.create(
                model=self._modelo,
                temperature=0,
                max_tokens=VERIFICATION_MAX_TOKENS,
                messages=[
                    {"role": "system", "content": PROMPT_SISTEMA},
                    {
                        "role": "user",
                        "content": PROMPT_USUARIO.format(pergunta=pergunta, item=item_pergunta, resposta=item_resposta),
                    },
                ],
                timeout=VERIFICATION_TIMEOUT_SECONDS,
            )
        except APIError as exc:
            _registrar_falha(exc)
            return False
        if not resposta.choices:
            return False
        conteudo = resposta.choices[0].message.content
        return conteudo is not None and conteudo.strip().upper() == RESPOSTA_QUE_CONFIRMA


def _registrar_falha(exc: APIError) -> None:
    # Só o tipo e o status (`_motivo_da_falha`): a mensagem da API pode trazer a chave mascarada (Regra 22).
    motivo = _motivo_da_falha(exc)
    try:
        logger.warning(MENSAGEM_DE_FALHA, motivo)
    except Exception as erro_do_destino:
        # O destino do log falhou: a confirmação continua respondendo "não encontrei", sem erro 500 (Regra 1). O
        # aviso e a stack dessa falha vão para o último recurso do logging (stderr), que trata as próprias falhas de
        # escrita. A APIError, que está no contexto da exceção, fica fora da stack porque traz a mensagem da API.
        erro_do_destino.__suppress_context__ = True
        if logging.lastResort is not None:
            registro = logger.makeRecord(
                logger.name,
                logging.WARNING,
                __file__,
                0,
                MENSAGEM_DE_FALHA + " (o destino do log falhou)",
                (motivo,),
                (type(erro_do_destino), erro_do_destino, erro_do_destino.__traceback__),
            )
            logging.lastResort.handle(registro)
