"""Geldbeträge mit `Decimal` und expliziten Rundungsregeln.

Regeln (bewusst einfach und prüfbar):

* Rechnen immer mit `decimal.Decimal`, nie mit `float`. Floats werden beim
  Eintritt über ihre Dezimaldarstellung (`str(x)`) übernommen, nicht über
  ihren Binärwert.
* Einzelkosten pro Aufruf bleiben **ungerundet**. Gerundet wird erst beim
  Ausweis (Bericht, Export, Chargeback) mit `round_money`.
* Standard-Rundung: auf 0.01 mit `ROUND_HALF_UP` (kaufmännisch). Für
  Rappenrundung kann `step=Decimal("0.05")` gesetzt werden.
* `Money` addiert nur gleiche Währungen; gemischte Währungen sind ein
  Fehler (`CurrencyMismatchError`), nie eine stille Summe.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext

from .iso4217 import CURRENT_CODES

__all__ = [
    "CENT",
    "CurrencyMismatchError",
    "Money",
    "allocate",
    "check_currency",
    "round_money",
    "round_preserving_sum",
    "to_decimal",
]

CENT = Decimal("0.01")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

# 34 signifikante Stellen reichen für Token-Mengen bis 1e12 bei Preisen mit
# sechs Nachkommastellen ohne Rundungsfehler.
_CTX = Context(prec=34, rounding=ROUND_HALF_UP)


class CurrencyMismatchError(ValueError):
    """Zwei Beträge in verschiedenen Währungen sollten verrechnet werden."""


def check_currency(code: str) -> str:
    """Prüft einen aktuellen ISO-4217-Code (Liste A.1) und gibt ihn zurück."""
    if not isinstance(code, str) or not _CURRENCY_RE.match(code):
        raise ValueError(f"Ungültiger Währungscode {code!r} (erwartet z. B. 'CHF')")
    if code not in CURRENT_CODES:
        raise ValueError(f"Währungscode {code!r} ist kein aktueller ISO-4217-Code (Liste A.1)")
    return code


def to_decimal(value: object, *, field: str = "Wert") -> Decimal:
    """Wandelt `int`, `str`, `Decimal` oder `float` verlustarm in `Decimal`.

    `bool` wird abgelehnt, weil `True` sonst still als 1 zählt.
    """
    if isinstance(value, bool):
        raise TypeError(f"{field}: bool ist kein Zahlwert")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        result = Decimal(repr(value))
    elif isinstance(value, str):
        try:
            result = Decimal(value.strip())
        except InvalidOperation:
            raise ValueError(f"{field}: {value!r} ist keine Dezimalzahl") from None
    else:
        raise TypeError(f"{field}: Typ {type(value).__name__} nicht unterstützt")
    if not result.is_finite():
        raise ValueError(f"{field}: {value!r} ist nicht endlich")
    return result


def round_money(amount: Decimal, step: Decimal = CENT, rounding: str = ROUND_HALF_UP) -> Decimal:
    """Rundet `amount` auf ein Vielfaches von `step` (Standard 0.01, kaufmännisch)."""
    if step <= 0:
        raise ValueError("step muss > 0 sein")
    with localcontext(_CTX):
        units = (amount / step).quantize(Decimal(1), rounding=rounding)
        return (units * step).quantize(step)


@dataclass(frozen=True)
class Money:
    """Ein Betrag in einer Währung. Unveränderlich, ungerundet."""

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        check_currency(self.currency)
        raw: object = self.amount
        # Auch Decimal läuft durch to_decimal: NaN und Unendlich werden abgelehnt.
        # int/str-Eingaben werden umgewandelt, float über die Dezimaldarstellung.
        object.__setattr__(self, "amount", to_decimal(raw, field="amount"))

    @classmethod
    def zero(cls, currency: str) -> Money:
        return cls(Decimal(0), currency)

    def _same(self, other: Money) -> None:
        if other.currency != self.currency:
            raise CurrencyMismatchError(
                f"Währungen gemischt: {self.currency} und {other.currency}. "
                "Vorher mit FxRates in eine Berichtswährung umrechnen."
            )

    def __add__(self, other: Money) -> Money:
        self._same(other)
        with localcontext(_CTX):
            return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._same(other)
        with localcontext(_CTX):
            return Money(self.amount - other.amount, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency)

    def rounded(self, step: Decimal = CENT) -> Money:
        return Money(round_money(self.amount, step), self.currency)

    def __lt__(self, other: Money) -> bool:
        self._same(other)
        return self.amount < other.amount

    def __le__(self, other: Money) -> bool:
        self._same(other)
        return self.amount <= other.amount

    def __str__(self) -> str:
        return f"{round_money(self.amount)} {self.currency}"

    @staticmethod
    def total(items: Iterable[Money], currency: str) -> Money:
        """Summe; leere Liste ergibt 0 in `currency`, Fremdwährung ist ein Fehler."""
        result = Money.zero(currency)
        for item in items:
            result = result + item
        return result


def allocate(
    total: Decimal, weights: Mapping[str, Decimal], step: Decimal = CENT
) -> dict[str, Decimal]:
    """Verteilt `total` nach Gewichten, gerundet auf `step`, Summe exakt erhalten.

    Verfahren: Methode des grössten Restes (Hare-Niemeyer). Jeder Anteil wird
    abgerundet, die verbleibenden Einheiten erhalten die Parteien mit dem
    grössten Rest; bei Gleichstand entscheidet die Reihenfolge der Eingabe.
    So stimmt die Summe der gerundeten Anteile genau mit dem gerundeten Total
    überein, was in einer Chargeback-Buchung zwingend ist.
    """
    if not weights:
        raise ValueError("Keine Parteien: Kosten können nicht verteilt werden")
    if any(w < 0 for w in weights.values()):
        raise ValueError("Gewichte dürfen nicht negativ sein")
    weight_sum = sum(weights.values(), Decimal(0))
    if weight_sum == 0:
        raise ValueError("Summe der Gewichte ist 0")
    rounded_total = round_money(total, step)
    with localcontext(_CTX):
        sign = Decimal(-1) if rounded_total < 0 else Decimal(1)
        units_total = int((abs(rounded_total) / step).to_integral_value())
        exact = {k: abs(rounded_total) / step * w / weight_sum for k, w in weights.items()}
        floors = {k: int(v.to_integral_value(rounding="ROUND_FLOOR")) for k, v in exact.items()}
        remaining = units_total - sum(floors.values())
        order = sorted(weights, key=lambda k: (-(exact[k] - floors[k]), list(weights).index(k)))
        for key in order[:remaining]:
            floors[key] += 1
        return {k: (sign * floors[k] * step).quantize(step) for k in weights}


def round_preserving_sum(values: Mapping[str, Decimal], step: Decimal = CENT) -> dict[str, Decimal]:
    """Rundet Einzelbeträge so, dass ihre Summe dem gerundeten Total entspricht.

    Jeder Betrag wird auf `step` abgerundet; die fehlenden Einheiten erhalten die
    Positionen mit dem grössten Rest (bei Gleichstand die frühere). Funktioniert
    auch mit negativen Beträgen (z. B. Gutschriften).
    """
    if step <= 0:
        raise ValueError("step muss > 0 sein")
    with localcontext(_CTX):
        total = round_money(sum(values.values(), Decimal(0)), step)
        floors = {
            k: (v / step).to_integral_value(rounding="ROUND_FLOOR") * step
            for k, v in values.items()
        }
        units = int(((total - sum(floors.values(), Decimal(0))) / step).to_integral_value())
        keys = list(values)
        order = sorted(keys, key=lambda k: (-(values[k] - floors[k]), keys.index(k)))
        for key in order[:units]:
            floors[key] += step
        return {k: floors[k].quantize(step) for k in keys}
