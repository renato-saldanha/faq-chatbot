"""Fonte única de hora das regras de F03 (spec da F03, Seção 3, "Fonte da hora").

Sessão, ciclo, bloqueio e janela por minuto leem a hora daqui e a gravam por parâmetro, para o teste avançar 7 dias
sem esperar. Em produção a hora é o relógio UTC do sistema; nenhuma variável de ambiente, cabeçalho ou endpoint a
desloca. O relógio controlável só entra por substituição em processo (`app.dependency_overrides[get_clock]`).
"""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


def _exigir_fuso(instante: datetime) -> datetime:
    if instante.tzinfo is None or instante.utcoffset() is None:
        raise ValueError("o relógio só aceita datas com fuso")
    return instante.astimezone(UTC)


class ControllableClock:
    """Relógio dos testes: começa onde o teste manda e só anda por `advance` ou `set`."""

    def __init__(self, start: datetime) -> None:
        self._agora = _exigir_fuso(start)

    def now(self) -> datetime:
        return self._agora

    def advance(self, delta: timedelta) -> None:
        self._agora += delta

    def set(self, instante: datetime) -> None:
        self._agora = _exigir_fuso(instante)


@lru_cache
def get_clock() -> Clock:
    return SystemClock()
