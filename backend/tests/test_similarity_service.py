import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import httpx
import numpy as np
import pytest
from openai import APIError, AuthenticationError, RateLimitError
from sqlalchemy import inspect
from sqlalchemy.orm import make_transient_to_detached

from app.models import FaqItem
from app.services.embedding_generator import BATCH_SIZE, EmbeddingBatch, EmbeddingBatchGenerator
from app.services.similarity_service import (
    EmbeddingSimilarityService,
    FallbackSimilarityService,
    FuzzySimilarityService,
    HybridSimilarityService,
    MatchResult,
    normalize_text,
)


def _make_api_error() -> APIError:
    return APIError("falha na API", request=MagicMock(), body=None)


def _erro_de_chave_invalida() -> AuthenticationError:
    # a OpenAI devolve a chave mascarada com os últimos 4 caracteres na mensagem; a chave aqui é sintética
    resposta = httpx.Response(401, request=httpx.Request("POST", "http://openai.invalid/v1/embeddings"))
    return AuthenticationError("Incorrect API key provided: sk-test-********WXYZ.", response=resposta, body=None)


def _make_faq_item(
    id_: int,
    pergunta: str,
    resposta: str,
    categoria_nome: str,
    embedding: "list[float] | np.ndarray[Any, np.dtype[Any]] | None" = None,
) -> MagicMock:
    item = MagicMock()
    item.id = id_
    item.categoria_id = id_
    item.pergunta = pergunta
    item.resposta = resposta
    item.ativo = True
    item.embedding = embedding
    item.categoria = MagicMock()
    item.categoria.nome = categoria_nome
    return item


def _make_faq_repository(items: list, nearest: tuple | None = None) -> AsyncMock:
    repository = AsyncMock()
    repository.list_all.return_value = items
    repository.find_nearest_by_embedding.return_value = nearest
    return repository


class FakeGenerator:
    """Gerador em lote falso: vetor fixo por texto (ou o vetor padrão), registra o que recebeu, falha no lote N."""

    def __init__(self, vetor: list[float] | None = None, falhar_no_lote: int | None = None) -> None:
        self.vetor = vetor if vetor is not None else [1.0, 0.0]
        self.falhar_no_lote = falhar_no_lote
        self.chamadas_iter: list[list[str]] = []
        self.chamadas_generate: list[list[str]] = []

    @property
    def chamadas(self) -> list[list[str]]:
        return self.chamadas_iter + self.chamadas_generate

    async def iter_batches(self, textos: Sequence[str]) -> AsyncIterator[EmbeddingBatch]:
        self.chamadas_iter.append(list(textos))
        for numero, inicio in enumerate(range(0, len(textos), BATCH_SIZE), start=1):
            if self.falhar_no_lote == numero:
                raise _make_api_error()
            lote = list(textos[inicio : inicio + BATCH_SIZE])
            yield EmbeddingBatch("m", tuple(lote), tuple(list(self.vetor) for _ in lote))

    async def generate(self, textos: Sequence[str]) -> EmbeddingBatch:
        self.chamadas_generate.append(list(textos))
        return EmbeddingBatch("m", tuple(textos), tuple(list(self.vetor) for _ in textos))


def _make_generator(embedding: list[float] | None = None, falhar_no_lote: int | None = None) -> FakeGenerator:
    return FakeGenerator(embedding, falhar_no_lote)


def _embedding_service(generator: FakeGenerator) -> EmbeddingSimilarityService:
    return EmbeddingSimilarityService(cast(EmbeddingBatchGenerator, generator))


def _make_real_item(id_: int, pergunta: str) -> FaqItem:
    return FaqItem(id=id_, categoria_id=1, pergunta=pergunta, resposta="r", ativo=True, embedding=None)


class TestNormalizeText:
    def test_remove_acentos_e_pontuacao(self) -> None:
        assert normalize_text("Como cancelo minha conta?") == "como cancelo minha conta"
        assert normalize_text("É possível?") == "e possivel"


