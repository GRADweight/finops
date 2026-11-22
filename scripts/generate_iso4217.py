"""Erzeugt src/gradweight_finops/iso4217.py aus der ISO-4217-Liste A.1 («List One»).

Quelle der Daten: Wartungsstelle SIX (List One). Verwendet wird die
CSV-Fassung des Frictionless-Data-Pakets https://github.com/datasets/currency-codes,
die List One und List Three von SIX zusammenführt. Aufruf (Wartung)::

    git clone https://github.com/datasets/currency-codes.git /pfad/currency-codes
    python scripts/generate_iso4217.py /pfad/currency-codes
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "gradweight_finops" / "iso4217.py"


def main(repo: str) -> int:
    root = Path(repo)
    commit = subprocess.run(  # noqa: S603
        ["git", "-C", str(root), "rev-parse", "HEAD"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    with (root / "data" / "codes-all.csv").open(encoding="utf-8", newline="") as handle:
        codes = sorted(
            {
                row["AlphabeticCode"]
                for row in csv.DictReader(handle)
                if row["AlphabeticCode"] and not row["WithdrawalDate"]
            }
        )
    lines = [
        '"""Aktuelle ISO-4217-Währungscodes (Liste A.1), generiert, nicht von Hand ändern.',
        "",
        "Quelle: SIX, ISO 4217 List One, über https://github.com/datasets/currency-codes",
        f"(Commit {commit}, data/codes-all.csv, Zeilen ohne WithdrawalDate).",
        "Erzeugt mit scripts/generate_iso4217.py.",
        '"""',
        "",
        f'SOURCE_COMMIT = "{commit}"',
        "",
        "CURRENT_CODES: frozenset[str] = frozenset(",
        "    {",
        *[f'        "{c}",' for c in codes],
        "    }",
        ")",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{OUT}: {len(codes)} Codes, Commit {commit}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
