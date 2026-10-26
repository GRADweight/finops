"""Erzeugt src/gradweight_finops/focus_spec.py aus dem offiziellen FOCUS-Repository.

Aufruf (Wartung, nicht Teil der Laufzeit)::

    git clone https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec.git /pfad/spec
    git -C /pfad/spec checkout v1.2
    python scripts/generate_focus_spec.py /pfad/spec

Gelesen werden die Spaltendefinitionen unter ``specification/columns/*.md``:
Column ID, Feature level, Allows nulls, Data type, erlaubte Werte sowie die
Zuordnung ServiceSubcategory -> ServiceCategory.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "gradweight_finops" / "focus_spec.py"
_PROPS = {"feature level", "allows nulls", "data type"}


def _table_rows(block: str) -> list[list[str]]:
    rows = []
    for line in block.splitlines()[2:]:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0]:
            rows.append(cells)
    return rows


def parse_column(text: str) -> dict[str, object] | None:
    m = re.search(r"^## Column ID\s*\n+\s*(\S+)", text, re.M)
    if not m:
        return None
    props = {}
    for key, value in re.findall(r"^\|\s*([A-Za-z ]+?)\s*\|\s*(.+?)\s*\|\s*$", text, re.M):
        if key.lower() in _PROPS:
            props[key.lower()] = value
    allowed: list[str] = []
    sub_parent: dict[str, str] = {}
    am = re.search(r"Allowed values:?\s*\n\s*\n((?:\|.*\n?)+)", text, re.I)
    if am:
        rows = _table_rows(am.group(1))
        if m.group(1) == "ServiceSubcategory":
            sub_parent = {r[1]: r[0] for r in rows}
            allowed = [r[1] for r in rows]
        else:
            allowed = [r[0] for r in rows]
    if m.group(1) == "ServiceCategory" and not allowed:
        tm = re.search(r"\| Service Category\s*\|.*\n\|[-: |]+\|\n((?:\|.*\n?)+)", text)
        if tm:
            allowed = [r[0] for r in _table_rows("x\nx\n" + tm.group(1))]
    return {
        "id": m.group(1),
        "feature_level": props["feature level"],
        "nullable": props["allows nulls"].strip().lower() == "true",
        "data_type": props["data type"],
        "allowed": allowed,
        "sub_parent": sub_parent,
    }


def main(spec_root: str) -> int:
    root = Path(spec_root)
    commit = subprocess.run(  # noqa: S603
        ["git", "-C", str(root), "rev-parse", "HEAD"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    columns = []
    for path in sorted((root / "specification" / "columns").glob("*.md")):
        parsed = parse_column(path.read_text(encoding="utf-8"))
        if parsed:
            columns.append(parsed)
    sub_parent: dict[str, str] = {}
    lines = [
        '"""FOCUS-1.2-Spaltendefinitionen (generiert, nicht von Hand ändern).',
        "",
        "Quelle: https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec",
        f"Tag v1.2, Commit {commit}, Dateien specification/columns/*.md.",
        "Erzeugt mit scripts/generate_focus_spec.py.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "from typing import NamedTuple",
        "",
        'FOCUS_VERSION = "1.2"',
        f'SPEC_COMMIT = "{commit}"',
        "",
        "",
        "class ColumnSpec(NamedTuple):",
        "    feature_level: str",
        "    nullable: bool",
        "    data_type: str",
        "    allowed: frozenset[str]",
        "",
        "",
        "COLUMNS: dict[str, ColumnSpec] = {",
    ]
    for c in columns:
        allowed = sorted(set(c["allowed"]))  # type: ignore[arg-type]
        sub_parent.update(c["sub_parent"])  # type: ignore[arg-type]
        allowed_src = "frozenset(" + repr(allowed) + ")" if allowed else "frozenset()"
        lines.append(
            f'    "{c["id"]}": ColumnSpec("{c["feature_level"]}", {c["nullable"]}, '
            f'"{c["data_type"]}", {allowed_src}),'
        )
    lines.append("}")
    lines.append("")
    lines.append("#: ServiceSubcategory -> erlaubte übergeordnete ServiceCategory")
    lines.append("SUBCATEGORY_PARENT: dict[str, str] = {")
    for sub, parent in sorted(sub_parent.items()):
        lines.append(f"    {sub!r}: {parent!r},")
    lines.append("}")
    lines.append("")
    lines.append("MANDATORY: frozenset[str] = frozenset(")
    lines.append('    name for name, spec in COLUMNS.items() if spec.feature_level == "Mandatory"')
    lines.append(")")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{OUT} geschrieben: {len(columns)} Spalten, Commit {commit}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
