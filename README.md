# gradweight-finops

LLM-Kosten messen, zuordnen und steuern. Python-Bibliothek und Kommandozeile
der GRADweight GmbH, ohne Laufzeit-Abhängigkeiten im Kern.

## In English

`gradweight-finops` turns raw LLM usage objects (OpenAI Chat Completions and
Responses, Anthropic Messages, Google Gemini, Mistral, vLLM, Ollama) into
mutually exclusive token buckets and prices them with `Decimal` against a price
catalog that records source URL and retrieval date for every entry. It imports
and validates FOCUS 1.2 cost exports, converts currencies only with explicit,
dated exchange rates, and offers budgets, forecasts, cost anomaly detection, a
fail-closed model router and a data-based savings analysis whose assumptions
are printed with every result. Documentation is in German; code identifiers
are English.

## Worum es geht

Die Rechnung eines LLM-Anbieters kommt am Ende der Periode, aggregiert und
ohne Bezug zu Teams oder Anwendungen. Wer Kosten pro Aufruf misst, stösst auf drei
Fehlerquellen:

1. **Token-Buckets.** Anbieter zählen gecachte Token unterschiedlich: bei OpenAI
   und Gemini sind sie in der Eingabe enthalten, bei Anthropic nicht. Wer das
   vermischt, zählt doppelt oder zu wenig.
2. **Preise.** Listenpreise ändern sich, teils mit angekündigten Enddaten. Ein
   Preis ohne Quelle und Stand ist nicht prüfbar.
3. **Währungen.** Preise in USD, Budgets in CHF, Rechnungen in EUR: Summen über
   gemischte Währungen sind wertlos.

Das Paket deckt die FinOps-Phasen *Inform* (messen, zuordnen), *Optimize*
(Modellwahl, Sparanalyse) und *Operate* (Budget, Prognose, Anomalien) für den
Scope «KI» ab.

## Konzepte

- **FinOps Framework.** Die FinOps Foundation definiert einen Scope als
  «a segment of technology-related spending to which FinOps Practitioners apply
  FinOps concepts» (Framework-Fassung 2025). `Scope` bündelt hier
  Verantwortung und Standard-Tags; zugeordnet wird über Tags (`team`,
  `cost_center`, …), explizite Tags überschreiben die Standard-Tags.
- **FOCUS.** Die *FinOps Open Cost and Usage Specification* vereinheitlicht
  Kostenexporte. Geprüft wird gegen Version 1.2 (Tag `v1.2` des
  Spezifikations-Repositorys, Commit `7296e31`): 21 Pflichtspalten, erlaubte
  Werte, Zahlen- und Zeitformate. `EffectiveCost` verteilt Vorauszahlungen
  (amortisiert, für Showback und Trends), `BilledCost` entspricht der Rechnung.
- **Exklusive Buckets.** Jede Usage wird zu `input_uncached`, `cache_read`,
  `cache_write` (je Lebensdauer), `output` und `reasoning`. Herleitung und
  Quellen je Anbieter: [docs/methoden.md](docs/methoden.md).

## Installation

Python 3.10 bis 3.14. Nicht auf PyPI, noch ohne Release-Tag: Diese Fassung
liegt bis zur Übernahme in `main` auf dem Branch `feat/qualitaet` (nach einem
Release den Tag angeben, z. B. `@v0.4.0`):

```bash
pip install "gradweight-finops @ git+https://github.com/GRADweight/finops@feat/qualitaet"
pip install "gradweight-finops[parquet] @ git+https://github.com/GRADweight/finops@feat/qualitaet"
```

Import-Name `gradweight_finops`, Kommandozeile `gradweight-finops` oder
`python -m gradweight_finops`. (Der Name `finops` ist auf PyPI bereits
vergeben.)

## Schnellstart

Ein Aufruf über die OpenAI Responses API mit Cache-Lese- und
Cache-Schreibvorgängen, bepreist mit dem mitgelieferten Katalog und in CHF
umgerechnet mit den EZB-Referenzkursen vom 1. Juli 2026:

