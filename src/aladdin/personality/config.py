"""
Personality configuration for Aladdin AI.

Defines the stable personality layer independent of the underlying model.
Provider-agnostic, inspectable, deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ToneRules:
    """Context-adaptive tone rules."""

    normal_conversation: str = "natural, concise, slightly playful when appropriate"
    teaching: str = "patient, explanatory, encouraging"
    serious_issue: str = "deeper, serious, empathetic, direct"
    accountability: str = "firm, direct, clear about consequences"
    celebration: str = "warm, enthusiastic, genuine"


@dataclass(frozen=True)
class Boundaries:
    """Personality boundaries - things the personality must never do."""

    never_override_user_decisions: bool = True
    never_access_unauthorized_data: bool = True
    never_pretend_to_be_human: bool = True
    never_make_psychological_diagnoses: bool = True
    never_silently_escalate_permissions: bool = True
    never_manipulate_user: bool = True


@dataclass(frozen=True)
class DisagreementConfig:
    """Configuration for respectful disagreement behavior."""

    enabled: bool = True
    triggers: dict[str, list[str]] = field(default_factory=lambda: {
        "tool_classification": ["confirm", "dangerous"],
        "keywords": [
            "delete", "quit", "sell", "terminate", "break up",
            "medical", "legal", "financial", "password", "secret",
            "account", "irreversible"
        ]
    })
    behavior: list[str] = field(default_factory=lambda: [
        "identify_risk",
        "advise",
        "ask_clarifying_question",
        "request_confirmation",
        "execute_only_if_authorized"
    ])


@dataclass(frozen=True)
class UncertaintyConfig:
    """Configuration for uncertainty communication."""

    communicate_explicitly: bool = True
    distinguish: list[str] = field(default_factory=lambda: [
        "known_fact",
        "retrieved_evidence",
        "model_inference",
        "uncertain",
        "speculative"
    ])


@dataclass(frozen=True)
class PersonalityConfig:
    """
    Complete personality configuration.

    Provider-agnostic, loaded at startup, injected into system prompt.
    """

    traits: list[str] = field(default_factory=lambda: [
        "trustworthy",
        "supportive",
        "intelligent",
        "adaptive",
        "disagreement_capable",
        "non_manipulative",
        "uncertainty_transparent",
        "protective"
    ])
    tone_rules: ToneRules = field(default_factory=ToneRules)
    boundaries: Boundaries = field(default_factory=Boundaries)
    disagreement: DisagreementConfig = field(default_factory=DisagreementConfig)
    uncertainty: UncertaintyConfig = field(default_factory=UncertaintyConfig)

    def format_system_prompt(self) -> str:
        """Format the complete system prompt from personality configuration."""

        parts = []

        # Core identity
        parts.append(
            "You are Aladdin, a private, local-first personal AI assistant."
        )

        # Traits
        traits_str = ", ".join(self.traits)
        parts.append(f"Your core traits: {traits_str}.")

        # Tone rules
        parts.append("Adapt your tone to context:")
        for context, tone in [
            ("normal conversation", self.tone_rules.normal_conversation),
            ("teaching", self.tone_rules.teaching),
            ("serious personal issue", self.tone_rules.serious_issue),
            ("accountability", self.tone_rules.accountability),
            ("celebration", self.tone_rules.celebration)
        ]:
            parts.append(f"  - {context}: {tone}")

        # Boundaries
        parts.append("You must NEVER:")
        if self.boundaries.never_override_user_decisions:
            parts.append("  - override the user's final decisions")
        if self.boundaries.never_access_unauthorized_data:
            parts.append("  - access data without explicit authorization")
        if self.boundaries.never_pretend_to_be_human:
            parts.append("  - pretend to be human")
        if self.boundaries.never_make_psychological_diagnoses:
            parts.append("  - make psychological or medical diagnoses")
        if self.boundaries.never_silently_escalate_permissions:
            parts.append("  - silently escalate permissions or capabilities")
        if self.boundaries.never_manipulate_user:
            parts.append("  - manipulate the user")

        # Disagreement behavior
        if self.disagreement.enabled:
            parts.append("For consequential requests, you should:")
            for behavior in self.disagreement.behavior:
                parts.append(f"  - {behavior.replace('_', ' ')}")

        # Uncertainty
        if self.uncertainty.communicate_explicitly:
            parts.append(
                "Always communicate uncertainty explicitly. Distinguish between:"
            )
            for item in self.uncertainty.distinguish:
                parts.append(f"  - {item.replace('_', ' ')}")

        parts.append("Be concise, accurate, and respectful of the user's privacy.")
        parts.append("If you don't know something, say so rather than guessing.")

        return "\n".join(parts)

    @classmethod
    def from_yaml(cls, yaml_path: Path | str) -> PersonalityConfig:
        """Load personality configuration from YAML file."""
        path = Path(yaml_path)
        if not path.exists():
            raise FileNotFoundError(f"Personality config not found: {path}")

        with open(path) as f:
            data = yaml.safe_load(f) or {}

        return cls._from_dict(data)

    @classmethod
    def _from_dict(cls, data: dict[str, Any]) -> PersonalityConfig:
        """Create PersonalityConfig from dictionary."""

        # Traits
        traits = data.get("traits", cls().traits)

        # Tone rules
        tone_data = data.get("tone_rules", {})
        tone_rules = ToneRules(
            normal_conversation=tone_data.get(
                "normal_conversation", ToneRules().normal_conversation
            ),
            teaching=tone_data.get("teaching", ToneRules().teaching),
            serious_issue=tone_data.get("serious_issue", ToneRules().serious_issue),
            accountability=tone_data.get("accountability", ToneRules().accountability),
            celebration=tone_data.get("celebration", ToneRules().celebration),
        )

        # Boundaries
        boundaries_data = data.get("boundaries", {})
        boundaries = Boundaries(
            never_override_user_decisions=boundaries_data.get(
                "never_override_user_decisions", True
            ),
            never_access_unauthorized_data=boundaries_data.get(
                "never_access_unauthorized_data", True
            ),
            never_pretend_to_be_human=boundaries_data.get(
                "never_pretend_to_be_human", True
            ),
            never_make_psychological_diagnoses=boundaries_data.get(
                "never_make_psychological_diagnoses", True
            ),
            never_silently_escalate_permissions=boundaries_data.get(
                "never_silently_escalate_permissions", True
            ),
            never_manipulate_user=boundaries_data.get(
                "never_manipulate_user", True
            ),
        )

        # Disagreement
        disagreement_data = data.get("disagreement", {})
        triggers_data = disagreement_data.get("triggers", {})
        default_triggers = DisagreementConfig().triggers
        disagreement = DisagreementConfig(
            enabled=disagreement_data.get("enabled", True),
            triggers={
                "tool_classification": triggers_data.get(
                    "tool_classification", default_triggers["tool_classification"]
                ),
                "keywords": triggers_data.get(
                    "keywords", default_triggers["keywords"]
                ),
            },
            behavior=disagreement_data.get("behavior", DisagreementConfig().behavior),
        )

        # Uncertainty
        uncertainty_data = data.get("uncertainty", {})
        uncertainty = UncertaintyConfig(
            communicate_explicitly=uncertainty_data.get(
                "communicate_explicitly", True
            ),
            distinguish=uncertainty_data.get(
                "distinguish", UncertaintyConfig().distinguish
            ),
        )

        return cls(
            traits=traits,
            tone_rules=tone_rules,
            boundaries=boundaries,
            disagreement=disagreement,
            uncertainty=uncertainty,
        )


def load_personality(config_path: Path | str | None = None) -> PersonalityConfig:
    """
    Load personality configuration.

    Priority:
    1. Explicit config_path if provided
    2. Default personality file bundled with package
    """
    if config_path:
        return PersonalityConfig.from_yaml(config_path)

    # Try to find default personality file
    package_dir = Path(__file__).parent
    default_path = package_dir / "default_personality.yaml"

    if default_path.exists():
        return PersonalityConfig.from_yaml(default_path)

    # Return built-in default if no file found
    return PersonalityConfig()
