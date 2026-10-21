"""finops.bench — deterministischer FinOps-Bench.

Läuft in CI ohne Netz: liest finops/bench_data/finops-bench.json, führt
jeden Case durch, vergleicht mit `expect` (tolerant für Floats) und gibt
ein PASS/FAIL-Raster aus.  Kategorien: pricing, routing, budget, anomaly,
forecast, ingest, export.

Regression:  scripts/make-baseline.py speichert den aktuellen Zustand in
finops/bench_data/finops-bench-baseline.json; tests/test_bench_regression.py
blockt einen PR, der einen Case bricht (s. guardbench-Regression im
guardrails-Repo).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from .anomaly import RollingMedianDetector, StepChangeDetector, detect_any
from .budget import AlertLevel, Budget
from .meter import normalize_usage
from .pricing import LocalTCOInputs, Price, PriceCatalog
from .router import standard_router

BENCH_PATH = Path(__file__).parent / "bench_data" / "finops-bench.json"


@dataclass
class CaseResult:
    case_id: str
    category: str
    passed: bool
    expected: str
    got: str
    note: str = ""

    def line(self) -> str:
        mark = "PASS" if self.passed else "FAIL"
        return f"[{mark}] {self.case_id:<6} ({self.category})  " \
               f"erwartet={self.expected}  erhalten={self.got}"


def _run_case(case: Dict[str, Any]) -> CaseResult:
    kind = case["kind"]
    expect = case.get("expect", {})
    tol = expect.get("tol", 1e-6)
    inp = case["input"]
    try:
        if kind == "cost":
            cat = PriceCatalog.empty()
            cat.add(Price_for_case(inp.get("model"), cat))
            price = cat.lookup(inp.get("model", ""))
            got = price.cost(
                int(inp.get("input", 0)),
                int(inp.get("output", 0)),
                cached_input_tokens=int(inp.get("cached", 0)),
                context_tokens=int(inp.get("context", 0)),
            )
            ok = abs(got - expect.get("cost", float("nan"))) <= tol
            return CaseResult(case["id"], case["category"], ok,
                             f'cost≈{expect.get("cost")}', f'cost≈{got:.10g}')

        if kind == "normalize":
            n = normalize_usage(inp["usage"])
            ok = (n["input_tokens"] == expect["input_tokens"]
                  and n["output_tokens"] == expect["output_tokens"]
                  and n["cached_tokens"] == expect["cached_tokens"])
            return CaseResult(case["id"], case["category"], ok,
                             f'input={expect["input_tokens"]},'
                             f'cached={expect["cached_tokens"]}',
                             f'input={n["input_tokens"]},'
                             f'cached={n["cached_tokens"]}')

        if kind == "local_tco":
            t = LocalTCOInputs(
                gpu_hours=inp["gpu_hours"], gpu_count=inp["gpu_count"],
                gpu_hour_cost=inp["gpu_hour_cost"],
                host_cost=inp["host_cost"], operator_cost=inp["operator_cost"])
            monthly = t.monthly_cost()
            per = t.per_inference_cost(inp["inferences_per_month"])
            ok = (abs(monthly - expect["monthly_cost"]) <= tol
                  and abs(per - expect["per_inference"]) <= tol)
            return CaseResult(case["id"], case["category"], ok,
                             f'monthly={expect["monthly_cost"]},'
                             f'per={expect["per_inference"]}',
                             f'monthly={monthly:.6g},per={per:.6g}')

        if kind == "route":
            router = standard_router()
            d = router.route(
                quality_required=inp["quality"],
                sensitivity_requested=inp["sensitivity"],
                budget_per_call=inp["budget"],
                context_tokens=inp["context"],
            )
            got_chosen = d.chosen
            ok = (got_chosen == expect.get("chosen")
                  and d.quality_meet == expect.get("quality_meet", d.quality_meet)
                  and d.budget_met == expect.get("budget_met", d.budget_met))
            return CaseResult(case["id"], case["category"], ok,
                             f'chosen={expect.get("chosen")}',
                             f'chosen={got_chosen}')

        if kind == "budget":
            b = Budget("bench", total=inp["total"], currency=inp.get("currency", "CHF"))
            last = AlertLevel.OK
            for amt in inp["records"]:
                a = b.record(amt)
                last = a.level
            ok = (last == AlertLevel(expect["level"])
                  and b.is_blocked() == expect["is_blocked"]
                  and abs(b.ratio - expect["ratio"]) <= tol)
            return CaseResult(case["id"], case["category"], ok,
                             f'level={expect["level"]},blocked={expect["is_blocked"]}',
                             f'level={last.value},blocked={b.is_blocked()}')

        if kind == "anomaly":
            series = inp["series"]
            if inp["detector"] == "median":
                alerts = RollingMedianDetector(window=inp.get("window", 7)).detect(series)
            elif inp["detector"] == "step_change":
                alerts = StepChangeDetector().detect(series)
            else:
                alerts = detect_any(series, window=inp.get("window", 7))
            ok = len(alerts) >= expect.get("min_alerts", 1)
            return CaseResult(case["id"], case["category"], ok,
                             f'min_alerts>= {expect.get("min_alerts", 1)}',
                             f'alerts={len(alerts)} ({[a.detected for a in alerts]})')

        if kind == "pace":
            # finops.forecast.pace — Tempo -> Status (fail-loud)
            from .forecast import pace, PaceStatus
            b = pace(
                total=inp["total"], spent=inp["spent"],
                elapsed_days=inp.get("elapsed_days", 0.0),
                period_days=inp.get("period_days", 30.0),
                warning_ratio=expect.get("warning_ratio", 1.0),
                overrun_ratio=expect.get("overrun_ratio", 1.2),
            )
            exp_status = expect["status"]
            ok = b.status.value == exp_status
            # pace_ratio nur vergleichen, wenn in expect (inf nicht vergleichbar)
            if "pace_ratio" in expect:
                ok = ok and abs(b.pace_ratio - expect["pace_ratio"]) <= tol
            if "projected_total" in expect:
                ok = ok and abs(b.projected_total - expect["projected_total"]) <= tol
            return CaseResult(case["id"], case["category"], ok,
                             f'status={exp_status}',
                             f'status={b.status.value},pace={b.pace_ratio},proj={b.projected_total}')

        if kind == "focus":
            # finops.ingest.parse_focus — FOCUS-Rechnung -> Meter-Vokabular
            from .ingest import parse_focus, FocusCurrencyMismatchError
            data = inp["data"]
            # Optionaler Currency-Mismatch-Test
            if inp.get("mismatch"):
                try:
                    parse_focus(data, currency=inp.get("currency", "CHF"))
                    got = "no-exception"
                except FocusCurrencyMismatchError:
                    got = "mismatch"
                ok = got == (inp.get("expect_mismatch") or "mismatch")
                return CaseResult(case["id"], case["category"], ok,
                                 f'mismatch={inp.get("expect_mismatch", "mismatch")}',
                                 got)
            summary = parse_focus(data, currency=inp.get("currency", "USD"))
            ok = (abs(summary.total - expect.get("total", float("nan"))) <= tol
                  and abs(summary.lines[0].cost - expect.get("line0_cost", float("nan"))) <= tol
                  if expect.get("total", None) is not None
                  and expect.get("line0_cost", None) is not None
                  else (abs(summary.total - expect.get("total", float("nan"))) <= tol))
            return CaseResult(case["id"], case["category"], ok,
                             f'total={expect.get("total")}',
                             f'total={summary.total},lines={len(summary.lines)}')

        if kind == "chargeback":
            # finops.export.chargeback_csv — Chargeback-Split als CSV
            from .export import chargeback_csv
            if inp.get("fail_loud"):
                try:
                    chargeback_csv(inp["total"], inp.get("shares", {}),
                                   currency=inp.get("currency", "CHF"))
                    got = "no-exception"
                except ValueError:
                    got = "failloud"
                ok = got == (inp.get("expect_fail", "failloud"))
                return CaseResult(case["id"], case["category"], ok,
                                 f'fail_loud={inp.get("expect_fail", "failloud")}',
                                 got)
            got = chargeback_csv(inp["total"], inp["shares"],
                                 currency=inp.get("currency", "CHF"))
            exp = expect["csv"]
            ok = got == exp
            return CaseResult(case["id"], case["category"], ok,
                             "chargeback csv",
                             f"{'ok' if ok else 'MISMATCH (len %d != %d)' % (len(got), len(exp))}")

        if kind == "long":
            # finops.export.showback_long_csv — Pivoting-CSV pro Scope
            from .export import showback_long_csv
            from .showback import ShowbackReport
            reps = [
                ShowbackReport(
                    name=r["name"], total=r.get("total", 0.0),
                    by_model=r.get("by_model", {}),
                    by_use_case=r.get("by_use_case", {}),
                    trend=r.get("trend", 0.0), alert=r.get("alert", ""),
                )
                for r in inp["reports"]
            ]
            got = showback_long_csv(reps, currency=inp.get("currency", "CHF"))
            ok = got == expect["csv"]
            return CaseResult(case["id"], case["category"], ok,
                             "long csv",
                             f"{'ok' if ok else 'MISMATCH (len %d != %d)' % (len(got), len(expect['csv']))}")

        if kind == "markdown":
            # finops.export.showback_markdown — Monatsbericht als Markdown
            from .export import showback_markdown
            from .showback import ShowbackReport
            reps = [
                ShowbackReport(
                    name=r["name"], total=r.get("total", 0.0),
                    by_model=r.get("by_model", {}),
                    by_use_case=r.get("by_use_case", {}),
                    trend=r.get("trend", 0.0), alert=r.get("alert", ""),
                )
                for r in inp["reports"]
            ]
            got = showback_markdown(reps, currency=inp.get("currency", "CHF"))
            ok = got == expect["md"]
            return CaseResult(case["id"], case["category"], ok,
                             "markdown",
                             f"{'ok' if ok else 'MISMATCH (len %d != %d)' % (len(got), len(expect['md']))}")

        return CaseResult(case["id"], case["category"], False, "n/a",
                          f'unknown kind {kind!r}')
    except Exception as e:
        return CaseResult(case["id"], case["category"], False,
                          "erwartet OK", f"Exception: {type(e).__name__}: {e}")


def run(bench: Dict[str, Any]) -> list:
    return [_run_case(c) for c in bench["cases"]]


def main(json_path=None):
    path = Path(json_path) if json_path else BENCH_PATH
    with open(path, encoding="utf-8") as f:
        bench = json.load(f)
    results = run(bench)
    passed = sum(1 for r in results if r.passed)
    total = len(results)
    print(f"=== FINOPS-BENCH ===  {path.name}")
    print(f"{passed}/{total} bestanden  "
          f"({100*passed/total:.0f}%)" if total else "0/0")
    for r in results:
        print(r.line())
    if not all(r.passed for r in results):
        return 1
    return 0


def _synthetic_price_for_case(model, cat):
    """Fuer die Bench: baut einen Preis fuer das Modell anhand
    bekannter Bench-Modelle.  Nur fuer m-* (synthetisch)."""
    specs = {
        "m-cheap":   (0.5, 0.5, False),
        "m-mid":     (2.5, 2.5, False),
        "m-big":     (12.5, 12.5, False),
        "m-local":   (0.0, 0.0, True),
    }
    if model in specs:
        from .pricing import Price
        inp, out, local = specs[model]
        return Price(model, inp, out, local=local)
    # Sonst aus DEFAULT_PRICES fangen
    from .pricing import DEFAULT_PRICES
    p = DEFAULT_PRICES[model]
    return p


# Alias so dass _run_case auf `Price_for_case` zugreifen kann
Price_for_case = _synthetic_price_for_case
