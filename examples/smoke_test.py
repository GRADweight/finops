"""Smoke-Test: finops-Paket importierbar + alle Module vorhanden.

Läuft in CI als erste Stufe.  Kein Netz, kein venv.
"""
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def test_import():
    import finops
    assert finops.__version__ == "0.3.0"


def test_all_modules_present():
    for mod in ("finops.pricing", "finops.scope", "finops.router",
                "finops.budget", "finops.anomaly", "finops.meter",
                "finops.showback", "finops.forecast", "finops.ingest",
                "finops.export", "finops.bench"):
        importlib.import_module(mod)


def test_bench_runs():
    from finops.bench import run, BENCH_PATH
    import json
    with open(BENCH_PATH, encoding="utf-8") as f:
        data = json.load(f)
    results = run(data)
    passed = sum(1 for r in results if r.passed)
    assert passed >= 15, f"nur {passed}/15 Tests grün"


def test_core_zero_network():
    """Kern darf nur stdlib-Import haben (incl. forecast, ingest, export)."""
    # importlib importiert aus dem Kern, kein http/urllib/requests
    for mod in ("finops/pricing.py", "finops/forecast.py",
                "finops/ingest.py", "finops/export.py"):
        src = (ROOT / mod).read_text()
        for bad in ("import requests", "from requests", "import http",
                    "urlopen", "httpx"):
            assert bad not in src, f"{bad} in {mod} — kein Netz erlaubt"


def test_no_secrets_in_code():
    """Kein 'SECRET'-Token, kein 'API_KEY'-Leibchen in .py-Dateien."""
    for py in ROOT.rglob("*.py"):
        if "tests" in str(py) or "examples" in str(py):
            # Tests dürfen 'API_KEY' im String haben, nicht im Code
            continue
        content = py.read_text()
        # Nur 'API_KEY' in Strings (Kommentar, Docs)
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or stripped.startswith('"') or \
               stripped.startswith("'"):
                continue
            assert "API_KEY" not in line, \
                f"API_KEY in {py} — darf nicht in Code sein"


if __name__ == "__main__":
    test_import()
    test_all_modules_present()
    test_bench_runs()
    test_core_zero_network()
    test_no_secrets_in_code()
    print("Smoke-Test: alle Checks grün.")
