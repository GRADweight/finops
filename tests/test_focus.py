"""FOCUS-1.2-Import: Validierung gegen die Spezifikation, Kostenbasis, Währungen."""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from pathlib import Path

import pytest

from conftest import ECB_2026_07_01
from gradweight_finops import (
    CurrencyMismatchError,
    FocusValidationError,
    read_focus_csv,
    read_focus_parquet,
)
from gradweight_finops.focus_spec import (
    COLUMNS,
    FOCUS_VERSION,
    MANDATORY,
    SPEC_COMMIT,
    SUBCATEGORY_PARENT,
)
from gradweight_finops.scope import UNALLOCATED

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "focus-1.2-ai-sample.csv"


def sample_rows() -> tuple[list[str], list[dict[str, str]]]:
    with SAMPLE.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def to_csv(header: list[str], rows: list[dict[str, str]]) -> io.StringIO:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=header, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    buf.seek(0)
    return buf


def test_spec_constants_match_v12() -> None:
    assert FOCUS_VERSION == "1.2"
    assert SPEC_COMMIT == "7296e3146fb931ee32b6496fa6e4200e7f4384f7"
    assert len(COLUMNS) == 57
    assert len(MANDATORY) == 21
    assert COLUMNS["ChargeCategory"].allowed == {"Usage", "Purchase", "Tax", "Credit", "Adjustment"}
    assert COLUMNS["ChargeClass"].allowed == {"Correction"} and COLUMNS["ChargeClass"].nullable
    assert "AI and Machine Learning" in COLUMNS["ServiceCategory"].allowed
    assert SUBCATEGORY_PARENT["Generative AI"] == "AI and Machine Learning"
    assert COLUMNS["Tags"].data_type == "JSON"


def test_sample_is_valid_and_costs_differ_by_basis() -> None:
    ds = read_focus_csv(SAMPLE)
    assert ds.is_valid and len(ds.rows) == 8
    assert ds.extension_columns == ("x_ModelName", "x_TokenType")
    ai = ds.summarize(ai_only=True, group_by=("ChargeCategory",))
    billed = ds.summarize(cost_basis="BilledCost", ai_only=True)
    assert ai.total.amount == Decimal("79.49")  # amortisiert, Vorauszahlung verteilt
    assert billed.total.amount == Decimal("151.56")  # wie auf der Rechnung
    assert ai.rows == 7 and len(ds.ai_rows()) == 7
    assert ds.summarize().total.amount == Decimal("129.49")


def test_tags_and_extensions_are_kept() -> None:
    ds = read_focus_csv(SAMPLE)
    by_team = dict(ds.summarize(ai_only=True, group_by=("tag:team",)).as_rows())
    assert by_team[("support",)].amount == Decimal("79.33")
    assert UNALLOCATED in {k[0] for k in by_team}
    by_model = dict(ds.summarize(ai_only=True, group_by=("x_ModelName", "x_TokenType")).as_rows())
    assert by_model[("example-large", "output")].amount == Decimal("21.00")
    assert ds.rows[0].tags["cost_center"] == "CC-410"
    with pytest.raises(ValueError, match="weder"):
        ds.summarize(group_by=("Farbe",))
    with pytest.raises(ValueError, match="Kostenbasis"):
        ds.summarize(cost_basis="ListCost")
    usage_only = ds.summarize(ai_only=True, charge_categories=["Usage"])
    assert usage_only.total.amount == Decimal("83.53")
    with pytest.raises(ValueError, match="Unbekannte ChargeCategory"):
        ds.summarize(charge_categories=["Rabatt"])


