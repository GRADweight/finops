"""Budgets mit Warn- und Sperrschwelle.

* `Budget.record` bucht eine bereits angefallene Ausgabe und meldet den Stand.
* `Budget.check` prüft vor einem Aufruf, ob eine geschätzte Ausgabe die
  Sperrschwelle überschreiten würde; `Budget.enforce` wirft dann
  `BudgetExceededError`. Ein Budget von 0 mit Ausgabe > 0 ist überschritten.
* Beträge müssen in der Budgetwährung vorliegen; Umrechnung vorher mit
  `FxRates` (gemischte Währungen sind ein Fehler).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import IntEnum

from .money import Money, to_decimal

__all__ = ["Alert", "AlertLevel", "Budget", "BudgetExceededError", "BudgetRegistry"]


class AlertLevel(IntEnum):
    """Geordnet: OK < WARNING < EXCEEDED."""

    OK = 0
    WARNING = 1
    EXCEEDED = 2


class BudgetExceededError(RuntimeError):
    """Eine Ausgabe würde die Sperrschwelle eines Budgets überschreiten."""


@dataclass(frozen=True)
class Alert:
    level: AlertLevel
    budget: str
    spent: Money
    limit: Money
    ratio: Decimal | None
    message: str

    @property
    def remaining(self) -> Money:
        return self.limit - self.spent


@dataclass
class Budget:
    """Budget einer Periode in einer Währung.

    `warn_at` und `block_at` sind Anteile des Limits (Standard 0.8 und 1.0).
    """

    name: str
    limit: Money
    warn_at: Decimal = Decimal("0.8")
    block_at: Decimal = Decimal("1.0")
    spent: Money = field(init=False)
    history: list[Alert] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        self.warn_at = to_decimal(self.warn_at, field="warn_at")
        self.block_at = to_decimal(self.block_at, field="block_at")
        if self.limit.amount < 0:
            raise ValueError(f"Budget {self.name!r}: Limit darf nicht negativ sein")
        if not Decimal(0) < self.warn_at <= self.block_at:
            raise ValueError(f"Budget {self.name!r}: es muss 0 < warn_at <= block_at gelten")
        self.spent = Money.zero(self.limit.currency)

    def _ratio(self, spent: Money) -> Decimal | None:
        if self.limit.amount == 0:
            return None if spent.amount > 0 else Decimal(0)
        return spent.amount / self.limit.amount

    def _level(self, spent: Money) -> AlertLevel:
        ratio = self._ratio(spent)
        if ratio is None or ratio >= self.block_at:
            return AlertLevel.EXCEEDED
        if ratio >= self.warn_at:
            return AlertLevel.WARNING
        return AlertLevel.OK

    def _alert(self, spent: Money) -> Alert:
        level = self._level(spent)
        ratio = self._ratio(spent)
        share = (
            "unbegrenzt (Limit 0)"
            if ratio is None
            else f"{(ratio * 100).quantize(Decimal('0.1'))} %"
        )
        text = {
            AlertLevel.OK: "im Rahmen",
            AlertLevel.WARNING: "Warnschwelle erreicht",
            AlertLevel.EXCEEDED: "Sperrschwelle erreicht",
        }[level]
        return Alert(
            level=level,
            budget=self.name,
            spent=spent,
            limit=self.limit,
            ratio=ratio,
            message=f"Budget {self.name!r}: {text}, {spent} von {self.limit} ({share})",
        )

    def status(self) -> Alert:
        return self._alert(self.spent)

    def record(self, amount: Money) -> Alert:
        """Bucht eine angefallene Ausgabe (auch über der Sperrschwelle)."""
        self.spent = self.spent + amount
        alert = self._alert(self.spent)
        self.history.append(alert)
        return alert

    def check(self, estimate: Money) -> Alert:
        """Stand, *falls* `estimate` zusätzlich ausgegeben würde (bucht nichts)."""
        return self._alert(self.spent + estimate)

    def enforce(self, estimate: Money) -> None:
        alert = self.check(estimate)
        if alert.level is AlertLevel.EXCEEDED:
            raise BudgetExceededError(alert.message)


class BudgetRegistry:
    """Mehrere Budgets unter eindeutigen Namen."""

    def __init__(self) -> None:
        self._budgets: dict[str, Budget] = {}

    def add(self, budget: Budget) -> BudgetRegistry:
        if budget.name in self._budgets:
            raise ValueError(f"Budget {budget.name!r} existiert bereits")
        self._budgets[budget.name] = budget
        return self

    def get(self, name: str) -> Budget:
        try:
            return self._budgets[name]
        except KeyError:
            raise KeyError(f"Unbekanntes Budget {name!r}") from None

    def __contains__(self, name: object) -> bool:
        return name in self._budgets

    def __len__(self) -> int:
        return len(self._budgets)

    def statuses(self) -> list[Alert]:
        """Aktueller Stand aller Budgets, schwerster zuerst."""
        return sorted(
            (b.status() for b in self._budgets.values()), key=lambda a: (-a.level, a.budget)
        )