```pycon
>>> from datetime import datetime, timezone
>>> from decimal import Decimal
>>> from gradweight_finops import CostMeter, FxRates, PriceCatalog
>>> fx = FxRates.from_file("examples/fx-ecb-2026-07-01.json")
>>> meter = CostMeter(PriceCatalog.default(), reporting_currency="CHF", fx=fx)
>>> usage = {
...     "input_tokens": 12000,
...     "input_tokens_details": {
...         "cached_tokens": 4000,
...         "cache_write_tokens": 7000,
...         "cache_write_tokens_details": {"ttl_30m_tokens": 3000, "ttl_12h_tokens": 4000},
...     },
...     "output_tokens": 800,
...     "output_tokens_details": {"reasoning_tokens": 512},
...     "total_tokens": 12800,
... }
>>> rec = meter.record(
...     "gpt-6.1-sol",
...     usage,
...     tags={"team": "support"},
...     timestamp=datetime(2026, 10, 26, 9, 0, tzinfo=timezone.utc),
... )
>>> for line in rec.cost.lines:
...     print(f"{line.bucket:<16}{line.quantity:>6} x {line.rate:>5} USD/1M = {line.amount}")
input             1000 x  2.00 USD/1M = 0.002
cache_read        4000 x  0.10 USD/1M = 0.0004
cache_write_12h   4000 x  5.00 USD/1M = 0.02
cache_write_30m   3000 x  2.50 USD/1M = 0.0075
output             288 x 10.00 USD/1M = 0.00288
reasoning          512 x 10.00 USD/1M = 0.00512
>>> rec.cost.total
Money(amount=Decimal('0.03790'), currency='USD')
>>> rec.reporting.amount.quantize(Decimal("0.000001")), rec.fx_as_of
(Decimal('0.030745'), datetime.date(2026, 7, 1))
>>> rec.cost.source, rec.cost.retrieved
('https://developers.openai.com/api/docs/pricing', datetime.date(2026, 10, 26))

```

Jeder `CallRecord` trägt den Audit-Trail: normalisierte Usage, Preisquelle und
Stand, Wechselkurs und Stichtag, Betrag in Berichtswährung. Einzelkosten
bleiben ungerundet; gerundet wird erst im Bericht (0.01, kaufmännisch,
Rappenrundung 0.05 wählbar).

## Usage-Formate der Anbieter

`normalize_usage` erkennt das Format an eindeutigen Feldern oder nimmt es
explizit entgegen (`format="anthropic"`, `"mistral"`, `"vllm"`, …). Unbekannte
oder mehrdeutige Formen lösen `UsageShapeError` aus; widersprüchliche Summen
ebenfalls (mit `strict=False` als Warnung).

