"""Hochrechnung der Periodenkosten aus Tageskosten.

Methoden:

``run_rate``
    Durchschnitt der beobachteten Tage x verbleibende Tage.
``linear``
    Kleinste-Quadrate-Gerade durch die beobachteten Tageskosten,
    fortgeschrieben auf die verbleibenden Tage; negative Prognosen werden
    auf 0 gesetzt (Kosten sind nicht negativ).
``weekday``
    Mittelwert je Wochentag aus den beobachteten Tagen, angewendet auf die
    Wochentage der verbleibenden Tage. Braucht mindestens 7 beobachtete
    Tage, damit jeder Wochentag vorkommt.

Alle Methoden sind Punktprognosen ohne Unsicherheitsband. Die Eingabe
muss lückenlos ab Periodenbeginn sein (fehlende Tage als 0 liefern, z. B.
mit `CostMeter.daily_costs`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Context, Decimal, localcontext
from enum import IntEnum

__all__ = ["Forecast", "OutlookStatus", "forecast_period"]

_CTX = Context(prec=34)


class OutlookStatus(IntEnum):
    OK = 0
    AT_RISK = 1
    OVER = 2


@dataclass(frozen=True)
class Forecast:
    method: str
    period_start: date
    period_end: date
    observed_through: date
    actual_to_date: Decimal
    projected_remaining: Decimal
    assumptions: tuple[str, ...]

    @property
    def projected_total(self) -> Decimal:
        return self.actual_to_date + self.projected_remaining

    def status(self, limit: Decimal, *, warn_at: Decimal = Decimal("0.9")) -> OutlookStatus:
        """OVER, wenn die Prognose das Limit übersteigt; AT_RISK ab `warn_at` x Limit."""
        if limit < 0:
            raise ValueError("limit darf nicht negativ sein")
        total = self.projected_total
        if total > limit:
            return OutlookStatus.OVER
        if total >= warn_at * limit and total > 0:
            return OutlookStatus.AT_RISK
        return OutlookStatus.OK


def _remaining_days(last: date, end: date) -> list[date]:
    return [last + timedelta(days=i) for i in range(1, (end - last).days + 1)]


def forecast_period(
    daily: Sequence[tuple[date, Decimal]],
    period_start: date,
    period_end: date,
    *,
    method: str = "run_rate",
) -> Forecast:
    """Prognostiziert die Kosten der Periode ``period_start..period_end`` (inklusiv)."""
    if period_end < period_start:
        raise ValueError("period_end liegt vor period_start")
    observed = [(d, Decimal(v)) for d, v in daily if period_start <= d <= period_end]
    if not observed:
        raise ValueError("Keine beobachteten Tage in der Periode")
    for i, (d, v) in enumerate(observed):
        if d != period_start + timedelta(days=i):
            raise ValueError(f"Tageskosten nicht lückenlos ab {period_start} (Lücke vor {d})")
        if v < 0:
            raise ValueError(f"Negative Tageskosten am {d}")
    last = observed[-1][0]
    values = [v for _, v in observed]
    n = len(values)
    remaining = _remaining_days(last, period_end)
    assumptions: tuple[str, ...]
    with localcontext(_CTX):
        actual = sum(values, Decimal(0))
        if method == "run_rate":
            projected = actual / n * len(remaining)
            assumptions = (f"Tagesdurchschnitt der {n} beobachteten Tage bleibt konstant",)
        elif method == "linear":
            if n < 2:
                raise ValueError("Methode 'linear' braucht mindestens 2 beobachtete Tage")
            xs = [Decimal(i) for i in range(n)]
            mean_x = sum(xs, Decimal(0)) / n
            mean_y = actual / n
            sxx = sum(((x - mean_x) ** 2 for x in xs), Decimal(0))
            sxy = sum(
                ((x - mean_x) * (y - mean_y) for x, y in zip(xs, values, strict=True)), Decimal(0)
            )
            slope = sxy / sxx
            intercept = mean_y - slope * mean_x
            projected = sum(
                (max(Decimal(0), intercept + slope * (n + k)) for k in range(len(remaining))),
                Decimal(0),
            )
            assumptions = (
                f"Linearer Trend aus {n} Tagen (Steigung {slope:.6g} pro Tag) setzt sich fort",
                "Negative Prognosewerte auf 0 gesetzt",
            )
        elif method == "weekday":
            if n < 7:
                raise ValueError("Methode 'weekday' braucht mindestens 7 beobachtete Tage")
            sums: dict[int, Decimal] = {}
            counts: dict[int, int] = {}
            for d, v in observed:
                sums[d.weekday()] = sums.get(d.weekday(), Decimal(0)) + v
                counts[d.weekday()] = counts.get(d.weekday(), 0) + 1
            means = {wd: sums[wd] / counts[wd] for wd in sums}
            projected = sum((means[d.weekday()] for d in remaining), Decimal(0))
            assumptions = (f"Mittelwert je Wochentag aus {n} Tagen gilt für die restlichen Tage",)
        else:
            raise ValueError(f"Unbekannte Methode {method!r}; erlaubt: run_rate, linear, weekday")
    return Forecast(
        method=method,
        period_start=period_start,
        period_end=period_end,
        observed_through=last,
        actual_to_date=actual,
        projected_remaining=projected,
        assumptions=assumptions,
    )
