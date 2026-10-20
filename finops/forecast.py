"""finops.forecast — Pace und Burn-down (deterministisch).

FinOps-Operate-Schleife braucht eine Antwort, die der Anomalie-Detektor
(Nur-Spitzen) NICHT liefert: *Kommt man zum Monatsende im Budget
raus, und wie schnell brennt man?*  `pace()` beantwortet das
deterministisch aus vier Zahlen — kein Netzwerk, keine Uhr, kein
Zufall.  `elapsed` und `period` sind *Inputs*, nicht Timestamps: der
Baustein ist prüfbar in CI.

Zwei Kennzahlen:
  pace_ratio   : tatsächliches Tempo / geplantes Tempo
                 = (spent/elapsed) / (total/period)
                 >1  = schneller als geplant (Burn-down-Risiko)
  projected     : projected_total  (Linear-Extrapolation)
                 = total * (elapsed + rest) / period
                 >total = Budget wird voraussichtlich übertroffen

Vier Status:
  OK             : pace_ratio <= warning_ratio (z. B. 1.0)
  OVER_PACE      : warning_ratio < pace_ratio < overrun_ratio (z. B. <1.2)
  PROJECTED_OVER : projected_total > total (dieses Tempo führt raus)
  BUDGET_OK      : alles im grünen Bereich

Kein Zeit-Import: `elapsed` und `period` sind explizite Zahlen.
Ein Clock-Dependency wäre nicht prüfbar — das ist bewusst.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


class PaceStatus(Enum):
    """Pace-Status (fail-loud: jeder Status ist ein Signal)."""
    OK = "ok"
    OVER_PACE = "over_pace"
    PROJECTED_OVER = "projected_over"
    BUDGET_OK = "budget_ok"


@dataclass
class Burn:
    """Ergebnis einer Pace-Rechnung.

    Attribut:
      total            : Budget
      spent            : bisher verbraucht
      elapsed_days     : Tage seit Budget-Start (Input)
      period_days      : Budget-Zeitraum in Tagen (Input)
      pace_ratio       : tatsächliches Tempo / geplantes Tempo
      projected_total  : projected Budget-Ende (Linear-Extrapolation)
      remaining        : total - projected_total
      status           : eines der vier `PaceStatus`
      days_to_zero     : Tage bis Budget bei aktueller Pace (inf = nie)
      warning_ratio    : Schwelle für OVER_PACE (Default 1.0)
      overrun_ratio    : Schwelle für PROJECTED_OVER (Default 1.2)
    """
    total: float
    spent: float
    elapsed_days: float
    period_days: float
    pace_ratio: float
    projected_total: float
    remaining: float
    status: PaceStatus
    days_to_zero: float = float("inf")
    warning_ratio: float = 1.0
    overrun_ratio: float = 1.2

    def audit(self) -> str:
        """Menschlich lesbarer Audit-String."""
        return (f"[{self.status.value}] pace={self.pace_ratio:.3f} "
                f"projected={self.projected_total:.2f} "
                f"total={self.total:.2f} "
                f"remaining={self.remaining:.2f} "
                f"days_to_zero={self.days_to_zero:.1f}")


def pace(
    total: float,
    spent: float,
    elapsed_days: float,
    period_days: float = 30.0,
    *,
    warning_ratio: float = 1.0,
    overrun_ratio: float = 1.2,
) -> Burn:
    """Pace aus vier Zahlen.

    Attribut:
      total          : Budget
      spent          : bisher verbraucht
      elapsed_days   : Tage seit Budget-Start
      period_days    : Budget-Zeitraum (Default 30 = Monat)
      warning_ratio  : pace-Ratio, ab dem OVER_PACE
      overrun_ratio  : pace-Ratio, ab dem PROJECTED_OVER

    Fail-loud:  `total <= 0` oder `elapsed_days > period_days` gibt
    eine sinnvolle Antwort statt Crasch (spent wird als projected),
    aber `period_days <= 0` ist ein Error (Division durch Null).
    """
    if period_days <= 0:
        raise ValueError("period_days muss > 0 sein")

    elapsed = max(0.0, elapsed_days)
    spent = max(0.0, spent)

    # Geplantes Tempo = total/period, tatsächliches = spent/elapsed.
    planned_per_day = total / period_days if total > 0 else 0.0
    actual_per_day = (spent / elapsed) if elapsed > 0 else 0.0

    # pace_ratio: Verhältnis tatsächlich / geplant.  Ein Null-Budget mit
    # Verbrauch ist "unendlich über Tempo" (fail-loud), no spend = 0.
    if planned_per_day > 0:
        pace_ratio = actual_per_day / planned_per_day
    elif spent > 0:
        pace_ratio = float("inf")
    else:
        pace_ratio = 0.0

    rest = max(0.0, period_days - elapsed)
    projected_total = spent + rest * actual_per_day
    remaining = total - projected_total

    # Tage bis Budget bei aktueller Pace (nur wenn Pace > 0)
    days_to_zero = (total / actual_per_day) if actual_per_day > 0 else float("inf")

    # Status-Aufbau (fail-loud: on-pace 1.0 ist GRÜN; jeder über-Grün-Fall
    # ist ein Signal).  Epsilon schützt den on-pace-Fall: 15*(50/15) landet
    # auf ~100.0000001 und würde sonst PROJECTED_OVER melden.
    eps = 1e-9
    # elapsed=0 mit >0 Spend: 0 Beobachtungszeit, aber Verbrauch existiert —
    # Pace ist "unbestimmt" (0/0), ist aber definitiv nicht "on-pace-OK".
    # Mindestens OVER_PACE (fail-loud: nicht als grün melden).
    elapsed_zero_with_spend = (elapsed == 0.0 and spent > 0.0)

    if pace_ratio >= overrun_ratio:
        status = PaceStatus.PROJECTED_OVER
    elif pace_ratio > warning_ratio + eps or elapsed_zero_with_spend:
        status = PaceStatus.OVER_PACE
    elif projected_total > total + eps:
        status = PaceStatus.PROJECTED_OVER
    else:
        status = PaceStatus.OK

    return Burn(
        total=total,
        spent=spent,
        elapsed_days=elapsed,
        period_days=period_days,
        pace_ratio=round(pace_ratio, 6),
        projected_total=round(projected_total, 6),
        remaining=round(remaining, 6),
        status=status,
        days_to_zero=days_to_zero,
        warning_ratio=warning_ratio,
        overrun_ratio=overrun_ratio,
    )
