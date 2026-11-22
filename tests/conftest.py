"""Gemeinsame Test-Hilfen. Kein Netzwerk: Tests nutzen nur lokale Daten."""

from __future__ import annotations

import socket
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pytest

from gradweight_finops import FxRates, ModelPrice, PriceCatalog, Rates

#: EZB-Referenzkurse vom 1. Juli 2026 (1 EUR = ...), zweimal an der Quelle geprüft.
ECB_2026_07_01 = FxRates(
    base="EUR",
    rates={"USD": Decimal("1.1383"), "CHF": Decimal("0.9234")},
    as_of=date(2026, 7, 1),
    source="https://www.ecb.europa.eu/stats/exchange/eurofxref/shared/pdf/2026/07/20260701.pdf",
)

DAY = date(2026, 10, 20)
TS = datetime(2026, 10, 20, 9, 30, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _kein_netz(monkeypatch: pytest.MonkeyPatch) -> None:
    """Jeder Verbindungsversuch nach aussen lässt den Test scheitern."""

    def blocked(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("Netzwerkzugriff in Tests ist verboten")

    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)


@pytest.fixture
def fx() -> FxRates:
    return ECB_2026_07_01


def synthetic_price(
    model: str,
    *,
    provider: str = "test",
    currency: str = "USD",
    input: str = "1.00",
    output: str = "4.00",
    cache_read: str | None = "0.10",
    cache_write: dict[str, str] | None = None,
    batch: Rates | None = None,
    reasoning: str | None = None,
    **kw: Any,
) -> ModelPrice:
    """Erfundene Preise für Tests (keine Listenpreise)."""
    return ModelPrice(
        provider=provider,
        model=model,
        currency=currency,
        standard=Rates(
            input=Decimal(input),
            output=Decimal(output),
            cache_read=None if cache_read is None else Decimal(cache_read),
            cache_write={k: Decimal(v) for k, v in (cache_write or {}).items()},
            reasoning=None if reasoning is None else Decimal(reasoning),
        ),
        batch=batch,
        source="https://example.invalid/testpreise",
        retrieved=date(2026, 10, 1),
        **kw,
    )


@pytest.fixture
def test_catalog() -> PriceCatalog:
    return PriceCatalog(
        [
            synthetic_price(
                "m-gross",
                input="10.00",
                output="40.00",
                cache_read="1.00",
                cache_write={"5m": "12.50", "1h": "20.00"},
                default_cache_ttl="5m",
            ),
            synthetic_price(
                "m-klein",
                input="0.50",
                output="2.00",
                cache_read="0.05",
                batch=Rates(
                    input=Decimal("0.25"), output=Decimal("1.00"), cache_read=Decimal("0.025")
                ),
            ),
            synthetic_price("m-chf", currency="CHF", input="2.00", output="8.00"),
            synthetic_price("m-lokal", input="0", output="0", cache_read="0", local=True),
        ]
    )
