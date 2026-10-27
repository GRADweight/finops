"""Kosten-Meter: Audit-Trail, Währung, Zuordnung, Budgets."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from conftest import TS
from fixtures.provider_usage import ANTHROPIC_CACHE_TTL, OPENAI_CHAT_DOC
from gradweight_finops import (
    AlertLevel,
    Budget,
    BudgetRegistry,
    CostMeter,
    FxError,
    FxRates,
    Money,
    PriceCatalog,
    Scope,
    TagPolicy,
    normalize_usage,
)
from gradweight_finops.meter import UNALLOCATED


def test_record_converts_to_chf_with_audit(test_catalog: PriceCatalog, fx: FxRates) -> None:
    meter = CostMeter(test_catalog, fx=fx)
    rec = meter.record("m-gross", ANTHROPIC_CACHE_TTL, timestamp=TS, format="anthropic")
    # USD: 10*10 + 2*1 + 1*12.5 + 2*20 + 5*40 = 354.5 / 1e6
    assert rec.cost.total == Money(Decimal("0.0003545"), "USD")
    assert rec.reporting.currency == "CHF"
    assert rec.fx_rate == fx.rate("USD", "CHF")
    assert rec.fx_rate is not None
    assert abs(rec.fx_rate - Decimal("0.9234") / Decimal("1.1383")) < Decimal("1e-25")
    assert rec.fx_as_of == date(2026, 7, 1)
    assert rec.reporting == fx.convert(rec.cost.total, "CHF")


def test_same_currency_needs_no_fx(test_catalog: PriceCatalog) -> None:
    meter = CostMeter(test_catalog)
    rec = meter.record("m-chf", OPENAI_CHAT_DOC, timestamp=TS)
    assert rec.fx_rate is None and rec.reporting.currency == "CHF"
    with pytest.raises(FxError, match="FxRates"):
        meter.record("m-gross", OPENAI_CHAT_DOC, timestamp=TS)


def test_explicit_tags_override_scope_tags(test_catalog: PriceCatalog) -> None:
    # Früher: tag ohne scope wurde ignoriert ("untagged") – Operator-Präzedenz.
    meter = CostMeter(test_catalog, reporting_currency="CHF")
    scope = Scope(
        "ki-support", "Team Support", default_tags={"team": "support", "environment": "prod"}
    )
    only_tags = meter.record("m-chf", OPENAI_CHAT_DOC, timestamp=TS, tags={"team": "explizit"})
    assert dict(only_tags.tags) == {"team": "explizit"}
    both = meter.record(
        "m-chf", OPENAI_CHAT_DOC, timestamp=TS, scope=scope, tags={"team": "explizit"}
    )
    assert dict(both.tags) == {"team": "explizit", "environment": "prod"}
    assert both.scope == "ki-support"
    only_scope = meter.record("m-chf", OPENAI_CHAT_DOC, timestamp=TS, scope=scope)
    assert only_scope.tags["team"] == "support"


def test_by_dimension_and_coverage(test_catalog: PriceCatalog) -> None:
    meter = CostMeter(test_catalog)
    meter.record(
        "m-chf",
        {"prompt_tokens": 1_000_000, "completion_tokens": 0},
        timestamp=TS,
        tags={"team": "a", "cost_center": "1", "environment": "prod"},
        task_class="rag",
    )
    meter.record(
        "m-chf",
        {"prompt_tokens": 500_000, "completion_tokens": 0},
        timestamp=TS,
        tags={"team": "b"},
    )
    assert meter.total() == Money(Decimal("3.0"), "CHF")
    assert meter.by("tag:team") == {
        "a": Money(Decimal("2.0"), "CHF"),
        "b": Money(Decimal("1.0"), "CHF"),
    }
    assert meter.by("task_class") == {
        "rag": Money(Decimal("2.0"), "CHF"),
        UNALLOCATED: Money(Decimal("1.0"), "CHF"),
    }
    assert list(meter.by("model")) == ["m-chf"]
    assert list(meter.by("provider")) == ["test"]
    assert list(meter.by("scope")) == [UNALLOCATED]
    assert meter.allocation_coverage(TagPolicy()) == Decimal(2) / Decimal(3)
    assert CostMeter(test_catalog).allocation_coverage(TagPolicy()) == 1
    for bad, message in (("tag:", "Schlüssel"), ("farbe", "Unbekannte Dimension")):
        with pytest.raises(ValueError, match=message):
            meter.by(bad)


def test_budget_booking_in_budget_currency(test_catalog: PriceCatalog, fx: FxRates) -> None:
    budgets = BudgetRegistry().add(Budget("ki", Money(Decimal("0.0003"), "EUR")))
    meter = CostMeter(test_catalog, fx=fx, budgets=budgets)
    rec = meter.record(
        "m-gross", {"prompt_tokens": 30, "completion_tokens": 0}, timestamp=TS, budget="ki"
    )
    assert rec.budget_alert is not None
    assert rec.budget_alert.spent.currency == "EUR"
    # 30 Token x 10 USD/1M = 0.0003 USD = 0.0003 / 1.1383 EUR, rund 87.9 % des Limits.
    assert rec.budget_alert.spent == fx.convert(rec.cost.total, "EUR")
    assert rec.budget_alert.level is AlertLevel.WARNING
    with pytest.raises(KeyError, match="Unbekanntes Budget"):
        meter.record("m-gross", OPENAI_CHAT_DOC, timestamp=TS, budget="fehlt")


def test_daily_series_fills_gaps_and_uses_costs(test_catalog: PriceCatalog) -> None:
    # Früher analysierte detect_anomalies Zeitstempel statt Kosten.
    meter = CostMeter(test_catalog)
    for day, tokens in ((0, 1_000_000), (0, 1_000_000), (2, 500_000)):
        meter.record(
            "m-chf",
            {"prompt_tokens": tokens, "completion_tokens": 0},
            timestamp=TS + timedelta(days=day),
        )
    assert meter.daily_costs() == [
        (date(2026, 10, 20), Decimal("4.00")),
        (date(2026, 10, 21), Decimal(0)),
        (date(2026, 10, 22), Decimal("1.00")),
    ]
    assert CostMeter(test_catalog).daily_costs() == []
    padded = meter.daily_costs(start=date(2026, 10, 18), end=date(2026, 10, 23))
    assert [d.day for d, _ in padded] == [18, 19, 20, 21, 22, 23]
    assert sum(v for _, v in padded) == Decimal("5.00")
    assert meter.daily_costs(start=date(2026, 10, 21)) == [
        (date(2026, 10, 21), Decimal(0)),
        (date(2026, 10, 22), Decimal("1.00")),
    ]
    assert len(CostMeter(test_catalog).daily_costs(date(2026, 1, 1), date(2026, 1, 3))) == 3
    with pytest.raises(ValueError, match="vor start"):
        meter.daily_costs(start=date(2026, 10, 23), end=date(2026, 10, 1))


def test_timestamp_rules_and_prefix(test_catalog: PriceCatalog) -> None:
    meter = CostMeter(test_catalog)
    with pytest.raises(ValueError, match="Zeitzone"):
        meter.record("m-chf", OPENAI_CHAT_DOC, timestamp=datetime(2026, 1, 1))  # noqa: DTZ001
    with pytest.raises(ValueError, match="prefix_tokens"):
        meter.record("m-chf", OPENAI_CHAT_DOC, timestamp=TS, prefix_tokens=-1)
    zurich = timezone(timedelta(hours=1))
    rec = meter.record(
        "m-chf", OPENAI_CHAT_DOC, timestamp=datetime(2026, 10, 21, 0, 30, tzinfo=zurich)
    )
    assert rec.timestamp.date() == date(2026, 10, 20)  # UTC-Tag
    assert meter.record("m-chf", normalize_usage(OPENAI_CHAT_DOC)).timestamp.tzinfo is not None
    assert meter.convert(Money(Decimal(1), "CHF"), "CHF").amount == 1
    with pytest.raises(FxError):
        meter.convert(Money(Decimal(1), "CHF"), "USD")
    assert len(meter.records) == 2


def test_record_is_atomic(test_catalog: PriceCatalog, fx: FxRates) -> None:
    # Früher: Budget belastet, dann ValueError wegen ungültiger Tags, 0 Records.
    budgets = BudgetRegistry().add(Budget("ki", Money(Decimal("100"), "USD")))
    meter = CostMeter(test_catalog, reporting_currency="USD", budgets=budgets)
    with pytest.raises(ValueError, match="String"):
        meter.record(
            "m-gross",
            {"prompt_tokens": 200_000, "completion_tokens": 0},
            timestamp=TS,
            budget="ki",
            tags={"team": 5},
        )  # type: ignore[dict-item]
    assert budgets.get("ki").spent.amount == 0
    assert meter.records == ()
    chf_budget = BudgetRegistry().add(Budget("chf", Money(Decimal("100"), "CHF")))
    no_fx = CostMeter(test_catalog, reporting_currency="USD", budgets=chf_budget)
    with pytest.raises(FxError):
        no_fx.record(
            "m-gross", {"prompt_tokens": 10, "completion_tokens": 0}, timestamp=TS, budget="chf"
        )
    assert chf_budget.get("chf").spent.amount == 0
    assert no_fx.records == ()


def test_batch_flag_follows_reported_service_tier(test_catalog: PriceCatalog) -> None:
    meter = CostMeter(test_catalog, reporting_currency="USD")
    rec = meter.record(
        "m-klein",
        {
            "input_tokens": 1_000_000,
            "output_tokens": 0,
            "cache_read_input_tokens": 0,
            "service_tier": "batch",
        },
        timestamp=TS,
    )
    assert rec.batch is True
    assert rec.reporting.amount == Decimal("0.25")
