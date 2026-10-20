"""scripts/make-baseline.py — FinOps-Bench-Regression-Snapshot.

Läuft den FinOps-Bench und speichert den Moment-Zustand in
finops/bench_data/finops-bench-baseline.json.  tests/test_bench.py
lädt diese Baseline: ein grüner Case, der jetzt rot ist, blockt den
PR (analog: guardrails/scripts/make-baseline.py +
tests/test_bench_regression.py).

Benutzung:
  python3 scripts/make-baseline.py
  # (nach Änderung der Bench oder des Kernels ausführen und committen)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from finops.bench import run, BENCH_PATH  # noqa: E402

BASELINE = BENCH_PATH.parent / "finops-bench-baseline.json"


def main():
    with open(BENCH_PATH, encoding="utf-8") as f:
        data = json.load(f)
    results = run(data)
    payload = [
        {
            "id": r.case_id,
            "category": r.category,
            "passed": r.passed,
            "expected": r.expected,
            "got": r.got,
        }
        for r in results
    ]
    BASELINE.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                         encoding="utf-8")
    passed = sum(1 for r in results if r.passed)
    print(f"Baseline geschrieben: {BASELINE}")
    print(f"{passed}/{len(results)} Cases grün.")
    if not all(r.passed for r in results):
        print("WARNUNG: Einige Cases sind rot.  Baseline trotzdem "
              "geschrieben — bitte prüfen.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
