# Technischer Architektur-Stack

> **Zweck:** Wo `finops` im echten System läuft, was lokal bleibt (DSG),
> was in die Cloud geht, und wie die Daten von LLM-Rechnungen in den
> Meter fliessen.  Nicht ein Vorschlag, sondern ein verdrahteter Stack
> — jede Schicht ist ein Baustein, eine Norm oder ein
> `finops`-Modul.
>
> **Standard (10/2026): Lokal zuerst, Cloud auf Anfrage.** Ein KMU
> läuft mit `finops` lokal (kein Netz).  Cloud-Ausrichtung ist ein
> G0-Entscheid, nie nachher.

> **Keine Abhängigkeiten.**  `finops` hat null externe
> Abhängigkeit im Kern.  OpenTelemetry/Langfuse/Cloud-native-Tools
> sind *optionale Betriebsschichten*, nicht Voraussetzungen.  Das
> ist der GRADweight-Standard: austauschbar, kein Lock-in
> (s. `docs/grenzen.md`).

---

## Die vier Schichten

```
┌──────────────────────────────────────────────────────────────────┐
│ Schicht 4 · Business                                             │
│  Showback-Bericht · Chargeback-Prognose · KPI-Status · Dashboard  │
│  (finops: showback.py, kpi.md)                                   │
├──────────────────────────────────────────────────────────────────┤
│ Schicht 3 · Betrieb (finops-Kern)                                │
│  Meter · Router · Budget · Anomaly · Scope · Pace · FOCUS-Import │
│  (finops/pricing.py, router.py, budget.py, anomaly.py,          │
│   scope.py, forecast.py, ingest.py)                              │
│  ── null Netz, null Abhängigkeit, deterministisch, fail-loud ──   │
├──────────────────────────────────────────────────────────────────┤
│ Schicht 2 · Instrumentierung (optional, Betrieb)                 │
│  OpenTelemetry + GenAI-Semantic-Convention → Langfuse / Grafana   │
│  (oder OTel-Collector → Cloud-native, z. B. GCP/Bedrock)         │
│  ── Token, Kosten, Latenz, Error-Rate, pro Scope/Team/Modell ──  │
├──────────────────────────────────────────────────────────────────┤
│ Schicht 1 · LLM-Infrastruktur (Betrieb)                          │
│  Lokales: Ollama / vLLM / llama.cpp (DSG: high)                  │
│  Cloud:    OpenAI / Anthropic / Mistral / Bedrock / Vertex        │
│  Gateway:  LiteLLM (fakultativ — ein Front für alle)             │
└──────────────────────────────────────────────────────────────────┘
```

Schicht 3 (finops) ist das Herz.  Schicht 2 ist die Verbindung
zwischen Schicht 1 (Betrieb) und Schicht 3 (finops-Meter).  Ohne
Schicht 2 fliessen keine Daten in den Meter — mit Schicht 2 fliessen
sie als OpenTelemetry-Span (Standard, keine Vendor-Lock-in).

---

## Schicht 1: LLM-Infrastruktur (Betrieb)

| Modell | Lokal oder Cloud | DSG-Sens. | Wann |
|---|---|---|---|
| qwen3.6:35b, llama3.1:8b, mistral:7b | **Lokal: Ollama/vLLM** | `high` | Sensible Fälle (DSG) |
| gpt-4o-mini, claude-3.5-sonnet | **Cloud: OpenAI/Anthropic** | `low`–`medium` | Standardfälle |
| o3, o4 (Reasoning) | **Cloud: OpenAI** | `low` | Nur wo nötig |

**DSG-Ersatz:** Ein hochsensibler Aufruf (Patientendaten,
HR-Akte, Kreditwürdigkeit) läuft über lokales Modell.  Der
`ModelRouter` (finops/router.py) kennt `sensitivity` und blockt
bei `sens=high` alle Cloud-Modelle.

