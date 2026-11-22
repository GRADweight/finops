"""Schreibt die Bench-Baseline neu (nur bewusst, nach geprüfter Änderung).

Aufruf: ``python scripts/make_baseline.py``. Die Baseline enthält je Fall den
Status und einen SHA-256-Fingerabdruck des Ergebnisses; der Diff zeigt im
Review, welche Ergebnisse sich geändert haben.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from gradweight_finops.bench import run

OUT = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "gradweight_finops"
    / "bench_data"
    / "baseline.json"
)


def main() -> int:
    results = run()
    failed = [r.case_id for r in results if not r.passed]
    if failed:
        print(f"Baseline nicht geschrieben, Fälle fehlgeschlagen: {failed}", file=sys.stderr)
        return 1
    entries = [{"id": r.case_id, "passed": r.passed, "digest": r.digest} for r in results]
    OUT.write_text(json.dumps(entries, indent=1) + "\n", encoding="utf-8")
    print(f"{OUT}: {len(entries)} Fälle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
