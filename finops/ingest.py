"""finops.ingest — FOCUS-Parser (FinOps Open Cost, v1.1/1.2).

FOCUS (s. docs/referenzen.md, finops.org) ist der offene Standard
für Cloud-Kostenberichte.  FOCUS-Rechnungen haben eine eigene
Struktur (nicht `gen_ai.usage`), der Meter muss sie erst in sein
Vokabular umwandeln.

Dieser Baustein ist ein einfacher, deterministischer Parser für
einen *FOCUS-Subset*:
  - eine `resources`-Liste (statt der vollen FOCUS-Struktur
    `meta/resources`)
  - jede Ressourcen-Zeile hat `id`, `accountId`, `accountName`,
    `service`, `region`, `period` + ein `cost` (oder `amount`)
  - Currency wird aus `meta.currency` oder `resource.currency`
    abgelesen; ein Currency-Mismatch wird erkannt (nicht gemischt)

Der Parser gibt `meter.py`-Records zurück (`Dict`), so dass ein
`CostMeter` sie direkt verbuchen kann.  Das ist der "FOCUS-Import
in den Meter", den `docs/grenzen.md` als *nächster Baustein* nennt.

**Bewusst:** der Kern ist null-Netz.  Der Parser liest FOCUS-JSON
aus einer `str`, `bytes`, oder einem `dict`.  Ein echter
Rechnungs-Feed (CSV/Parquet) ist der nächste Baustein.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence
import json
from enum import Enum


class FocusCurrencyMismatchError(ValueError):
    """Currency-Mismatch in FOCUS-Input (USD-Rechnung, CHF-Parser)."""
    pass


@dataclass
class FocusLine:
    """Eine einzelne FOCUS-Ressourcen-Zeile.

    Attribut:
      resource_id  : FOCUS resourceId (z. B. "i-12345")
      account_id   : accountId (z. B. "1234567890")
      account_name : accountName (z. B. "AWS-Prod")
      service      : z. B. "AmazonS3", "AmazonEC2"
      region       : z. B. "eu-west-1"
      period       : z. B. "2026-08"
      cost         : Kosten in `currency`
      currency     : Währung (Standard "USD")
      model        : Optionales Modell-Attribut (falls `resource.model`
                    gesetzt, z. B. "gpt-4o-mini" bei API-Lines)
    """
    resource_id: str
    account_id: str
    account_name: str
    service: str
    region: str
    period: str
    cost: float
    currency: str = "USD"
    model: str = ""

    def as_meter_record(self) -> Dict[str, Any]:
        """Gibt ein `CostMeter.record_call()`-kompatibles Dict zurück.

        Kein `usage` (FOCUS hat keine Token-Zahlen in dieser Form,
        sondern nur `cost`).  Stattdessen: `cost` direkt.  Der
        Aufrufer kann `meter.record_call(model, {}, ...)` mit
        Kosten-Override nutzen (falls der Meter es erlaubt), oder
        den `Cost`-Betrag direkt in die Aggregation fliessen lassen.
        """
        return {
            "model": self.model or self.service,
            "cost": self.cost,
            "currency": self.currency,
            "scope": f"{self.account_name}/{self.service}",
            "tags": {
                "account": self.account_id,
                "service": self.service,
                "region": self.region,
                "period": self.period,
            },
        }


@dataclass
class FocusSummary:
    """Aggregierter FOCUS-Parse-Ergebnis.

    Attribut:
      lines         : alle parsed `FocusLine`
      by_account    : accountName -> Summe der Kosten
      total         : Summe aller Kosten
      currency      : einheitliche Währung (alle Lines gleiche Währung)
    """
    lines: List[FocusLine] = field(default_factory=list)
    by_account: Dict[str, float] = field(default_factory=dict)
    total: float = 0.0
    currency: str = "USD"

    def audit(self) -> str:
        lines = [f"FOCUS: {len(self.lines)} Lines, "
                 f"{self.total:.2f} {self.currency}"]
        for name, amt in sorted(self.by_account.items()):
            lines.append(f"  {name}: {amt:.2f}")
        return "\n".join(lines)


class FocusParser:
    """FOCUS-Parser.

    Attribut:
      currency     : erwartete Währung (Default "USD").  Lines mit
                    anderer Währung werden erkannt als
                    `FocusCurrencyMismatchError`, NICHT gemischt.
      allow_unknown: bei `False` wirft ein fehlendes/ungültiges
                    FELD eine `ValueError`.
    """
    def __init__(
        self,
        currency: str = "USD",
        *,
        allow_unknown: bool = True,
    ) -> None:
        if not currency or not currency.upper():
            raise ValueError("currency muss ein nicht-leeres String sein")
        self.currency = currency.upper()
        self.allow_unknown = allow_unknown

    def parse(self, data: Any) -> FocusSummary:
        """Parsen FOCUS-Input.

        Akzeptiert:
          - `dict` : volle FOCUS-Struktur ({meta, resources}),
                     oder nur eine `resources`-Liste
          - `str`/`bytes` : JSON-Text (wird `json.loads`)
          - `list[dict]` : bare resources

        `currency` wird aus `meta.currency` (falls vorhanden) oder
        aus der ersten `resource.currency` (falls vorhanden)
        abgelesen.  Ein Mismatch gegen `self.currency`
        wirft `FocusCurrencyMismatchError`.
        """
        if isinstance(data, (bytes, str)):
            data = json.loads(data)

        # FOCUS-Struktur: {meta, resources}
        if isinstance(data, dict):
            resources = data.get("resources", [])
            meta_currency = data.get("meta", {}).get("currency")
        elif isinstance(data, list):
            resources = data
            meta_currency = None
        else:
            raise TypeError(f"FOCUS-Input muss dict oder list sein, nicht {type(data).__name__}")

        if not isinstance(resources, list):
            raise TypeError("FOCUS resources muss eine Liste sein")

        lines: List[FocusLine] = []
        detected_currency = meta_currency or None
        for i, res in enumerate(resources):
            line = self._parse_line(res, i, detected_currency)
            lines.append(line)
            detected_currency = detected_currency or line.currency

        # Currency-Finalisierung: Meta zuerst, dann erste Line
        detected = (detected_currency or self.currency).upper()
        if detected != self.currency:
            raise FocusCurrencyMismatchError(
                f"FOCUS-Currency {detected!r} passt nicht zum "
                f"Parser ({self.currency!r}) — kein Mischen"
            )

        # By-Account
        by_account: Dict[str, float] = {}
        total = 0.0
        for ln in lines:
            key = ln.account_name or ln.account_id or "unbekannt"
            by_account[key] = by_account.get(key, 0.0) + ln.cost
            total += ln.cost

        return FocusSummary(
            lines=lines,
            by_account=by_account,
            total=round(total, 10),
            currency=detected,
        )

    def _parse_line(self, res: Any, idx: int,
                    detected: Optional[str]) -> FocusLine:
        if not isinstance(res, dict):
            raise TypeError(f"FOCUS-Ressource #{idx} muss ein Dict sein, "
                            f"nicht {type(res).__name__}")

        res_id = str(res.get("resourceId") or res.get("id") or f"line-{idx}")
        account_id = str(res.get("accountId") or res.get("account_id") or "")
        account_name = str(res.get("accountName") or res.get("account_name") or "")
        service = str(res.get("service") or "")
        region = str(res.get("region") or "")
        period = str(res.get("period") or "")
        model = str(res.get("model") or "")

        # Kosten: `cost`, `amount`, oder `total` (FOCUS hat `cost`)
        cost_raw = res.get("cost", res.get("amount", res.get("total", 0.0)))
        try:
            cost = float(cost_raw)
        except (TypeError, ValueError):
            if self.allow_unknown:
                cost = 0.0
            else:
                raise ValueError(
                    f"FOCUS-Ressource #{idx} hat ungültiges cost={cost_raw!r}"
                ) from None

        # Währung: resource.currency, sonst detected, sonst self.currency
        cur = str(res.get("currency") or detected or self.currency).upper()
        if detected and detected != cur:
            raise FocusCurrencyMismatchError(
                f"FOCUS-Ressource #{idx}: currency {cur!r} ≠ "
                f"detected {detected!r}"
            )

        return FocusLine(
            resource_id=res_id,
            account_id=account_id,
            account_name=account_name,
            service=service,
            region=region,
            period=period,
            cost=cost,
            currency=cur,
            model=model,
        )


def parse_focus(data: Any, currency: str = "USD") -> FocusSummary:
    """Kurzform: `FocusParser(currency).parse(data)`.
    """
    return FocusParser(currency).parse(data)
