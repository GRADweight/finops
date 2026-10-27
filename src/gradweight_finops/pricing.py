"""Preiskatalog als Daten und Kostenrechnung mit `Decimal`.

Ein Katalogeintrag (`ModelPrice`) beschreibt die Listenpreise **eines**
Modells in **einer** Gültigkeitsperiode, jeweils pro 1'000'000 Token, mit
Quelle (URL) und Abrufdatum («Stand»). Listenpreise ändern sich laufend;
`PriceCatalog.stale_entries` meldet Einträge, deren Stand älter als N Tage
ist.

Abrechnungsregeln in `ModelPrice.cost`:

* ``input_uncached`` zum Input-Preis, ``cache_read`` zum Cache-Lesepreis,
  ``cache_write`` zum Cache-Schreibpreis der jeweiligen Lebensdauer (TTL).
* ``reasoning`` zum Reasoning-Preis, falls hinterlegt, sonst zum
  Output-Preis (so rechnen OpenAI, Anthropic und Google ab).
* Stufen nach Prompt-Länge (`PromptTier`): Übersteigt die gesamte Eingabe
  eines Aufrufs (ungecacht + Cache lesen + Cache schreiben) die Schwelle,
  gelten für **alle** Buckets dieses Aufrufs die Preise der Stufe.
* Fehlt für einen Bucket mit Token > 0 der Preis, ist das ein Fehler
  (`MissingRateError`), nie ein stiller Nullbetrag.
* Tarif, Modus und Ort aus der Usage: ``service_tier`` ``standard``,
  ``default`` oder ``unspecified`` gilt als Standard, ``batch`` als Batch;
  ``speed="fast"`` braucht `fast`-Preise, ``inference_geo`` ausser ``global``
  einen Multiplikator in `geo_multipliers` (auf alle Token-Buckets). Jeder
  andere Wert (z. B. ``flex``, ``priority``, ``scale``) ist ein Fehler, weil
  sein Preis nicht im Katalog steht.
* Beträge bleiben ungerundet; gerundet wird erst im Bericht.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Context, Decimal, localcontext
from importlib import resources
from itertools import pairwise
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .money import Money, check_currency, to_decimal
from .usage import Usage

if sys.version_info >= (3, 11):  # pragma: no cover - versionsabhängig
    import tomllib
else:  # pragma: no cover - versionsabhängig
    import tomli as tomllib

__all__ = [
    "CostBreakdown",
    "CostLine",
    "MissingRateError",
    "ModelPrice",
    "PriceCatalog",
    "PromptTier",
    "Rates",
    "UnknownModelError",
]

_CTX = Context(prec=34)
_MILLION = Decimal(1_000_000)
#: Tarifbezeichnungen, die den Standardpreis bedeuten (OpenAI «default»,
#: Anthropic und Mistral «standard», Gemini «unspecified» = Standard laut SDK).
STANDARD_TIERS = frozenset({"standard", "default", "unspecified"})


class MissingRateError(ValueError):
    """Für einen verbrauchten Bucket ist kein Preis hinterlegt."""


class UnknownModelError(KeyError):
    """Modell (oder Gültigkeitsperiode) nicht im Katalog."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else "UnknownModelError"


def _rate(value: object, field_name: str) -> Decimal:
    rate = to_decimal(value, field=field_name)
    if rate < 0:
        raise ValueError(f"{field_name} darf nicht negativ sein ({rate})")
    return rate


def _rate_map(raw: Mapping[str, Any] | None, field_name: str) -> Mapping[str, Decimal]:
    if raw is None:
        return MappingProxyType({})
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} muss eine Tabelle sein")
    return MappingProxyType({str(k): _rate(v, f"{field_name}.{k}") for k, v in raw.items()})


