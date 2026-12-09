import logging
import re
import unicodedata
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from openai import APIError
from rapidfuzz import fuzz
from sqlalchemy.orm.attributes import set_committed_value

from app.config import get_settings
from app.models import FaqItem, FaqParafrase
from app.repositories.faq_repository import FaqRepository, VetorDoItem
from app.services.embedding_generator import EmbeddingBatchGenerator, RespostaForaDoFormato

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MatchResult:
    faq_item_id: int
    categoria_id: int
    resposta: str
    categoria: str
    score: float
    # A pergunta cadastrada do item: a confirmação mostra ao modelo a pergunta e a resposta dele.
    pergunta: str


@dataclass(frozen=True)
class Candidato:
    """Um item do ranking da avaliação: o id e o score que o backend deu a ele, sem limiar nem confirmação."""

    faq_item_id: int
    score: float


def _melhores(candidatos: Sequence[Candidato], k: int) -> list[Candidato]:
    """Os `k` de maior score; o empate fica com o menor `faq_item_id` (ordem estável entre as rodadas)."""
    return sorted(candidatos, key=lambda candidato: (-candidato.score, candidato.faq_item_id))[:k]


def normalize_text(texto: str) -> str:
    texto = texto.lower().strip()
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^\w\s]", "", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto


def texto_do_item(pergunta: str, resposta: str) -> str:
    """Texto do qual sai o embedding de um item: a pergunta seguida da resposta, normalizadas (PRD §6 F01).

    A resposta traz as palavras que a pergunta cadastrada não tem; a pergunta do visitante continua indo sozinha
    ao gerador (`vector_for`). Mudar a pergunta ou a resposta invalida o vetor (`FaqRepository.update`).
    """
    return normalize_text(f"{pergunta} {resposta}")


@dataclass(frozen=True)
class VetorPendente:
    """Um texto que ainda não tem vetor: o de um item (`texto_do_item`) ou o de uma paráfrase (`normalize_text`)."""

    alvo: Literal["item", "parafrase"]
    id: int
    texto: str
    # Só do item: a pergunta e a resposta lidas junto com o texto, que vão à gravação do vetor (`VetorDoItem`).
    pergunta: str | None = None
    resposta: str | None = None


def vetores_pendentes(itens: Sequence[FaqItem], parafrases: Sequence[FaqParafrase]) -> list[VetorPendente]:
    """Os itens sem vetor por `id`, depois as paráfrases sem vetor por `id`: a ordem em que entram nos lotes."""
    pendentes = [
        VetorPendente("item", item.id, texto_do_item(item.pergunta, item.resposta), item.pergunta, item.resposta)
        for item in sorted(itens, key=lambda item: item.id)
        if item.embedding is None
    ]
    pendentes.extend(
        VetorPendente("parafrase", parafrase.id, normalize_text(parafrase.texto))
        for parafrase in sorted(parafrases, key=lambda parafrase: parafrase.id)
        if parafrase.embedding is None
    )
    return pendentes


async def gravar_lote(
    faq_repository: FaqRepository, pendentes: Sequence[VetorPendente], vetores: Sequence[list[float]]
) -> None:
    """Grava os vetores de um lote, cada parte na sua tabela (um lote misto confirma duas transações)."""
    pares = list(zip(pendentes, vetores, strict=True))
    # O item sempre traz a pergunta e a resposta lidas (`vetores_pendentes`); sem elas, o vetor não é gravado.
    dos_itens = [
        VetorDoItem(pendente.id, pendente.pergunta, pendente.resposta, vetor)
        for pendente, vetor in pares
        if pendente.alvo == "item" and pendente.pergunta is not None and pendente.resposta is not None
    ]
    das_parafrases = [(pendente.id, vetor) for pendente, vetor in pares if pendente.alvo == "parafrase"]
    if dos_itens:
        await faq_repository.save_embedding_batch(dos_itens)
    if das_parafrases:
        await faq_repository.save_parafrase_embedding_batch(das_parafrases)


