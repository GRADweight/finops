"""finops CLI — lauffahig, kein Netz.

Befehle:
  python3 -m finops bench                 # FinOps-Bench (18 Cases, 4 Kategorien)
  python3 -m finops bench --json          # Ergebnis als JSON
  python3 -m finops demo                  # kompletter Showback-Report
  python3 -m finops demo > report.md

Alle Beispiele verwenden nur erfundene, synthetische Daten.
"""

from __future__ import annotations

import json
import sys

from . import bench as _bench_mod
from .anomaly import detect_any
from .budget import AlertLevel, Budget, BudgetRegistry
from .export import chargeback_csv, showback_long_csv, showback_markdown
from .forecast import PaceStatus, pace
from .ingest import parse_focus
from .meter import CostMeter
from .pricing import LocalTCOInputs, PriceCatalog
from .router import standard_router
from .scope import ProviderScope, Scope, Tagging
from .showback import chargeback_split, showback_by_scope


def cmd_bench(args):
    path = None
    as_json = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            as_json = True
        elif a == "--path" and i + 1 < len(args):
            i += 1
            path = args[i]
        i += 1
    with open(path or _bench_mod.BENCH_PATH, encoding="utf-8") as f:
        data = json.load(f)
    results = _bench_mod.run(data)
    if as_json:
        payload = [
            {
                "id": r.case_id, "category": r.category, "passed": r.passed,
                "expected": r.expected, "got": r.got, "note": r.note,
            }
            for r in results
        ]
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0 if all(r.passed for r in results) else 1
    _bench_mod.main(path)
    return 0 if all(r.passed for r in results) else 1


def cmd_demo(_args):
    print("=== GRADweight · finops — Demo (erfundene Daten, null Netz) ===\n")

    # 1. Scope und Tagging
    scope = Scope(
        name="KI-Innerdienst",
        owner="Team: AI-CX",
        budget=500.0,
        tagging=Tagging(project="innerdienst", team="AI-CX",
                        cost_center="CX-01", environment="prod",
                        workload="inference", sensitivity="medium"),
        provider=ProviderScope.PAAS,
        notes="RAG-Innerdienst, gpt-4o-mini + lokales Fallback",
    )
    print("## 1. Scope (FinOps Framework 2025: Segment von Ausgaben)")
    print(scope.audit())
    for err in scope.tagging.validate():
        print("  WARNUNG Tag:", err)
    print()

    # 2. Meter mit Budget
    registry = BudgetRegistry()
    registry.add(Budget(name="KI-Innerdienst-September", total=500.0, currency="CHF",
                        warning_ratio=0.8, threshold_ratio=1.0))
    meter = CostMeter(catalog=PriceCatalog.default(), registry=registry)

    # 3. Aufrufe verbuchen (ein inclusive-usage, wie OpenAI liefert)
    print("## 2. Kosten-Meter: 5 Aufrufe, ein inclusive OpenAI-usage")
    scenarios = [
        ({"input_tokens": 12000, "output_tokens": 3000, "cached_tokens": 4000}),
        ({"input_tokens": 8000, "output_tokens": 2000, "cached_tokens": 0}),
        ({"input_tokens": 50000, "output_tokens": 1000, "cached_tokens": 10000}),
        ({"input_tokens": 3000, "output_tokens": 500, "cached_tokens": 0}),
        ({"input_tokens": 20000, "output_tokens": 8000, "cached_tokens": 5000}),
    ]
    for usage in scenarios:
        rec = meter.record_call(
            "gpt-4o-mini", usage, scope=scope,
            tag=scope.tagging, budget_name="KI-Innerdienst-September",
            currency="CHF",
        )
        print(f"  {rec.model:<12} {rec.cost:.4f} CHF  "
              f"(in={rec.input_tokens}, out={rec.output_tokens}, "
              f"cached={rec.cached_tokens})")
    alert = registry.get("KI-Innerdienst-September").events[-1]
    print(f"\n  Budget-Zustand: {registry.get('KI-Innerdienst-September').audit()}")
    print(f"  Letzter Alert-Level: {alert.level.value}")
    print()

    # 4. Router
    print("## 3. Modell-Router (Qualität x Budget x DSG)")
    router = standard_router()
    scenarios_route = [
        ("Stand: quality>=0.85, sens=low,  budget=10", 0.85, "low", 10.0),
        ("Hochwert: quality>=0.93, sens=low, budget=10", 0.93, "low", 10.0),
        ("DSG hoch: quality>=0.85, sens=high, budget=10", 0.85, "high", 10.0),
        ("Budget-Enge: quality>=0.93, sens=low, budget=1e-6", 0.93, "low", 1e-6),
    ]
    for title, q, s, b in scenarios_route:
        d = router.route(q, s, b, context_tokens=1000)
        chosen = d.chosen or "FAIL-LOUD (kein Modell)"
        flag = "ok" if d.chosen else "BLOCK"
        print(f"  [{flag}] {title}\n        → {chosen}   "
              f"(q_meet={d.quality_meet}, budget_met={d.budget_met})")
    print()

    # 5. Lokal TCO
    print("## 4. Lokales Modell — TCO statt API")
    t = LocalTCOInputs(gpu_hours=720, gpu_count=1, gpu_hour_cost=0.5,
                       host_cost=100, operator_cost=50)
    print(f"  720 Std * 1 GPU * 0.5 CHF + 100 Hosting + 50 Betrieb = "
          f"{t.monthly_cost():.0f} CHF/Mo")
    print(f"  Bei 50'000 Inferenzen/Mo: {t.per_inference_cost(50000):.4f} CHF/Inferenz")
    print()

    # 6. Anomalie
    print("## 5. Anomalie-Erkennung (MAD-Median + Step-Change)")
    series = [100, 100, 100, 100, 100, 800, 100, 100]
    for a in detect_any(series, window=7, relative=0.5, absolute=100.0):
        print(f"  index {a.index}: {a.detected} "
              f"(severity={a.severity}) — {a.reason}")
    print()

    # 7. Showback
    print("## 6. Showback — Kostenzuordnung (FinOps Operate)")
    reports = showback_by_scope(meter, [scope])
    for rep in reports:
        print(rep.as_text())
    print()

    print("## 7. CostReport (Summary)")
    print(meter.report().as_text())
    print()

    # Chargeback
    print("## 8. Chargeback-Split (Shared-Endpunkt, 4 Nutzer)")
    split = chargeback_split(100.0, {"A": 2, "B": 1, "C": 1})
    for name, cost in split.items():
        print(f"  {name}: {cost:.2f}")

    # 9. Forecasts — Pace / Burn-Down
    print("\n## 9. Pace / Burn-down (FinOps Inform-Operate)")
    print(pace(total=500.0, spent=380.0, elapsed_days=18.0, period_days=30.0).audit())
    print(pace(total=500.0, spent=100.0, elapsed_days=18.0, period_days=30.0).audit())

    # 10. FOCUS-Import (Rechnung -> Meter)
    print("\n## 10. FOCUS-Import (Cloud-Rechnung -> Meter-Vokabular)")
    summary = parse_focus([
        {"resourceId": "i-1", "accountId": "111", "accountName": "AWS-Prod",
         "service": "AmazonEC2", "region": "eu-west-1", "period": "2026-08",
         "cost": 42.50, "currency": "USD"},
        {"resourceId": "m-1", "accountId": "222", "accountName": "OpenAI",
         "service": "gpt-4o-mini", "region": "--", "period": "2026-08",
         "cost": 9.50, "model": "gpt-4o-mini"},
    ], currency="USD")
    print(summary.audit())
    for ln in summary.lines:
        print(f"  {ln.resource_id} -> {ln.as_meter_record()['model']} ({ln.cost:.2f} {ln.currency})")

    # 11. Export — Chargeback (CSV) und Showback (Markdown)
    print("\n## 11. Export (Finanzbuchhaltung + Monatsbericht, null Netz)")
    # Chargeback als CSV (fuer die Buchhaltung: Summenzeile, Waehrungskommentar)
    print("  --- Chargeback-CSV ---")
    print(chargeback_csv(100.0, {"Team AI-CX": 3, "Team AI-HR": 1,
                                  "Team AI-DL": 2}, currency="CHF"))
    # Showback als Markdown (fuer den Monatsbericht)
    print("  --- Showback-Markdown ---")
    print(showback_markdown(reports, currency="CHF"))
    return 0


