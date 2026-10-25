# finops — GRADweight · AI FinOps, lauffähig

**Das Vorgehen, um KI-Kosten in einem Schweizer KMU zu messen, zuzuordnen
und zu steuern.** Nicht ein Dashboard, das verspricht — ein **technisch
prüfbares Vorgehen**: ein deterministischer Kern, 22 dokumentierte
FinOps-Bench-Cases, 77 pytest-Tests, CI grün auf Python 3.9/3.11/3.12,
null Netz, null externe Abhängigkeit im Kern.

> **Statt** «wir haben ein KI-Cost-Dashboard»
> (das sagt jeder):
> **So** — ein Router, der pro Aufruf das günstigste Modell wählt, das
> Qualität, Budget und DSG gleichzeitig erfüllt, und bei Verletzung
> *fail-loud* blockt; ein Meter, der einen OpenAI-inclusive-usage ohne
> Doppelzählung von gecachten Token verbucht; eine Anomalie-Erkennung
> über MAD-Median, die einen plötzlichen Token-Verbrauch erkennt, bevor
> er auf der Rechnung steht. Jede Aussage ist ein Bauteil, eine Norm oder
> ein Test.

Das ist GRADweight · **finops**. Eine vierte Service-Linie neben
[GRADtrain](https://github.com/GRADweight/training),
[GRADmap](https://github.com/GRADweight/governance) und
[GRADbuild](https://github.com/GRADweight/engineering): wo die anderen
drei *können*, *rahmen* und *laufen* betreffen, misst diese *was es
kostet* — und zwingt damit die anderen drei, ihre Entscheidungen in
Geld und Token zu begründen.

---

## Warum KI-Kosten anders sind (und wo das Vorgehen ansetzt)

KI-Ausgaben sind keine klassischen Cloud-CPU-Stunden. Vier Dinge, die
das Vorgehen bestimmen — und die im Kern implementiert sind:

| Eigenschaft | Was sie heisst | Wo es im Kern sitzt |
|---|---|---|
| **Spend skaliert mit Nutzung** | Ein einziger Prompt-Änderung kann die Rechnung verdoppeln, ohne dass die Infrastruktur sich ändert | `router.py`, `meter.py` |
| **Messfehler > Nutzungssteigerung** | Die teuersten Drifts sind *Messfehler* (Doppelzählung, Flat-Rate auf gestuften Preisen) — nicht mehr Tokens | `normalize_usage` + `test_pricing.py` |
| **Zwei Konventionen** | OpenAI zählt gecachte Token *mit*, Anthropic *ohne* — ohne Normalisierung doppelt man die Rechnung | `normalize_usage` (exclusive/inclusive) |
| **Ein Scope pro Segment** | FinOps Framework 2025 führt `Scope` als Kernbegriff: ein Segment von Ausgaben, an das Konzepte angewandt werden | `scope.py` |

---

## Die sechs Bausteine des Vorgehens

Das Vorgehen ist keine Checkliste, es ist ein **Zyklus** aus sechs
Bausteinen — jeder ein lauffähiges Modul, jeder mit Test.

```
   1. INFORM          2. ROUTE            3. BUDGET          4. OPERATE
   Sichtbarmachen      Auswählen           Halten              Verbessern
   ┌──────────┐       ┌──────────┐        ┌──────────┐       ┌──────────┐
   │ meter +   │─────►│ router:   │──────►│ budget:   │─────►│ anomaly + │
   │ showback  │       │ Qualität  │        │ Alerts    │       │ mad + step│
   │ (Attribut)│       │ x Budget  │        │ fail-loud │       │ + chargebk │
   └──────────┘       │ x DSG     │        └──────────┘       └──────────┘
                      └──────────┘                  ▲             │
                                          ┌─────────────────────┘
                                          ▼
                             5. PACE (Burn-down)    6. FOCUS (Import)
                             pace.py: kommt man im   ingest.py: Rechnung ->
                             Budget raus? + status     Meter-Vokabular
```

| Baustein | Modul | Was er kann (beweisbar) | Test |
|---|---|---|---|
| **Meter** (Inform) | `meter.py` | verbucht einen Aufruf, normalisiert Token-Buckets (kein Doppelzählen), aggregiert nach Modell, Scope, Tag | `test_pricing.py` |
| **Router** (Route) | `router.py` | wählt das günstigste Modell mit Qualität, DSG, Budget — **fail-loud** bei Nichte | `test_routing.py` |
| **Budget** (Budget) | `budget.py` | hält Budget, gibt Warnung 80% / Block 100% — vor Monatsende, nicht danach | `test_budget.py` |
| **Anomaly** (Operate) | `anomaly.py` | erkennt Token-Spitzen (MAD-Median + Step-Change) — bevor die Rechnung kommt | `test_anomaly.py` |
| **Pace** (Operate) | `forecast.py` | sagt, ob man im Budget am Monatsende ankommt (4 Status, **fail-loud**) | `test_forecast.py` |
| **FOCUS-Import** (Inform) | `ingest.py` | parse FOCUS-1.2-Rechnung in Meter-Vokabular (fail-loud bei Currency-Mismatch) | `test_ingest.py` |

Jeder Baustein ist in der **FinOps-Bench** dokumentiert (22 Cases in
`finops/bench_data/finops-bench.json`, 6 Kategorien) und als Regression
gesichert (`finops/bench_data/finops-bench-baseline.json`).

---

## Das Kernpaket in 60 Sekunden

```bash
uv venv && uv pip install -e ".[dev]"
python3 -m finops bench          # 22 FinOps-Bench-Cases, null Netz
python3 -m finops demo           # kompletter Showback- + FOCUS-Report
python3 -m finops forecast 500 380 18 30   # Pace: 500 Budget, 380 nach 18/30
python3 -m pytest -q             # 77 Tests
```

Das einzige Beispiel (erfundene Daten, kein Netz):

```python
from finops import CostMeter, PriceCatalog, Scope, Tagging, Budget
from finops.budget import BudgetRegistry

scope = Scope(name="KI-Innerdienst", owner="Team: AI-CX", budget=500.0,
              tagging=Tagging(project="innerdienst", team="AI-CX",
                              cost_center="CX-01", workload="inference",
                              sensitivity="medium"))
reg = BudgetRegistry()
reg.add(Budget(name="KI-Innerdienst-September", total=500.0, currency="CHF"))
meter = CostMeter(catalog=PriceCatalog.default(), registry=reg)

# Ein Aufruf, den OpenAI liefert: prompt_tokens zählt gecachte Token
# MITH.  Der Meter zerlegt das inclusive in exklusive Bucket.
rec = meter.record_call(
    "gpt-4o-mini",
    {"input_tokens": 12000, "output_tokens": 3000, "cached_tokens": 4000},
    scope=scope, budget_name="KI-Innerdienst-September", currency="CHF",
)
print(rec.input_tokens, rec.cached_tokens, rec.cost)
# 8000  4000  ~0.003 CHF   (nicht 12000 — cache ist abgezogen)
```

---

## Was hier drin ist (Beweis, nicht Behauptung)

| Was | Wo |
|---|---|
| **Token-Kostenrechnung** — inclusive/exclusive, gestufte Preise, Caching, Reasoning-Token, lokales TCO | `finops/pricing.py` |
| **FinOps-Scope** (Framework 2025) + Tagging-Schema + Validierung | `finops/scope.py` |
| **Modell-Router** — Qualität × Budget × DSG × Kontext, fail-loud, Audit-Trail | `finops/router.py` |
| **Budget-Registry** — OK/Warnung/Block, Alerts vor Monatsende | `finops/budget.py` |
| **Anomalie-Erkennung** — MAD-Median (outlier-robust) + Step-Change | `finops/anomaly.py` |
| **Zentraler Meter** — verbucht, attribuiert, zeigt Showback/Chargeback | `finops/meter.py`, `finops/showback.py` |
| **Pace / Burn-down** — kommt man im Budget am Monatsende an (4 Status, fail-loud) | `finops/forecast.py` |
| **FOCUS-Import** — Cloud-Rechnung (1.2 JSON) in Meter-Vokabular, fail-loud | `finops/ingest.py` |
| **22 FinOps-Bench-Cases** (6 Kategorien) + Regression-Snapshot | `finops/bench_data/` |
| **77 pytest-Tests**, 6 Kategorien | `tests/` |
| **CI grün** auf Py 3.9/3.11/3.12, null Netz | `.github/workflows/finops-bench.yml` |
| **Technischer Stack** (was wo läuft, was lokal) | `docs/technik-stack.md` |
| **KPI-Raster** (Unit Economics, Cost-per-Task, Anomalie-Rate) | `docs/kpi.md` |
| **Vorgehen** (der Ablauf, der Zyklus, die Rollen) | `docs/vorgehen.md` |
| **Was der Kern NICHT kann** (und wo die nächste Schicht liegt) | `docs/grenzen.md` |

---

## Die drei Service-Linien und wo finops passt

```
 GRADtrain              GRADmap               GRADbuild          finops
 ┌────────────┐        ┌────────────┐        ┌────────────┐     ┌──────────┐
 │ L1 sicher  │  ────► │  Reifegrad │  ────► │  Stufe 1   │────►│  Meter    │
 │ L2 Roadmap │   ◄─── │  Richtlinie│   ◄─── │  Stufe 2   │     │  Router   │
 │ L3 Orchest.│        │  Gates G0-8│        │  Stufe 3/4 │     │  Budget   │
 └────────────┘        └────────────┘        └────────────┘     └──────────┘
   Können                  Rahmen                Betrieb           Kosten
```

finops ist die **Kostenebene** der anderen drei.  GRADbuild-Entscheide
(S3 = 90% autonom) kosten mehr Tokens, GRADmap-Richtlinien (Zugriff,
Audit) kosten mehr Aufrufe, GRADtrain-Mehrkompentenz senkt
Re-Work — finops macht das sichtbar, messbar und steuerbar.

---

## DSG/KMU-Kontext: ein Baustein, der im System läuft

Die Schweiz ist kein Detail.  KI-Kosten sind ein
**DSG-Thema**: ein hochsensible Anfrage darf nicht an ein
Cloud-Modell.  Der Router kennt das: `sensitivity="high"` blockt
m-cheap/m-mid/m-big (alle `sens_max=medium`) und wählt `m-local`
(Ollama/vLLM, `sens_max=high`).  Ein Test beweißt es
(`test_routing.py::test_router_dsg_blocks_cloud`).

Vollständiger DSG-Kontext in `docs/technik-stack.md`.

---

## Navigation

| Wo | Was |
|---|---|
| [`docs/vorgehen.md`](docs/vorgehen.md) | Das Vorgehen: der Zyklus, Rollen, 90-Tage-Plan |
| [`docs/finops-framework-ai.md`](docs/finops-framework-ai.md) | FinOps Framework 2025 + Scope + FinOps-for-AI (Fundament) |
| [`docs/technik-stack.md`](docs/technik-stack.md) | Was wo läuft, lokaler vs. Cloud-Stack, DSG, Ausstieg |
| [`docs/kpi.md`](docs/kpi.md) | KPI-Raster: Unit Economics, Showback, Chargeback |
| [`docs/referenzen.md`](docs/referenzen.md) | Quellen, Normen, andere GRADweight-Repos |
| [`docs/grenzen.md`](docs/grenzen.md) | Was der Kern NICHT kann — Beweislage |
| [`AGENTS.md`](AGENTS.md) | Konventionen für Agent- und Teamarbeit |
| [`examples/demo.py`](examples/demo.py) | Kompletter Showback-Report (erfundene Daten) |

**Kontakt:** [edin@gradweight.ch](mailto:edin@gradweight.ch) ·
[gradweight.ch](https://gradweight.ch)

---

## Was das hier NICHT ist

- **Kein kostenoptimierungsversprechen** — der Kern ist ein Messwerkzeug,
  keine Garantie.  `docs/grenzen.md`.
- **Keine echte Kursliste** — der Standard-Katalog ist illustrativ
  (10/2026).  Vor einem Einsatz eigene Preise einsetzen.
- **Kein Ersatz für eine Finanzbuchhaltung** — finops ist eine
  Betriebsschicht *über* dem Accounting, nicht drin.
- **Kein Cloud-native-FOCUS (CSV/Parquet)** — `ingest.py` parse
  FOCUS-1.2-JSON (v0.2.0); native AWS CUR / Azure Export / GCP
  BigQuery ist der nächste Baustein (`docs/technik-stack.md`).
- **Kein Framework-Fetisch** — der Kern hat null externe
  Abhängigkeit.  OpenTelemetry/Langfuse/Cloud-native sind optionale
  Betriebsschichten, nicht Voraussetzungen.


---
> **Pruefen vor Public:** `SICHERHEIT_UND_GRENZEN.md` — Bekannte Fehler, Haftung, Lizenz-Erklaerung (ein Satz je Repo).