@pytest.mark.parametrize(
    ("column", "value", "rule"),
    [
        ("ChargeCategory", "Discount", "allowed_value"),
        ("ChargeClass", "Korrektur", "allowed_value"),
        ("BilledCost", "1,000.00", "numeric_format"),
        ("BilledCost", "$25.00", "numeric_format"),
        ("BilledCost", "+25", "numeric_format"),
        ("BilledCost", "35.2E+7", "numeric_format"),
        ("BilledCost", "", "null"),
        ("ChargePeriodStart", "2026-09-14 00:00:00", "datetime_format"),
        ("ChargePeriodStart", "2026-02-30T00:00:00Z", "datetime_format"),
        ("ChargePeriodStart", "2026-09-16T00:00:00Z", "period_order"),
        ("BillingCurrency", "usd", "currency_format"),
        ("Tags", "{kein json", "json"),
        ("Tags", "[1, 2]", "json"),
        ("Tags", '{"team": {"a": 1}}', "key_value_format"),
        ("ServiceSubcategory", "Virtual Machines", "subcategory_parent"),
    ],
)
def test_violations_are_reported(column: str, value: str, rule: str) -> None:
    header, rows = sample_rows()
    rows[0][column] = value
    with pytest.raises(FocusValidationError) as exc:
        read_focus_csv(to_csv(header, rows))
    assert rule in {v.rule for v in exc.value.violations}
    lenient = read_focus_csv(to_csv(header, rows), strict=False)
    assert len(lenient.rows) == 7 and not lenient.is_valid
    assert lenient.errors[0].line == 2
    assert "Zeile 2" in lenient.errors[0].describe()


def test_scientific_notation_accepted() -> None:
    header, rows = sample_rows()
    rows[0]["BilledCost"] = "2.5E1"
    rows[0]["ConsumedQuantity"] = "35.2E-7"
    ds = read_focus_csv(to_csv(header, rows))
    assert ds.rows[0].billed_cost == Decimal("25")


def test_header_violations() -> None:
    header, rows = sample_rows()
    bad_header = [h if h != "x_ModelName" else "ModelName" for h in header]
    for r in rows:
        r["ModelName"] = r.pop("x_ModelName")
    with pytest.raises(FocusValidationError, match="x_-Präfix"):
        read_focus_csv(to_csv(bad_header, rows))
    header, rows = sample_rows()
    missing = [h for h in header if h != "EffectiveCost"]
    for r in rows:
        r.pop("EffectiveCost")
    ds = read_focus_csv(to_csv(missing, rows), strict=False)
    assert {v.rule for v in ds.errors} == {"missing_column"} and ds.rows == ()
    dup = io.StringIO("BilledCost,BilledCost\n1,1\n")
    assert "duplicate_column" in {v.rule for v in read_focus_csv(dup, strict=False).errors}


def test_row_level_rules() -> None:
    header, rows = sample_rows()
    rows[3]["ConsumedQuantity"] = "1"  # Purchase mit ConsumedQuantity
    rows[5]["EffectiveCost"] = "-9.00"  # Credit: Warnung
    ds = read_focus_csv(to_csv(header, rows), strict=False)
    rules = {(v.rule, v.severity) for v in ds.violations}
    assert ("consumed_quantity_null", "error") in rules
    assert ("credit_effective_cost", "warning") in rules


def test_empty_and_ragged_files() -> None:
    with pytest.raises(FocusValidationError, match="leer"):
        read_focus_csv(io.StringIO(""))
    header, rows = sample_rows()
    ragged = to_csv(header, rows).getvalue() + "1,2,3\n"
    with pytest.raises(FocusValidationError, match="Zellen"):
        read_focus_csv(io.StringIO(ragged))
    lenient = read_focus_csv(io.StringIO(ragged), strict=False)
    assert len(lenient.rows) == 8
    assert [v.rule for v in lenient.errors] == ["row_length"]
    empty = read_focus_csv(SAMPLE).summarize(charge_categories=["Adjustment"])
    assert empty.total == empty.total.zero("XXX") and empty.rows == 0
    header, rows = sample_rows()
    buf = to_csv(header, rows)
    text = buf.getvalue() + "\n\n"
    assert len(read_focus_csv(io.StringIO(text)).rows) == 8


