"""Showback und Chargeback als CSV und Markdown.

* Showback: Kosten je Dimension sichtbar machen (ohne Belastung).
* Chargeback: einen Betrag nach Gewichten auf Kostenstellen verteilen.
  Gerundet wird mit der Methode des grössten Restes, sodass die Summe der
  Anteile exakt dem gerundeten Total entspricht.

Alle Ausgaben sind deterministisch sortiert und enthalten die Währung als
eigene Spalte (keine Kommentarzeilen in CSV).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from decimal import Decimal

from .money import CENT, Money, allocate, round_money

__all__ = ["chargeback", "chargeback_csv", "showback_csv", "showback_markdown"]


def _csv(header: list[str], rows: list[list[str]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


def _single_currency(groups: Mapping[str, Money]) -> str:
    currencies = {m.currency for m in groups.values()}
    if len(currencies) > 1:
        raise ValueError(f"Gemischte Währungen {sorted(currencies)}; vorher umrechnen")
    return next(iter(currencies), "CHF")


def chargeback(
    total: Money, weights: Mapping[str, Decimal | int], step: Decimal = CENT
) -> dict[str, Money]:
    """Verteilt `total` nach `weights`; Summe der Anteile = gerundetes Total."""
    shares = allocate(total.amount, {k: Decimal(v) for k, v in weights.items()}, step)
    return {k: Money(v, total.currency) for k, v in shares.items()}


def chargeback_csv(total: Money, weights: Mapping[str, Decimal | int], step: Decimal = CENT) -> str:
    parts = chargeback(total, weights, step)
    weight_sum = sum((Decimal(w) for w in weights.values()), Decimal(0))
    rows = [
        [name, f"{(Decimal(weights[name]) / weight_sum):.4f}", total.currency, str(m.amount)]
        for name, m in parts.items()
    ]
    rows.append(["Total", "1.0000", total.currency, str(round_money(total.amount, step))])
    return _csv(["partei", "anteil", "waehrung", "betrag"], rows)


def showback_csv(groups: Mapping[str, Money], *, dimension: str) -> str:
    """Eine Zeile je Gruppe, sortiert nach Betrag absteigend, plus Total."""
    currency = _single_currency(groups)
    ordered = sorted(groups.items(), key=lambda kv: (-kv[1].amount, kv[0]))
    rows = [[dimension, key, currency, str(round_money(m.amount))] for key, m in ordered]
    total = Money.total(groups.values(), currency)
    rows.append([dimension, "Total", currency, str(round_money(total.amount))])
    return _csv(["dimension", "wert", "waehrung", "betrag"], rows)


def showback_markdown(
    groups: Mapping[str, Money], *, dimension: str, title: str = "Showback"
) -> str:
    currency = _single_currency(groups)
    total = Money.total(groups.values(), currency)
    lines = [
        f"## {title}",
        "",
        f"| {dimension} | Betrag ({currency}) | Anteil |",
        "|---|---:|---:|",
    ]
    for key, m in sorted(groups.items(), key=lambda kv: (-kv[1].amount, kv[0])):
        share = (m.amount / total.amount * 100) if total.amount else Decimal(0)
        lines.append(f"| {key} | {round_money(m.amount)} | {share:.1f} % |")
    lines.append(f"| **Total** | **{round_money(total.amount)}** | 100.0 % |")
    return "\n".join(lines) + "\n"