```pycon
>>> from gradweight_finops import normalize_usage
>>> def buckets(payload, **kw):
...     u = normalize_usage(payload, **kw)
...     return u.format.value, u.input_uncached, u.cache_read, u.cache_write, u.output, u.reasoning
>>> # OpenAI Chat Completions: Cache und Reasoning sind Teilmengen
>>> chat = {"prompt_tokens": 2000, "completion_tokens": 900}
>>> chat["prompt_tokens_details"] = {"cached_tokens": 1536}
>>> chat["completion_tokens_details"] = {"reasoning_tokens": 640}
>>> buckets(chat)
('openai_chat', 464, 1536, 0, 260, 640)
>>> # OpenAI Responses (Beispiel aus dem Reasoning-Leitfaden)
>>> resp = {"input_tokens": 75, "input_tokens_details": {"cached_tokens": 0}}
>>> resp |= {"output_tokens": 1186, "output_tokens_details": {"reasoning_tokens": 1024}}
>>> buckets(resp)
('openai_responses', 75, 0, 0, 162, 1024)
>>> # Anthropic: input_tokens ist exklusiv, Cache in eigenen Feldern
>>> claude = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 2}
>>> claude["cache_creation_input_tokens"] = 3
>>> claude["cache_creation"] = {"ephemeral_5m_input_tokens": 1, "ephemeral_1h_input_tokens": 2}
>>> buckets(claude)
('anthropic', 10, 2, 3, 5, 0)
>>> # Gemini: Thinking-Token kommen zu candidatesTokenCount hinzu
>>> meta = {"promptTokenCount": 24, "cachedContentTokenCount": 10}
>>> meta |= {"candidatesTokenCount": 32768, "thoughtsTokenCount": 400, "totalTokenCount": 33192}
>>> buckets({"usageMetadata": meta})
('gemini', 14, 10, 0, 32768, 400)
>>> # Mistral und vLLM liefern das OpenAI-Chat-Format
>>> mistral = {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25}
>>> mistral["prompt_tokens_details"] = {"cached_tokens": 12}
>>> buckets(mistral, format="mistral")
('openai_chat', 8, 12, 0, 5, 0)
>>> # Ollama nativ (Beispiel aus der Ollama-Dokumentation)
>>> buckets({"prompt_eval_count": 11, "prompt_eval_cached_count": 8, "eval_count": 18})
('ollama', 3, 8, 0, 18, 0)
>>> buckets({"input_tokens": 10, "output_tokens": 2})
Traceback (most recent call last):
...
gradweight_finops.usage.UsageShapeError: Mehrdeutige Usage {input_tokens, output_tokens} ohne Detailfelder: Anthropic (exklusiv) oder OpenAI Responses (inklusiv)? Format explizit angeben, z. B. format='anthropic'.

```

Von den 14 Testfixtures (`tests/fixtures/provider_usage.py`) sind 9 wörtlich
aus offizieller Dokumentation oder offiziellen SDKs übernommen; 5 sind nach den
dort beschriebenen Feldern konstruiert oder ergänzt und so gekennzeichnet. Jede
Fixture nennt ihre Quelle.

Tarif (`service_tier`), Fast Mode (`speed`) und Verarbeitungsort
(`inference_geo`) werden mitgelesen und nur bepreist, wenn der Katalog sie
belegt; `flex`, `priority` oder `scale` führen zu `MissingRateError` statt zu
einem falschen Standardpreis. Bei OpenAI steht `service_tier` in der Antwort,
nicht in `usage`.

## Preise

Der Katalog ist eine TOML-Datei (`src/gradweight_finops/data/prices.toml`):
Preise pro 1'000'000 Token für Input, Cache-Lesen, Cache-Schreiben je
Lebensdauer, Output und optional Reasoning (fehlt dieser Preis, wird Reasoning
zum Output-Preis abgerechnet), dazu Batch-Preise, Gültigkeitsperioden, Quelle
und Stand. Fehlt für einen verbrauchten Bucket der Preis, ist das ein Fehler.

Mitgeliefert sind nur Einträge, die an der Quelle eindeutig ablesbar waren:

| Anbieter | Modell | Gültig | Input | Cache lesen | Output | Stand |
|---|---|---|---:|---:|---:|---|
| openai | gpt-6-astra | offen | 10.00 | 1.00 | 50.00 | 2026-10-26 |
| openai | gpt-6.1-sol | offen | 2.00 | 0.10 | 10.00 | 2026-10-26 |
| openai | gpt-6-luna | offen | 0.10 | 0.01 | 0.50 | 2026-10-26 |
| google | gemini-4-argon | bis 2026-11-30 | 2.00 | 0.10 | 10.00 | 2026-10-26 |
| google | gemini-4-argon | ab 2026-12-01 | 4.00 | 0.20 | 20.00 | 2026-10-26 |
| google | gemini-3.8-flash | bis 2026-12-31 | 0.75 | 0.075 | 3.75 | 2026-10-26 |
| google | gemini-3.8-flash | ab 2027-01-01 | 1.50 | 0.15 | 7.50 | 2026-10-26 |
| anthropic | claude-fable-5-1 | offen | 10 | 0.25 | 50 | 2026-10-27 |
| anthropic | claude-opus-5-5 | offen | 4 | 0.20 | 20 | 2026-10-27 |
| anthropic | claude-sonnet-5-5 | offen | 2 | 0.10 | 10 | 2026-10-27 |
| anthropic | claude-haiku-5-5 | offen | 0.10 | 0.01 | 0.50 | 2026-10-27 |
| anthropic | claude-haiku-5-5 | offen, Prompt > 100000 Token | 0.50 | 0.05 | 2.50 | 2026-10-27 |
| mistral | mistral-medium-3-5 | offen | 1.5 | 0.15 | 7.5 | 2026-10-27 |
| mistral | mistral-small-2603 | offen | 0.15 | 0.015 | 0.6 | 2026-10-27 |

