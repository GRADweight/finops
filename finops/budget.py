"""finops.budget — Budgetierung, Warnschwellen, Operate-Schleife.

Die drei Phasen des FinOps-Frameworks (Inform, Optimize, Operate) fliessen
als Schwellen in einen einzigen Baustein: `Budget` hält ein Budget, einen
Verbrauch und gibt Alerts.  Alerts fallen *vor* Monatsende, nicht danach.

Zwei Schwellenarten:
  1. Warnung (warning)   : 0..1, Standard 0.8
  2. Block (threshold)   : 0..1, Standard 1.0  — darüber wird blockiert
    (fail-loud, nicht *durchlassen* — s. docs/finops-framework.md).

Die Schwellen werden pro Budget gesetzt, nicht global. Ein Budget für
"RAG-Innerdienst" und eines für "Fine-Tuning" können verschiedene
Schwellen haben (Fine-Tuning heisst: teurerer Burst, toleriertere Schwelle).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional
from enum import Enum


class AlertLevel(Enum):
    OK = "ok"
    WARNING = "warning"
    THRESHOLD = "threshold"


@dataclass(frozen=True)
class Alert:
    level: AlertLevel
    budget_name: str
    message: str
    ratio: float
    remaining: float


@dataclass
class Budget:
    """Ein Budget für einen Scope.

    Attribut:
      name            : z. B. "RAG-Innerdienst-September"
      total           : Budget in CHF (oder USD; die Einheit ist
                        eine Vereinbarung, nicht eine Norm)
      currency        : CHF | USD | EUR
      warning_ratio   : ab welchem Anteil gewarnt wird (Default 0.8)
      threshold_ratio : ab welchem Anteil blockiert wird (Default 1.0)
      spent           : aktueller Verbrauch
      events          : Alerts, die ausgelöst wurden
    """
    name: str
    total: float
    currency: str = "CHF"
    warning_ratio: float = 0.8
    threshold_ratio: float = 1.0
    spent: float = 0.0
    events: List[Alert] = field(default_factory=list)

    def record(self, amount: float) -> Alert:
        """Bucht eine Ausgabe — und gibt den aktuellen Alert-Status."""
        self.spent += amount
        ratio = self.spent / self.total if self.total > 0 else 0.0
        remaining = self.total - self.spent
        if ratio >= self.threshold_ratio:
            level = AlertLevel.THRESHOLD
            msg = f"BUDGET '{self.name}' blockiert: {ratio*100:.1f}% " \
                  f"({self.spent:.2f} {self.currency} / {self.total:.2f})"
        elif ratio >= self.warning_ratio:
            level = AlertLevel.WARNING
            msg = f"Budget warn: '{self.name}' — {ratio*100:.1f}% " \
                  f"verbraucht ({remaining:.2f} {self.currency} übrig)"
        else:
            level = AlertLevel.OK
            msg = f"OK: '{self.name}' {ratio*100:.1f}%"
        alert = Alert(level=level, budget_name=self.name, message=msg,
                      ratio=ratio, remaining=remaining)
        self.events.append(alert)
        return alert

    @property
    def ratio(self) -> float:
        return self.spent / self.total if self.total > 0 else 0.0

    @property
    def remaining(self) -> float:
        return self.total - self.spent

    def is_blocked(self) -> bool:
        return self.ratio >= self.threshold_ratio

    def is_warning(self) -> bool:
        return self.ratio >= self.warning_ratio and not self.is_blocked()

    def audit(self) -> str:
        lvl = "BLOCK" if self.is_blocked() else \
              "WARN"  if self.is_warning() else "OK"
        return (f"[{lvl}] {self.name} — {self.spent:.2f} / "
                f"{self.total:.2f} {self.currency} "
                f"({self.ratio*100:.1f}%), {self.remaining:.2f} übrig")


class BudgetRegistry:
    """Mehrere Budgets, ein Zugriff.  Pro Scope ein Budget.

    `record` bucht in ein bestimmtes Budget und gibt den Alert zurück.
    `all_alerts` liefert den Status aller Budgets — für den Wochenbericht.
    """
    def __init__(self) -> None:
        self._budgets: dict[str, Budget] = {}

    def add(self, budget: Budget) -> "BudgetRegistry":
        if budget.name in self._budgets:
            raise ValueError(f"Budget {budget.name!r} existiert bereits")
        self._budgets[budget.name] = budget
        return self

    def get(self, name: str) -> Budget:
        return self._budgets[name]

    def record(self, name: str, amount: float) -> Alert:
        return self._budgets[name].record(amount)

    def all_alerts(self) -> List[Alert]:
        seen = set()
        out: List[Alert] = []
        for b in self._budgets.values():
            last = b.events[-1] if b.events else None
            if last is not None and id(last) not in seen:
                seen.add(id(last))
                out.append(last)
        return out

    def summary(self) -> str:
        lines = []
        for b in self._budgets.values():
            lines.append(b.audit())
        return "\n".join(lines)

    def __len__(self) -> int:
        return len(self._budgets)
