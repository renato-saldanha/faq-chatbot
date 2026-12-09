from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from app.models import Categoria, FaqItem, FaqParafrase
from app.services.similarity_service import normalize_text
from scripts import seed_faq
from scripts.seed_faq import PARAFRASES_DO_SEED, SEED

PERGUNTAS_DO_SEED = [pergunta for _slug, _nome, itens in SEED for pergunta, _resposta in itens]
RESPOSTAS_DO_SEED = {pergunta: resposta for _slug, _nome, itens in SEED for pergunta, resposta in itens}
MAXIMO_DE_PALAVRAS_CURTA = 12
MINIMO_DE_PALAVRAS_LONGA = 14


class _Resultado:
    def __init__(self, linhas: list[tuple[Any, ...]]) -> None:
        self._linhas = linhas

    def first(self) -> tuple[Any, ...] | None:
        return self._linhas[0] if self._linhas else None

    def all(self) -> list[tuple[Any, ...]]:
        return list(self._linhas)


class _BancoEmMemoria:
    """Dublê da sessão: guarda o que o seed grava e responde às duas consultas dele a partir desse estado."""

    def __init__(self) -> None:
        self.categorias: list[Categoria] = []
        self.itens: list[FaqItem] = []
        self.parafrases: list[FaqParafrase] = []
        self.commits = 0
        self.consultas: list[str] = []
        self._pendentes: list[object] = []

    def add(self, objeto: object) -> None:
        self._pendentes.append(objeto)

    async def flush(self) -> None:
        for objeto in self._pendentes:
            if isinstance(objeto, Categoria):
                objeto.id = len(self.categorias) + 1
                self.categorias.append(objeto)
            elif isinstance(objeto, FaqItem):
                objeto.id = len(self.itens) + 1
                self.itens.append(objeto)
            elif isinstance(objeto, FaqParafrase):
                objeto.id = len(self.parafrases) + 1
                self.parafrases.append(objeto)
        self._pendentes.clear()

    async def commit(self) -> None:
        await self.flush()
        self.commits += 1

    async def execute(self, consulta: Any) -> _Resultado:
        sql = str(consulta.compile(dialect=postgresql.dialect()))
        self.consultas.append(sql)
        await self.flush()
        if "faq_parafrase" in sql:
            com_parafrase = {parafrase.faq_item_id for parafrase in self.parafrases}
            return _Resultado(
                [(item.id, item.pergunta, item.resposta) for item in self.itens if item.id not in com_parafrase]
            )
        return _Resultado([(item.id,) for item in self.itens[:1]])

    async def __aenter__(self) -> "_BancoEmMemoria":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


@pytest.fixture
def banco(monkeypatch: pytest.MonkeyPatch) -> _BancoEmMemoria:
    estado = _BancoEmMemoria()
    monkeypatch.setattr(seed_faq, "async_session_maker", lambda: estado)
    return estado


def _popular_com_o_seed(banco: _BancoEmMemoria) -> None:
    categoria = Categoria(id=1, nome="Conta", slug="conta")
    banco.categorias.append(categoria)
    for numero, pergunta in enumerate(PERGUNTAS_DO_SEED, start=1):
        banco.itens.append(
            FaqItem(id=numero, categoria_id=1, pergunta=pergunta, resposta=RESPOSTAS_DO_SEED[pergunta], ativo=True)
        )


def test_chaves_sao_as_50_perguntas_do_seed() -> None:
    assert list(PARAFRASES_DO_SEED) == PERGUNTAS_DO_SEED
    assert len(PARAFRASES_DO_SEED) == 50


def test_cinco_parafrases_por_item_distintas() -> None:
    assert {len(parafrases) for parafrases in PARAFRASES_DO_SEED.values()} == {5}
    normalizadas = [normalize_text(texto) for parafrases in PARAFRASES_DO_SEED.values() for texto in parafrases]
    assert len(set(normalizadas)) == 250
    perguntas_normalizadas = {normalize_text(pergunta) for pergunta in PERGUNTAS_DO_SEED}
    assert not perguntas_normalizadas & set(normalizadas)


def test_curtas_e_longas() -> None:
    curtas = [len(texto.split()) for parafrases in PARAFRASES_DO_SEED.values() for texto in parafrases[:2]]
    longas = [len(texto.split()) for parafrases in PARAFRASES_DO_SEED.values() for texto in parafrases[2:]]

    assert max(curtas) <= MAXIMO_DE_PALAVRAS_CURTA
    assert min(longas) >= MINIMO_DE_PALAVRAS_LONGA


@pytest.mark.asyncio
async def test_base_vazia_cria_itens_e_parafrases(banco: _BancoEmMemoria, capsys: pytest.CaptureFixture[str]) -> None:
    await seed_faq.seed()

    assert capsys.readouterr().out.splitlines() == [
        "Seed concluído: 50 perguntas em 6 categorias.",
        "Paráfrases do seed: 250 acrescentadas.",
    ]
    assert len(banco.itens) == 50
    assert len(banco.parafrases) == 250
    assert all(parafrase.embedding is None for parafrase in banco.parafrases)
    por_item = {item.id: item.pergunta for item in banco.itens}
    for pergunta, parafrases in PARAFRASES_DO_SEED.items():
        gravadas = [p.texto for p in banco.parafrases if por_item[p.faq_item_id] == pergunta]
        assert gravadas == list(parafrases)
    assert banco.commits >= 1


@pytest.mark.asyncio
async def test_base_populada_acrescenta_so_aos_itens_iguais_sem_parafrases(
    banco: _BancoEmMemoria, capsys: pytest.CaptureFixture[str]
) -> None:
    _popular_com_o_seed(banco)
    editado = next(item for item in banco.itens if item.pergunta == "Qual o prazo de entrega?")
    editado.resposta = "O prazo padrão é de 3 a 7 dias úteis, dependendo da sua região."
    com_parafrase = banco.itens[0]
    banco.parafrases.append(FaqParafrase(id=1, faq_item_id=com_parafrase.id, texto="Paráfrase já cadastrada"))
    alheio = FaqItem(id=51, categoria_id=1, pergunta="Pergunta fora do seed?", resposta="Resposta.", ativo=True)
    banco.itens.append(alheio)

    await seed_faq.seed()

    assert capsys.readouterr().out.splitlines() == [
        "Base de FAQ já populada, pulando seed.",
        "Paráfrases do seed: 240 acrescentadas.",
    ]
    novas = banco.parafrases[1:]
    assert len(novas) == 240
    assert {p.faq_item_id for p in novas}.isdisjoint({editado.id, com_parafrase.id, alheio.id})
    assert len(banco.itens) == 51
    assert len(banco.categorias) == 1


@pytest.mark.asyncio
async def test_segunda_execucao_acrescenta_zero(banco: _BancoEmMemoria, capsys: pytest.CaptureFixture[str]) -> None:
    await seed_faq.seed()
    capsys.readouterr()

    await seed_faq.seed()

    assert capsys.readouterr().out.splitlines() == [
        "Base de FAQ já populada, pulando seed.",
        "Paráfrases do seed: 0 acrescentadas.",
    ]
    assert len(banco.parafrases) == 250


def test_consulta_dos_itens_sem_parafrase_exclui_os_que_ja_tem() -> None:
    sql = str(seed_faq.consulta_itens_sem_parafrase().compile(dialect=postgresql.dialect()))

    assert "NOT (EXISTS" in sql
    assert "faq_parafrase.faq_item_id = faq_item.id" in sql
