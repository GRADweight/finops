"""Usage-Protokoll als JSON Lines: Aufrufe festhalten und später neu bewerten.

Eine Zeile pro Aufruf, z. B.::

    {"timestamp": "2026-10-20T08:15:00Z", "model": "gpt-6-luna",
     "format": "openai_chat", "usage": {...rohe Anbieter-Usage...},
     "tags": {"team": "support"}, "task_class": "klassifikation",
     "interactive": false, "prefix_hash": "a1b2", "prefix_tokens": 1800}

Pflicht sind ``timestamp`` (ISO 8601 mit Zeitzone), ``model`` und ``usage``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from .meter import CallRecord, CostMeter

__all__ = ["UsageLogError", "iter_usage_log", "replay_usage_log"]

_ALLOWED = {
    "timestamp", "model", "provider", "format", "usage", "tags", "task_class",
    "interactive", "batch", "prefix_hash", "prefix_tokens",
}  # fmt: skip


class UsageLogError(ValueError):
    """Eine Zeile im Usage-Protokoll ist ungültig."""


def _parse_ts(value: object, line: int) -> datetime:
    if not isinstance(value, str):
        raise UsageLogError(f"Zeile {line}: timestamp muss ein String sein")
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise UsageLogError(
            f"Zeile {line}: timestamp {value!r} ist kein ISO-8601-Zeitpunkt"
        ) from None
    if ts.tzinfo is None:
        raise UsageLogError(f"Zeile {line}: timestamp ohne Zeitzone")
    return ts


_TYPES: dict[str, tuple[type, ...]] = {
    "model": (str,),
    "usage": (dict,),
    "provider": (str,),
    "format": (str,),
    "tags": (dict,),
    "task_class": (str,),
    "prefix_hash": (str,),
    "interactive": (bool,),
    "batch": (bool,),
    "prefix_tokens": (int,),
}
_TYPE_NAMES = {str: "Text", dict: "Objekt", bool: "true/false", int: "ganze Zahl"}


def _check_types(obj: Mapping[str, Any], line: int) -> None:
    """Strikte JSON-Typen: z. B. ``"batch": "false"`` ist ein Fehler, kein Batch."""
    for key, types in _TYPES.items():
        value = obj.get(key)
        if value is None and key not in ("model", "usage"):
            continue
        is_bool = isinstance(value, bool)
        if not isinstance(value, types) or (is_bool and bool not in types):
            expected = " oder ".join(_TYPE_NAMES[t] for t in types)
            raise UsageLogError(f"Zeile {line}: {key!r} muss {expected} sein, ist {value!r}")
    if not obj["model"]:
        raise UsageLogError(f"Zeile {line}: 'model' ist leer")


def iter_usage_log(path: str | Path) -> Iterator[tuple[int, Mapping[str, Any]]]:
    """Liefert (Zeilennummer, Objekt) je nicht-leerer Zeile."""
    with Path(path).open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise UsageLogError(f"Zeile {line_no}: kein JSON ({exc.msg})") from None
            if not isinstance(obj, dict):
                raise UsageLogError(f"Zeile {line_no}: JSON-Objekt erwartet")
            unknown = set(obj) - _ALLOWED
            if unknown:
                raise UsageLogError(f"Zeile {line_no}: unbekannte Felder {sorted(unknown)}")
            for key in ("timestamp", "model", "usage"):
                if key not in obj:
                    raise UsageLogError(f"Zeile {line_no}: Pflichtfeld {key!r} fehlt")
            _check_types(obj, line_no)
            yield line_no, obj


def replay_usage_log(
    path: str | Path, meter: CostMeter, *, strict: bool = True
) -> list[CallRecord]:
    """Bucht alle Zeilen eines Protokolls im Meter; Fehler nennen die Zeilennummer."""
    return [_record_line(meter, line_no, obj, strict) for line_no, obj in iter_usage_log(path)]


def _record_line(
    meter: CostMeter, line_no: int, obj: Mapping[str, Any], strict: bool
) -> CallRecord:
    timestamp = _parse_ts(obj["timestamp"], line_no)
    try:
        return meter.record(
            str(obj["model"]),
            obj["usage"],
            timestamp=timestamp,
            provider=obj.get("provider"),
            format=obj.get("format"),
            tags=obj.get("tags"),
            task_class=obj.get("task_class"),
            interactive=obj.get("interactive"),
            batch=bool(obj.get("batch", False)),
            prefix_hash=obj.get("prefix_hash"),
            prefix_tokens=obj.get("prefix_tokens"),
            strict=strict,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise UsageLogError(f"Zeile {line_no}: {exc}") from exc
