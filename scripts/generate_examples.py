"""Erzeugt die synthetischen Beispieldaten unter examples/ (deterministisch, Seed 2026).

Alle Werte sind erfunden. Aufruf: ``python scripts/generate_examples.py``.
"""

from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "examples"
RNG = random.Random(2026)  # noqa: S311 - Beispieldaten, keine Kryptografie


def responses_usage(inp: int, cached: int, out: int, reasoning: int) -> dict[str, object]:
    return {
        "input_tokens": inp,
        "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": 0},
        "output_tokens": out,
        "output_tokens_details": {"reasoning_tokens": reasoning},
        "total_tokens": inp + out,
    }


def gemini_usage(prompt: int, cached: int, cand: int, thoughts: int) -> dict[str, object]:
    return {
        "usageMetadata": {
            "promptTokenCount": prompt,
            "cachedContentTokenCount": cached,
            "candidatesTokenCount": cand,
            "thoughtsTokenCount": thoughts,
            "totalTokenCount": prompt + cand + thoughts,
        }
    }


def usage_log() -> list[dict[str, object]]:
    lines: list[dict[str, object]] = []
    start = datetime(2026, 10, 5, 7, 0, tzinfo=timezone.utc)
    for day in range(10):
        base = start + timedelta(days=day)
        # Support-Antworten: gleicher Systemprompt (2'400 Token), Folgeaufrufe im Minutentakt.
        t = base
        for _ in range(RNG.randint(18, 24)):
            t += timedelta(minutes=RNG.randint(1, 4))
            question = RNG.randint(150, 900)
            reasoning = RNG.randint(0, 300)
            visible = RNG.randint(200, 450)
            lines.append(
                {
                    "timestamp": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "model": "gpt-6.1-sol",
                    "format": "openai_responses",
                    # output_tokens enthält die Reasoning-Token (OpenAI-Semantik).
                    "usage": responses_usage(2400 + question, 0, visible + reasoning, reasoning),
                    "tags": {"team": "support", "cost_center": "CC-410", "environment": "prod"},
                    "task_class": "support-antwort",
                    "interactive": True,
                    "prefix_hash": "sys-support-v3",
                    "prefix_tokens": 2400,
                }
            )
        # Zusammenfassungen: teures Modell, eigene Messung zeigt: kleines Modell reicht.
        for _ in range(RNG.randint(6, 9)):
            t = base + timedelta(hours=RNG.randint(1, 9), minutes=RNG.randint(0, 59))
            lines.append(
                {
                    "timestamp": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "model": "gpt-6-astra",
                    "format": "openai_responses",
                    "usage": responses_usage(RNG.randint(6000, 14000), 0, RNG.randint(400, 900), 0),
                    "tags": {"team": "backoffice", "cost_center": "CC-120", "environment": "prod"},
                    "task_class": "zusammenfassung",
                    "interactive": True,
                }
            )
        # Nächtliche Klassifikation: nicht interaktiv, Batch wäre möglich.
        t = base.replace(hour=1)
        for _ in range(RNG.randint(30, 40)):
            t += timedelta(seconds=RNG.randint(5, 30))
            lines.append(
                {
                    "timestamp": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "model": "gemini-3.8-flash",
                    "format": "gemini",
                    "usage": gemini_usage(
                        RNG.randint(800, 1500), 0, RNG.randint(5, 20), RNG.randint(0, 60)
                    ),
                    "tags": {"team": "data", "cost_center": "CC-300"},
                    "task_class": "klassifikation",
                    "interactive": False,
                }
            )
    lines.sort(key=lambda x: str(x["timestamp"]))
    return lines


def daily_costs() -> list[tuple[date, float]]:
    start = date(2026, 9, 7)  # Montag
    out = []
    for i in range(49):
        d = start + timedelta(days=i)
        base = 22.0 if d.weekday() >= 5 else 140.0
        value = base * RNG.uniform(0.92, 1.08)
        if d == date(2026, 10, 17):  # Samstag mit Ausreisser (z. B. Endlosschleife eines Agenten)
            value = 118.0
        out.append((d, round(value, 2)))
    return out


def main() -> int:
    OUT.mkdir(exist_ok=True)
    with (OUT / "usage-log.jsonl").open("w", encoding="utf-8") as f:
        for line in usage_log():
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    with (OUT / "daily-costs.csv").open("w", encoding="utf-8") as f:
        f.write("date,cost\n")
        for d, v in daily_costs():
            f.write(f"{d.isoformat()},{v:.2f}\n")
    quality = {
        "_hinweis": "Erfundene Beispielwerte. Echte Werte stammen aus eigener Evaluation.",
        "min_quality": {"zusammenfassung": 0.85, "support-antwort": 0.9},
        "quality": {
            "zusammenfassung": {"gpt-6-astra": 0.93, "gpt-6.1-sol": 0.9, "gpt-6-luna": 0.79},
            "support-antwort": {"gpt-6.1-sol": 0.92, "gpt-6-luna": 0.84},
        },
    }
    (OUT / "quality.json").write_text(json.dumps(quality, indent=2, ensure_ascii=False) + "\n")
    fx = {
        "base": "EUR",
        "as_of": "2026-07-01",
        "source": "https://www.ecb.europa.eu/stats/exchange/eurofxref/shared/pdf/2026/07/20260701.pdf",
        "rates": {"USD": "1.1383", "CHF": "0.9234"},
    }
    (OUT / "fx-ecb-2026-07-01.json").write_text(json.dumps(fx, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