class SimilarityService(ABC):
    @abstractmethod
    async def find_best_match(self, pergunta: str, faq_repository: FaqRepository) -> MatchResult | None: ...

    @abstractmethod
    async def vector_for(self, texto: str) -> object: ...

    @abstractmethod
    async def ranking(self, pergunta: str, faq_repository: FaqRepository, k: int) -> list[Candidato]:
        """Até `k` itens ativos do maior score para o menor, sem limiar nem confirmação (spec da F01, D30).

        Só o `eval_similarity` usa, para mostrar a posição do item certo; o chat responde pelo `find_best_match`.
        Pergunta vazia depois de `normalize_text`, ou nenhum item ativo, dá `[]`.
        """
        ...


class FuzzySimilarityService(SimilarityService):
    """Protótipo A do PRD §5 — comparação léxica via rapidfuzz, sem custo de API externa."""

    def __init__(self, threshold: float | None = None) -> None:
        # None usa SIMILARITY_THRESHOLD; o fuzzy de fallback recebe FALLBACK_SIMILARITY_THRESHOLD pela fábrica.
        self._threshold = threshold if threshold is not None else get_settings().similarity_threshold

    async def vector_for(self, texto: str) -> str:
        return normalize_text(texto)

    async def find_best_match(self, pergunta: str, faq_repository: FaqRepository) -> MatchResult | None:
        pergunta_normalizada = normalize_text(pergunta)
        if not pergunta_normalizada:
            return None

        itens = await faq_repository.list_all(only_active=True)
        if not itens:
            return None

        best_item: FaqItem | None = None
        best_score = 0.0
        for item in itens:
            score = fuzz.token_sort_ratio(pergunta_normalizada, normalize_text(item.pergunta)) / 100.0
            if score > best_score:
                best_score = score
                best_item = item

        if best_item is None or best_score < self._threshold:
            return None

        return MatchResult(
            faq_item_id=best_item.id,
            categoria_id=best_item.categoria_id,
            resposta=best_item.resposta,
            categoria=best_item.categoria.nome,
            score=best_score,
            pergunta=best_item.pergunta,
        )

    async def ranking(self, pergunta: str, faq_repository: FaqRepository, k: int) -> list[Candidato]:
        pergunta_normalizada = normalize_text(pergunta)
        if not pergunta_normalizada:
            return []

        itens = await faq_repository.list_all(only_active=True)
        return _melhores(
            [
                Candidato(item.id, fuzz.token_sort_ratio(pergunta_normalizada, normalize_text(item.pergunta)) / 100.0)
                for item in itens
            ],
            k,
        )


