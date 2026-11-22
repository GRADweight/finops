"""Normalisierung der Token-Usage verschiedener Anbieter in exklusive Buckets.

Die Anbieter zählen unterschiedlich. Massgeblich sind die offiziellen
Feldbeschreibungen (Quellen in ``tests/fixtures/provider_usage.py``):

=====================  ===========================================  =======================
Format                 Input-Feld                                   Cache im Input enthalten?
=====================  ===========================================  =======================
OpenAI Chat            ``prompt_tokens``                            ja (inklusiv)
OpenAI Responses       ``input_tokens``                             ja (inklusiv)
Anthropic Messages     ``input_tokens``                             nein (exklusiv)
Google Gemini          ``usageMetadata.promptTokenCount``           ja (inklusiv)
Ollama nativ           ``prompt_eval_count``                        ja (inklusiv)
=====================  ===========================================  =======================

Reasoning-Token sind bei OpenAI (``reasoning_tokens``) und Anthropic
(``thinking_tokens``) **in** den Output-Token enthalten, bei Gemini
(``thoughtsTokenCount``) **zusätzlich** zu ``candidatesTokenCount``.

Ergebnis ist immer ein `Usage` mit sich gegenseitig ausschliessenden
Buckets, sodass ``input_uncached + cache_read + cache_write`` die gesamte
Eingabe und ``output + reasoning`` die gesamte Ausgabe ist. Unbekannte
Formen lösen `UsageShapeError` aus; es gibt keine stillen Nullen.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any

__all__ = [
    "Usage",
    "UsageFormat",
    "UsageShapeError",
    "detect_format",
    "normalize_usage",
]


class UsageShapeError(ValueError):
    """Die Usage-Struktur ist unbekannt, mehrdeutig oder widersprüchlich."""


class UsageFormat(str, Enum):
    """Bekannte Antwortformate."""

    OPENAI_CHAT = "openai_chat"
    OPENAI_RESPONSES = "openai_responses"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"


#: Aliase für OpenAI-kompatible Server, die das Chat-Completions-Format liefern.
FORMAT_ALIASES: Mapping[str, UsageFormat] = MappingProxyType(
    {
        "openai": UsageFormat.OPENAI_CHAT,
        "openai_chat": UsageFormat.OPENAI_CHAT,
        "openai-chat": UsageFormat.OPENAI_CHAT,
        "openai_responses": UsageFormat.OPENAI_RESPONSES,
        "openai-responses": UsageFormat.OPENAI_RESPONSES,
        "mistral": UsageFormat.OPENAI_CHAT,
        "vllm": UsageFormat.OPENAI_CHAT,
        "ollama-openai": UsageFormat.OPENAI_CHAT,
        "anthropic": UsageFormat.ANTHROPIC,
        "gemini": UsageFormat.GEMINI,
        "google": UsageFormat.GEMINI,
        "ollama": UsageFormat.OLLAMA,
    }
)


def _frozen(d: Mapping[str, int]) -> Mapping[str, int]:
    return MappingProxyType(dict(d))


@dataclass(frozen=True)
class Usage:
    """Exklusive Token-Buckets eines Aufrufs.

    Attribute:
        format: Herkunftsformat.
        input_uncached: Eingabe-Token zum normalen Input-Preis.
        cache_read: aus dem Cache gelesene Eingabe-Token.
        cache_write: in den Cache geschriebene Eingabe-Token (Summe aller TTL).
        output: Ausgabe-Token ohne Reasoning.
        reasoning: Reasoning-/Thinking-Token (vom Anbieter als Output abgerechnet).
        cache_write_by_ttl: Aufteilung von ``cache_write`` nach Lebensdauer,
            z. B. ``{"5m": 100, "1h": 50}`` (leer, wenn nicht geliefert).
        audio_input / audio_output: Audio-Anteile (Teilmengen, nur informativ).
        request_units: abrechenbare Nicht-Token-Einheiten,
            z. B. ``{"web_search_requests": 2}``.
        service_tier: gemeldeter Tarif (z. B. ``"standard"``, ``"batch"``,
            ``"flex"``, ``"priority"``), klein geschrieben; `None` = nicht gemeldet.
        speed: Anthropic-Geschwindigkeitsmodus (``"standard"``, ``"fast"``).
        inference_geo: Anthropic-Verarbeitungsort (``"global"``, ``"us"``).
        warnings: Hinweise aus der Normalisierung (z. B. unbekannte Cache-Felder).

    Tarif, Modus und Ort beeinflussen den Preis; `ModelPrice.cost` bepreist nur
    die im Katalog belegten Werte und meldet alle anderen als Fehler.
    """

    format: UsageFormat
    input_uncached: int
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0
    reasoning: int = 0
    cache_write_by_ttl: Mapping[str, int] = field(default_factory=dict)
    audio_input: int = 0
    audio_output: int = 0
    request_units: Mapping[str, int] = field(default_factory=dict)
    service_tier: str | None = None
    speed: str | None = None
    inference_geo: str | None = None
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "input_uncached",
            "cache_read",
            "cache_write",
            "output",
            "reasoning",
            "audio_input",
            "audio_output",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise UsageShapeError(f"{name} muss eine ganze Zahl >= 0 sein, ist {value!r}")
        if self.cache_write_by_ttl and sum(self.cache_write_by_ttl.values()) != self.cache_write:
            raise UsageShapeError("Summe von cache_write_by_ttl weicht von cache_write ab")
        object.__setattr__(self, "cache_write_by_ttl", _frozen(self.cache_write_by_ttl))
        object.__setattr__(self, "request_units", _frozen(self.request_units))

    @property
    def total_input(self) -> int:
        return self.input_uncached + self.cache_read + self.cache_write

    @property
    def total_output(self) -> int:
        return self.output + self.reasoning

    @property
    def total(self) -> int:
        return self.total_input + self.total_output

    def to_dict(self) -> dict[str, Any]:
        """Stabile, JSON-taugliche Darstellung (für CLI und Audit)."""
        return {
            "format": self.format.value,
            "input_uncached": self.input_uncached,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "cache_write_by_ttl": dict(sorted(self.cache_write_by_ttl.items())),
            "output": self.output,
            "reasoning": self.reasoning,
            "audio_input": self.audio_input,
            "audio_output": self.audio_output,
            "request_units": dict(sorted(self.request_units.items())),
            "total_input": self.total_input,
            "total_output": self.total_output,
            "service_tier": self.service_tier,
            "speed": self.speed,
            "inference_geo": self.inference_geo,
            "warnings": list(self.warnings),
        }


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------


def _get_int(d: Mapping[str, Any], key: str, *, required: bool, ctx: str) -> int | None:
    """Liest eine nicht-negative Ganzzahl; `None` gilt als nicht geliefert."""
    value = d.get(key)
    if value is None:
        if required:
            raise UsageShapeError(f"{ctx}: Pflichtfeld {key!r} fehlt (Felder: {sorted(d)})")
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise UsageShapeError(f"{ctx}: {key!r} muss eine ganze Zahl sein, ist {value!r}")
    if value < 0:
        raise UsageShapeError(f"{ctx}: {key!r} ist negativ ({value})")
    return value


def _req(d: Mapping[str, Any], key: str, ctx: str) -> int:
    value = _get_int(d, key, required=True, ctx=ctx)
    if value is None:  # pragma: no cover - _get_int wirft bereits
        raise UsageShapeError(f"{ctx}: Pflichtfeld {key!r} fehlt")
    return value


def _opt(d: Mapping[str, Any], key: str, ctx: str) -> int:
    value = _get_int(d, key, required=False, ctx=ctx)
    return 0 if value is None else value


def _label(d: Mapping[str, Any], key: str, ctx: str) -> str | None:
    """Liest einen optionalen Text (Tarif, Modus, Ort) und schreibt ihn klein."""
    value = d.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise UsageShapeError(f"{ctx}: {key!r} muss ein nicht-leerer Text sein, ist {value!r}")
    return value.strip().lower()


def _sub(d: Mapping[str, Any], key: str, ctx: str) -> Mapping[str, Any]:
    value = d.get(key)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise UsageShapeError(f"{ctx}: {key!r} muss ein Objekt sein, ist {type(value).__name__}")
    return value


class _Problems:
    """Sammelt Widersprüche: im strikten Modus Fehler, sonst Warnungen."""

    def __init__(self, strict: bool, ctx: str) -> None:
        self.strict = strict
        self.ctx = ctx
        self.warnings: list[str] = []

    def violation(self, message: str) -> None:
        if self.strict:
            raise UsageShapeError(f"{self.ctx}: {message}")
        self.warnings.append(message)

    def note(self, message: str) -> None:
        self.warnings.append(message)


def _unknown_cache_keys(d: Mapping[str, Any], known: frozenset[str], problems: _Problems) -> None:
    for key in sorted(d):
        if key not in known and "cache" in key.lower():
            problems.note(
                f"unbekanntes Cache-Feld {key!r} ignoriert; Kosten können zu hoch ausfallen"
            )


def _split_inclusive(
    total_in: int, cached: int, write: int, problems: _Problems, label: str
) -> tuple[int, int, int]:
    """Zerlegt eine inklusive Input-Summe; Teilmengen dürfen sie nicht übersteigen."""
    if cached + write > total_in:
        problems.violation(
            f"Cache-Token ({cached} gelesen + {write} geschrieben) > {label} ({total_in})"
        )
        # Nicht-strikt: Cache-Angaben wie geliefert übernehmen, kein ungecachter Rest.
        return 0, cached, write
    return total_in - cached - write, cached, write


def _split_reasoning(
    total_out: int, reasoning: int, problems: _Problems, label: str
) -> tuple[int, int]:
    if reasoning > total_out:
        problems.violation(f"Reasoning-Token ({reasoning}) > {label} ({total_out})")
        return 0, reasoning
    return total_out - reasoning, reasoning


def _check_total(
    d: Mapping[str, Any], key: str, expected: int, formula: str, problems: _Problems
) -> None:
    total = _get_int(d, key, required=False, ctx=problems.ctx)
    if total is not None and total != expected:
        problems.violation(f"{key}={total} passt nicht zu {formula}={expected}")


# ---------------------------------------------------------------------------
# Formate
# ---------------------------------------------------------------------------

_OPENAI_TTL_KEYS = {"ttl_30m_tokens": "30m", "ttl_12h_tokens": "12h"}


def _openai_ttl(details: Mapping[str, Any], write: int, problems: _Problems) -> dict[str, int]:
    ttl_raw = _sub(details, "cache_write_tokens_details", problems.ctx)
    ttl = {
        label: v
        for key, label in _OPENAI_TTL_KEYS.items()
        if (v := _opt(ttl_raw, key, problems.ctx)) > 0
    }
    if ttl and sum(ttl.values()) != write:
        problems.violation(
            f"cache_write_tokens_details summiert zu {sum(ttl.values())}, "
            f"cache_write_tokens ist {write}"
        )
        return {}
    return ttl


def _openai_chat(u: Mapping[str, Any], strict: bool) -> Usage:
    p = _Problems(strict, "OpenAI-Chat-Usage")
    prompt = _req(u, "prompt_tokens", p.ctx)
    completion = _get_int(u, "completion_tokens", required=False, ctx=p.ctx)
    if completion is None:
        # Embeddings liefern nur prompt_tokens und total_tokens. Ohne diesen
        # Nachweis wäre ein fehlendes completion_tokens eine stille Null.
        total = _get_int(u, "total_tokens", required=False, ctx=p.ctx)
        if total != prompt:
            raise UsageShapeError(
                f"{p.ctx}: completion_tokens fehlt und total_tokens ({total}) "
                f"belegt keine reine Eingabe (prompt_tokens={prompt})"
            )
        completion = 0
    ptd = _sub(u, "prompt_tokens_details", p.ctx)
    ctd = _sub(u, "completion_tokens_details", p.ctx)
    cached = _opt(ptd, "cached_tokens", p.ctx)
    write = _opt(ptd, "cache_write_tokens", p.ctx)
    reasoning = _opt(ctd, "reasoning_tokens", p.ctx)
    _check_total(u, "total_tokens", prompt + completion, "prompt_tokens+completion_tokens", p)
    uncached, cached, write = _split_inclusive(prompt, cached, write, p, "prompt_tokens")
    output, reasoning = _split_reasoning(completion, reasoning, p, "completion_tokens")
    _unknown_cache_keys(u, frozenset(), p)
    _unknown_cache_keys(
        ptd, frozenset({"cached_tokens", "cache_write_tokens", "cache_write_tokens_details"}), p
    )
    return Usage(
        format=UsageFormat.OPENAI_CHAT,
        input_uncached=uncached,
        cache_read=cached,
        cache_write=write,
        cache_write_by_ttl=_openai_ttl(ptd, write, p),
        output=output,
        reasoning=reasoning,
        audio_input=_opt(ptd, "audio_tokens", p.ctx),
        audio_output=_opt(ctd, "audio_tokens", p.ctx),
        service_tier=_label(u, "service_tier", p.ctx),
        warnings=tuple(p.warnings),
    )


def _openai_responses(u: Mapping[str, Any], strict: bool) -> Usage:
    p = _Problems(strict, "OpenAI-Responses-Usage")
    inp = _req(u, "input_tokens", p.ctx)
    out = _req(u, "output_tokens", p.ctx)
    itd = _sub(u, "input_tokens_details", p.ctx)
    otd = _sub(u, "output_tokens_details", p.ctx)
    cached = _opt(itd, "cached_tokens", p.ctx)
    write = _opt(itd, "cache_write_tokens", p.ctx)
    reasoning = _opt(otd, "reasoning_tokens", p.ctx)
    _check_total(u, "total_tokens", inp + out, "input_tokens+output_tokens", p)
    uncached, cached, write = _split_inclusive(inp, cached, write, p, "input_tokens")
    output, reasoning = _split_reasoning(out, reasoning, p, "output_tokens")
    _unknown_cache_keys(
        itd, frozenset({"cached_tokens", "cache_write_tokens", "cache_write_tokens_details"}), p
    )
    return Usage(
        format=UsageFormat.OPENAI_RESPONSES,
        input_uncached=uncached,
        cache_read=cached,
        cache_write=write,
        cache_write_by_ttl=_openai_ttl(itd, write, p),
        output=output,
        reasoning=reasoning,
        service_tier=_label(u, "service_tier", p.ctx),
        warnings=tuple(p.warnings),
    )


_ANTHROPIC_TTL_KEYS = {"ephemeral_5m_input_tokens": "5m", "ephemeral_1h_input_tokens": "1h"}
_ANTHROPIC_KNOWN = frozenset(
    {
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
        "cache_creation",
        "output_tokens_details",
        "server_tool_use",
        "service_tier",
        "inference_geo",
        "speed",
        "iterations",
    }
)


def _anthropic(u: Mapping[str, Any], strict: bool) -> Usage:
    p = _Problems(strict, "Anthropic-Usage")
    # input_tokens ist exklusiv: Gesamteingabe = input_tokens
    # + cache_creation_input_tokens + cache_read_input_tokens.
    uncached = _req(u, "input_tokens", p.ctx)
    out = _req(u, "output_tokens", p.ctx)
    read = _opt(u, "cache_read_input_tokens", p.ctx)
    write_total = _get_int(u, "cache_creation_input_tokens", required=False, ctx=p.ctx)
    breakdown = _sub(u, "cache_creation", p.ctx)
    ttl = {
        label: v
        for key, label in _ANTHROPIC_TTL_KEYS.items()
        if (v := _opt(breakdown, key, p.ctx)) > 0
    }
    if write_total is None:
        write_total = sum(ttl.values())
    elif ttl and sum(ttl.values()) != write_total:
        p.violation(
            f"cache_creation summiert zu {sum(ttl.values())}, "
            f"cache_creation_input_tokens ist {write_total}"
        )
        ttl = {}
    thinking = _opt(_sub(u, "output_tokens_details", p.ctx), "thinking_tokens", p.ctx)
    output, reasoning = _split_reasoning(out, thinking, p, "output_tokens")
    tools = _sub(u, "server_tool_use", p.ctx)
    units = {k: v for k in sorted(tools) if (v := _opt(tools, k, p.ctx)) > 0}
    iterations = u.get("iterations")
    if isinstance(iterations, list):
        compaction = [
            it for it in iterations if isinstance(it, Mapping) and it.get("type") == "compaction"
        ]
        if compaction:
            p.violation(
                f"{len(compaction)} compaction-Iteration(en): deren Token sind laut SDK "
                "nicht in der Top-Level-Usage enthalten; Abrechnung nicht verifiziert"
            )
    _unknown_cache_keys(u, _ANTHROPIC_KNOWN, p)
    return Usage(
        format=UsageFormat.ANTHROPIC,
        input_uncached=uncached,
        cache_read=read,
        cache_write=write_total,
        cache_write_by_ttl=ttl,
        output=output,
        reasoning=reasoning,
        request_units=units,
        service_tier=_label(u, "service_tier", p.ctx),
        speed=_label(u, "speed", p.ctx),
        inference_geo=_label(u, "inference_geo", p.ctx),
        warnings=tuple(p.warnings),
    )


_GEMINI_KEYS = {
    "prompt": ("promptTokenCount", "prompt_token_count"),
    "cached": ("cachedContentTokenCount", "cached_content_token_count"),
    "candidates": ("candidatesTokenCount", "candidates_token_count"),
    "thoughts": ("thoughtsTokenCount", "thoughts_token_count"),
    "tool": ("toolUsePromptTokenCount", "tool_use_prompt_token_count"),
    "total": ("totalTokenCount", "total_token_count"),
    "details": ("promptTokensDetails", "prompt_tokens_details"),
    "tier": ("serviceTier", "service_tier"),
}


def _gemini_key(u: Mapping[str, Any], name: str) -> str:
    camel, snake = _GEMINI_KEYS[name]
    return snake if snake in u and camel not in u else camel


def _gemini(u: Mapping[str, Any], strict: bool) -> Usage:
    p = _Problems(strict, "Gemini-usageMetadata")
    prompt = _req(u, _gemini_key(u, "prompt"), p.ctx)
    cached = _opt(u, _gemini_key(u, "cached"), p.ctx)
    thoughts = _opt(u, _gemini_key(u, "thoughts"), p.ctx)
    tool = _opt(u, _gemini_key(u, "tool"), p.ctx)
    total = _get_int(u, _gemini_key(u, "total"), required=False, ctx=p.ctx)
    candidates = _get_int(u, _gemini_key(u, "candidates"), required=False, ctx=p.ctx)
    if candidates is None:
        if total is None:
            raise UsageShapeError(
                f"{p.ctx}: candidatesTokenCount und totalTokenCount fehlen; "
                "Ausgabe-Token nicht bestimmbar"
            )
        candidates = total - prompt - tool - thoughts
        if candidates < 0:
            raise UsageShapeError(f"{p.ctx}: totalTokenCount kleiner als die Eingabe-Felder")
        p.note(f"candidatesTokenCount fehlt, aus totalTokenCount abgeleitet ({candidates})")
    elif total is not None:
        expected = prompt + tool + thoughts + candidates
        if total != expected:
            hint = ""
            if thoughts == 0 and total > expected:
                hint = " (thoughtsTokenCount fehlt vermutlich; Thinking-Token wären unterzählt)"
            p.violation(
                f"totalTokenCount={total} passt nicht zu prompt+toolUse+thoughts+candidates"
                f"={expected}{hint}"
            )
    if cached > prompt:
        p.violation(f"cachedContentTokenCount ({cached}) > promptTokenCount ({prompt})")
        cached = prompt
    audio = 0
    details = u.get(_gemini_key(u, "details"))
    if isinstance(details, list):
        for entry in details:
            if isinstance(entry, Mapping) and entry.get("modality") == "AUDIO":
                audio += _opt(entry, "tokenCount", p.ctx) or _opt(entry, "token_count", p.ctx)
    # Annahme: toolUsePromptTokenCount wird wie normale Eingabe abgerechnet.
    return Usage(
        format=UsageFormat.GEMINI,
        input_uncached=prompt - cached + tool,
        cache_read=cached,
        output=candidates,
        reasoning=thoughts,
        audio_input=audio,
        service_tier=_label(u, _gemini_key(u, "tier"), p.ctx),
        warnings=tuple(p.warnings),
    )


def _ollama(u: Mapping[str, Any], strict: bool) -> Usage:
    p = _Problems(strict, "Ollama-Usage")
    prompt = _req(u, "prompt_eval_count", p.ctx)
    cached = _opt(u, "prompt_eval_cached_count", p.ctx)
    out = _req(u, "eval_count", p.ctx)
    uncached, cached, _ = _split_inclusive(prompt, cached, 0, p, "prompt_eval_count")
    return Usage(
        format=UsageFormat.OLLAMA,
        input_uncached=uncached,
        cache_read=cached,
        output=out,
        warnings=tuple(p.warnings),
    )


_HANDLERS = {
    UsageFormat.OPENAI_CHAT: _openai_chat,
    UsageFormat.OPENAI_RESPONSES: _openai_responses,
    UsageFormat.ANTHROPIC: _anthropic,
    UsageFormat.GEMINI: _gemini,
    UsageFormat.OLLAMA: _ollama,
}


# ---------------------------------------------------------------------------
# Erkennung
# ---------------------------------------------------------------------------


def _unwrap(payload: Mapping[str, Any]) -> tuple[Mapping[str, Any], UsageFormat | None]:
    """Akzeptiert eine ganze API-Antwort oder nur das Usage-Objekt.

    OpenAI meldet `service_tier` auf Ebene der Antwort, nicht in `usage`;
    dieser Wert wird in das Usage-Objekt übernommen.
    """
    if "usageMetadata" in payload or "usage_metadata" in payload:
        inner = payload.get("usageMetadata", payload.get("usage_metadata"))
        if not isinstance(inner, Mapping):
            raise UsageShapeError("usageMetadata ist kein Objekt")
        return inner, UsageFormat.GEMINI
    if "usage" in payload and isinstance(payload["usage"], Mapping):
        hint: UsageFormat | None = None
        obj = payload.get("object")
        if obj == "chat.completion":
            hint = UsageFormat.OPENAI_CHAT
        elif obj == "response":
            hint = UsageFormat.OPENAI_RESPONSES
        elif payload.get("type") == "message":
            hint = UsageFormat.ANTHROPIC
        inner = payload["usage"]
        if "service_tier" in payload and "service_tier" not in inner:
            inner = {**inner, "service_tier": payload["service_tier"]}
        return inner, hint
    return payload, None


def _detect_bare(u: Mapping[str, Any]) -> UsageFormat:
    keys = set(u)
    # Nur Gemini-eigene Zählfelder; "prompt_tokens_details" gibt es auch bei OpenAI.
    gemini_only = {
        k for name, pair in _GEMINI_KEYS.items() if name not in ("details", "tier") for k in pair
    }
    if keys & gemini_only:
        return UsageFormat.GEMINI
    if keys & {"prompt_eval_count", "eval_count"}:
        return UsageFormat.OLLAMA
    if keys & {"cache_read_input_tokens", "cache_creation_input_tokens", "cache_creation"}:
        return UsageFormat.ANTHROPIC
    otd = u.get("output_tokens_details")
    if isinstance(otd, Mapping) and "thinking_tokens" in otd:
        return UsageFormat.ANTHROPIC
    if "input_tokens" in keys and keys & {"input_tokens_details", "output_tokens_details"}:
        return UsageFormat.OPENAI_RESPONSES
    if "prompt_tokens" in keys:
        return UsageFormat.OPENAI_CHAT
    if {"input_tokens", "output_tokens"} <= keys:
        raise UsageShapeError(
            "Mehrdeutige Usage {input_tokens, output_tokens} ohne Detailfelder: "
            "Anthropic (exklusiv) oder OpenAI Responses (inklusiv)? "
            "Format explizit angeben, z. B. format='anthropic'."
        )
    raise UsageShapeError(f"Unbekannte Usage-Struktur mit Feldern {sorted(keys)}")


def detect_format(payload: Mapping[str, Any]) -> UsageFormat:
    """Erkennt das Format anhand eindeutiger Felder; mehrdeutig ist ein Fehler."""
    if not isinstance(payload, Mapping):
        raise UsageShapeError(f"Usage muss ein Objekt sein, ist {type(payload).__name__}")
    inner, hint = _unwrap(payload)
    return hint if hint is not None else _detect_bare(inner)


def _resolve_format(fmt: UsageFormat | str) -> UsageFormat:
    if isinstance(fmt, UsageFormat):
        return fmt
    try:
        return FORMAT_ALIASES[fmt.lower()]
    except KeyError:
        raise UsageShapeError(
            f"Unbekanntes Format {fmt!r}; bekannt: {', '.join(sorted(FORMAT_ALIASES))}"
        ) from None


def normalize_usage(
    payload: Mapping[str, Any], *, format: UsageFormat | str | None = None, strict: bool = True
) -> Usage:
    """Normalisiert eine Anbieter-Usage (oder ganze Antwort) in exklusive Buckets.

    Args:
        payload: Usage-Objekt oder vollständige API-Antwort als `dict`.
        format: Format explizit setzen (empfohlen) oder `None` für Erkennung.
            Aliase: ``mistral``, ``vllm`` und ``ollama-openai`` stehen für das
            OpenAI-Chat-Format.
        strict: Widersprüche (z. B. Cache > Input, Summen passen nicht) lösen
            `UsageShapeError` aus. Mit ``False`` werden sie als Warnung im
            Ergebnis vermerkt.
    """
    if not isinstance(payload, Mapping):
        raise UsageShapeError(f"Usage muss ein Objekt sein, ist {type(payload).__name__}")
    inner, hint = _unwrap(payload)
    resolved = _resolve_format(format) if format is not None else (hint or _detect_bare(inner))
    return _HANDLERS[resolved](inner, strict)
