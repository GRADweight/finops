"""Geldbeträge, Rundung, Verteilung und Wechselkurse."""

from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from conftest import ECB_2026_07_01
from gradweight_finops import CurrencyMismatchError, FxError, FxRates, Money
from gradweight_finops.money import allocate, check_currency, round_money, to_decimal


def test_to_decimal_variants() -> None:
    assert to_decimal(1) == Decimal(1)
    assert to_decimal("0.10") == Decimal("0.10")
    assert to_decimal(0.1) == Decimal("0.1")  # nicht 0.1000000000000000055...
    for bad in (True, None, "abc", "NaN", float("inf")):
        with pytest.raises((TypeError, ValueError)):
            to_decimal(bad)


def test_rounding_rules() -> None:
    assert round_money(Decimal("2.345")) == Decimal("2.35")  # kaufmännisch
    assert round_money(Decimal("-2.345")) == Decimal("-2.35")
    assert round_money(Decimal("2.345"), rounding=ROUND_HALF_EVEN) == Decimal("2.34")
    assert round_money(Decimal("1.024"), Decimal("0.05")) == Decimal("1.00")  # Rappenrundung
    assert round_money(Decimal("1.025"), Decimal("0.05")) == Decimal("1.05")
    with pytest.raises(ValueError, match="step"):
        round_money(Decimal(1), Decimal(0))


def test_money_arithmetic_and_mixing() -> None:
    a = Money(Decimal("1.10"), "CHF")
    b = Money(Decimal("2.20"), "CHF")
    assert (a + b).amount == Decimal("3.30")
    assert (b - a).amount == Decimal("1.10")
    assert (-a).amount == Decimal("-1.10")
    assert a < b
    assert a <= Money(Decimal("1.10"), "CHF")
    assert str(Money(Decimal("1.005"), "CHF")) == "1.01 CHF"
    assert Money(3, "CHF").amount == Decimal(3)  # type: ignore[arg-type]
    with pytest.raises(CurrencyMismatchError):
        _ = a + Money(Decimal(1), "USD")
    with pytest.raises(ValueError, match="Währungscode"):
        Money(Decimal(1), "chf")
    assert Money.total([], "CHF") == Money.zero("CHF")
    assert check_currency("EUR") == "EUR"


def test_conversion_direction_is_correct() -> None:
    # Früher: 2.50 USD wurden zu 2.72 EUR (Kurs invertiert). Richtig: 2.50 / 1.1383.
    eur = ECB_2026_07_01.convert(Money(Decimal("2.50"), "USD"), "EUR")
    assert eur.rounded().amount == Decimal("2.20")
    chf = ECB_2026_07_01.convert(Money(Decimal("100"), "USD"), "CHF")
    assert chf.rounded().amount == Decimal("81.12")  # 100 / 1.1383 * 0.9234
    assert ECB_2026_07_01.rate("EUR", "EUR") == 1
    assert ECB_2026_07_01.convert(Money(Decimal(5), "CHF"), "CHF").amount == 5


def test_fx_validation_and_errors(tmp_path: Path) -> None:
    with pytest.raises(FxError, match="JPY"):
        ECB_2026_07_01.convert(Money(Decimal(1), "JPY"), "CHF")
    assert "JPY" in str(FxError("JPY fehlt"))
    with pytest.raises(ValueError, match="> 0"):
        FxRates(base="EUR", rates={"USD": Decimal(0)}, as_of=date(2026, 1, 1), source="x")
    with pytest.raises(ValueError, match="Quelle"):
        FxRates(base="EUR", rates={}, as_of=date(2026, 1, 1), source=" ")
    with pytest.raises(ValueError, match="Kurs 1"):
        FxRates(base="EUR", rates={"EUR": Decimal(2)}, as_of=date(2026, 1, 1), source="x")
    path = tmp_path / "fx.json"
    path.write_text(
        json.dumps(
            {
                "base": "EUR",
                "as_of": "2026-07-01",
                "source": "EZB",
                "rates": {"USD": "1.1383", "CHF": "0.9234"},
            }
        )
    )
    loaded = FxRates.from_file(path)
    assert loaded.rates["USD"] == Decimal("1.1383") and loaded.currencies == {"EUR", "USD", "CHF"}
    assert "Stand 2026-07-01" in loaded.describe()
    with pytest.raises(ValueError, match="fehlen"):
        FxRates.from_mapping({"base": "EUR"})
    with pytest.raises(ValueError, match="Objekt"):
        FxRates.from_mapping({"base": "EUR", "as_of": "2026-01-01", "source": "x", "rates": [1]})


amounts = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("1000000"), places=2)
rates = st.decimals(min_value=Decimal("0.0001"), max_value=Decimal("1000"), places=4)


@given(amount=amounts, r1=rates, r2=rates)
def test_fx_round_trip(amount: Decimal, r1: Decimal, r2: Decimal) -> None:
    """A -> B -> A ergibt den Ausgangsbetrag (bis auf Rundungsrest auf 34 Stellen)."""
    assume(r1 > 0 and r2 > 0)
    fx = FxRates(base="EUR", rates={"USD": r1, "CHF": r2}, as_of=date(2026, 7, 1), source="Test")
    there = fx.convert(Money(amount, "USD"), "CHF")
    back = fx.convert(there, "USD")
    assert abs(back.amount - amount) < Decimal("1e-20")
    assert back.rounded().amount == amount


@given(
    total=st.decimals(min_value=Decimal("-100000"), max_value=Decimal("100000"), places=4),
    weights=st.dictionaries(
        st.text(min_size=1, max_size=5),
        st.integers(min_value=0, max_value=1000),
        min_size=1,
        max_size=8,
    ),
)
def test_allocate_sums_exactly(total: Decimal, weights: dict[str, int]) -> None:
    assume(sum(weights.values()) > 0)
    parts = allocate(total, {k: Decimal(v) for k, v in weights.items()})
    assert sum(parts.values()) == round_money(total)
    for k, v in weights.items():
        if v == 0:
            assert parts[k] == 0


def test_allocate_errors_and_ties() -> None:
    assert allocate(Decimal("100"), {"A": Decimal(1), "B": Decimal(1), "C": Decimal(1)}) == {
        "A": Decimal("33.34"),
        "B": Decimal("33.33"),
        "C": Decimal("33.33"),
    }
    for weights, message in (
        ({}, "Keine Parteien"),
        ({"A": Decimal(-1)}, "negativ"),
        ({"A": Decimal(0)}, "Summe"),
    ):
        with pytest.raises(ValueError, match=message):
            allocate(Decimal(1), weights)


def test_money_rejects_nan_and_unknown_currencies() -> None:
    for bad in (Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")):
        with pytest.raises(ValueError, match="endlich"):
            Money(bad, "CHF")
    with pytest.raises(ValueError, match="ISO-4217"):
        Money(Decimal(1), "ZZZ")
    from gradweight_finops.iso4217 import CURRENT_CODES, SOURCE_COMMIT

    assert {"CHF", "EUR", "USD", "XXX"} <= CURRENT_CODES and "ZZZ" not in CURRENT_CODES
    assert len(CURRENT_CODES) == 178 and SOURCE_COMMIT.startswith("31cfa13")
