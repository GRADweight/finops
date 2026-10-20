# KPI-Raster (Unit Economics + Showback/Chargeback)

> **Zweck:** Die KPIs, die ein KMU braucht, um KI-Kosten in
> Geschäftswert zu übersetzen. Nicht «wir haben ein Dashboard», sondern
> ein konkretes Raster — jede KPI ist ein Wert, den man in `finops`
> berechnet, und der in einem Bericht steht.
>
> **Status:** Doku (10/2026).  Werte sind illustrativ, kein Vertrag.

---

## Die vier KPI-Gruppen

| Gruppe | KPI | Einheit | finops-Modul |
|---|---|---|---|
| **1. Unit Economics** | Cost per Token, Cost per Task, ROI | CHF | `Price`, `CostAggregation` |
| **2. Budget** | Budget-Nutzung, Alerts/Woche, Chargeback/Team | % , CHF | `Budget`, `BudgetRegistry`, `chargeback_split` |
| **3. Operate** | Anomalie-Rate, Token-Spitze/Woche | Anomalien | `anomaly.detect_any` |
| **4. Quality** | Cost-per-Task vs. Quality | CHF / Q | `ModelRouter` + `quality_target` |

---

## KPI 1 — Unit Economics: Cost per Token

Der einfachste Wert: der Preis pro Token.

```python
from finops import Price
p = Price("gpt-4o-mini", 0.15, 0.60, cached=0.075)
cost_per_1M_input  = p.input              # 0.15 USD
cost_per_1M_output = p.output             # 0.60 USD
cost_per_token_in  = p.input / 1_000_000  # 0.00000015 USD
```

Das wichtigste für ein KMU ist «Cost per Successful Task» — die Kosten
*einer gelösten Aufgabe*, nicht das Token allein.

```python
from finops.pricing import CostAggregation
agg = CostAggregation()
agg.call_count = 1000          # 1000 Aufrufe
agg.total_cost = 500.0         # 500 CHF
erfolgreich = 800              # Mensch-Zuordnung: wie viele haben gestimmt
cost_per_success = agg.total_cost / erfolgreich   # 0.625 CHF/Aufgabe
```

Was finops NICHT kann: automatisch `erfolgreich` zu erkennen.
`cost-per-call` ist Automatik; `cost-per-successful` ist ein
Betreib-Entscheid (s. `docs/grenzen.md`).

---

## KPI 2 — Showback-Rate

Jeder Scope sieht pro Monat seinen Bericht.

```python
from finops.showback import showback_by_scope
reports = showback_by_scope(meter, [scope1, scope2, scope3])
for r in reports:
    print(r.as_text())
```

Ergebnis: ein Markdown-Report pro Scope pro Monat. Kein Grafana, kein
Cloud-Dashboard — ein Textausdruck, den man in einen PDF-Workflow gibt.

---

## KPI 3 — Anomalie-Rate

Pro Woche: wie viele Anomalien fielen.

```python
from finops.anomaly import detect_any
series_week = [50, 80, 70, 90, 100, 450, 120, 80]
anomalies = detect_any(series_week, window=7, relative=0.5, absolute=100.0)
len(anomalies)   # 2  (index 5 + index 6)
```

Erwartung: maximal 1–2 Anomalien pro Woche. Über 5 pro Woche zeigt ein
Problem — ein Scope mit einem Bug.

---

## KPI 4 — Quality vs. Cost

Beim Quality-Niveau, das genügt, wo ist der günstigste Punkt.

```python
from finops.router import standard_router
router = standard_router()
for q in [0.80, 0.85, 0.90, 0.93, 0.95, 0.99]:
    d = router.route(quality_required=q, sensitivity_requested="low",
                     budget_per_call=10.0, context_tokens=4000)
    print(f"Quality {q:.2f}: {d.chosen}")
```

Ergebnis: Quality 0.85 → `m-local` (0.0), Quality 0.93 → `m-big`
(0.025), Quality 0.99 → FAIL-LOD (kein Modell). Ein KMU wählt den Punkt,
wo Quality genügt und Cost niedrig ist.

---

## KPI 5 — Chargeback

Pro Team, pro Monat: ein Chargeback-Split.

```python
from finops.showback import chargeback_split
split = chargeback_split(1000.0, {
    "Team AI-CX": 5000,   # Token
    "Team AI-HR": 2000,
    "Team AI-DL": 3000,
})
# AI-CX: 500, AI-HR: 200, AI-DL: 300
```

Ergebnis: ein Chargeback-Split pro Monat pro Team. PDF-Export ist ein
Betreib-Werkzeug (nicht finops).

---

## KPI 6 — Pace (v0.2.0): Kommt man im Budget raus?

Pro Scope, pro Woche: wie steht das Tempo?

```python
from finops import pace, PaceStatus
b = pace(total=500.0, spent=380.0, elapsed_days=18.0, period_days=30.0)
b.audit()
# [projected_over] pace=1.267 projected=633.33 total=500.00 remaining=-133.33
```

- `pace_ratio` = (spent/elapsed) / (total/period) — 1.0 = exakt im Tempo
- `projected_total` = was man am Monatsende hat (Linear-Extrapolation)
- `status`: OK / OVER_PACE / PROJECTED_OVER — fail-loud, nie still

Ergebnis: der Alert fällt **vor** Monatsende, nicht danach.
`tests/test_forecast.py` — 11 Tests, incl. fail-loud Edge-Cases.

---

## KPI 7 — FOCUS-Import (v0.2.0): Rechnung → Meter

Pro Monat, pro Cloud-Anbieter: ein FOCUS-JSON-Import.

```python
from finops import parse_focus
summary = parse_focus(doc, currency="USD")  # bare-list oder {meta, resources}
summary.total       # 52.0
summary.by_account  # {"AWS-Prod": 42.50, "OpenAI": 9.50}
for ln in summary.lines:
    ln.as_meter_record()  # -> Meter-Vokabular (cost, model, tags)
```

Ergebnis: ein Cloud-Billing-Rechnung im Meter, ohne Token-Usage
(kein Doppelzählen, kein Currency-Mischen).
`tests/test_ingest.py` — 11 Tests, incl. fail-loud Currency-Mismatch.

---

## KPI-Export

Was finops exportiert: Text/Markdown pro Monat (Showback, Chargeback),
pro Woche (Anomalie), pro Aufruf (Cost-per-Call), pro Modell
(Cost-per-Token).

Was finops NICHT exportiert: CSV, PDF, Slack, Grafana (s.
`docs/grenzen.md`).

---

## Maturity-KPIs (FinOps Framework)

| Maturity | KPI | finops |
|---|---|---|
| **Crawl** | Showback/Monat, Budgets/Scope | ja: `Scope`, `Budget`, `Showback` |
| **Walk** | Anomalie/Woche, Router in 3 Projekten, Chargeback/Monat | ja: `anomaly`, `ModelRouter`, `chargeback` |
| **Run** | Auto-Optimize, Cloud-native, Chargeback-API | nein: nicht gebaut |

Ein KMU beginnt bei Crawl, läuft zu Walk, entscheidet sich für Run
(nur beim grossen Betrieb).
