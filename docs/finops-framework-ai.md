# FinOps Framework 2025 + FinOps-for-AI (Fundament)

> **Zweck:** Die Fundament-Quellen, die `finops` umsetzt.  Nicht
> eine Meinung, sondern ein **Referenzrahmen**: FinOps Framework
> (FinOps Foundation), die neue `Scope`-Zugabe (2025), FinOps-for-AI
> (Working Group), FOCUS (Open Cost & Usage 1.2), und drei konkrete
> Bausteine daraus — was `finops` davon hat, was noch fehlt.
>
> **Status:** Verifiziert 10/2026.  Quelle: finops.org,
> data.finops.org, langfuse.com.  S. `docs/referenzen.md` für
> URLs.

---

## FinOps Framework (2025, FinOps Foundation)

Der Framework ist der gemeinsame Nenner.  Er definiert:

| Baustein | Was er ist | Was finops davon hat |
|---|---|---|
| **Principles** (6) | Collaborate, Business value, Ownership, Accessibility, Centrally-enabled, Variable cost | Konzept, nicht Implementierung |
| **Phases** (3) | Inform, Optimize, Operate | `finops/budget.py` (Operate), `finops/router.py` (Optimize), `finops/showback.py` (Inform) |
| **Domains** (5) | Understand Usage & Cost, Quantify Value, Optimize, Manage Practice, Intersections | Ein Teil davon (s. unten) |
| **Capabilities** | Ingestion, Allocation, Forecasting, Reporting, Anomaly, … | `finops/anomaly.py`, `finops/showback.py` |
| **Scopes** (neu, 2025) | Segment von Ausgaben (KI, SaaS, DC…) | `finops/scope.py` (Kernel) |
| **Maturity** | Crawl / Walk / Run | Konzept, s. `docs/kpi.md` |

**Der wichtigste Punkt (2025):** FinOps Foundation hat einen
neuen Kernbegriff ergänzt — **Scopes**.  Ein Scope ist ein
Segment von Technologie-Ausgaben, an das FinOps-Konzepte
angewandt werden.  Ein KMU hat nicht *einen* FinOps-Scope,
es hat **mehrere** (KI, Cloud, SaaS, DC) — jeweils mit
eigenen KPIs, Owners, Schwellen.  `finops/scope.py` ist die
Implementierung.

**FinOps-for-AI (Working Group):** KI ist ein **Scope** im
Framework 2025.  Der Working Group finops.org/wg/finops-for-ai
beschreibt, wie man KI-Scope anwendet.  finops hat davon die
vier Kern-Bausteine (Meter, Router, Budget, Anomaly)
implementiert.  Was nicht drin ist: Cloud-Billing-Import
(FOCUS-1.2), Rate-Limiting im Gateway, Cloud-native
Anomaly.  S. `docs/grenzen.md`.

---

## FinOps Framework · die fünf Domains

| Domain | Was | finops-Modul |
|---|---|---|
| **Understand Usage & Cost** | Data Ingestion, Allocation, Reporting | `CostMeter`, `Showback` (partially) |
| **Quantify Business Value** | Planning, Forecasting, KPI, Unit Economics | `docs/kpi.md` (Doku, nicht Kernel) |
| **Optimize Usage & Cost** | Architecting, Rate Opt, Workload Opt | `ModelRouter`, `LocalTCO`, `PricingTier` (partially) |
| **Manage the FinOps Practice** | Strategy, Operations, Governance | `Scope`, `Tagging` (partially) |
| **Intersecting Disciplines** | Finance, Procurement, Security | `docs/technik-stack.md` (Betrieb) |

---

## FOCUS 1.2 (FinOps Open Cost & Usage)

FOCUS ist ein offener Standard, der Cloud-Rechnungen
normalisiert (AWS, Azure, GCP, Bedrock, …).  FOCUS 1.2 (2025)
faltet SaaS und PaaS ein — ein einheitliches Schema für alle.

