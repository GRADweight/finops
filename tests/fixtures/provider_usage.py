"""Usage-Fixtures realer Anbieterformate mit Quelle.

«wörtlich» = unverändert aus der genannten Quelle übernommen.
«konstruiert» = Werte selbst gewählt, Feldnamen und Semantik aus der Quelle;
nur dort, wo die Quelle kein Beispiel mit den nötigen Feldern zeigt.
Alle Quellen am 26.10.2026 geprüft.

Jede Fixture: (Name, Usage-Payload, Format oder None für Erkennung, erwartete Buckets).
"""

from __future__ import annotations

from typing import Any

# --- OpenAI Chat Completions ----------------------------------------------------
# wörtlich: Beispielantwort «Default» unter
# https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create
# (identisch in https://github.com/openai/openai-openapi, openapi.yaml, Commit 0597e6f).
OPENAI_CHAT_DOC = {
    "prompt_tokens": 19,
    "completion_tokens": 10,
    "total_tokens": 29,
    "prompt_tokens_details": {"cached_tokens": 0, "audio_tokens": 0},
    "completion_tokens_details": {
        "reasoning_tokens": 0,
        "audio_tokens": 0,
        "accepted_prediction_tokens": 0,
        "rejected_prediction_tokens": 0,
    },
}

# konstruiert nach dem Schema CompletionUsage (openapi.yaml, Commit 0597e6f):
# cached_tokens ist Teil von prompt_tokens, reasoning_tokens Teil von
# completion_tokens («like reasoning tokens, these tokens are still counted in
# the total completion tokens»).
OPENAI_CHAT_CACHED_REASONING = {
    "prompt_tokens": 2000,
    "completion_tokens": 900,
    "total_tokens": 2900,
    "prompt_tokens_details": {"cached_tokens": 1536, "audio_tokens": 0},
    "completion_tokens_details": {"reasoning_tokens": 640, "audio_tokens": 0},
}

# --- OpenAI Responses API -------------------------------------------------------
# wörtlich: https://developers.openai.com/api/docs/guides/reasoning (usage-Beispiel).
OPENAI_RESPONSES_REASONING = {
    "input_tokens": 75,
    "input_tokens_details": {"cached_tokens": 0},
    "output_tokens": 1186,
    "output_tokens_details": {"reasoning_tokens": 1024},
    "total_tokens": 1261,
}

# wörtlich: Batch-Objekt-Beispiel in openapi.yaml (Commit 0597e6f), Feld "usage".
OPENAI_BATCH_USAGE = {
    "input_tokens": 1500,
    "input_tokens_details": {"cached_tokens": 1024},
    "output_tokens": 500,
    "output_tokens_details": {"reasoning_tokens": 300},
    "total_tokens": 2000,
}

# wörtlich (Ausschnitt): https://developers.openai.com/api/docs/guides/prompt-caching
# «1,000 input tokens are ordinary input: 12000 - 4000 - 7000». Die Quelle zeigt
# nur den Input-Teil; ohne output_tokens muss die Normalisierung ablehnen.
OPENAI_RESPONSES_CACHE_WRITE_EXCERPT = {
    "usage": {
        "input_tokens": 12000,
        "input_tokens_details": {
            "cached_tokens": 4000,
            "cache_write_tokens": 7000,
            "cache_write_tokens_details": {"ttl_30m_tokens": 3000, "ttl_12h_tokens": 4000},
        },
    }
}

# Derselbe Ausschnitt, ergänzt um den Output-Teil (output_tokens=0).
OPENAI_RESPONSES_CACHE_WRITE = {
    "input_tokens": 12000,
    "input_tokens_details": {
        "cached_tokens": 4000,
        "cache_write_tokens": 7000,
        "cache_write_tokens_details": {"ttl_30m_tokens": 3000, "ttl_12h_tokens": 4000},
    },
    "output_tokens": 0,
    "output_tokens_details": {"reasoning_tokens": 0},
    "total_tokens": 12000,
}

