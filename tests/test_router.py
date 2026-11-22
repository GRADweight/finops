"""Router: fail-closed bei unbekannten Modellen und Angaben, Begründungen."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from conftest import DAY
from gradweight_finops import (
    FxError,
    FxRates,
    ModelProfile,
    Money,
    PriceCatalog,
    Residency,
    ResidencyPolicy,
    Router,
    RouteRequest,
    Sensitivity,
)

PROFILES = [
    ModelProfile(
        "m-gross",
        residency=Residency.US,
        max_sensitivity=Sensitivity.INTERNAL,
        quality={"zusammenfassung": 0.92},
        context_window=200_000,
    ),
    ModelProfile(
        "m-klein",
        residency=Residency.EU,
        max_sensitivity=Sensitivity.CONFIDENTIAL,
        quality={"zusammenfassung": 0.81},
        context_window=128_000,
    ),
    ModelProfile(
        "m-lokal",
        residency=Residency.CH,
        max_sensitivity=Sensitivity.STRICTLY_CONFIDENTIAL,
        quality={"zusammenfassung": 0.78},
        context_window=32_000,
    ),
    ModelProfile("m-chf", residency=None, max_sensitivity=Sensitivity.PUBLIC),
]


def req(sensitivity: Sensitivity, **kw: object) -> RouteRequest:
    base: dict[str, object] = {
        "task_class": "zusammenfassung",
        "sensitivity": sensitivity,
        "input_tokens": 2000,
        "expected_output_tokens": 500,
        "on": DAY,
    }
    base.update(kw)
    return RouteRequest(**base)  # type: ignore[arg-type]


@pytest.fixture
def router(test_catalog: PriceCatalog, fx: FxRates) -> Router:
    return Router(test_catalog, PROFILES, ResidencyPolicy.example(), fx=fx)


def test_unknown_model_with_confidential_data_is_denied(router: Router) -> None:
    # Früher: nicht konfigurierte Modelle durften standardmässig alles (fail-open).
    decision = router.route(req(Sensitivity.CONFIDENTIAL), candidates=["neues-modell"])
    assert decision.denied
    assert "kein Profil" in decision.candidates[0].reasons[0]
    assert "Abgelehnt" in decision.explain()


def test_unknown_model_public_only_if_policy_allows(
    test_catalog: PriceCatalog, fx: FxRates
) -> None:
    strict = Router(test_catalog, PROFILES, ResidencyPolicy.example(), fx=fx)
    assert strict.route(req(Sensitivity.PUBLIC), candidates=["neu"]).denied
    lenient_policy = ResidencyPolicy(
        ResidencyPolicy.example().allowed, allow_unprofiled_public=True
    )
    lenient = Router(test_catalog, PROFILES, lenient_policy, fx=fx)
    assert lenient.route(req(Sensitivity.PUBLIC), candidates=["neu"]).chosen == "neu"
    assert lenient.route(req(Sensitivity.INTERNAL), candidates=["neu"]).denied


def test_strictly_confidential_only_ch(router: Router) -> None:
    d = router.route(req(Sensitivity.STRICTLY_CONFIDENTIAL))
    assert d.chosen == "m-lokal"
    reasons = {c.model: c.reasons for c in d.candidates}
    assert any("Standort US" in r for r in reasons["m-gross"])
    assert any("Datenstandort unbekannt" in r for r in reasons["m-chf"])


def test_cheapest_eligible_wins(router: Router) -> None:
    d = router.route(req(Sensitivity.INTERNAL))
    assert d.chosen == "m-lokal"  # Preis 0
    d = router.route(req(Sensitivity.INTERNAL), candidates=["m-gross", "m-klein"])
    assert d.chosen == "m-klein"


def test_quality_requirement(router: Router) -> None:
    d = router.route(req(Sensitivity.INTERNAL, min_quality=0.9))
    assert d.chosen == "m-gross"
    no_measure = router.route(req(Sensitivity.PUBLIC, task_class="code", min_quality=0.5))
    assert no_measure.denied
    assert all(
        "keine Qualitätsmessung" in " ".join(c.reasons) or "unbekannt" in " ".join(c.reasons)
        for c in no_measure.candidates
    )


def test_cost_cap_and_context(router: Router) -> None:
    cap = Money(Decimal("0.0001"), "CHF")
    d = router.route(req(Sensitivity.INTERNAL, max_cost=cap), candidates=["m-gross", "m-klein"])
    assert d.denied
    assert any("Obergrenze" in r for c in d.candidates for r in c.reasons)
    usd_cap = Money(Decimal("1"), "USD")
    assert (
        router.route(req(Sensitivity.INTERNAL, max_cost=usd_cap), candidates=["m-klein"]).chosen
        == "m-klein"
    )
    big = router.route(req(Sensitivity.INTERNAL, input_tokens=300_000), candidates=["m-gross"])
    assert big.denied and "Fenster" in big.explain()


def test_missing_price_is_rejection_not_crash(test_catalog: PriceCatalog, fx: FxRates) -> None:
    profile = ModelProfile(
        "ohne-preis", residency=Residency.CH, max_sensitivity=Sensitivity.INTERNAL
    )
    r = Router(test_catalog, [profile], ResidencyPolicy.example(), fx=fx)
    d = r.route(req(Sensitivity.INTERNAL))
    assert d.denied and "Kosten nicht bestimmbar" in d.explain()


def test_router_without_fx(test_catalog: PriceCatalog) -> None:
    r = Router(test_catalog, PROFILES, ResidencyPolicy.example())
    d = r.route(req(Sensitivity.INTERNAL), candidates=["m-gross"])
    assert d.denied and "fx fehlt" in d.explain()
    chf_profile = [
        ModelProfile("m-chf", residency=Residency.CH, max_sensitivity=Sensitivity.INTERNAL)
    ]
    r2 = Router(test_catalog, chf_profile, ResidencyPolicy.example())
    with pytest.raises(FxError):
        r2.route(req(Sensitivity.INTERNAL, max_cost=Money(Decimal(1), "USD")))


def test_validation() -> None:
    with pytest.raises(ValueError, match="Qualität"):
        ModelProfile("x", quality={"a": 1.5})
    with pytest.raises(ValueError, match="negativ"):
        req(Sensitivity.PUBLIC, input_tokens=-1)
    with pytest.raises(ValueError, match="min_quality"):
        req(Sensitivity.PUBLIC, min_quality=2.0)
    with pytest.raises(ValueError, match="doppelt"):
        Router(PriceCatalog([]), [ModelProfile("a"), ModelProfile("a")], ResidencyPolicy.example())
    assert ResidencyPolicy({}).permits(Sensitivity.PUBLIC, Residency.CH) is False


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("vertraulich", Sensitivity.CONFIDENTIAL),
        ("streng vertraulich", Sensitivity.STRICTLY_CONFIDENTIAL),
        ("öffentlich", Sensitivity.PUBLIC),
        ("INTERNAL", Sensitivity.INTERNAL),
        (2, Sensitivity.CONFIDENTIAL),
        (Sensitivity.PUBLIC, Sensitivity.PUBLIC),
    ],
)
def test_sensitivity_parse(text: str | int | Sensitivity, level: Sensitivity) -> None:
    assert Sensitivity.parse(text) is level
    assert level.label


def test_sensitivity_parse_unknown() -> None:
    with pytest.raises(ValueError, match="Schutzstufe"):
        Sensitivity.parse("geheim")


def test_explain_lists_every_candidate(router: Router) -> None:
    d = router.route(req(Sensitivity.CONFIDENTIAL))
    text = d.explain()
    for p in PROFILES:
        assert p.model in text
    assert d.chosen == "m-lokal"
    assert date(2026, 10, 20) == d.request.on


def test_unknown_context_window_is_rejected(test_catalog: PriceCatalog, fx: FxRates) -> None:
    # Früher: fehlendes context_window wurde zugelassen (50 Mio. Token -> «Gewählt»).
    profile = ModelProfile("m-klein", residency=Residency.CH, max_sensitivity=Sensitivity.INTERNAL)
    r = Router(test_catalog, [profile], ResidencyPolicy.example(), fx=fx)
    d = r.route(req(Sensitivity.PUBLIC, input_tokens=50_000_000))
    assert d.denied
    assert "Kontextfenster unbekannt" in d.explain()
    known = ModelProfile(
        "m-klein", residency=Residency.CH, max_sensitivity=Sensitivity.INTERNAL, context_window=1000
    )
    r2 = Router(test_catalog, [known], ResidencyPolicy.example(), fx=fx)
    assert (
        r2.route(req(Sensitivity.PUBLIC, input_tokens=100, expected_output_tokens=100)).chosen
        == "m-klein"
    )
