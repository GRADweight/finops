"""finops.meter — Zentraler Kosten-Meter (Meter = Zähler).

Der Meter ist die *einzige* Stelle, an der Aufrufe verbucht werden.
Er hält:
  - einen `PriceCatalog` (finops.pricing)
  - einen `BudgetRegistry` (finops.budget)
  - einen `CostAggregation` (finops.pricing) für das aktuelle Zeitraster
  - einen `showback`-Report

Der Meter ist bewusst ein *Buchhaltungssystem*, nicht ein
*Betriebssystem*: er bucht, er warnt, er rechnet zu.  Er trifft
*keine* Router-Entscheidung.  Das ist wichtig: der Meter ist für
*Rechnung* (s. docs/finops-framework.md "Inform"), der Router ist für
*Betrieb* (s. docs/finops-framework.md "Optimize").   Zwei verschiedene
Systeme, zwei verschiedene Zuständigkeiten.

Wichtigster Baustein: `record_call`.  Er akzeptiert einen
OpenAI-schema-kompatiblen `usage`-Dict — und normalisiert
inclusive `input_tokens` (OpenAI zählt gecachte Token mit) zu
exklusiven Buckets, damit keine Doppelzählung passiert.  Ein
Anomalie-Meter, der inclusive-Zählung mit cached-Bucket addiert,
würde die Rechnung verdoppeln — `normalize_usage` ist der Schutz.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .anomaly import Anomaly, detect_any
from .budget import Alert, AlertLevel, Budget, BudgetRegistry
from .pricing import CostAggregation, Price, PriceCatalog
from .scope import Scope, Tagging


@dataclass
class CallRecord:
    """Ein verbuchter Aufruf (für den Report).

    Attribut:
      model         : Modellname
      cost          : Kosten in USD/CHF (Eindeutig mit currency)
      input_tokens  : non-cached
      output_tokens : output
      cached_tokens : cached (nicht in input_tokens)
      context_tokens: Kontextlänge für Kasten-Prüfung
      currency      : Währung (z. B. "CHF")
      usage_raw     : Original-usage (für Audit)
      tag_key       : Tag-Key (z. B. "RAG|AI-CX|prod")
      timestamp     : Zeitpunkt (Optional, für Anomalie-Detektor)
    """
    model: str
    cost: float
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    context_tokens: int
    currency: str = "CHF"
    usage_raw: Optional[Dict] = None
    tag_key: str = ""
    timestamp: float = 0.0


@dataclass
class CostReport:
    aggregation: CostAggregation
    by_tag: Dict[str, float]
    by_scope: Dict[str, float]
    records: List[CallRecord]

    def as_text(self) -> str:
        lines: List[str] = []
        lines.append(f"Total: {self.aggregation.total_cost:.4f} "
                     f"({self.aggregation.call_count} Aufrufe)")
        lines.append("  pro Aufruf: "
                     f"{self.aggregation.unit_economics()['unit_cost_per_call']:.4f}")
        lines.append("  pro 1k Aufrufe: "
                     f"{self.aggregation.unit_economics()['unit_cost_per_1k']:.2f}")
        if self.by_scope:
            lines.append("pro Scope:")
            for k, v in sorted(self.by_scope.items()):
                lines.append(f"  {k}: {v:.4f}")
        if self.by_tag:
            lines.append("pro Tag:")
            for k, v in sorted(self.by_tag.items()):
                lines.append(f"  {k}: {v:.4f}")
        return "\n".join(lines)


class CostMeter:
    """Zentraler Buchhalter.

    Attribut:
      catalog     : Preis-Katals
      registry    : Budget-Register
      aggregation : laufende Summe
      records     : einzelne Aufrufe
      by_tag      : Tag-Key -> Kosten
      by_scope    : Scope-Name -> Kosten
    """
    def __init__(
        self,
        catalog: Optional[PriceCatalog] = None,
        registry: Optional[BudgetRegistry] = None,
    ) -> None:
        self.catalog = catalog or PriceCatalog.default()
        self.registry = registry or BudgetRegistry()
        self.aggregation = CostAggregation()
        self.records: List[CallRecord] = []
        self.by_tag: Dict[str, float] = {}
        self.by_scope: Dict[str, float] = {}

    def record_call(
        self,
        model: str,
        usage: Dict,
        *,
        scope: Optional[Scope] = None,
        tag: Optional[Tagging] = None,
        budget_name: Optional[str] = None,
        currency: str = "CHF",
        timestamp: float = 0.0,
    ) -> CallRecord:
        """Bucht einen Aufruf.  `usage` wird durch `normalize_usage` in
        exklusive Bucket konvertiert.

        `usage`-Format (OpenAI-Schema-kompatibel):
          {
            "input_tokens": 1000,          # (optional) inclusive
            "output_tokens": 200,
            "cached_tokens": 300,
            "context_tokens": 1000,        # (optional)
            "reasoning_tokens": 50,
          }
        """
        norm = normalize_usage(usage)
        price = self.catalog.lookup(model)
        # Preis-Konvention: input = inclusive Total, cached = Teilmenge.
        # normalize_usage liefert *exklusive* Bucket; fuer Preis/Kosten
        # rekombinieren wir das Total = exklusive + cached, damit
        # Price.cost den Cache nur EINMAL abzieht (kein Doppelzug).
        total_input = norm["input_tokens"] + norm["cached_tokens"]
        cost_in_usd = price.cost(
            total_input,
            norm["output_tokens"],
            cached_input_tokens=norm["cached_tokens"],
            context_tokens=norm["context_tokens"],
            reasoning_tokens=norm.get("reasoning_tokens", 0),
        )
        # Preis ist in USD/1M Token.  Bei currency="CHF" gilt:
        # 1 CHF = 1.1 USD (illustrativ; konfig in Preis-Katals)
        fx = 1.1 if currency == "CHF" else (0.92 if currency == "EUR" else 1.0)
        cost = cost_in_usd / fx

        # Aggregation: input = inclusive Total, cached = Teilmenge
        # (gleiche Konvention wie Price.cost, einzug abziehen).
        self.aggregation.add(
            model, price,
            input_tokens=total_input,
            output_tokens=norm["output_tokens"],
            cached_input_tokens=norm["cached_tokens"],
            context_tokens=norm["context_tokens"],
            reasoning_tokens=norm.get("reasoning_tokens", 0),
        )

        tag = tag or scope.tag_for() if scope else None
        if scope is not None:
            self.by_scope[scope.name] = \
                self.by_scope.get(scope.name, 0.0) + cost
        tag_key = tag.key() if tag else "untagged"
        self.by_tag[tag_key] = self.by_tag.get(tag_key, 0.0) + cost

        rec = CallRecord(
            model=model,
            cost=cost,
            input_tokens=norm["input_tokens"],
            output_tokens=norm["output_tokens"],
            cached_tokens=norm["cached_tokens"],
            context_tokens=norm["context_tokens"],
            currency=currency,
            usage_raw=usage,
            tag_key=tag_key,
            timestamp=timestamp,
        )
        self.records.append(rec)

        # Budget-Buchung
        if budget_name is not None:
            self.registry.get(budget_name).record(cost)
        return rec

    def detect_anomalies(self, window: int = 7, relative: float = 0.5,
                         absolute: float = 100.0) -> List[Anomaly]:
        vals = [r.timestamp or 0.0 for r in self.records]
        # Fallback: wenn keine Zeitstempel, Kosten pro Aufruf
        if not any(vals):
            vals = [r.cost for r in self.records]
        return detect_any(vals, window=window, relative=relative,
                          absolute=absolute)

    def report(self) -> CostReport:
        return CostReport(
            aggregation=self.aggregation,
            by_tag=dict(self.by_tag),
            by_scope=dict(self.by_scope),
            records=list(self.records),
        )


# ---------------------------------------------------------------------------
# Token-Bucket-Normalisierung
# ---------------------------------------------------------------------------

def _cache_key(usage: Dict):
    """Findet den Cache-Token-Key.  Bewusst exakt, damit
    `input_non_cached` NICHT als Cache-Key erkannt wird (Substring
    'cached' liegt in 'input_non_cached' — das wäre ein Messfehler)."""
    # Explizite Namen zuerst (OpenAI/Anthropic/Langfuse-Termini)
    for k in ("cached_tokens", "input_cached_tokens",
              "cache_read", "cache_read_input_tokens",
              "cache_read_input_tokens", "cached_input_tokens"):
        if k in usage:
            return k
    # Sonst: Key startet mit 'cached'/'cache' und enthält nicht
    # 'non' (sonst wäre er ein exklusive-Zähler, kein Cache)
    for k in usage:
        kl = k.lower()
        if (kl.startswith("cached") or kl.startswith("cache")) \
                and "non" not in kl:
            return k
    return None


def normalize_usage(usage: Dict) -> Dict[str, int]:
    """Konvertiert ein usage-Dict in exklusive Bucket.

    Zwei Konventionen (beide real, bei verschiedenen Anbieter):
      - inclusive  (OpenAI): `input_tokens` zahlt cache mit + ein
        separater Cache-Key (z. B. cached_tokens).  Cache wird
        ABGEZOGEN, damit nicht zweimal gezählt.
      - exclusive  (Anthropic): der Aufrufer übergibt `input_non_cached`
        statt `input_tokens` — kein Abzug nötig.

    Regel: Falls `input_non_cached` gesetzt ist, wird er direkt
    genommen.  Falls nur `input_tokens` + ein Cache-Key gesetzt ist,
    wird der Cache abgezogen.  Sonst ist `input_tokens` exklusive.

    Beispiel:
      {input_tokens: 1000, output_tokens: 200, cached_tokens: 300}
      → input=700, output=200, cached=300   (OpenAI-inclusive)
      {input_non_cached: 700, output_tokens: 200, cached_tokens: 300}
      → input=700, output=200, cached=300   (Anthropic-exclusive)
    """
    out: Dict[str, int] = {}
    cached_key = _cache_key(usage)
    cached = int(usage[cached_key]) if cached_key else 0

    if "input_non_cached" in usage:
        # Exklusive Konvention: direkt, kein Abzug
        non_cached = int(usage["input_non_cached"])
    elif cached_key is not None and "input_tokens" in usage:
        # Inclusive Konvention: Cache abziehen
        raw_input = int(usage["input_tokens"])
        non_cached = max(0, raw_input - cached)
    else:
        non_cached = int(usage.get("input_tokens", 0))

    out["input_tokens"] = non_cached
    out["output_tokens"] = int(usage.get("output_tokens", 0))
    out["cached_tokens"] = cached
    out["context_tokens"] = int(usage.get("context_tokens", 0))
    if "reasoning_tokens" in usage:
        out["reasoning_tokens"] = int(usage["reasoning_tokens"])
    return out
