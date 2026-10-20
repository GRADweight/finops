"""finops/tests/test_bench.py — FinOps-Bench + Regression-Snapshot.

Die Bench ist das Kernstück: 18 dokumentierte Cases in 4 Kategorien,
deterministisch, null Netz.  Jeder Case trägt eine `note` mit der
Begründung (s. guardrails/guard/bench_data für das Vorbild).

tests/test_bench_regression.py blockt PRs, die einen Case brechen
(via finops/bench_data/finops-bench-baseline.json).
"""

import json
from pathlib import Path

from finops import bench as _bench
from finops.bench import run, BENCH_PATH


BASELINE = BENCH_PATH.parent / "finops-bench-baseline.json"


def load_bench():
    with open(BENCH_PATH, encoding="utf-8") as f:
        return json.load(f)


def test_all_cases_pass():
    results = run(load_bench())
    failed = [r for r in results if not r.passed]
    assert not failed, "Fehlende Cases:\n" + \
        "\n".join(r.line() for r in failed)


def test_bench_has_all_categories():
    results = run(load_bench())
    cats = {r.category for r in results}
    assert {"pricing", "routing", "budget", "anomaly",
            "forecast", "ingest"} <= cats


def test_bench_case_count_ge_15():
    results = run(load_bench())
    assert len(results) >= 15, f"Nur {len(results)} Cases erwartet mind. 15"


def test_bench_fail_loud_for_unknown_kind():
    # Ein Case mit unbekannter Art muss fehlschlagen, nicht still
    fake = {"cases": [{"id": "x", "category": "x", "kind": "unknown",
                       "input": {}, "expect": {}}]}
    results = run(fake)
    assert not results[0].passed


def test_bench_json_output_roundtrip():
    """Jede Zeile tragt PASS/FAIL — so prüft CI ohne JSON."""
    results = run(load_bench())
    assert all(("PASS" in r.line() or "FAIL" in r.line()) for r in results)


def test_bench_regression_against_baseline():
    """Wenn es eine Baseline gibt, blockt jeder neue PR,
    der einen Case bricht (s. guardrails/test_bench_regression.py).

    Baseline-Format: Liste aus {id, passed, ...}.  Wir vergleichen
    pro Case-Id: war in Baseline grün -> heute darf nicht mehr rot
    sein.
    """
    if not BASELINE.exists():
        return  # noch keine Baseline -> Skip
    with open(BASELINE, encoding="utf-8") as f:
        baseline = json.load(f)
    baseline_pass = {entry["id"]: bool(entry.get("passed", True))
                     for entry in baseline}
    current = run(load_bench())
    current_status = {r.case_id: r.passed for r in current}
    for cid, was_green in baseline_pass.items():
        if was_green:
            assert current_status.get(cid, False), \
                f"Regression: {cid} war in Baseline grün, ist jetzt rot"