| Was FOCUS kann | Was finops von FOCUS hat |
|---|---|
| Rechnung in ein Schema umwandeln | **Nicht gebaut** — finops rechnet Token-Kosten, nicht FOCUS-Import |
| Invoice-Link | **Nicht gebaut** (kein Accounting) |
| Sub-Account-Granularität | **Nicht gebaut** |
| Provider-Integration | **Nicht gebaut** — s. `docs/technik-stack.md` (nächster Schritt) |

finops ist **kein FOCUS-Import**, aber es ist **FOCUS-kompatibel**
im Sinne von: wenn FOCUS-Rechnung als `usage`-Dict in den
finops-Meter fliessen, wird sie korrekt verbucht.

---

## FinOps-for-AI · die vier Phasen

| Phase | Was | finops-Modul |
|---|---|---|
| **1. Token-Tracking** | `gen_ai.usage.*` pro Aufruf | `CostMeter`, `normalize_usage` |
| **2. Attribut** | Scope, Team, Use-Case pro Aufruf | `Scope`, `Tagging`, `Showback` |
| **3. Alerts** | Warnung 80%, Block 100% vor Monatsende | `Budget`, `BudgetRegistry` |
| **4. Optimieren** | Router, Cache, Kontext-Kompaktierung | `ModelRouter`, `PricingTier`, `LocalTCO` |

---

## Der Tokenomics-Grund (FinOps Foundation, 10/2026)

Die FinOps Foundation hat im September 2026 die Tokenomics
Foundation gestartet.  Es ist noch jung — kein Standard,
aber ein Weg.  Die vier Kern-Konzepte:

- **Generation** (Tokens erzeugt)
- **Use** (Tokens verbraucht)
- **Value** (was der Token bringt)
- **Cost Driver** (was kostet)

finops hat **Generation**, **Use**, **Cost Driver**
implementiert.  **Value** ist in `docs/kpi.md` als Doku
(Unter Unit Economics: `value-per-token`,
`revenue-per-call`).  Ein vollständiger Tokenomics-Import
ist noch nicht gebaut (s. `docs/technik-stack.md`).

---

## Wo finops im Framework steht (Maturity)

| Stufe | Was | finops-Standard |
|---|---|---|
| **Crawl** (Inform) | Sichtbar machen, Showback | `CostMeter`, `Showback`, `Tagging` |
| **Walk** (Optimize) | Router, Budget, Anomaly (menschlich validiert) | `ModelRouter`, `Budget`, `anomaly` |
| **Run** (Operate) | Cloud-native, Chargeback, Auto-Opt | **Nicht gebaut** (s. `docs/grenzen.md`) |

**Standard für KMU:** Crawl → Walk.  Run ist ein
Betrieb, kein Standard (kein Auto-Mapping,
kein Cloud-native ohne G0-Entscheid).

---

## Quellen

- [finops.org/framework](https://www.finops.org/framework/) — Framework
- [finops.org/wg/finops-for-ai](https://www.finops.org/wg/finops-for-ai-overview/)
- [data.finops.org/2025-report/](https://data.finops.org/2025-report/) — State of FinOps 2025
- [finops.org/insights/2025-finops-framework/](https://www.finops.org/wg/finops-for-ai-overview/) — Framework 2025
- [focus.finops.org/](https://focus.finops.org/) — FOCUS 1.2
- [langfuse.com/docs/observability/features/token-and-cost-tracking](https://langfuse.com/docs/observability/features/token-and-cost-tracking) — Token-Cost-Tracking
- [finops.org/wg/finops-for-ai-overview](https://www.finops.org/wg/finops-for-ai-overview/) — FinOps-for-AI Working Group
- [finops.org/wg/choosing-an-ai-approach-and-infrastructure-strategy](https://www.finops.org/wg/choosing-an-ai-approach-and-infrastructure-strategy/) — AI Infrastructure
- [finops.org/wg/unlocking-ai-business-value-with-finops](https://www.finops.org/wg/unlocking-ai-business-value-with-finops/) — Unlocking AI Value
- [langfuse.com/resources/engineering/llm-cost-management](https://langfuse.com/resources/engineering/llm-cost-management) — LLM Cost Management

Vollständige Liste in `docs/referenzen.md`.