USD je 1M Token, Standard-Tarif; Cache-Schreibpreise je Lebensdauer,
Batch-Preise und der Preis der Anthropic-Websuche (0.01 USD je Suche) stehen in
der Datei, ebenso Anthropic Fast Mode und der Faktor 1.1 für
`inference_geo="us"`. Stufen nach Prompt-Länge (`PromptTier`) gelten für den ganzen
Aufruf: Bei `claude-haiku-5-5` kostet ein Aufruf mit mehr als 100'000
Eingabe-Token (inklusive Cache lesen und schreiben) in allen Buckets den
höheren Preis. **Listenpreise ändern sich.** Vor jeder Abrechnung die Quellen
prüfen; `gradweight-finops prices check --max-age-days 90` meldet Einträge,
deren Stand älter ist (Exit-Code 1), die CI zeigt das als Warnung. Eigene oder
vertraglich vereinbarte Preise kommen über eine Override-Datei, die alle
Einträge desselben Modells ersetzt:

```pycon
>>> from datetime import date
>>> from gradweight_finops import PriceCatalog
>>> override = PriceCatalog.from_mapping(
...     {
...         "price": [
...             {
...                 "provider": "beispiel",
...                 "model": "eigenes-modell",
...                 "currency": "USD",
...                 "source": "Rahmenvertrag 2026-07",
...                 "retrieved": "2026-10-01",
...                 "standard": {
...                     "input": "2.70",
...                     "output": "13.50",
...                     "cache_read": "0.27",
...                     "cache_write": {"5m": "3.375", "1h": "5.40"},
...                 },
...                 "default_cache_ttl": "5m",
...             }
...         ]
...     }
... )
>>> catalog = PriceCatalog.default().with_overrides(override)
>>> catalog.lookup("eigenes-modell", on=date(2026, 10, 26)).source
'Rahmenvertrag 2026-07'

```

(Modell und Werte im Override-Beispiel sind erfunden.)

## Währungen

`FxRates` enthält Basiswährung, Kurse, Stichtag und Quelle; es gibt keine
eingebauten Kurse. Konvention wie bei der EZB: `rates["USD"] = 1.1383` heisst
1 EUR = 1.1383 USD.

```pycon
>>> from gradweight_finops import Money
>>> fx.convert(Money(Decimal("2.50"), "USD"), "EUR").rounded()
Money(amount=Decimal('2.20'), currency='EUR')
>>> Money(Decimal("1"), "CHF") + Money(Decimal("1"), "USD")
Traceback (most recent call last):
...
gradweight_finops.money.CurrencyMismatchError: Währungen gemischt: CHF und USD. Vorher mit FxRates in eine Berichtswährung umrechnen.

```

Berichte (Meter, Showback, FOCUS-Zusammenfassung, Sparanalyse) rechnen jede
Position in **eine** Berichtswährung um, Standard CHF.

## FOCUS-1.2-Import

`read_focus_csv` (und `read_focus_parquet` mit dem Extra `parquet`) prüft
Pflichtspalten, NULL-Regeln, erlaubte Werte, Numeric Format, Zeitformat
`YYYY-MM-DDTHH:mm:ssZ`, ISO-4217-Währung, Tags als JSON-Objekt,
ServiceSubcategory gegen ServiceCategory und das `x_`-Präfix eigener Spalten.
Verstösse werden mit Zeile und Regel gemeldet; `x_`-Spalten bleiben erhalten.

