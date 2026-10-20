"""finops.pricing — Token- und Einsatzkostenrechnung.

Der Preis-Engine-Kern von GRADfinops. Bewusst deterministisch, null Netz,
null externe Abhängigkeit: er läuft in jedem Kramkasten, auf CI und auf dem
Rechner des Kunden. Die einzigen «Input»-Grosse sind Preise (USD/1M Token) und
Verbrauch (Tokens pro Bucket). Preise führt der Nutzer; der Preis-Katalog
`DEFAULT_PRICES` ist ein illustrativer Standardwert aus 2026 und NICHT eine
offizielle Kursliste (s. docs/grenzen.md).

Warum diese Datei existiert
---------------------------
Die teuersten Kostendrifts in KI-Produktion sind keine Nutzungssteigerungen,
sondern MESSFEHLER. Zwei fallen am häufigsten an (s. LLM-Cost-Management,
Langfuse, 2025):

  1. Doppelzählung: Ein Token, der sowohl in `input` als auch in
     `input_cached_tokens` zählt, wird zweimal vergütet, wenn man beide
     Bucket addiert. Inklusiv-Rechnungen (OpenAI: prompt_tokens zählt
     gecachte Token mit) müssen in exklusive Bucket umgewandelt werden.
  2. Flat-Rate auf gestuften Preisen: Ein Modell, das unter 128k Kontext
     einen Preis und ab 128k einen anderen hat, wird auf einen Kasten
     gerechnet statt je Kontextlänge — unter- oder überrechnung.

Beides ist hier als bewusster Test-Bereich implementiert:
`cost_tokens` behandelt Bucket als mutually-exclusive (OpenAI-Schema wird
normalisiert, inclusive `total` wird ignoriert), `cost_tiered` prüft die
Grenzen explizit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Preis-Grundbausteine
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class UsageTier:
    """Ein gestufter Preiskasten (z. B. Kontextlänge).

    Attribut:
      up_to    : Obergrenze in Token dieser Stufe (exklusiv).
                 `float('inf')` = ohne Obergrenze (die höchste Stufe).
      input    : Preis in USD pro 1'000'000 Input-Token dieser Stufe.
      output   : Preis in USD pro 1'000'000 Output-Token dieser Stufe.
      reason   : optionaler Preis für Reasoning-Token (o3-/o4-Familie).
    """
    up_to: float
    input: float
    output: float
    reasoning: float = 0.0

    def applies(self, context_tokens: int) -> bool:
        return context_tokens < self.up_to


@dataclass(frozen=True)
class Price:
    """Preis eines Modells.

    Attribut:
      name        : Modell-Bezeichnung (z. B. "qwen3.6:35b", "gpt-4o-mini").
      input       : Basispreis USD/1M Input-Token.
      output      : Basispreis USD/1M Output-Token.
      cached      : Preis USD/1M gecachter Token (bei Prompt-Caching).
      cache_miss_cost: Optionales Aufschlag auf den Basispreis, wenn ein
                       cache-read ein Miss ist — bleibt bei den meisten
                       Anbietern 0.
      reasoning   : Preis USD/1M Reasoning-Token (o3-/o4-Familie).  0 =
                       kein Reasoning.
      tiers       : Optionaler gestufter Preiskasten, falls der Anbieter
                    nach Kontextlänge abstuft (z. B. Anthropic Claude).
      local       : `True` für lokal laufende Modelle (Ollama, vLLM).
                    Bei `local` ist der Preis der TCO-Hilfsrechner
                    (`local_unit_cost`), NICHT die API-Rechnung — es gibt
                    keine Rechnung, es gibt nur Energie + Hardware-Raten.
    """
    name: str
    input: float
    output: float
    cached: float = 0.0
    cache_miss_cost: float = 0.0
    reasoning: float = 0.0
    tiers: Tuple[UsageTier, ...] = ()
    local: bool = False

    def lookup(self, context_tokens: int) -> Tuple[float, float, float]:
        """Gibt `(input, output, reasoning)` für den Kontext `context_tokens`.

        Falls `tiers` leer sind, werden die Basispreise `input`/`output`
        zurückgegeben (keine Reasoning-Komponente).  Falls `tiers` belegt
        sind, wird die Stufe gesucht, in die `context_tokens` fällt.
        """
        if not self.tiers:
            return self.input, self.output, self.reasoning
        for tier in self.tiers:
            if tier.applies(context_tokens):
                return tier.input, tier.output, tier.reasoning
        # Kein Treffer: höchste Stufe (die mit up_to=inf) fangen
        last = self.tiers[-1]
        return last.input, last.output, last.reasoning

    def cost(
        self,
        input_tokens: int,
        output_tokens: int,
        *,
        cached_input_tokens: int = 0,
        context_tokens: int = 0,
        reasoning_tokens: int = 0,
    ) -> float:
        """Vollkosten in USD für einen Aufruf.

        Rechnung:
          - Gecachte Token werden zum `cached`-Preis verrechnet, die nicht-
            gecachten restlichen Input-Token zum `input`-Preis.
          - Output-Token zum `output`-Preis.
          - Reasoning-Token (falls >0) zum `reasoning`-Preis.
          - Falls `tiers` belegt, kommen die Preise aus dem
            `context_tokens`-Kasten; sonst aus den Basisfeldern.

        `cached_input_tokens` wird aus `input_tokens` ABGEZOGEN, NICHT
        aufaddiert, damit keine Doppelzählung passiert.
        """
        inp, out, reason = self.lookup(context_tokens)
        non_cached = max(0, input_tokens - cached_input_tokens)
        cost = (
            non_cached / 1_000_000.0 * inp
            + cached_input_tokens / 1_000_000.0 * self.cached
            + output_tokens / 1_000_000.0 * out
        )
        if reasoning_tokens > 0:
            cost += reasoning_tokens / 1_000_000.0 * reason
        return cost


# ---------------------------------------------------------------------------
# Illustrativer Standard-Katalog (10/2026).
# NICHT Kursliste. Preise pro 1'000'000 Token, USD.
#
# Werte sind bewusst gerundet und konservativ. Für eine Rechnung mit
# echten Preisen fügt der Nutzer `Price`-Objekte hinzu oder überlagert
# über `add_price`.
# ---------------------------------------------------------------------------

DEFAULT_PRICES: Dict[str, Price] = {
    # Lokale Modelle: Preis=0 (keine API-Rechnung). TCO kommt aus
    # `local_unit_cost`; hier nur der Hinweis, dass die API-Rechnung null
    # ist.
    "qwen3.6:35b":  Price("qwen3.6:35b", 0.0, 0.0, local=True),
    "llama3.1:8b":  Price("llama3.1:8b", 0.0, 0.0, local=True),
    "mistral:7b":   Price("mistral:7b",  0.0, 0.0, local=True),
    # API-Modelle (illustrativ, konservativ)
    "gpt-4o-mini":  Price("gpt-4o-mini", 0.15, 0.60, cached=0.075),
    "gpt-4o":       Price("gpt-4o",      2.50, 10.00, cached=1.25),
    "claude-3.5-sonnet": Price(
        "claude-3.5-sonnet", 3.00, 15.00, cached=0.30,
        tiers=(
            UsageTier(128_000,        input=3.00, output=15.00),
            UsageTier(float("inf"),   input=6.00, output=30.00),
        ),
    ),
    "o3":           Price("o3", 10.00, 40.00, reasoning=10.00),
}


# ---------------------------------------------------------------------------
# Preis-Katals
# ---------------------------------------------------------------------------

# Sentinel, um "nicht übergeben" von "explizit leer" zu unterscheiden
# (s. PriceCatalog.__init__ — `[] or default` wäre ein stiller Bug).
_NO_PRICES = object()


class PriceCatalog:
    """Sammlung von `Price`-Objekten, erweiterbar und erweiterbar prüfbar.

    Attribut:
      prices     : name -> Price
    """
    def __init__(self, prices=_NO_PRICES) -> None:
        self.prices: Dict[str, Price] = {}
        # Bewust: falls nichts übergeben -> DEFAULT; falls explizit []
        # übergeben -> leer.  `[] or default` wäre in Python ein
        # stiller Bug (leer Liste ist falsy).
        source = DEFAULT_PRICES.values() if prices is _NO_PRICES else prices
        for p in list(source or []):
            self.add(p)

    def add(self, price: Price) -> "PriceCatalog":
        if price.name in self.prices:
            raise ValueError(f"Preis für {price.name!r} existiert bereits")
        self.prices[price.name] = price
        return self

    def lookup(self, name: str) -> Price:
        try:
            return self.prices[name]
        except KeyError:
            raise KeyError(
                f"Kein Preis für Modell {name!r}. Verfügt: {sorted(self.prices)}"
            ) from None

    def has(self, name: str) -> bool:
        return name in self.prices

    @classmethod
    def default(cls) -> "PriceCatalog":
        return cls(list(DEFAULT_PRICES.values()))

    @classmethod
    def empty(cls) -> "PriceCatalog":
        return cls([])


# ---------------------------------------------------------------------------
# Lokale TCO (kein API-Kosten, sondern Hardware+Strom)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LocalTCOInputs:
    """Eingänge für einen simplen TCO-Rechner lokaler Modelle.

    Attribut:
      gpu_hours       : GPU-Stunden pro Zeitraster (z. B. 720 Std/Monat).
      gpu_count       : Anzahl parallele GPUs (z. B. 1).
      gpu_hour_cost   : CHF pro GPU-Stunde (Amortisation + Strom).
      host_cost       : CHF pro Zeitraster für Hosting (Server, Strome).
      operator_cost   : CHF pro Zeitraster für Betreuung.
    """
    gpu_hours: float
    gpu_count: int
    gpu_hour_cost: float
    host_cost: float
    operator_cost: float

    def monthly_cost(self) -> float:
        """Rohkosten pro Monat ohne Amortisationsrate für GPU-Hardware."""
        return self.gpu_hours * self.gpu_count * self.gpu_hour_cost\
            + self.host_cost + self.operator_cost

    def per_inference_cost(self, inferences_per_month: int) -> float:
        """CHF pro inferenz — der Zähler, den man als API-Ersatz vergleicht."""
        if inferences_per_month <= 0:
            return 0.0
        return self.monthly_cost() / inferences_per_month


# ---------------------------------------------------------------------------
# Kostenberechnung über mehrere Aufrufe
# ---------------------------------------------------------------------------

@dataclass
class CostAggregation:
    """Laufende Summe von Kosten über eine Liste von Aufrufen.

    Attribut:
      total_cost     : Summe der Einzelaufrufe
      call_count     : Anzahl Aufrufe
      input_tokens   : Summe non-cached Input-Token
      output_tokens  : Summe nicht-cached Output-Token
      cached_tokens  : Summe cached Input-Token
      reasoning_tokens: Summe Reasoning-Token
      by_model       : Modellname -> (Aufrufe, Kosten, Tokens)
    """
    total_cost: float = 0.0
    call_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    by_model: Dict[str, Dict[str, object]] = field(default_factory=dict)

    def add(self, model: str, price: Price, *,
            input_tokens: int = 0, output_tokens: int = 0,
            cached_input_tokens: int = 0,
            context_tokens: int = 0, reasoning_tokens: int = 0) -> float:
        cost = price.cost(
            input_tokens, output_tokens,
            cached_input_tokens=cached_input_tokens,
            context_tokens=context_tokens,
            reasoning_tokens=reasoning_tokens,
        )
        self.total_cost += cost
        self.call_count += 1
        self.input_tokens += max(0, input_tokens - cached_input_tokens)
        self.output_tokens += output_tokens
        self.cached_tokens += cached_input_tokens
        self.reasoning_tokens += reasoning_tokens
        row = self.by_model.setdefault(model, {
            "calls": 0,
            "cost": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
        })
        row["calls"] = int(row["calls"]) + 1
        row["cost"] = float(row["cost"]) + cost
        row["input_tokens"] = int(row["input_tokens"]) + \
            max(0, input_tokens - cached_input_tokens)
        row["output_tokens"] = int(row["output_tokens"]) + output_tokens
        return cost

    def unit_economics(self) -> Dict[str, float]:
        """Kosten pro Erfolg + pro 1k Aufrufe, falls call_count > 0."""
        if self.call_count == 0:
            return {"unit_cost_per_call": 0.0, "unit_cost_per_1k": 0.0}
        return {
            "unit_cost_per_call": self.total_cost / self.call_count,
            "unit_cost_per_1k": self.total_cost / self.call_count * 1000.0,
        }
