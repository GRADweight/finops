"""finops.router — Kostenoptimales Modell-Routing.

Der Router ist der einzige Baustein in diesem Paket, der eine
*Entscheidung* trifft — und er trifft sie transparent: `route()` gibt
nicht nur die Entscheidung, sondern die Begründung (was geprüft wurde,
welche Schwellenwerte, welches Modell, welcher Preis, welches Modell in
Falloff-Fall).  Das ist `fail-loud`: bei unentscheidbarem Routing blockt
der Router, nicht *durchlässt*.

Vier Faktoren steuern:
  1. Qualitätsziel  — welche Minimal-Qualität wird verlangt (0..1)
  2. Budget         — maximaler Kostenpunkt pro Aufruf
  3. Daten-Sensitivität (sensitivity) — "high" = kein Cloud-LLM
  4. Kontextgröße   — bestimmt den Preis-Kasten (s. pricing.UsageTier)

Wählen heisst: das günstigste Modell, das *alle* vier Faktoren erfüllt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

from .pricing import Price, PriceCatalog


SENSITIVITY_LABELS = ("low", "medium", "high")


@dataclass(frozen=True)
class RouteCandidate:
    """Ein Kandidat im Routing-Kandidaten-Platz.

    Attribut:
      model        : Modellname
      quality      : erwartete Qualität 0..1
      sensitivity_max: höchste DSG-Sensitivität, die dieses Modell
                       verarbeiten darf (low/medium/high)
      latency_s    : erwartete Antwortzeit in Sekunden
      cost_per_call: geschätzter Kostenpunkt pro Aufruf bei
                     `context_tokens` Token Kontext
      reason       : Begründung, warum der Router diesen Kandidaten
                     betrachtet (für Audit-Trail)
    """
    model: str
    quality: float
    sensitivity_max: str
    latency_s: float
    cost_per_call: float
    reason: str = ""


@dataclass
class RouteDecision:
    """Ergebnis eines Routings.

    Attribut:
      chosen            : gewähltes Modell oder None (fail-loud)
      quality_meet      : ob Qualitätsziel erfüllt wurde
      budget_met        : ob Budget gehalten wurde
      sensitivity_met   : ob DSG-Sensibilität respektiert wurde
      candidates_seen   : alle Kandidaten, die geprüft wurden (Audit)
      reasons           : pro-Kandidat: warum gewählt oder verworfen
    """
    chosen: Optional[str]
    quality_meet: bool
    budget_met: bool
    sensitivity_met: bool
    candidates_seen: List[RouteCandidate]
    reasons: List[str] = field(default_factory=list)

    def audit(self) -> str:
        """Menschlich lesbarer Audit-String."""
        lines = [f"chosen: {self.chosen}", f"quality_meet: {self.quality_meet}",
                 f"budget_met: {self.budget_met}",
                 f"sensitivity_met: {self.sensitivity_met}"]
        for reason in self.reasons:
            lines.append(f"  {reason}")
        return "\n".join(lines)


class ModelRouter:
    """Selektiert das günstigste Modell, das Zielwert, Budget und
    Sensitivität erfüllt."""

    def __init__(
        self,
        catalog: PriceCatalog,
        quality_targets: dict,
        sensitivity_allowed: Optional[dict] = None,
        latency_budget_s: Optional[float] = None,
    ) -> None:
        """
        Args:
          catalog:            Preis-Katals (finops.pricing)
          quality_targets:    name -> erwartete Qualität 0..1.  Nur Modelle,
                              die in diesem Dictionary stehen, werden
                              berücksichtigt (detaillierte Qualität ist
                              eine Messung, nicht eine Behauptung).
          sensitivity_allowed: optional name -> maximale DSG-Sensitivität,
                              die dieses Modell verarbeitet darf (Default:
                              "high" für alle, das heisst: alle Modelle
                              dürfen alle Daten).
          latency_budget_s:   maximale Antwortzeit; Modelle, die länger
                              dauern, werden verworfen.
        """
        self.catalog = catalog
        self.quality_targets = quality_targets
        self.sensitivity_allowed = sensitivity_allowed or {}
        self.latency_budget_s = latency_budget_s

    def _candidate(self, name: str, context_tokens: int,
                   sensitivity_requested: str) -> Optional[RouteCandidate]:
        if name not in self.quality_targets:
            return None
        quality = self.quality_targets[name]
        price = self.catalog.lookup(name)
        cost = price.cost(context_tokens, context_tokens,
                          context_tokens=context_tokens)
        max_sens = self.sensitivity_allowed.get(name, "high")
        lat = float(self._latency_for(name, price))
        return RouteCandidate(
            model=name,
            quality=quality,
            sensitivity_max=max_sens,
            latency_s=lat,
            cost_per_call=cost,
            reason="erreichbar" if cost > 0 or price.local else "lokales Modell (API-Rechnung=0)",
        )

    def _latency_for(self, name: str, price: Price) -> float:
        if price.local:
            return 1.5  # Ollama-typisch; konfigurierbar
        return 1.0     # API-Mittelwert; konfigurierbar

    def route(
        self,
        quality_required: float,
        sensitivity_requested: str,
        budget_per_call: float,
        context_tokens: int,
    ) -> RouteDecision:
        """Wählt den Kandidaten mit niedrigstem Kostenpunkt, der alle
        drei Faktoren erfüllt (Qualität, Budget, DSG).

        Fail-Loud:
          - Kein Kandidat mit Qualität >= quality_required: chosen=None
            und quality_meet=False.
          - Alle verbleibenden Kandidaten über Budget: chosen=None und
            budget_met=False.
        """
        reasons: List[str] = []
        candidates: List[RouteCandidate] = []
        for name in sorted(self.quality_targets):
            cand = self._candidate(name, context_tokens, sensitivity_requested)
            if cand is None:
                continue
            candidates.append(cand)

        # Phase 1: Qualität
        qualified = [c for c in candidates
                     if c.quality >= quality_required]
        if not qualified:
            reasons.append(
                f"kein Kandidat mit quality >= {quality_required} "
                f"(beste Quality: {max((c.quality for c in candidates), default=0)})"
            )
            return RouteDecision(
                chosen=None, quality_meet=False, budget_met=False,
                sensitivity_met=False,
                candidates_seen=candidates, reasons=reasons)

        # Phase 2: DSG-Sensitivität (high = keine Cloud)
        sens_ok = [c for c in qualified
                   if _sensitivity_ok(c.sensitivity_max, sensitivity_requested)]
        if not sens_ok:
            reasons.append(
                f"kein Kandidat mit DSG-Sens. '{sensitivity_requested}': "
                f"maximal erlaubte Sens. von qualifizierten Modellen = "
                f"{max((c.sensitivity_max for c in qualified), default='low')}"
            )
            return RouteDecision(
                chosen=None, quality_meet=True, budget_met=False,
                sensitivity_met=False,
                candidates_seen=candidates, reasons=reasons)

        # Phase 3: Latenz-Budget (falls gesetzt)
        lat_ok = sens_ok
        if self.latency_budget_s is not None:
            lat_ok = [c for c in sens_ok if c.latency_s <= self.latency_budget_s]
            if not lat_ok:
                reasons.append(
                    f"kein Kandidat unter Latenz-Budget {self.latency_budget_s}s"
                )
                return RouteDecision(
                    chosen=None, quality_meet=True, budget_met=False,
                    sensitivity_met=False,
                    candidates_seen=candidates, reasons=reasons)

        # Phase 4: Budget (kostengünstig zuerst)
        within = [c for c in lat_ok if c.cost_per_call <= budget_per_call]
        if not within:
            reasons.append(
                f"kein Kandidat unter Budget {budget_per_call} USD "
                f"(günstigste: {min(c.cost_per_call for c in lat_ok):.6f})"
            )
        if within:
            chosen = min(within, key=lambda c: c.cost_per_call)
            reasons.append(
                f"'{chosen.model}' gewählt: quality={chosen.quality}, "
                f"cost={chosen.cost_per_call:.6f} USD, "
                f"DSG max={chosen.sensitivity_max}, "
                f"latency={chosen.latency_s}s"
            )
            return RouteDecision(
                chosen=chosen.model,
                quality_meet=True, budget_met=True,
                sensitivity_met=True,
                candidates_seen=candidates, reasons=reasons)

        return RouteDecision(
            chosen=None, quality_meet=True, budget_met=False,
            sensitivity_met=True,
            candidates_seen=candidates, reasons=reasons)


def _sensitivity_ok(max_for_model: str, requested: str) -> bool:
    return SENSITIVITY_LABELS.index(max_for_model) >= \
        SENSITIVITY_LABELS.index(requested)


# ---------------------------------------------------------------------------
# Standard-Szenario fuer die FinOps-Bench
# ---------------------------------------------------------------------------

# Vier synthetische Modelle mit exakten Preisen (USD/1M).  Kostenpunkt
# bei context=1000 Token = 1000/1e6 * (input+output) = 0.001 * Summe.
#   m-cheap  -> 0.001  (sens low,    Qualitaet 0.80)
#   m-mid    -> 0.005  (sens medium, Qualitaet 0.88)
#   m-big    -> 0.025  (sens medium, Qualitaet 0.95)
#   m-local  -> 0.000  (sens high,   Qualitaet 0.88,  lokales Modell)
def standard_router() -> ModelRouter:
    """Baut den Router fuer die Bench (r-01..r-05).  Deterministisch,
    null-Abhaengigkeit von DEFAULT_PRICES."""
    cat = PriceCatalog.empty()
    cat.add(Price("m-cheap", 0.5, 0.5))
    cat.add(Price("m-mid", 2.5, 2.5))
    cat.add(Price("m-big", 12.5, 12.5))
    cat.add(Price("m-local", 0.0, 0.0, local=True))
    quality_targets = {
        "m-cheap": 0.80, "m-mid": 0.88, "m-big": 0.95, "m-local": 0.88,
    }
    sensitivity_allowed = {
        "m-cheap": "low", "m-mid": "medium", "m-big": "medium", "m-local": "high",
    }
    return ModelRouter(cat, quality_targets, sensitivity_allowed,
                       latency_budget_s=None)
