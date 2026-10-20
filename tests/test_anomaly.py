"""finops/tests/test_anomaly.py — Anomalie-Erkennung.

Prüft MAD-Median (outlier-robust) und Step-Change (Token-Verbrauch
verdoppelt) — die zwei Methoden aus FinOps Foundation Anomaly
Detection.
"""

from finops.anomaly import (
    RollingMedianDetector,
    StepChangeDetector,
    detect_any,
    _median,
)


def test_median_helper():
    assert _median([1, 2, 3, 4, 5]) == 3
    assert _median([1, 2, 3, 4]) == 2.5


def test_step_change_detection():
    series = [100, 100, 100, 800, 100]
    a = StepChangeDetector(relative=0.5, absolute=100.0).detect(series)
    # 800 (index 3) und 100 (index 4, sprun runters) -> mind 1
    assert len(a) >= 1
    assert any(x.detected == "step_change" for x in a)


def test_mad_median_no_false_positive():
    # Konstante Reihe -> keine Anomalie
    series = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 100.0]
    a = RollingMedianDetector(window=7, z=3.5).detect(series)
    assert len(a) == 0


def test_mad_median_catches_spike():
    # [1,2,3,4,5,6,7, 100] -> 100 ist Anomaly
    series = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 100.0]
    a = RollingMedianDetector(window=7, z=3.5).detect(series)
    assert len(a) >= 1
    assert any(x.value == 100.0 for x in a)


def test_detect_any_merges():
    series = [100, 100, 100, 100, 100, 800, 100, 100]
    a = detect_any(series, window=7, relative=0.5, absolute=100.0)
    # Beide Detektoren finden den Spike bei index 5
    idxs = {x.index for x in a}
    assert 5 in idxs
    # Eventuell auch 'both'
    assert any(x.detected in ("step_change", "median", "both") for x in a)


def test_too_few_points_no_alert():
    series = [1.0, 2.0, 3.0]
    a = RollingMedianDetector(window=7, min_points=5).detect(series)
    assert len(a) == 0


def test_z_factor_tight_triggers():
    """Ein niedrigerer z (engere Schwelle) erkennt ein milde Bump,
    den ein hoher z laesst.

    Serie [1..8]: am Ende eine milde Anhebung (8) ueber eine
    natuerlich verstreute Basis (1..7).  Bei z=0.5 ist die MAD-Schwelle
    niedrig genug; 8 wird erkannt.  Bei z=3.5 bleibt es unter der
    Schwelle -> kein Alert.  Das zeigt: z steuert die Sensitivitaet.
    (Ein einzelner grosser Spike in fester Kette hat MAD=0 und
    wird per Konstruktion nicht erkannt — MAD ist robust, kein Z-Score.)
    """
    series = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    tight = RollingMedianDetector(window=7, z=0.5, min_points=5).detect(series)
    loose = RollingMedianDetector(window=7, z=3.5, min_points=5).detect(series)
    assert len(tight) >= 1       # tight erkennt den milde Bump
    assert len(tight) > len(loose)
    assert len(loose) == 0       # looser laesst ihn


def test_invalid_window_raises():
    try:
        RollingMedianDetector(window=1)
        assert False
    except ValueError:
        pass
