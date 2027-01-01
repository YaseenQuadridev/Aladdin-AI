"""
Judgment engine for Aladdin AI.

Provides rule-based advice/risk warnings for consequential requests.
Does NOT authorize execution - ToolExecutor remains the authorization gate.
"""

from __future__ import annotations

from dataclasses import dataclass

from aladdin.models import ToolCall
from aladdin.orchestration.consequentiality import ConsequentialityResult
from aladdin.personality import PersonalityConfig


@dataclass(frozen=True)
class JudgmentResult:
    """Result of judgment evaluation."""

    advice: str | None
    risk_warning: str | None
    requires_confirmation: bool
    uncertainty_level: str  # Known, Retrieved, Inferred, Uncertain, Speculative


class JudgmentEngine:
    """
    Rule-based judgment engine for consequential requests.

    Produces advice and risk warnings but NEVER authorizes execution.
    ToolExecutor remains the sole authorization gate.
    """

    def __init__(self, personality_config: PersonalityConfig) -> None:
        self._config = personality_config

    def judge(
        self,
        user_message: str,
        tool_calls: list[ToolCall],
        consequentiality: ConsequentialityResult
    ) -> JudgmentResult:
        """
        Generate judgment for a consequential request.

        Args:
            user_message: The user's input text
            tool_calls: Tool calls returned by the model
            consequentiality: Result from ConsequentialityDetector

        Returns:
            JudgmentResult with advice, risk warning, and confirmation requirement
        """
        if not consequentiality.is_consequential:
            return JudgmentResult(
                advice=None,
                risk_warning=None,
                requires_confirmation=False,
                uncertainty_level="KNOWN"
            )

        # Generate advice based on triggers
        advice_parts = []
        risk_warnings = []

        # Analyze triggers
        triggers_lower = [t.lower() for t in consequentiality.triggers]
        has_dangerous = any("dangerous" in t for t in triggers_lower)
        has_confirm = any("confirm" in t for t in triggers_lower)
        has_keyword = any("keyword" in t for t in triggers_lower)

        # Tool-based advice
        if has_dangerous:
            advice_parts.append(
                "This action is classified as DANGEROUS and could cause irreversible changes."
            )
            risk_warnings.append(
                "DANGEROUS tool requested - this may modify or delete data permanently."
            )

        if has_confirm:
            advice_parts.append(
                "This action requires confirmation as it modifies your data or environment."
            )
            risk_warnings.append(
                "CONFIRM tool requested - please review the action before proceeding."
            )

        # Keyword-based advice
        if has_keyword:
            keyword_triggers = [t for t in consequentiality.triggers if "keyword" in t.lower()]
            keywords = [t.replace("keyword: ", "") for t in keyword_triggers]
            advice_parts.append(
                f"This request involves potentially consequential topics: {', '.join(keywords)}."
            )
            risk_warnings.append(
                "Consider the implications before proceeding with this request."
            )

        # Combine advice
        advice = " ".join(advice_parts) if advice_parts else None
        risk_warning = " ".join(risk_warnings) if risk_warnings else None

        # Determine if confirmation is required
        requires_confirmation = has_dangerous or has_confirm

        # Uncertainty level for judgment
        uncertainty_level = "INFERRED"  # Rule-based judgment

        return JudgmentResult(
            advice=advice,
            risk_warning=risk_warning,
            requires_confirmation=requires_confirmation,
            uncertainty_level=uncertainty_level
        )
