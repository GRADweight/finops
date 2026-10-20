"""finops.showback — Kostenzuordnung pro Team / Scope / Use-Case.

Showback ist der *erste* Schritt: Sichtbarkeit ohne sofortige
Chargeback.  Die FinOps Foundation 2025 sagt: "Start with visibility
and showback.  Show each product team its LLM spend"
(s. docs/finops-framework.md).  Showback heisst: jedem Scope sein
Konto zeigen, ohne ihn sofort zu belasten.  Chargeback kommt später,
wenn die Zahlen Vertrauen haben.

Zwei Ausprägungen:
  ShowbackReport     : ein Report für einen Empfänger (Team / Scope)
  chargeback_split   : Split eines gemeinsamen Scopes auf Nutzer
                       nach Token-Quote (z. B. 4 Nutzer teilen
                       sich ein Shared-Inference-Endpunkt)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class ShowbackReport:
    """Ein Report für einen Team oder Scope.

    Attribut:
      name        : Empfängername (z. B. "Team: AI-CX")
      total       : Kosten der Periode
      by_model    : Modell -> Kosten
      by_use_case : Use-Case -> Kosten
      trend       : Trend zu Vorperiode (+/- %)
      alert       : optionaler Alert-Text (falls über Budget)
    """
    name: str
    total: float
    by_model: Dict[str, float] = field(default_factory=dict)
    by_use_case: Dict[str, float] = field(default_factory=dict)
    trend: float = 0.0
    alert: str = ""

    def as_text(self) -> str:
        lines = [f"Showback — {self.name}"]
        lines.append(f"  Total: {self.total:.2f}")
        if self.by_use_case:
            lines.append("  pro Use-Case:")
            for k, v in sorted(self.by_use_case.items()):
                lines.append(f"    {k}: {v:.2f}")
        if self.by_model:
            lines.append("  pro Modell:")
            for k, v in sorted(self.by_model.items()):
                lines.append(f"    {k}: {v:.2f}")
        if self.trend:
            sign = "+" if self.trend > 0 else ""
            lines.append(f"  Trend: {sign}{self.trend*100:.1f}% ggü. Vorperiode")
        if self.alert:
            lines.append(f"  ALERT: {self.alert}")
        return "\n".join(lines)


def chargeback_split(total: float, shares: Dict[str, float]) -> Dict[str, float]:
    """Teilt `total` auf mehrere Parteien nach `shares`.

    `shares`: {name: Anteil}.  Anteile werden normalisiert, damit
    sie 1.0 ergeben (falls sie es nicht schon).  Jeder bekommt
    den prozentualen Anteil von Total.

    Beispiel:
      chargeback_split(100.0, {"A": 2, "B": 1, "C": 1})
      → {"A": 50.0, "B": 25.0, "C": 25.0}
    """
    if total == 0:
        return {name: 0.0 for name in shares}
    denom = sum(shares.values())
    if denom <= 0:
        n = len(shares)
        return {name: total / n for name in shares}
    return {name: total * (w / denom) for name, w in shares.items()}


def showback_by_scope(
    meter, scopes: List,
) -> List[ShowbackReport]:
    """Baute pro Scope einen Showback-Report aus einem `CostMeter`.

    `meter.by_scope` liefert Scope-Name -> Kosten.  Jeder Scope
    bekommt einen Report.  `trend` bleibt 0, wenn kein Vorreport
    existiert.  `alert` wird gesetzt, falls der Scope über dem
    Budget ist.
    """
    reports: List[ShowbackReport] = []
    by_scope = getattr(meter, "by_scope", {})
    for sc in scopes:
        total = by_scope.get(sc.name, 0.0)
        alert = ""
        if total > sc.budget:
            alert = f"über Budget um {total - sc.budget:.2f} "
        reports.append(ShowbackReport(
            name=sc.name,
            total=total,
            alert=alert,
        ))
    return reports
