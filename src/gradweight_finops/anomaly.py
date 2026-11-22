"""Anomalie-Erkennung auf Kostenreihen (typisch: Tageskosten).

Methoden (Details und Parameterwahl im README, Abschnitt «Anomalien»):

``mad``
    Robuster z-Wert gegen ein *nachlaufendes* Fenster ohne den aktuellen
    Punkt: ``score = (x - median) / scale`` mit
    ``scale = max(1.4826 * MAD, rel_floor * |median|, abs_floor)``.
    Der Faktor 1.4826 macht die MAD bei Normalverteilung zur
    Standardabweichung vergleichbar; die Schwelle 3.5 folgt Iglewicz und
    Hoaglin (1993). Die Untergrenze für `scale` verhindert, dass eine
    konstante Reihe (MAD = 0) nie oder bei jedem Rappen alarmiert.
``weekday``
    Wie ``mad``, aber die Basis sind nur dieselben Wochentage der
    Vorwochen (Wochensaisonalität, z. B. tiefe Wochenenden).
``ewma``
    Exponentiell gewichteter Mittelwert und Varianz (Glättung `alpha`);
    Score gegen den Stand *vor* dem aktuellen Punkt.
``step``
    Sprung zum Vorwert: relativ **und** absolut wesentlich. Ein Vorwert 0
    gilt als unendliche relative Änderung, sodass Sprünge aus dem Nichts
    erkannt werden, sofern sie die absolute Schwelle erreichen. Die absolute
    Schwelle `absolute` ist in der Einheit der Reihe (z. B. Franken) zu setzen;
    beim Standard 0 gilt nur die relative Schwelle, dann alarmiert auch ein
    Sprung von 0 auf 0.01.

Schweregrade sind geordnet (`Severity` ist ein `IntEnum`): LOW ab der
Schwelle, MEDIUM ab dem 1.5-Fachen, HIGH ab dem 3-Fachen.

Scores sind Statistik und werden mit `float` berechnet; die gemeldeten
Werte entsprechen der Eingabe.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum, IntEnum
from itertools import pairwise

__all__ = [
    "Anomaly",
    "Direction",
    "Severity",
    "detect",
    "detect_any",
    "ewma",
    "robust_zscore",
    "step_change",
    "weekday_baseline",
]

_MAD_TO_SIGMA = 1.4826
Number = float | int | Decimal


class Severity(IntEnum):
    """Geordnete Schweregrade (Vergleich über den Rang, nicht über Text)."""

    LOW = 1
    MEDIUM = 2
    HIGH = 3


class Direction(str, Enum):
    UP = "up"
    DOWN = "down"
    BOTH = "both"


@dataclass(frozen=True)
class Anomaly:
    """Ein auffälliger Punkt.

    `score` ist die vorzeichenbehaftete Abweichung in Skaleneinheiten
    (bei ``step`` die relative Änderung; ``inf`` bei Sprung von 0).
    """

    index: int
    value: float
    expected: float
    score: float
    severity: Severity
    methods: tuple[str, ...]
    reason: str
    day: date | None = None


def _floats(values: Sequence[Number]) -> list[float]:
    out = []
    for i, v in enumerate(values):
        if isinstance(v, bool):
            raise TypeError(f"Wert {i} ist bool")
        f = float(v)
        if not math.isfinite(f):
            raise ValueError(f"Wert {i} ist nicht endlich ({v!r})")
        out.append(f)
    return out


def _median(vals: Sequence[float]) -> float:
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def _severity(ratio: float) -> Severity:
    """`ratio` = |score| / Schwelle (>= 1)."""
    if ratio >= 3.0:
        return Severity.HIGH
    if ratio >= 1.5:
        return Severity.MEDIUM
    return Severity.LOW


def _direction_ok(delta: float, direction: Direction) -> bool:
    if direction is Direction.UP:
        return delta > 0
    if direction is Direction.DOWN:
        return delta < 0
    return delta != 0


def _check_common(threshold: float, rel_floor: float, abs_floor: float) -> None:
    if threshold <= 0:
        raise ValueError("threshold muss > 0 sein")
    if rel_floor < 0 or abs_floor < 0:
        raise ValueError("rel_floor und abs_floor müssen >= 0 sein")


def _score(x: float, center: float, scale: float) -> float:
    delta = x - center
    if scale > 0:
        return delta / scale
    return 0.0 if delta == 0 else math.copysign(math.inf, delta)


def _robust_point(
    x: float, hist: Sequence[float], rel_floor: float, abs_floor: float
) -> tuple[float, float, float]:
    med = _median(hist)
    mad = _median([abs(v - med) for v in hist])
    scale = max(_MAD_TO_SIGMA * mad, rel_floor * abs(med), abs_floor)
    return med, scale, _score(x, med, scale)


def _day(days: Sequence[date] | None, i: int) -> date | None:
    return days[i] if days is not None else None


def robust_zscore(
    values: Sequence[Number],
    *,
    window: int = 14,
    min_history: int = 7,
    threshold: float = 3.5,
    rel_floor: float = 0.05,
    abs_floor: float = 0.0,
    direction: Direction = Direction.UP,
    days: Sequence[date] | None = None,
) -> list[Anomaly]:
    """Median/MAD gegen die letzten `window` Punkte vor dem aktuellen."""
    _check_common(threshold, rel_floor, abs_floor)
    if window < 2 or not 1 <= min_history <= window:
        raise ValueError("Es muss window >= 2 und 1 <= min_history <= window gelten")
    xs = _floats(values)
    out = []
    for i in range(min_history, len(xs)):
        hist = xs[max(0, i - window) : i]
        med, scale, score = _robust_point(xs[i], hist, rel_floor, abs_floor)
        if abs(score) >= threshold and _direction_ok(xs[i] - med, direction):
            out.append(
                Anomaly(
                    index=i,
                    value=xs[i],
                    expected=med,
                    score=score,
                    severity=_severity(abs(score) / threshold),
                    methods=("mad",),
                    reason=(
                        f"Median der letzten {len(hist)} Werte {med:.4g}, "
                        f"Skala {scale:.4g}, z={score:.3g}"
                    ),
                    day=_day(days, i),
                )
            )
    return out


def weekday_baseline(
    values: Sequence[Number],
    days: Sequence[date],
    *,
    weeks: int = 4,
    min_weeks: int = 3,
    threshold: float = 3.5,
    rel_floor: float = 0.10,
    abs_floor: float = 0.0,
    direction: Direction = Direction.UP,
) -> list[Anomaly]:
    """Vergleicht jeden Tag mit demselben Wochentag der letzten `weeks` Wochen."""
    _check_common(threshold, rel_floor, abs_floor)
    if not 1 <= min_weeks <= weeks:
        raise ValueError("Es muss 1 <= min_weeks <= weeks gelten")
    xs = _floats(values)
    if len(days) != len(xs):
        raise ValueError("values und days müssen gleich lang sein")
    for a, b in pairwise(days):
        if b - a != timedelta(days=1):
            raise ValueError("days muss lückenlos und aufsteigend sein (ein Wert pro Tag)")
    out = []
    for i in range(len(xs)):
        hist = [xs[i - 7 * k] for k in range(1, weeks + 1) if i - 7 * k >= 0]
        if len(hist) < min_weeks:
            continue
        med, scale, score = _robust_point(xs[i], hist, rel_floor, abs_floor)
        if abs(score) >= threshold and _direction_ok(xs[i] - med, direction):
            out.append(
                Anomaly(
                    index=i,
                    value=xs[i],
                    expected=med,
                    score=score,
                    severity=_severity(abs(score) / threshold),
                    methods=("weekday",),
                    reason=(
                        f"Median gleicher Wochentag ({len(hist)} Wochen) {med:.4g}, "
                        f"Skala {scale:.4g}, z={score:.3g}"
                    ),
                    day=days[i],
                )
            )
    return out


def ewma(
    values: Sequence[Number],
    *,
    alpha: float = 0.3,
    warmup: int = 7,
    threshold: float = 3.5,
    rel_floor: float = 0.05,
    abs_floor: float = 0.0,
    direction: Direction = Direction.UP,
    days: Sequence[date] | None = None,
) -> list[Anomaly]:
    """EWMA-Kontrollkarte; Mittel und Varianz werden nach dem Scoring nachgeführt."""
    _check_common(threshold, rel_floor, abs_floor)
    if not 0 < alpha <= 1:
        raise ValueError("alpha muss in (0, 1] liegen")
    if warmup < 1:
        raise ValueError("warmup muss >= 1 sein")
    xs = _floats(values)
    out: list[Anomaly] = []
    if not xs:
        return out
    mean, var = xs[0], 0.0
    for i in range(1, len(xs)):
        x = xs[i]
        scale = max(math.sqrt(var), rel_floor * abs(mean), abs_floor)
        score = _score(x, mean, scale)
        if i >= warmup and abs(score) >= threshold and _direction_ok(x - mean, direction):
            out.append(
                Anomaly(
                    index=i,
                    value=x,
                    expected=mean,
                    score=score,
                    severity=_severity(abs(score) / threshold),
                    methods=("ewma",),
                    reason=f"EWMA {mean:.4g} (alpha={alpha}), Skala {scale:.4g}, z={score:.3g}",
                    day=_day(days, i),
                )
            )
        diff = x - mean
        mean += alpha * diff
        var = (1 - alpha) * (var + alpha * diff * diff)
    return out


def step_change(
    values: Sequence[Number],
    *,
    relative: float = 0.5,
    absolute: float = 0.0,
    direction: Direction = Direction.UP,
    days: Sequence[date] | None = None,
) -> list[Anomaly]:
    """Sprung zum Vorwert, wenn relativ **und** absolut wesentlich."""
    if relative <= 0 or absolute < 0:
        raise ValueError("relative muss > 0 und absolute >= 0 sein")
    xs = _floats(values)
    out = []
    for i in range(1, len(xs)):
        prev, cur = xs[i - 1], xs[i]
        delta = cur - prev
        if delta == 0 or not _direction_ok(delta, direction) or abs(delta) < absolute:
            continue
        rel = math.inf if prev == 0 else abs(delta) / abs(prev)
        if rel < relative:
            continue
        rel_text = "von 0" if prev == 0 else f"{math.copysign(rel, delta) * 100:+.0f} %"
        out.append(
            Anomaly(
                index=i,
                value=cur,
                expected=prev,
                score=math.copysign(rel, delta),
                severity=_severity(rel / relative),
                methods=("step",),
                reason=f"Sprung {prev:.4g} -> {cur:.4g} ({rel_text}, {delta:+.4g} absolut)",
                day=_day(days, i),
            )
        )
    return out


def detect(
    values: Sequence[Number],
    method: str = "mad",
    *,
    days: Sequence[date] | None = None,
    **params: float | int | Direction,
) -> list[Anomaly]:
    """Ruft die Methode `method` (``mad``, ``weekday``, ``ewma``, ``step``) auf."""
    if method == "mad":
        return robust_zscore(values, days=days, **params)  # type: ignore[arg-type]
    if method == "weekday":
        if days is None:
            raise ValueError("Methode 'weekday' braucht days")
        return weekday_baseline(values, days, **params)  # type: ignore[arg-type]
    if method == "ewma":
        return ewma(values, days=days, **params)  # type: ignore[arg-type]
    if method == "step":
        return step_change(values, days=days, **params)  # type: ignore[arg-type]
    raise ValueError(f"Unbekannte Methode {method!r}; erlaubt: mad, weekday, ewma, step")


def detect_any(
    values: Sequence[Number],
    methods: Sequence[str] = ("mad", "step"),
    *,
    days: Sequence[date] | None = None,
) -> list[Anomaly]:
    """Mehrere Methoden mit Standardparametern; pro Index gewinnt der höchste Schweregrad."""
    merged: dict[int, Anomaly] = {}
    for method in methods:
        for a in detect(values, method, days=days):
            prev = merged.get(a.index)
            if prev is None:
                merged[a.index] = a
                continue
            best = a if a.severity > prev.severity else prev
            merged[a.index] = Anomaly(
                index=a.index,
                value=a.value,
                expected=best.expected,
                score=best.score,
                severity=max(a.severity, prev.severity),
                methods=tuple(sorted({*prev.methods, *a.methods})),
                reason=f"{prev.reason} | {a.reason}",
                day=a.day,
            )
    return [merged[i] for i in sorted(merged)]
