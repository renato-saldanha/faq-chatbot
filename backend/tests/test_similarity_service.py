import io
import logging
import math
import random
import zlib
from collections.abc import AsyncIterator, Sequence
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import httpx
import numpy as np
import pytest
from openai import APIError, AuthenticationError, RateLimitError
from rapidfuzz import fuzz
from sqlalchemy import inspect
from sqlalchemy.orm import make_transient_to_detached

from app.models import Categoria, FaqItem, FaqParafrase
from app.repositories.faq_repository import VetorDoItem
from app.services import similarity_service
from app.services.embedding_generator import (
    BATCH_SIZE,
    EmbeddingBatch,
    EmbeddingBatchGenerator,
    RespostaForaDoFormato,
)
from app.services.similarity_service import (
    ConfirmingSimilarityService,
    EmbeddingSimilarityService,
    FallbackSimilarityService,
    FuzzySimilarityService,
    HybridSimilarityService,
    MatchResult,
    normalize_text,
    texto_do_item,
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
    repository.list_parafrases_without_embedding.return_value = []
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


class _GeradorQueEditaOsItens(FakeGenerator):
    """Gerador que, depois de entregar cada lote, simula uma edição concorrente: os itens mostram o texto novo."""

    def __init__(self, itens: list[FaqItem]) -> None:
        super().__init__()
        self.itens = itens

    async def iter_batches(self, textos: Sequence[str]) -> AsyncIterator[EmbeddingBatch]:
        async for lote in super().iter_batches(textos):
            yield lote
            for item in self.itens:
                item.pergunta = f"{item.pergunta} editada"
                item.resposta = f"nova {item.resposta}"


def _make_generator(embedding: list[float] | None = None, falhar_no_lote: int | None = None) -> FakeGenerator:
    return FakeGenerator(embedding, falhar_no_lote)


def _embedding_service(generator: FakeGenerator) -> EmbeddingSimilarityService:
    return EmbeddingSimilarityService(cast(EmbeddingBatchGenerator, generator))


def _make_real_item(id_: int, pergunta: str, resposta: str = "Resposta.") -> FaqItem:
    return FaqItem(id=id_, categoria_id=1, pergunta=pergunta, resposta=resposta, ativo=True, embedding=None)


def _parafrase(id_: int, faq_item_id: int, texto: str) -> FaqParafrase:
    return FaqParafrase(id=id_, faq_item_id=faq_item_id, texto=texto, embedding=None)


def _repositorio_com_parafrases(parafrases: list[FaqParafrase]) -> AsyncMock:
    repositorio = AsyncMock()
    repositorio.list_parafrases_without_embedding.return_value = parafrases
    return repositorio


PRAZO = "Qual o prazo de entrega?"
RESPOSTA_PRAZO = "O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região."
TEXTO_PRAZO = "qual o prazo de entrega o prazo padrao e de 5 a 10 dias uteis dependendo da sua regiao"
SENHA = "Como recupero minha senha?"
RESPOSTA_SENHA = "Clique em 'Esqueci minha senha' na tela de login."
TEXTO_SENHA = "como recupero minha senha clique em esqueci minha senha na tela de login"

# Alfabeto das entradas hostis: acentos, maiúsculas, pontuação, espaços de vários tipos, marca combinante,
# ligadura, emoji, dígitos e letras de outras escritas.
_ALFABETO_HOSTIL = "abcxyzÁÉÍÓÚÂÊÔÃÕÇáéíóúâêôãõçİß?!.,;:-'\"()[]{}/\\@#%&*_ \t\n\u00a0\u2028\u0301ﬁ😀0123456789ΩЖ"


def _texto_hostil(rng: random.Random) -> str:
    return "".join(rng.choice(_ALFABETO_HOSTIL) for _ in range(rng.randint(0, 40)))


def _item_com_categoria(id_: int, pergunta: str, resposta: str, categoria: str) -> FaqItem:
    return FaqItem(
        id=id_,
        categoria_id=1,
        categoria=Categoria(nome=categoria),
        pergunta=pergunta,
        resposta=resposta,
        ativo=True,
        embedding=None,
    )


class TestNormalizeText:
    def test_remove_acentos_e_pontuacao(self) -> None:
        assert normalize_text("Como cancelo minha conta?") == "como cancelo minha conta"
        assert normalize_text("É possível?") == "e possivel"


class TestTextoDoItem:
    def test_junta_pergunta_e_resposta_normalizadas(self) -> None:
        assert similarity_service.texto_do_item(PRAZO, RESPOSTA_PRAZO) == TEXTO_PRAZO

    def test_entradas_hostis_com_semente_fixa(self) -> None:
        # Oráculo: pergunta e resposta normalizadas em separado, unidas por um espaço quando as duas existem.
        rng = random.Random(20261205)
        for _ in range(500):
            pergunta, resposta = _texto_hostil(rng), _texto_hostil(rng)
            partes = [parte for parte in (normalize_text(pergunta), normalize_text(resposta)) if parte]

            assert similarity_service.texto_do_item(pergunta, resposta) == " ".join(partes), (pergunta, resposta)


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
        assert generator.chamadas_iter == [["como cancelo minha conta resposta"]]
        faq_repository.save_embedding_batch.assert_awaited_once_with(
            [VetorDoItem(1, "Como cancelo minha conta?", "Resposta.", [1.0, 0.0])]
        )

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
    async def test_grava_o_texto_lido_mesmo_se_o_item_mudar_durante_a_geracao(self) -> None:
        # A guarda da gravação (`save_embedding_batch`) compara com a pergunta e a resposta que geraram o vetor:
        # elas são capturadas na leitura, junto com o texto enviado ao gerador, nunca relidas do item depois.
        rng = random.Random(20261207)
        itens = [_make_real_item(i, _texto_hostil(rng), _texto_hostil(rng)) for i in range(1, 151)]
        lidos = [(item.id, item.pergunta, item.resposta) for item in itens]
        gerador = _GeradorQueEditaOsItens(itens)
        faq_repository = AsyncMock()

        await _embedding_service(cast(Any, gerador)).ensure_embeddings(itens, faq_repository)

        gravados = [v for chamada in faq_repository.save_embedding_batch.await_args_list for v in chamada.args[0]]
        assert len(faq_repository.save_embedding_batch.await_args_list) == 2, "dois lotes: 100 e 50"
        assert [(v.faq_item_id, v.pergunta, v.resposta) for v in gravados] == lidos
        assert all(item.pergunta.endswith(" editada") for item in itens), "o item mudou durante a geração"

    @pytest.mark.asyncio
    async def test_ensure_embeddings_50_pendentes_um_lote(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        itens = [_make_real_item(i, f"Pergunta número {i}?") for i in range(1, 51)]
        faq_repository = AsyncMock()

        await service.ensure_embeddings(itens, faq_repository)

        assert len(generator.chamadas_iter) == 1
        assert generator.chamadas_iter[0] == [f"pergunta numero {i} resposta" for i in range(1, 51)]
        faq_repository.save_embedding_batch.assert_awaited_once()
        pares = faq_repository.save_embedding_batch.await_args.args[0]
        assert [p[0] for p in pares] == list(range(1, 51))

    @pytest.mark.asyncio
    async def test_ensure_embeddings_com_parafrases_300_textos_tres_lotes(self) -> None:
        # 50 itens e 250 paráfrases sem vetor: 300 textos em lotes de 100 (PRD §6 F01).
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        itens = [_make_real_item(i, f"Pergunta número {i}?") for i in range(1, 51)]
        parafrases = [_parafrase(p, (p - 1) // 5 + 1, f"Paráfrase {p}!") for p in range(1, 251)]
        faq_repository = _repositorio_com_parafrases(parafrases)

        await service.ensure_embeddings(itens, faq_repository, incluir_parafrases=True)

        assert [len(textos) for textos in generator.chamadas_iter] == [300]
        esperado = [f"pergunta numero {i} resposta" for i in range(1, 51)] + [f"parafrase {p}" for p in range(1, 251)]
        assert generator.chamadas_iter[0] == esperado
        faq_repository.list_parafrases_without_embedding.assert_awaited_once_with(list(range(1, 51)))
        faq_repository.save_embedding_batch.assert_awaited_once()
        assert [p[0] for p in faq_repository.save_embedding_batch.await_args.args[0]] == list(range(1, 51))
        lotes_de_parafrase = [
            [par[0] for par in chamada.args[0]]
            for chamada in faq_repository.save_parafrase_embedding_batch.await_args_list
        ]
        assert lotes_de_parafrase == [list(range(1, 51)), list(range(51, 151)), list(range(151, 251))]

    @pytest.mark.asyncio
    async def test_ensure_embeddings_sem_parafrases_por_padrao(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        faq_repository = _repositorio_com_parafrases([_parafrase(1, 1, "Paráfrase pendente")])

        await service.ensure_embeddings([_make_real_item(1, "Primeira?")], faq_repository)

        faq_repository.list_parafrases_without_embedding.assert_not_awaited()
        faq_repository.save_parafrase_embedding_batch.assert_not_awaited()
        assert generator.chamadas_iter == [["primeira resposta"]]

    @pytest.mark.asyncio
    async def test_ensure_embeddings_com_parafrases_grava_lote_antes_da_falha(self) -> None:
        generator = _make_generator([1.0, 0.0], falhar_no_lote=2)
        service = _embedding_service(generator)
        itens = [_make_real_item(i, f"Pergunta número {i}?") for i in range(1, 51)]
        parafrases = [_parafrase(p, 1, f"Paráfrase {p}") for p in range(1, 101)]
        faq_repository = _repositorio_com_parafrases(parafrases)

        with pytest.raises(APIError):
            await service.ensure_embeddings(itens, faq_repository, incluir_parafrases=True)

        assert [p[0] for p in faq_repository.save_embedding_batch.await_args.args[0]] == list(range(1, 51))
        faq_repository.save_parafrase_embedding_batch.assert_awaited_once()
        assert [p[0] for p in faq_repository.save_parafrase_embedding_batch.await_args.args[0]] == list(range(1, 51))

    @pytest.mark.asyncio
    async def test_ensure_embeddings_envia_parafrase_normalizada(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        item = _make_real_item(1, "Primeira?")
        item.embedding = [0.5, 0.5]
        faq_repository = _repositorio_com_parafrases([_parafrase(9, 1, "  Quanto tempo LEVA pra entregar?!  ")])

        await service.ensure_embeddings([item], faq_repository, incluir_parafrases=True)

        assert generator.chamadas_iter == [["quanto tempo leva pra entregar"]]
        faq_repository.save_embedding_batch.assert_not_awaited()
        faq_repository.save_parafrase_embedding_batch.assert_awaited_once_with([(9, [1.0, 0.0])])

    @pytest.mark.asyncio
    async def test_ensure_embeddings_pendentes_com_parafrases_ordenados_por_id(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        itens = [_make_real_item(2, "Segunda?"), _make_real_item(1, "Primeira?")]
        faq_repository = _repositorio_com_parafrases([_parafrase(8, 1, "Oito"), _parafrase(3, 2, "Tres")])

        await service.ensure_embeddings(itens, faq_repository, incluir_parafrases=True)

        assert generator.chamadas_iter == [["primeira resposta", "segunda resposta", "tres", "oito"]]

    @pytest.mark.asyncio
    async def test_busca_embedding_gera_as_parafrases_e_a_hibrida_nao(self) -> None:
        item = _make_faq_item(1, "Primeira?", "Resposta.", "Conta")
        repositorio_embedding = _make_faq_repository([item], nearest=(item, 0.1))
        await _embedding_service(_make_generator([1.0, 0.0])).find_best_match("Primeira", repositorio_embedding)
        repositorio_embedding.list_parafrases_without_embedding.assert_awaited_once_with([1])

        repositorio_hibrido = _make_faq_repository([item])
        hibrido = HybridSimilarityService(FuzzySimilarityService(), _embedding_service(_make_generator([1.0, 0.0])))
        await hibrido.find_best_match("Primeira", repositorio_hibrido)
        repositorio_hibrido.list_parafrases_without_embedding.assert_not_awaited()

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

        assert generator.chamadas_iter == [["primeira resposta", "segunda resposta", "terceira resposta"]]
        pares = faq_repository.save_embedding_batch.await_args.args[0]
        assert [p[0] for p in pares] == [1, 2, 3]

    @pytest.mark.asyncio
    async def test_ensure_embeddings_envia_pergunta_e_resposta(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        itens = [_make_real_item(2, PRAZO, RESPOSTA_PRAZO), _make_real_item(1, SENHA, RESPOSTA_SENHA)]

        await service.ensure_embeddings(itens, AsyncMock())

        assert generator.chamadas_iter == [[TEXTO_SENHA, TEXTO_PRAZO]]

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
    async def test_pergunta_do_visitante_vai_ao_gerador_sem_resposta(self) -> None:
        generator = _make_generator([1.0, 0.0])
        service = _embedding_service(generator)
        item = _item_com_categoria(1, PRAZO, RESPOSTA_PRAZO, "Entrega")
        faq_repository = _make_faq_repository([item], nearest=(item, 0.0))

        await service.find_best_match(PRAZO, faq_repository)

        assert generator.chamadas_iter == [[TEXTO_PRAZO]]
        assert generator.chamadas_generate == [["qual o prazo de entrega"]]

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
    async def test_falha_no_lote_de_pergunta_e_resposta_cai_no_fuzzy_com_o_limiar_do_fallback(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        generator = _make_generator(falhar_no_lote=1)
        itens = [
            _item_com_categoria(1, SENHA, RESPOSTA_SENHA, "Conta"),
            _item_com_categoria(2, "O pagamento por Pix demora quanto tempo para confirmar?", "Minutos.", "Pagamentos"),
        ]
        service = FallbackSimilarityService(_embedding_service(generator), FuzzySimilarityService(threshold=0.72))

        with caplog.at_level(logging.WARNING, logger="app.services.similarity_service"):
            acerto = await service.find_best_match("Como recupero minha cenha?", _make_faq_repository(itens))
            barrado = await service.find_best_match(
                "Quanto tempo demora pra chegar meu produto?", _make_faq_repository(itens)
            )

        assert generator.chamadas_iter[0][0] == TEXTO_SENHA
        assert acerto is not None and acerto.faq_item_id == 1
        assert acerto.score == pytest.approx(0.76)
        assert barrado is None
        assert "Falha na API OpenAI em find_best_match, usando fallback fuzzy" in caplog.text

    @pytest.mark.asyncio
    async def test_usa_primary_quando_nao_ha_erro(self) -> None:
        item = _make_faq_item(1, "Como cadastro uma conta nova?", "Acesse a página de cadastro.", "Conta")
        faq_repository = _make_faq_repository([item])
        primary = AsyncMock()
        primary.find_best_match.return_value = MatchResult(
            faq_item_id=1,
            categoria_id=1,
            resposta="Acesse a página de cadastro.",
            categoria="Conta",
            score=0.9,
            pergunta="Como cadastro uma conta nova?",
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

    @pytest.mark.asyncio
    @pytest.mark.parametrize("metodo", ["find_best_match", "vector_for"])
    async def test_resposta_fora_do_formato_cai_no_fuzzy_e_loga_o_tipo(
        self, metodo: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        primary = AsyncMock()
        getattr(primary, metodo).side_effect = RespostaForaDoFormato("corpo fora do formato")
        service = FallbackSimilarityService(primary, FuzzySimilarityService(threshold=0.72))

        with caplog.at_level(logging.WARNING, logger="app.services.similarity_service"):
            resultado = await _chamar_o_fallback(service, metodo)

        _confere_a_resposta_do_fuzzy(metodo, resultado)
        assert [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING] == [
            f"Falha na API OpenAI em {metodo}, usando fallback fuzzy: RespostaForaDoFormato"
        ]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("metodo", ["find_best_match", "vector_for"])
    @pytest.mark.parametrize("falha", ["chave-invalida", "fora-do-formato"])
    @pytest.mark.parametrize(
        "erro_do_destino",
        [RuntimeError("destino fora do ar"), OSError(28, "sem espaço no disco"), ValueError("arquivo fechado")],
        ids=["runtime", "oserror", "valueerror"],
    )
    async def test_falha_do_destino_do_log_ainda_responde_pelo_fuzzy(
        self, metodo: str, falha: str, erro_do_destino: Exception, capsys: pytest.CaptureFixture[str]
    ) -> None:
        primary = AsyncMock()
        if falha == "chave-invalida":
            getattr(primary, metodo).side_effect = _erro_de_chave_invalida()
            motivo = "AuthenticationError (HTTP 401)"
        else:
            getattr(primary, metodo).side_effect = RespostaForaDoFormato("corpo fora do formato")
            motivo = "RespostaForaDoFormato"
        service = FallbackSimilarityService(primary, FuzzySimilarityService(threshold=0.72))
        logger = logging.getLogger("app.services.similarity_service")
        handler = _HandlerQueFalha(erro_do_destino)
        logger.addHandler(handler)
        try:
            resultado = await _chamar_o_fallback(service, metodo)
        finally:
            logger.removeHandler(handler)

        _confere_a_resposta_do_fuzzy(metodo, resultado)
        saida = capsys.readouterr().err
        assert f"Falha na API OpenAI em {metodo}, usando fallback fuzzy: {motivo} (o destino do log falhou)" in saida
        assert "WXYZ" not in saida

    @pytest.mark.asyncio
    @pytest.mark.parametrize("metodo", ["find_best_match", "vector_for"])
    @pytest.mark.parametrize("falha", ["chave-invalida", "fora-do-formato"])
    @pytest.mark.parametrize("destino", ["stream-oserror", "stream-valueerror", "stream-brokenpipe", "formatador"])
    async def test_destino_que_engole_a_falha_nao_leva_a_mensagem_da_api_ao_stderr(
        self, metodo: str, falha: str, destino: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Os handlers da biblioteca não deixam a falha de escrita escapar do `emit`: chamam `Handler.handleError`,
        # que imprime no stderr a stack dessa falha com o contexto dela. O segredo sintético está na mensagem da
        # exceção da API ou na causa da `RespostaForaDoFormato` (Regra 22).
        primary = AsyncMock()
        getattr(primary, metodo).side_effect = _falha_com_segredo(falha)
        service = FallbackSimilarityService(primary, FuzzySimilarityService(threshold=0.72))
        logger = logging.getLogger("app.services.similarity_service")
        handler = _destino_que_engole_a_falha(destino)
        logger.addHandler(handler)
        try:
            resultado = await _chamar_o_fallback(service, metodo)
        finally:
            logger.removeHandler(handler)

        _confere_a_resposta_do_fuzzy(metodo, resultado)
        saida = capsys.readouterr().err
        assert "--- Logging error ---" in saida
        assert _MOTIVO_DA_FALHA[falha] in saida
        assert "WXYZ" not in saida


class _HandlerQueFalha(logging.Handler):
    """Destino do log que falha ao escrever, com o erro programado."""

    def __init__(self, erro: Exception) -> None:
        super().__init__()
        self.erro = erro

    def emit(self, record: logging.LogRecord) -> None:
        raise self.erro


class _StreamQueFalha(io.StringIO):
    """Stream que falha a cada escrita, com o erro programado."""

    def __init__(self, erro: Exception) -> None:
        super().__init__()
        self.erro = erro

    def write(self, s: str) -> int:
        raise self.erro


class _FormatadorQueFalha(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        raise ValueError("formatador quebrado")


def _destino_que_engole_a_falha(destino: str) -> logging.Handler:
    """Um `StreamHandler` cuja escrita ou formatação falha: a falha vai para `handleError`, que não levanta."""
    if destino == "formatador":
        handler = logging.StreamHandler(io.StringIO())
        handler.setFormatter(_FormatadorQueFalha())
        return handler
    erros: dict[str, Exception] = {
        "stream-oserror": OSError(28, "sem espaço no disco"),
        "stream-valueerror": ValueError("I/O operation on closed file"),
        "stream-brokenpipe": BrokenPipeError(32, "pipe quebrado"),
    }
    return logging.StreamHandler(_StreamQueFalha(erros[destino]))


_MOTIVO_DA_FALHA = {"chave-invalida": "AuthenticationError (HTTP 401)", "fora-do-formato": "RespostaForaDoFormato"}


def _falha_com_segredo(falha: str) -> Exception:
    if falha == "chave-invalida":
        return _erro_de_chave_invalida()
    erro = RespostaForaDoFormato("a leitura da resposta falhou com ValueError")
    erro.__cause__ = ValueError("corpo da resposta: sk-test-********WXYZ")
    return erro


@pytest.mark.parametrize(
    "erro_do_destino",
    [RuntimeError("destino fora do ar"), OSError(28, "sem espaço no disco"), ValueError("arquivo fechado")],
    ids=["runtime", "oserror", "valueerror"],
)
def test_registrar_aviso_chamado_num_except_nao_leva_a_excecao_tratada_ao_stderr(
    erro_do_destino: Exception, capsys: pytest.CaptureFixture[str]
) -> None:
    # Contrato do ajudante: a stack da falha do destino vai ao último recurso sem nenhuma exceção anterior no
    # contexto, mesmo se quem chama ainda estiver tratando a falha da API (Regra 22).
    logger = logging.getLogger("tests.registrar_aviso")
    handler = _HandlerQueFalha(erro_do_destino)
    logger.addHandler(handler)
    try:
        try:
            raise _erro_de_chave_invalida()
        except AuthenticationError:
            similarity_service._registrar_aviso(logger, "Aviso de teste: %s", "AuthenticationError (HTTP 401)")
    finally:
        logger.removeHandler(handler)

    saida = capsys.readouterr().err
    assert "Aviso de teste: AuthenticationError (HTTP 401) (o destino do log falhou)" in saida
    assert "WXYZ" not in saida


PERGUNTA_COM_ERRO_DE_DIGITACAO = "Como recupero minha cenha?"


async def _chamar_o_fallback(service: FallbackSimilarityService, metodo: str) -> object:
    if metodo == "vector_for":
        return await service.vector_for(PERGUNTA_COM_ERRO_DE_DIGITACAO)
    item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta")
    return await service.find_best_match(PERGUNTA_COM_ERRO_DE_DIGITACAO, _make_faq_repository([item]))


def _confere_a_resposta_do_fuzzy(metodo: str, resultado: object) -> None:
    if metodo == "vector_for":
        assert resultado == normalize_text(PERGUNTA_COM_ERRO_DE_DIGITACAO)
        return
    assert isinstance(resultado, MatchResult)
    assert resultado.faq_item_id == 1
    assert resultado.score == pytest.approx(0.76)


LIMIAR_DA_BUSCA = 0.55
LIMIAR_DA_RESPOSTA_DIRETA = 0.70
BORDAS = [0.55, 0.5499999, 0.6999999, 0.70, 0.7000001]


class _PrimarioComScore:
    """Busca falsa que se comporta como a primária: `None` abaixo de 0,55, senão o item com o score dado."""

    def __init__(self, score: float) -> None:
        self.score = score

    async def vector_for(self, texto: str) -> list[float]:
        return [1.0, 0.0]

    async def find_best_match(self, pergunta: str, faq_repository: Any) -> MatchResult | None:
        if self.score < LIMIAR_DA_BUSCA:
            return None
        return MatchResult(
            faq_item_id=7,
            categoria_id=3,
            resposta=RESPOSTA_PRAZO,
            categoria="Entrega",
            score=self.score,
            pergunta=PRAZO,
        )


class _VerificadorFalso:
    def __init__(self, confirma: bool) -> None:
        self.confirma = confirma
        self.chamadas: list[tuple[str, str, str]] = []

    async def verify(self, pergunta: str, item_pergunta: str, item_resposta: str) -> bool:
        self.chamadas.append((pergunta, item_pergunta, item_resposta))
        return self.confirma


def _confirmando(score: float, confirma: bool) -> tuple[ConfirmingSimilarityService, _VerificadorFalso]:
    verificador = _VerificadorFalso(confirma)
    servico = ConfirmingSimilarityService(
        cast(Any, _PrimarioComScore(score)), verificador, direct_answer_threshold=LIMIAR_DA_RESPOSTA_DIRETA
    )
    return servico, verificador


class TestConfirming:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("confirma", [True, False], ids=["sim", "nao"])
    async def test_classe_de_scores_com_semente_fixa(self, confirma: bool) -> None:
        rng = random.Random(20261205)
        scores = [rng.random() for _ in range(1000)] + BORDAS
        na_faixa = 0
        for score in scores:
            servico, verificador = _confirmando(score, confirma)

            resultado = await servico.find_best_match("Quanto tempo leva pra entregar?", AsyncMock())

            # Oráculo do PRD §6 F01: o modelo só é consultado na faixa de 0,55 (inclusive) a 0,70 (exclusive).
            faixa = 0.55 <= score < 0.70
            na_faixa += faixa
            assert len(verificador.chamadas) == (1 if faixa else 0), score
            if score < 0.55:
                assert resultado is None, score
            elif score >= 0.70:
                assert resultado is not None and resultado.score == score, score
            else:
                assert (resultado is not None) is confirma, score
        assert na_faixa >= 100, "a amostra precisa cobrir a faixa intermediária"

    @pytest.mark.asyncio
    async def test_sim_devolve_item_nao_devolve_none(self) -> None:
        com_sim, _ = _confirmando(0.62, confirma=True)
        com_nao, _ = _confirmando(0.62, confirma=False)

        resultado = await com_sim.find_best_match("Quanto tempo leva pra entregar?", AsyncMock())

        assert resultado is not None and resultado.faq_item_id == 7
        assert await com_nao.find_best_match("Quanto tempo leva pra entregar?", AsyncMock()) is None

    @pytest.mark.asyncio
    async def test_argumentos_do_verificador(self) -> None:
        servico, verificador = _confirmando(0.62, confirma=True)

        await servico.find_best_match("  Quanto tempo LEVA pra entregar?! ", AsyncMock())

        assert verificador.chamadas == [("  Quanto tempo LEVA pra entregar?! ", PRAZO, RESPOSTA_PRAZO)]

    @pytest.mark.asyncio
    async def test_vector_for_e_do_primario(self) -> None:
        servico, _ = _confirmando(0.62, confirma=True)

        assert await servico.vector_for("qualquer") == [1.0, 0.0]

    @pytest.mark.asyncio
    async def test_falha_dos_embeddings_cai_no_fuzzy_sem_confirmacao(self) -> None:
        itens = [_make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta")]
        primario = AsyncMock()
        primario.find_best_match.side_effect = _make_api_error()
        verificador = _VerificadorFalso(confirma=False)
        servico = FallbackSimilarityService(
            ConfirmingSimilarityService(primario, verificador, direct_answer_threshold=LIMIAR_DA_RESPOSTA_DIRETA),
            FuzzySimilarityService(threshold=0.72),
        )

        resultado = await servico.find_best_match("Como recupero minha cenha?", _make_faq_repository(itens))

        assert resultado is not None and resultado.faq_item_id == 1
        assert verificador.chamadas == []


class TestMatchResultTrazAPerguntaDoItem:
    @pytest.mark.asyncio
    async def test_fuzzy(self) -> None:
        itens = [_make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta")]

        resultado = await FuzzySimilarityService(threshold=0.5).find_best_match(SENHA, _make_faq_repository(itens))

        assert resultado is not None and resultado.pergunta == SENHA

    @pytest.mark.asyncio
    async def test_embedding(self) -> None:
        item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta", embedding=[1.0, 0.0])
        repositorio = _make_faq_repository([item], nearest=(item, 0.1))

        resultado = await _embedding_service(_make_generator([1.0, 0.0])).find_best_match("senha", repositorio)

        assert resultado is not None and resultado.pergunta == SENHA

    @pytest.mark.asyncio
    async def test_hibrida(self) -> None:
        item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta", embedding=[1.0, 0.0])
        hibrido = HybridSimilarityService(FuzzySimilarityService(), _embedding_service(_make_generator([1.0, 0.0])))

        resultado = await hibrido.find_best_match(SENHA, _make_faq_repository([item]))

        assert resultado is not None and resultado.pergunta == SENHA


# --- ranking (spec da F01, D30): só a avaliação o usa; o chat continua no find_best_match ---


def _falha_da_api(falha: str) -> tuple[Exception, str]:
    """A falha da OpenAI e o motivo que o aviso do log deve trazer (só o tipo e o status)."""
    if falha == "limite-de-gasto":
        resposta = httpx.Response(429, request=httpx.Request("POST", "http://openai.invalid/v1/embeddings"))
        return RateLimitError("limite de gasto: sk-test-********WXYZ", response=resposta, body=None), (
            "RateLimitError (HTTP 429)"
        )
    if falha == "api-error":
        return APIError("falha na API: sk-test-********WXYZ", request=MagicMock(), body=None), "APIError"
    return _falha_com_segredo(falha), _MOTIVO_DA_FALHA[falha]


FALHAS_DA_API = ["chave-invalida", "fora-do-formato", "api-error", "limite-de-gasto"]


def _posicoes(candidatos: Sequence[Any]) -> list[tuple[int, float]]:
    return [(candidato.faq_item_id, candidato.score) for candidato in candidatos]


class _GeradorPorTexto:
    """Dublê do gerador: o vetor de cada texto sai de uma semente estável (crc32), igual em qualquer processo."""

    DIMENSAO = 32

    async def iter_batches(self, textos: Sequence[str]) -> AsyncIterator[EmbeddingBatch]:
        yield await self.generate(textos)

    async def generate(self, textos: Sequence[str]) -> EmbeddingBatch:
        return EmbeddingBatch("m", tuple(textos), tuple(self._vetor(texto) for texto in textos))

    def _vetor(self, texto: str) -> list[float]:
        rng = random.Random(zlib.crc32(texto.encode("utf-8")))
        return [rng.uniform(-1.0, 1.0) for _ in range(self.DIMENSAO)]


class _RepositorioVetorial:
    """Repositório de memória que se comporta como o do Postgres: cosseno por item, ordem por distância e id."""

    def __init__(self, itens: list[FaqItem]) -> None:
        self.itens = itens

    async def list_all(self, only_active: bool = True) -> list[FaqItem]:
        return self.itens

    async def list_parafrases_without_embedding(self, faq_item_ids: Sequence[int]) -> list[FaqParafrase]:
        return []

    async def save_embedding_batch(self, pares: Sequence[tuple[int, list[float]]]) -> None:
        return None

    @staticmethod
    def _distancia(a: Sequence[float], b: Sequence[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        return 1.0 - dot / ((sum(x * x for x in a) ** 0.5) * (sum(y * y for y in b) ** 0.5))

    def _ordenados(self, vetor: list[float], ids: list[int]) -> list[tuple[int, float]]:
        pares = [
            (item.id, self._distancia(vetor, list(item.embedding)))
            for item in self.itens
            if item.id in ids and item.embedding is not None
        ]
        return sorted(pares, key=lambda par: (par[1], par[0]))

    async def find_nearest_by_embedding(self, vetor: list[float], ids: list[int]) -> tuple[FaqItem, float] | None:
        ordenados = self._ordenados(vetor, ids)
        if not ordenados:
            return None
        item_id, distancia = ordenados[0]
        return next(item for item in self.itens if item.id == item_id), distancia

    async def rank_by_embedding(self, vetor: list[float], ids: list[int], limit: int) -> list[tuple[int, float]]:
        return self._ordenados(vetor, ids)[:limit]


class TestRanking:
    @pytest.mark.asyncio
    async def test_fuzzy_ordena_por_score_e_desempata_por_id(self) -> None:
        # Os ids 5 e 2 têm a mesma pergunta (mesmo score); o 9 fica abaixo de qualquer limiar e entra mesmo assim.
        itens = [
            _make_faq_item(5, SENHA, "r", "Conta"),
            _make_faq_item(2, SENHA, "r", "Conta"),
            _make_faq_item(9, PRAZO, "r", "Entrega"),
            _make_faq_item(1, "Como recupero minha senha agora?", "r", "Conta"),
        ]
        pergunta = "Como recupero minha cenha?"
        esperado = {
            item.id: fuzz.token_sort_ratio(normalize_text(pergunta), normalize_text(item.pergunta)) / 100.0
            for item in itens
        }

        candidatos = await FuzzySimilarityService().ranking(pergunta, _make_faq_repository(itens), 5)

        ordem = sorted(esperado, key=lambda item_id: (-esperado[item_id], item_id))
        assert [c.faq_item_id for c in candidatos] == ordem
        assert [c.score for c in candidatos] == pytest.approx([esperado[item_id] for item_id in ordem])
        assert ordem == [2, 5, 1, 9]
        assert esperado[9] < 0.55 and 9 in ordem, "sem limiar: o item abaixo dele também entra"

    @pytest.mark.asyncio
    async def test_k_limita_e_k_maior_que_os_itens_devolve_todos(self) -> None:
        itens = [_make_faq_item(i, f"pergunta numero {i}", "r", "Conta") for i in (1, 2, 3)]
        servico = FuzzySimilarityService()

        assert len(await servico.ranking("pergunta numero 1", _make_faq_repository(itens), 5)) == 3
        assert len(await servico.ranking("pergunta numero 1", _make_faq_repository(itens), 2)) == 2

    @pytest.mark.asyncio
    @pytest.mark.parametrize("backend", ["fuzzy", "embedding", "hybrid"])
    @pytest.mark.parametrize("caso", ["so-pontuacao", "sem-itens-ativos"])
    async def test_vazio_sem_pergunta_ou_sem_itens(self, backend: str, caso: str) -> None:
        gerador = _make_generator()
        embedding = _embedding_service(gerador)
        servico: Any = {
            "fuzzy": FuzzySimilarityService(),
            "embedding": embedding,
            "hybrid": HybridSimilarityService(FuzzySimilarityService(), embedding),
        }[backend]
        itens = [] if caso == "sem-itens-ativos" else [_make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta")]
        pergunta = "Como recupero minha senha?" if caso == "sem-itens-ativos" else "?!... --"

        assert await servico.ranking(pergunta, _make_faq_repository(itens), 5) == []
        assert gerador.chamadas == []

    @pytest.mark.asyncio
    async def test_embedding_gera_pendentes_e_usa_rank_by_embedding(self) -> None:
        itens = [_make_real_item(2, PRAZO, RESPOSTA_PRAZO), _make_real_item(1, SENHA, RESPOSTA_SENHA)]
        repositorio = _repositorio_com_parafrases([_parafrase(10, 1, "Esqueci minha senha")])
        repositorio.list_all.return_value = itens
        repositorio.rank_by_embedding.return_value = [(2, 0.1), (1, 0.3)]
        gerador = _make_generator()

        candidatos = await _embedding_service(gerador).ranking("Esqueci minha senha, e agora?", repositorio, 5)

        # Itens por id, depois as paráfrases; a pergunta do visitante vai sozinha, normalizada.
        assert gerador.chamadas_iter == [[TEXTO_SENHA, TEXTO_PRAZO, "esqueci minha senha"]]
        assert gerador.chamadas_generate == [["esqueci minha senha e agora"]]
        repositorio.list_parafrases_without_embedding.assert_awaited_once_with([2, 1])
        repositorio.rank_by_embedding.assert_awaited_once_with([1.0, 0.0], [2, 1], 5)
        assert _posicoes(candidatos) == [(2, pytest.approx(0.9)), (1, pytest.approx(0.7))]

    @pytest.mark.asyncio
    async def test_hybrid_usa_alpha_sem_parafrases(self) -> None:
        vetores = {1: [1.0, 0.0], 2: [0.6, 0.8], 3: [0.0, 1.0]}
        perguntas = {1: SENHA, 2: "Como recupero minha conta?", 3: PRAZO}
        itens = [_make_faq_item(i, perguntas[i], "r", "Conta", embedding=vetores[i]) for i in (1, 2, 3)]
        repositorio = _make_faq_repository(itens)
        pergunta = "Como recupero minha cenha?"
        # Oráculo a partir do dado bruto: cosseno do vetor da pergunta, [1, 0], com o de cada item.
        esperado = {
            i: 0.6 * vetores[i][0]
            + 0.4 * fuzz.token_sort_ratio(normalize_text(pergunta), normalize_text(perguntas[i])) / 100.0
            for i in (1, 2, 3)
        }
        servico = HybridSimilarityService(FuzzySimilarityService(), _embedding_service(_make_generator([1.0, 0.0])))

        candidatos = await servico.ranking(pergunta, repositorio, 5)

        ordem = sorted(esperado, key=lambda item_id: (-esperado[item_id], item_id))
        assert [c.faq_item_id for c in candidatos] == ordem
        assert [c.score for c in candidatos] == pytest.approx([esperado[i] for i in ordem])
        repositorio.list_parafrases_without_embedding.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_confirmacao_repassa_sem_chamar_o_verificador(self) -> None:
        candidatos = [SimpleNamespace(faq_item_id=7, score=0.75), SimpleNamespace(faq_item_id=3, score=0.62)]
        candidatos.append(SimpleNamespace(faq_item_id=9, score=0.50))
        primario = AsyncMock()
        primario.ranking.return_value = candidatos
        verificador = _VerificadorFalso(True)
        servico = ConfirmingSimilarityService(primario, verificador, direct_answer_threshold=0.70)
        repositorio = AsyncMock()

        resultado = await servico.ranking("Quanto tempo leva pra entregar?", repositorio, 5)

        assert resultado == candidatos
        primario.ranking.assert_awaited_once_with("Quanto tempo leva pra entregar?", repositorio, 5)
        assert verificador.chamadas == []
        primario.find_best_match.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("falha", FALHAS_DA_API)
    async def test_falhas_da_api_dao_ranking_do_fuzzy(self, falha: str, caplog: pytest.LogCaptureFixture) -> None:
        erro, motivo = _falha_da_api(falha)
        primario = AsyncMock()
        primario.ranking.side_effect = erro
        servico = FallbackSimilarityService(primario, FuzzySimilarityService(threshold=0.72))
        item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta")

        with caplog.at_level(logging.WARNING, logger="app.services.similarity_service"):
            candidatos = await servico.ranking(PERGUNTA_COM_ERRO_DE_DIGITACAO, _make_faq_repository([item]), 5)

        assert _posicoes(candidatos) == [(1, pytest.approx(0.76))]
        assert [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING] == [
            f"Falha na API OpenAI em ranking, usando fallback fuzzy: {motivo}"
        ]
        assert "WXYZ" not in caplog.text

    @pytest.mark.asyncio
    async def test_sem_falha_o_fallback_devolve_o_ranking_do_primario(self) -> None:
        candidatos = [SimpleNamespace(faq_item_id=4, score=0.8)]
        primario = AsyncMock()
        primario.ranking.return_value = candidatos
        servico = FallbackSimilarityService(primario, FuzzySimilarityService(threshold=0.72))

        assert await servico.ranking("qualquer", AsyncMock(), 5) == candidatos

    @pytest.mark.asyncio
    @pytest.mark.parametrize("falha", ["chave-invalida", "fora-do-formato"])
    @pytest.mark.parametrize(
        "destino",
        ["handler-runtime", "handler-oserror", "stream-oserror", "stream-brokenpipe", "formatador"],
    )
    async def test_aviso_do_ranking_sobrevive_a_falha_do_destino_do_log(
        self, falha: str, destino: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        erro, motivo = _falha_da_api(falha)
        primario = AsyncMock()
        primario.ranking.side_effect = erro
        servico = FallbackSimilarityService(primario, FuzzySimilarityService(threshold=0.72))
        handler: logging.Handler
        if destino.startswith("handler-"):
            handler = _HandlerQueFalha(RuntimeError("destino fora do ar") if "runtime" in destino else OSError(28, "x"))
        else:
            handler = _destino_que_engole_a_falha(destino)
        logger = logging.getLogger("app.services.similarity_service")
        logger.addHandler(handler)
        try:
            item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta")
            candidatos = await servico.ranking(PERGUNTA_COM_ERRO_DE_DIGITACAO, _make_faq_repository([item]), 5)
        finally:
            logger.removeHandler(handler)

        saida = capsys.readouterr().err
        assert _posicoes(candidatos) == [(1, pytest.approx(0.76))]
        assert "Falha na API OpenAI em ranking, usando fallback fuzzy" in saida
        assert motivo in saida
        assert "WXYZ" not in saida

    @pytest.mark.asyncio
    @pytest.mark.parametrize("backend", ["fuzzy", "embedding"])
    async def test_ranking_nao_muda_a_resposta_com_semente_fixa(self, backend: str) -> None:
        rng = random.Random(20261207)
        perguntas_dos_itens = [f"{rng.choice(_RAIZES)} {rng.choice(_ASSUNTOS)} {n}" for n in range(50)]
        itens = [
            _item_com_categoria(n + 1, pergunta, f"Resposta {n + 1}.", "Conta")
            for n, pergunta in enumerate(perguntas_dos_itens)
        ]
        servico: Any
        if backend == "fuzzy":
            servico = FuzzySimilarityService()
            repositorio: Any = _make_faq_repository(itens)
        else:
            servico = _embedding_service(cast(Any, _GeradorPorTexto()))
            repositorio = _RepositorioVetorial(itens)
        # 100 perguntas hostis e 100 que repetem um item: com o fuzzy, variações dele (de quase iguais a bem
        # diferentes); com o embedding, o texto exato do item (cosseno 1) ou uma variação (vetor sem relação).
        entradas = [_texto_hostil(rng) for _ in range(100)]
        for _ in range(100):
            item = rng.choice(itens)
            if backend == "embedding" and rng.random() < 0.5:
                entradas.append(texto_do_item(item.pergunta, item.resposta))
            else:
                entradas.append(_variacao(rng, item.pergunta))

        acima = abaixo = 0
        for entrada in entradas:
            candidatos = await servico.ranking(entrada, repositorio, 5)
            resposta = await servico.find_best_match(entrada, repositorio)

            assert len(candidatos) <= 5
            assert [c.score for c in candidatos] == sorted((c.score for c in candidatos), reverse=True), entrada
            if candidatos and candidatos[0].score >= 0.55:
                acima += 1
                assert resposta is not None, entrada
                assert resposta.faq_item_id == candidatos[0].faq_item_id, entrada
                assert resposta.score == pytest.approx(candidatos[0].score), entrada
            else:
                abaixo += 1
                assert resposta is None, entrada
        assert acima >= 20 and abaixo >= 20, "a amostra precisa cobrir os dois lados do limiar"


_RAIZES = ["como", "onde", "quando", "posso", "preciso", "quero"]
_ASSUNTOS = ["alterar senha", "cancelar pedido", "trocar endereco", "baixar fatura", "ativar conta", "pedir reembolso"]


def _variacao(rng: random.Random, texto: str) -> str:
    """O texto com de 0 a 6 caracteres trocados: de quase igual a bem diferente."""
    letras = list(texto)
    for _ in range(rng.randint(0, 6)):
        letras[rng.randrange(len(letras))] = rng.choice("abcdefghij")
    return "".join(letras)


class TestLimiarNaBorda:
    """Regra 1: abaixo de `SIMILARITY_THRESHOLD`, "não encontrei"; com o score exatamente no limiar, responde."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("backend", ["fuzzy", "embedding", "hybrid"])
    async def test_score_no_limiar_responde_e_logo_abaixo_nao(
        self, backend: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pergunta = "Como recupero minha cenha?"
        fuzzy_bruto = fuzz.token_sort_ratio(normalize_text(pergunta), normalize_text(SENHA)) / 100.0
        if backend == "fuzzy":
            item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta")
            score = fuzzy_bruto
            repositorio = _make_faq_repository([item])
        elif backend == "embedding":
            # 7/16 e 9/16 são exatos em ponto flutuante: o score 1 - distância cai exatamente em 0,5625.
            item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta", embedding=[1.0, 0.0])
            score = 0.5625
            repositorio = _make_faq_repository([item], nearest=(item, 0.4375))
        else:
            # Cosseno 1 (o vetor do item é igual ao da pergunta) e a fórmula do híbrido com ALPHA = 0,6.
            item = _make_faq_item(1, SENHA, RESPOSTA_SENHA, "Conta", embedding=[1.0, 0.0])
            score = 0.6 * 1.0 + (1 - 0.6) * fuzzy_bruto
            repositorio = _make_faq_repository([item])

        def servico(limiar: float) -> Any:
            monkeypatch.setattr(
                similarity_service, "get_settings", lambda: SimpleNamespace(similarity_threshold=limiar)
            )
            embedding = _embedding_service(_make_generator([1.0, 0.0]))
            return {
                "fuzzy": FuzzySimilarityService(),
                "embedding": embedding,
                "hybrid": HybridSimilarityService(FuzzySimilarityService(), embedding),
            }[backend]

        no_limiar = await servico(score).find_best_match(pergunta, repositorio)
        logo_abaixo = await servico(math.nextafter(score, 2.0)).find_best_match(pergunta, repositorio)

        assert no_limiar is not None and no_limiar.faq_item_id == 1
        assert no_limiar.score == score
        assert logo_abaixo is None
