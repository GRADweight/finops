# Methoden und Quellen

Ergänzung zum README: wie gerechnet wird und worauf sich die Regeln stützen.
Quellen zu OpenAI, Google, Ollama und vLLM am 26.10.2026 geprüft, zu Anthropic
und Mistral am 27.10.2026.

## Usage-Normalisierung

| Format | Gesamteingabe | Cache | Ausgabe | Reasoning |
|---|---|---|---|---|
| OpenAI Chat | `prompt_tokens` | `prompt_tokens_details.cached_tokens`, `.cache_write_tokens` (Teilmengen) | `completion_tokens` | `completion_tokens_details.reasoning_tokens` (Teilmenge) |
| OpenAI Responses | `input_tokens` | `input_tokens_details.cached_tokens`, `.cache_write_tokens` (+ `cache_write_tokens_details` je TTL) | `output_tokens` | `output_tokens_details.reasoning_tokens` (Teilmenge) |
| Anthropic | `input_tokens` + `cache_read_input_tokens` + `cache_creation_input_tokens` | getrennte Felder, `cache_creation` je TTL (5m, 1h) | `output_tokens` | `output_tokens_details.thinking_tokens` (Teilmenge) |
| Gemini | `promptTokenCount` + `toolUsePromptTokenCount` | `cachedContentTokenCount` (Teilmenge von `promptTokenCount`) | `candidatesTokenCount` | `thoughtsTokenCount` (zusätzlich) |
| Ollama nativ | `prompt_eval_count` | `prompt_eval_cached_count` (Teilmenge) | `eval_count` | – |
| Mistral, vLLM | wie OpenAI Chat | `prompt_tokens_details.cached_tokens` | wie OpenAI Chat | – |

Konsistenzprüfungen im strikten Modus: Teilmengen dürfen die Summe nicht
übersteigen, `total_tokens` bzw. `totalTokenCount` muss zur Summe der Teile
passen, TTL-Aufteilungen müssen aufgehen. Ein `totalTokenCount`, der grösser
ist als die Teile, deutet bei Gemini auf ein fehlendes `thoughtsTokenCount`
hin und wird mit diesem Hinweis abgelehnt. Felder mit «cache» im Namen, die
nicht bekannt sind, erscheinen als Warnung im Ergebnis.

Quellen:

- OpenAI API-Referenz und Leitfäden:
  https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create,
  https://developers.openai.com/api/docs/guides/reasoning,
  https://developers.openai.com/api/docs/guides/prompt-caching;
  OpenAPI-Spezifikation https://github.com/openai/openai-openapi (Commit `0597e6f`).
- Anthropic: Messages-API-Referenz https://docs.claude.com/en/api/messages;
  offizielles SDK https://github.com/anthropics/anthropic-sdk-python (Commit `202db72`),
  Docstring von `Message.usage`: «Total input tokens in a request is the
  summation of `input_tokens`, `cache_creation_input_tokens`, and
  `cache_read_input_tokens`».
- Google: https://ai.google.dev/api/generate-content#UsageMetadata; offizielles SDK
  https://github.com/googleapis/python-genai (Commit `cb1408b`), dort:
  «total … is the sum of `prompt_token_count`, `candidates_token_count`,
  `tool_use_prompt_token_count`, and `thoughts_token_count`».
- Mistral: offizielles SDK https://github.com/mistralai/client-python (Commit `89da0f8`).
- vLLM: https://github.com/vllm-project/vllm, `vllm/entrypoints/serve/engine/protocol.py` (Commit `4eb5df8`).
- Ollama: https://docs.ollama.com/api/usage (Repository ollama/ollama, Commit `66ab848`).

## Preise und Geld

Kosten je Bucket = Menge × Preis / 1'000'000, mit `Decimal` (34 Stellen),
ungerundet gespeichert. Ausweis auf 0.01 mit `ROUND_HALF_UP`; Chargeback
verteilt mit der Methode des grössten Restes, damit die Summe der Anteile dem
gerundeten Total entspricht. Ein Preis ist an eine Gültigkeitsperiode gebunden;
massgebend ist das UTC-Datum des Aufrufs.

Tarif, Modus und Ort: `service_tier` `standard`, `default` oder `unspecified`
bedeutet Standardpreis, `batch` Batch-Preis. Anthropic `speed="fast"` nutzt die
Fast-Mode-Preise, `inference_geo="us"` den Faktor 1.1 auf alle Token-Preise
(nicht auf Preise je Anfrage). Alle anderen Werte (OpenAI `flex`, `priority`,
`scale`; Gemini `flex`, `priority`; Mistral `priority`) haben keinen Preis im
Katalog und führen zu `MissingRateError`.

