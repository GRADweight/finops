"""Doku-Konsistenz: Zahlen und Quellen in README und docs sind gegen Code und Daten geprüft."""

from __future__ import annotations

import inspect
import json
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import gradweight_finops
from gradweight_finops import Budget, PriceCatalog, anomaly
from gradweight_finops.bench import load_cases
from gradweight_finops.focus_spec import FOCUS_VERSION, MANDATORY, SPEC_COMMIT
from gradweight_finops.forecast import Forecast

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
METHODS = (ROOT / "docs" / "methoden.md").read_text(encoding="utf-8")


_SKIP_DIRS = {".git", ".venv", "venv", "build", "dist", "__pycache__", ".mypy_cache", ".ruff_cache"}
_TEXT_SUFFIXES = {".md", ".py", ".toml", ".json", ".yml", ".yaml", ".csv", ".jsonl", ".txt", ""}


def tracked_text_files() -> list[Path]:
    """Versionierte Textdateien; ohne Git (z. B. im entpackten sdist) alle Dateien des Baums."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        paths = [ROOT / p for p in out]
    except (OSError, subprocess.CalledProcessError):
        paths = [
            p
            for p in ROOT.rglob("*")
            if not _SKIP_DIRS & set(p.relative_to(ROOT).parts) and p.name != "PKG-INFO"
        ]
    return sorted(p for p in paths if p.suffix in _TEXT_SUFFIXES and p.is_file())


def test_catalog_table_matches_catalog() -> None:
    rows = re.findall(
        r"^\| (\w+) \| ([\w.-]+) \| ([^|]+) \| ([\d.]+) \| ([\d.]+) \| ([\d.]+) "
        r"\| (\d{4}-\d{2}-\d{2}) \|$",
        README,
        re.M,
    )
    documented = set()
    for provider, model, period, inp, cache, out, retrieved in rows:
        documented.add(
            (provider, model, period.strip(), Decimal(inp), Decimal(cache), Decimal(out), retrieved)
        )
    actual = set()
    for e in PriceCatalog.default().entries:
        if e.valid_from is None and e.valid_until is None:
            period = "offen"
        elif e.valid_until is not None:
            period = f"bis {e.valid_until}"
        else:
            period = f"ab {e.valid_from}"
        actual.add(
            (
                e.provider,
                e.model,
                period,
                e.standard.input,
                e.standard.cache_read,
                e.standard.output,
                e.retrieved.isoformat(),
            )
        )
        for tier in e.tiers:
            actual.add(
                (
                    e.provider,
                    e.model,
                    f"{period}, Prompt > {tier.above} Token",
                    tier.standard.input,
                    tier.standard.cache_read,
                    tier.standard.output,
                    e.retrieved.isoformat(),
                )
            )
    assert documented == actual


def test_bench_numbers() -> None:
    cases = load_cases()
    m = re.search(r"führt (\d+) deterministische Fälle in (\d+) Kategorien", README)
    assert m, "Bench-Satz im README fehlt"
    assert int(m.group(1)) == len(cases)
    assert int(m.group(2)) == len({c["category"] for c in cases})
    r = re.search(r"(\d+) Fälle sichern frühere Fehler ab", README)
    assert r and int(r.group(1)) == sum(1 for c in cases if c.get("regression"))


def test_focus_claims() -> None:
    assert f"Version {FOCUS_VERSION}" in README
    assert f"Commit `{SPEC_COMMIT[:7]}`" in README
    m = re.search(r"(\d+) Pflichtspalten", README)
    assert m and int(m.group(1)) == len(MANDATORY)


def test_anomaly_and_budget_parameters_in_docs() -> None:
    mad = inspect.signature(anomaly.robust_zscore).parameters
    wd = inspect.signature(anomaly.weekday_baseline).parameters
    ew = inspect.signature(anomaly.ewma).parameters
    st = inspect.signature(anomaly.step_change).parameters
    assert f"Median der letzten {mad['window'].default} Tage" in README
    assert f"{int(mad['rel_floor'].default * 100)} % des Medians" in README
    assert f"letzten {wd['weeks'].default} Wochen" in README
    assert f"{int(wd['rel_floor'].default * 100)} % des Medians" in README
    assert f"alpha {ew['alpha'].default}" in README
    assert f"relativ ≥ {int(st['relative'].default * 100)} %" in README
    assert f"Schwelle {mad['threshold'].default}" in README
    sev = re.search(r"LOW < MEDIUM < HIGH ab dem 1-, ([\d.]+)- bzw.\s+(\d+)-Fachen", README)
    assert sev and anomaly._severity(float(sev.group(1))) is anomaly.Severity.MEDIUM
    assert anomaly._severity(float(sev.group(2))) is anomaly.Severity.HIGH
    floor = mad["rel_floor"].default * mad["threshold"].default * 100
    wfloor = wd["rel_floor"].default * wd["threshold"].default * 100
    assert f"Abweichung\nvon {floor:.1f} % ({wfloor:.0f} %)" in METHODS
    budget = inspect.signature(Budget).parameters
    assert f"WARNING (ab {int(budget['warn_at'].default * 100)} %)" in README
    assert f"EXCEEDED\n(ab {int(budget['block_at'].default * 100)} %)" in README
    warn = inspect.signature(Forecast.status).parameters["warn_at"].default
    assert f"AT_RISK ab {int(warn * 100)} %" in METHODS


def test_versions_consistent() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    version = pyproject["project"]["version"]
    assert version == gradweight_finops.__version__
    changelog = (ROOT / "CHANGELOG.md").read_text()
    assert re.search(r"^## \[([\d.]+)\]", changelog, re.M).group(1) == version  # type: ignore[union-attr]
    classifiers = [
        c
        for c in pyproject["project"]["classifiers"]
        if c.startswith("Programming Language :: Python :: 3.")
    ]
    minors = sorted(int(c.rsplit(".", 1)[1]) for c in classifiers)
    assert f"Python 3.{minors[0]} bis 3.{minors[-1]}" in README
    ci_file = ROOT / ".github" / "workflows" / "ci.yml"
    if not ci_file.exists():  # im sdist nicht enthalten
        return
    matrix = re.search(r"python-version: \[([^\]]+)\]", ci_file.read_text())
    assert matrix, "Test-Matrix fehlt"
    tested = {int(v.strip().strip('"').split(".")[1]) for v in matrix.group(1).split(",")}
    assert {minors[0], minors[-1]} <= tested, "kleinste und grösste Version müssen getestet werden"
    assert pyproject["project"]["requires-python"] == f">=3.{minors[0]}"
    assert pyproject["project"]["license"] == "MIT"
    assert "Development Status :: 4 - Beta" in pyproject["project"]["classifiers"]


def test_sources_are_listed() -> None:
    fixture_src = (ROOT / "tests" / "fixtures" / "provider_usage.py").read_text()
    urls = set(re.findall(r"https://[^\s,)]+", fixture_src))
    assert urls
    for url in sorted(urls):
        assert url.rstrip(".") in METHODS, f"Quelle {url} fehlt in docs/methoden.md"
    for entry in PriceCatalog.default().entries:
        assert entry.source in METHODS
    fx = json.loads((ROOT / "examples" / "fx-ecb-2026-07-01.json").read_text())
    assert fx["source"] in METHODS


def test_example_fx_matches_test_constant() -> None:
    from conftest import ECB_2026_07_01

    fx = json.loads((ROOT / "examples" / "fx-ecb-2026-07-01.json").read_text())
    assert {k: Decimal(v) for k, v in fx["rates"].items()} == {
        k: v for k, v in ECB_2026_07_01.rates.items() if k != "EUR"
    }


#: Öffentliche Repositories der Organisation, auf die verlinkt werden darf.
PUBLIC_REPOS = frozenset(
    {
        "guardrails",
        "autonomy",
        "finops",
        "orchestration",
        "rag",
        "shared-lib",
        "gradweight",
        "contactcenter",
        "platforms",
    }
)
LOCAL_PATH = re.compile(r"(?<![\w.])(/Users/|/home/|~/)")
ORG_LINK = re.compile(r"github\.com/GRADweight/([\w.-]+)", re.IGNORECASE)


@pytest.mark.parametrize("path", tracked_text_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_repository_hygiene(path: Path) -> None:
    """Generische Prüfung: keine lokalen Pfade, nur die Kontaktadresse, nur öffentliche Repos."""
    if path.name == "test_docs.py":  # enthält die Muster selbst
        return
    text = path.read_text(encoding="utf-8")
    assert not LOCAL_PATH.search(text), f"lokaler Pfad: {LOCAL_PATH.search(text)}"
    assert "ß" not in text, "Schweizer Rechtschreibung: ss statt ß"
    emails = set(re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)) - {"mail@gradweight.ch"}
    assert not emails, emails
    repos = {m.removesuffix(".git").lower() for m in ORG_LINK.findall(text)}
    assert repos <= PUBLIC_REPOS, f"Link auf nicht freigegebenes Repository: {repos - PUBLIC_REPOS}"


def test_fixture_provenance_claim() -> None:
    from fixtures.provider_usage import FIXTURES, PROVENANCE

    assert set(PROVENANCE) == {f[0] for f in FIXTURES}
    verbatim = sum(1 for v in PROVENANCE.values() if v == "wörtlich")
    m = re.search(r"Von den (\d+) Testfixtures .* sind (\d+) wörtlich", README, re.S)
    assert m, "Herkunftssatz im README fehlt"
    assert (int(m.group(1)), int(m.group(2))) == (len(FIXTURES), verbatim)
    n = re.search(
        r"wörtlich\s+aus offizieller Dokumentation oder offiziellen SDKs übernommen; (\d+)", README
    )
    assert n and int(n.group(1)) == len(FIXTURES) - verbatim


def test_sdist_contains_what_tests_need() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    include = set(pyproject["tool"]["hatch"]["build"]["targets"]["sdist"]["include"])
    testpaths = pyproject["tool"]["pytest"]["ini_options"]["testpaths"]
    assert set(testpaths) <= include, set(testpaths) - include
    assert {"examples", "src/gradweight_finops", "LICENSE"} <= include


def test_relative_links_exist() -> None:
    for doc in (ROOT / "README.md", ROOT / "docs" / "methoden.md", ROOT / "CONTRIBUTING.md"):
        for target in re.findall(r"\]\((?!https?://|#)([^)]+)\)", doc.read_text()):
            assert (doc.parent / target).exists(), f"{doc.name}: Link {target} fehlt"


def test_readme_has_english_abstract_and_limits() -> None:
    assert README.index("## In English") < README.index("## Worum es geht")
    abstract = README.split("## In English")[1].split("##")[0]
    assert 3 <= abstract.count(". ") + 1 <= 6
    assert "## Grenzen" in README
    # Früherer Doku-Umfang: 7037 Wörter (wc -w über README, QUICKSTART, docs/*.md
    # und weitere Markdown-Dateien im Commit 18513fb). Ziel: rund ein Drittel.
    # Gezählt wird Fliesstext ausserhalb von Codeblöcken; die Beispiele sind Tests.
    prose = re.sub(r"```.*?```", " ", README + "\n" + METHODS, flags=re.S)
    words = len(prose.split())
    assert words <= 0.4 * 7037, f"Doku zu lang ({words} Wörter Fliesstext)"
