"""finops/tests/test_pricing.py — Token-Kostenrechnung.

Prüft die beiden häufigsten MESSFEHLER aus der Praxis:
  - Doppelzählung gecachter Token (inclusive vs. exclusive Buckets)
  - gestufte Preise pro Kontextlänge
"""

import math

from finops.pricing import (
    DEFAULT_PRICES,
    LocalTCOInputs,
    Price,
    PriceCatalog,
    UsageTier,
)
from finops.meter import CostMeter, normalize_usage
from finops.scope import Scope


def approx(a, b, tol=1e-9):
    assert abs(a - b) <= tol, f"{a} ≠ {b} (tol={tol})"


def test_gpt_4o_mini_basispreis():
    p = DEFAULT_PRICES["gpt-4o-mini"]
    # 1M input @ 0.15 + 1M output @ 0.60 = 0.75
    approx(p.cost(1_000_000, 1_000_000), 0.75)


def test_cached_wird_abgezogen_nicht_addiert():
    # OpenAI-Schema: prompt_tokens zählt gecachte Token mit.
    # 1M input, davon 300k cached (30% bei gpt-4o) -> 700k zum
    # Basispreis, 300k zum Cache-Preis.
    p = DEFAULT_PRICES["gpt-4o"]
    cost = p.cost(1_000_000, 0, cached_input_tokens=300_000)
    expected = (700_000 / 1e6 * 2.50) + (300_000 / 1e6 * 1.25)
    approx(cost, expected, tol=1e-9)
    # Gegen-Prüfung: naive Addition wäre überhöht
    naive = (1_000_000 / 1e6 * 2.50) + (300_000 / 1e6 * 1.25)
    assert cost < naive


def test_tiered_pricing_unter_grenze():
    p = DEFAULT_PRICES["claude-3.5-sonnet"]
    cost_low = p.cost(1000, 1000, context_tokens=100_000)
    approx(cost_low, 0.003 + 0.015, tol=1e-9)


def test_tiered_pricing_ueber_grenze():
    p = DEFAULT_PRICES["claude-3.5-sonnet"]
    cost_high = p.cost(1000, 1000, context_tokens=200_000)
    # Kasten 2: input 6, output 30 -> 0.006 + 0.030 = 0.036
    approx(cost_high, 0.036, tol=1e-9)
    # Vergleich mit unter-grenze: 0.018 (Kasten 1, input 3 / output 15).
    #  Kontextlänge über 128k kostet Faktor 2 — ein klarer Streitpunkt.
    cost_low = p.cost(1000, 1000, context_tokens=100_000)
    approx(cost_low, 0.018, tol=1e-9)
    assert cost_high > cost_low * 1.5


def test_lokales_modell_hat_zero_apicost():
    p = DEFAULT_PRICES["qwen3.6:35b"]
    assert p.local is True
    approx(p.cost(1_000_000, 1_000_000), 0.0, tol=1e-12)


def test_local_tco_rechner():
    t = LocalTCOInputs(gpu_hours=720, gpu_count=1, gpu_hour_cost=0.5,
                       host_cost=100, operator_cost=50)
    approx(t.monthly_cost(), 510.0, tol=1e-9)
    approx(t.per_inference_cost(50_000), 510.0 / 50_000, tol=1e-9)
    # 0 Inferenzen -> kein Crasch
    approx(t.per_inference_cost(0), 0.0, tol=1e-12)


def test_normalize_usage_inclusive_openai():
    # OpenAI-Schema: input_tokens ist inclusive, cached wird abgezogen.
    n = normalize_usage({"input_tokens": 1000, "output_tokens": 200,
                          "cached_tokens": 300})
    assert n["input_tokens"] == 700   # 1000 - 300
    assert n["output_tokens"] == 200
    assert n["cached_tokens"] == 300


def test_normalize_usage_exclusive_input_non_cached():
    # Anthropic-Konvention: Aufrufer übergibt input_non_cached direkt.
    # Keine Subtraktion: 700 bleibt 700.
    n = normalize_usage({"input_non_cached": 700, "output_tokens": 200,
                          "cached_tokens": 300})
    assert n["input_tokens"] == 700   # kein Abzug
    assert n["output_tokens"] == 200
    assert n["cached_tokens"] == 300


def test_normalize_usage_kein_cache_key_erkenn_t_input_non_cached():
    # input_non_cached darf NICHT als Cache-Key erkannt werden
    from finops.meter import _cache_key
    usage = {"input_non_cached": 700, "output_tokens": 200}
    assert _cache_key(usage) is None


def test_catalog_lehrt_doppelte_preise():
    cat = PriceCatalog.empty()
    cat.add(Price("m", 1.0, 1.0))
    try:
        cat.add(Price("m", 2.0, 2.0))
        assert False, "Doppelter Preis sollte fehlschlagen"
    except ValueError:
        pass


def test_catalog_neuer_preis_ok():
    cat = PriceCatalog.empty()
    cat.add(Price("m-a", 1.0, 1.0))
    cat.add(Price("m-b", 2.0, 2.0))
    assert cat.has("m-a") and cat.has("m-b")
    assert len(cat.prices) == 2


def test_reasoning_token_kommt_dazu():
    p = DEFAULT_PRICES["o3"]
    cost_no = p.cost(1000, 1000, reasoning_tokens=0)
    cost_yes = p.cost(1000, 1000, reasoning_tokens=500)
    assert cost_yes > cost_no
    # reasoning tokens sind 10 USD/1M (bei o3)
    approx(cost_yes - cost_no, 500 / 1e6 * 10.0, tol=1e-12)


def test_aggregation_unit_economics():
    from finops.pricing import CostAggregation
    a = CostAggregation()
    p = DEFAULT_PRICES["gpt-4o-mini"]
    a.add("gpt-4o-mini", p, input_tokens=1000, output_tokens=500)
    a.add("gpt-4o-mini", p, input_tokens=1000, output_tokens=500)
    ue = a.unit_economics()
    assert a.call_count == 2
    assert ue["unit_cost_per_call"] > 0
    assert abs(ue["unit_cost_per_1k"] - ue["unit_cost_per_call"] * 1000) < 1e-9


def test_catch_double_count_via_meter():
    """Ein inclusive-usage, der naiv addiert wird, würde den
    Cache-Teil doppelt zählen.  Der Meter macht es korrekt.

    gpt-4o (USD): 700k non-cached @ 2.50 + 300k cached @ 1.25
    = 1.75 + 0.375 = 2.125 USD.
    """
    meter = CostMeter()
    rec = meter.record_call("gpt-4o", {"input_tokens": 1_000_000,
                                        "output_tokens": 0,
                                        "cached_tokens": 300_000},
                            currency="USD")
    approx(rec.cost, 2.125, tol=1e-6)
    # Naiv wäre: 1M * 2.50 + 300k * 1.25 = 2.875 (doppelte Cache-Kosten)
    assert rec.cost < 2.875