class EmbeddingSimilarityService(SimilarityService):
    """Protótipo B do PRD §5 — comparação semântica via embeddings da OpenAI.

    Cache de embedding: FaqItem.embedding é calculado e persistido na primeira
    consulta que o encontrar vazio (lazy population) — não recalcula a cada
    seed/boot, só quando o item ainda não tem vetor salvo. Comparação por
    cosseno é feita no Postgres via pgvector (cosine_distance), não em Python.
    """

    def __init__(self, generator: EmbeddingBatchGenerator) -> None:
        self._generator = generator
        self._threshold = get_settings().similarity_threshold

    async def vector_for(self, texto: str) -> list[float]:
        batch = await self._generator.generate([normalize_text(texto)])
        return batch.vetores[0]

    async def ensure_embeddings(
        self, itens: list[FaqItem], faq_repository: FaqRepository, *, incluir_parafrases: bool = False
    ) -> None:
        """Gera, em lotes, o embedding dos itens que ainda não têm (cache lazy), gravando cada lote no banco.

        Com `incluir_parafrases`, as paráfrases sem vetor desses itens vão nos mesmos lotes, depois dos itens
        (`vetores_pendentes`); só a busca embedding as usa, a híbrida compara só os itens. Cada lote que volta é
        gravado (e o vetor dos itens atribuído em memória) antes de o próximo ser pedido; se um lote falhar, os
        anteriores já estão no banco e a consulta seguinte retoma só os restantes.
        """
        parafrases: list[FaqParafrase] = []
        if incluir_parafrases:
            parafrases = await faq_repository.list_parafrases_without_embedding([item.id for item in itens])
        pendentes = vetores_pendentes(itens, parafrases)
        if not pendentes:
            return
        itens_por_id = {item.id: item for item in itens}
        posicao = 0
        async for lote in self._generator.iter_batches([pendente.texto for pendente in pendentes]):
            fim = posicao + len(lote.vetores)
            parte = pendentes[posicao:fim]
            await gravar_lote(faq_repository, parte, lote.vetores)
            for pendente, vetor in zip(parte, lote.vetores, strict=True):
                if pendente.alvo == "item":
                    # Sem marcar o objeto como alterado: o vetor já está no banco.
                    set_committed_value(itens_por_id[pendente.id], "embedding", vetor)
            posicao = fim

    async def find_best_match(self, pergunta: str, faq_repository: FaqRepository) -> MatchResult | None:
        pergunta_normalizada = normalize_text(pergunta)
        if not pergunta_normalizada:
            return None

        itens = await faq_repository.list_all(only_active=True)
        if not itens:
            return None

        await self.ensure_embeddings(itens, faq_repository, incluir_parafrases=True)

        query_vector = await self.vector_for(pergunta)

        nearest = await faq_repository.find_nearest_by_embedding(query_vector, [item.id for item in itens])
        if nearest is None:
            return None

        best_item, distance = nearest
        score = 1.0 - distance
        if score < self._threshold:
            return None

        categoria = next(item.categoria for item in itens if item.id == best_item.id)
        return MatchResult(
            faq_item_id=best_item.id,
            categoria_id=best_item.categoria_id,
            resposta=best_item.resposta,
            categoria=categoria.nome,
            score=score,
            pergunta=best_item.pergunta,
        )

    async def ranking(self, pergunta: str, faq_repository: FaqRepository, k: int) -> list[Candidato]:
        if not normalize_text(pergunta):
            return []

        itens = await faq_repository.list_all(only_active=True)
        if not itens:
            return []

        await self.ensure_embeddings(itens, faq_repository, incluir_parafrases=True)
        query_vector = await self.vector_for(pergunta)
        # Score = 1 - distância de cosseno, como no find_best_match; o repositório já devolve só os `k` primeiros.
        pares = await faq_repository.rank_by_embedding(query_vector, [item.id for item in itens], k)
        return [Candidato(faq_item_id, 1.0 - distancia) for faq_item_id, distancia in pares]


