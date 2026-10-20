# Quickstart

> **3 Minuten:** `finops` läuft, ohne Installation, ohne Netz.
> Nicht ein Setup — ein Beweis.

---

## 1. Mit uv (empfohlen)

```bash
uv venv
uv pip install -e ".[dev]"
python3 -m finops bench      # 17 FinOps-Bench-Cases, null Netz
uv run pytest -q             # 55 Tests
```

## 2. Ohne Installation (nur Standard-Python)

```bash
python3 -m finops bench
python3 -m finops demo       # kompletter Showback-Report
python3 examples/demo.py     # Dito
python3 examples/smoke_test.py  # 5 Checks (import, null Netz, null Secrets)
```

`finops` hat **null externe Abhängigkeit im Kern** — der einzige
Grund für `uv` ist `pytest` für die Testsuite.

---

## 3. Ein Scope und ein Meter (60 Sekunden)

```python
from finops import CostMeter, PriceCatalog, Scope, Tagging, Budget
from finops.budget import BudgetRegistry

# 1. Scope (FinOps Framework 2025)
scope = Scope(
    name="KI-Innendienst-September",
    owner="Team: AI-CX",
    budget=500.0,
    tagging=Tagging(project="innendienst", team="AI-CX",
                    cost_center="CX-01",
                    environment="prod",
                    workload="inference",
                    sensitivity="medium"),
)

# 2. Budget
reg = BudgetRegistry()
reg.add(Budget(name=scope.name, total=scope.budget, currency="CHF"))

# 3. Meter
meter = CostMeter(catalog=PriceCatalog.default(), registry=reg)

# 4. Ein Aufruf (OpenAI-inclusive-usage)
rec = meter.record_call(
    "gpt-4o-mini",
    {"input_tokens": 12000, "output_tokens": 3000, "cached_tokens": 4000},
    scope=scope,
    budget_name="KI-Innendienst-September",
    currency="CHF",
)
print(rec.input_tokens, rec.cached_tokens, rec.cost)
# 8000  4000  0.003 (nicht 12000 — Cache ist abgezogen)
```

**Das ist der ganze finops-Kern.**

---

## 4. Was der Kern beweißt (5 Sekunden)

```bash
python3 -m finops bench
```

```
[PASS] p-01   (pricing)  erwartet=erwartet OK  erhalten=erwartet OK
[PASS] p-02   (pricing)  ...
...
17/17 bestanden (100%)
```

Jeder Case ist eine Behauptung im README,
beweißt mit einem Test
(see
`finops/bench_data/finops-bench.json`).

---

## 5. Nächste Schritte

- [`docs/vorgehen.md`](docs/vorgehen.md) — der komplette Ablauf (90 Tage)
- [`docs/technik-stack.md`](docs/technik-stack.md) — wo finops im System läuft
- [`docs/kpi.md`](docs/kpi.md) — KPI-Raster (Unit Economics, Chargeback)
- [`docs/grenzen.md`](docs/grenzen.md) — was der Kern NICHT kann

**Was finops NICHT tut:**
keine Cloud-Billing-Rechnung
automatisch
importieren
(s.
`docs/grenzen.md`),
keinen
Auto-Optimierung
(s.
`docs/vorgehen.md`
Rolle
3),
keine
Finanzbuchhaltung
(s.
`docs/technik-stack.md`
Schicht
4).
