from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.services.clock import ControllableClock, SystemClock, get_clock

T0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)


def test_relogio_do_sistema_devolve_hora_utc_com_fuso() -> None:
    antes = datetime.now(UTC)
    agora = SystemClock().now()
    depois = datetime.now(UTC)

    assert agora.tzinfo is not None
    assert agora.utcoffset() == timedelta(0)
    assert antes <= agora <= depois


def test_get_clock_em_producao_e_o_relogio_do_sistema() -> None:
    assert isinstance(get_clock(), SystemClock)


def test_relogio_controlavel_comeca_no_instante_dado_e_nao_anda_sozinho() -> None:
    relogio = ControllableClock(T0)

    assert relogio.now() == T0
    assert relogio.now() == T0


def test_advance_soma_exatamente_o_intervalo() -> None:
    relogio = ControllableClock(T0)

    relogio.advance(timedelta(days=7))
    relogio.advance(timedelta(seconds=-1))

    assert relogio.now() == datetime(2026, 12, 11, 11, 59, 59, tzinfo=UTC)


def test_set_troca_o_instante() -> None:
    relogio = ControllableClock(T0)

    relogio.set(datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC))

    assert relogio.now() == datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC)


def test_relogio_controlavel_recusa_hora_sem_fuso() -> None:
    # datas sempre com fuso (convencoes-python.md): hora ingênua em coluna timestamptz seria lida no fuso da conexão
    with pytest.raises(ValueError):
        ControllableClock(datetime(2026, 12, 4, 12, 0, 0))
    relogio = ControllableClock(T0)
    with pytest.raises(ValueError):
        relogio.set(datetime(2026, 12, 4, 12, 0, 0))


def test_relogio_controlavel_normaliza_para_utc() -> None:
    fuso = timezone(timedelta(hours=-3))
    relogio = ControllableClock(datetime(2026, 12, 4, 9, 0, 0, tzinfo=fuso))

    assert relogio.now() == T0
    assert relogio.now().utcoffset() == timedelta(0)
