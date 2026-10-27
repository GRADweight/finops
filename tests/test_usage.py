"""Usage-Normalisierung für reale Anbieterformate (Fixtures mit Quelle)."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fixtures.provider_usage import (
    ANTHROPIC_CACHE_TTL,
    ANTHROPIC_THINKING,
    FIXTURES,
    GEMINI_THOUGHTS,
    OLLAMA_NATIVE,
    OPENAI_CHAT_DOC,
    OPENAI_RESPONSES_CACHE_WRITE,
    OPENAI_RESPONSES_CACHE_WRITE_EXCERPT,
)
from gradweight_finops import Usage, UsageFormat, UsageShapeError, detect_format, normalize_usage


@pytest.mark.parametrize(
    ("name", "payload", "fmt", "expected"), FIXTURES, ids=[f[0] for f in FIXTURES]
)
def test_fixture_buckets(
    name: str, payload: dict[str, Any], fmt: str | None, expected: tuple[int, ...]
) -> None:
    u = normalize_usage(payload, format=fmt)
    assert (u.input_uncached, u.cache_read, u.cache_write, u.output, u.reasoning) == expected
    assert u.warnings == ()


@pytest.mark.parametrize(
    ("payload", "fmt"),
    [
        (OPENAI_CHAT_DOC, UsageFormat.OPENAI_CHAT),
        ({"object": "chat.completion", "usage": OPENAI_CHAT_DOC}, UsageFormat.OPENAI_CHAT),
        (
            {"object": "response", "usage": OPENAI_RESPONSES_CACHE_WRITE},
            UsageFormat.OPENAI_RESPONSES,
        ),
        (OPENAI_RESPONSES_CACHE_WRITE, UsageFormat.OPENAI_RESPONSES),
        (
            {"type": "message", "usage": {"input_tokens": 1, "output_tokens": 2}},
            UsageFormat.ANTHROPIC,
        ),
        (ANTHROPIC_CACHE_TTL, UsageFormat.ANTHROPIC),
        (
            {
                "input_tokens": 3,
                "output_tokens": 4,
                "output_tokens_details": {"thinking_tokens": 1},
            },
            UsageFormat.ANTHROPIC,
        ),
        (GEMINI_THOUGHTS, UsageFormat.GEMINI),
        ({"usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1}}, UsageFormat.GEMINI),
        (OLLAMA_NATIVE, UsageFormat.OLLAMA),
    ],
)
def test_detect_format(payload: dict[str, Any], fmt: UsageFormat) -> None:
    assert detect_format(payload) is fmt


def test_openai_chat_zero_bug_is_fixed() -> None:
    # Früher: {prompt_tokens, completion_tokens} ergab still überall 0.
    u = normalize_usage({"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200})
    assert (u.input_uncached, u.output) == (1000, 200)


def test_anthropic_input_is_exclusive_of_cache() -> None:
    # Früher: cache_read wurde vom exklusiven input_tokens abgezogen (Unterzählung)
    # und cache_creation ignoriert.
    u = normalize_usage(
        {
            "input_tokens": 100,
            "cache_read_input_tokens": 900,
            "cache_creation_input_tokens": 50,
            "output_tokens": 20,
        }
    )
    assert (u.input_uncached, u.cache_read, u.cache_write) == (100, 900, 50)
    assert u.total_input == 1050


def test_anthropic_ttl_breakdown_and_units() -> None:
    u = normalize_usage(ANTHROPIC_CACHE_TTL)
    assert dict(u.cache_write_by_ttl) == {"5m": 1, "1h": 2}
    t = normalize_usage(ANTHROPIC_THINKING)
    assert dict(t.request_units) == {"web_search_requests": 2}
    assert t.total_output == 3000


def test_openai_cache_write_ttl() -> None:
    u = normalize_usage(OPENAI_RESPONSES_CACHE_WRITE)
    assert dict(u.cache_write_by_ttl) == {"30m": 3000, "12h": 4000}


def test_doc_excerpt_without_output_is_rejected() -> None:
    with pytest.raises(UsageShapeError, match="output_tokens"):
        normalize_usage(OPENAI_RESPONSES_CACHE_WRITE_EXCERPT)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"foo": 1}, "Unbekannte Usage-Struktur"),
        ({}, "Unbekannte Usage-Struktur"),
        ({"input_tokens": 1, "output_tokens": 2}, "Mehrdeutige"),
        ({"prompt_tokens": 10}, "completion_tokens fehlt"),
        ({"prompt_tokens": -1, "completion_tokens": 1}, "negativ"),
        ({"prompt_tokens": 1.5, "completion_tokens": 1}, "ganze Zahl"),
        ({"prompt_tokens": True, "completion_tokens": 1}, "ganze Zahl"),
        ({"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 12}, "total_tokens=12"),
        (
            {
                "prompt_tokens": 10,
                "completion_tokens": 1,
                "prompt_tokens_details": {"cached_tokens": 11},
            },
            "Cache-Token",
        ),
        (
            {
                "prompt_tokens": 10,
                "completion_tokens": 1,
                "completion_tokens_details": {"reasoning_tokens": 2},
            },
            "Reasoning",
        ),
        ({"prompt_tokens": 10, "completion_tokens": 1, "prompt_tokens_details": 3}, "Objekt"),
        (
            {
                "input_tokens": 5,
                "output_tokens": 1,
                "cache_creation_input_tokens": 3,
                "cache_creation": {"ephemeral_5m_input_tokens": 1, "ephemeral_1h_input_tokens": 1},
            },
            "cache_creation summiert",
        ),
        (
            {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 25},
            "thoughtsTokenCount fehlt",
        ),
        ({"promptTokenCount": 10}, "candidatesTokenCount und totalTokenCount fehlen"),
        ({"promptTokenCount": 10, "totalTokenCount": 5}, "kleiner"),
        ({"prompt_eval_count": 3}, "eval_count"),
        ({"usageMetadata": 5}, "kein Objekt"),
    ],
)
def test_bad_shapes_raise(payload: dict[str, Any], message: str) -> None:
    with pytest.raises(UsageShapeError, match=message):
        normalize_usage(payload)


def test_non_mapping_rejected() -> None:
    with pytest.raises(UsageShapeError):
        normalize_usage([1, 2])  # type: ignore[arg-type]
    with pytest.raises(UsageShapeError):
        detect_format("x")  # type: ignore[arg-type]


def test_unknown_format_alias() -> None:
    with pytest.raises(UsageShapeError, match="Unbekanntes Format"):
        normalize_usage(OPENAI_CHAT_DOC, format="cohere")


def test_explicit_format_overrides_detection() -> None:
    u = normalize_usage({"input_tokens": 7, "output_tokens": 3}, format="anthropic")
    assert u.format is UsageFormat.ANTHROPIC and u.input_uncached == 7


def test_lenient_mode_records_warnings() -> None:
    u = normalize_usage(
        {
            "prompt_tokens": 10,
            "completion_tokens": 1,
            "total_tokens": 99,
            "prompt_tokens_details": {"cached_tokens": 30},
        },
        strict=False,
    )
    assert u.input_uncached == 0 and u.cache_read == 30
    assert len(u.warnings) == 2


def test_lenient_reasoning_and_ttl_mismatch() -> None:
    u = normalize_usage(
        {
            "input_tokens": 10,
            "output_tokens": 1,
            "output_tokens_details": {"reasoning_tokens": 5},
            "input_tokens_details": {
                "cache_write_tokens": 4,
                "cache_write_tokens_details": {"ttl_30m_tokens": 1},
            },
        },
        strict=False,
    )
    assert u.reasoning == 5 and u.output == 0
    assert u.cache_write == 4 and dict(u.cache_write_by_ttl) == {}
    a = normalize_usage(
        {
            "input_tokens": 5,
            "output_tokens": 1,
            "cache_creation_input_tokens": 3,
            "cache_creation": {"ephemeral_5m_input_tokens": 1},
        },
        strict=False,
    )
    assert a.cache_write == 3 and dict(a.cache_write_by_ttl) == {}
    g = normalize_usage(
        {"promptTokenCount": 10, "cachedContentTokenCount": 12, "candidatesTokenCount": 1},
        strict=False,
    )
    assert g.cache_read == 10 and g.input_uncached == 0


def test_unknown_cache_field_is_warned() -> None:
    u = normalize_usage({"prompt_tokens": 10, "completion_tokens": 1, "num_cached_tokens": 4})
    assert any("num_cached_tokens" in w for w in u.warnings)
    assert u.input_uncached == 10


def test_anthropic_compaction_iterations() -> None:
    payload = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "iterations": [{"type": "compaction", "input_tokens": 100, "output_tokens": 20}],
    }
    with pytest.raises(UsageShapeError, match="compaction"):
        normalize_usage(payload)
    u = normalize_usage(payload, strict=False)
    assert any("compaction" in w for w in u.warnings)


def test_embedding_usage_without_completion() -> None:
    u = normalize_usage({"prompt_tokens": 8, "total_tokens": 8}, format="openai_chat")
    assert (u.input_uncached, u.output) == (8, 0)


def test_gemini_missing_candidates_derived_from_total() -> None:
    u = normalize_usage({"promptTokenCount": 10, "thoughtsTokenCount": 2, "totalTokenCount": 15})
    assert u.output == 3 and u.warnings


def test_gemini_audio_and_openai_audio_reported() -> None:
    g = normalize_usage(
        {
            "promptTokenCount": 10,
            "candidatesTokenCount": 1,
            "promptTokensDetails": [
                {"modality": "AUDIO", "tokenCount": 6},
                {"modality": "TEXT", "tokenCount": 4},
            ],
        }
    )
    assert g.audio_input == 6
    o = normalize_usage(
        {
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "prompt_tokens_details": {"audio_tokens": 3},
            "completion_tokens_details": {"audio_tokens": 2},
        }
    )
    assert (o.audio_input, o.audio_output) == (3, 2)


def test_usage_dataclass_validation() -> None:
    with pytest.raises(UsageShapeError):
        Usage(format=UsageFormat.OPENAI_CHAT, input_uncached=-1)
    with pytest.raises(UsageShapeError):
        Usage(
            format=UsageFormat.OPENAI_CHAT,
            input_uncached=1,
            cache_write=2,
            cache_write_by_ttl={"5m": 1},
        )
    assert Usage(format=UsageFormat.OLLAMA, input_uncached=1, output=2, reasoning=3).total == 6
    d = Usage(format=UsageFormat.OLLAMA, input_uncached=1, output=2).to_dict()
    assert d["format"] == "ollama" and d["total_input"] == 1 and d["total_output"] == 2


# --- Eigenschaften (hypothesis) -------------------------------------------------

counts = st.integers(min_value=0, max_value=10**9)


@given(prompt=counts, cached=counts, write=counts, completion=counts, reasoning=counts)
def test_openai_inclusive_property(
    prompt: int, cached: int, write: int, completion: int, reasoning: int
) -> None:
    """Inklusive Formate: Summe der Buckets = gemeldete Gesamtsumme, nie negativ."""
    if cached + write > prompt or reasoning > completion:
        return
    u = normalize_usage(
        {
            "input_tokens": prompt,
            "output_tokens": completion,
            "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": write},
            "output_tokens_details": {"reasoning_tokens": reasoning},
            "total_tokens": prompt + completion,
        }
    )
    assert u.total_input == prompt
    assert u.total_output == completion
    assert min(u.input_uncached, u.output) >= 0


@given(inp=counts, read=counts, write=counts, out=counts)
def test_anthropic_exclusive_property(inp: int, read: int, write: int, out: int) -> None:
    """Exklusives Format: Gesamteingabe = input + cache_read + cache_creation."""
    u = normalize_usage(
        {
            "input_tokens": inp,
            "cache_read_input_tokens": read,
            "cache_creation_input_tokens": write,
            "output_tokens": out,
        }
    )
    assert u.total_input == inp + read + write
    assert u.input_uncached == inp


@given(prompt=counts, cached=counts, cand=counts, thoughts=counts, tool=counts)
def test_gemini_property(prompt: int, cached: int, cand: int, thoughts: int, tool: int) -> None:
    if cached > prompt:
        return
    u = normalize_usage(
        {
            "promptTokenCount": prompt,
            "cachedContentTokenCount": cached,
            "candidatesTokenCount": cand,
            "thoughtsTokenCount": thoughts,
            "toolUsePromptTokenCount": tool,
            "totalTokenCount": prompt + cand + thoughts + tool,
        }
    )
    assert u.total_input == prompt + tool
    assert u.total_output == cand + thoughts


def test_tariff_mode_and_location_are_recorded() -> None:
    a = normalize_usage(
        {
            "input_tokens": 1,
            "output_tokens": 1,
            "cache_read_input_tokens": 0,
            "service_tier": "Batch",
            "speed": "fast",
            "inference_geo": "US",
        }
    )
    assert (a.service_tier, a.speed, a.inference_geo) == ("batch", "fast", "us")
    # OpenAI: service_tier steht in der Antwort, nicht in usage.
    o = normalize_usage(
        {"object": "chat.completion", "service_tier": "flex", "usage": OPENAI_CHAT_DOC}
    )
    assert o.service_tier == "flex"
    assert normalize_usage(OPENAI_CHAT_DOC).service_tier is None
    g = normalize_usage(
        {
            "usageMetadata": {
                "promptTokenCount": 1,
                "candidatesTokenCount": 1,
                "serviceTier": "PRIORITY",
            }
        }
    )
    assert g.service_tier == "priority"
    m = normalize_usage(
        {"prompt_tokens": 1, "completion_tokens": 1, "service_tier": "priority"}, format="mistral"
    )
    assert m.service_tier == "priority"
    with pytest.raises(UsageShapeError, match="Text"):
        normalize_usage(
            {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 0, "speed": 2}
        )
