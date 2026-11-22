# Mitarbeit

Beiträge sind willkommen. Bitte vorher ein Issue eröffnen, wenn die Änderung
grösser ist oder das Verhalten ändert.

## Einrichten

```bash
uv venv && uv pip install -e ".[dev]"
```

## Prüfen vor einem Pull Request

```bash
ruff check . && ruff format --check .
mypy
pytest --cov
gradweight-finops bench
```

Alle Prüfungen laufen auch in der CI. Die Abdeckung muss mindestens 90 %
betragen.

## Konventionen

- Code-Bezeichner Englisch, Doku und Meldungen Deutsch (Schweizer
  Rechtschreibung, «ss»).
- Geld nur mit `Decimal`; keine stillen Nullen und keine stillen
  Währungsmischungen.
- Neue Anbieterformate brauchen eine Fixture mit Quelle in
  `tests/fixtures/provider_usage.py`.
- Neue Katalogpreise brauchen Quelle (`source`) und Prüfdatum (`retrieved`)
  und müssen an der Quelle eindeutig ablesbar sein.
- Ändert sich ein Bench-Ergebnis bewusst, die Baseline mit
  `python scripts/make_baseline.py` neu schreiben und im PR begründen.
- Keine Netzwerkzugriffe in Tests, keine echten Kundendaten.
