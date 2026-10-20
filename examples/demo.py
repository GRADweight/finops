"""examples/demo.py — kompletter Showback-Bericht als Markdown.

Läuft den ganzen FinOps-Zyklus (Scope -> Meter -> Router ->
Budget -> Anomalie -> Showback -> Chargeback) mit erfundenen Daten
und schreibt einen Markdown-Bericht.  Kein Netz nötig.

Benutzung:
  python3 examples/demo.py > finops-report.md
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from finops.__main__ import cmd_demo  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(cmd_demo([]))
