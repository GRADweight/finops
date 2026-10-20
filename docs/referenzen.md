# Referenzen

> **Zweck:** Alle Quellen, auf die `finops` sich stützt — normiert,
> mit Datum, damit jede Aussage gegenprüfen ist.  FinOps wandelt
> sich; diese Liste ist ein *Momentaufnahme* (10/2026).
>
> **Kein Rechtsrat.**  Für DSG/AI Act/ISO 42001 gilt die aktuelle
> Fassung — `governance`-Repo und interne KB sind der Rahmen.

---

## Primäre (FinOps Foundation)

| Quelle | Was | Link |
|---|---|---|
| FinOps Framework 2025 | Scope-Konzept, Phases, Domains, Maturity | https://www.finops.org/framework/ |
| State of FinOps 2025 | 63% managen KI-Kosten, AI top-AI-Scope | https://data.finops.org/2025-report/ |
| FinOps-for-AI (WG) | Token-Tracking, Metering, Anomaly | https://www.finops.org/wg/finops-for-ai-overview/ |
| FOCUS 1.2 | Open Cost & Usage (SaaS+PaaS) | https://focus.finops.org/ |
| Framework 2025 Insight | Scopes als Cloud+ | https://www.finops.org/insights/2025-finops-framework/ |
| Unlocking AI Value | Priorisierung (Value vs. Feasibility) | https://www.finops.org/wg/unlocking-ai-business-value-with-finops/ |
| Choosing AI Infrastructure | GPU/TCO/Unit Economics | https://www.finops.org/wg/choosing-an-ai-approach-and-infrastructure-strategy/ |
| Tokenomics Foundation | Generation/Use/Value/Cost-Driver | https://www.finops.org/ |

---

## Technische (Betrieb)

| Quelle | Was | Link |
|---|---|---|
| Langfuse | Token-Cost-Tracking, OpenTelemetry-Backend | https://langfuse.com/docs/observability/features/token-and-cost-tracking |
| Langfuse LLM Cost Mgmt | Pitfalls (Doppelzählung, Flat-Rate) | https://langfuse.com/resources/engineering/llm-cost-management |
| LangChain LangSmith | Cost tracking (pro Trace) | https://docs.langchain.com/langsmith/cost-tracking |
| OpenLLMetry (Traceloop) | OTel gen_ai.* (kein Vendor-Lock-in) | https://github.com/traceloop/openllmetry |
| OpenTelemetry gen_ai | Standard (kein Vendor) | https://opentelemetry.io/docs/specs/semconv/gen-ai/ |

---

## FinOps für KMU (Betriebspraxis)

| Quelle | Was | Link |
|---|---|---|
| nOps (GenAI cost) | Kosten-Vision, Token-Verbrauch | https://www.nops.io/blog/genai-cost-optimization-the-essential-guide/ |
| FinOps Weekly | Token-Spitze (10k USD GPU) | https://finopsweekly.com/blog/finops-meets-ai-rethinking-cost-models-in-the-age-of-genai-and-gpu-driven-workloads/ |
| Flexera | Showback/Chargeback | https://www.flexera.com/sites/default/files/Flexera-FinOps-Forward-Winning-the-AI-cost-game.pdf |
| finops.org/wg/how-to-build-a-generative-ai-cost-and-usage-tracker | Token-Billing | https://www.finops.org/wg/how-to-build-a-generative-ai-cost-and-usage-tracker/ |

---

## GRADweight-Interne (andere Repos)

| Repo | Was finops davon nimmt |
|---|---|
| [gradweight](https://github.com/GRADweight/gradweight) (Hub) | Org-Nav, DSG-Kontext, drei Service-Linien |
| [governance](https://github.com/GRADweight/governance) (GRADmap) | KI-Register, G0-Gate, DSG-Entscheid (Rahmen nicht finops) |
| [engineering](https://github.com/GRADweight/engineering) (GRADbuild) | S1–S4 (S3=90% autonom) — Kostenpunkt je Stufe |
| [training](https://github.com/GRADweight/training) (GRADtrain) | L1–L3 — Re-Work-Senkung, KPI pro Team |
| [guardrails](https://github.com/GRADweight/guardrails) | `guard/` Signatur + `LLMJudge` — pluggbar in finops-Meter |
| [platforms](https://github.com/GRADweight/platforms) | LiteLLM + Open-WebUI + Ollama — Cloud-Lokal (finops-Schicht 1) |
| [contactcenter](https://github.com/GRADweight/contactcenter) | RAG-Beispiel mit Token-Kosten (Showback-Beispiel) |
| [autonomy](https://github.com/GRADweight/autonomy) | Autonomiegrade — KPI pro Stufe (finops-Budgetierung) |

---

## Normen (DSG, AI Act)

| Quelle | Was |
|---|---|
| [DSG/DSM] | DSG (2018), DSM (2018) — Rahmen für finops-Kontext |
| [EI AI Act] | Anhang III/Annex I — Hochrisiko (finops-Kontext, nicht in finops) |
| [ISO 42001] | KI-Managementsystem — `governance`-Repo (Rahmen) |

Kein finops-Baustein implementiert DSG/AI Act/ISO 42001.
finops nimmt die Kategorien, er
definiert sie nicht (s.
`docs/grenzen.md`).