class HybridSimilarityService(SimilarityService):
    """Protótipo C do PRD §5 — combina os scores de fuzzy e embedding.

    score_final = alpha * score_embedding + (1 - alpha) * score_trigram,
    calculado para cada FaqItem ativo (não reaproveita find_best_match de
    cada serviço isolado — precisamos do score de AMBOS pro MESMO conjunto
    de candidatos, não só o vencedor de cada busca independente). Reaproveita
    normalize_text (fuzzy) e vector_for/embedding persistido (embedding) de
    cada serviço injetado, evitando duplicar a lógica de comparação em si.
    """

    ALPHA = 0.6

    def __init__(self, fuzzy: FuzzySimilarityService, embedding: EmbeddingSimilarityService) -> None:
        self._fuzzy = fuzzy
        self._embedding = embedding
        self._threshold = get_settings().similarity_threshold

    async def vector_for(self, texto: str) -> list[float]:
        return await self._embedding.vector_for(texto)

    async def find_best_match(self, pergunta: str, faq_repository: FaqRepository) -> MatchResult | None:
        pergunta_normalizada = normalize_text(pergunta)
        if not pergunta_normalizada:
            return None

        itens = await faq_repository.list_all(only_active=True)
        if not itens:
            return None

        await self._embedding.ensure_embeddings(itens, faq_repository)
        query_vector = await self.vector_for(pergunta)

        best_item: FaqItem | None = None
        best_score = 0.0
        for item in itens:
            score_fuzzy = fuzz.token_sort_ratio(pergunta_normalizada, normalize_text(item.pergunta)) / 100.0
            score_embedding = (
                self._cosine_similarity(query_vector, item.embedding) if item.embedding is not None else 0.0
            )
            score_final = self.ALPHA * score_embedding + (1 - self.ALPHA) * score_fuzzy
            if score_final > best_score:
                best_score = score_final
                best_item = item

        if best_item is None or best_score < self._threshold:
            return None

        return MatchResult(
            faq_item_id=best_item.id,
            categoria_id=best_item.categoria_id,
            resposta=best_item.resposta,
            categoria=best_item.categoria.nome,
            score=best_score,
            pergunta=best_item.pergunta,
        )

    async def ranking(self, pergunta: str, faq_repository: FaqRepository, k: int) -> list[Candidato]:
        pergunta_normalizada = normalize_text(pergunta)
        if not pergunta_normalizada:
            return []

        itens = await faq_repository.list_all(only_active=True)
        if not itens:
            return []

        await self._embedding.ensure_embeddings(itens, faq_repository)
        query_vector = await self.vector_for(pergunta)

        candidatos = []
        for item in itens:
            score_fuzzy = fuzz.token_sort_ratio(pergunta_normalizada, normalize_text(item.pergunta)) / 100.0
            score_embedding = (
                self._cosine_similarity(query_vector, item.embedding) if item.embedding is not None else 0.0
            )
            candidatos.append(Candidato(item.id, self.ALPHA * score_embedding + (1 - self.ALPHA) * score_fuzzy))
        return _melhores(candidatos, k)

    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        norm_a = sum(x * x for x in a) ** 0.5
        norm_b = sum(y * y for y in b) ** 0.5
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return dot / (norm_a * norm_b)


class Verificador(Protocol):
    """O que a camada de confirmação precisa do `AnswerVerifier` (app/services/answer_verifier.py)."""

    async def verify(self, pergunta: str, item_pergunta: str, item_resposta: str) -> bool: ...


class ConfirmingSimilarityService(SimilarityService):
    """Responde direto a partir de `direct_answer_threshold`; abaixo dele, só com a confirmação do modelo (PRD §6 F01).

    A busca envolvida já devolve `None` abaixo de `SIMILARITY_THRESHOLD`, então o modelo só é consultado na faixa
    intermediária. Sem o `SIM`, inclusive quando a confirmação falha, a resposta é "não encontrei" (`None`), nunca o
    item sem confirmação. Uma falha dos embeddings sobe sem passar pelo modelo e o `FallbackSimilarityService`, que
    envolve esta camada, responde pelo fuzzy.
    """

    def __init__(self, primary: SimilarityService, verifier: Verificador, direct_answer_threshold: float) -> None:
        self._primary = primary
        self._verifier = verifier
        self._direct_answer_threshold = direct_answer_threshold

    async def vector_for(self, texto: str) -> object:
        return await self._primary.vector_for(texto)

    async def find_best_match(self, pergunta: str, faq_repository: FaqRepository) -> MatchResult | None:
        match = await self._primary.find_best_match(pergunta, faq_repository)
        if match is None or match.score >= self._direct_answer_threshold:
            return match
        if await self._verifier.verify(pergunta, match.pergunta, match.resposta):
            return match
        return None

    async def ranking(self, pergunta: str, faq_repository: FaqRepository, k: int) -> list[Candidato]:
        # O ranking mostra onde o item certo ficou na busca, sem a confirmação: nunca consulta o modelo.
        return await self._primary.ranking(pergunta, faq_repository, k)