```pycon
>>> from gradweight_finops import read_focus_csv
>>> ds = read_focus_csv("examples/focus-1.2-ai-sample.csv")
>>> ds.is_valid, len(ds.rows), ds.extension_columns
(True, 8, ('x_ModelName', 'x_TokenType'))
>>> ds.summarize(ai_only=True).total, ds.summarize(ai_only=True, cost_basis="BilledCost").total
(Money(amount=Decimal('79.49'), currency='USD'), Money(amount=Decimal('151.56'), currency='USD'))
>>> for key, money in ds.summarize(
...     ai_only=True, group_by=("tag:team",), currency="CHF", fx=fx
... ).as_rows():
...     print(key[0], money.rounded())
support 64.35 CHF
marketing 3.41 CHF
(nicht zugeordnet) -3.28 CHF

```

Die Differenz zwischen 151.56 und 79.49 USD ist die Vorauszahlung: In
`BilledCost` steht sie voll im September, in `EffectiveCost` ist sie auf die
gedeckte Nutzung verteilt. Die Beispieldatei ist synthetisch.

## Anomalien

Analysiert werden Tageskosten (`CostMeter.daily_costs()` oder CSV
`date,cost`), nicht Zeitstempel. Methoden:

| Methode | Basis | Skala | Standard |
|---|---|---|---|
| `mad` | Median der letzten 14 Tage ohne den aktuellen | max(1.4826·MAD, 5 % des Medians, `abs_floor`) | Schwelle 3.5 |
| `weekday` | Median desselben Wochentags der letzten 4 Wochen | max(1.4826·MAD, 10 % des Medians, `abs_floor`) | Schwelle 3.5 |
| `ewma` | Exponentiell gewichteter Mittelwert, alpha 0.3 | max(EW-Standardabweichung, 5 % des Mittels) | Schwelle 3.5 |
| `step` | Vorwert | Sprung relativ ≥ 50 % **und** absolut ≥ `absolute` (Standard 0: nur relativ) | Vorwert 0 zählt als unendlich |

Schweregrade sind geordnet (LOW < MEDIUM < HIGH ab dem 1-, 1.5- bzw.
3-Fachen der Schwelle). Die Untergrenze der Skala verhindert, dass eine
konstante Reihe (MAD = 0) nie oder bei jedem Rappen alarmiert. Die Schwelle
3.5 für robuste z-Werte stammt von Iglewicz und Hoaglin (1993). Begründung
der Parameter in [docs/methoden.md](docs/methoden.md).

```pycon
>>> import csv
>>> from gradweight_finops import detect
>>> rows = list(csv.DictReader(open("examples/daily-costs.csv")))
>>> days = [date.fromisoformat(r["date"]) for r in rows]
>>> costs = [Decimal(r["cost"]) for r in rows]
>>> detect(costs, "mad", days=days)
[]
>>> [(a.day.isoformat(), a.severity.name) for a in detect(costs, "weekday", days=days)]
[('2026-10-17', 'HIGH')]

```

Der Samstag mit 118 statt rund 22 CHF liegt unter dem Werktagsniveau und fällt
nur mit Wochentagsbasis auf.

## Budget und Prognose

```pycon
>>> from gradweight_finops import Budget, forecast_period
>>> budget = Budget("KI Oktober", Money(Decimal("3000"), "CHF"))
>>> daily = list(zip(days, costs))
>>> fc = forecast_period(daily, date(2026, 10, 1), date(2026, 10, 31), method="weekday")
>>> (
...     fc.observed_through,
...     fc.projected_total.quantize(Decimal("0.01")),
...     fc.status(budget.limit.amount).name,
... )
(datetime.date(2026, 10, 25), Decimal('3396.06'), 'OVER')

```