**Gateway (fakultativ):** LiteLLM als ein Front für alle
Länder-Modelle.  LiteLLM liefert `cost` pro Aufruf im Response —
finops-Meter liest das direkt (kein Parsing).  Kein
Gateway: jeder Modellprovider liefert `usage`, finops liest das
direkt (s. `finops/meter.py::record_call`).

---

## Schicht 2: Instrumentierung (Betriebs-Vorlage)

OpenTelemetry ist der Standard für Tracing, kein Vendor-Lock-in.
Die GenAI-Semantic-Convention (`gen_ai.*`) ist der
gemeinsame Nenner — jede LLM-bibliothek kann sich
instrumentieren.

```text
LLM-Aufruf in der Anwendung
    │
    ▼
OpenTelemetry gen_ai.* Span
    │
    ├── gen_ai.usage.input_tokens
    ├── gen_ai.usage.output_tokens
    ├── gen_ai.usage.cached_tokens (optional)
    ├── gen_ai.model.name
    ├── gen_ai.operation.name (chat/embedding/rerank)
    └── gen_ai.response.finish_reason
    │
    ▼
OTel-Collector
    │
    ├── Export 1 → Langfuse (self-hosted DSG-konform)
    │       └─ Token, Kosten, Latenz, pro Scope/Team
    ├── Export 2 → Cloud-native (Bedrock/GCP)
    │       └─ Kosten-Reconciliation via Cloud-Billing
    └── Export 3 → finops-Meter (Schicht 3)
            └─ normalize_usage, aggregiert nach Scope/Tag
```

**Was der finops-Meter braucht:** `gen_ai.usage.*` pro Span
(Token-Counts, pro Modell, pro Scope).  Ein
`normalize_usage(dict)` ruft finops an; die
`gen_ai.usage.*`-Attribute passen ins `usage`-Schema:

```python
span = otel_tracer.start_span("llm.chat")
span.set_attribute("gen_ai.usage.input_tokens", 12000)
span.set_attribute("gen_ai.usage.output_tokens", 3000)
span.set_attribute("gen_ai.usage.cached_tokens", 4000)
span.set_attribute("finops.scope", "KI-Innendienst")
span.set_attribute("finops.team", "AI-CX")
span.end()

# finops liest die Attribute:
usage = {
    "input_tokens": 12000,
    "output_tokens": 3000,
    "cached_tokens": 4000,
}
meter.record_call("gpt-4o-mini", usage,
                   scope=scope,
                   budget_name="KI-Innendienst-September",
                   currency="CHF")
```

---

## Schicht 3: finops-Meter (Betrieb)

Der Meter ist die einzige Stelle, an der ein LLM-Aufruf
verbucht wird.  In der Praxis: ein zentraler Meter pro
Organization, nicht pro Anwendung.  Das garantiert, dass
kostenrelevante Daten zentral zusammenkommen.

```python
from finops import CostMeter, PriceCatalog, Scope, Tagging, Budget
from finops.budget import BudgetRegistry

# Ein Meter pro Organisation pro Monat
meter = CostMeter(catalog=PriceCatalog.default(),
                  registry=BudgetRegistry())

# Pro Scope
scope = Scope(name="KI-Innendienst-September",
              owner="Team: AI-CX", budget=500.0,
              tagging=Tagging(project="innendienst", team="AI-CX",
                              cost_center="CX-01",
                              workload="inference",
                              sensitivity="medium"))
meter.registry.add(Budget(name=scope.name,
                          total=scope.budget,
                          currency="CHF"))
```

Der Meter ist ein Buchhaltungssystem, nicht ein
Betriebssystem.  Er bucht, warnt, rechnet zu.  Er trifft
keine Router-Entscheidung (s. `router.py`).

---

## Schicht 4: Business-Berichte

Aus dem Meter: Showback-Berichte pro Team, KPI-Reports pro
Monat, Chargeback-Split pro Scope.  Ein
`showback_by_scope(meter, scopes)`-Aufruf liefert
Pro-Scope-Berichte.

```text
Showback — KI-Innendienst
  Total: 480.50 CHF   (Budget: 500 CHF)
  pro Use-Case: RAG: 320, OCR: 90, Chat: 70
  pro Modell: gpt-4o-mini: 410, qwen3.6:35b: 70
  Trend: +12% ggü. August
  ALERT: 2 Anomalien (index 5: step_change)
```

