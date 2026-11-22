"""Budgets und Hochrechnung."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from gradweight_finops import (
    AlertLevel,
    Budget,
    BudgetExceededError,
    BudgetRegistry,
    Money,
    OutlookStatus,
)
from gradweight_finops.forecast import forecast_period


def chf(x: str) -> Money:
    return Money(Decimal(x), "CHF")


def test_budget_levels() -> None:
    b = Budget("ki", chf("100"))
    assert b.record(chf("60")).level is AlertLevel.OK
    assert b.record(chf("25")).level is AlertLevel.WARNING
    alert = b.record(chf("25"))
    assert alert.level is AlertLevel.EXCEEDED
    assert alert.ratio == Decimal("1.1")
    assert alert.remaining == chf("-10")
    assert "Sperrschwelle" in alert.message
    assert len(b.history) == 3
    assert AlertLevel.WARNING < AlertLevel.EXCEEDED


def test_zero_budget_with_spend_is_exceeded() -> None:
    b = Budget("null", chf("0"))
    assert b.status().level is AlertLevel.OK
    alert = b.record(chf("0.01"))
    assert alert.level is AlertLevel.EXCEEDED and alert.ratio is None
    assert "Limit 0" in alert.message


def test_check_and_enforce_do_not_book() -> None:
    b = Budget("ki", chf("10"))
    b.record(chf("9"))
    assert b.check(chf("2")).level is AlertLevel.EXCEEDED
    assert b.spent == chf("9")
    with pytest.raises(BudgetExceededError):
        b.enforce(chf("2"))
    b.enforce(chf("0.5"))


def test_budget_validation_and_currency() -> None:
    with pytest.raises(ValueError, match="negativ"):
        Budget("x", chf("-1"))
    with pytest.raises(ValueError, match="warn_at"):
        Budget("x", chf("1"), warn_at=Decimal("1.2"), block_at=Decimal("1.0"))
    with pytest.raises(ValueError, match="Währungen"):
        Budget("x", chf("1")).record(Money(Decimal(1), "USD"))


def test_registry() -> None:
    reg = BudgetRegistry().add(Budget("a", chf("10"))).add(Budget("b", chf("10")))
    reg.get("b").record(chf("9"))
    assert [a.budget for a in reg.statuses()] == ["b", "a"]
    assert "a" in reg and len(reg) == 2
    with pytest.raises(ValueError, match="existiert"):
        reg.add(Budget("a", chf("1")))
    with pytest.raises(KeyError):
        reg.get("c")


START = date(2026, 10, 1)
END = date(2026, 10, 31)


def days(values: list[str]) -> list[tuple[date, Decimal]]:
    return [(START + timedelta(days=i), Decimal(v)) for i, v in enumerate(values)]


def test_run_rate() -> None:
    fc = forecast_period(days(["10"] * 10), START, END)
    assert fc.actual_to_date == 100
    assert fc.projected_total == Decimal(310)
    assert fc.status(Decimal(300)) is OutlookStatus.OVER
    assert fc.status(Decimal(320)) is OutlookStatus.AT_RISK
    assert fc.status(Decimal(400)) is OutlookStatus.OK
    with pytest.raises(ValueError, match="negativ"):
        fc.status(Decimal(-1))


def test_linear_trend_and_clipping() -> None:
    rising = forecast_period(days([str(i) for i in range(1, 11)]), START, END, method="linear")
    # Gerade y = 1 + t, Tage 11..31 -> Summe 11..31 = 441, plus 55 beobachtet
    assert rising.projected_total == Decimal(496)
    falling = forecast_period(
        days(["10", "8", "6", "4"]), START, date(2026, 10, 10), method="linear"
    )
    assert falling.projected_remaining == Decimal(2)  # nur Tag 5 (2), danach auf 0 begrenzt
    with pytest.raises(ValueError, match="mindestens 2"):
        forecast_period(days(["1"]), START, END, method="linear")


def test_weekday_seasonality() -> None:
    # 1.10.2026 ist ein Donnerstag; Wochenenden (Sa/So) kosten 1, Werktage 10.
    values = ["1" if (START + timedelta(days=i)).weekday() >= 5 else "10" for i in range(14)]
    fc = forecast_period(days(values), START, END, method="weekday")
    remaining = [START + timedelta(days=i) for i in range(14, 31)]
    expected = sum(Decimal(1) if d.weekday() >= 5 else Decimal(10) for d in remaining)
    assert fc.projected_remaining == expected
    with pytest.raises(ValueError, match="7"):
        forecast_period(days(["1"] * 6), START, END, method="weekday")


def test_forecast_input_validation() -> None:
    with pytest.raises(ValueError, match="vor"):
        forecast_period(days(["1"]), END, START)
    with pytest.raises(ValueError, match="Keine"):
        forecast_period([], START, END)
    with pytest.raises(ValueError, match="lückenlos"):
        forecast_period([(START, Decimal(1)), (START + timedelta(days=2), Decimal(1))], START, END)
    with pytest.raises(ValueError, match="Negative"):
        forecast_period(days(["-1"]), START, END)
    with pytest.raises(ValueError, match="Methode"):
        forecast_period(days(["1"]), START, END, method="prophet")


@given(st.lists(st.integers(min_value=0, max_value=10_000), min_size=7, max_size=31))
def test_forecast_never_below_actual(values: list[int]) -> None:
    for method in ("run_rate", "linear", "weekday"):
        fc = forecast_period(days([str(v) for v in values]), START, END, method=method)
        assert fc.projected_total >= fc.actual_to_date
        assert fc.projected_remaining >= 0
