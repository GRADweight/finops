"""finops.scope — FinOps-Scope-Konzept (Framework 2025) + Tagging.

FinOps Framework 2025 führt `Scope` als Kernbegriff ein: ein Scope ist
ein Segment von Technologieausgaben, an das FinOps-Konzepte
angewandt werden (s. docs/finops-framework.md — FinOps Framework 2025).
Ein Scope hat:
  - einen Namen (z. B. "KI-Innerdienst")
  - einen Provider-Bereich (IaaS, PaaS, API, On-prem, Hybrid)
  - ein Kostenzentrum / einen Eigentümer
  - Tags (finops.scope.Tagging) für Kostenzuordnung

Tags sind die Grundvoraussetzung für Kostenzuordnung (s.
docs/finops-framework.md "Tagging").  Ohne Tags bleibt ein Scope
ein Haufen unzuordnbarer Zeilen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional
from enum import Enum


class ProviderScope(Enum):
    IAAS = "iaas"             # Bare-GPU, VM, Storage
    PAAS = "paas"             # Managed: SageMaker, Bedrock, Vertex, Cosmos
    API = "api"               # OpenAI, Anthropic, Mistral API
    ON_PREM = "on_prem"       # Eigenes M4, GPU-Server
    HYBRID = "hybrid"         # Gemischt


@dataclass(frozen=True)
class Tagging:
    """Ein Tag-Satz.  Bewusst *erweitbar*: ein neuer Tag ist ein
    neuer Key im Dictionary.  `validate` prüft, dass alle gesetzten
    Werte erlaubte Werte haben (z. B. env in {dev, test, prod})."""
    project: str = ""
    team: str = ""
    cost_center: str = ""
    environment: str = "prod"
    workload: str = ""        # training | inference | batch | eval
    use_case: str = ""        # z. B. "RAG-Innerdienst"
    sensitivity: str = "low"  # low | medium | high  (DSG)
    extra: Dict[str, str] = field(default_factory=dict)

    VALID = {
        "environment": {"dev", "test", "staging", "prod"},
        "sensitivity": {"low", "medium", "high"},
        "workload": {"training", "inference", "batch", "eval", "data", "other"},
    }

    def as_dict(self) -> Dict[str, str]:
        d = {
            "project": self.project,
            "team": self.team,
            "cost_center": self.cost_center,
            "environment": self.environment,
            "workload": self.workload,
            "use_case": self.use_case,
            "sensitivity": self.sensitivity,
        }
        d.update(self.extra)
        return d

    def validate(self) -> List[str]:
        errors: List[str] = []
        for key, allowed in self.VALID.items():
            val = getattr(self, key, None)
            if val and val not in allowed:
                errors.append(f"Tag {key}={val!r} nicht in {sorted(allowed)}")
        return errors

    def key(self) -> str:
        """Stabiler String-Key für Aggregation (z. B. "RAG-Innerdienst|AI-CX|prod")."""
        parts = [f"{k}={v}" for k, v in self.as_dict().items()
                 if k != "extra" and v]
        return "|".join(parts)


@dataclass
class Scope:
    """Ein FinOps-Scope.  Ein Segment von Technologieausgaben.

    Attribut:
      name        : Scope-Bezeichnung (z. B. "KI-Innerdienst-September")
      owner       : Verantwortliche Person / Team (Accountability)
      budget      : CHF / Monat
      tagging     : Standard-Tags für diesen Scope
      provider    : Provider-Bereich
      notes       : Kontext (z. B. welches Use-Case, welches Modell)
    """
    name: str
    owner: str
    budget: float
    tagging: Tagging = field(default_factory=Tagging)
    provider: ProviderScope = ProviderScope.IAAS
    notes: str = ""

    def tag_for(self, **overrides) -> Tagging:
        """Gibt einen Tag zurück, dessen Werte die Overrides überschreiben.
        `use_case` ist immer `self.name` (Standard), es sei denn
        anders überschrieben.

        Beispiel:
          tag_for(use_case="RAG-Innendiest", team="AI-CX",
                  sensitivity="high")
        """
        base = self.tagging.as_dict()
        base["use_case"] = base.get("use_case") or self.name
        base.update(overrides)
        return Tagging(
            project=base.get("project", ""),
            team=base.get("team", ""),
            cost_center=base.get("cost_center", ""),
            environment=base.get("environment", "prod"),
            workload=base.get("workload", ""),
            use_case=base.get("use_case", ""),
            sensitivity=base.get("sensitivity", "low"),
            extra=base.get("extra", {}),
        )

    def audit(self) -> str:
        return (f"Scope '{self.name}' — Owner: {self.owner}, "
                f"Budget {self.budget:.0f} CHF/Mo, "
                f"Provider: {self.provider.value}, "
                f"Tags: {self.tagging.key()}")
