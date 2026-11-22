"""Bench und Regressionstor."""

from __future__ import annotations

from gradweight_finops.bench import digest, load_baseline, load_cases, run, summary_lines

REQUIRED_CATEGORIES = {
    "usage", "pricing", "fx", "anomaly", "routing",
    "budget", "forecast", "focus", "chargeback", "allocation",
}  # fmt: skip


def test_all_cases_pass() -> None:
    failed = [r for r in run() if not r.passed]
    assert not failed, "\n".join(summary_lines(failed))


def test_baseline_covers_exactly_the_cases() -> None:
    case_ids = [c["id"] for c in load_cases()]
    assert len(case_ids) == len(set(case_ids)), "doppelte Fall-IDs"
    assert set(load_baseline()) == set(case_ids)


def test_results_unchanged_against_baseline() -> None:
    """Regressionstor: jede Ergebnisänderung braucht eine bewusst neu erzeugte Baseline."""
    baseline = load_baseline()
    changed = [r.case_id for r in run() if r.digest != baseline[r.case_id]["digest"]]
    assert not changed, f"Ergebnisse geändert: {changed}; prüfen, dann scripts/make_baseline.py"


def test_every_case_is_documented_and_categories_complete() -> None:
    cases = load_cases()
    assert all(c.get("note") for c in cases)
    assert {c["category"] for c in cases} == REQUIRED_CATEGORIES
    regressions = [c for c in cases if c.get("regression")]
    assert len(regressions) >= 7  # je ein Fall pro behobenem Befund aus dem Review


def test_unknown_kind_and_exceptions_fail() -> None:
    results = run(
        [
            {"id": "x-1", "category": "x", "kind": "gibt-es-nicht", "input": {}, "expect": {}},
            {
                "id": "x-2",
                "category": "x",
                "kind": "cost",
                "input": {"model": "fehlt", "on": "2026-01-01", "usage": {}},
                "expect": {},
            },
        ]
    )
    assert [r.passed for r in results] == [False, False]
    assert "exception" in results[1].got
    assert digest({"a": 1}) == digest({"a": 1}) != digest({"a": 2})
