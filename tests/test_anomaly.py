"""Anomalie-Erkennung: frühere Fehler, Methoden, Invarianten."""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from gradweight_finops import Direction, Severity, detect, detect_any
from gradweight_finops.anomaly import ewma, robust_zscore, step_change, weekday_baseline


def test_mad_zero_spike_is_detected() -> None:
    # Früher: MAD=0 -> nie Alarm. [100]*10 + [10000] ergab 0 Alarme.
    found = robust_zscore([100] * 10 + [10000])
    assert [(a.index, a.severity) for a in found] == [(10, Severity.HIGH)]
    assert found[0].expected == 100


def test_constant_series_no_alarm_and_rounding_noise_ignored() -> None:
    assert robust_zscore([100] * 30) == []
    # 1 % Rauschen bleibt unter der relativen Untergrenze (5 % des Medians).
    assert robust_zscore([100, 101, 100, 99, 100, 101, 100, 99, 100, 101]) == []


def test_step_from_zero_is_detected() -> None:
    # Früher: Vorwert 0 -> übersprungen. 0 -> 5 Mio. ergab 0 Alarme.
    found = step_change([0, 0, 0, 5_000_000], absolute=100)
    assert len(found) == 1 and found[0].severity is Severity.HIGH and math.isinf(found[0].score)
    assert "von 0" in found[0].reason


def test_step_requires_relative_and_absolute() -> None:
    assert step_change([1, 2], absolute=10) == []  # +100 %, aber nur 1 absolut
    assert step_change([1000, 1100], absolute=10) == []  # +10 %, relativ zu klein
    assert [a.index for a in step_change([1000, 2000], absolute=10)] == [1]


def test_severity_is_ordered_by_rank_not_text() -> None:
    # Früher: String-Vergleich, "medium" > "high".
    assert Severity.HIGH > Severity.MEDIUM > Severity.LOW
    assert max([Severity.MEDIUM, Severity.HIGH]) is Severity.HIGH


def test_severity_bands() -> None:
    base = [100.0] * 10
    # Skala = 5 (5 % von 100), Schwelle 3.5 -> LOW ab 117.5, MEDIUM ab 126.25, HIGH ab 152.5
    assert robust_zscore([*base, 120])[0].severity is Severity.LOW
    assert robust_zscore([*base, 130])[0].severity is Severity.MEDIUM
    assert robust_zscore([*base, 160])[0].severity is Severity.HIGH
    assert robust_zscore([*base, 117]) == []


def test_directions() -> None:
    series = [100.0] * 10 + [10.0]
    assert robust_zscore(series) == []
    assert [a.index for a in robust_zscore(series, direction=Direction.DOWN)] == [10]
    assert [a.index for a in robust_zscore(series, direction=Direction.BOTH)] == [10]
    assert step_change([10, 1], direction=Direction.DOWN, relative=0.5)[0].score < 0


def test_zero_baseline_with_abs_floor() -> None:
    zeros = [0.0] * 10
    assert robust_zscore([*zeros, 0.01], abs_floor=1.0) == []
    assert robust_zscore([*zeros, 50], abs_floor=1.0)[0].severity is Severity.HIGH
    assert math.isinf(robust_zscore([*zeros, 0.01])[0].score)


def test_weekday_baseline_ignores_weekly_pattern_but_flags_outlier() -> None:
    start = date(2026, 9, 7)  # Montag
    days = [start + timedelta(days=i) for i in range(35)]
    values = [5.0 if d.weekday() >= 5 else 100.0 for d in days]
    # Ohne Saisonalität sind alle Wochenenden «auffällig tief», mit Wochentagsbasis keines.
    assert len(robust_zscore(values, direction=Direction.BOTH)) >= 8
    assert weekday_baseline(values, days, direction=Direction.BOTH) == []
    values[-1] = 60.0  # Sonntag mit 60 statt 5
    found = weekday_baseline(values, days)
    assert [a.day for a in found] == [days[-1]]
    assert found[0].methods == ("weekday",)