def main(argv=None):
    argv = argv or sys.argv[1:]
    if not argv:
        print(__doc__)
        return 1
    cmd, rest = argv[0], argv[1:]
    if cmd == "bench":
        return cmd_bench(rest)
    if cmd == "demo":
        return cmd_demo(rest)
    if cmd == "export":
        # Export: Chargeback-Split (total + gewichtete Parteien) als CSV
        if not rest:
            print("usage: finops export <total> <Partei:Gewicht> ...")
            print("beispiel: finops export 100 A:2 B:1 C:1   (als CSV auf stdout)")
            print("         finops export 100 Team-A:3 Team-B:1 --md --currency CHF")
            return 1
        import argparse
        ap = argparse.ArgumentParser(prog="finops export")
        ap.add_argument("total", type=float)
        ap.add_argument("shares", nargs="+", help="Partei:Gewicht, z. B. A:2")
        ap.add_argument("--currency", default="CHF")
        ap.add_argument("--md", action="store_true", help="Markdown statt CSV")
        a = ap.parse_args(rest)
        shares = {}
        for s in a.shares:
            name, _, w = s.partition(":")
            shares[name] = float(w or 1.0)
        if a.md:
            from .showback import ShowbackReport
            print(showback_markdown(
                [ShowbackReport(name=n, total=c,
                                by_use_case={"chargeback": c})
                 for n, c in chargeback_split(a.total, shares).items()],
                currency=a.currency))
        else:
            print(chargeback_csv(a.total, shares, currency=a.currency))
        return 0
    if cmd == "forecast":
        import argparse
        ap = argparse.ArgumentParser(prog="finops forecast")
        ap.add_argument("total", type=float, help="Budget (z. B. 500.0)")
        ap.add_argument("spent", type=float, help="Bisher (z. B. 380.0)")
        ap.add_argument("elapsed_days", type=float, default=15.0)
        ap.add_argument("period_days", type=float, default=30.0)
        ap.add_argument("--warn", type=float, default=1.0, dest="warn")
        ap.add_argument("--over", type=float, default=1.2, dest="over")
        a = ap.parse_args(rest)
        b = pace(a.total, a.spent, a.elapsed_days, a.period_days,
                 warning_ratio=a.warn, overrun_ratio=a.over)
        print(b.audit())
        return 0 if b.status == PaceStatus.OK else 1
    print(f"Unbekannter Befehl: {cmd!r}.  Verfügt: bench, demo, export, forecast")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
