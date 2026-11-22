"""Kommandozeile (in-process und als Subprozess über python -m)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from fixtures.provider_usage import ANTHROPIC_CACHE_TTL, OPENAI_RESPONSES_CACHE_WRITE
from gradweight_finops.cli import main

EX = Path(__file__).resolve().parents[1] / "examples"
FX = str(EX / "fx-ecb-2026-07-01.json")


def write(tmp_path: Path, name: str, data: object) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return str(path)


def test_normalize_and_cost(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = write(tmp_path, "u.json", ANTHROPIC_CACHE_TTL)
    assert main(["normalize", f]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["format"] == "anthropic" and out["cache_write_by_ttl"] == {"1h": 2, "5m": 1}
    g = write(tmp_path, "r.json", OPENAI_RESPONSES_CACHE_WRITE)
    assert main(["cost", g, "--model", "gpt-6.1-sol", "--date", "2026-10-26"]) == 0
    assert json.loads(capsys.readouterr().out)["total"] == "0.0299"


def test_cost_with_override(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    override = tmp_path / "o.toml"
    override.write_text(
        '[[price]]\nprovider="openai"\nmodel="gpt-6.1-sol"\ncurrency="USD"\nsource="https://x.invalid"\n'
        'retrieved="2026-10-26"\n[price.standard]\ninput="1"\noutput="1"\ncache_read="1"\n'
        '[price.standard.cache_write]\n"30m"="1"\n"12h"="1"\n'
    )
    g = write(tmp_path, "r.json", OPENAI_RESPONSES_CACHE_WRITE)
    assert (
        main(
            [
                "cost",
                g,
                "--model",
                "gpt-6.1-sol",
                "--date",
                "2026-10-26",
                "--override",
                str(override),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["total"] == "0.012"


def test_prices_list_and_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["prices", "list"]) == 0
    assert "gpt-6.1-sol" in capsys.readouterr().out
    assert main(["prices", "check", "--today", "2026-10-26"]) == 0
    assert main(["prices", "check", "--today", "2027-06-01", "--max-age-days", "90"]) == 1
    assert "WARNUNG" in capsys.readouterr().err


def test_focus_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sample = str(EX / "focus-1.2-ai-sample.csv")
    assert main(["focus", "validate", sample]) == 0
    assert "8 gültige Zeilen, 0 Fehler" in capsys.readouterr().out
    assert (
        main(
            [
                "focus",
                "summary",
                sample,
                "--ai-only",
                "--by",
                "tag:team",
                "--currency",
                "CHF",
                "--fx",
                FX,
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Total: 64.48 CHF" in out and "Umgerechnet" in out
    bad = tmp_path / "bad.csv"
    bad.write_text(
        sample_text().replace(
            "Usage,,Input-Token example-large", "Rabatt,,Input-Token example-large", 1
        )
    )
    assert main(["focus", "validate", str(bad)]) == 1
    assert main(["focus", "summary", str(bad)]) == 0
    assert "ausgelassen" in capsys.readouterr().out
    empty = tmp_path / "empty.csv"
    empty.write_text("")
    assert main(["focus", "validate", str(empty)]) == 1


def sample_text() -> str:
    return (EX / "focus-1.2-ai-sample.csv").read_text()


def test_anomalies_and_forecast(capsys: pytest.CaptureFixture[str]) -> None:
    daily = str(EX / "daily-costs.csv")
    assert main(["anomalies", daily]) == 0
    assert main(["anomalies", daily, "--method", "weekday"]) == 1
    assert "2026-10-17" in capsys.readouterr().out
    assert main(["anomalies", daily, "--method", "step", "--abs-floor", "50"]) == 1
    assert (
        main(
            [
                "forecast",
                daily,
                "--start",
                "2026-10-01",
                "--end",
                "2026-10-31",
                "--method",
                "weekday",
            ]
        )
        == 0
    )
    assert (
        main(["forecast", daily, "--start", "2026-10-01", "--end", "2026-10-31", "--limit", "100"])
        == 1
    )
    assert "OVER" in capsys.readouterr().out


def test_showback_and_savings(capsys: pytest.CaptureFixture[str]) -> None:
    log = str(EX / "usage-log.jsonl")
    assert main(["showback", log, "--by", "tag:team", "--fx", FX, "--output", "csv"]) == 0
    assert capsys.readouterr().out.startswith("dimension,wert,waehrung,betrag")
    assert main(["savings", log, "--fx", FX, "--quality", str(EX / "quality.json")]) == 0
    out = capsys.readouterr().out
    assert "Modellwechsel" in out and "## Annahmen" in out


def test_bench_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bench"]) == 0
    assert "FinOps-Bench" in capsys.readouterr().out
    assert main(["bench", "--json"]) == 0
    assert all(c["passed"] for c in json.loads(capsys.readouterr().out))


@pytest.mark.parametrize(
    "argv",
    [
        ["normalize", "/nicht/vorhanden.json"],
        ["cost", "-", "--model", "gibt-es-nicht"],
        ["anomalies", str(EX / "usage-log.jsonl")],
        ["savings", str(EX / "usage-log.jsonl")],  # USD-Preise, CHF-Bericht, keine fx
    ],
)
def test_errors_exit_2(
    argv: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "sys.stdin", __import__("io").StringIO('{"prompt_tokens": 1, "completion_tokens": 1}')
    )
    assert main(argv) == 2
    assert capsys.readouterr().err.startswith("Fehler:")


def test_invalid_json_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "x.json"
    bad.write_text("{")
    assert main(["normalize", str(bad)]) == 2
    assert "kein gültiges JSON" in capsys.readouterr().err


def test_module_entry_point() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gradweight_finops", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0 and "0.4.0" in result.stdout


def test_broken_pipe_is_quiet(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def broken(_args: object) -> int:
        raise BrokenPipeError

    redirected: list[int] = []
    monkeypatch.setattr("gradweight_finops.cli.cmd_bench", broken)
    monkeypatch.setattr("gradweight_finops.cli.os.dup2", lambda _src, dst: redirected.append(dst))
    assert main(["bench"]) == 1
    assert redirected == [sys.stdout.fileno()]
    assert "Fehler" not in capfd.readouterr().err


def test_input_errors_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Früher: Traceback mit Exit 1 («Befund») statt Eingabefehler.
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text("date,cost\n2026-10-01,abc\n")
    assert main(["anomalies", str(bad_csv)]) == 2
    assert "keine Zahl" in capsys.readouterr().err
    bad_date = tmp_path / "bad-date.csv"
    bad_date.write_text("date,cost\ngestern,1\n")
    assert main(["forecast", str(bad_date), "--start", "2026-10-01", "--end", "2026-10-31"]) == 2
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "forecast",
                str(EX / "daily-costs.csv"),
                "--start",
                "2026-10-01",
                "--end",
                "2026-10-31",
                "--limit",
                "abc",
            ]
        )
    assert exc.value.code == 2
    for content in (
        "[]",
        '{"min_quality": []}',
        '{"quality": {"a": 1}}',
        '{"min_quality": {"a": 2}}',
        '{"min_quality": {"a": true}}',
    ):
        q = tmp_path / "q.json"
        q.write_text(content)
        assert main(["savings", str(EX / "usage-log.jsonl"), "--fx", FX, "--quality", str(q)]) == 2
        assert capsys.readouterr().err.startswith("Fehler:")