class TestFuzzySimilarityServiceFindBestMatch:
    @pytest.mark.asyncio
    async def test_match_obvio(self) -> None:
        service = FuzzySimilarityService()
        service._threshold = 0.6
        item = _make_faq_item(1, "Como eu cadastro uma conta nova?", "Acesse a página de cadastro.", "Conta")
        faq_repository = _make_faq_repository([item])

        result = await service.find_best_match("Como eu cadastro uma conta nova?", faq_repository)

        assert result is not None
        assert result.faq_item_id == 1
        assert result.categoria == "Conta"
        assert result.score >= 0.6

    @pytest.mark.asyncio
    async def test_sem_match_score_baixo(self) -> None:
        service = FuzzySimilarityService()
        service._threshold = 0.6
        item = _make_faq_item(1, "Como cancelo minha conta?", "Entre em contato com o suporte.", "Conta")
        faq_repository = _make_faq_repository([item])

        result = await service.find_best_match("Qual a previsão do tempo amanhã em Marte?", faq_repository)

        assert result is None

    @pytest.mark.asyncio
    async def test_pergunta_vazia(self) -> None:
        service = FuzzySimilarityService()
        faq_repository = _make_faq_repository([])

        result = await service.find_best_match("   ", faq_repository)

        assert result is None


class TestFuzzySimilarityServiceLimiar:
    @pytest.mark.asyncio
    async def test_fuzzy_usa_limiar_do_construtor(self) -> None:
        item = _make_faq_item(1, "O pagamento por Pix demora quanto tempo para confirmar?", "Resposta.", "Pagamentos")
        faq_repository = _make_faq_repository([item])
        pergunta = "Quanto tempo demora pra chegar meu produto?"

        com_072 = await FuzzySimilarityService(threshold=0.72).find_best_match(pergunta, faq_repository)
        com_065 = await FuzzySimilarityService(threshold=0.65).find_best_match(pergunta, faq_repository)

        assert com_072 is None
        assert com_065 is not None
        assert com_065.score == pytest.approx(0.6875)

    def test_fuzzy_sem_argumento_usa_similarity_threshold(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.similarity_service.get_settings", lambda: MagicMock(similarity_threshold=0.61)
        )

        assert FuzzySimilarityService()._threshold == 0.61

    def test_fuzzy_com_limiar_explicito_ignora_similarity_threshold(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.similarity_service.get_settings", lambda: MagicMock(similarity_threshold=0.61)
        )

        assert FuzzySimilarityService(threshold=0.0)._threshold == 0.0


