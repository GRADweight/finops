"""finops.export — Showback / Chargeback nach CSV und Markdown.

Der Geschäftsbegründung von finops schliesender Baustein: ein Chargeback
ist nichts, solang er nur auf dem Bildschirm steht.  Eine Rechnung kommt
in ein CSV, ein Monatsbericht in Markdown — beide deterministisch,
null Netz, null externe Abhängigkeit (nur `csv`/`io` aus der stdlib).

Zwei Formate, eine Regel: **Sortierung ist deterministisch**, damit die
Regression (Benchmark) auf den exakten String prüfen kann.

  chargeback_csv      — ein Chargeback-Split als CSV (eine Zeile pro
                        Partei + Summenzeile).  Für die Finanzbuchhaltung.
  showback_long_csv   — alle Showback-Reports als *langen*
                        Pivoting-fähigen CSV (Pro Scope: Total + je
                        Zeile pro Use-Case, je Zeile pro Modell).
  showback_markdown   — ein Markdown-Tabelle für den Monatsbericht.

Fail-loud: ein Chargeback unter *Null* Parteien bei positivem Total
ist ein echter Fehler (man teilt Geld zu niemandem) — das wird nicht
stille gelassen.
"""

from __future__ import annotations

import csv
import io
from typing import Dict, List, Sequence

from .showback import ShowbackReport, chargeback_split

# Spalten-Definitionen (Header-Text, deterministisch)
CHG_HEADERS = ["partei", "anteil", "cost"]
LNG_HEADERS = ["scope", "dimension", "line", "cost"]


def _to_csv(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Reihenfolge-treues CSV schreiben (RFC-4180-escaping, lineterminator \n).

    `csv.writer` mit lineterminator="\n" gibt jede Zeile (inkl. der
    letzten) mit \n ab.  QUOTE_MINIMAL (Default) schützt Kommas in
    Parteienamen.  Deterministisch: keine Zeitstempel, keine Zufalls-
    ordnung.
    """
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(list(header))
    for r in rows:
        writer.writerow(list(r))
    return buf.getvalue()


def chargeback_csv(
    total: float,
    shares: Dict[str, float],
    currency: str = "CHF",
) -> str:
    """Teilt `total` nach `shares` in einen Chargeback-CSV.

    `shares`: {Partei: Gewicht} (s. `showback.chargeback_split`).
    Die Gewichte werden normalisiert; jeder Teil kommt sein prozentu-
    aler Anteil.  Die erste Spalte ist die Partei, die zweite der
    Anteil (0.00–1.00), die dritte der Betrag.  Eine Summenzeile am
    Ende (Partei="Total").

    Beispiel:
      chargeback_csv(100.0, {"A": 2, "B": 1, "C": 1})
      →
        partei,anteil,cost
        A,0.50,50.00
        B,0.25,25.00
        C,0.25,25.00
        Total,1.00,100.00

    Fail-loud:
      - `total > 0` und `shares` leer → `ValueError`
        (Geld zu niemandem verteilen ist ein Fehler).
    """
    if not shares and total > 0:
        raise ValueError(
            "chargeback_csv: total > 0, aber keine Parteien — "
            "Geld kann man nicht zu niemandem verteilen"
        )
    split = chargeback_split(total, shares)
    rows: List[List[str]] = []
    for name, cost in split.items():
        frac = (cost / total) if total else 0.0
        rows.append([name, f"{frac:.2f}", f"{cost:.2f}"])
    total_frac = sum(float(r[1]) for r in rows)
    # Total-Zeile nur, wenn es etwas zu summieren gibt
    if total > 0 or shares:
        rows.append(["Total", f"{total_frac:.2f}", f"{total:.2f}"])
    out = _to_csv(CHG_HEADERS, rows)
    # Währung als erste Kommentar-Zeile (RFC-4180-freundlich: # = Kommentar)
    return f"# {currency} — Chargeback\n" + out


def showback_long_csv(
    reports: Sequence[ShowbackReport],
    currency: str = "CHF",
) -> str:
    """Schreibt alle Showback-Reports in einen *langen* Pivoting-CSV.

    Ein Scope liefert:
      - eine `total`-Zeile (dimension="total")
      - eine Zeile pro Use-Case (dimension="use_case")
      - eine Zeile pro Modell (dimension="model")

    Sortierung: Scope nach Name; innerhalb eines Scopes sind
    use_case und model alphabetisch sortiert (deterministisch).

    Beispiles:
      showback_long_csv([ShowbackReport("KI-CX", 123.45,
          by_use_case={"RAG": 80.0, "OCR": 43.45},
          by_model={"gpt-4o-mini": 100.0, "qwen3.6:35b": 23.45})])
      →
        scope,dimension,line,cost
        KI-CX,total,-,123.45
        KI-CX,use_case,OCR,43.45
        KI-CX,use_case,RAG,80.00
        KI-CX,model,gpt-4o-mini,100.00
        KI-CX,model,qwen3.6:35b,23.45
    """
    rows: List[List[str]] = []
    for rep in sorted(reports, key=lambda r: r.name):
        rows.append([rep.name, "total", "-", f"{rep.total:.2f}"])
        for uc in sorted(rep.by_use_case):
            rows.append([rep.name, "use_case", uc, f"{rep.by_use_case[uc]:.2f}"])
        for mdl in sorted(rep.by_model):
            rows.append([rep.name, "model", mdl, f"{rep.by_model[mdl]:.2f}"])
    out = _to_csv(LNG_HEADERS, rows)
    return f"# {currency} — Showback\n" + out


def showback_markdown(
    reports: Sequence[ShowbackReport],
    currency: str = "CHF",
) -> str:
    """Schreibt einen Showback-Report als Markdown-Tabelle.

    Spalten: `Scope | Total | Trend | Alert`.  Trend wird in Prozent
    angezeigt (mit `+` bei Positivwert).  Alert wird leer gelassen,
    wenn keine vorhanden ist.

    Beispiel:
      showback_markdown([ShowbackReport("KI-CX", 480.5, trend=0.12,
          alert="übert Budget um 30.50")])
      →
        # Showback — CHF

        | Scope | Total | Trend | Alert |
        |---|---:|---:|---|
        | KI-CX | 480.50 | +12.0% | übert Budget um 30.50 |
    """
    lines = [f"# Showback — {currency}", "",
             "| Scope | Total | Trend | Alert |",
             "|---|---:|---:|---|"]
    for rep in sorted(reports, key=lambda r: r.name):
        sign = "+" if rep.trend > 0 else ""
        alert = rep.alert or "—"
        lines.append(
            f"| {rep.name} | {rep.total:.2f} | "
            f"{sign}{rep.trend*100:.1f}% | {alert} |"
        )
    return "\n".join(lines) + "\n"
