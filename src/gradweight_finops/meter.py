"""Zentraler Kosten-Meter: bucht Aufrufe mit Preis, Währung und Zuordnung.

Jeder gebuchte Aufruf (`CallRecord`) enthält den Audit-Trail: normalisierte
Usage, Kostenrechnung in Preiswährung mit Preisquelle und Stand, den
verwendeten Wechselkurs mit Stichtag und den Betrag in der Berichtswährung.
Berichte summieren ausschliesslich Beträge in der Berichtswährung.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from .budget import Alert, BudgetRegistry
from .fx import FxError, FxRates
from .money import Money, check_currency
from .pricing import CostBreakdown, PriceCatalog
from .scope import UNALLOCATED, Scope, TagPolicy, merge_tags
from .usage import Usage, UsageFormat, normalize_usage

__all__ = ["UNALLOCATED", "CallRecord", "CostMeter"]


@dataclass(frozen=True)
class CallRecord:
    """Ein gebuchter Aufruf mit vollständigem Audit-Trail."""

    timestamp: datetime
    provider: str
    model: str
    usage: Usage
    cost: CostBreakdown
    reporting: Money
    fx_rate: Decimal | None
    fx_as_of: date | None
    tags: Mapping[str, str] = field(default_factory=dict)
    scope: str | None = None
    task_class: str | None = None
    interactive: bool | None = None
    batch: bool = False
    prefix_hash: str | None = None
    prefix_tokens: int | None = None
    budget_alert: Alert | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "tags", MappingProxyType(dict(self.tags)))


class CostMeter:
    """Bucht Aufrufe und rechnet sie in eine Berichtswährung (Standard CHF) um."""

    def __init__(
        self,
        catalog: PriceCatalog,
        *,
        reporting_currency: str = "CHF",
        fx: FxRates | None = None,
        budgets: BudgetRegistry | None = None,
    ) -> None:
        self.catalog = catalog
        self.reporting_currency = check_currency(reporting_currency)
        self.fx = fx
        self.budgets = budgets if budgets is not None else BudgetRegistry()
        self._records: list[CallRecord] = []

    @property
    def records(self) -> tuple[CallRecord, ...]:
        return tuple(self._records)

    def _to_reporting(self, amount: Money) -> tuple[Money, Decimal | None, date | None]:
        if amount.currency == self.reporting_currency:
            return amount, None, None
        if self.fx is None:
            raise FxError(
                f"Preis in {amount.currency}, Bericht in {self.reporting_currency}: "
                "FxRates übergeben (CostMeter(..., fx=...))"
            )
        rate = self.fx.rate(amount.currency, self.reporting_currency)
        return self.fx.convert(amount, self.reporting_currency), rate, self.fx.as_of

    def convert(self, amount: Money, currency: str) -> Money:
        """Rechnet mit den FxRates des Meters um (gleiche Währung: unverändert)."""
        if amount.currency == currency:
            return amount
        if self.fx is None:
            raise FxError(f"Umrechnung {amount.currency}->{currency} ohne FxRates nicht möglich")
        return self.fx.convert(amount, currency)

    def record(
        self,
        model: str,
        usage: Usage | Mapping[str, Any],
        *,
        timestamp: datetime | None = None,
        provider: str | None = None,
        format: UsageFormat | str | None = None,
        scope: Scope | None = None,
        tags: Mapping[str, str] | None = None,
        budget: str | None = None,
        task_class: str | None = None,
        interactive: bool | None = None,
        batch: bool = False,
        prefix_hash: str | None = None,
        prefix_tokens: int | None = None,
        strict: bool = True,
    ) -> CallRecord:
        """Bucht einen Aufruf.

        Args:
            model: Modellname wie im Preiskatalog (oder Alias).
            usage: normalisierte `Usage` oder rohe Anbieter-Usage.
            timestamp: Zeitpunkt (mit Zeitzone); bestimmt die Preisperiode.
                Standard: jetzt (UTC).
            scope, tags: Zuordnung; explizite `tags` überschreiben die
                Standard-Tags des Scopes.
            budget: Name eines Budgets im Register, das belastet wird.
            task_class, interactive, prefix_hash, prefix_tokens: Angaben für
                die Sparanalyse (`gradweight_finops.savings`).
        """
        ts = timestamp if timestamp is not None else datetime.now(timezone.utc)
        if ts.tzinfo is None or ts.utcoffset() is None:
            raise ValueError("timestamp braucht eine Zeitzone (z. B. timezone.utc)")
        ts = ts.astimezone(timezone.utc)
        norm = (
            usage
            if isinstance(usage, Usage)
            else normalize_usage(usage, format=format, strict=strict)
        )
        if prefix_tokens is not None and prefix_tokens < 0:
            raise ValueError("prefix_tokens darf nicht negativ sein")
        price = self.catalog.lookup(model, on=ts.date(), provider=provider)
        breakdown = price.cost(norm, batch=batch)
        reporting, rate, as_of = self._to_reporting(breakdown.total)
        # Alles prüfen und umrechnen, bevor gebucht wird: ein Fehler darf weder
        # ein Budget belasten noch einen halben Datensatz hinterlassen.
        final_tags = scope.tags_for(tags) if scope is not None else merge_tags({}, tags)
        target = self.budgets.get(budget) if budget is not None else None
        # Direkt aus der Preiswährung umrechnen (eine Umrechnung statt zwei).
        budget_amount = (
            self.convert(breakdown.total, target.limit.currency) if target is not None else None
        )
        rec = CallRecord(
            timestamp=ts,
            provider=price.provider,
            model=price.model,
            usage=norm,
            cost=breakdown,
            reporting=reporting,
            fx_rate=rate,
            fx_as_of=as_of,
            tags=final_tags,
            scope=scope.name if scope is not None else None,
            task_class=task_class,
            interactive=interactive,
            batch=breakdown.tier.startswith("batch"),
            prefix_hash=prefix_hash,
            prefix_tokens=prefix_tokens,
        )
        if target is not None and budget_amount is not None:
            rec = replace(rec, budget_alert=target.record(budget_amount))
        self._records.append(rec)
        return rec

    # -- Auswertungen ------------------------------------------------------

    def total(self) -> Money:
        return Money.total((r.reporting for r in self._records), self.reporting_currency)

    def by(self, dimension: str) -> dict[str, Money]:
        """Summen je Dimension: ``model``, ``provider``, ``scope``,
        ``task_class`` oder ``tag:<schlüssel>``. Fehlende Werte landen in
        `UNALLOCATED`. Sortiert nach Betrag absteigend, dann Name."""
        key_fn = _dimension(dimension)
        sums: dict[str, Money] = {}
        for rec in self._records:
            key = key_fn(rec) or UNALLOCATED
            sums[key] = sums.get(key, Money.zero(self.reporting_currency)) + rec.reporting
        return dict(sorted(sums.items(), key=lambda kv: (-kv[1].amount, kv[0])))

    def allocation_coverage(self, policy: TagPolicy) -> Decimal:
        """Anteil der Kosten (0..1) mit vollständigen Pflicht-Tags."""
        total = self.total().amount
        if total == 0:
            return Decimal(1)
        covered = sum(
            (r.reporting.amount for r in self._records if policy.is_complete(r.tags)), Decimal(0)
        )
        return covered / total

    def daily_costs(
        self, start: date | None = None, end: date | None = None
    ) -> list[tuple[date, Decimal]]:
        """Tageskosten (UTC) in Berichtswährung, lückenlos.

        Ohne `start`/`end` vom ersten bis zum letzten Tag mit Aufrufen; mit
        `start`/`end` genau dieser Zeitraum (Tage ohne Aufrufe = 0), passend
        für `forecast_period`.
        """
        return daily_series(self._records, start=start, end=end)


def daily_series(
    records: Iterable[CallRecord], *, start: date | None = None, end: date | None = None
) -> list[tuple[date, Decimal]]:
    """Summiert Kosten pro Kalendertag (UTC); fehlende Tage zählen als 0."""
    sums: dict[date, Decimal] = {}
    for rec in records:
        day = rec.timestamp.date()
        if (start is None or day >= start) and (end is None or day <= end):
            sums[day] = sums.get(day, Decimal(0)) + rec.reporting.amount
    if not sums and (start is None or end is None):
        return []
    first = start if start is not None else min(sums)
    last = end if end is not None else max(sums)
    if last < first:
        raise ValueError("end liegt vor start")
    days = (last - first).days
    return [
        (first + timedelta(days=i), sums.get(first + timedelta(days=i), Decimal(0)))
        for i in range(days + 1)
    ]


def _dimension(dimension: str) -> Callable[[CallRecord], str | None]:
    if dimension.startswith("tag:"):
        tag = dimension[4:]
        if not tag:
            raise ValueError("Dimension 'tag:' braucht einen Schlüssel, z. B. 'tag:team'")
        return lambda r: r.tags.get(tag)
    simple: dict[str, Callable[[CallRecord], str | None]] = {
        "model": lambda r: r.model,
        "provider": lambda r: r.provider,
        "scope": lambda r: r.scope,
        "task_class": lambda r: r.task_class,
    }
    try:
        return simple[dimension]
    except KeyError:
        raise ValueError(
            f"Unbekannte Dimension {dimension!r}; erlaubt: {sorted(simple)} oder 'tag:<schlüssel>'"
        ) from None
