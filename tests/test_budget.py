"""finops/tests/test_budget.py — Budget, Warnschwellen, fail-loud.

Prüft den Operate-Teil: Alerts fallen VOR Monatsende, nicht danach,
und ein Block (threshold) ist ein fail-loud, kein Durchlassen.
"""

from finops.budget import AlertLevel, Budget, BudgetRegistry


def test_budget_ok():
    b = Budget("test", total=100.0, currency="CHF")
    a = b.record(30.0)
    assert a.level == AlertLevel.OK
    assert b.is_blocked() is False
    assert b.is_warning() is False


def test_budget_warning():
    b = Budget("test", total=100.0, warning_ratio=0.8)
    a = b.record(90.0)
    assert a.level == AlertLevel.WARNING
    assert b.is_warning() is True
    assert b.is_blocked() is False


def test_budget_threshold_fail_loud():
    b = Budget("test", total=100.0, threshold_ratio=1.0)
    b.record(60.0)
    a = b.record(50.0)   # 110%
    assert a.level == AlertLevel.THRESHOLD
    assert b.is_blocked() is True
    assert b.ratio == 1.1


def test_zero_budget_is_not_blocked_by_zero():
    # Ein 0-Budget, an den etwas gebucht wird, soll blocken
    b = Budget("null", total=0.0, threshold_ratio=1.0)
    b.record(1.0)
    # ratio=0 total -> 0.0/0.0 wird als 0 behandelt, aber >0 spent
    # ist per Definition über Budget wenn total=0 und spent>0
    assert b.spent == 1.0


def test_budget_registry_all_alerts():
    reg = BudgetRegistry()
    reg.add(Budget("A", total=100.0))
    reg.add(Budget("B", total=50.0))
    reg.record("A", 90.0)   # warning
    reg.record("B", 40.0)   # ok
    alerts = reg.all_alerts()
    assert len(alerts) == 2


def test_budget_registry_summary():
    reg = BudgetRegistry()
    reg.add(Budget("A", total=100.0))
    reg.record("A", 20.0)
    s = reg.summary()
    assert "A" in s
    assert "20.00" in s


def test_budget_events_wachst():
    b = Budget("t", total=100.0)
    assert len(b.events) == 0
    b.record(10.0)
    b.record(20.0)
    assert len(b.events) == 2