class TestEmbeddingSimilarityServiceEnsureEmbeddings:
    @pytest.mark.asyncio
    async def test_calcula_apenas_itens_sem_embedding(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        item_sem_embedding = _make_real_item(1, "Como cancelo minha conta?")
        item_com_embedding = _make_real_item(2, "Como troco meu email?")
        item_com_embedding.embedding = [0.5, 0.5]
        faq_repository = AsyncMock()

        await service.ensure_embeddings([item_sem_embedding, item_com_embedding], faq_repository)

        assert item_sem_embedding.embedding == [1.0, 0.0]
        assert item_com_embedding.embedding == [0.5, 0.5]
        assert generator.chamadas_iter == [["como cancelo minha conta"]]
        faq_repository.save_embedding_batch.assert_awaited_once_with([(1, [1.0, 0.0])])

    @pytest.mark.asyncio
    async def test_nao_chama_gerador_nem_grava_quando_todos_ja_tem_embedding(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        item = _make_real_item(1, "Como cancelo minha conta?")
        item.embedding = [0.1, 0.2]
        faq_repository = AsyncMock()

        await service.ensure_embeddings([item], faq_repository)

        assert generator.chamadas == []
        faq_repository.save_embedding_batch.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_ensure_embeddings_50_pendentes_um_lote(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        itens = [_make_real_item(i, f"Pergunta número {i}?") for i in range(1, 51)]
        faq_repository = AsyncMock()

        await service.ensure_embeddings(itens, faq_repository)

        assert len(generator.chamadas_iter) == 1
        assert generator.chamadas_iter[0] == [f"pergunta numero {i}" for i in range(1, 51)]
        faq_repository.save_embedding_batch.assert_awaited_once()
        pares = faq_repository.save_embedding_batch.await_args.args[0]
        assert [p[0] for p in pares] == list(range(1, 51))

    @pytest.mark.asyncio
    async def test_ensure_embeddings_grava_lote_antes_da_falha(self) -> None:
        generator = _make_generator([1.0, 0.0], falhar_no_lote=2)
        service = _embedding_service(generator)
        itens = [_make_real_item(i, f"Pergunta número {i}?") for i in range(1, 151)]
        faq_repository = AsyncMock()

        with pytest.raises(APIError):
            await service.ensure_embeddings(itens, faq_repository)

        faq_repository.save_embedding_batch.assert_awaited_once()
        pares = faq_repository.save_embedding_batch.await_args.args[0]
        assert [p[0] for p in pares] == list(range(1, 101))
        assert all(item.embedding is not None for item in itens[:100])
        assert all(item.embedding is None for item in itens[100:])

    @pytest.mark.asyncio
    async def test_ensure_embeddings_grava_cada_lote_antes_de_pedir_o_proximo(self) -> None:
        eventos: list[str] = []

        class GeradorQueRegistra(FakeGenerator):
            async def iter_batches(self, textos: Sequence[str]) -> AsyncIterator[EmbeddingBatch]:
                async for lote in super().iter_batches(textos):
                    eventos.append(f"lote de {len(lote.textos)} entregue")
                    yield lote

        faq_repository = AsyncMock()
        faq_repository.save_embedding_batch.side_effect = lambda pares: eventos.append(f"gravou {len(pares)}")
        service = _embedding_service(GeradorQueRegistra())
        itens = [_make_real_item(i, f"Pergunta número {i}?") for i in range(1, 151)]

        await service.ensure_embeddings(itens, faq_repository)

        assert eventos == ["lote de 100 entregue", "gravou 100", "lote de 50 entregue", "gravou 50"]

    @pytest.mark.asyncio
    async def test_ensure_embeddings_pendentes_ordenados_por_id(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        itens = [_make_real_item(3, "Terceira?"), _make_real_item(1, "Primeira?"), _make_real_item(2, "Segunda?")]
        faq_repository = AsyncMock()

        await service.ensure_embeddings(itens, faq_repository)

        assert generator.chamadas_iter == [["primeira", "segunda", "terceira"]]
        pares = faq_repository.save_embedding_batch.await_args.args[0]
        assert [p[0] for p in pares] == [1, 2, 3]

    @pytest.mark.asyncio
    async def test_ensure_embeddings_atribui_em_memoria_sem_marcar_como_alterado(self) -> None:
        service = _embedding_service(_make_generator([1.0, 0.0]))
        item = _make_real_item(1, "Como cancelo minha conta?")
        make_transient_to_detached(item)  # como um item recém-carregado do banco: sem histórico de alterações
        faq_repository = AsyncMock()

        await service.ensure_embeddings([item], faq_repository)

        assert item.embedding == [1.0, 0.0]
        estado = inspect(item)
        assert estado.modified is False
        assert estado.attrs.embedding.history.has_changes() is False

    @pytest.mark.asyncio
    async def test_vector_for_usa_gerador_com_o_texto_normalizado(self) -> None:
        generator = _make_generator([0.5, 0.5])
        service = _embedding_service(generator)

        vetor = await service.vector_for("Qual o prazo de entrega?")

        assert vetor == [0.5, 0.5]
        assert generator.chamadas_generate == [["qual o prazo de entrega"]]

    @pytest.mark.asyncio
    async def test_pergunta_vazia_nao_chama_gerador(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        faq_repository = AsyncMock()

        result = await service.find_best_match("   ", faq_repository)

        assert result is None
        assert generator.chamadas == []


class TestEmbeddingSimilarityServiceFindBestMatch:
    @pytest.mark.asyncio
    async def test_match_via_distancia_de_cosseno(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        service._threshold = 0.5
        item = _make_faq_item(
            1, "Como cadastro uma conta nova?", "Acesse a página de cadastro.", "Conta", embedding=[1.0, 0.0]
        )
        faq_repository = _make_faq_repository([item], nearest=(item, 0.05))

        result = await service.find_best_match("Como crio uma conta?", faq_repository)

        assert result is not None
        assert result.faq_item_id == 1
        assert result.categoria == "Conta"
        assert result.score == pytest.approx(0.95)
        faq_repository.find_nearest_by_embedding.assert_awaited_once_with([1.0, 0.0], [1])

    @pytest.mark.asyncio
    async def test_score_abaixo_do_threshold_retorna_none(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        service._threshold = 0.6
        item = _make_faq_item(1, "Como cadastro uma conta nova?", "Resposta.", "Conta", embedding=[1.0, 0.0])
        faq_repository = _make_faq_repository([item], nearest=(item, 0.9))

        result = await service.find_best_match("pergunta bem diferente", faq_repository)

        assert result is None

    @pytest.mark.asyncio
    async def test_sem_itens_ativos_retorna_none(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        faq_repository = _make_faq_repository([])

        result = await service.find_best_match("Como cancelo minha conta?", faq_repository)

        assert result is None
        assert generator.chamadas == []


class TestHybridSimilarityServiceCosineSimilarity:
    def test_vetores_identicos_tem_similaridade_um(self) -> None:
        assert HybridSimilarityService._cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)

    def test_vetores_ortogonais_tem_similaridade_zero(self) -> None:
        assert HybridSimilarityService._cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)

    def test_vetor_nulo_retorna_zero_sem_dividir_por_zero(self) -> None:
        assert HybridSimilarityService._cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


class TestHybridSimilarityServiceFindBestMatch:
    @pytest.mark.asyncio
    async def test_combina_score_fuzzy_e_embedding_do_mesmo_item(self) -> None:
        embedding_service = _embedding_service(_make_generator([1.0, 0.0]))
        fuzzy_service = FuzzySimilarityService()
        service = HybridSimilarityService(fuzzy_service, embedding_service)
        service._threshold = 0.1

        item = _make_faq_item(
            1,
            "Como cadastro uma conta nova?",
            "Acesse a página de cadastro.",
            "Conta",
            embedding=np.array([1.0, 0.0]),
        )
        faq_repository = _make_faq_repository([item])

        result = await service.find_best_match("Como cadastro uma conta nova?", faq_repository)

        assert result is not None
        assert result.faq_item_id == 1
        assert result.categoria == "Conta"
        assert result.score > 0.9

    @pytest.mark.asyncio
    async def test_pergunta_vazia(self) -> None:
        service = HybridSimilarityService(FuzzySimilarityService(), _embedding_service(_make_generator([1.0, 0.0])))
        faq_repository = _make_faq_repository([])

        result = await service.find_best_match("   ", faq_repository)

        assert result is None

    @pytest.mark.asyncio
    async def test_sem_itens_ativos_retorna_none(self) -> None:
        service = HybridSimilarityService(FuzzySimilarityService(), _embedding_service(_make_generator([1.0, 0.0])))
        faq_repository = _make_faq_repository([])

        result = await service.find_best_match("Como cancelo minha conta?", faq_repository)

        assert result is None


class TestFallbackSimilarityServiceFindBestMatch:
    @pytest.mark.asyncio
    async def test_usa_primary_quando_nao_ha_erro(self) -> None:
        item = _make_faq_item(1, "Como cadastro uma conta nova?", "Acesse a página de cadastro.", "Conta")
        faq_repository = _make_faq_repository([item])
        primary = AsyncMock()
        primary.find_best_match.return_value = MatchResult(
            faq_item_id=1, categoria_id=1, resposta="Acesse a página de cadastro.", categoria="Conta", score=0.9
        )
        fuzzy = FuzzySimilarityService()
        service = FallbackSimilarityService(primary, fuzzy)

        result = await service.find_best_match("Como cadastro uma conta nova?", faq_repository)

        assert result is not None
        assert result.faq_item_id == 1
        primary.find_best_match.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_degrada_para_fuzzy_quando_primary_lanca_api_error(self) -> None:
        item = _make_faq_item(1, "Como cadastro uma conta nova?", "Acesse a página de cadastro.", "Conta")
        faq_repository = _make_faq_repository([item])
        primary = AsyncMock()
        primary.find_best_match.side_effect = _make_api_error()
        fuzzy = FuzzySimilarityService()
        fuzzy._threshold = 0.5
        service = FallbackSimilarityService(primary, fuzzy)

        result = await service.find_best_match("Como cadastro uma conta nova?", faq_repository)

        assert result is not None
        assert result.faq_item_id == 1
        assert result.score >= 0.5

    @pytest.mark.asyncio
    async def test_vector_for_degrada_para_fuzzy_quando_primary_lanca_api_error(self) -> None:
        primary = AsyncMock()
        primary.vector_for.side_effect = _make_api_error()
        fuzzy = FuzzySimilarityService()
        service = FallbackSimilarityService(primary, fuzzy)

        result = await service.vector_for("Como cadastro uma conta nova?")

        assert result == normalize_text("Como cadastro uma conta nova?")

    @pytest.mark.asyncio
    async def test_fallback_429_responde_pelo_fuzzy_e_loga(self, caplog: pytest.LogCaptureFixture) -> None:
        item = _make_faq_item(1, "Como recupero minha senha?", "Clique em Esqueci minha senha.", "Conta")
        faq_repository = _make_faq_repository([item])
        resposta = httpx.Response(429, request=httpx.Request("POST", "http://openai.invalid/v1/embeddings"))
        primary = AsyncMock()
        primary.find_best_match.side_effect = RateLimitError("limite de gasto", response=resposta, body=None)
        service = FallbackSimilarityService(primary, FuzzySimilarityService(threshold=0.72))

        with caplog.at_level(logging.WARNING):
            result = await service.find_best_match("Como recupero minha cenha?", faq_repository)

        assert result is not None
        assert result.faq_item_id == 1
        assert result.score == pytest.approx(0.76)
        assert "Falha na API OpenAI em find_best_match, usando fallback fuzzy" in caplog.text

    @pytest.mark.asyncio
    async def test_log_do_fallback_traz_tipo_e_status_sem_a_mensagem_da_api(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        item = _make_faq_item(1, "Como recupero minha senha?", "Clique em Esqueci minha senha.", "Conta")
        faq_repository = _make_faq_repository([item])
        primary = AsyncMock()
        primary.find_best_match.side_effect = _erro_de_chave_invalida()
        service = FallbackSimilarityService(primary, FuzzySimilarityService(threshold=0.72))

        with caplog.at_level(logging.WARNING):
            await service.find_best_match("Como recupero minha cenha?", faq_repository)

        assert "AuthenticationError (HTTP 401)" in caplog.text
        assert "WXYZ" not in caplog.text

    @pytest.mark.asyncio
    async def test_log_do_fallback_em_vector_for_nao_traz_a_mensagem_da_api(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        primary = AsyncMock()
        primary.vector_for.side_effect = _erro_de_chave_invalida()
        service = FallbackSimilarityService(primary, FuzzySimilarityService())

        with caplog.at_level(logging.WARNING):
            await service.vector_for("Como recupero minha senha?")

        assert "AuthenticationError (HTTP 401)" in caplog.text
        assert "WXYZ" not in caplog.text
