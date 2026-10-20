# Das Vorgehen

> **Zweck:** Ein konkreter, praxiserprobter Ablauf, wie ein Schweizer KMU
> AI FinOps aufbaut — nicht mit einem Tool, sondern mit einem
> **drei-Phasen-Zyklus** (Inform → Optimize → Operate, nach FinOps
> Foundation), in dem jeder Schritt ein lauffähiger Baustein aus
> `finops/` ist.
>
> **Status:** Dieses Vorgehen ist ein Entwurf (10/2026).  Es ist
> beweisbar (Tests, Bench), aber es ist kein Standard.  Es wird
> weiterentwickelt.
>
> **Voraussetzung:** Ein GRADmap-Repo (governance) ist vorhanden.  finops
> setzt auf ein KI-Register und ein G0-Gate auf — ohne diese gibt es
> keinen Rahmen fürs Finops-Budget (s. `docs/grenzen.md`).

---

## Der Zyklus (FinOps Framework)

FinOps Foundation (2025) definiert drei Phasen, die als Zyklus laufen:

```
        INFORM                OPTIMIZE              OPERATE
   ┌────────────┐      ┌────────────┐      ┌────────────┐
   │ Sichtbar-   │───►  │ Optimieren │───► │ Verbessern │
   │ machen      │      │ (Auswahl)  │      │ (Steueren) │
   │             │      │            │      │             │
   │  - Meter     │      │  - Router  │      │  - Anomaly  │
   │  - Showback  │      │  - Pricing │      │  - Alerts   │
   │  - Tagging   │      │  - Locals  │      │  - Chargebk │
   └────────────┘      └────────────┘      └─────┬──────┘
         ▲                                          │
         └──────────────────────────────────────────┘
```

| Phase | Baustein in finops | Was passiert |
|---|---|---|
| **Inform** | `CostMeter`, `Showback` | Sichtbarmachen: Wo geht das Geld?  Wer nutzt?  Wie viel pro Aufgabe?  Alle Token, alle Aufrufe, alle Scopes. |
| **Optimize** | `ModelRouter`, `PriceCatalog`, `LocalTCO` | Auswählen: Günstigst bei Qualität, DSG, Budget.  Locales vs. Cloud.  Prompt-Caching.  Kontext-Kompression. |
| **Operate** | `BudgetRegistry`, `Anomaly`, `Chargeback`, `Pace` | Halten: Alerts vor Monatsende.  Anomalie-Erkennung.  Chargeback auf Nutzer.  Pace / Burn-down: kommt man im Budget raus? |

Der Zyklus läuft **kontinuierlich**: jeder Operate-Befund fliessen in den
nächsten Inform-Schritt ein.  Kein einmaliger Setup, keine jährliche
Review.   FinOps ist ein Betrieb, keinProjekt.

---

## Rolle 1: Der erste Inform-Schritt (Woche 1-2)

**Ziel:** Ein Team sieht, wo sein KI-Budget hingeht.

### 1.1. Scope-Definition

Jeder Scope ist ein Segment von Ausgaben mit einem einzigen
Owner.  In finops:

```python
from finops import Scope, Tagging, ProviderScope

scopes = [
    Scope(
        name="KI-Innendienst-September",
        owner="Team: AI-CX",
        budget=500.0,
        tagging=Tagging(
            project="innendienst",
            team="AI-CX",
            cost_center="CX-01",
            environment="prod",
            workload="inference",
            sensitivity="medium",
        ),
        provider=ProviderScope.PAAS,
        notes="RAG-Innendienst: gpt-4o-mini + lokales Ollama-Fallback.",
    ),
    Scope(
        name="Fine-Tuning-Quartal",
        owner="Team: AI-DL",
        budget=3000.0,
        tagging=Tagging(
            project="ft-q3",
            team="AI-DL",
            cost_center="DL-02",
            environment="train",
            workload="training",
            sensitivity="low",
        ),
        provider=ProviderScope.IAAS,
        notes="Fine-Tuning gpt-4o auf internem Korpus, 1 GPU-Monat.",
    ),
]
```

**Beweis:** `tests/test_scope.py` — 11 Tests für Scope, Tagging,
Validierung, Key-Stabilität.

### 1.2. Meter-Aufbau

Ein Meter verbucht alle Aufrufe, aggregiert nach Scope, Tag und Modell:

```python
from finops import CostMeter

meter = CostMeter()
for scope in scopes:
    reg = BudgetRegistry()
    reg.add(Budget(name=scope.name, total=scope.budget, currency="CHF"))
    meter_registry = CostMeter(registry=reg)
    # ...
```

**Beweis:** `tests/test_pricing.py::test_catch_double_count_via_meter`
— beweißt, dass inclusive OpenAI-usage ohne Doppelzählung verbucht wird.

### 1.3. Showback-Bericht

