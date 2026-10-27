"""Showback und Chargeback als CSV und Markdown.

* Showback: Kosten je Dimension sichtbar machen (ohne Belastung).
* Chargeback: einen Betrag nach Gewichten auf Kostenstellen verteilen.
  Gerundet wird mit der Methode des grössten Restes, sodass die Summe der
  Anteile exakt dem gerundeten Total entspricht.

Alle Ausgaben sind deterministisch sortiert und enthalten die Währung als
eigene Spalte (keine Kommentarzeilen in CSV). Die Zeilen sind summentreu
gerundet: Ihre Summe ergibt genau das ausgewiesene Total.

Textzellen werden geschützt: In CSV erhalten Werte, die mit ``=``, ``+``,
``-``, ``@``, Tabulator oder Wagenrücklauf beginnen, ein vorangestelltes
Hochkomma (Schutz vor Formel-Injection in Tabellenprogrammen); in Markdown
werden ``|`` maskiert und Zeilenumbrüche ersetzt.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from decimal import Decimal

from .money import CENT, Money, allocate, round_money, round_preserving_sum

__all__ = [
    "chargeback",
    "chargeback_csv",
    "csv_cell",
    "md_cell",
    "showback_csv",
    "showback_markdown",
]

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(text: str) -> str:
    """Textzelle für CSV: Formel-Präfixe mit Hochkomma entschärfen."""
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def md_cell(text: str) -> str:
    """Text für eine Markdown-Tabellenzelle: Backslash und «|» maskieren, keine Umbrüche."""
    return (
        text.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r\n", " ")
        .replace("\n", " ")
        .replace("\r", " ")
    )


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
        [
            csv_cell(name),
            f"{(Decimal(weights[name]) / weight_sum):.4f}",
            total.currency,
            str(m.amount),
        ]
        for name, m in parts.items()
    ]
    rows.append(["Total", "1.0000", total.currency, str(round_money(total.amount, step))])
    return _csv(["partei", "anteil", "waehrung", "betrag"], rows)


def _rounded_rows(groups: Mapping[str, Money]) -> tuple[str, list[tuple[str, Decimal]], Decimal]:
    currency = _single_currency(groups)
    ordered = sorted(groups.items(), key=lambda kv: (-kv[1].amount, kv[0]))
    rounded = round_preserving_sum({key: m.amount for key, m in ordered})
    total = round_money(Money.total(groups.values(), currency).amount)
    return currency, [(key, rounded[key]) for key, _ in ordered], total


def showback_csv(groups: Mapping[str, Money], *, dimension: str) -> str:
    """Eine Zeile je Gruppe, sortiert nach Betrag absteigend, plus Total (summentreu)."""
    currency, rows, total = _rounded_rows(groups)
    out = [[csv_cell(dimension), csv_cell(key), currency, str(amount)] for key, amount in rows]
    out.append([csv_cell(dimension), "Total", currency, str(total)])
    return _csv(["dimension", "wert", "waehrung", "betrag"], out)


def showback_markdown(
    groups: Mapping[str, Money], *, dimension: str, title: str = "Showback"
) -> str:
    currency, rows, total = _rounded_rows(groups)
    lines = [
        f"## {md_cell(title)}",
        "",
        f"| {md_cell(dimension)} | Betrag ({currency}) | Anteil |",
        "|---|---:|---:|",
    ]
    for key, amount in rows:
        share = (amount / total * 100) if total else Decimal(0)
        lines.append(f"| {md_cell(key)} | {amount} | {share:.1f} % |")
    lines.append(f"| **Total** | **{total}** | 100.0 % |")
    return "\n".join(lines) + "\n"
