"""finops/tests/test_routing.py — Modell-Router (fail-loud).

Prüft die vier Faktoren Qualität / DSG / Budget / Kontext und
dass der Router im Zweifel blockt, nicht *durchlässt*.
"""

from finops.router import ModelRouter, standard_router
from finops.pricing import Price, PriceCatalog


def _router():
    return standard_router()


def test_router_cheapest_qualified():
    d = _router().route(0.85, "low", 10.0, 1000)
    assert d.chosen == "m-local"     # local ist günstigster (0.0)
    assert d.quality_meet is True
    assert d.budget_met is True


def test_router_quality_gate_blocks():
    # 0.99 erreicht kein Modell (max 0.95) -> fail-loud
    d = _router().route(0.99, "low", 10.0, 1000)
    assert d.chosen is None
    assert d.quality_meet is False


def test_router_dsg_blocks_cloud():
    # Nur m-local erlaub high-Daten (sens_max=high).  quality 0.85
    # mit sens high: nur m-local qualifiziert
    d = _router().route(0.85, "high", 10.0, 1000)
    assert d.chosen == "m-local"
    # m-mid/m-cheap/m-big haben sens_max=medium (nicht high)
    assert d.chosen != "m-cheap"
    assert d.chosen != "m-mid"
    assert d.chosen != "m-big"


def test_router_budget_gate_blocks():
    # m-big kostet 0.025 bei context=1000; Budget 1e-6 -> fail-loud
    d = _router().route(0.93, "low", 1e-6, 1000)
    assert d.chosen is None
    assert d.quality_meet is True        # Qualifikation OK
    assert d.budget_met is False         # aber Budget blockiert
    assert d.sensitivity_met is True


def test_router_mbig_qualifies():
    # quality>=0.93 sens=low: nur m-big (0.95)
    d = _router().route(0.93, "low", 10.0, 1000)
    assert d.chosen == "m-big"
    assert d.quality_meet is True


def test_router_audit_ist_nicht_leer():
    d = _router().route(0.85, "low", 10.0, 1000)
    audit = d.audit()
    assert "chosen" in audit and "cost" in audit
    # mindestens einer der Gründe ist gesetzt
    assert len(d.reasons) >= 1


def test_router_kandidaten_sind_erfasst():
    d = _router().route(0.85, "low", 10.0, 1000)
    # Router prüft alle Modelle aus quality_targets
    seen_names = {c.model for c in d.candidates_seen}
    assert {"m-cheap", "m-mid", "m-big", "m-local"} <= seen_names


def test_router_latency_block():
    # Wenn alle Modelle über dem Latenz-Budget liegen -> fail-loud
    router = ModelRouter(
        PriceCatalog([Price("m", 1.0, 1.0)]),
        quality_targets={"m": 0.9},
        latency_budget_s=0.0001,
    )
    d = router.route(0.8, "low", 10.0, 1000)
    assert d.chosen is None