class FallbackSimilarityService(SimilarityService):
    """Envolve um backend que depende da API OpenAI (embedding/hybrid) e degrada para fuzzy se ela falhar.

    Falha de rede, timeout, rate limit ou chave inválida (openai.APIError e
    subclasses) e resposta fora do formato da API (RespostaForaDoFormato) não
    devem derrubar o chat — melhor responder com o backend mais fraco (fuzzy)
    do que retornar 500 pro usuário final.
    """

    def __init__(self, primary: SimilarityService, fuzzy: FuzzySimilarityService) -> None:
        self._primary = primary
        self._fuzzy = fuzzy

    async def vector_for(self, texto: str) -> object:
        try:
            return await self._primary.vector_for(texto)
        except (APIError, RespostaForaDoFormato) as exc:
            motivo = _motivo_da_falha(exc)
        # O aviso sai fora do `except` (ver `_registrar_aviso`).
        _registrar_aviso(logger, "Falha na API OpenAI em vector_for, usando fallback fuzzy: %s", motivo)
        return await self._fuzzy.vector_for(texto)

    async def find_best_match(self, pergunta: str, faq_repository: FaqRepository) -> MatchResult | None:
        try:
            return await self._primary.find_best_match(pergunta, faq_repository)
        except (APIError, RespostaForaDoFormato) as exc:
            motivo = _motivo_da_falha(exc)
        # O aviso sai fora do `except` (ver `_registrar_aviso`).
        _registrar_aviso(logger, "Falha na API OpenAI em find_best_match, usando fallback fuzzy: %s", motivo)
        return await self._fuzzy.find_best_match(pergunta, faq_repository)

    async def ranking(self, pergunta: str, faq_repository: FaqRepository, k: int) -> list[Candidato]:
        try:
            return await self._primary.ranking(pergunta, faq_repository, k)
        except (APIError, RespostaForaDoFormato) as exc:
            motivo = _motivo_da_falha(exc)
        # O aviso sai fora do `except` (ver `_registrar_aviso`).
        _registrar_aviso(logger, "Falha na API OpenAI em ranking, usando fallback fuzzy: %s", motivo)
        return await self._fuzzy.ranking(pergunta, faq_repository, k)


def _motivo_da_falha(exc: Exception) -> str:
    # Só o tipo e o status, sem a mensagem nem o traceback: a OpenAI devolve na mensagem
    # a chave mascarada com os últimos caracteres (Regra 22). Também usado por scripts/gerar_embeddings.py.
    status = getattr(exc, "status_code", None)
    return f"{type(exc).__name__} (HTTP {status})" if status else type(exc).__name__


def _registrar_aviso(log: logging.Logger, mensagem: str, motivo: str) -> None:
    """Registra o aviso de uma falha da OpenAI sem deixar a falha do destino do log virar erro 500 (Regra 1).

    Chame fora do bloco `except` da falha, só com o motivo (`_motivo_da_falha`). A mensagem da exceção da OpenAI pode
    trazer a chave mascarada (Regra 22), e os handlers da biblioteca tratam a própria falha de escrita em
    `Handler.handleError`, que imprime no stderr a stack dessa falha com a exceção que estava sendo tratada.

    Se o destino do log levantar a falha para fora, o aviso e a stack dessa falha vão para o último recurso do logging
    (stderr), que trata as próprias falhas de escrita, sem nenhuma exceção anterior no contexto.
    """
    try:
        log.warning(mensagem, motivo)
    except Exception as erro_do_destino:
        erro_do_destino.__suppress_context__ = True
        if logging.lastResort is not None:
            registro = log.makeRecord(
                log.name,
                logging.WARNING,
                __file__,
                0,
                mensagem + " (o destino do log falhou)",
                (motivo,),
                (type(erro_do_destino), erro_do_destino, erro_do_destino.__traceback__),
            )
            logging.lastResort.handle(registro)
