"""Wechselkurse als explizites, datiertes Objekt.

Konvention (wie die Referenzkurse der EZB): ``rates[X]`` gibt an, wie viele
Einheiten der Währung ``X`` **eine** Einheit der Basiswährung kosten.
Beispiel EZB vom 1. Juli 2026: Basis EUR, ``USD = 1.1383``, ``CHF = 0.9234``.

Umrechnung von Währung A nach B::

    betrag_in_basis = betrag / rates[A]
    betrag_in_B     = betrag_in_basis * rates[B]

Es gibt keine eingebauten Kurse. Wer umrechnet, übergibt ein `FxRates`
mit Datum und Quelle; beides erscheint im Audit-Trail jedes Aufrufs.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Context, Decimal, localcontext
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .money import Money, check_currency, to_decimal

__all__ = ["FxError", "FxRates"]

_CTX = Context(prec=34)


class FxError(KeyError):
    """Für eine Währung liegt kein Kurs vor."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else "FxError"


@dataclass(frozen=True)
class FxRates:
    """Datierte Wechselkurse mit Quellenangabe.

    Attribute:
        base: Basiswährung (ISO 4217), ihr Kurs ist implizit 1.
        rates: Währung -> Einheiten pro 1 Basiseinheit, alle > 0.
        as_of: Stichtag der Kurse.
        source: Herkunft, z. B. URL der Referenzkurs-Publikation.
    """

    base: str
    rates: Mapping[str, Decimal]
    as_of: date
    source: str
    _rates: Mapping[str, Decimal] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        check_currency(self.base)
        if not self.source.strip():
            raise ValueError("FxRates braucht eine Quelle (source)")
        clean: dict[str, Decimal] = {self.base: Decimal(1)}
        for code, value in self.rates.items():
            check_currency(code)
            rate = to_decimal(value, field=f"Kurs {code}")
            if rate <= 0:
                raise ValueError(f"Kurs {code} muss > 0 sein, ist {rate}")
            if code == self.base and rate != 1:
                raise ValueError(f"Basiswährung {code} muss Kurs 1 haben")
            clean[code] = rate
        object.__setattr__(self, "_rates", MappingProxyType(clean))
        object.__setattr__(self, "rates", MappingProxyType(dict(clean)))

    @property
    def currencies(self) -> frozenset[str]:
        return frozenset(self._rates)

    def rate(self, from_currency: str, to_currency: str) -> Decimal:
        """Faktor f mit ``betrag_in_to = betrag_in_from * f``."""
        try:
            r_from = self._rates[from_currency]
            r_to = self._rates[to_currency]
        except KeyError as exc:
            raise FxError(
                f"Kein Kurs für {exc.args[0]} in FxRates vom {self.as_of} "
                f"(vorhanden: {', '.join(sorted(self._rates))})"
            ) from None
        with localcontext(_CTX):
            return r_to / r_from

    def convert(self, amount: Money, to_currency: str) -> Money:
        """Rechnet `amount` in `to_currency` um (ungerundet)."""
        check_currency(to_currency)
        if amount.currency == to_currency:
            return amount
        with localcontext(_CTX):
            return Money(amount.amount * self.rate(amount.currency, to_currency), to_currency)

    def describe(self) -> str:
        pairs = ", ".join(
            f"1 {self.base} = {r} {c}" for c, r in sorted(self._rates.items()) if c != self.base
        )
        return f"{pairs} (Stand {self.as_of.isoformat()}, Quelle: {self.source})"

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> FxRates:
        """Aus ``{"base", "as_of", "source", "rates": {Währung: Kurs}}`` (Kurse als Strings)."""
        missing = {"base", "as_of", "source", "rates"} - set(raw)
        if missing:
            raise ValueError(f"FxRates: Felder fehlen {sorted(missing)}")
        rates = raw["rates"]
        if not isinstance(rates, Mapping):
            raise ValueError("FxRates: rates muss ein Objekt sein")
        return cls(
            base=str(raw["base"]),
            rates={str(k): to_decimal(v, field=f"Kurs {k}") for k, v in rates.items()},
            as_of=date.fromisoformat(str(raw["as_of"])),
            source=str(raw["source"]),
        )

    @classmethod
    def from_file(cls, path: str | Path) -> FxRates:
        """Liest eine JSON-Datei im Format von `from_mapping`."""
        return cls.from_mapping(json.loads(Path(path).read_text(encoding="utf-8")))
