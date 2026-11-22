"""Datenbasierte Sparanalyse aus gemessenen Aufrufen (KMU-Analyse).

Es gibt keine pauschalen Prozentsätze. Jede Schätzung wird aus den
gebuchten Aufrufen (`CallRecord`) und den Katalogpreisen nachgerechnet;
jede Annahme steht im Bericht.

Drei Hebel:

Prompt-Caching
    Aufrufe mit gleichem Präfix (``prefix_hash``) desselben Modells, die
    innerhalb der angenommenen Cache-Lebensdauer auf einen Vorgänger
    folgen und mindestens ``min_cacheable_tokens`` Präfix-Token haben,
    gelten als cachebar. Bewertet wird die Differenz zwischen Input- und
    Cache-Lesepreis für die noch nicht gecachten Präfix-Token, abzüglich
    eines allfälligen Cache-Schreibaufschlags beim ersten Aufruf.
Modellwechsel je Aufgabenklasse
    Nur mit eigenen Qualitätsmessungen (``quality[(aufgabe, modell)]``)
    und Mindestqualität je Aufgabe. Ein günstigeres Modell, das die
    Mindestqualität erreicht, wird mit derselben Usage neu bepreist.
Batch-Verarbeitung
    Aufrufe, die als nicht interaktiv markiert sind (``interactive=False``)
    und für die der Katalog einen Batch-Preis führt, werden zum
    Batch-Preis neu bepreist.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from .fx import FxError, FxRates
from .meter import CallRecord
from .money import Money, check_currency, round_money
from .pricing import MissingRateError, ModelPrice, PriceCatalog, Rates, UnknownModelError
from .report import md_cell
from .usage import Usage

__all__ = ["Finding", "SavingsAssumptions", "SavingsReport", "analyze_savings"]


@dataclass(frozen=True)
class SavingsAssumptions:
    """Annahmen der Analyse; alle erscheinen im Bericht."""

    cache_ttl: timedelta = timedelta(minutes=5)
    min_cacheable_tokens: int = 1024
    min_quality: Mapping[str, float] = field(default_factory=dict)
    quality: Mapping[tuple[str, str], float] = field(default_factory=dict)
    candidate_models: Sequence[str] | None = None

    def describe(self) -> list[str]:
        lines = [
            f"Cache-Lebensdauer für die Cachebarkeit: {self.cache_ttl}",
            f"Mindestlänge cachebarer Präfixe: {self.min_cacheable_tokens} Token",
            "Neu bepreiste Aufrufe behalten ihre Token-Mengen (Tokenizer unterschiedlicher "
            "Modelle zählen in Wirklichkeit verschieden)",
            "Batch: Ergebnisse dürfen mit Verzögerung eintreffen (Angabe interactive=False "
            "stammt vom Aufrufer, nicht aus Messung)",
        ]
        if self.min_quality:
            req = ", ".join(f"{k} >= {v:.2f}" for k, v in sorted(self.min_quality.items()))
            lines.append(f"Mindestqualität je Aufgabe: {req}")
        else:
            lines.append("Keine Mindestqualitäten angegeben: Modellwechsel wird nicht bewertet")
        return lines


@dataclass(frozen=True)
class Finding:
    lever: str
    title: str
    calls: int
    current: Money
    estimated: Money
    detail: str

    @property
    def savings(self) -> Money:
        return self.current - self.estimated


@dataclass(frozen=True)
class SavingsReport:
    currency: str
    total_cost: Money
    calls: int
    findings: tuple[Finding, ...]
    notes: tuple[str, ...]
    assumptions: tuple[str, ...]
    cacheable_share: Decimal | None

    def as_markdown(self) -> str:
        out = [
            "# Sparanalyse (datenbasiert)",
            "",
            f"Basis: {self.calls} gemessene Aufrufe, Kosten {self.total_cost.rounded()}.",
        ]
        if self.cacheable_share is not None:
            out.append(
                f"Cachebarer Anteil der Eingabe-Token: {(self.cacheable_share * 100):.1f} %."
            )
        out += [
            "",
            "| Hebel | Befund | Aufrufe | heute | geschätzt | Differenz |",
            "|---|---|---:|---:|---:|---:|",
        ]
        for f in self.findings:
            # Differenz aus den gerundeten Spalten, damit die Zeile nachrechenbar ist.
            now, then = round_money(f.current.amount), round_money(f.estimated.amount)
            out.append(
                f"| {f.lever} | {md_cell(f.title)} | {f.calls} | {now} | {then} | {now - then} |"
            )
        if not self.findings:
            out.append("| – | keine bewertbaren Befunde | 0 | – | – | – |")
        out += ["", *[f"- {md_cell(f.title)}: {md_cell(f.detail)}" for f in self.findings]]
        out += [
            "",
            "Schätzungen, keine Zusagen. Jede Differenz gilt für ihren Hebel allein; "
            "betreffen mehrere Hebel dieselben Aufrufe, sind die Beträge nicht addierbar.",
            "",
        ]
        if self.notes:
            out += ["## Hinweise", "", *[f"- {n}" for n in self.notes], ""]
        out += ["## Annahmen", "", *[f"- {a}" for a in self.assumptions]]
        return "\n".join(out) + "\n"


_PRICING_ERRORS = (MissingRateError, UnknownModelError, FxError)


class _Pricer:
    def __init__(self, catalog: PriceCatalog, currency: str, fx: FxRates | None) -> None:
        self.catalog = catalog
        self.currency = currency
        self.fx = fx

    def to_currency(self, amount: Money) -> Money:
        if amount.currency == self.currency:
            return amount
        if self.fx is None:
            raise MissingRateError(f"Umrechnung {amount.currency}->{self.currency} braucht FxRates")
        return self.fx.convert(amount, self.currency)

    def price(self, rec: CallRecord, model: str | None = None) -> ModelPrice:
        return self.catalog.lookup(
            model or rec.model, on=rec.timestamp.date(), provider=None if model else rec.provider
        )

    def cost(self, price: ModelPrice, usage: Usage, *, batch: bool = False) -> Money:
        return self.to_currency(price.cost(usage, batch=batch).total)


_TTL_UNITS = {"m": "minutes", "h": "hours", "d": "days"}


def _parse_ttl(label: str) -> timedelta | None:
    """'30m' -> 30 Minuten, '1h' -> 1 Stunde; unbekannte Form -> None."""
    unit = _TTL_UNITS.get(label[-1:]) if label else None
    if unit is None or not label[:-1].isdigit():
        return None
    return timedelta(**{unit: int(label[:-1])})


def _write_rate_key(rates: Rates, ttl: timedelta) -> str | None:
    """Kürzeste im Katalog geführte Cache-Lebensdauer, die mindestens `ttl` hält."""
    known = [(d, k) for k in rates.cache_write if (d := _parse_ttl(k)) is not None]
    fitting = sorted((d, k) for d, k in known if d >= ttl)
    return fitting[0][1] if fitting else None


def _write_premium(
    price: ModelPrice, rates: Rates, prefix: int, pricer: _Pricer, ttl: timedelta
) -> tuple[Money, str] | None:
    """Mehrkosten, wenn das Präfix in den Cache geschrieben statt normal gelesen wird.

    Verwendet den Schreibpreis der kürzesten Lebensdauer, die die angenommene
    Cache-Lebensdauer abdeckt (z. B. 5 Minuten angenommen, Katalog 30m/12h: 30m).
    """
    key = _write_rate_key(rates, ttl)
    if key is None:
        return None
    delta = (rates.cache_write[key] - rates.input) * prefix / Decimal(1_000_000)
    return pricer.to_currency(Money(delta, price.currency)), key


def _with_cache(usage: Usage, missed: int) -> Usage:
    return Usage(
        format=usage.format,
        input_uncached=usage.input_uncached - missed,
        cache_read=usage.cache_read + missed,
        cache_write=usage.cache_write,
        cache_write_by_ttl=usage.cache_write_by_ttl,
        output=usage.output,
        reasoning=usage.reasoning,
        request_units=usage.request_units,
    )


def _cache_findings(
    records: Sequence[CallRecord], pricer: _Pricer, a: SavingsAssumptions, notes: list[str]
) -> tuple[list[Finding], Decimal | None]:
    groups: dict[tuple[str, str], list[CallRecord]] = {}
    skipped: list[str] = []
    total_input = sum(r.usage.total_input for r in records)
    eligible_tokens = 0
    for r in records:
        if r.prefix_hash and r.prefix_tokens:
            groups.setdefault((r.model, r.prefix_hash), []).append(r)
    without_prefix = sum(1 for r in records if not (r.prefix_hash and r.prefix_tokens))
    if without_prefix:
        notes.append(
            f"{without_prefix} Aufrufe ohne prefix_hash/prefix_tokens: Caching dort nicht bewertbar"
        )
    findings = []
    for (model, _), group in sorted(groups.items()):
        group.sort(key=lambda r: r.timestamp)
        zero = Money.zero(pricer.currency)
        current, estimated, premium = zero, zero, zero
        affected = bursts = 0
        write_keys: set[str] = set()
        prev: CallRecord | None = None
        for rec in group:
            prefix = rec.prefix_tokens or 0
            continuing = prev is not None and rec.timestamp - prev.timestamp <= a.cache_ttl
            prev = rec
            if prefix < a.min_cacheable_tokens:
                continue
            try:
                price = pricer.price(rec)
                rates, _ = price.rates_for(rec.usage.total_input, batch=rec.batch)
            except _PRICING_ERRORS as exc:
                skipped.append(
                    f"{model}: Aufruf {rec.timestamp.isoformat()} nicht bewertbar ({exc})"
                )
                continue
            if rates.cache_read is None:
                notes.append(f"{model}: kein Cache-Lesepreis im Katalog, Caching nicht bewertet")
                affected = 0
                break
            if not continuing:
                # Beginn einer Folge: das Präfix würde (erneut) in den Cache geschrieben.
                bursts += 1
                extra = _write_premium(price, rates, prefix, pricer, a.cache_ttl)
                if extra is None:
                    notes.append(
                        f"{model}: kein passender Cache-Schreibpreis im Katalog, "
                        "ohne Aufschlag bewertet"
                    )
                else:
                    premium = premium + extra[0]
                    write_keys.add(extra[1])
                continue
            eligible_tokens += prefix
            missed = min(prefix - rec.usage.cache_read, rec.usage.input_uncached)
            if missed <= 0:
                continue
            try:
                now = pricer.cost(price, rec.usage, batch=rec.batch)
                then = pricer.cost(price, _with_cache(rec.usage, missed), batch=rec.batch)
            except _PRICING_ERRORS as exc:
                skipped.append(
                    f"{model}: Aufruf {rec.timestamp.isoformat()} nicht bewertbar ({exc})"
                )
                continue
            current, estimated = current + now, estimated + then
            affected += 1
        if affected:
            findings.append(
                Finding(
                    lever="Caching",
                    title=f"{model}: wiederholtes Präfix ({len(group)} Aufrufe)",
                    calls=affected,
                    current=current,
                    estimated=estimated + premium,
                    detail=(
                        f"{bursts} Cache-Schreibvorgänge (nach Pausen > {a.cache_ttl}), "
                        f"Aufschlag {premium.rounded()} eingerechnet"
                        + (f" (Schreibpreis {', '.join(sorted(write_keys))})" if write_keys else "")
                    ),
                )
            )
    if skipped:
        notes.append(f"Caching: {len(skipped)} Aufrufe nicht bewertbar, z. B. {skipped[0]}")
    share = Decimal(eligible_tokens) / Decimal(total_input) if total_input else None
    return findings, share


def _downgrade_findings(
    records: Sequence[CallRecord], pricer: _Pricer, a: SavingsAssumptions, notes: list[str]
) -> list[Finding]:
    if not a.min_quality:
        return []
    candidates = (
        list(a.candidate_models) if a.candidate_models else sorted({m for _, m in a.quality})
    )
    by_task: dict[str, list[CallRecord]] = {}
    for r in records:
        if r.task_class:
            by_task.setdefault(r.task_class, []).append(r)
    findings = []
    for task, recs in sorted(by_task.items()):
        threshold = a.min_quality.get(task)
        if threshold is None:
            notes.append(f"Aufgabe {task!r}: keine Mindestqualität, Modellwechsel nicht bewertet")
            continue
        good = [m for m in candidates if a.quality.get((task, m), -1.0) >= threshold]
        if not good:
            notes.append(
                f"Aufgabe {task!r}: kein Modell mit gemessener Qualität >= {threshold:.2f}"
            )
            continue
        per_model: dict[tuple[str, str], tuple[int, Money, Money]] = {}
        for r in recs:
            current = pricer.to_currency(r.reporting)
            best: tuple[Money, str] | None = None
            for alt in good:
                if alt == r.model:
                    continue
                try:
                    alt_cost = pricer.cost(pricer.price(r, alt), r.usage, batch=r.batch)
                except _PRICING_ERRORS:
                    continue
                if alt_cost.amount < current.amount and (
                    best is None or alt_cost.amount < best[0].amount
                ):
                    best = (alt_cost, alt)
            if best is None:
                continue
            key = (r.model, best[1])
            n, cur, est = per_model.get(
                key, (0, Money.zero(pricer.currency), Money.zero(pricer.currency))
            )
            per_model[key] = (n + 1, cur + current, est + best[0])
        for (src, dst), (n, cur, est) in sorted(per_model.items()):
            q = a.quality.get((task, dst))
            findings.append(
                Finding(
                    lever="Modellwechsel",
                    title=f"{task}: {src} -> {dst}",
                    calls=n,
                    current=cur,
                    estimated=est,
                    detail=f"gemessene Qualität {dst}: {q:.2f} >= {threshold:.2f}",
                )
            )
    return findings


def _batch_findings(
    records: Sequence[CallRecord], pricer: _Pricer, notes: list[str]
) -> list[Finding]:
    per_model: dict[str, tuple[int, Money, Money]] = {}
    missing: set[str] = set()
    skipped: dict[str, tuple[int, str]] = {}
    for r in records:
        if r.interactive is not False or r.batch:
            continue
        try:
            price = pricer.price(r)
            if price.batch is None:
                missing.add(r.model)
                continue
            batch_cost = pricer.cost(price, r.usage, batch=True)
        except _PRICING_ERRORS as exc:
            count, reason = skipped.get(r.model, (0, str(exc)))
            skipped[r.model] = (count + 1, reason)
            continue
        n, cur, est = per_model.get(
            r.model, (0, Money.zero(pricer.currency), Money.zero(pricer.currency))
        )
        per_model[r.model] = (n + 1, cur + pricer.to_currency(r.reporting), est + batch_cost)
    notes.extend(
        f"{model}: {count} nicht-interaktive Aufrufe nicht bewertbar ({reason})"
        for model, (count, reason) in sorted(skipped.items())
    )
    notes.extend(
        f"{model}: nicht-interaktive Aufrufe, aber kein Batch-Preis im Katalog"
        for model in sorted(missing)
    )
    return [
        Finding(
            "Batch",
            f"{model}: nicht-interaktive Aufrufe",
            n,
            cur,
            est,
            "Neu bepreist zum Batch-Preis",
        )
        for model, (n, cur, est) in sorted(per_model.items())
    ]


def analyze_savings(
    records: Iterable[CallRecord],
    catalog: PriceCatalog,
    *,
    currency: str = "CHF",
    fx: FxRates | None = None,
    assumptions: SavingsAssumptions | None = None,
) -> SavingsReport:
    """Bewertet Caching, Modellwechsel und Batch anhand gemessener Aufrufe."""
    check_currency(currency)
    a = assumptions or SavingsAssumptions()
    recs = list(records)
    pricer = _Pricer(catalog, currency, fx)
    total = Money.total((pricer.to_currency(r.reporting) for r in recs), currency)
    notes: list[str] = []
    cache, share = _cache_findings(recs, pricer, a, notes)
    findings = [
        *cache,
        *_downgrade_findings(recs, pricer, a, notes),
        *_batch_findings(recs, pricer, notes),
    ]
    findings = [f for f in findings if f.savings.amount > 0]
    findings.sort(key=lambda f: (-f.savings.amount, f.lever, f.title))
    return SavingsReport(
        currency=currency,
        total_cost=total,
        calls=len(recs),
        findings=tuple(findings),
        notes=tuple(dict.fromkeys(notes)),
        assumptions=tuple(a.describe()),
        cacheable_share=share,
    )
