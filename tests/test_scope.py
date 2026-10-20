"""finops/tests/test_scope.py — Scope, Tagging, Showback, Chargeback.

Prüft den FinOps Framework 2025 Kernbegriff (Scope) und die
Kostenzuordnung (Showback/Chargeback) — die Basis für
Showback-first, Chargeback-später.
"""

from finops.scope import ProviderScope, Scope, Tagging
from finops.showback import (
    ShowbackReport,
    chargeback_split,
    showback_by_scope,
)


def test_tagging_default_valid():
    t = Tagging()
    assert t.validate() == []


def test_tagging_invalid_env_rejected():
    t = Tagging(environment="production")
    errors = t.validate()
    assert any("environment" in e for e in errors)


def test_scope_key_stable():
    t = Tagging(project="x", team="y", environment="prod")
    # environment=prod ist der Default, sensitivity=low ist Default.
    #  key() schliesst leere Werte aus, aber Standardwerte nicht.
    assert t.key() == "project=x|team=y|environment=prod|sensitivity=low"


def test_scope_defaults_use_case_to_name():
    sc = Scope(name="KI-Innerdienst", owner="A", budget=100.0)
    tag = sc.tag_for()
    assert tag.use_case == "KI-Innerdienst"


def test_scope_override():
    sc = Scope(name="KI-Innerdienst", owner="A", budget=100.0,
               tagging=Tagging(project="x", team="AI-CX"))
    tag = sc.tag_for(use_case="RAG", environment="test")
    assert tag.use_case == "RAG"
    assert tag.environment == "test"
    assert tag.team == "AI-CX"


def test_scope_provider_default():
    sc = Scope(name="s", owner="o", budget=1.0)
    assert sc.provider == ProviderScope.IAAS


def test_chargeback_split_normalisiert():
    s = chargeback_split(100.0, {"A": 2, "B": 1, "C": 1})
    assert abs(s["A"] - 50.0) < 1e-9
    assert abs(s["B"] - 25.0) < 1e-9
    assert abs(s["C"] - 25.0) < 1e-9
    assert abs(sum(s.values()) - 100.0) < 1e-9


def test_chargeback_zero_total():
    s = chargeback_split(0.0, {"A": 1, "B": 1})
    assert all(v == 0.0 for v in s.values())


def test_chargeback_zero_shares_equal_split():
    s = chargeback_split(100.0, {"A": 0, "B": 0})
    assert s["A"] == 50.0
    assert s["B"] == 50.0


def test_showback_report_render():
    r = ShowbackReport(name="Team X", total=42.0, trend=0.2,
                       by_use_case={"RAG": 30.0, "OCR": 12.0})
    text = r.as_text()
    assert "Team X" in text
    assert "42.00" in text
    assert "+" in text  # Trend +20%


def test_showback_by_scope_detects_over_budget():
    class FakeMeter:
        by_scope = {"KI-Innerdienst": 600.0}
    sc = Scope(name="KI-Innerdienst", owner="AI", budget=500.0)
    reports = showback_by_scope(FakeMeter(), [sc])
    assert len(reports) == 1
    assert "über Budget" in reports[0].alert


def test_scope_audit_contains_budget():
    sc = Scope(name="KI-Innerdienst", owner="AI-CX", budget=500.0,
               provider=ProviderScope.PAAS)
    text = sc.audit()
    assert "KI-Innerdienst" in text
    assert "500" in text
    assert "paas" in text
