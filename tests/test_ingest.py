"""finops/tests/test_ingest.py — FOCUS-Parser (deterministisch, null Netz).

Prüft:
  - bare-list-Import (FOCUS resources)
  - by-account-Split
  - Currency-Mismatch fail-loud
  - Meter-Record-Kompatibilität
  - JSON-String-Input
"""

import json

from finops.ingest import (
    FocusCurrencyMismatchError,
    FocusLine,
    FocusParser,
    FocusSummary,
    parse_focus,
)


def test_bare_list_import():
    d = [
        {"resourceId": "i-1", "accountId": "111", "accountName": "AWS-Prod",
         "service": "AmazonEC2", "region": "eu-west-1", "period": "2026-08",
         "cost": 12.5, "currency": "USD"},
        {"resourceId": "i-2", "accountId": "111", "accountName": "AWS-Prod",
         "service": "AmazonS3", "region": "eu-west-1", "period": "2026-08",
         "cost": 3.5},
        {"resourceId": "m-1", "accountId": "222", "accountName": "OpenAI",
         "service": "gpt-4o-mini", "region": "--", "period": "2026-08",
         "cost": 7.0, "model": "gpt-4o-mini"},
    ]
    s = parse_focus(d)
    assert len(s.lines) == 3
    assert abs(s.total - 23.0) < 1e-9
    assert s.currency == "USD"
    assert abs(s.by_account["AWS-Prod"] - 16.0) < 1e-9
    assert abs(s.by_account["OpenAI"] - 7.0) < 1e-9


def test_line0_cost():
    d = [{"resourceId": "x", "accountName": "A", "service": "s", "cost": 42.0}]
    s = parse_focus(d)
    assert s.lines[0].cost == 42.0


def test_as_meter_record():
    d = [{"resourceId": "m-1", "accountName": "OpenAI", "service": "gpt-4o-mini",
          "cost": 7.0, "model": "gpt-4o-mini"}]
    ln = parse_focus(d).lines[0]
    rec = ln.as_meter_record()
    assert rec["model"] == "gpt-4o-mini"
    assert rec["cost"] == 7.0
    assert rec["currency"] == "USD"
    assert "tags" in rec
    for k in ("account", "service", "region", "period"):
        assert k in rec["tags"]


def test_currency_mismatch_fail_loud():
    d = [{"resourceId": "x", "accountName": "A", "service": "s",
          "cost": 1.0, "currency": "USD"}]
    try:
        parse_focus(d, currency="CHF")
        assert False, "Currency-Mismatch sollte fehlschlagen"
    except FocusCurrencyMismatchError:
        pass


def test_parser_meta_struktur():
    doc = {
        "meta": {"currency": "USD", "period": "2026-08"},
        "resources": [
            {"resourceId": "i-1", "accountId": "1", "accountName": "Prod",
             "service": "EC2", "region": "eu-west-1", "period": "2026-08",
             "cost": 10.0},
        ],
    }
    s = parse_focus(doc, currency="USD")
    assert s.total == 10.0
    assert len(s.lines) == 1


def test_parser_accepts_str_input():
    payload = json.dumps([
        {"resourceId": "x", "accountName": "A", "service": "s", "cost": 5.0},
    ])
    s = parse_focus(payload, currency="USD")
    assert len(s.lines) == 1
    assert abs(s.total - 5.0) < 1e-9


def test_parser_accepts_bytes_input():
    payload = json.dumps([
        {"resourceId": "x", "accountName": "A", "service": "s", "cost": 3.25},
    ]).encode("utf-8")
    s = parse_focus(payload, currency="USD")
    assert s.lines[0].cost == 3.25


def test_unknown_value_wird_erkannt():
    d = [{"resourceId": "x", "accountName": "A", "service": "s",
          "cost": "nicht-float"}]
    # allow_unknown=True (Default): Cost = 0.0, kein Crasch
    s = parse_focus(d, currency="USD")
    assert s.lines[0].cost == 0.0
    # allow_unknown=False: ValueError
    p = FocusParser(currency="USD", allow_unknown=False)
    try:
        p.parse(d)
        assert False, "Ungültige Zahlen sollten fehlschlagen"
    except ValueError:
        pass


def test_summary_audit_text():
    d = [
        {"resourceId": "i-1", "accountName": "Prod", "service": "EC2",
         "cost": 10.0, "currency": "USD"},
    ]
    s = parse_focus(d, currency="USD")
    txt = s.audit()
    assert "Prod" in txt
    assert "10.00" in txt or "10.0" in txt


def test_summary_is_dataclass():
    s = parse_focus([{"resourceId": "x", "accountName": "A",
                      "service": "s", "cost": 1.0}], currency="USD")
    assert isinstance(s, FocusSummary)
    assert isinstance(s.lines[0], FocusLine)


def test_fokus_parser_default_uses_currency():
    # Keine currency in den resources: Default ist USD
    d = [{"resourceId": "x", "accountName": "A", "service": "s",
          "cost": 4.0}]
    s = parse_focus(d)  # Default USD
    assert s.currency == "USD"
    assert s.lines[0].currency == "USD"
