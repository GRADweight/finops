# Grenzen

> **Zweck:** Beweisbare Liste, was `finops` NICHT kann.  Nicht aus
> Eifersucht oder Scham, sondern aus **Ehrlichkeit**: was ein Kern
> kann, wird beweißt (Bench, Tests); was er nicht kann, steht hier
> als bewusste Grenze — mit dem Hinweis, wo der nächste Baustein
> liegt.
>
> **Analog:** `guardrails/docs/grenzen.md` (Signatur-Schicht kann
> nichts, was semantisch ist) — finops hat dieselbe Struktur:
> ein Kern, der *rechnet*, nicht *entscheidet*.

---

## Was der Kern NICHT kann (beweis)

| Grenze | Warum kann er es nicht | Wo liegt der nächste Baustein |
|---|---|---|
| **Echte Cloud-Billing-Rechnung** (Cloud-Anbieter native CSV/Parquet) | `ingest.py` parses FOCUS-JSON (bare-list, `meta+resources`) — reicht für OpenTelemetry-Span-Export oder einen Manuellen Export.  **Noch nicht gebaut:** Cloud-native CSV (AWS CUR, Azure Export, GCP BigQuery) direkt importieren | `finops/ingest.py` v0.2 (FOCUS-JSON) + nächster Baustein (Cloud-native) |
| **Auto-Optimierung** (Prompt-Compression, Batch-API) | finops sagt `was` optimieren (Router, Anomalie, `forecast`). Er macht es nicht (kein Prompt-Änder, kein Batch-Submit) | Ein eigener Optimizer-Baustein (nicht gebaut) |
| **Live-Monitoring in der Cloud** | finops ist lokal, deterministisch, null Netz.  Live-Monitoring heisst Cloud-native (Bedrock/GCP) | `docs/technik-stack.md` → Schicht 2 (OTel, Betrieb) |
| **Rate-Limiting per Team** | finops hat einen Budget-Regel, nicht ein Gateway.  Rate-Limiting ist LiteLLM/Kong | `docs/technik-stack.md` → Schicht 1 (Gateway, nicht gebaut im finops) |
| **Finanzbuchhaltung** | finops ist eine *Betriebsschicht über* dem Accounting, nicht drin.  Export ist möglich (Chargeback-Split), kein Auto-Posting | `docs/kpi.md` → Chargeback-Csv-Export (nicht gebaut) |
| **Echtpreis-Katals** | `DEFAULT_PRICES` ist illustrativ (10/2026, gerundet).  Vor einem Einsatz muss der Nutzer eigene Preise einsetzen | `finops/pricing.py` → `Price`-Objekte pro Modell (Nutzer-aufgabe) |
| **DGS-Rechnung (DSV-Anbindung)** | finops rechnet in CHF/USD/EUR.  DSV ist ein externer Standard | `docs/grenzen.md` → kein DSV-Baustein (nicht gebaut) |
| **Auto-Modellauswahl in Produktion** | `ModelRouter` kann entscheiden, aber er ist nicht in die Laufzeit eingebunden.  Ein Gateway (LiteLLM) muss die Entscheidung *umsetzen* | `docs/technik-stack.md` → LiteLLM (nicht gebaut im finops) |
| **Chargeback-Realisierung** | `chargeback_split` gibt Anteile aus.  Der Transfer (Anrechnung, Rechnung, Buchung) ist ein Finance-Workflow | `docs/kpi.md` → Chargeback-Csv + Finance-Export (nicht gebaut) |
| **Echtes Monitoring (Alerting)** | finops-Alerts sind in-Prozess (`BudgetRegistry.all_alerts()`).  Kein Slack/Email/PagerDuty-Export | `docs/technik-stack.md` → Cloud-native (nicht gebaut im finops) |

---

## Beweise für den Kern (was er KANN)