```python
from finops.showback import showback_by_scope
reports = showback_by_scope(meter, scopes)
for r in reports:
    print(r.as_text())
```

**Erwartung am Ende Woche 2:** Jeder Scope-Owner sieht seinen
Bericht.  Kein finanzieller Druck (Showback, nicht Chargeback).  Das
ist ein FinOps-Prinzip — Sichtbar-Machen vor Anrechen.

---

## Rolle 2: Der erste Optimize-Schritt (Woche 3-4)

**Ziel:** Team wählt Modelle anhand von Qualität, Budget und DSG,
nicht anhand von Intuition.

### 2.1. Router-Standard

```python
from finops.router import ModelRouter, standard_router
router = standard_router()
decision = router.route(quality_required=0.85, sensitivity_requested="low",
                        budget_per_call=0.05, context_tokens=4000)
print(decision.chosen, decision.audit())
```

**Ergebnis:** `chosen=m-local` (Ollama, qwen3.6:35b), q_meet=True,
budget_met=True — bei sens=low, quality=0.85.  Bei sens=high:
`chosen=m-local` (DSG-geschützt).  Bei quality=0.93: `chosen=m-big`
(OpenAI, teurer, aber nötig).

### 2.2. Token-Normalisierung

```python
from finops.meter import normalize_usage
# OpenAI: inclusive
print(normalize_usage({"input_tokens": 1000, "cached_tokens": 300,
                       "output_tokens": 100}))
# {'input_tokens': 700, 'output_tokens': 100, 'cached_tokens': 300}

# Anthropic: exclusive (Aufrufer übergibt input_non_cached)
print(normalize_usage({"input_non_cached": 700, "cached_tokens": 300,
                       "output_tokens": 100}))
# {'input_tokens': 700, 'output_tokens': 100, 'cached_tokens': 300}
```

**Beweis:** `tests/test_pricing.py` — 10 Tests für Normalisierung
(beide Konventionen, kein Doppelzählen).

### 2.3. Lokales vs. Cloud (DSG-Ersatz)

```python
from finops.pricing import LocalTCOInputs
tco = LocalTCOInputs(gpu_hours=720, gpu_count=1, gpu_hour_cost=0.5,
                     host_cost=100, operator_cost=50)
print(tco.monthly_cost())                 # 510 CHF/Mo
print(tco.per_inference_cost(50000))      # 0.0102 CHF/Inferenz
```

**Beweis:** `tests/test_pricing.py::test_local_tco_rechner`.

Wenn `per-inference < cloud-cost-per-call`: lokales Modell ist
günstiger.  Das ist ein klarer, berechenbarer Vergleich.

---

## Rolle 3: Der erste Operate-Schritt (Woche 5-6)

**Ziel:** Alerts fallen, bevor die Rechnung kommt.

### 3.1. Budget mit Alerts

```python
from finops.budget import BudgetRegistry, Budget

reg = BudgetRegistry()
reg.add(Budget(name="KI-Innendienst-September", total=500.0,
               currency="CHF", warning_ratio=0.8, threshold_ratio=1.0))

reg.record("KI-Innendienst-September", 300.0)   # OK
reg.record("KI-Innendienst-September", 300.0)   # WARNING (80%)
reg.record("KI-Innendienst-September", 100.0)   # THRESHOLD (100%)
print(reg.all_alerts())
```

**Ergebnis:** Drei Alerts, einer THRESHOLD.  Team sieht, wer über
Budget ist.

### 3.2. Anomalie-Erkennung

```python
from finops.anomaly import detect_any

series = [50, 80, 70, 90, 100, 450, 120, 80]   # 450 ist der Spike
alerts = detect_any(series, window=7, relative=0.5, absolute=100.0)
for a in alerts:
    print(f"index {a.index}: {a.detected} — {a.reason}")
```

**Ergebnis:** `index 5: step_change (severity=high) — Step: 100.00
→ 450.00 (+350%, 350.00 absolut)`.  Vor der Rechnung.

### 3.3. Chargeback

# 4 Nutzer teilen sich ein Shared-Cloud-Account
split = chargeback_split(100.0, {
    "Team AI-CX": 3,   # 3x mehr Tokens
    "Team AI-HR": 1,
    "Team AI-DL": 2,
})
for name, cost in split.items():
    print(f"{name}: {cost:.2f} CHF")
# Team AI-CX: 50.00, Team AI-HR: 16.67, Team AI-DL: 33.33
```

**Ergebnis:** Chargeback-Report pro Team.  Nicht mehr «wer nutzt was»,
sondern «wer zahlt was».

### 3.4. Pace / Burn-down (kommt man im Budget raus?)

Die Anomalie erkennt den *Spike*, der Pace sagt, was das Tempo
am Monatsende macht — zwei verschiedene Fragen, zwei Bausteine:

```python
from finops import pace