Währungscodes werden gegen die aktuelle ISO-4217-Liste A.1 der Wartungsstelle
SIX geprüft (178 Codes, über https://github.com/datasets/currency-codes,
Commit `31cfa13`; erzeugt mit `scripts/generate_iso4217.py`).

Stufen nach Prompt-Länge: Massgebend ist die gesamte Eingabe eines Aufrufs
(`input_uncached + cache_read + cache_write`); liegt sie strikt über der
Schwelle, gelten für alle Buckets die Preise der Stufe. So beschreibt Anthropic
die Regel für Claude Haiku 5.5 («A request's prompt length counts all of its
input tokens, including cache reads and cache writes»).

Preisquellen (je zwei übereinstimmende Lesungen):
https://developers.openai.com/api/docs/pricing,
https://ai.google.dev/gemini-api/docs/pricing,
https://platform.claude.com/docs/en/about-claude/pricing (API-IDs:
https://platform.claude.com/docs/about-claude/models/overview),
https://docs.mistral.ai/inference/pricing (API-Namen:
https://docs.mistral.ai/models/model-cards/mistral-medium-3-5-26-04,
https://docs.mistral.ai/models/mistral-small-4-0-26-03). Wechselkurse im Beispiel:
EZB-Referenzkurse vom 1.7.2026,
https://www.ecb.europa.eu/stats/exchange/eurofxref/shared/pdf/2026/07/20260701.pdf.

## Anomalien

Robuster z-Wert: `z = (x - Median) / Skala`, Basis ohne den aktuellen Punkt,
damit ein Ausreisser seine eigene Basis nicht verschiebt. Die MAD wird mit
1.4826 skaliert, damit sie bei Normalverteilung der Standardabweichung
entspricht; die Schwelle 3.5 ist der von Iglewicz und Hoaglin (1993,
*How to Detect and Handle Outliers*) empfohlene Wert für den modifizierten
z-Wert. Die relative Untergrenze der Skala (5 %, bei `weekday` wegen weniger
Vergleichswerte 10 %) bewirkt, dass bei konstanten Reihen erst eine Abweichung
von 17.5 % (35 %) alarmiert; `abs_floor` setzt eine Mindestskala in Franken,
z. B. damit Cent-Beträge bei Kosten nahe 0 nicht alarmieren.

`ewma`: Mittel und Varianz mit Glättung alpha werden **nach** dem Scoring
nachgeführt (`m += a·d`, `v = (1 - a)·(v + a·d²)`); die ersten 7 Punkte dienen
als Aufwärmphase.

`step`: Sprünge zum Vorwert gelten nur, wenn sie relativ **und** absolut
wesentlich sind. Die absolute Schwelle `absolute` ist in Franken zu setzen;
beim Standard 0 gilt nur die relative Schwelle, dann alarmiert auch ein Sprung
von 0 auf 0.01. Mit z. B. `absolute=50` lösen weder Rappenbeträge noch kleine
Prozentsätze bei grossen Beträgen aus.

Invarianten, die mit Hypothesis geprüft werden: konstante Reihen alarmieren
nie; ohne absolute Untergrenze sind die Befunde unabhängig von der Einheit;
ein grösserer Ausreisser erhält nie einen tieferen Schweregrad; Indizes
liegen im gültigen Bereich.

## Prognose

`run_rate`: Durchschnitt × verbleibende Tage. `linear`: Kleinste-Quadrate-
Gerade über die Tagesindizes, Fortschreibung auf die verbleibenden Tage,
negative Werte auf 0. `weekday`: Mittel je Wochentag aus mindestens 7
beobachteten Tagen. Status gegenüber einem Limit: OVER über dem Limit,
AT_RISK ab 90 %.

## Sparanalyse

Caching: Für jede Gruppe (Modell, Präfix) zählt ein Aufruf als cachebar,
wenn der vorherige Aufruf derselben Gruppe höchstens `cache_ttl` zurückliegt
und das Präfix mindestens `min_cacheable_tokens` lang ist. Nicht gecachte
Präfix-Token (`min(Präfix - cache_read, input_uncached)`) werden zum
Cache-Lesepreis neu bepreist. Jede Folge beginnt mit einem Schreibvorgang;
dessen Aufschlag `(Schreibpreis - Input-Preis) × Präfix` wird abgezogen. Als
Schreibpreis gilt die kürzeste im Katalog geführte Lebensdauer, die die
angenommene Cache-Lebensdauer abdeckt (5 Minuten angenommen, Katalog 30m und
12h: 30m). Aufrufe, die sich nicht bepreisen lassen, werden als Hinweis
ausgewiesen und übersprungen.
Modellwechsel und Batch: dieselbe Usage zum Preis des Alternativmodells bzw.
zum Batch-Preis. Die Beträge je Hebel sind nicht addierbar, wenn Hebel
dieselben Aufrufe betreffen.
