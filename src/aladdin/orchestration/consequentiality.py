"""
Consequentiality detection for Aladdin AI.

Determines whether a request is consequential based on:
1. Tool classification (CONFIRM/DANGEROUS)
2. Configurable keyword heuristics for conversational requests
"""

from __future__ import annotations

from dataclasses import dataclass

from aladdin.models import ToolCall
from aladdin.personality import PersonalityConfig
from aladdin.tools import ToolRegistry


@dataclass(frozen=True)
class ConsequentialityResult:
    """Result of consequentiality evaluation."""

    is_consequential: bool
    reason: str  # "tool_classification", "keyword_heuristic", "both", "none"
    triggers: list[str]  # List of trigger descriptions
    suggested_approach: str  # "confirmation_required", "advice_recommended", "none"


class ConsequentialityDetector:
    """
    Detects consequential requests using hybrid approach.

    Uses existing tool classifications + configurable keyword heuristics.
    Deterministic, provider-agnostic, never replaces security classification.
    """

    def __init__(
        self,
        personality_config: PersonalityConfig,
        tool_registry: ToolRegistry
    ) -> None:
        self._keywords = personality_config.disagreement.triggers.get("keywords", [])
        self._tool_classifications = personality_config.disagreement.triggers.get(
            "tool_classification", ["confirm", "dangerous"]
        )
        self._tool_registry = tool_registry

    def evaluate(
        self,
        user_message: str,
        tool_calls: list[ToolCall]
    ) -> ConsequentialityResult:
        """
        Evaluate whether a request is consequential.

        Args:
            user_message: The user's input text
            tool_calls: Tool calls returned by the model

        Returns:
            ConsequentialityResult with evaluation details
        """
        triggers = []

        # 1. Check tool classifications
        tool_triggers = self._evaluate_tool_calls(tool_calls)
        if tool_triggers:
            triggers.extend(tool_triggers)

        # 2. Check keyword heuristics
        keyword_triggers = self._evaluate_keywords(user_message)
        if keyword_triggers:
            triggers.extend(keyword_triggers)

        # Determine result
        is_consequential = bool(triggers)

        if not is_consequential:
            return ConsequentialityResult(
                is_consequential=False,
                reason="none",
                triggers=[],
                suggested_approach="none"
            )

        # Determine primary reason
        has_tool_triggers = any("tool" in t.lower() for t in triggers)
        has_keyword_triggers = any("keyword" in t.lower() for t in triggers)

        if has_tool_triggers and has_keyword_triggers:
            reason = "both"
        elif has_tool_triggers:
            reason = "tool_classification"
        else:
            reason = "keyword_heuristic"

        # Determine suggested approach
        triggers_lower = [t.lower() for t in triggers]
        if any("dangerous" in t for t in triggers_lower):
            suggested_approach = "confirmation_required"
        elif any("confirm" in t for t in triggers_lower):
            suggested_approach = "confirmation_required"
        else:
            suggested_approach = "advice_recommended"

        return ConsequentialityResult(
            is_consequential=True,
            reason=reason,
            triggers=triggers,
            suggested_approach=suggested_approach
        )

    def _evaluate_tool_calls(self, tool_calls: list[ToolCall]) -> list[str]:
        """Evaluate tool calls for consequential classifications."""
        triggers = []

        for tool_call in tool_calls:
            tool = self._tool_registry.get(tool_call.name)
            if not tool:
                continue

            classification = tool.schema.classification
            if classification.value in self._tool_classifications:
                triggers.append(
                    f"{classification.value} tool: {tool_call.name}"
                )

        return triggers

    def _evaluate_keywords(self, user_message: str) -> list[str]:
        """Evaluate user message for consequential keywords."""
        triggers = []
        message_lower = user_message.lower()

        for keyword in self._keywords:
            if keyword.lower() in message_lower:
                triggers.append(f"keyword: {keyword}")

        return triggers