def test_weekday_requires_contiguous_days() -> None:
    d = [date(2026, 1, 1), date(2026, 1, 3)]
    with pytest.raises(ValueError, match="lückenlos"):
        weekday_baseline([1, 2], d)
    with pytest.raises(ValueError, match="gleich lang"):
        weekday_baseline([1], d)
    with pytest.raises(ValueError, match="min_weeks"):
        weekday_baseline([1], [date(2026, 1, 1)], weeks=2, min_weeks=3)


def test_ewma_detects_shift_after_warmup() -> None:
    series = [10.0, 11, 9, 10, 10, 11, 9, 10, 10, 40]
    found = ewma(series)
    assert [a.index for a in found] == [9]
    assert ewma([]) == []
    assert ewma([10.0, 500.0], warmup=5) == []


def test_detect_dispatch_and_merge() -> None:
    series = [100] * 10 + [10000]
    merged = detect_any(series)
    assert len(merged) == 1
    assert merged[0].methods == ("mad", "step")
    assert merged[0].severity is Severity.HIGH
    assert detect(series, "ewma")[0].index == 10
    start = date(2026, 9, 7)
    with pytest.raises(ValueError, match="days"):
        detect(series, "weekday")
    assert (
        detect([Decimal(1)] * 30, "weekday", days=[start + timedelta(days=i) for i in range(30)])
        == []
    )
    with pytest.raises(ValueError, match="Methode"):
        detect(series, "prophet")


@pytest.mark.parametrize(
    "call",
    [
        lambda: robust_zscore([1], window=1),
        lambda: robust_zscore([1], threshold=0),
        lambda: robust_zscore([1], rel_floor=-1),
        lambda: ewma([1], alpha=0),
        lambda: ewma([1], warmup=0),
        lambda: step_change([1], relative=0),
        lambda: robust_zscore([float("nan")] * 8),
        lambda: robust_zscore([True] * 8),
    ],
)
def test_parameter_validation(call: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        call()  # type: ignore[operator]


# --- Invarianten (hypothesis) ---------------------------------------------------

values = st.lists(st.floats(min_value=0, max_value=1e6, allow_nan=False), min_size=0, max_size=60)


@given(
    st.floats(min_value=0, max_value=1e9, allow_nan=False), st.integers(min_value=0, max_value=60)
)
def test_constant_series_never_alarms(c: float, n: int) -> None:
    series = [c] * n
    for method in ("mad", "ewma", "step"):
        assert detect(series, method) == []


@given(values, st.floats(min_value=0.001, max_value=1000))
def test_mad_scale_invariance(series: list[float], factor: float) -> None:
    """Ohne absolute Untergrenze hängen Befunde nicht von der Einheit ab (Rappen, Franken)."""
    scaled = [v * factor for v in series]
    assume(all(math.isfinite(v) and (v == 0 or abs(v) > 1e-200) for v in scaled))
    a = [x.index for x in robust_zscore(series)]
    b = [x.index for x in robust_zscore(scaled)]
    # Rundungskanten an genau der Schwelle ausgenommen
    assume(all(abs(abs(x.score) - 3.5) > 1e-6 for x in robust_zscore(series)))
    assert a == b


@given(values)
def test_indices_valid_and_after_history(series: list[float]) -> None:
    for a in robust_zscore(series, min_history=7):
        assert 7 <= a.index < len(series)
        assert a.value == series[a.index]
    for a in detect_any(series):
        assert 0 <= a.index < len(series)


@given(st.floats(min_value=1, max_value=1e6), st.floats(min_value=1.0, max_value=100.0))
def test_larger_spike_never_lower_severity(base: float, k: float) -> None:
    small = robust_zscore([base] * 10 + [base * (1 + k)])
    big = robust_zscore([base] * 10 + [base * (1 + 2 * k)])
    if small:
        assert big and big[0].severity >= small[0].severity


def test_step_absolute_threshold_semantics() -> None:
    # docs/methoden.md: beim Standard absolute=0 alarmiert auch 0 -> 0.01.
    assert step_change([0, 0.01])[0].severity is Severity.HIGH
    assert step_change([0, 0.01], absolute=1) == []
    assert [a.index for a in step_change([0, 60], absolute=50)] == [1]
