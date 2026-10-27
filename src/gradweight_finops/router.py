"""Modellwahl nach Schutzstufe, Datenstandort, Qualität und Kosten (fail-closed).

Ein Modell ist für eine Anfrage nur zulässig, wenn **alle** Prüfungen
positiv ausfallen. Fehlende Angaben gelten als Ablehnung:

1. Profil vorhanden (unbekanntes Modell: abgelehnt).
2. Datenstandort bekannt und für die Schutzstufe erlaubt (`ResidencyPolicy`).
3. Freigabe bekannt und mindestens so hoch wie die Schutzstufe
   (z. B. Auftragsbearbeitungsvertrag vorhanden).
4. Qualität für die Aufgabenklasse gemessen und >= Mindestwert (falls verlangt).
5. Kontextfenster bekannt und ausreichend.
6. Preis im Katalog vorhanden; geschätzte Kosten <= Kostenobergrenze.

Unter den zulässigen Modellen gewinnt das günstigste. Jede Entscheidung
enthält die Begründung für jeden Kandidaten. Die Kostenschätzung rechnet
`input_tokens` zum Input-Preis und `expected_output_tokens` zum Output-Preis,
ohne Cache-Effekte.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType

from .classification import Residency, Sensitivity
from .fx import FxError, FxRates
from .money import Money, check_currency
from .pricing import MissingRateError, PriceCatalog, UnknownModelError
from .usage import Usage, UsageFormat

__all__ = [
    "CandidateResult",
    "ModelProfile",
    "ResidencyPolicy",
    "RouteDecision",
    "RouteRequest",
    "Router",
]


@dataclass(frozen=True)
class ModelProfile:
    """Was über ein Modell bekannt ist. `None` heisst «unbekannt» und führt zur Ablehnung."""

    model: str
    provider: str | None = None
    residency: Residency | None = None
    max_sensitivity: Sensitivity | None = None
    quality: Mapping[str, float] = field(default_factory=dict)
    context_window: int | None = None

    def __post_init__(self) -> None:
        for task, score in self.quality.items():
            if not 0.0 <= score <= 1.0:
                raise ValueError(f"{self.model}: Qualität für {task!r} muss in [0, 1] liegen")
        object.__setattr__(self, "quality", MappingProxyType(dict(self.quality)))


@dataclass(frozen=True)
class ResidencyPolicy:
    """Erlaubte Datenstandorte je Schutzstufe. Fehlt eine Stufe, ist nichts erlaubt."""

    allowed: Mapping[Sensitivity, frozenset[Residency]]
    allow_unprofiled_public: bool = False

    def permits(self, sensitivity: Sensitivity, residency: Residency) -> bool:
        return residency in self.allowed.get(sensitivity, frozenset())

    @classmethod
    def example(cls) -> ResidencyPolicy:
        """Beispielpolitik zur Illustration, keine Rechtsberatung:
        öffentlich/intern: CH, EU, US; vertraulich: CH, EU; streng vertraulich: CH."""
        all_regions = frozenset(Residency)
        return cls(
            allowed={
                Sensitivity.PUBLIC: all_regions,
                Sensitivity.INTERNAL: all_regions,
                Sensitivity.CONFIDENTIAL: frozenset({Residency.CH, Residency.EU}),
                Sensitivity.STRICTLY_CONFIDENTIAL: frozenset({Residency.CH}),
            }
        )


@dataclass(frozen=True)
class RouteRequest:
    task_class: str
    sensitivity: Sensitivity
    input_tokens: int
    expected_output_tokens: int
    on: date
    min_quality: float | None = None
    max_cost: Money | None = None

    def __post_init__(self) -> None:
        if self.input_tokens < 0 or self.expected_output_tokens < 0:
            raise ValueError("Token-Schätzungen dürfen nicht negativ sein")
        if self.min_quality is not None and not 0.0 <= self.min_quality <= 1.0:
            raise ValueError("min_quality muss in [0, 1] liegen")


@dataclass(frozen=True)
class CandidateResult:
    model: str
    eligible: bool
    reasons: tuple[str, ...]
    estimated_cost: Money | None


@dataclass(frozen=True)
class RouteDecision:
    chosen: str | None
    request: RouteRequest
    candidates: tuple[CandidateResult, ...]
    reason: str

    @property
    def denied(self) -> bool:
        return self.chosen is None

    def explain(self) -> str:
        lines = [self.reason]
        for c in self.candidates:
            mark = "zulässig" if c.eligible else "abgelehnt"
            cost = f", geschätzt {c.estimated_cost}" if c.estimated_cost is not None else ""
            lines.append(f"- {c.model}: {mark}{cost}: {'; '.join(c.reasons)}")
        return "\n".join(lines)


class Router:
    """Wählt das günstigste zulässige Modell; ohne zulässiges Modell: Ablehnung."""

    def __init__(
        self,
        catalog: PriceCatalog,
        profiles: Iterable[ModelProfile],
        policy: ResidencyPolicy,
        *,
        currency: str = "CHF",
        fx: FxRates | None = None,
    ) -> None:
        self.catalog = catalog
        self.policy = policy
        self.currency = check_currency(currency)
        self.fx = fx
        self._profiles: dict[str, ModelProfile] = {}
        for p in profiles:
            if p.model in self._profiles:
                raise ValueError(f"Profil für {p.model!r} doppelt")
            self._profiles[p.model] = p

    def _estimate(self, profile: ModelProfile, req: RouteRequest) -> Money:
        price = self.catalog.lookup(profile.model, on=req.on, provider=profile.provider)
        usage = Usage(
            format=UsageFormat.OPENAI_CHAT,
            input_uncached=req.input_tokens,
            output=req.expected_output_tokens,
        )
        total = price.cost(usage).total
        if total.currency == self.currency:
            return total
        if self.fx is None:
            raise FxError(f"Preis in {total.currency}, Router rechnet in {self.currency}: fx fehlt")
        return self.fx.convert(total, self.currency)

    def evaluate(self, model: str, req: RouteRequest) -> CandidateResult:
        """Prüft ein einzelnes Modell gegen die Anfrage (alle Gründe, nicht nur der erste)."""
        profile = self._profiles.get(model)
        if profile is None:
            if req.sensitivity is Sensitivity.PUBLIC and self.policy.allow_unprofiled_public:
                return CandidateResult(
                    model, True, ("kein Profil, für öffentliche Daten zugelassen",), None
                )
            return CandidateResult(
                model, False, ("kein Profil: Standort und Freigabe unbekannt",), None
            )
        reasons: list[str] = []
        ok = True
        stufe = req.sensitivity.label
        if profile.residency is None:
            ok = False
            reasons.append("Datenstandort unbekannt")
        elif not self.policy.permits(req.sensitivity, profile.residency):
            ok = False
            reasons.append(f"Standort {profile.residency.value} für «{stufe}» nicht erlaubt")
        else:
            reasons.append(f"Standort {profile.residency.value} erlaubt")
        if profile.max_sensitivity is None:
            ok = False
            reasons.append("Freigabe-Stufe unbekannt")
        elif profile.max_sensitivity < req.sensitivity:
            ok = False
            reasons.append(f"freigegeben nur bis «{profile.max_sensitivity.label}»")
        else:
            reasons.append(f"freigegeben bis «{profile.max_sensitivity.label}»")
        if req.min_quality is not None:
            score = profile.quality.get(req.task_class)
            if score is None:
                ok = False
                reasons.append(f"keine Qualitätsmessung für {req.task_class!r}")
            elif score < req.min_quality:
                ok = False
                reasons.append(f"Qualität {score:.2f} < {req.min_quality:.2f}")
            else:
                reasons.append(f"Qualität {score:.2f} >= {req.min_quality:.2f}")
        needed = req.input_tokens + req.expected_output_tokens
        if profile.context_window is None:
            ok = False
            reasons.append("Kontextfenster unbekannt")
        elif needed > profile.context_window:
            ok = False
            reasons.append(f"Kontext {needed} > Fenster {profile.context_window}")
        cost: Money | None = None
        try:
            cost = self._estimate(profile, req)
        except (UnknownModelError, MissingRateError, FxError) as exc:
            ok = False
            reasons.append(f"Kosten nicht bestimmbar: {exc}")
        if cost is not None and req.max_cost is not None:
            limit = req.max_cost
            if limit.currency != cost.currency:
                if self.fx is None:
                    raise FxError("max_cost in anderer Währung und keine FxRates")
                limit = self.fx.convert(limit, cost.currency)
            if cost.amount > limit.amount:
                ok = False
                reasons.append(f"Kosten {cost} > Obergrenze {req.max_cost}")
        return CandidateResult(model, ok, tuple(reasons), cost)

    def route(self, req: RouteRequest, *, candidates: Iterable[str] | None = None) -> RouteDecision:
        """Wählt unter `candidates` (Standard: alle Profile) das günstigste zulässige Modell."""
        names = list(candidates) if candidates is not None else sorted(self._profiles)
        results = tuple(self.evaluate(name, req) for name in names)
        eligible = [r for r in results if r.eligible]
        if not eligible:
            return RouteDecision(
                None,
                req,
                results,
                f"Abgelehnt: kein zulässiges Modell für «{req.sensitivity.label}»",
            )

        def sort_key(r: CandidateResult) -> tuple[int, object, float, str]:
            quality = (
                self._profiles[r.model].quality.get(req.task_class, 0.0)
                if r.model in self._profiles
                else 0.0
            )
            if r.estimated_cost is None:
                return (1, 0, -quality, r.model)
            return (0, r.estimated_cost.amount, -quality, r.model)

        best = min(eligible, key=sort_key)
        return RouteDecision(
            best.model, req, results, f"Gewählt: {best.model} (günstigstes zulässiges Modell)"
        )