@dataclass(frozen=True)
class Rates:
    """Preise pro 1'000'000 Token (bzw. pro Einheit bei `per_request`).

    `cache_write` bildet TTL-Bezeichnungen (z. B. ``"30m"``, ``"5m"``) auf
    Preise ab; `reasoning` = `None` heisst: Reasoning wird als Output
    abgerechnet.
    """

    input: Decimal
    output: Decimal
    cache_read: Decimal | None = None
    cache_write: Mapping[str, Decimal] = field(default_factory=dict)
    reasoning: Decimal | None = None
    per_request: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "input", _rate(self.input, "input"))
        object.__setattr__(self, "output", _rate(self.output, "output"))
        if self.cache_read is not None:
            object.__setattr__(self, "cache_read", _rate(self.cache_read, "cache_read"))
        if self.reasoning is not None:
            object.__setattr__(self, "reasoning", _rate(self.reasoning, "reasoning"))
        object.__setattr__(self, "cache_write", _rate_map(self.cache_write, "cache_write"))
        object.__setattr__(self, "per_request", _rate_map(self.per_request, "per_request"))

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any], where: str) -> Rates:
        unknown = set(raw) - {
            "input",
            "output",
            "cache_read",
            "cache_write",
            "reasoning",
            "per_request",
        }
        if unknown:
            raise ValueError(f"{where}: unbekannte Felder {sorted(unknown)}")
        for required in ("input", "output"):
            if required not in raw:
                raise ValueError(f"{where}: Pflichtfeld {required!r} fehlt")
        return cls(
            input=_rate(raw["input"], f"{where}.input"),
            output=_rate(raw["output"], f"{where}.output"),
            cache_read=None
            if raw.get("cache_read") is None
            else _rate(raw["cache_read"], f"{where}.cache_read"),
            cache_write=_rate_map(raw.get("cache_write"), f"{where}.cache_write"),
            reasoning=None
            if raw.get("reasoning") is None
            else _rate(raw["reasoning"], f"{where}.reasoning"),
            per_request=_rate_map(raw.get("per_request"), f"{where}.per_request"),
        )


@dataclass(frozen=True)
class CostLine:
    """Eine Zeile der Kostenrechnung: Menge x Preis."""

    bucket: str
    quantity: int
    rate: Decimal
    per: int
    amount: Decimal


@dataclass(frozen=True)
class CostBreakdown:
    """Kosten eines Aufrufs in der Preiswährung, ungerundet, mit Herkunft."""

    provider: str
    model: str
    currency: str
    tier: str
    lines: tuple[CostLine, ...]
    source: str
    retrieved: date

    @property
    def total(self) -> Money:
        with localcontext(_CTX):
            return Money(sum((line.amount for line in self.lines), Decimal(0)), self.currency)

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "tier": self.tier,
            "currency": self.currency,
            "total": str(self.total.amount),
            "lines": [
                {
                    "bucket": ln.bucket,
                    "quantity": ln.quantity,
                    "rate": str(ln.rate),
                    "per": ln.per,
                    "amount": str(ln.amount),
                }
                for ln in self.lines
            ],
            "price_source": self.source,
            "price_retrieved": self.retrieved.isoformat(),
        }


@dataclass(frozen=True)
class PromptTier:
    """Preise für Aufrufe, deren gesamte Eingabe `above` Token übersteigt (strikt grösser)."""

    above: int
    standard: Rates
    batch: Rates | None = None

    def __post_init__(self) -> None:
        if isinstance(self.above, bool) or not isinstance(self.above, int) or self.above <= 0:
            raise ValueError(f"Stufe: above muss eine positive ganze Zahl sein ({self.above!r})")

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any], where: str) -> PromptTier:
        unknown = set(raw) - {"above", "standard", "batch"}
        if unknown:
            raise ValueError(f"{where}: unbekannte Felder {sorted(unknown)}")
        if "above" not in raw or "standard" not in raw:
            raise ValueError(f"{where}: Stufe braucht 'above' und 'standard'")
        return cls(
            above=raw["above"],
            standard=Rates.from_mapping(raw["standard"], f"{where}.standard"),
            batch=Rates.from_mapping(raw["batch"], f"{where}.batch") if raw.get("batch") else None,
        )


