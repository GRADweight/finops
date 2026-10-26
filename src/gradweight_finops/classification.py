"""Datenklassifizierung und Datenstandort (Residenz) als explizite Typen.

Die vier Schutzstufen folgen der in Schweizer Unternehmen üblichen
Einteilung. Welche Stufe an welchen Standort darf, ist eine
Unternehmensentscheidung (`ResidencyPolicy` im Router), keine Vorgabe
dieses Pakets und keine Rechtsberatung.
"""

from __future__ import annotations

from enum import Enum, IntEnum

__all__ = ["Residency", "Sensitivity"]


class Sensitivity(IntEnum):
    """Schutzstufe der Daten eines Aufrufs; höherer Wert = schutzbedürftiger."""

    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    STRICTLY_CONFIDENTIAL = 3

    @property
    def label(self) -> str:
        return {
            Sensitivity.PUBLIC: "öffentlich",
            Sensitivity.INTERNAL: "intern",
            Sensitivity.CONFIDENTIAL: "vertraulich",
            Sensitivity.STRICTLY_CONFIDENTIAL: "streng vertraulich",
        }[self]

    @classmethod
    def parse(cls, value: str | int | Sensitivity) -> Sensitivity:
        if isinstance(value, Sensitivity):
            return value
        if isinstance(value, int):
            return cls(value)
        key = value.strip().upper().replace(" ", "_").replace("-", "_")
        aliases = {
            "OEFFENTLICH": "PUBLIC",
            "ÖFFENTLICH": "PUBLIC",
            "INTERN": "INTERNAL",
            "VERTRAULICH": "CONFIDENTIAL",
            "STRENG_VERTRAULICH": "STRICTLY_CONFIDENTIAL",
        }
        try:
            return cls[aliases.get(key, key)]
        except KeyError:
            raise ValueError(f"Unbekannte Schutzstufe {value!r}") from None


class Residency(str, Enum):
    """Ort der Datenverarbeitung durch das Modell."""

    CH = "CH"
    EU = "EU"
    US = "US"