def test_currencies_are_never_mixed() -> None:
    header, rows = sample_rows()
    for r in rows[4:]:
        r["BillingCurrency"] = "EUR"
    ds = read_focus_csv(to_csv(header, rows))
    with pytest.raises(CurrencyMismatchError, match="BillingCurrency"):
        ds.summarize()
    with pytest.raises(CurrencyMismatchError, match="fx fehlt"):
        ds.summarize(currency="CHF")
    chf = ds.summarize(currency="CHF", fx=ECB_2026_07_01)
    assert chf.total.currency == "CHF"
    assert chf.fx_note is not None and "2026-07-01" in chf.fx_note
    usd = sum((r.effective_cost for r in ds.rows[:4]), Decimal(0))
    eur = sum((r.effective_cost for r in ds.rows[4:]), Decimal(0))
    expected = ECB_2026_07_01.rate("USD", "CHF") * usd + ECB_2026_07_01.rate("EUR", "CHF") * eur
    assert abs(chf.total.amount - expected) < Decimal("1e-20")


def test_parquet_round_trip(tmp_path: Path) -> None:
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    from datetime import datetime, timezone

    header, rows = sample_rows()
    data: dict[str, list[object]] = {h: [] for h in header}
    for r in rows:
        for h in header:
            v: object = r[h] if r[h] != "" else None
            if h in ("BilledCost", "EffectiveCost") and v is not None:
                v = Decimal(str(v))
            if h == "ChargePeriodStart" and v is not None:
                v = datetime.strptime(str(v), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if h == "PricingQuantity" and v is not None:
                v = float(str(v))
            data[h].append(v)
    table = pa.table({h: pa.array(vals) for h, vals in data.items()})
    path = tmp_path / "sample.parquet"
    pq.write_table(table, path)
    ds = read_focus_parquet(path)
    assert ds.is_valid and len(ds.rows) == 8
    assert ds.summarize(ai_only=True).total.amount == Decimal("79.49")
    naive = pa.table({"ChargePeriodStart": pa.array([datetime(2026, 1, 1)])})  # noqa: DTZ001
    pq.write_table(naive, tmp_path / "naive.parquet")
    with pytest.raises(FocusValidationError, match="Zeitzone"):
        read_focus_parquet(tmp_path / "naive.parquet")


def test_parquet_cell_conversion() -> None:
    from datetime import date

    from gradweight_finops.focus import _parquet_cell

    assert _parquet_cell(None) is None
    assert _parquet_cell(True) == "true"
    assert _parquet_cell(3) == "3"
    assert _parquet_cell(0.1) == "0.1"
    assert _parquet_cell(date(2026, 1, 2)) == "2026-01-02"
    assert _parquet_cell({"a": 1}) == '{"a": 1}'
    assert _parquet_cell("x") == "x"


def test_newer_focus_versions_are_reported_not_silently_accepted() -> None:
    # FOCUS 1.3 ergänzt HostProviderName, 1.4 entfernt ProviderName (siehe README, Grenzen).
    header, rows = sample_rows()
    for r in rows:
        r["HostProviderName"] = "ExampleCloud"
    v13 = read_focus_csv(to_csv([*header, "HostProviderName"], rows), strict=False)
    assert {v.rule for v in v13.errors} == {"custom_column_prefix"}
    header, rows = sample_rows()
    for r in rows:
        r.pop("ProviderName")
    v14 = read_focus_csv(to_csv([h for h in header if h != "ProviderName"], rows), strict=False)
    assert {(v.rule, v.column) for v in v14.errors} == {("missing_column", "ProviderName")}


def test_billing_currency_must_be_current_iso_code() -> None:
    header, rows = sample_rows()
    rows[0]["BillingCurrency"] = "ZZZ"
    ds = read_focus_csv(to_csv(header, rows), strict=False)
    assert [(v.rule, v.line) for v in ds.errors] == [("currency_format", 2)]
