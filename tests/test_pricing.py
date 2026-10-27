"""Preiskatalog, Kostenrechnung, Gültigkeitsperioden, Overrides, Altersprüfung."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from conftest import synthetic_price
from fixtures.provider_usage import (
    ANTHROPIC_CACHE_TTL,
    ANTHROPIC_THINKING,
    MISTRAL_CACHED,
    OPENAI_RESPONSES_CACHE_WRITE,
)
from gradweight_finops import (
    MissingRateError,
    ModelPrice,
    PriceCatalog,
    PromptTier,
    Rates,
    UnknownModelError,
    Usage,
    UsageFormat,
    normalize_usage,
)


def u(**kw: int) -> Usage:
    return Usage(format=UsageFormat.OPENAI_CHAT, input_uncached=kw.pop("inp", 0), **kw)


def test_default_catalog_integrity() -> None:
    cat = PriceCatalog.default()
    assert len(cat) >= 1
    for e in cat.entries:
        assert e.source.startswith("https://")
        assert e.retrieved <= date(2026, 10, 27)
        assert e.currency == "USD"
        assert e.standard.input >= 0 and e.standard.output > 0


def test_gpt_61_sol_cost_from_catalog() -> None:
    price = PriceCatalog.default().lookup("gpt-6.1-sol", on=date(2026, 10, 26))
    usage = normalize_usage(OPENAI_RESPONSES_CACHE_WRITE)
    b = price.cost(usage)
    # 1000*2.00 + 4000*0.10 + 3000*2.50 + 4000*5.00 = 2000+400+7500+20000 = 29900 / 1e6
    assert b.total.amount == Decimal("0.0299")
    assert [ln.bucket for ln in b.lines] == [
        "input",
        "cache_read",
        "cache_write_12h",
        "cache_write_30m",
    ]
    d = b.as_dict()
    assert d["price_source"].startswith("https://") and d["total"] == "0.0299"


def test_gemini_promo_periods() -> None:
    cat = PriceCatalog.default()
    before = cat.lookup("gemini-4-argon", on=date(2026, 11, 30))
    after = cat.lookup("gemini-4-argon", on=date(2026, 12, 1))
    assert after.standard.input == 2 * before.standard.input
    assert before.batch is not None and before.batch.input == before.standard.input / 2


def test_reasoning_billed_as_output_unless_priced() -> None:
    p = synthetic_price("m", input="1", output="4")
    assert p.cost(u(reasoning=1_000_000)).total.amount == Decimal(4)
    q = synthetic_price("m", input="1", output="4", reasoning="6")
    assert q.cost(u(reasoning=1_000_000)).total.amount == Decimal(6)


def test_missing_rates_fail_loudly() -> None:
    p = synthetic_price("m", cache_read=None)
    with pytest.raises(MissingRateError, match="cache_read"):
        p.cost(u(inp=1, cache_read=5))
    with pytest.raises(MissingRateError, match="cache_write_unbekannt"):
        p.cost(u(inp=1, cache_write=5))
    with pytest.raises(MissingRateError, match="Batch"):
        p.cost(u(inp=1), batch=True)
    with pytest.raises(MissingRateError, match="web_search_requests"):
        p.cost(
            Usage(
                format=UsageFormat.ANTHROPIC,
                input_uncached=1,
                request_units={"web_search_requests": 1},
            )
        )
    with pytest.raises(MissingRateError, match="Audio"):
        p.cost(u(inp=10, audio_input=5))
    q = synthetic_price("m", cache_write={"5m": "1.25"})
    with pytest.raises(MissingRateError, match="cache_write_1h"):
        q.cost(normalize_usage(ANTHROPIC_CACHE_TTL))


def test_cache_write_single_ttl_used_without_default() -> None:
    p = synthetic_price("m", cache_write={"5m": "2.00"})
    assert p.cost(u(cache_write=1_000_000)).total.amount == Decimal(2)


def test_per_request_and_batch_rates() -> None:
    p = ModelPrice(
        provider="t",
        model="m",
        currency="USD",
        standard=Rates(
            input=Decimal(1),
            output=Decimal(2),
            per_request={"web_search_requests": Decimal("0.01")},
        ),
        batch=Rates(input=Decimal("0.5"), output=Decimal(1)),
        source="https://example.invalid",
        retrieved=date(2026, 1, 1),
    )
    usage = Usage(
        format=UsageFormat.ANTHROPIC,
        input_uncached=1_000_000,
        request_units={"web_search_requests": 3},
    )
    assert p.cost(usage).total.amount == Decimal("1.03")
    assert (
        p.cost(Usage(format=UsageFormat.OPENAI_CHAT, input_uncached=1_000_000), batch=True).tier
        == "batch"
    )


def test_decimal_exactness_at_scale() -> None:
    p = synthetic_price("m", input="0.075", output="0.30")
    b = p.cost(u(inp=123_456_789, output=987_654_321))
    assert (
        b.total.amount
        == Decimal("123456789") * Decimal("0.075") / 1_000_000
        + Decimal("987654321") * Decimal("0.30") / 1_000_000
    )


def test_lookup_errors_and_aliases() -> None:
    cat = PriceCatalog(
        [
            synthetic_price("m", aliases=("m-2026-10-01",), valid_until=date(2026, 12, 31)),
            synthetic_price("m", provider="other"),
        ]
    )
    with pytest.raises(UnknownModelError, match="mehreren Anbietern"):
        cat.lookup("m", on=date(2026, 10, 1))
    assert cat.lookup("m-2026-10-01", on=date(2026, 10, 1)).provider == "test"
    with pytest.raises(UnknownModelError, match="gültiger Preis"):
        cat.lookup("m", on=date(2027, 1, 1), provider="test")
    with pytest.raises(UnknownModelError, match="Kein Preis"):
        cat.lookup("gibt-es-nicht", on=date(2026, 1, 1))
    assert "Kein Preis" in str(UnknownModelError("Kein Preis"))


def test_overlapping_periods_rejected() -> None:
    with pytest.raises(ValueError, match="Überlappende"):
        PriceCatalog(
            [
                synthetic_price("m", valid_until=date(2026, 6, 30)),
                synthetic_price("m", valid_from=date(2026, 6, 30)),
            ]
        )


def test_overrides_replace_all_periods() -> None:
    base = PriceCatalog.default()
    override = [synthetic_price("gemini-4-argon", provider="google", input="9.99")]
    cat = base.with_overrides(override)
    assert cat.lookup("gemini-4-argon", on=date(2027, 5, 1)).standard.input == Decimal("9.99")
    assert len(cat) == len(base) - 1
    assert len(base.with_overrides(PriceCatalog(override))) == len(cat)


def test_stale_entries() -> None:
    cat = PriceCatalog.default()
    assert cat.stale_entries(date(2026, 10, 26), 90) == []
    assert len(cat.stale_entries(date(2027, 3, 1), 90)) == len(cat)
    with pytest.raises(ValueError, match="max_age_days"):
        cat.stale_entries(date(2026, 1, 1), -1)


def test_load_toml_and_json(tmp_path: Path) -> None:
    entry = {
        "provider": "acme",
        "model": "acme-1",
        "currency": "CHF",
        "source": "https://example.invalid/preise",
        "retrieved": "2026-10-01",
        "standard": {"input": "1.00", "output": "2.00", "cache_write": {"5m": "1.25"}},
        "default_cache_ttl": "5m",
        "aliases": ["acme-1-latest"],
    }
    js = tmp_path / "p.json"
    js.write_text(json.dumps({"price": [entry]}))
    cat = PriceCatalog.from_file(js)
    assert cat.lookup("acme-1-latest", on=date(2026, 1, 1)).currency == "CHF"
    toml = tmp_path / "p.toml"
    toml.write_text(
        '[[price]]\nprovider="acme"\nmodel="acme-2"\ncurrency="EUR"\nsource="https://x.invalid"\n'
        'retrieved=2026-10-01\n[price.standard]\ninput=1.5\noutput="3"\n'
    )
    assert PriceCatalog.from_file(toml).lookup(
        "acme-2", on=date(2026, 1, 1)
    ).standard.input == Decimal("1.5")
    with pytest.raises(ValueError, match="Katalogformat"):
        PriceCatalog.from_file(tmp_path / "p.yaml")


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"price": "x"}, "Liste"),
        ({"price": [{"provider": "a"}]}, "Pflichtfeld"),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "retrieved": "2026-01-01",
                        "standard": {"input": 1},
                    }
                ]
            },
            "output",
        ),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "retrieved": "2026-01-01",
                        "standard": {"input": 1, "output": 1, "x": 1},
                    }
                ]
            },
            "unbekannte",
        ),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "foo": 1,
                        "retrieved": "2026-01-01",
                        "standard": {"input": 1, "output": 1},
                    }
                ]
            },
            "unbekannte",
        ),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "retrieved": "kein-datum",
                        "standard": {"input": 1, "output": 1},
                    }
                ]
            },
            "ISO-Datum",
        ),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "retrieved": 5,
                        "standard": {"input": 1, "output": 1},
                    }
                ]
            },
            "Datum erwartet",
        ),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "aliases": "x",
                        "retrieved": "2026-01-01",
                        "standard": {"input": 1, "output": 1},
                    }
                ]
            },
            "aliases",
        ),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "retrieved": "2026-01-01",
                        "standard": {"input": -1, "output": 1},
                    }
                ]
            },
            "negativ",
        ),
        (
            {
                "price": [
                    {
                        "provider": "a",
                        "model": "b",
                        "currency": "USD",
                        "source": "s",
                        "retrieved": "2026-01-01",
                        "standard": {"input": 1, "output": 1, "cache_write": 3},
                    }
                ]
            },
            "Tabelle",
        ),
    ],
)
def test_catalog_validation(patch: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PriceCatalog.from_mapping(patch)


def test_model_price_validation() -> None:
    with pytest.raises(ValueError, match="Quelle"):
        ModelPrice(
            provider="a",
            model="b",
            currency="USD",
            standard=Rates(input=Decimal(1), output=Decimal(1)),
            source=" ",
            retrieved=date(2026, 1, 1),
        )
    with pytest.raises(ValueError, match="valid_from"):
        synthetic_price("m", valid_from=date(2026, 2, 1), valid_until=date(2026, 1, 1))
    with pytest.raises(ValueError, match="default_cache_ttl"):
        synthetic_price("m", default_cache_ttl="1h")
    with pytest.raises(ValueError, match="leer"):
        synthetic_price("")
    assert synthetic_price("m", valid_from=date(2026, 2, 1)).valid_on(date(2026, 1, 1)) is False


DAY_ANTHROPIC = date(2026, 10, 27)


def test_anthropic_cache_ttl_and_web_search() -> None:
    cat = PriceCatalog.default()
    sonnet = cat.lookup("claude-sonnet-5-5", on=DAY_ANTHROPIC)
    # 10 x 2 + 2 x 0.10 + 1 x 2.50 (5m) + 2 x 4 (1h) + 5 x 10 = 80.7 je 1M
    assert sonnet.cost(normalize_usage(ANTHROPIC_CACHE_TTL)).total.amount == Decimal("0.0000807")
    # 1200 x 2 + 50000 x 0.10 + 3000 x 10 (Thinking als Output) = 37400 je 1M, + 2 Suchen x 0.01
    b = sonnet.cost(normalize_usage(ANTHROPIC_THINKING, format="anthropic"))
    assert b.total.amount == Decimal("0.0574")
    assert [ln.bucket for ln in b.lines][-1] == "web_search_requests"


def test_anthropic_cache_write_without_breakdown_is_not_guessed() -> None:
    opus = PriceCatalog.default().lookup("claude-opus-5-5", on=DAY_ANTHROPIC)
    usage = normalize_usage(
        {"input_tokens": 10, "output_tokens": 1, "cache_creation_input_tokens": 5}
    )
    with pytest.raises(MissingRateError, match="cache_write_unbekannt"):
        opus.cost(usage)


def test_anthropic_batch_with_cache_fails_loudly() -> None:
    opus = PriceCatalog.default().lookup("claude-opus-5-5", on=DAY_ANTHROPIC)
    assert opus.cost(u(inp=1_000_000, output=1_000_000), batch=True).total.amount == Decimal(12)
    with pytest.raises(MissingRateError, match="cache_read"):
        opus.cost(u(inp=10, cache_read=10), batch=True)


@pytest.mark.parametrize(
    ("prompt", "tier", "total"),
    [
        # 50'000 ungecacht + 50'000 Cache-Treffer + 1'000 Output, genau an der Schwelle
        (100_000, "standard", "0.006"),
        # ein Token mehr: alle Buckets zum Preis der Stufe
        (100_001, "standard, Prompt > 100000 Token", "0.0300005"),
    ],
)
def test_haiku_prompt_length_tier(prompt: int, tier: str, total: str) -> None:
    haiku = PriceCatalog.default().lookup("claude-haiku-5-5", on=DAY_ANTHROPIC)
    usage = normalize_usage(
        {
            "input_tokens": prompt - 50_000,
            "cache_read_input_tokens": 50_000,
            "cache_creation_input_tokens": 0,
            "output_tokens": 1000,
        }
    )
    b = haiku.cost(usage)
    assert b.tier == tier
    assert b.total.amount == Decimal(total)
    batch = haiku.cost(u(inp=prompt, output=1000), batch=True)
    assert batch.tier.startswith("batch")


def test_mistral_cached_cost() -> None:
    small = PriceCatalog.default().lookup("mistral-small-2603", on=DAY_ANTHROPIC)
    # 8 x 0.15 + 12 x 0.015 + 5 x 0.6 = 4.38 je 1M
    assert small.cost(normalize_usage(MISTRAL_CACHED, format="mistral")).total.amount == Decimal(
        "0.00000438"
    )
    with pytest.raises(MissingRateError, match="Batch"):
        small.cost(u(inp=1), batch=True)


def test_tier_validation_and_parsing() -> None:
    rates = Rates(input=Decimal(1), output=Decimal(1))
    for bad in (0, -5, True):
        with pytest.raises(ValueError, match="above"):
            PromptTier(above=bad, standard=rates)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="aufsteigend"):
        synthetic_price("m", tiers=(PromptTier(200, rates), PromptTier(100, rates)))
    with pytest.raises(ValueError, match="aufsteigend"):
        synthetic_price("m", tiers=(PromptTier(100, rates), PromptTier(100, rates)))
    base = {
        "provider": "a",
        "model": "b",
        "currency": "USD",
        "source": "s",
        "retrieved": "2026-01-01",
        "standard": {"input": 1, "output": 1},
    }
    two = PriceCatalog.from_mapping(
        {
            "price": [
                {
                    **base,
                    "tier": [
                        {"above": 10, "standard": {"input": 2, "output": 2}},
                        {
                            "above": 20,
                            "standard": {"input": 3, "output": 3},
                            "batch": {"input": 1, "output": 1},
                        },
                    ],
                }
            ]
        }
    ).lookup("b", on=date(2026, 1, 1))
    assert two.rates_for(10)[0].input == 1
    assert two.rates_for(11)[0].input == 2
    assert two.rates_for(21) == (two.tiers[1].standard, "standard, Prompt > 20 Token")
    with pytest.raises(MissingRateError, match="Prompt > 10"):
        two.rates_for(15, batch=True)
    for tier, message in (
        ({"above": 10}, "braucht"),
        ({"above": 10, "standard": {"input": 1, "output": 1}, "x": 1}, "unbekannte"),
    ):
        with pytest.raises(ValueError, match=message):
            PriceCatalog.from_mapping({"price": [{**base, "tier": [tier]}]})


OPUS = {"input_tokens": 1_000_000, "output_tokens": 0, "cache_read_input_tokens": 0}


@pytest.mark.parametrize(
    ("extra", "total", "tier"),
    [
        ({}, "4", "standard"),
        ({"service_tier": "standard"}, "4", "standard"),
        ({"speed": "fast"}, "8", "fast"),
        ({"inference_geo": "us"}, "4.4", "standard, inference_geo=us x1.1"),
        ({"inference_geo": "global"}, "4", "standard"),
        ({"service_tier": "batch"}, "2", "batch"),
        ({"speed": "fast", "inference_geo": "us"}, "8.8", "fast, inference_geo=us x1.1"),
    ],
)
def test_anthropic_tariff_modifiers(extra: dict[str, str], total: str, tier: str) -> None:
    # Vorher wurden speed, inference_geo und service_tier ignoriert (immer 4.00 USD).
    opus = PriceCatalog.default().lookup("claude-opus-5-5", on=DAY_ANTHROPIC)
    b = opus.cost(normalize_usage({**OPUS, **extra}))
    assert b.total.amount == Decimal(total)
    assert b.tier == tier


@pytest.mark.parametrize(
    ("extra", "error", "message"),
    [
        ({"service_tier": "priority"}, MissingRateError, "priority"),
        ({"speed": "turbo"}, MissingRateError, "turbo"),
        ({"inference_geo": "eu"}, MissingRateError, "eu"),
        ({"speed": "fast", "service_tier": "batch"}, ValueError, "Batch"),
    ],
)
def test_unpriced_modifiers_fail_loudly(
    extra: dict[str, str], error: type[Exception], message: str
) -> None:
    opus = PriceCatalog.default().lookup("claude-opus-5-5", on=DAY_ANTHROPIC)
    with pytest.raises(error, match=message):
        opus.cost(normalize_usage({**OPUS, **extra}))


def test_openai_and_gemini_service_tiers() -> None:
    cat = PriceCatalog.default()
    sol = cat.lookup("gpt-6.1-sol", on=DAY_ANTHROPIC)
    base = {
        "object": "response",
        "usage": {
            "input_tokens": 1_000_000,
            "output_tokens": 0,
            "input_tokens_details": {"cached_tokens": 0},
        },
    }
    assert sol.cost(normalize_usage({**base, "service_tier": "default"})).total.amount == 2
    for tier in ("flex", "priority", "scale", "auto"):
        with pytest.raises(MissingRateError, match=tier):
            sol.cost(normalize_usage({**base, "service_tier": tier}))
    flash = cat.lookup("gemini-3.8-flash", on=DAY_ANTHROPIC)
    meta = {"promptTokenCount": 1_000_000, "candidatesTokenCount": 0}
    assert flash.cost(
        normalize_usage({"usageMetadata": {**meta, "serviceTier": "unspecified"}})
    ).total.amount == Decimal("0.75")
    with pytest.raises(MissingRateError, match="flex"):
        flash.cost(normalize_usage({"usageMetadata": {**meta, "serviceTier": "flex"}}))


def test_batch_flag_conflicts_with_reported_standard_tier() -> None:
    opus = PriceCatalog.default().lookup("claude-opus-5-5", on=DAY_ANTHROPIC)
    with pytest.raises(ValueError, match="batch=True"):
        opus.cost(normalize_usage({**OPUS, "service_tier": "standard"}), batch=True)


def test_geo_multiplier_not_on_per_request_and_validated() -> None:
    sonnet = PriceCatalog.default().lookup("claude-sonnet-5-5", on=DAY_ANTHROPIC)
    usage = normalize_usage(
        {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_input_tokens": 0,
            "inference_geo": "us",
            "server_tool_use": {"web_search_requests": 3},
        }
    )
    assert sonnet.cost(usage).total.amount == Decimal("0.03")
    with pytest.raises(ValueError, match="global"):
        synthetic_price("m", geo_multipliers={"global": Decimal("1.1")})
    with pytest.raises(ValueError, match="> 0"):
        synthetic_price("m", geo_multipliers={"us": Decimal(0)})
    with pytest.raises(MissingRateError, match="Fast-Mode"):
        synthetic_price("m").cost(normalize_usage({**OPUS, "speed": "fast"}))
    loaded = PriceCatalog.from_mapping(
        {
            "price": [
                {
                    "provider": "a",
                    "model": "b",
                    "currency": "USD",
                    "source": "s",
                    "retrieved": "2026-01-01",
                    "standard": {"input": 1, "output": 1},
                    "fast": {"input": 2, "output": 2},
                    "geo_multiplier": {"us": "1.1"},
                }
            ]
        }
    ).lookup("b", on=DAY_ANTHROPIC)
    assert loaded.fast is not None and loaded.geo_multipliers["us"] == Decimal("1.1")