def _parse_date(value: object, where: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{where}: {value!r} ist kein ISO-Datum") from None
    raise ValueError(f"{where}: Datum erwartet, erhalten {type(value).__name__}")


@dataclass(frozen=True)
class ModelPrice:
    """Listenpreise eines Modells in einer Gültigkeitsperiode.

    `valid_from` und `valid_until` sind inklusiv; `None` heisst offen.
    `retrieved` ist das Datum, an dem `source` geprüft wurde («Stand»).
    """

    provider: str
    model: str
    currency: str
    standard: Rates
    source: str
    retrieved: date
    batch: Rates | None = None
    default_cache_ttl: str | None = None
    valid_from: date | None = None
    valid_until: date | None = None
    aliases: tuple[str, ...] = ()
    local: bool = False
    notes: str = ""
    tiers: tuple[PromptTier, ...] = ()
    fast: Rates | None = None
    geo_multipliers: Mapping[str, Decimal] = field(default_factory=dict)

    def __post_init__(self) -> None:
        check_currency(self.currency)
        object.__setattr__(
            self, "geo_multipliers", _rate_map(self.geo_multipliers, f"{self.model}.geo_multiplier")
        )
        if any(m <= 0 for m in self.geo_multipliers.values()):
            raise ValueError(f"{self.model}: geo_multiplier muss > 0 sein")
        if "global" in self.geo_multipliers:
            raise ValueError(
                f"{self.model}: 'global' ist der Standard und hat keinen Multiplikator"
            )
        thresholds = [t.above for t in self.tiers]
        if thresholds != sorted(set(thresholds)):
            raise ValueError(f"{self.model}: Stufen müssen aufsteigend und eindeutig sein")
        if not self.provider or not self.model:
            raise ValueError("provider und model dürfen nicht leer sein")
        if not self.source.strip():
            raise ValueError(f"{self.model}: Quelle (source) fehlt")
        if self.valid_from and self.valid_until and self.valid_from > self.valid_until:
            raise ValueError(f"{self.model}: valid_from liegt nach valid_until")
        if (
            self.default_cache_ttl is not None
            and self.default_cache_ttl not in self.standard.cache_write
        ):
            raise ValueError(
                f"{self.model}: default_cache_ttl {self.default_cache_ttl!r} "
                "hat keinen cache_write-Preis"
            )

    def valid_on(self, day: date) -> bool:
        if self.valid_from and day < self.valid_from:
            return False
        return not (self.valid_until and day > self.valid_until)

    def names(self) -> tuple[str, ...]:
        return (self.model, *self.aliases)

    def rates_for(self, prompt_tokens: int, *, batch: bool = False) -> tuple[Rates, str]:
        """Preise und Tarifbezeichnung für einen Aufruf mit `prompt_tokens` Eingabe-Token."""
        standard, batch_rates, label = self.standard, self.batch, ""
        for tier in self.tiers:
            if prompt_tokens > tier.above:
                standard, batch_rates = tier.standard, tier.batch
                label = f", Prompt > {tier.above} Token"
        if not batch:
            return standard, "standard" + label
        if batch_rates is None:
            raise MissingRateError(f"{self.model}: kein Batch-Preis im Katalog{label}")
        return batch_rates, "batch" + label

    def _modifiers(self, usage: Usage, batch: bool) -> tuple[bool, bool, Decimal, str]:
        """Prüft Tarif, Modus und Ort; liefert (Batch, Fast, Multiplikator, Bezeichnung)."""
        name = f"{self.provider}/{self.model}"
        tier = usage.service_tier
        if tier is not None and tier not in STANDARD_TIERS and tier != "batch":
            raise MissingRateError(
                f"{name}: service_tier={tier!r} hat keinen Preis im Katalog "
                "(nur Standard und Batch sind erfasst)"
            )
        if batch and tier in STANDARD_TIERS:
            raise ValueError(f"{name}: batch=True, die Usage meldet aber service_tier={tier!r}")
        use_batch = batch or tier == "batch"
        speed = usage.speed
        if speed not in (None, "standard", "fast"):
            raise MissingRateError(f"{name}: speed={speed!r} hat keinen Preis im Katalog")
        fast = speed == "fast"
        if fast and use_batch:
            raise ValueError(f"{name}: Fast Mode ist mit Batch nicht verfügbar")
        geo = usage.inference_geo
        factor = Decimal(1)
        label = ""
        if geo not in (None, "global"):
            if geo not in self.geo_multipliers:
                raise MissingRateError(f"{name}: inference_geo={geo!r} hat keinen Multiplikator")
            factor = self.geo_multipliers[geo]
            label = f", inference_geo={geo} x{factor}"
        return use_batch, fast, factor, label

    def cost(self, usage: Usage, *, batch: bool = False) -> CostBreakdown:
        """Kosten für `usage` in `currency` (ungerundet)."""
        use_batch, fast, factor, geo_label = self._modifiers(usage, batch)
        rates, tier = self.rates_for(usage.total_input, batch=use_batch)
        if fast:
            if self.fast is None:
                raise MissingRateError(
                    f"{self.provider}/{self.model}: kein Fast-Mode-Preis im Katalog"
                )
            rates, tier = self.fast, "fast"
        tier += geo_label
        lines: list[CostLine] = []

        def add(bucket: str, qty: int, rate: Decimal | None, per: int = 1_000_000) -> None:
            if qty == 0:
                return
            if rate is None:
                raise MissingRateError(
                    f"{self.provider}/{self.model} ({tier}): kein Preis für {bucket} "
                    f"({qty} verbraucht). Eintrag im Katalog ergänzen."
                )
            with localcontext(_CTX):
                # Der Orts-Multiplikator gilt für Token-Preise, nicht für Preise je Anfrage.
                effective = rate * factor if per == 1_000_000 else rate
                lines.append(
                    CostLine(bucket, qty, effective, per, Decimal(qty) * effective / Decimal(per))
                )

        if usage.audio_input or usage.audio_output:
            raise MissingRateError(
                f"{self.model}: Audio-Token ({usage.audio_input}/{usage.audio_output}) haben "
                "eigene Tarife, die dieser Katalog nicht modelliert"
            )
        add("input", usage.input_uncached, rates.input)
        add("cache_read", usage.cache_read, rates.cache_read)
        if usage.cache_write_by_ttl:
            for ttl, qty in sorted(usage.cache_write_by_ttl.items()):
                add(f"cache_write_{ttl}", qty, rates.cache_write.get(ttl))
        elif usage.cache_write:
            default_ttl = self.default_cache_ttl
            if default_ttl is None and len(rates.cache_write) == 1:
                default_ttl = next(iter(rates.cache_write))
            add(
                f"cache_write_{default_ttl or 'unbekannt'}",
                usage.cache_write,
                rates.cache_write.get(default_ttl) if default_ttl else None,
            )
        add("output", usage.output, rates.output)
        add(
            "reasoning",
            usage.reasoning,
            rates.reasoning if rates.reasoning is not None else rates.output,
        )
        for unit, qty in sorted(usage.request_units.items()):
            add(unit, qty, rates.per_request.get(unit), per=1)
        return CostBreakdown(
            provider=self.provider,
            model=self.model,
            currency=self.currency,
            tier=tier,
            lines=tuple(lines),
            source=self.source,
            retrieved=self.retrieved,
        )

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> ModelPrice:
        where = f"Preis {raw.get('provider', '?')}/{raw.get('model', '?')}"
        allowed = {
            "provider", "model", "currency", "standard", "batch", "source", "retrieved",
            "default_cache_ttl", "valid_from", "valid_until", "aliases", "local", "notes", "tier",
            "fast", "geo_multiplier",
        }  # fmt: skip
        unknown = set(raw) - allowed
        if unknown:
            raise ValueError(f"{where}: unbekannte Felder {sorted(unknown)}")
        for required in ("provider", "model", "currency", "standard", "source", "retrieved"):
            if required not in raw:
                raise ValueError(f"{where}: Pflichtfeld {required!r} fehlt")
        retrieved = _parse_date(raw["retrieved"], f"{where}.retrieved")
        if retrieved is None:  # pragma: no cover - oben geprüft
            raise ValueError(f"{where}: retrieved fehlt")
        aliases = raw.get("aliases", ())
        if not isinstance(aliases, (list, tuple)) or not all(isinstance(a, str) for a in aliases):
            raise ValueError(f"{where}: aliases muss eine Liste von Strings sein")
        return cls(
            provider=str(raw["provider"]),
            model=str(raw["model"]),
            currency=str(raw["currency"]),
            standard=Rates.from_mapping(raw["standard"], f"{where}.standard"),
            batch=Rates.from_mapping(raw["batch"], f"{where}.batch") if raw.get("batch") else None,
            source=str(raw["source"]),
            retrieved=retrieved,
            default_cache_ttl=raw.get("default_cache_ttl"),
            valid_from=_parse_date(raw.get("valid_from"), f"{where}.valid_from"),
            valid_until=_parse_date(raw.get("valid_until"), f"{where}.valid_until"),
            aliases=tuple(aliases),
            local=bool(raw.get("local", False)),
            notes=str(raw.get("notes", "")),
            tiers=tuple(
                PromptTier.from_mapping(tier, f"{where}.tier[{i}]")
                for i, tier in enumerate(raw.get("tier", ()))
            ),
            fast=Rates.from_mapping(raw["fast"], f"{where}.fast") if raw.get("fast") else None,
            geo_multipliers=_rate_map(raw.get("geo_multiplier"), f"{where}.geo_multiplier"),
        )


class PriceCatalog:
    """Sammlung von `ModelPrice`-Einträgen mit Gültigkeitsperioden.

    Pro (Anbieter, Modellname) dürfen sich Perioden nicht überschneiden.
    """

    def __init__(self, entries: Iterable[ModelPrice] = ()) -> None:
        self._entries: tuple[ModelPrice, ...] = tuple(entries)
        self._check_overlaps()

    def _check_overlaps(self) -> None:
        seen: dict[tuple[str, str], list[ModelPrice]] = {}
        for entry in self._entries:
            for name in entry.names():
                seen.setdefault((entry.provider, name), []).append(entry)
        for (provider, name), group in seen.items():
            ordered = sorted(group, key=lambda e: e.valid_from or date.min)
            for a, b in pairwise(ordered):
                a_end = a.valid_until or date.max
                b_start = b.valid_from or date.min
                if b_start <= a_end:
                    raise ValueError(
                        f"Überlappende Preisperioden für {provider}/{name}: "
                        f"{a.valid_from}..{a.valid_until} und {b.valid_from}..{b.valid_until}"
                    )

    @property
    def entries(self) -> tuple[ModelPrice, ...]:
        return self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def models(self) -> list[tuple[str, str]]:
        return sorted({(e.provider, e.model) for e in self._entries})

    def lookup(self, model: str, *, on: date, provider: str | None = None) -> ModelPrice:
        """Findet den am Tag `on` gültigen Eintrag für `model` (oder Alias)."""
        candidates = [
            e
            for e in self._entries
            if model in e.names() and (provider is None or e.provider == provider)
        ]
        if not candidates:
            known = ", ".join(f"{p}/{m}" for p, m in self.models())
            raise UnknownModelError(f"Kein Preis für Modell {model!r}. Im Katalog: {known}")
        providers = {e.provider for e in candidates}
        if len(providers) > 1:
            raise UnknownModelError(
                f"Modell {model!r} bei mehreren Anbietern ({sorted(providers)}); provider angeben"
            )
        valid = [e for e in candidates if e.valid_on(on)]
        if not valid:
            periods = ", ".join(f"{e.valid_from}..{e.valid_until}" for e in candidates)
            raise UnknownModelError(
                f"Kein am {on} gültiger Preis für {model!r} (Perioden: {periods})"
            )
        return valid[0]

    def with_overrides(self, overrides: PriceCatalog | Iterable[ModelPrice]) -> PriceCatalog:
        """Neuer Katalog: Einträge aus `overrides` ersetzen alle Einträge desselben Modells."""
        extra = tuple(overrides.entries if isinstance(overrides, PriceCatalog) else overrides)
        replaced = {(e.provider, e.model) for e in extra}
        kept = [e for e in self._entries if (e.provider, e.model) not in replaced]
        return PriceCatalog([*kept, *extra])

    def stale_entries(self, today: date, max_age_days: int = 90) -> list[ModelPrice]:
        """Einträge, deren Stand (`retrieved`) älter als `max_age_days` ist."""
        if max_age_days < 0:
            raise ValueError("max_age_days muss >= 0 sein")
        return [e for e in self._entries if (today - e.retrieved).days > max_age_days]

    # -- Laden ---------------------------------------------------------------

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> PriceCatalog:
        prices = data.get("price")
        if not isinstance(prices, list):
            raise ValueError("Katalog braucht eine Liste 'price' ([[price]] in TOML)")
        return cls(ModelPrice.from_mapping(p) for p in prices)

    @classmethod
    def from_file(cls, path: str | Path) -> PriceCatalog:
        """Lädt einen Katalog aus TOML (``.toml``) oder JSON (``.json``)."""
        p = Path(path)
        if p.suffix not in (".toml", ".json"):
            raise ValueError(f"Unbekanntes Katalogformat {p.suffix!r} (erwartet .toml oder .json)")
        text = p.read_text(encoding="utf-8")
        data = tomllib.loads(text) if p.suffix == ".toml" else json.loads(text)
        return cls.from_mapping(data)

    @classmethod
    def default(cls) -> PriceCatalog:
        """Mitgelieferter Katalog (Listenpreise mit Quelle und Stand, siehe README)."""
        text = resources.files("gradweight_finops").joinpath("data/prices.toml").read_text("utf-8")
        return cls.from_mapping(tomllib.loads(text))