# 380 CHF von 500 CHF nach 18 von 30 Tagen:
b = pace(total=500.0, spent=380.0, elapsed_days=18.0, period_days=30.0)
print(b.audit())
# [projected_over] pace=1.267 projected=633.33 total=500.00 remaining=-133.33 days_to_zero=23.7
# => 633 CHF projiziert bei 500 Budget.  Kein Durchlassen ohne Warnung.
```

Vier Status: `OK` (im Tempo), `OVER_PACE` (schneller, aber noch
erreichbar), `PROJECTED_OVER` (landet über Budget), und —
fail-loud — null Budget mit Verbrauch ist nie `OK`.

**Beweis:** `tests/test_forecast.py` — 11 Tests für Pace, Burn-down,
fail-loud Edge-Cases (Null-Budget, null-Ellapsed, custom Ratios).

### 3.5. FOCUS-Import (Rechnung → Meter)

Ein Cloud-Anbieter liefert FOCUS 1.2; der Meter braucht
Token-Usage.  `parse_focus` macht die Brücke — deterministisch,
null Netz, fail-loud bei Currency-Mismatch:

```python
from finops import parse_focus

summary = parse_focus([
    {"resourceId": "i-1", "accountName": "AWS-Prod", "service": "AmazonEC2",
     "region": "eu-west-1", "period": "2026-08", "cost": 42.50, "currency": "USD"},
    {"resourceId": "m-1", "accountName": "OpenAI", "service": "gpt-4o-mini",
     "region": "--", "period": "2026-08", "cost": 9.50, "model": "gpt-4o-mini"},
], currency="USD")
print(summary.audit())
# FOCUS: 2 Lines, 52.00 USD
#   AWS-Prod: 42.50
#   OpenAI: 9.50
# Jede Line -> as_meter_record() -> Meter-Vokabular
```

**Beweis:** `tests/test_ingest.py` — 11 Tests für FOCUS-JSON,
bare-list, `meta+resources`, Currency-Mismatch fail-loud,
`as_meter_record()`-Kompatibilität.

---

## 90-Tage-Plan (ein KMU mit 10 KI-Projekten)

| Woche | Phase | Was passiert | Baustein in finops |
|---|---|---|---|
| 1-2 | Inform | 5 Scopes definieren, Meter aufbauen, erster Showback | `Scope`, `CostMeter` |
| 3-4 | Optimize | Router in 3 Projekten einsetzen, Cache aktivieren, 2 locales evaluieren | `ModelRouter`, `LocalTCO` |
| 5-6 | Operate | Budgets setzen, Alerts einrichten, 1 Anomaly-Alert pro Woche, 1 Pace-Check pro Woche | `BudgetRegistry`, `anomaly`, `pace` |
| 7-8 | Optimize 2 | Prompt-Compression, Context-Fenster-Kompaktieren, Batch-APIs | `router` + `batch` (zukünftig) |
| 9-10 | Operate 2 | Chargeback auf Team, 1 Chargeback per Monat | `chargeback_split` |
| 11-12 | Review | 90-Tage-Bericht: Kosten-Reduktion, Anomalien, Chargeback-Erstausfall | Alle |

**Erfolg am Tag 90:**
- Jedes Team zeigt Showback pro Monat.
- 1 Alert-Report pro Woche (Anomalie).
- 20% Kosten-Reduktion vs. Tag 1 (Cache + Router + Kontext-Kompaktieren).
- 1 Chargeback pro Monat.
- Kein unerwarteter Budget-Stand.

---

## Wo finops NICHT anfängt (und was zuerst muss)

1. **Ein KI-Register** — welches Projekt, welches Modell, welcher
   Owner, welche Daten (s. `governance`/internal-kb).
2. **Ein G0-Gate** — welches Budget, welche Schwellen, wer entscheidet
   (s. `governance`).
3. **Ein Datenfluss** — wie kommen Token-Daten von den LLM-Rechnungen
   in den Meter (s. `docs/technik-stack.md`, `finops/ingest.py`).
4. **Ein Scope-Schema** — welche Tags, welche Owner, welche KPIs
   (s. `docs/kpi.md`).

finops ist **der Betrieb** dieser vier — nicht der Rahmen.  Ohne
Rahmen läuft finops in die falsche Richtung.

---

## Was finops NICHT ist

- Kein automatischer Budget-Geschrieb (s. Abschnitt 5.1)
- Kein Auto-Purchasing bei AWS/Azure/GCP (s. `docs/technik-stack.md`)
- Kein Ersatz für die Finanzbuchhaltung
- Kein Auto-Roller, der Modelle automatisch wählt (s. `docs/grenzen.md`)

finops ist ein **Messwerkzeug** — es sagt, was kostet, was läuft, was
nicht passt. Entscheidung trifft der Mensch.