`run_rate` (Tagesdurchschnitt), `linear` (Kleinste-Quadrate-Trend, negative
Werte auf 0 begrenzt) und `weekday` (Mittel je Wochentag) sind Punktprognosen
ohne Unsicherheitsband. `Budget` meldet OK, WARNING (ab 80 %) und EXCEEDED
(ab 100 %); ein Budget von 0 mit Ausgabe ist überschritten. `Budget.enforce`
prüft eine geschätzte Ausgabe vor dem Aufruf.

## Router

Der Router wählt das günstigste Modell, das **alle** Prüfungen besteht. Er
lehnt ab, wenn Profil, Datenstandort (CH, EU, US), Freigabe für die
Schutzstufe (öffentlich, intern, vertraulich, streng vertraulich),
Kontextfenster oder Preis fehlen. Mindestqualität und Kostenobergrenze prüft er,
wenn die Anfrage sie verlangt; fehlt dann die Qualitätsmessung für die
Aufgabe, lehnt er ebenfalls ab.

```pycon
>>> from gradweight_finops import (
...     ModelProfile,
...     Residency,
...     ResidencyPolicy,
...     RouteRequest,
...     Router,
...     Sensitivity,
... )
>>> router = Router(
...     PriceCatalog.default(),
...     [
...         ModelProfile(
...             "gpt-6.1-sol",
...             residency=Residency.US,
...             max_sensitivity=Sensitivity.INTERNAL,
...             quality={"zusammenfassung": 0.90},
...             context_window=128_000,
...         ),
...         ModelProfile(
...             "gemini-3.8-flash",
...             residency=Residency.EU,
...             max_sensitivity=Sensitivity.CONFIDENTIAL,
...             quality={"zusammenfassung": 0.86},
...             context_window=128_000,
...         ),
...     ],
...     ResidencyPolicy.example(),
...     fx=fx,
... )
>>> request = RouteRequest(
...     "zusammenfassung",
...     Sensitivity.CONFIDENTIAL,
...     input_tokens=8000,
...     expected_output_tokens=600,
...     on=date(2026, 10, 26),
...     min_quality=0.85,
... )
>>> print(router.route(request).explain())
Gewählt: gemini-3.8-flash (günstigstes zulässiges Modell)
- gemini-3.8-flash: zulässig, geschätzt 0.01 CHF: Standort EU erlaubt; freigegeben bis «vertraulich»; Qualität 0.86 >= 0.85
- gpt-6.1-sol: abgelehnt, geschätzt 0.02 CHF: Standort US für «vertraulich» nicht erlaubt; freigegeben nur bis «intern»; Qualität 0.90 >= 0.85
>>> router.route(request, candidates=["neues-modell"]).reason
'Abgelehnt: kein zulässiges Modell für «vertraulich»'

```

Alle Profilwerte im Beispiel (Standort, Freigabe, Qualität, Kontextfenster)
sind erfunden, nicht Eigenschaften der genannten Modelle. In der Praxis stammen
sie aus Verträgen und eigener Evaluation. `ResidencyPolicy.example()` ist eine
Beispielpolitik, keine Rechtsberatung; welche Daten wohin dürfen, entscheidet
das Unternehmen, etwa nach dem Datenschutzgesetz (DSG, revidiert in Kraft seit
1.9.2023).

## Sparanalyse

`analyze_savings` bewertet gemessene Aufrufe statt pauschaler Prozentsätze:

- **Caching:** gleiche Präfixe (`prefix_hash`, `prefix_tokens`) innerhalb der
  angenommenen Cache-Lebensdauer; bewertet mit Input- minus Cache-Lesepreis,
  abzüglich Cache-Schreibaufschlag je Folge.
- **Modellwechsel:** nur mit eigenen Qualitätsmessungen je Aufgabe und
  Mindestqualität; die gleiche Usage wird mit dem günstigeren Modell neu
  bepreist.
- **Batch:** als nicht interaktiv markierte Aufrufe, sofern der Katalog einen
  Batch-Preis führt.

```bash
gradweight-finops savings examples/usage-log.jsonl \
  --fx examples/fx-ecb-2026-07-01.json --quality examples/quality.json
```

