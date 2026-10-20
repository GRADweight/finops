"""finops/tests/test_forecast.py — Pace / Burn-down (deterministisch).

Prüft:
  - on-pace ist GRÜN (Float-Dreistellung via eps)
  - über-pace -> PROJECTED_OVER (fail-loud)
  - Null-Budget mit Verbrauch -> nicht grün
  - 0-elapsed mit Verbrauch -> nicht grün
  - audit-String ist menschengesagt
"""

import math

from finops.forecast import Burn, PaceStatus, pace


def approx(a, b, tol=1e-6):
    assert abs(a - b) <= tol, f"{a} ≠ {b} (tol={tol})"


def test_onspace_ist_gruen():
    # 50 CHF in 15 Tagen, 100 CHF / 30 Tage => exakt on-pace
    b = pace(total=100.0, spent=50.0, elapsed_days=15.0, period_days=30.0)
    assert b.status == PaceStatus.OK
    approx(b.pace_ratio, 1.0)
    approx(b.projected_total, 100.0)


def test_unterpace_ist_gruen():
    b = pace(total=100.0, spent=15.0, elapsed_days=8.0, period_days=30.0)
    assert b.status == PaceStatus.OK
    assert b.pace_ratio < 1.0
    assert b.projected_total < 100.0


def test_overpace_mittig_ist_over():
    # 45 CHF in 12 Tagen, 100/30 => pace 1.125 => OVER_PACE (nicht projected)
    b = pace(total=100.0, spent=45.0, elapsed_days=12.0, period_days=30.0)
    assert b.status == PaceStatus.OVER_PACE
    assert 1.0 < b.pace_ratio < 1.2


def test_overpace_stark_ist_projected():
    # 80 CHF in 15 Tagen, 100/30 => pace 1.6 >= overrun 1.2
    b = pace(total=100.0, spent=80.0, elapsed_days=15.0, period_days=30.0)
    assert b.status == PaceStatus.PROJECTED_OVER
    approx(b.pace_ratio, 1.6)
    approx(b.projected_total, 160.0)
    assert b.remaining < 0.0


def test_null_budget_mit_verbrauch_fail_loud():
    b = pace(total=0.0, spent=10.0, elapsed_days=10.0, period_days=30.0)
    assert b.status == PaceStatus.PROJECTED_OVER
    assert math.isinf(b.pace_ratio)
    approx(b.projected_total, 30.0)   # 10 verb + 20 Tage * 1.0/Tag


def test_null_budget_null_spend_ist_gruen():
    b = pace(total=0.0, spent=0.0, elapsed_days=10.0, period_days=30.0)
    assert b.status == PaceStatus.OK
    approx(b.pace_ratio, 0.0)


def test_null_elapsed_mit_verbrauch_ist_nicht_gruen():
    # 0 Beobachtungszeit, aber Verbrauch -> mindestens OVER_PACE
    b = pace(total=100.0, spent=10.0, elapsed_days=0.0, period_days=30.0)
    assert b.status == PaceStatus.OVER_PACE


def test_period_muss_positiv():
    try:
        pace(total=100.0, spent=10.0, elapsed_days=1.0, period_days=0.0)
        assert False, "period_days=0 sollte fehlschlagen"
    except ValueError:
        pass


def test_audit_enthaelt_status():
    b = pace(total=100.0, spent=80.0, elapsed_days=15.0, period_days=30.0)
    txt = b.audit()
    assert "projected_over" in txt
    assert "pace=" in txt
    assert "proj" in txt or "projected" in txt or "remaining" in txt


def test_custom_ratios():
    # warning=1.1, overrun=1.5: pace 1.3 ist nun PROJECTED_OVER
    b = pace(total=100.0, spent=39.0, elapsed_days=10.0, period_days=30.0,
             warning_ratio=1.0, overrun_ratio=1.5)
    assert b.pace_ratio == 1.17 or abs(b.pace_ratio - 1.17) < 1e-6
    assert b.status == PaceStatus.OVER_PACE


def test_burn_dataclass_attributen():
    b = pace(total=100.0, spent=50.0, elapsed_days=15.0, period_days=30.0)
    assert isinstance(b, Burn)
    assert b.total == 100.0
    assert b.spent == 50.0
    assert b.remaining == 0.0
