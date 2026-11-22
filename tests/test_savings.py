"""Datenbasierte Sparanalyse: nachrechenbar, Annahmen sichtbar, keine Pauschalen."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from conftest import TS
from gradweight_finops import CostMeter, FxRates, PriceCatalog, SavingsAssumptions, analyze_savings
from gradweight_finops.savings import Finding


def chat(prompt: int, completion: int, cached: int = 0) -> dict[str, object]:
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "prompt_tokens_details": {"cached_tokens": cached},
    }


def test_cache_finding_is_recomputable(test_catalog: PriceCatalog, fx: FxRates) -> None:
    meter = CostMeter(test_catalog, reporting_currency="USD", fx=fx)
    for i in range(3):  # drei Aufrufe im Minutenabstand, gleiches Präfix 2000 Token
        meter.record(
            "m-gross",
            chat(2500, 100),
            timestamp=TS + timedelta(minutes=i),
            prefix_hash="p1",
            prefix_tokens=2000,
        )
    report = analyze_savings(meter.records, test_catalog, currency="USD")
    (f,) = report.findings
    assert f.lever == "Caching" and f.calls == 2
    # Je Folgeaufruf: 2000 Token statt 10.00 zu 1.00 USD/1M -> 0.018 USD; zwei Aufrufe 0.036.
    # Erster Aufruf schreibt: (12.50 - 10.00) * 2000 / 1e6 = 0.005 USD Aufschlag.
    assert f.savings.amount == Decimal("0.036") - Decimal("0.005")
    assert report.cacheable_share == Decimal(4000) / Decimal(7500)
    assert "1 Cache-Schreibvorgänge" in f.detail


def test_cache_respects_ttl_and_min_length(test_catalog: PriceCatalog) -> None:
    meter = CostMeter(test_catalog)
    meter.record("m-chf", chat(5000, 10), timestamp=TS, prefix_hash="p", prefix_tokens=4000)
    meter.record(
        "m-chf",
        chat(5000, 10),
        timestamp=TS + timedelta(hours=2),
        prefix_hash="p",
        prefix_tokens=4000,
    )
    assert analyze_savings(meter.records, test_catalog).findings == ()  # Pause > TTL
    longer = SavingsAssumptions(cache_ttl=timedelta(hours=3))
    assert len(analyze_savings(meter.records, test_catalog, assumptions=longer).findings) == 1
    short = CostMeter(test_catalog)
    for i in range(2):
        short.record(
            "m-chf",
            chat(600, 10),
            timestamp=TS + timedelta(minutes=i),
            prefix_hash="q",
            prefix_tokens=500,
        )
    assert analyze_savings(short.records, test_catalog).findings == ()  # Präfix < 1024


def test_already_cached_calls_have_no_savings(test_catalog: PriceCatalog) -> None:
    meter = CostMeter(test_catalog)
    for i in range(3):
        meter.record(
            "m-chf",
            chat(3000, 10, cached=0 if i == 0 else 2048),
            timestamp=TS + timedelta(minutes=i),
            prefix_hash="p",
            prefix_tokens=2048,
        )
    report = analyze_savings(meter.records, test_catalog)
    assert report.findings == ()
    assert any("Cache-Schreibpreis" in n for n in report.notes)


def test_missing_cache_read_price_is_noted(test_catalog: PriceCatalog) -> None:
    from conftest import synthetic_price

    cat = PriceCatalog([synthetic_price("m-ohne", currency="CHF", cache_read=None)])
    meter = CostMeter(cat)
    for i in range(2):
        meter.record(
            "m-ohne",
            chat(3000, 10),
            timestamp=TS + timedelta(minutes=i),
            prefix_hash="p",
            prefix_tokens=2048,
        )
    report = analyze_savings(meter.records, cat)
    assert report.findings == () and any("Cache-Lesepreis" in n for n in report.notes)


def test_downgrade_requires_measured_quality(test_catalog: PriceCatalog, fx: FxRates) -> None:
    meter = CostMeter(test_catalog, fx=fx)
    for _ in range(4):
        meter.record("m-gross", chat(10_000, 1000), timestamp=TS, task_class="zusammenfassung")
    meter.record("m-gross", chat(10_000, 1000), timestamp=TS, task_class="code")
    no_quality = analyze_savings(meter.records, test_catalog, fx=fx)
    assert all(f.lever != "Modellwechsel" for f in no_quality.findings)
    assert any("Modellwechsel wird nicht bewertet" in a for a in no_quality.assumptions)
    a = SavingsAssumptions(
        min_quality={"zusammenfassung": 0.8, "code": 0.95},
        quality={
            ("zusammenfassung", "m-klein"): 0.83,
            ("zusammenfassung", "m-gross"): 0.9,
            ("code", "m-klein"): 0.6,
        },
    )
    report = analyze_savings(meter.records, test_catalog, fx=fx, assumptions=a)
    (f,) = [x for x in report.findings if x.lever == "Modellwechsel"]
    assert f.title == "zusammenfassung: m-gross -> m-klein" and f.calls == 4
    # m-gross: 10000*10 + 1000*40 = 140000/1e6; m-klein: 10000*0.5 + 1000*2 = 7000/1e6 (USD)
    expected = fx.convert(f.current.__class__(Decimal("0.133") * 4, "USD"), "CHF")
    assert abs(f.savings.amount - expected.amount) < Decimal("1e-20")
    assert any("'code'" in n for n in report.notes)


def test_batch_candidates_only_when_declared_and_priced(
    test_catalog: PriceCatalog, fx: FxRates
) -> None:
    meter = CostMeter(test_catalog, fx=fx)
    meter.record("m-klein", chat(1_000_000, 0), timestamp=TS, interactive=False)
    meter.record("m-klein", chat(1_000_000, 0), timestamp=TS, interactive=True)
    meter.record("m-klein", chat(1_000_000, 0), timestamp=TS)  # unbekannt -> nicht bewertet
    meter.record("m-gross", chat(1000, 0), timestamp=TS, interactive=False)
    report = analyze_savings(meter.records, test_catalog, fx=fx)
    (f,) = report.findings
    assert f.lever == "Batch" and f.calls == 1
    assert f.savings == fx.convert(f.current.__class__(Decimal("0.25"), "USD"), "CHF")
    assert any("m-gross" in n and "Batch-Preis" in n for n in report.notes)


def test_markdown_lists_assumptions_and_no_sum(test_catalog: PriceCatalog) -> None:
    report = analyze_savings([], test_catalog)
    md = report.as_markdown()
    assert "keine bewertbaren Befunde" in md
    assert "## Annahmen" in md and "Tokenizer" in md
    assert "nicht addierbar" in md
    assert report.cacheable_share is None
    f = Finding("Batch", "x", 1, report.total_cost, report.total_cost, "d")
    assert f.savings.amount == 0


def test_unpriceable_calls_become_notes_not_failures() -> None:
    # Früher: ein MissingRateError bei einem Aufruf brach den ganzen Bericht ab.
    cat = PriceCatalog.default()
    meter = CostMeter(cat, reporting_currency="USD")
    ok = {"input_tokens": 1_000_000, "output_tokens": 0, "cache_read_input_tokens": 0}
    with_cache = {"input_tokens": 1000, "output_tokens": 0, "cache_read_input_tokens": 5000}
    meter.record("claude-opus-5-5", ok, timestamp=TS, interactive=False)
    meter.record("claude-opus-5-5", with_cache, timestamp=TS, interactive=False)
    report = analyze_savings(meter.records, cat, currency="USD")
    (f,) = report.findings
    assert f.lever == "Batch" and f.calls == 1
    assert any("1 nicht-interaktive Aufrufe nicht bewertbar" in n for n in report.notes)


def test_write_price_matches_assumed_ttl() -> None:
    from gradweight_finops.savings import _parse_ttl, _write_rate_key

    rates = PriceCatalog.default().lookup("gpt-6.1-sol", on=TS.date()).standard
    assert _write_rate_key(rates, timedelta(minutes=5)) == "30m"
    assert _write_rate_key(rates, timedelta(hours=1)) == "12h"
    assert _write_rate_key(rates, timedelta(days=1)) is None
    assert _parse_ttl("5m") == timedelta(minutes=5)
    assert _parse_ttl("1h") == timedelta(hours=1)
    assert _parse_ttl("2d") == timedelta(days=2)
    assert _parse_ttl("x") is None
    assert _parse_ttl("") is None


def test_markdown_differences_add_up_and_are_escaped(test_catalog: PriceCatalog) -> None:
    from gradweight_finops.money import Money
    from gradweight_finops.savings import SavingsReport

    f = Finding(
        "Batch",
        "m|x\nneu",
        1,
        Money(Decimal("8.084"), "CHF"),
        Money(Decimal("1.616"), "CHF"),
        "d|e",
    )
    report = SavingsReport("CHF", Money(Decimal(10), "CHF"), 1, (f,), (), (), None)
    md = report.as_markdown()
    assert "| 8.08 | 1.62 | 6.46 |" in md  # 8.08 - 1.62, nicht round(6.468) = 6.47
    assert "m\\|x neu" in md and "d\\|e" in md
