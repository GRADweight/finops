"""GRADweight · finops — AI FinOps, lauffähig.

Ein deterministischer, null-Netz-, null-Abhängigkeits-Kern aus sieben
Bausteinen:

  pricing    — Token-Kosten, gestufte Preise, lokale TCO, Aggregation
  scope      — FinOps-Scope-Konzept (Framework 2025) + Tagging
  router     — Modell-Routing nach Qualität, Kosten, DSG, Kontext
  budget     — Budgetierung, Warnschwellen, fail-loud Alerts
  anomaly    — MAD-Median und Step-Change Anomalie-Erkennung
  meter      — zentraler Kosten-Meter mit Token-Bucket-Dedup
  showback   — Kostenzuordnung pro Scope, chargeback-Split
  forecast   — Pace / Burn-down (Tempo, projiziertes Monatende)
  ingest     — FOCUS-Parser (Rechnungs-Import in Meter-Vokabular)
  export     — Chargeback/Showback als CSV und Markdown (für die
               Finanzbuchhaltung + Monatsbericht)

Bewusst: jede Rechnung ist prüfbar.  `finops -m bench` läuft in CI
ohne Netz und gibt `finops-bench.json` aus.  Siehe
docs/vorgehen.md für den Ablauf und docs/technik-stack.md für den
vollen technischen Baumeister-Stack (was wo läuft, was mit dem Cloud-
Anbieter, was lokal).

Keine externe Abhängigkeit.  Der Kern läuft auf Python 3.8+.
Für Produktion: OpenTelemetry + Langfuse + Cloud-native Anomaly
Detection — s. docs/technik-stack.md.
"""

from .anomaly import (
    Anomaly,
    RollingMedianDetector,
    StepChangeDetector,
    detect_any,
)
from .budget import Alert, AlertLevel, Budget, BudgetRegistry
from .meter import CallRecord, CostMeter, CostReport, normalize_usage
from .pricing import (
    CostAggregation,
    DEFAULT_PRICES,
    LocalTCOInputs,
    Price,
    PriceCatalog,
    UsageTier,
)
from .forecast import Burn, PaceStatus, pace
from .ingest import FocusLine, FocusParser, parse_focus
from .router import ModelRouter, RouteCandidate, RouteDecision
from .scope import ProviderScope, Scope, Tagging
from .showback import ShowbackReport, chargeback_split, showback_by_scope
from .export import chargeback_csv, showback_long_csv, showback_markdown

__version__ = "0.3.0"

__all__ = [
    # pricing
    "Price", "PriceCatalog", "UsageTier", "LocalTCOInputs",
    "CostAggregation", "DEFAULT_PRICES",
    # scope
    "Scope", "Tagging", "ProviderScope",
    # router
    "ModelRouter", "RouteCandidate", "RouteDecision",
    # budget
    "Budget", "BudgetRegistry", "Alert", "AlertLevel",
    # anomaly
    "Anomaly", "RollingMedianDetector", "StepChangeDetector", "detect_any",
    # meter
    "CostMeter", "CostReport", "CallRecord", "normalize_usage",
    # showback
    "ShowbackReport", "chargeback_split", "showback_by_scope",
    # forecast (pace / burn-down)
    "pace", "Burn", "PaceStatus",
    # ingest (FOCUS 1.1/1.2)
    "FocusParser", "parse_focus", "FocusLine",
    # export (Chargeback/Showback -> CSV/Markdown)
    "chargeback_csv", "showback_long_csv", "showback_markdown",
    "__version__",
]
