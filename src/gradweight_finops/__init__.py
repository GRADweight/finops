"""gradweight-finops: LLM-Kosten messen, zuordnen und steuern.

Öffentliche API (stabil innerhalb einer Minor-Version)::

    from gradweight_finops import (
        normalize_usage, Usage, UsageFormat,          # Usage-Normalisierung
        PriceCatalog, ModelPrice,                     # Preise
        Money, FxRates,                               # Geld und Währungen
        CostMeter, Scope, TagPolicy,                  # Messen und Zuordnen
        Budget, BudgetRegistry, forecast_period,      # Steuern
        read_focus_csv,                               # FOCUS-Import
        Router, ModelProfile, ResidencyPolicy,        # Modellwahl
        Sensitivity, Residency,
        analyze_savings, SavingsAssumptions,          # Sparanalyse
    )
"""

from __future__ import annotations

from .anomaly import Anomaly, Direction, Severity, detect, detect_any
from .budget import Alert, AlertLevel, Budget, BudgetExceededError, BudgetRegistry
from .classification import Residency, Sensitivity
from .focus import FocusDataset, FocusValidationError, read_focus_csv, read_focus_parquet
from .forecast import Forecast, OutlookStatus, forecast_period
from .fx import FxError, FxRates
from .meter import CallRecord, CostMeter
from .money import CurrencyMismatchError, Money
from .pricing import (
    CostBreakdown,
    MissingRateError,
    ModelPrice,
    PriceCatalog,
    PromptTier,
    Rates,
    UnknownModelError,
)
from .router import ModelProfile, ResidencyPolicy, RouteDecision, Router, RouteRequest
from .savings import SavingsAssumptions, SavingsReport, analyze_savings
from .scope import Scope, TagPolicy
from .usage import Usage, UsageFormat, UsageShapeError, detect_format, normalize_usage

__version__ = "0.4.0"

__all__ = [
    "Alert",
    "AlertLevel",
    "Anomaly",
    "Budget",
    "BudgetExceededError",
    "BudgetRegistry",
    "CallRecord",
    "CostBreakdown",
    "CostMeter",
    "CurrencyMismatchError",
    "Direction",
    "FocusDataset",
    "FocusValidationError",
    "Forecast",
    "FxError",
    "FxRates",
    "MissingRateError",
    "ModelPrice",
    "ModelProfile",
    "Money",
    "OutlookStatus",
    "PriceCatalog",
    "PromptTier",
    "Rates",
    "Residency",
    "ResidencyPolicy",
    "RouteDecision",
    "RouteRequest",
    "Router",
    "SavingsAssumptions",
    "SavingsReport",
    "Scope",
    "Sensitivity",
    "Severity",
    "TagPolicy",
    "UnknownModelError",
    "Usage",
    "UsageFormat",
    "UsageShapeError",
    "__version__",
    "analyze_savings",
    "detect",
    "detect_any",
    "detect_format",
    "forecast_period",
    "normalize_usage",
    "read_focus_csv",
    "read_focus_parquet",
]