# --- Anthropic Messages ---------------------------------------------------------
# Semantik: «Total input tokens in a request is the summation of `input_tokens`,
# `cache_creation_input_tokens`, and `cache_read_input_tokens`» (Docstring von
# Message.usage im offiziellen SDK https://github.com/anthropics/anthropic-sdk-python,
# src/anthropic/types/message.py, Commit 202db72; generiert aus der API-Referenz
# https://docs.claude.com/en/api/messages).
#
# wörtlich: aufgezeichnete API-Antwort im offiziellen SDK,
# tests/lib/tools/test_runners.py (Commit 202db72), Modell claude-haiku-4-5-20251001.
ANTHROPIC_RECORDED = {
    "input_tokens": 656,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
    "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0},
    "output_tokens": 74,
    "service_tier": "standard",
}

# wörtlich: offizielles SDK, tests/test_open_telemetry.py (Commit 202db72), MESSAGE["usage"].
ANTHROPIC_CACHE_TTL = {
    "input_tokens": 10,
    "output_tokens": 5,
    "cache_read_input_tokens": 2,
    "cache_creation_input_tokens": 3,
    "cache_creation": {"ephemeral_5m_input_tokens": 1, "ephemeral_1h_input_tokens": 2},
    "service_tier": "standard",
}

# konstruiert nach src/anthropic/types/output_tokens_details.py (Commit 202db72):
# «`output_tokens` remains the inclusive, authoritative total used for billing»;
# thinking_tokens «Always ≤ `output_tokens`».
ANTHROPIC_THINKING = {
    "input_tokens": 1200,
    "cache_read_input_tokens": 50000,
    "cache_creation_input_tokens": 0,
    "output_tokens": 3000,
    "output_tokens_details": {"thinking_tokens": 2200},
    "server_tool_use": {"web_search_requests": 2, "web_fetch_requests": 0},
}

# --- Google Gemini --------------------------------------------------------------
# Semantik: https://ai.google.dev/api/generate-content#UsageMetadata
# promptTokenCount «includes the number of tokens in the cached content»;
# totalTokenCount = prompt + tool-use prompt + thoughts + candidates.
#
# wörtlich (Python-SDK-Namen): offizielles SDK https://github.com/googleapis/python-genai,
# google/genai/tests/chats/test_continuation_token.py (Commit cb1408b), hop1 usage_metadata.
GEMINI_THOUGHTS = {
    "prompt_token_count": 10,
    "candidates_token_count": 32768,
    "thoughts_token_count": 500,
    "total_token_count": 33278,
}

# wörtlich (Python-SDK-Namen), gleiche Datei, Antwort mit cached_content_token_count.
GEMINI_CACHED = {
    "prompt_token_count": 24,
    "cached_content_token_count": 10,
    "candidates_token_count": 32768,
    "thoughts_token_count": 400,
    "total_token_count": 33192,
}

# konstruiert: REST-Feldnamen (camelCase) laut UsageMetadata-Referenz, als ganze Antwort.
GEMINI_REST_RESPONSE = {
    "candidates": [],
    "usageMetadata": {
        "promptTokenCount": 5000,
        "cachedContentTokenCount": 4096,
        "candidatesTokenCount": 300,
        "thoughtsTokenCount": 700,
        "toolUsePromptTokenCount": 120,
        "totalTokenCount": 6120,
    },
}

# --- Mistral (OpenAI-kompatibel) ------------------------------------------------
# wörtlich: offizielles SDK https://github.com/mistralai/client-python,
# src/mistralai/extra/tests/test_otel_tracing.py (Commit 89da0f8).
MISTRAL_CACHED = {
    "prompt_tokens": 20,
    "completion_tokens": 5,
    "total_tokens": 25,
    "prompt_tokens_details": {"cached_tokens": 12},
}

