"""finops.anomaly — Anomalie-Erkennung auf Zeitreihen.

Einfach, transparent, deterministic.  Zwei Methoden:

  1. `rolling_median` : gleitender Median über ein Fenster (Fenster 7 =
     Woche, 30 = Monat).  Ein Wert, der weiter vom Median wegliegt als
     `z`-Faktoren * Median-Absoluter-Deviation (MAD), ist ein Anomaly.
     MAD ist outlier-robust (kein Median-Mean).  Ein klassischer
     Z-Score schlägt bei einer einzelnen Ausreisser-Kette aus.

  2. `step_change`   : gleitende Differenz `value[t] - value[t-1]`;
     ein Sprung über `threshold` (absoluter Wert oder prozentualer
     Anteil) markiert einen Step — z. B. "Token-Verbrauch verdoppelt
     sich heute".  Für die "Token-Verbrauch verdoppelt" Warnung aus
     FinOps Foundation, s. docs/finops-framework.md "Anomaly Detection".

Beides ist deterministisch: gleiche Liste gibt gleiche Alerts.
Für Produktion: Cloud-native Anomaly Detection (AWS, GCP) oder
Prometheus+Grafana — dieser Baustein ist der *Prüf*-Baustein, nicht
der *Betrieb*.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence


@dataclass(frozen=True)
class Anomaly:
    """Ein erkannte Anomaly.

    Attribut:
      index     : Position in der Eingabe
      value     : der Anomaly-Wert
      detected  : welcher Detektor (median / step_change / both)
      severity  : "medium" | "high"
      reason    : Begründung
    """
    index: int
    value: float
    detected: str
    severity: str
    reason: str


class RollingMedianDetector:
    """Gleitender Median + MAD.

    Attribut:
      window        : Fenstergrösse (Default 7)
      z             : MAD-Z-faktor (Default 3.5, konservativ)
      min_points    : Minimal-Punkte bevor ein Window valid ist
    """
    def __init__(self, window: int = 7, z: float = 3.5, min_points: int = 5) -> None:
        if window < 2:
            raise ValueError("window muss >= 2 sein")
        if min_points < 1:
            raise ValueError("min_points muss >= 1 sein")
        self.window = window
        self.z = z
        self.min_points = min_points

    def detect(self, series: Sequence[float]) -> List[Anomaly]:
        if len(series) < self.min_points:
            return []
        out: List[Anomaly] = []
        for i in range(self.window - 1, len(series)):
            window_vals = series[max(0, i - self.window + 1): i + 1]
            median = _median(window_vals)
            mad = _median([abs(v - median) for v in window_vals])
            threshold = self.z * 1.4826 * mad if mad > 0 else 0.0
            diff = abs(series[i] - median)
            if threshold > 0 and diff > threshold:
                out.append(Anomaly(
                    index=i, value=series[i], detected="median",
                    severity="high" if diff > 2 * threshold else "medium",
                    reason=(f"MAD: median={median:.4f}, MAD={mad:.4f}, "
                            f"diff={diff:.4f} > threshold={threshold:.4f}"),
                ))
        return out


class StepChangeDetector:
    """Erkennt plötzliche Sprüngen (Token-Verbrauch verdoppelt).

    Attribut:
      relative      : relative Änderung (Default 0.5 = +50%)
      absolute      : absoluter Minimum-Sprung (Default 100.0)
    """
    def __init__(self, relative: float = 0.5, absolute: float = 100.0) -> None:
        self.relative = relative
        self.absolute = absolute

    def detect(self, series: Sequence[float]) -> List[Anomaly]:
        out: List[Anomaly] = []
        for i in range(1, len(series)):
            prev = series[i - 1]
            cur = series[i]
            if prev == 0:
                continue
            rel_change = abs(cur - prev) / abs(prev)
            abs_change = abs(cur - prev)
            if rel_change > self.relative or abs_change > self.absolute:
                out.append(Anomaly(
                    index=i, value=cur, detected="step_change",
                    severity="high" if rel_change > self.relative * 2
                    else "medium",
                    reason=(f"Step: {prev:.2f} → {cur:.2f} "
                            f"(+{rel_change*100:.0f}%, {abs_change:.2f} absolut)"),
                ))
        return out


def detect_any(series: Sequence[float], *, window: int = 7, z: float = 3.5,
               relative: float = 0.5, absolute: float = 100.0) -> List[Anomaly]:
    """Beide Detektoren, dedupliziert pro Index."""
    seen: dict[int, Anomaly] = {}
    for a in RollingMedianDetector(window=window, z=z).detect(series):
        key = a.index
        if key not in seen or a.severity > seen[key].severity:
            seen[key] = a
    for a in StepChangeDetector(relative=relative, absolute=absolute).detect(series):
        key = a.index
        if key not in seen or a.severity > seen[key].severity:
            if key in seen:
                seen[key] = Anomaly(
                    index=a.index, value=a.value, detected="both",
                    severity="high", reason=seen[key].reason + " | " + a.reason
                )
            else:
                seen[key] = a
    return [seen[k] for k in sorted(seen)]


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _median(vals: Sequence[float]) -> float:
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0