Der Bericht nennt jede Annahme (Cache-Lebensdauer, Mindestlänge, gleiche
Token-Mengen trotz anderer Tokenizer, Herkunft der Batch-Eignung). Die
Beispieldaten sind synthetisch.

## Kommandozeile

| Befehl | Zweck |
|---|---|
| `normalize FILE` | Anbieter-Usage normalisieren (JSON) |
| `cost FILE --model M` | Kostenrechnung mit Preisquelle |
| `prices list` / `prices check` | Katalog anzeigen, Alter prüfen |
| `focus validate FILE` / `focus summary FILE` | FOCUS prüfen, zusammenfassen |
| `anomalies FILE` / `forecast FILE` | Tageskosten analysieren, hochrechnen |
| `showback LOG` / `savings LOG` | Usage-Protokoll (JSONL) zuordnen, Sparanalyse |
| `bench` | FinOps-Bench ausführen |

Exit-Codes: 0 in Ordnung, 1 Befund, 2 Eingabefehler.

## FinOps-Bench

`gradweight-finops bench` führt 52 deterministische Fälle in 10 Kategorien
aus, jeder mit nachgerechneter Begründung; 9 Fälle sichern frühere Fehler ab.
Die Baseline speichert je Fall einen Fingerabdruck des Ergebnisses: Jede
Änderung eines Ergebnisses lässt die Tests scheitern, bis die Baseline bewusst
mit `scripts/make_baseline.py` neu geschrieben wird.

## Grenzen

- **Preise:** nur die oben gelisteten Listenpreise, ohne Rabatte, ohne
  OpenAI-Langkontext-Tarife und OpenAI-Aufschläge für Regional Processing,
  ohne Tarife `flex`, `priority` und `scale` (Fehler statt Standardpreis),
  ohne Audio- und Bildtarife (Audio-Token führen zu einem Fehler) und ohne
  Speicherkosten für Kontext-Caches. Anthropic-Batch- und Fast-Mode-Preise für
  Cache-Token sind nicht tabelliert und fehlen (Fehler statt Schätzung). Keine
  automatische Aktualisierung.
- **Usage:** Die Behandlung von Gemini `toolUsePromptTokenCount` als normale
  Eingabe und von OpenAI `cache_write_tokens` im Chat-Format als Teil von
  `prompt_tokens` ist aus den Feldbeschreibungen abgeleitet, nicht aus einer
  ausdrücklichen Abrechnungsregel. Anthropic-Compaction-Iterationen werden
  nicht abgerechnet (Fehler im strikten Modus).
- **FOCUS:** geprüft wird gegen 1.2. Version 1.3 ergänzt Pflichtspalten
  (`HostProviderName`, `ServiceProviderName`), 1.4 entfernt `ProviderName`
  und `PublisherName`; Dateien nach 1.3 oder 1.4 melden die abweichenden
  Spalten als Verstoss. Regeln, die Kontext ausserhalb der Datei brauchen
  (z. B. Abgleich mit der Rechnung), werden nicht geprüft.
- **Statistik:** Anomalien und Prognosen sind einfache, erklärbare Verfahren
  ohne Unsicherheitsband; sie ersetzen keine Prüfung durch Menschen.
- **Router und Sparanalyse** entscheiden nur mit den Angaben, die man ihnen
  gibt (Qualitätsmessungen, Standorte, Freigaben). Sie sind keine
  Rechtsberatung und keine Kostenzusage.
- **Kein Betrieb:** keine Proxy- oder Gateway-Funktion, keine Datenbank, kein
  Dashboard; Daten liegen im Speicher des Aufrufers.

## Entwicklung

Beiträge: [CONTRIBUTING.md](CONTRIBUTING.md). Änderungen:
[CHANGELOG.md](CHANGELOG.md). Sicherheitsmeldungen: [SECURITY.md](SECURITY.md).

## Lizenz und Kontakt

MIT, siehe [LICENSE](LICENSE). Kontakt: mail@gradweight.ch