# --- vLLM (OpenAI-kompatibel) ---------------------------------------------------
# konstruiert nach UsageInfo/PromptTokenUsageInfo in
# https://github.com/vllm-project/vllm, vllm/entrypoints/serve/engine/protocol.py
# (Commit 4eb5df8); cached_tokens nur mit --enable-prompt-tokens-details.
VLLM_CACHED = {
    "prompt_tokens": 812,
    "total_tokens": 1012,
    "completion_tokens": 200,
    "prompt_tokens_details": {"cached_tokens": 512},
}

# --- Ollama ---------------------------------------------------------------------
# wörtlich: https://docs.ollama.com/api/usage (Repository ollama/ollama,
# docs/api/usage.mdx, Commit 66ab848), «Example response».
OLLAMA_NATIVE = {
    "model": "gemma4",
    "created_at": "2025-10-17T23:14:07.414671Z",
    "response": "Hello! How can I help you today?",
    "done": True,
    "done_reason": "stop",
    "total_duration": 174560334,
    "load_duration": 101397084,
    "prompt_eval_count": 11,
    "prompt_eval_cached_count": 8,
    "prompt_eval_duration": 13074791,
    "eval_count": 18,
    "eval_duration": 52479709,
}

# Erwartete Buckets: (input_uncached, cache_read, cache_write, output, reasoning)
FIXTURES: list[tuple[str, dict[str, Any], str | None, tuple[int, int, int, int, int]]] = [
    ("openai_chat_doc", OPENAI_CHAT_DOC, None, (19, 0, 0, 10, 0)),
    ("openai_chat_cached_reasoning", OPENAI_CHAT_CACHED_REASONING, None, (464, 1536, 0, 260, 640)),
    ("openai_responses_reasoning", OPENAI_RESPONSES_REASONING, None, (75, 0, 0, 162, 1024)),
    ("openai_batch_usage", OPENAI_BATCH_USAGE, "openai_responses", (476, 1024, 0, 200, 300)),
    ("openai_responses_cache_write", OPENAI_RESPONSES_CACHE_WRITE, None, (1000, 4000, 7000, 0, 0)),
    ("anthropic_recorded", ANTHROPIC_RECORDED, None, (656, 0, 0, 74, 0)),
    ("anthropic_cache_ttl", ANTHROPIC_CACHE_TTL, None, (10, 2, 3, 5, 0)),
    ("anthropic_thinking", ANTHROPIC_THINKING, "anthropic", (1200, 50000, 0, 800, 2200)),
    ("gemini_thoughts", GEMINI_THOUGHTS, None, (10, 0, 0, 32768, 500)),
    ("gemini_cached", GEMINI_CACHED, None, (14, 10, 0, 32768, 400)),
    ("gemini_rest_response", GEMINI_REST_RESPONSE, None, (1024, 4096, 0, 300, 700)),
    ("mistral_cached", MISTRAL_CACHED, "mistral", (8, 12, 0, 5, 0)),
    ("vllm_cached", VLLM_CACHED, "vllm", (300, 512, 0, 200, 0)),
    ("ollama_native", OLLAMA_NATIVE, None, (3, 8, 0, 18, 0)),
]

#: Herkunft je Fixture in FIXTURES (siehe Kommentare oben): «wörtlich» aus Doku
#: oder SDK übernommen, «konstruiert» nach Feldbeschreibung, «ergänzt» = wörtlicher
#: Ausschnitt mit ergänzten Pflichtfeldern.
PROVENANCE: dict[str, str] = {
    "openai_chat_doc": "wörtlich",
    "openai_chat_cached_reasoning": "konstruiert",
    "openai_responses_reasoning": "wörtlich",
    "openai_batch_usage": "wörtlich",
    "openai_responses_cache_write": "ergänzt",
    "anthropic_recorded": "wörtlich",
    "anthropic_cache_ttl": "wörtlich",
    "anthropic_thinking": "konstruiert",
    "gemini_thoughts": "wörtlich",
    "gemini_cached": "wörtlich",
    "gemini_rest_response": "konstruiert",
    "mistral_cached": "wörtlich",
    "vllm_cached": "konstruiert",
    "ollama_native": "wörtlich",
}
