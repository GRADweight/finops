"""Kommandozeile: ``gradweight-finops <befehl>`` oder ``python -m gradweight_finops``.

Exit-Codes: 0 = in Ordnung, 1 = Befund (z. B. veraltete Preise, ungültige
FOCUS-Datei, Bench-Fehler), 2 = Bedienungs- oder Eingabefehler.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections.abc import Sequence
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from . import __version__
from .anomaly import Direction, detect
from .bench import run as run_bench
from .bench import summary_lines
from .focus import FocusValidationError, read_focus_csv, read_focus_parquet
from .forecast import forecast_period
from .fx import FxError, FxRates
from .meter import CostMeter
from .money import round_money
from .pricing import MissingRateError, PriceCatalog, UnknownModelError
from .report import showback_csv, showback_markdown
from .savings import SavingsAssumptions, analyze_savings
from .usage import UsageShapeError, normalize_usage
from .usagelog import UsageLogError, replay_usage_log

__all__ = ["main"]


class _CliError(Exception):
    pass


def _read_json(path: str) -> Any:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise _CliError(f"{path}: kein gültiges JSON ({exc.msg})") from None


def _catalog(args: argparse.Namespace) -> PriceCatalog:
    cat = PriceCatalog.from_file(args.catalog) if args.catalog else PriceCatalog.default()
    for override in args.override or []:
        cat = cat.with_overrides(PriceCatalog.from_file(override))
    return cat


def _today(args: argparse.Namespace) -> date:
    return date.fromisoformat(args.today) if args.today else datetime.now(timezone.utc).date()


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=False))


# -- Befehle -----------------------------------------------------------------


def cmd_normalize(args: argparse.Namespace) -> int:
    usage = normalize_usage(_read_json(args.file), format=args.format, strict=not args.lenient)
    _print_json(usage.to_dict())
    return 0


def cmd_cost(args: argparse.Namespace) -> int:
    usage = normalize_usage(_read_json(args.file), format=args.format, strict=not args.lenient)
    on = date.fromisoformat(args.date) if args.date else datetime.now(timezone.utc).date()
    price = _catalog(args).lookup(args.model, on=on, provider=args.provider)
    _print_json(price.cost(usage, batch=args.batch).as_dict())
    return 0


def cmd_prices(args: argparse.Namespace) -> int:
    cat = _catalog(args)
    if args.action == "list":
        for e in sorted(cat.entries, key=lambda e: (e.provider, e.model, e.valid_from or date.min)):
            period = f"{e.valid_from or '…'} bis {e.valid_until or '…'}"
            r = e.standard
            print(
                f"{e.provider}/{e.model} [{period}] {e.currency} je 1M Token: "
                f"input {r.input}, cache_read {r.cache_read}, output {r.output}; "
                f"Stand {e.retrieved}, Quelle {e.source}"
            )
        return 0
    today = _today(args)
    stale = cat.stale_entries(today, args.max_age_days)
    for e in stale:
        age = (today - e.retrieved).days
        print(
            f"WARNUNG: {e.provider}/{e.model} Stand {e.retrieved} ist {age} Tage alt "
            f"(> {args.max_age_days}); Quelle prüfen: {e.source}",
            file=sys.stderr,
        )
    if not stale:
        print(
            f"Preiskatalog aktuell: {len(cat)} Einträge, keiner älter als {args.max_age_days} Tage."
        )
    return 1 if stale else 0


def _fx(path: str | None) -> FxRates | None:
    return FxRates.from_file(path) if path else None


def cmd_focus(args: argparse.Namespace) -> int:
    reader = read_focus_parquet if args.file.endswith(".parquet") else read_focus_csv
    try:
        ds = reader(args.file, strict=False)
    except FocusValidationError as exc:
        for v in exc.violations:
            print(v.describe(), file=sys.stderr)
        return 1
    if args.action == "validate":
        for v in ds.violations:
            print(f"{v.severity.upper()}: {v.describe()}")
        print(
            f"{len(ds.rows)} gültige Zeilen, {len(ds.errors)} Fehler, "
            f"{len(ds.violations) - len(ds.errors)} Warnungen (FOCUS {ds.focus_version})."
        )
        return 0 if ds.is_valid else 1
    summary = ds.summarize(
        cost_basis=args.cost_basis,
        group_by=args.by,
        ai_only=args.ai_only,
        currency=args.currency,
        fx=_fx(args.fx),
    )
    groups = ", ".join(summary.group_by)
    print(f"Kostenbasis: {summary.cost_basis}; Zeilen: {summary.rows}; Gruppierung: {groups}")
    for key, money in summary.as_rows():
        print(f"  {' / '.join(key)}: {money.rounded()}")
    print(f"Total: {summary.total.rounded()}")
    if summary.fx_note:
        print(summary.fx_note)
    if ds.errors:
        print(f"Hinweis: {len(ds.errors)} ungültige Zeile(n) ausgelassen (siehe 'focus validate').")
    return 0


def _read_series(path: str) -> tuple[list[date], list[Decimal]]:
    days: list[date] = []
    values: list[Decimal] = []
    with Path(path).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or not {"date", "cost"} <= set(reader.fieldnames):
            raise _CliError(f"{path}: Spalten 'date' und 'cost' erwartet")
        for row in reader:
            line = reader.line_num
            try:
                days.append(date.fromisoformat(row["date"] or ""))
                values.append(_decimal(row["cost"] or "", "cost"))
            except ValueError as exc:
                raise _CliError(f"{path}, Zeile {line}: {exc}") from None
    return days, values


def _decimal(text: str, what: str) -> Decimal:
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        raise ValueError(f"{what}: {text!r} ist keine Zahl") from None
    if not value.is_finite():
        raise ValueError(f"{what}: {text!r} ist nicht endlich")
    return value


def _decimal_arg(text: str) -> Decimal:
    """argparse-Typ: Fehler führen zu Exit-Code 2 mit Meldung."""
    try:
        return _decimal(text, "Wert")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _quality_file(path: str) -> tuple[dict[str, float], dict[tuple[str, str], float]]:
    """Liest {"min_quality": {aufgabe: wert}, "quality": {aufgabe: {modell: wert}}}."""
    raw = _read_json(path)
    if not isinstance(raw, dict):
        raise _CliError(f"{path}: JSON-Objekt mit min_quality und quality erwartet")
    min_raw, q_raw = raw.get("min_quality", {}), raw.get("quality", {})
    if not isinstance(min_raw, dict) or not isinstance(q_raw, dict):
        raise _CliError(f"{path}: min_quality und quality müssen Objekte sein")

    def score(value: object, where: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise _CliError(f"{path}: {where} muss eine Zahl zwischen 0 und 1 sein, ist {value!r}")
        return float(value)

    min_quality = {str(k): score(v, f"min_quality.{k}") for k, v in min_raw.items()}
    quality: dict[tuple[str, str], float] = {}
    for task, models in q_raw.items():
        if not isinstance(models, dict):
            raise _CliError(f"{path}: quality.{task} muss ein Objekt sein")
        for model, value in models.items():
            quality[(str(task), str(model))] = score(value, f"quality.{task}.{model}")
    return min_quality, quality


def cmd_anomalies(args: argparse.Namespace) -> int:
    days, values = _read_series(args.file)
    params: dict[str, Any] = {"direction": Direction(args.direction)}
    if args.method == "step":
        params.update(relative=args.relative, absolute=args.abs_floor)
    else:
        params.update(threshold=args.threshold, abs_floor=args.abs_floor)
    found = detect(values, args.method, days=days, **params)
    for a in found:
        print(
            f"{a.day} {a.severity.name:<6} Wert {a.value:.2f} "
            f"(erwartet {a.expected:.2f}): {a.reason}"
        )
    print(f"{len(found)} Auffälligkeit(en) mit Methode {args.method!r}.")
    return 1 if found else 0


def cmd_forecast(args: argparse.Namespace) -> int:
    days, values = _read_series(args.file)
    fc = forecast_period(
        list(zip(days, values, strict=True)),
        date.fromisoformat(args.start),
        date.fromisoformat(args.end),
        method=args.method,
    )
    print(f"Methode: {fc.method}; beobachtet bis {fc.observed_through}")
    print(f"Bisher: {round_money(fc.actual_to_date)}")
    print(f"Prognose Periode: {round_money(fc.projected_total)}")
    for a in fc.assumptions:
        print(f"Annahme: {a}")
    if args.limit is not None:
        status = fc.status(args.limit)
        print(f"Status gegenüber Limit {args.limit}: {status.name}")
        return 1 if status.value >= 1 else 0
    return 0


def _meter_from_log(args: argparse.Namespace) -> CostMeter:
    meter = CostMeter(_catalog(args), reporting_currency=args.currency, fx=_fx(args.fx))
    replay_usage_log(args.log, meter, strict=not args.lenient)
    return meter


def cmd_showback(args: argparse.Namespace) -> int:
    meter = _meter_from_log(args)
    groups = meter.by(args.by)
    if args.output == "csv":
        print(showback_csv(groups, dimension=args.by), end="")
    else:
        print(showback_markdown(groups, dimension=args.by), end="")
    return 0


def cmd_savings(args: argparse.Namespace) -> int:
    meter = _meter_from_log(args)
    quality: dict[tuple[str, str], float] = {}
    min_quality: dict[str, float] = {}
    if args.quality:
        min_quality, quality = _quality_file(args.quality)
    report = analyze_savings(
        meter.records,
        meter.catalog,
        currency=args.currency,
        fx=meter.fx,
        assumptions=SavingsAssumptions(min_quality=min_quality, quality=quality),
    )
    print(report.as_markdown(), end="")
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    results = run_bench()
    if args.json:
        _print_json(
            [
                {"id": r.case_id, "category": r.category, "passed": r.passed, "got": r.got}
                for r in results
            ]
        )
    else:
        print("\n".join(summary_lines(results)))
    return 0 if all(r.passed for r in results) else 1


# -- Parser ------------------------------------------------------------------


def _add_catalog(p: argparse.ArgumentParser) -> None:
    p.add_argument("--catalog", help="eigener Katalog (.toml/.json) statt des mitgelieferten")
    p.add_argument("--override", action="append", help="Override-Katalog; mehrfach möglich")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gradweight-finops", description="LLM-FinOps-Werkzeuge")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("normalize", help="Anbieter-Usage normalisieren (JSON-Datei oder -)")
    p.add_argument("file")
    p.add_argument(
        "--format", help="openai_chat, openai_responses, anthropic, gemini, ollama, mistral, vllm"
    )
    p.add_argument("--lenient", action="store_true", help="Widersprüche als Warnung statt Fehler")
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("cost", help="Kosten einer Usage berechnen")
    p.add_argument("file")
    p.add_argument("--model", required=True)
    p.add_argument("--provider")
    p.add_argument("--format")
    p.add_argument("--date", help="Preisdatum JJJJ-MM-TT (Standard: heute, UTC)")
    p.add_argument("--batch", action="store_true")
    p.add_argument("--lenient", action="store_true")
    _add_catalog(p)
    p.set_defaults(func=cmd_cost)

    p = sub.add_parser("prices", help="Preiskatalog anzeigen oder Alter prüfen")
    p.add_argument("action", choices=["list", "check"])
    p.add_argument("--max-age-days", type=int, default=90)
    p.add_argument("--today", help="Stichtag JJJJ-MM-TT (für reproduzierbare Prüfungen)")
    _add_catalog(p)
    p.set_defaults(func=cmd_prices)

    p = sub.add_parser("focus", help="FOCUS-1.2-Datei prüfen oder zusammenfassen")
    p.add_argument("action", choices=["validate", "summary"])
    p.add_argument("file", help=".csv oder .parquet")
    p.add_argument("--cost-basis", choices=["EffectiveCost", "BilledCost"], default="EffectiveCost")
    p.add_argument(
        "--by", nargs="+", default=["ServiceName"], help="Spalten, x_-Spalten oder tag:<schlüssel>"
    )
    p.add_argument(
        "--ai-only", action="store_true", help="nur ServiceCategory «AI and Machine Learning»"
    )
    p.add_argument("--currency", help="Berichtswährung (braucht --fx bei Fremdwährungen)")
    p.add_argument("--fx", help="Wechselkurse als JSON")
    p.set_defaults(func=cmd_focus)

    p = sub.add_parser("anomalies", help="Auffälligkeiten in Tageskosten (CSV date,cost)")
    p.add_argument("file")
    p.add_argument("--method", choices=["mad", "weekday", "ewma", "step"], default="mad")
    p.add_argument("--direction", choices=["up", "down", "both"], default="up")
    p.add_argument("--threshold", type=float, default=3.5)
    p.add_argument("--relative", type=float, default=0.5, help="nur für step")
    p.add_argument("--abs-floor", type=float, default=0.0, help="Mindestskala bzw. Mindestsprung")
    p.set_defaults(func=cmd_anomalies)

    p = sub.add_parser("forecast", help="Periodenkosten hochrechnen (CSV date,cost)")
    p.add_argument("file")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--method", choices=["run_rate", "linear", "weekday"], default="run_rate")
    p.add_argument("--limit", type=_decimal_arg, help="Budget zum Vergleich")
    p.set_defaults(func=cmd_forecast)

    for name, func, helptext in (
        ("showback", cmd_showback, "Kosten aus einem Usage-Protokoll (JSONL) zuordnen"),
        ("savings", cmd_savings, "Datenbasierte Sparanalyse aus einem Usage-Protokoll"),
    ):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("log")
        p.add_argument("--currency", default="CHF")
        p.add_argument("--fx", help="Wechselkurse als JSON")
        p.add_argument("--lenient", action="store_true")
        _add_catalog(p)
        if name == "showback":
            p.add_argument(
                "--by", default="model", help="model, provider, task_class oder tag:<schlüssel>"
            )
            p.add_argument("--output", choices=["markdown", "csv"], default="markdown")
        else:
            p.add_argument("--quality", help="JSON mit min_quality und quality je Aufgabe/Modell")
        p.set_defaults(func=func)

    p = sub.add_parser("bench", help="FinOps-Bench ausführen")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_bench)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result: int = args.func(args)
    except BrokenPipeError:
        # Ausgabe wurde vorzeitig geschlossen (z. B. «| head»): still beenden.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 1
    except (
        _CliError,
        UsageShapeError,
        UnknownModelError,
        MissingRateError,
        FxError,
        UsageLogError,
        OSError,
        ValueError,
        ArithmeticError,
    ) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 2
    return result
