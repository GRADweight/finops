"""FinOps-Bench: deterministische Fälle mit erwarteten Ergebnissen.

Jeder Fall in ``bench_data/cases.json`` hat ``id``, ``category``, ``kind``,
``input``, ``expect`` und eine Begründung (``note``). Fälle mit
``regression`` belegen, dass ein früherer Fehler behoben bleibt.

Regressionstor: ``bench_data/baseline.json`` speichert je Fall den Status
und einen SHA-256-Fingerabdruck des tatsächlichen Ergebnisses. Die Tests
verlangen, dass jeder Fall in der Baseline steht und umgekehrt, dass alle
Fälle bestehen und dass sich kein Ergebnis unbemerkt ändert. Eine neue
Baseline entsteht nur bewusst mit ``python scripts/make_baseline.py``.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from importlib import resources
from typing import Any

from .anomaly import detect
from .budget import Budget
from .classification import Residency, Sensitivity
from .focus import FocusValidationError, read_focus_csv
from .forecast import forecast_period
from .fx import FxRates
from .money import Money
from .pricing import MissingRateError, ModelPrice, PriceCatalog
from .report import chargeback
from .router import ModelProfile, ResidencyPolicy, Router, RouteRequest
from .scope import Scope
from .usage import UsageShapeError, normalize_usage

__all__ = ["CaseResult", "digest", "load_baseline", "load_cases", "run"]


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    category: str
    passed: bool
    got: Any
    expected: Any
    note: str

    @property
    def digest(self) -> str:
        return digest(self.got)


def digest(value: Any) -> str:
    """SHA-256 über die kanonische JSON-Darstellung eines Ergebnisses."""
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _data(name: str) -> Any:
    text = resources.files("gradweight_finops").joinpath(f"bench_data/{name}").read_text("utf-8")
    return json.loads(text)


def load_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = _data("cases.json")["cases"]
    return cases


def load_baseline() -> dict[str, dict[str, Any]]:
    entries: list[dict[str, Any]] = _data("baseline.json")
    return {e["id"]: e for e in entries}


def _catalog(raw: list[Mapping[str, Any]] | None) -> PriceCatalog:
    return (
        PriceCatalog([ModelPrice.from_mapping(p) for p in raw]) if raw else PriceCatalog.default()
    )


def _k_normalize(inp: Mapping[str, Any]) -> Any:
    try:
        u = normalize_usage(inp["usage"], format=inp.get("format"), strict=inp.get("strict", True))
    except UsageShapeError as exc:
        return {"error": type(exc).__name__, "contains": str(exc)}
    d = u.to_dict()
    d.pop("warnings")
    # Tarif, Modus und Ort nur ausgeben, wenn gemeldet (stabile Ergebnisse älterer Fälle).
    for key in ("service_tier", "speed", "inference_geo"):
        if d[key] is None:
            d.pop(key)
    return d


def _k_cost(inp: Mapping[str, Any]) -> Any:
    cat = _catalog(inp.get("catalog"))
    price = cat.lookup(inp["model"], on=date.fromisoformat(inp["on"]))
    usage = normalize_usage(inp["usage"], format=inp.get("format"))
    try:
        breakdown = price.cost(usage, batch=inp.get("batch", False))
    except MissingRateError as exc:
        return {"error": type(exc).__name__, "contains": str(exc)}
    return {
        "total": format(breakdown.total.amount.normalize(), "f"),
        "currency": breakdown.currency,
    }


def _k_fx(inp: Mapping[str, Any]) -> Any:
    fx = FxRates.from_mapping(inp["rates"])
    out = fx.convert(Money(Decimal(inp["amount"]), inp["from"]), inp["to"])
    return {"amount": str(out.rounded().amount), "currency": out.currency}


def _k_anomaly(inp: Mapping[str, Any]) -> Any:
    days = None
    if "start" in inp:
        start = date.fromisoformat(inp["start"])
        days = [start + timedelta(days=i) for i in range(len(inp["series"]))]
    found = detect(inp["series"], inp["method"], days=days, **inp.get("params", {}))
    return [{"index": a.index, "severity": a.severity.name} for a in found]


def _k_route(inp: Mapping[str, Any]) -> Any:
    cat = _catalog(inp.get("catalog"))
    profiles = [
        ModelProfile(
            model=p["model"],
            residency=Residency(p["residency"]) if p.get("residency") else None,
            max_sensitivity=Sensitivity.parse(p["max_sensitivity"])
            if p.get("max_sensitivity")
            else None,
            quality=p.get("quality", {}),
            context_window=p.get("context_window"),
        )
        for p in inp["profiles"]
    ]
    router = Router(cat, profiles, ResidencyPolicy.example(), currency="USD")
    req = RouteRequest(
        task_class=inp["task_class"],
        sensitivity=Sensitivity.parse(inp["sensitivity"]),
        input_tokens=inp["input_tokens"],
        expected_output_tokens=inp["output_tokens"],
        on=date.fromisoformat(inp["on"]),
        min_quality=inp.get("min_quality"),
    )
    decision = router.route(req, candidates=inp.get("candidates"))
    return {"chosen": decision.chosen}


def _k_budget(inp: Mapping[str, Any]) -> Any:
    b = Budget("bench", Money(Decimal(inp["limit"]), "CHF"))
    level = None
    for amount in inp["records"]:
        level = b.record(Money(Decimal(amount), "CHF")).level.name
    return {"level": level}


def _k_forecast(inp: Mapping[str, Any]) -> Any:
    start = date.fromisoformat(inp["start"])
    daily = [(start + timedelta(days=i), Decimal(v)) for i, v in enumerate(inp["daily"])]
    fc = forecast_period(daily, start, date.fromisoformat(inp["end"]), method=inp["method"])
    return {"projected_total": str(fc.projected_total.quantize(Decimal("0.01")))}


def _k_focus(inp: Mapping[str, Any]) -> Any:
    text = "\n".join(inp["csv"]) + "\n"
    try:
        ds = read_focus_csv(io.StringIO(text), strict=True)
    except FocusValidationError as exc:
        return {"rules": sorted({v.rule for v in exc.violations if v.severity == "error"})}
    summary = ds.summarize(
        cost_basis=inp.get("cost_basis", "EffectiveCost"), ai_only=inp.get("ai_only", False)
    )
    return {"total": format(summary.total.amount.normalize(), "f"), "rows": summary.rows}


def _k_chargeback(inp: Mapping[str, Any]) -> Any:
    parts = chargeback(
        Money(Decimal(inp["total"]), "CHF"), {k: Decimal(v) for k, v in inp["weights"].items()}
    )
    return {k: str(v.amount) for k, v in parts.items()}


def _k_tags(inp: Mapping[str, Any]) -> Any:
    scope = Scope("bench", "owner", default_tags=inp["scope_tags"]) if "scope_tags" in inp else None
    explicit = inp.get("tags")
    if scope is None:
        return dict(explicit or {})
    return scope.tags_for(explicit)


_KINDS: dict[str, Callable[[Mapping[str, Any]], Any]] = {
    "normalize": _k_normalize,
    "cost": _k_cost,
    "fx": _k_fx,
    "anomaly": _k_anomaly,
    "route": _k_route,
    "budget": _k_budget,
    "forecast": _k_forecast,
    "focus": _k_focus,
    "chargeback": _k_chargeback,
    "tags": _k_tags,
}


def _matches(got: Any, expected: Any) -> bool:
    if isinstance(expected, dict) and "contains" in expected and isinstance(got, dict):
        return got.get("error") == expected.get("error") and expected["contains"] in got.get(
            "contains", ""
        )
    return bool(got == expected)


def run(cases: list[dict[str, Any]] | None = None) -> list[CaseResult]:
    results = []
    for case in cases if cases is not None else load_cases():
        handler = _KINDS.get(case["kind"])
        if handler is None:
            got: Any = {"error": f"unbekannte Art {case['kind']!r}"}
        else:
            try:
                got = handler(case["input"])
            except Exception as exc:
                got = {"exception": f"{type(exc).__name__}: {exc}"}
        results.append(
            CaseResult(
                case_id=case["id"],
                category=case["category"],
                passed=handler is not None and _matches(got, case["expect"]),
                got=got,
                expected=case["expect"],
                note=case.get("note", ""),
            )
        )
    return results


def summary_lines(results: list[CaseResult]) -> list[str]:
    passed = sum(r.passed for r in results)
    cats = sorted({r.category for r in results})
    lines = [f"FinOps-Bench: {passed}/{len(results)} bestanden ({len(cats)} Kategorien)"]
    for r in results:
        lines.append(f"[{'PASS' if r.passed else 'FAIL'}] {r.case_id:<8} {r.category:<10} {r.note}")
        if not r.passed:
            lines.append(f"         erwartet {r.expected!r}, erhalten {r.got!r}")
    return lines
