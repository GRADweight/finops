# AGENTS.md — GRADweight/finops

## Zweck
FinOps-Baustein der GRADweight GmbH: Kosten-Mess- und Steuerungs-Schicht
für KI- und Nutzungs-Kosten (deterministisch, null Netz, null externe
Abhängigkeit im Kern), lauffähig als Paket (`finops/`). 17 FinOps-Bench-Cases
in vier Kategorien (pricing, routing, budget, anomaly), 55 pytest-Tests,
CI grün auf Python 3.9 / 3.11 / 3.12. FinOps-Kontext 10/2026:
FinOps Foundation Framework 2025 (Scope), FinOps-for-AI Working Group,
FOCUS 1.2. Kein Framework-Fetisch: der Kern ist null-Netz;
OpenTelemetry / Langfuse / Cloud-billing sind optionale
Betriebsschichten, keine Voraussetzungen.

## Layout
- `finops/pricing.py`   — Token-Kostenrechnung: Price, UsageTier, LocalTCOInputs,
  DEFAULT_PRICES (illustrativ, 10/2026), Normalisierung inclusive -> exclusive
- `finops/scope.py`     — FinOps-Scope (Framework 2025) + Tagging + Validierung
- `finops/router.py`    — ModelRouter: Qualität x Budget x DSG x Kontext,
  fail-loud; standard_router() Factory
- `finops/budget.py`    — Budget / BudgetRegistry / AlertLevel
  (OK / WARN / THRESHOLD), Alerts vor Monatsende, fail-loud bei Block
- `finops/anomaly.py`   — Anomalie-Erkennung: RollingMedianDetector (MAD),
  StepChangeDetector, detect_any
- `finops/meter.py`     — CostMeter: verbucht, normalisiert Buckets (kein
  Doppelzählen), normalize_usage (exclusive), aggregiert
- `finops/showback.py`  — Showback / Chargeback: Zuordnung pro Scope / Team +
  chargeback_split
- `finops/bench_data/`  — finops-bench.json (17 Cases),
  finops-bench-baseline.json (Regression-Snapshot)
- `finops/bench.py`     — Bench-Runner: liest JSON, vergleicht mit expect, PASS/FAIL
- `finops/__main__.py`  — CLI: `python3 -m finops bench` / `demo`
- `tests/`              — 55 pytest-Tests (6 Dateien, 4 Kategorien)
- `scripts/`            — make-baseline.py (Regression-Snapshot-Generator)
- `examples/`           — demo.py (Showback-Report), smoke_test.py (5 Checks)
- `.github/workflows/finops-bench.yml` — CI (Py 3.9 / 3.11 / 3.12), kein Netz nötig
- `docs/`               — vorgehen.md, finops-framework-ai.md, technik-stack.md,
  kpi.md, referenzen.md, grenzen.md

## Befehle
```bash
uv venv && uv pip install -e ".[dev]"   # oder: pip install -e .[dev]
python3 -m finops bench        # FinOps-Bench: 17 dokumentierte Cases, null Netz
python3 -m finops demo         # kompletter Showback-Report (erfundene Daten)
python3 -m pytest -q           # 55 Tests
python3 scripts/make-baseline.py   # Regression-Snapshot neu schreiben
```

## Konventionen
- **Sprache**: Schweizer Hochdeutsch, «ss». Bestehende GRADweight-Repos
  verwenden in der Praxis Em-Dashes (—); finops folgt dem faktischen
  Hausstil. Vor Public-Readiness em-dash-Konsistenz prüfen.
- **Secrets**: ausschliesslich via `os.environ`, nie in Dateien oder Logs.
  `.env` ist nie zu lesen.
- **Determinismus**: der Kern ist null-Netz, null Zufall. CI ohne Internet.
- **Fail-loud**: Budget-Überschreitung und DSG-Verstoss blocken den Aufruf,
  sie leiten ihn nicht um. Warnung != Durchlass.
- **Normalisierung**: inclusive / exclusive an EINER Stelle im CostMeter;
  Price.cost() darf den Cache nicht erneut abziehen.
- **Branch-Modell**: `main` = Approved State; Änderungen nur via Squash-PR nach
  Gründer-Freigabe. `agent/<slug>` = laufende Agent-Arbeit.
- **Nie anfassen**: `material/` — interne Preismodelle, Decks,
  Angebotskataloge. Nicht in den git-Index (siehe .gitignore), nicht in
  der Historie (filter-repo-Vorgang bevor public).

## CI / Tests
CI-Workflow `finops-bench.yml`: FinOps-Bench -> pytest. 55 Tests, lokal grün.
`examples/smoke_test.py` ist ein Beweis der Lauffähigkeit (5 Checks),
kein produktiver Test.

## Grenzen (dokumentiert in docs/grenzen.md)
- Kein Kostenoptimierungs-Versprechen — der Kern ist ein Messwerkzeug.
- DEFAULT_PRICES ist illustrativ (10/2026); vor einem Einsatz eigene Preise.
- Kein Ersatz für die Finanzbuchhaltung; kein Auto-Mapping von
  Cloud-Rechnungen (FOCUS / Cloud-billing-Import = nächste Schicht).

## Status (10/2026)
- v0.1.0: 7 Bausteine, 55 Tests, 17 Bench-Cases, CI grün, null Netz im Kern
- Noch privat. Launch-Bereitschaft nach Gründer-Entscheid.
