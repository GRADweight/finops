"""Import und Prüfung von FOCUS-1.2-Kostendaten (CSV, optional Parquet).

Geprüft wird gegen die Spaltendefinitionen der offiziellen Spezifikation
(`focus_spec`, generiert aus dem Tag v1.2 des Repositorys
FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec):

* Pflichtspalten vorhanden, keine doppelten Spalten.
* Eigene Spalten tragen das Präfix ``x_`` (Column Handling); sie bleiben erhalten.
* NULL nur in Spalten mit «Allows nulls: True» (leere CSV-Zelle = NULL).
* Erlaubte Werte (z. B. ChargeCategory), ServiceSubcategory passt zur ServiceCategory.
* Zahlen im Numeric Format (keine Tausendertrennzeichen, kein «+», E-Notation),
  Zeitpunkte als ``YYYY-MM-DDTHH:mm:ssZ``, BillingCurrency als ISO-4217-Code.
* Tags ist ein JSON-Objekt mit skalaren Werten (Key-Value Format).
* ChargePeriodStart < ChargePeriodEnd (Ende exklusiv).

Kostenbasis: ``EffectiveCost`` (amortisiert, für Showback und Trends) oder
``BilledCost`` (rechnungsrelevant, für Abgleich mit der Rechnung).
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .focus_spec import COLUMNS, FOCUS_VERSION, MANDATORY, SUBCATEGORY_PARENT
from .fx import FxRates
from .iso4217 import CURRENT_CODES
from .money import CurrencyMismatchError, Money
from .scope import UNALLOCATED

__all__ = [
    "AI_SERVICE_CATEGORY",
    "FocusDataset",
    "FocusRow",
    "FocusSummary",
    "FocusValidationError",
    "Violation",
    "read_focus_csv",
    "read_focus_parquet",
]

AI_SERVICE_CATEGORY = "AI and Machine Learning"
_NUMERIC_RE = re.compile(r"^-?\d+(\.\d+)?(E-?\d+)?$")
_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_COST_COLUMNS = ("BilledCost", "EffectiveCost", "ListCost", "ContractedCost")


class FocusValidationError(ValueError):
    """Die Datei verletzt die FOCUS-Spezifikation (Details in `violations`)."""

    def __init__(self, violations: Sequence[Violation]) -> None:
        self.violations = tuple(violations)
        errors = [v for v in self.violations if v.severity == "error"]
        preview = "; ".join(v.describe() for v in errors[:5])
        more = f" (+{len(errors) - 5} weitere)" if len(errors) > 5 else ""
        super().__init__(f"{len(errors)} FOCUS-Verletzung(en): {preview}{more}")


@dataclass(frozen=True)
class Violation:
    """Eine Abweichung von der Spezifikation. `line` ist die Zeile in der Datei (Kopf = 1)."""

    rule: str
    message: str
    line: int | None = None
    column: str | None = None
    severity: str = "error"

    def describe(self) -> str:
        where = f"Zeile {self.line}" if self.line is not None else "Kopfzeile"
        col = f", {self.column}" if self.column else ""
        return f"[{self.rule}] {where}{col}: {self.message}"


@dataclass(frozen=True)
class FocusRow:
    """Eine gültige Kostenzeile mit typisierten Kernfeldern."""

    line: int
    billed_cost: Decimal
    effective_cost: Decimal
    list_cost: Decimal
    contracted_cost: Decimal
    billing_currency: str
    charge_category: str
    charge_class: str | None
    charge_period_start: datetime
    charge_period_end: datetime
    service_category: str
    service_name: str
    provider_name: str
    tags: Mapping[str, Any]
    extensions: Mapping[str, str | None]
    values: Mapping[str, str | None]

    def cost(self, basis: str) -> Decimal:
        if basis == "EffectiveCost":
            return self.effective_cost
        if basis == "BilledCost":
            return self.billed_cost
        raise ValueError(f"Kostenbasis {basis!r} unbekannt (EffectiveCost oder BilledCost)")

    def dimension(self, name: str) -> str | None:
        if name.startswith("tag:"):
            value = self.tags.get(name[4:])
            return None if value is None else str(value)
        if name.startswith("x_"):
            return self.extensions.get(name)
        if name not in COLUMNS:
            raise ValueError(f"{name!r} ist weder FOCUS-Spalte noch x_-Spalte noch tag:<schlüssel>")
        return self.values.get(name)


@dataclass(frozen=True)
class FocusSummary:
    cost_basis: str
    group_by: tuple[str, ...]
    groups: Mapping[tuple[str, ...], Money]
    total: Money
    rows: int
    fx_note: str | None

    def as_rows(self) -> list[tuple[tuple[str, ...], Money]]:
        return sorted(self.groups.items(), key=lambda kv: (-kv[1].amount, kv[0]))


@dataclass(frozen=True)
class FocusDataset:
    columns: tuple[str, ...]
    rows: tuple[FocusRow, ...]
    violations: tuple[Violation, ...] = field(default=())
    focus_version: str = FOCUS_VERSION

    @property
    def errors(self) -> tuple[Violation, ...]:
        return tuple(v for v in self.violations if v.severity == "error")

    @property
    def is_valid(self) -> bool:
        return not self.errors

    @property
    def extension_columns(self) -> tuple[str, ...]:
        return tuple(c for c in self.columns if c.startswith("x_"))

    def ai_rows(self) -> tuple[FocusRow, ...]:
        """Zeilen mit ServiceCategory «AI and Machine Learning»."""
        return tuple(r for r in self.rows if r.service_category == AI_SERVICE_CATEGORY)

    def summarize(
        self,
        *,
        cost_basis: str = "EffectiveCost",
        group_by: Sequence[str] = ("ServiceName",),
        ai_only: bool = False,
        charge_categories: Iterable[str] | None = None,
        currency: str | None = None,
        fx: FxRates | None = None,
    ) -> FocusSummary:
        """Summiert Kosten je Gruppe in **einer** Währung.

        Ohne `currency` müssen alle Zeilen dieselbe BillingCurrency haben,
        sonst `CurrencyMismatchError`. Mit `currency` wird jede Zeile mit
        `fx` umgerechnet.
        """
        rows: Iterable[FocusRow] = self.ai_rows() if ai_only else self.rows
        if charge_categories is not None:
            wanted = set(charge_categories)
            unknown = wanted - COLUMNS["ChargeCategory"].allowed
            if unknown:
                raise ValueError(f"Unbekannte ChargeCategory {sorted(unknown)}")
            rows = [r for r in rows if r.charge_category in wanted]
        rows = list(rows)
        currencies = {r.billing_currency for r in rows}
        target = currency
        if target is None:
            if len(currencies) > 1:
                raise CurrencyMismatchError(
                    f"Mehrere BillingCurrency-Werte {sorted(currencies)}: "
                    "currency und fx angeben, um in eine Berichtswährung umzurechnen"
                )
            # ISO 4217 «XXX»: keine Währung (leere Auswahl).
            target = next(iter(currencies), "XXX")
        groups: dict[tuple[str, ...], Money] = {}
        total = Money.zero(target)
        for r in rows:
            amount = Money(r.cost(cost_basis), r.billing_currency)
            if amount.currency != target:
                if fx is None:
                    raise CurrencyMismatchError(
                        f"Zeile {r.line} in {amount.currency}, Bericht in {target}: fx fehlt"
                    )
                amount = fx.convert(amount, target)
            key = tuple(r.dimension(g) or UNALLOCATED for g in group_by)
            groups[key] = groups.get(key, Money.zero(target)) + amount
            total = total + amount
        note = None
        if fx is not None and any(c != target for c in currencies):
            note = f"Umgerechnet mit {fx.describe()}"
        return FocusSummary(
            cost_basis=cost_basis,
            group_by=tuple(group_by),
            groups=MappingProxyType(groups),
            total=total,
            rows=len(rows),
            fx_note=note,
        )


# ---------------------------------------------------------------------------
# Validierung
# ---------------------------------------------------------------------------


def _check_header(columns: Sequence[str]) -> list[Violation]:
    out: list[Violation] = []
    seen: set[str] = set()
    for col in columns:
        if col in seen:
            out.append(Violation("duplicate_column", f"Spalte {col!r} doppelt", column=col))
        seen.add(col)
        if col not in COLUMNS and not col.startswith("x_"):
            out.append(
                Violation(
                    "custom_column_prefix",
                    f"Spalte {col!r} ist keine FOCUS-1.2-Spalte und hat kein x_-Präfix",
                    column=col,
                )
            )
    out.extend(
        Violation("missing_column", f"Pflichtspalte {col!r} fehlt", column=col)
        for col in sorted(MANDATORY - seen)
    )
    return out


def _parse_datetime(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _check_value(col: str, value: str | None, line: int) -> tuple[list[Violation], Any]:
    """Prüft eine Zelle; gibt Verletzungen und den geparsten Wert zurück."""
    spec = COLUMNS.get(col)
    if spec is None:
        return [], value
    if value is None:
        if not spec.nullable:
            return [Violation("null", "NULL in nicht-nullbarer Spalte", line, col)], None
        return [], None
    problems: list[Violation] = []
    parsed: Any = value
    if spec.data_type == "Decimal":
        if not _NUMERIC_RE.match(value):
            return [
                Violation("numeric_format", f"{value!r} verletzt Numeric Format", line, col)
            ], None
        try:
            parsed = Decimal(value)
        except InvalidOperation:  # pragma: no cover - Regex schliesst das aus
            return [Violation("numeric_format", f"{value!r} ist keine Zahl", line, col)], None
    elif spec.data_type == "Date/Time":
        if not _DATETIME_RE.match(value):
            return [
                Violation("datetime_format", f"{value!r} ist nicht YYYY-MM-DDTHH:mm:ssZ", line, col)
            ], None
        try:
            parsed = _parse_datetime(value)
        except ValueError:
            return [
                Violation("datetime_format", f"{value!r} ist kein gültiges Datum", line, col)
            ], None
    elif spec.data_type == "JSON":
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            return [Violation("json", f"kein gültiges JSON ({exc.msg})", line, col)], None
        if not isinstance(parsed, dict):
            return [Violation("json", "JSON-Objekt erwartet", line, col)], None
        if col == "Tags":
            bad = [k for k, v in parsed.items() if isinstance(v, (dict, list))]
            if bad:
                problems.append(
                    Violation("key_value_format", f"Werte für {bad} sind Objekte/Listen", line, col)
                )
    if spec.allowed and value not in spec.allowed:
        problems.append(
            Violation(
                "allowed_value", f"{value!r} nicht erlaubt ({sorted(spec.allowed)})", line, col
            )
        )
    if col == "BillingCurrency" and value not in CURRENT_CODES:
        problems.append(
            Violation("currency_format", f"{value!r} ist kein aktueller ISO-4217-Code", line, col)
        )
    return problems, parsed


def _check_row(raw: Mapping[str, str | None], line: int) -> tuple[list[Violation], FocusRow | None]:
    problems: list[Violation] = []
    parsed: dict[str, Any] = {}
    for col, value in raw.items():
        found, val = _check_value(col, value, line)
        problems.extend(found)
        parsed[col] = val
    cat, sub = raw.get("ServiceCategory"), raw.get("ServiceSubcategory")
    if sub and sub in SUBCATEGORY_PARENT and cat and SUBCATEGORY_PARENT[sub] != cat:
        problems.append(
            Violation(
                "subcategory_parent",
                f"{sub!r} gehört zu {SUBCATEGORY_PARENT[sub]!r}, nicht zu {cat!r}",
                line,
                "ServiceSubcategory",
            )
        )
    for start_col, end_col in (
        ("ChargePeriodStart", "ChargePeriodEnd"),
        ("BillingPeriodStart", "BillingPeriodEnd"),
    ):
        start, end = parsed.get(start_col), parsed.get(end_col)
        if isinstance(start, datetime) and isinstance(end, datetime) and not start < end:
            problems.append(
                Violation("period_order", f"{start_col} muss vor {end_col} liegen", line, end_col)
            )
    charge = raw.get("ChargeCategory")
    if charge and charge != "Usage" and parsed.get("ConsumedQuantity") is not None:
        problems.append(
            Violation(
                "consumed_quantity_null",
                "ConsumedQuantity muss NULL sein, wenn ChargeCategory nicht «Usage» ist",
                line,
                "ConsumedQuantity",
            )
        )
    effective = parsed.get("EffectiveCost")
    if charge == "Credit" and effective is not None and effective != parsed.get("BilledCost"):
        problems.append(
            Violation(
                "credit_effective_cost",
                "Bei Credits soll EffectiveCost dem BilledCost entsprechen",
                line,
                "EffectiveCost",
                severity="warning",
            )
        )
    if any(v.severity == "error" for v in problems):
        return problems, None
    if any(c not in raw for c in MANDATORY):
        return problems, None
    tags = parsed.get("Tags") or {}
    return problems, FocusRow(
        line=line,
        billed_cost=parsed["BilledCost"],
        effective_cost=parsed["EffectiveCost"],
        list_cost=parsed["ListCost"],
        contracted_cost=parsed["ContractedCost"],
        billing_currency=parsed["BillingCurrency"],
        charge_category=parsed["ChargeCategory"],
        charge_class=parsed["ChargeClass"],
        charge_period_start=parsed["ChargePeriodStart"],
        charge_period_end=parsed["ChargePeriodEnd"],
        service_category=parsed["ServiceCategory"],
        service_name=parsed["ServiceName"],
        provider_name=parsed["ProviderName"],
        tags=MappingProxyType(dict(tags)),
        extensions=MappingProxyType({k: v for k, v in raw.items() if k.startswith("x_")}),
        values=MappingProxyType({k: v for k, v in raw.items() if not k.startswith("x_")}),
    )


def _build(
    columns: Sequence[str],
    records: Iterator[tuple[int, Mapping[str, str | None] | Violation]],
    strict: bool,
) -> FocusDataset:
    violations = _check_header(columns)
    rows: list[FocusRow] = []
    for line, raw in records:
        if isinstance(raw, Violation):  # Zeile nicht lesbar (z. B. falsche Zellenzahl)
            violations.append(raw)
            continue
        found, row = _check_row(raw, line)
        violations.extend(found)
        if row is not None:
            rows.append(row)
    dataset = FocusDataset(columns=tuple(columns), rows=tuple(rows), violations=tuple(violations))
    if strict and not dataset.is_valid:
        raise FocusValidationError(dataset.violations)
    return dataset


def read_focus_csv(source: str | Path | io.TextIOBase, *, strict: bool = True) -> FocusDataset:
    """Liest eine FOCUS-CSV-Datei (UTF-8, Kopfzeile mit Column IDs).

    Leere Zellen gelten als NULL. Mit ``strict=True`` (Standard) führt jede
    Verletzung zu `FocusValidationError`; mit ``strict=False`` werden
    fehlerhafte Zeilen ausgelassen und im Bericht (`violations`) aufgeführt.
    """
    if isinstance(source, (str, Path)):
        with Path(source).open(encoding="utf-8-sig", newline="") as handle:
            return _read_csv_handle(handle, strict)
    return _read_csv_handle(source, strict)


def _read_csv_handle(handle: Any, strict: bool) -> FocusDataset:
    reader = csv.reader(handle)
    try:
        header = next(reader)
    except StopIteration:
        raise FocusValidationError([Violation("empty_file", "Datei ist leer")]) from None
    columns = [h.strip() for h in header]

    def records() -> Iterator[tuple[int, Mapping[str, str | None] | Violation]]:
        for cells in reader:
            line = reader.line_num
            if not any(c.strip() for c in cells):
                continue
            if len(cells) != len(columns):
                msg = f"{len(cells)} statt {len(columns)} Zellen"
                yield line, Violation("row_length", msg, line)
                continue
            yield (
                line,
                {
                    col: (cell if cell != "" else None)
                    for col, cell in zip(columns, cells, strict=True)
                },
            )

    return _build(columns, records(), strict)


def _parquet_cell(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise FocusValidationError(
                [Violation("datetime_format", "Zeitstempel ohne Zeitzone (UTC verlangt)")]
            )
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return format(Decimal(repr(value)), "f")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def read_focus_parquet(path: str | Path, *, strict: bool = True) -> FocusDataset:
    """Liest FOCUS aus Parquet (Extra ``gradweight-finops[parquet]``, nutzt pyarrow).

    Typisierte Spalten werden in die Textform der Spezifikation überführt und
    dann gleich geprüft wie CSV.
    """
    try:
        import pyarrow.parquet as pq  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - abhängig von der Installation
        raise ImportError(
            "Parquet braucht pyarrow: pip install 'gradweight-finops[parquet]'"
        ) from exc
    table = pq.read_table(str(path))
    columns = [str(c) for c in table.column_names]
    data = table.to_pylist()

    def records() -> Iterator[tuple[int, Mapping[str, str | None] | Violation]]:
        for i, row in enumerate(data):
            yield i + 2, {col: _parquet_cell(row[col]) for col in columns}

    return _build(columns, records(), strict)
