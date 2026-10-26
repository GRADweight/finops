"""Scopes und Tags für die Kostenzuordnung (Allocation).

Das FinOps Framework (FinOps Foundation, Fassung 2025) definiert einen
Scope als «a segment of technology-related spending to which FinOps
Practitioners apply FinOps concepts». Hier ist ein `Scope` ein solches
Segment mit verantwortlicher Stelle und Standard-Tags; die eigentliche
Zuordnung zu Team, Kostenstelle oder Projekt geschieht über Tags.

Vorrang: explizit beim Aufruf übergebene Tags überschreiben die
Standard-Tags des Scopes Schlüssel für Schlüssel.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from .money import Money

__all__ = ["UNALLOCATED", "Scope", "TagPolicy", "merge_tags"]

#: Gruppenname für Kosten ohne den gesuchten Tag bzw. Wert.
UNALLOCATED = "(nicht zugeordnet)"


def _check_tags(tags: Mapping[str, str], where: str) -> dict[str, str]:
    clean: dict[str, str] = {}
    for key, value in tags.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{where}: Tag-Schlüssel muss ein nicht-leerer String sein")
        if not isinstance(value, str):
            raise ValueError(f"{where}: Tag {key!r} muss ein String sein, ist {value!r}")
        clean[key] = value
    return clean


def merge_tags(base: Mapping[str, str], overrides: Mapping[str, str] | None) -> dict[str, str]:
    """Verbindet Standard-Tags mit expliziten Tags; explizit gewinnt."""
    merged = _check_tags(base, "Standard-Tags")
    if overrides:
        merged.update(_check_tags(overrides, "Tags"))
    return merged


@dataclass(frozen=True)
class Scope:
    """Segment von Technologieausgaben mit Verantwortung und Standard-Tags."""

    name: str
    owner: str
    default_tags: Mapping[str, str] = field(default_factory=dict)
    budget: Money | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Scope braucht einen Namen")
        if not self.owner.strip():
            raise ValueError(f"Scope {self.name!r} braucht eine verantwortliche Stelle (owner)")
        clean = _check_tags(self.default_tags, f"Scope {self.name!r}")
        object.__setattr__(self, "default_tags", MappingProxyType(clean))

    def tags_for(self, overrides: Mapping[str, str] | None = None) -> dict[str, str]:
        return merge_tags(self.default_tags, overrides)


@dataclass(frozen=True)
class TagPolicy:
    """Pflicht-Tags und erlaubte Werte; Grundlage für die Allocation-Abdeckung."""

    required: tuple[str, ...] = ("team", "cost_center", "environment")
    allowed: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: {"environment": frozenset({"dev", "test", "staging", "prod"})}
    )

    def violations(self, tags: Mapping[str, str]) -> list[str]:
        problems = [f"Pflicht-Tag {key!r} fehlt" for key in self.required if not tags.get(key)]
        for key, allowed in sorted(self.allowed.items()):
            value = tags.get(key)
            if value and value not in allowed:
                problems.append(f"Tag {key}={value!r} nicht erlaubt (erlaubt: {sorted(allowed)})")
        return problems

    def is_complete(self, tags: Mapping[str, str]) -> bool:
        return not self.violations(tags)
