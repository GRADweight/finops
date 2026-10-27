# Changelog

Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [0.4.0] – 2026-10-26

Grundlegende Überarbeitung. Nicht rückwärtskompatibel.

### Geändert
- Import-Name `gradweight_finops` statt `finops` (der Name `finops` ist auf PyPI
  vergeben); Kommandozeile `gradweight-finops`, Python ab 3.10.
- Geldbeträge durchgehend mit `Decimal` und expliziten Rundungsregeln.
- Preiskatalog als TOML-Datei mit Quelle und Stand je Eintrag,
  Gültigkeitsperioden, Stufen nach Prompt-Länge, Cache-Schreibpreisen je
  Lebensdauer, Batch-Preisen und Preisen je Anfrage (z. B. Websuche).
  Enthalten: OpenAI, Google Gemini, Anthropic und Mistral.
- Router entscheidet fail-closed mit Datenstandort und Schutzstufe und
  begründet jede Entscheidung.
- Doku auf README und `docs/methoden.md` gekürzt; interne Dokumente entfernt.

### Hinzugefügt
- Usage-Normalisierung für OpenAI Chat und Responses, Anthropic, Gemini,
  Mistral, vLLM und Ollama mit Fixtures aus Anbieter-Dokumentation und SDKs.
- `FxRates` mit Stichtag und Quelle; Berichte in einer Berichtswährung.
- FOCUS-1.2-Import aus CSV und Parquet mit Validierung gegen die
  Spezifikation (generiert aus dem Tag v1.2).
- Anomalie-Methoden `weekday` und `ewma`; Prognose `linear` und `weekday`.
- Datenbasierte Sparanalyse (Caching, Modellwechsel, Batch) mit ausgewiesenen
  Annahmen; Usage-Protokoll im JSONL-Format.
- CI mit Lint, Typprüfung, Tests (3.10, 3.12, 3.13), Paket-Smoke-Test,
  gitleaks und pip-audit.

### Behoben
- OpenAI-Chat-Usage (`prompt_tokens`, `completion_tokens`) ergab still 0.
- Anthropic: `cache_read_input_tokens` wurde vom bereits exklusiven
  `input_tokens` abgezogen, `cache_creation_input_tokens` ignoriert.
- Anomalien: kein Alarm bei MAD = 0 und bei Sprüngen von 0; Schweregrade
  wurden als Text verglichen; der Meter analysierte Zeitstempel statt Kosten.
- EUR-Umrechnung war invertiert; Berichte mischten USD und CHF.
- Explizite Tags wurden ohne Scope ignoriert (Operator-Präzedenz).
- Router liess nicht konfigurierte Modelle für hochsensible Daten zu.
- Nicht belegte 128k-Preisstufe und veraltete Modelle aus dem Katalog entfernt.
- Bench-Baseline deckte nicht alle Fälle ab; das Regressionstor prüft jetzt
  Vollständigkeit und Ergebnis-Fingerabdrücke.
- Tarif, Geschwindigkeitsmodus und Verarbeitungsort (`service_tier`, `speed`,
  `inference_geo`) wurden ignoriert; jetzt bepreist (Batch, Anthropic Fast Mode,
  US-Aufschlag) oder als Fehler gemeldet (z. B. `flex`, `priority`).
- Router liess Modelle ohne bekanntes Kontextfenster zu.
- Meter belastete das Budget, bevor die Tags geprüft waren (jetzt atomar).
- Sparanalyse brach bei einem nicht bepreisbaren Aufruf ab; Cache-Schreibpreis
  passte nicht zur angenommenen Lebensdauer.
- Usage-Protokoll akzeptierte `"batch": "false"` als Batch.
- Kommandozeile: ungültige Zahlen und Qualitätsdateien führten zu Tracebacks
  statt Exit-Code 2.
- Showback- und Sparbericht summentreu gerundet; CSV- und Markdown-Zellen
  gegen Formel- und Tabellen-Injection geschützt.
- Währungen werden gegen die ISO-4217-Liste geprüft; `Money` lehnt NaN ab.
- sdist enthält `docs/`; Tests laufen aus dem entpackten sdist.