| Behauptung | Beweis |
|---|---|
| **Token-Bucket-Dedup** (kein Doppelzählen) | `test_pricing.py::test_catch_double_count_via_meter` |
| **Gestufte Preise** (Kontextlänge 128k) | `test_pricing.py::test_tiered_pricing_*` |
| **Caching** (cache-Abzug) | `test_pricing.py::test_cached_wird_abgezogen_nicht_addiert` |
| **Lokales Modell** (zero API-Rechnung) | `test_pricing.py::test_lokales_modell_hat_zero_apicost` |
| **DSG-Block im Router** (sens=high → kein Cloud) | `test_routing.py::test_router_dsg_blocks_cloud` |
| **Fail-loud bei Budget-Nichte** | `test_routing.py::test_router_budget_gate_blocks` |
| **Budget-Alerts vor Monatsende** | `test_budget.py` (OK/WARN/THRESHOLD) |
| **Anomalie-Erkennung** (MAD + Step) | `test_anomaly.py` |
| **FOCUS-Import (JSON)** | `finops/ingest.py` parses FOCUS-JSON (bare-list, `meta+resources`) — `parse_focus()` + `FocusSummary` (v0.2.0) |
| **FOCUS Cloud-native (CSV/Parquet)** | noch nicht gebaut — `ingest.py` akzeptiert nur JSON-Input |
| **Pace / Burn-down** (Budget-Zeitreihe) | `finops/forecast.py` — `pace()` mit 4 Status-Values (v0.2.0) |
| **22 Bench-Cases** (deterministisch, 6 Kategorien) | `finops/bench_data/finops-bench.json` + Regression |
| **FOCUS-Currency-Mismatch fail-loud** | `finops/ingest.py::FocusCurrencyMismatchError` (v0.2.0) |
| **Null Netz** (Kern importiert kein http) | `examples/smoke_test.py::test_core_zero_network` |
| **Null Secrets im Code** (`API_KEY`) | `examples/smoke_test.py::test_no_secrets_in_code` |
| **Pace fail-loud** (Null-Budget+Verbrauch `projected_over`) | `tests/test_forecast.py::test_null_budget_mit_verbrauch_fail_loud` |

---

## DSG-Grenzen

finops ist DSG-konform im Sinne von: es kann lokal laufen, es
speichert keine PII, es exportiert keine Prompt-Inhalte.  Aber:

- **finops ist kein DSG-System.**  DSG-Anforderung (AVV,
  Datenfluss, Register) liegt in `governance`/`internal-kb`.
- **finops kann DSG-Sensitivität *erkennen* (via `sensitivity`-Tag),
  aber nicht *durchsetzen*.  Durchsetzung liegt im Gateway, nicht im
  Meter.**
- **Ein `sensitivity: high`-Tag im Scops ist ein *Hinweis*, kein
  *Beweis*.  Der Beweis liegt im KI-Register (governance).**

---

## Grenzen der Doku

- **Diese Doku ist ein Entwurf (10/2026).**  FinOps Foundation
  entwickelt sich (FOCUS, Framework, Certification).  Vor einem
  G0-Entscheid: gegen die aktuelle Fassung
  [finops.org](https://www.finops.org) überprüfen.
- **Kein Rechtsrat.**  DSG, AI Act, ISO 42001 — die
  `governance`-Repos sind der Rahmen, nicht finops.  finops
  *benutzt* die Kategorien, er *definiert* sie nicht.
- **Keine Kursliste.**  `DEFAULT_PRICES` ist illustrativ.  Vor
  einem Einsatz: eigene Preise
  (s. `finops/pricing.py`).

---

## Was der Kern bewusst NICHT macht

- **Kein Vendor-Lock-in.**  Keine Abhängigkeit von
  Bedrock/Vertex/LiteLLM.  Kein Cloud-Provider im Kern.
- **Kein Auto-Mapping.**  finops *rechnet* nicht automatisch
  einen Scope pro Rechnung.  Das ist ein Mensch-Entscheid.
- **Kein Alerting-System.**  Kein Slack, kein Email.  finops
  bucht, warnt lokal, exportiert.  Alerting ist ein
  Cloud-native-Baustein.
- **Kein Dashboard.**  Kein Grafana.  finops exportiert
  (Markdown, CSV via `as_text`).  Dashboard ist ein
  Betreib-Werkzeug.