Ein Dashboard (Grafana, Cloud-native) zeigt das
selbe in Echtzeit.  Ohne Dashboard: der
`as_text()`-Report pro Monat als PDF/Markdown
(genug für ein KMU, kein Overhead).

---

## Was lokal bleibt (DSG-Prinzip)

| Data-Element | Lokal / On-Prem | Cloud erlaubt | Grund |
|---|---|---|---|
| Prompt-Inhalt (DSG hoch) | **Ja** | **Nein** | DSG/DSM: keine Weitergabe |
| Token-Counts (Anzahl) | Ja | Ja | Keine PII wenn anonym |
| Scope-Namen, Team | Ja | Ja | Keine PII |
| Kosten in CHF | Ja | Ja | Keine PII |
| Modell-Bezeichnung | Ja | Ja | Keine PII |
| Prompt-Fine-tuning-Daten | **Ja** | **Nein** | DSG |

Die Regel: **Was einen Namen, eine Identität, eine Adresse
hat, bleibt lokal.**  Zähler und Metriken dürfen in die
Cloud (DSG-konform, wenn anonymisiert).

---

## Deployment-Entscheidung (G0-Gate)

| Option | Vorteil | DSG-Risiko | finops-Integration |
|---|---|---|---|
| **Voll lokal** (Ollama/vLLM) | DSG, kein Netz | Kein Risiko | `LocalTCO` + Meter lokal |
| **Hybrid** (Lokal + Cloud) | Flexibilität | Mittel | Meter mit `sensitivity` |
| **Voll Cloud** | Skala, Speed | **Hoch** | Kein DSG-Entscheid ohne G0 |

**Standard für KMU:** Hybrid (Lokal-Default, Cloud-Option).
Voll Cloud ist ein G0-Entscheid mit
Dokumentation: Warum, welche Daten, welche
Schutzmassnahmen, wer ist für den Reigen
verantwortlich (s. `docs/grenzen.md`,
`governance`-Repo).

---

## Ausstiegspfad

| Baustein | Lokales Äquivalent | Wechselkosten |
|---|---|---|
| Langfuse | finops-Meter (kein Vendor) | 0 (finops ist lokal) |
| OpenTelemetry | finops direkt span-lesen (kein OTEL) | 0 |
| Bedrock/Vertex | Ollama (vLLM, llama.cpp) | Mittel (Modellwechsel) |
| Grafana | Markdown/CSV (finops-Report) | 0 |

Der GRADweight-Standard: **austauschbar, kein Lock-in.**
Jeder Baustein hat ein lokales Äquivalent.
Der Wechsel kostet Zeit (Modellwechsel),
nicht Daten (finops ist lokal,
DSG-konform, kein Export).

---

## Nächste Schicht (nicht gebaut)

Was `finops` noch nicht hat, und die **nächsten Bausteine**:

1. **FOCUS-Import (JSON, v0.2.0)** —
   `finops/ingest.py::parse_focus()` (bare-list, `meta+resources`)
   — Cloud-Rechnung in Meter-Vokabular.  **Noch nicht in v0.2 gebaut:**
   Cloud-native CSV (AWS CUR, Azure Export, GCP BigQuery).
2. **Rate-Limiting im Gateway** (LiteLLM) — Budget
   pro Team pro Minute.
3. **Anomaly via Cloud-native** (AWS Cost
   Anomaly Detection, GCP) — finops
   erkennt lokal, Cloud-native
   erkennt in grossen Accounts.
4. **Chargeback-API** pro Monat — ein
   CSV/Datenexport pro Scope für
   die Finanzbuchhaltung.
5. **Auto-Optimize** (Prompt-Compression,
   Batching) — finops sagt, was
   optimieren; der
   Auto-Optimizer ist ein
   eigener Baustein (noch nicht gebaut).

S. `docs/grenzen.md` für die
vollständige Liste.
