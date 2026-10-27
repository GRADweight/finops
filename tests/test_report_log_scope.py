"""Showback/Chargeback-Export, Usage-Protokoll, Scopes und Tag-Politik."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from gradweight_finops import CostMeter, Money, PriceCatalog, Scope, TagPolicy
from gradweight_finops.report import chargeback, chargeback_csv, showback_csv, showback_markdown
from gradweight_finops.usagelog import UsageLogError, iter_usage_log, replay_usage_log

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def chf(x: str) -> Money:
    return Money(Decimal(x), "CHF")


def test_chargeback_sums_exactly() -> None:
    parts = chargeback(chf("100"), {"A": 1, "B": 1, "C": 1})
    assert sum(p.amount for p in parts.values()) == Decimal("100.00")
    csv_text = chargeback_csv(chf("100"), {"A": 2, "B": 1, "C": 1})
    assert csv_text.splitlines() == [
        "partei,anteil,waehrung,betrag",
        "A,0.5000,CHF,50.00",
        "B,0.2500,CHF,25.00",
        "C,0.2500,CHF,25.00",
        "Total,1.0000,CHF,100.00",
    ]
    with pytest.raises(ValueError, match="Keine Parteien"):
        chargeback(chf("1"), {})


def test_showback_exports() -> None:
    groups = {"support": chf("1.234"), "data": chf("8.766")}
    assert showback_csv(groups, dimension="team").splitlines()[1:] == [
        "team,data,CHF,8.77",
        "team,support,CHF,1.23",
        "team,Total,CHF,10.00",
    ]
    md = showback_markdown(groups, dimension="team")
    assert "| data | 8.77 | 87.7 % |" in md and "**10.00**" in md
    assert "0.0 %" in showback_markdown({"x": chf("0")}, dimension="team")
    with pytest.raises(ValueError, match="Gemischte"):
        showback_csv({"a": chf("1"), "b": Money(Decimal(1), "USD")}, dimension="x")


def test_replay_example_log() -> None:
    meter = CostMeter(PriceCatalog.default(), fx=_fx())
    records = replay_usage_log(EXAMPLES / "usage-log.jsonl", meter)
    assert len(records) == sum(1 for _ in iter_usage_log(EXAMPLES / "usage-log.jsonl"))
    assert {r.model for r in records} == {"gpt-6.1-sol", "gpt-6-astra", "gemini-3.8-flash"}
    assert all(r.reporting.currency == "CHF" for r in records)


def _fx():  # type: ignore[no-untyped-def]
    from conftest import ECB_2026_07_01

    return ECB_2026_07_01


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("kein json", "kein JSON"),
        ("[1]", "JSON-Objekt"),
        ('{"model": "x", "usage": {}}', "timestamp"),
        (
            '{"timestamp": "2026-10-20T08:00:00Z", "model": "x", "usage": {}, "farbe": 1}',
            "unbekannte",
        ),
        ('{"timestamp": 5, "model": "gpt-6-luna", "usage": {}}', "String"),
        ('{"timestamp": "gestern", "model": "gpt-6-luna", "usage": {}}', "ISO-8601"),
        ('{"timestamp": "2026-10-20T08:00:00", "model": "gpt-6-luna", "usage": {}}', "Zeitzone"),
        (
            '{"timestamp": "2026-10-20T08:00:00Z", "model": "gpt-6-luna", "usage": {"x": 1}}',
            "Zeile 1",
        ),
        (
            '{"timestamp": "2026-10-20T08:00:00Z", "model": "fehlt", '
            '"usage": {"prompt_tokens": 1, "completion_tokens": 1}}',
            "Zeile 1",
        ),
    ],
)
def test_usage_log_errors(tmp_path: Path, line: str, message: str) -> None:
    path = tmp_path / "log.jsonl"
    path.write_text(line + "\n\n")
    with pytest.raises(UsageLogError, match=message):
        replay_usage_log(path, CostMeter(PriceCatalog.default(), fx=_fx()))


def test_scope_and_policy() -> None:
    with pytest.raises(ValueError, match="Namen"):
        Scope(" ", "x")
    with pytest.raises(ValueError, match="verantwortliche"):
        Scope("a", "")
    with pytest.raises(ValueError, match="String"):
        Scope("a", "b", default_tags={"team": 1})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="Schlüssel"):
        Scope("a", "b", default_tags={"": "x"})
    assert "budget" not in Scope.__dataclass_fields__  # Budgets leben in BudgetRegistry
    policy = TagPolicy()
    assert policy.violations({"team": "a", "cost_center": "1", "environment": "qa"}) == [
        "Tag environment='qa' nicht erlaubt (erlaubt: ['dev', 'prod', 'staging', 'test'])"
    ]
    assert len(policy.violations({})) == 3
    assert policy.is_complete({"team": "a", "cost_center": "1", "environment": "prod"})


def test_example_files_are_consistent() -> None:
    quality = json.loads((EXAMPLES / "quality.json").read_text())
    assert set(quality["min_quality"]) <= set(quality["quality"])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("batch", '"false"'),
        ("interactive", '"yes"'),
        ("prefix_tokens", "true"),
        ("prefix_tokens", '"100"'),
        ("tags", '["a"]'),
        ("model", '""'),
        ("model", "5"),
        ("usage", "[]"),
    ],
)
def test_usage_log_types_are_strict(tmp_path: Path, field: str, value: str) -> None:
    # Früher: "batch": "false" wurde als Batch gebucht.
    base = {
        "timestamp": "2026-10-20T08:00:00Z",
        "model": "gpt-6-luna",
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    line = json.dumps(base)[:-1] + f', "{field}": {value}}}'
    path = tmp_path / "log.jsonl"
    path.write_text(line + "\n")
    with pytest.raises(UsageLogError, match=field):
        replay_usage_log(path, CostMeter(PriceCatalog.default(), reporting_currency="USD"))


def test_csv_and_markdown_injection_is_neutralised() -> None:
    hostile = '=HYPERLINK("https://example.invalid","x")'
    groups = {hostile: chf("1"), "a|b\nc": chf("2"), "-negativ": chf("3"), "@sum": chf("4")}
    rows = showback_csv(groups, dimension="team").splitlines()
    assert any(r.startswith("team,'@sum,") for r in rows)
    assert any("'-negativ" in r for r in rows)
    assert any("'=HYPERLINK" in r for r in rows)
    md = showback_markdown(groups, dimension="team")
    assert "a\\|b c" in md and "\n| a|b" not in md
    parts = chargeback_csv(chf("10"), {"+evil": 1, "ok": 1}).splitlines()
    assert parts[1].startswith("'+evil,")


def test_showback_rows_add_up_to_total() -> None:
    groups = {"a": chf("0.335"), "b": chf("0.335"), "c": chf("0.330")}  # Total 1.00
    rows = showback_csv(groups, dimension="x").splitlines()[1:]
    amounts = [Decimal(r.split(",")[-1]) for r in rows]
    assert sum(amounts[:-1]) == amounts[-1] == Decimal("1.00")
    md = showback_markdown(groups, dimension="x")
    assert "**1.00**" in md


@given(
    st.dictionaries(
        st.text(min_size=1, max_size=4),
        st.decimals(min_value=Decimal("-1000"), max_value=Decimal("1000"), places=4),
        min_size=1,
        max_size=10,
    )
)
def test_round_preserving_sum_property(values: dict[str, Decimal]) -> None:
    from gradweight_finops.money import round_money, round_preserving_sum

    rounded = round_preserving_sum(values)
    assert sum(rounded.values()) == round_money(sum(values.values()))
    for k, v in values.items():
        assert abs(rounded[k] - v) < Decimal("0.01")
