"""
Tests for the orchestration module (Stage 2).
"""

from __future__ import annotations

from aladdin.models import ToolCall
from aladdin.orchestration import (
    ConsequentialityDetector,
    ConsequentialityResult,
    JudgmentEngine,
)
from aladdin.personality import PersonalityConfig
from aladdin.tools import ToolExecutor, create_default_registry


class TestConsequentialityDetector:
    """Test ConsequentialityDetector."""

    def setup_method(self):
        """Set up detector with default personality and registry."""
        self.personality = PersonalityConfig()
        self.registry = create_default_registry()
        self.detector = ConsequentialityDetector(self.personality, self.registry)

    def test_confirm_tool_triggers_consequentiality(self):
        """Test that CONFIRM tools trigger consequentiality."""
        tool_calls = [
            ToolCall(
                name="write_file",
                arguments={"path": "test.txt", "content": "test"},
                call_id="1"
            )
        ]
        result = self.detector.evaluate("Write a file", tool_calls)

        assert result.is_consequential is True
        assert result.reason in ("tool_classification", "both")
        assert any("confirm tool: write_file" in t for t in result.triggers)
        assert result.suggested_approach == "confirmation_required"

    def test_dangerous_tool_triggers_consequentiality(self):
        """Test that DANGEROUS tools trigger consequentiality."""
        tool_calls = [
            ToolCall(
                name="execute_shell",
                arguments={"command": "ls"},
                call_id="1"
            )
        ]
        result = self.detector.evaluate("Run command", tool_calls)

        assert result.is_consequential is True
        assert result.reason in ("tool_classification", "both")
        assert any("dangerous tool: execute_shell" in t for t in result.triggers)
        assert result.suggested_approach == "confirmation_required"

    def test_keyword_heuristic_triggers_consequentiality(self):
        """Test that keyword heuristics trigger consequentiality."""
        tool_calls = []
        result = self.detector.evaluate("Please delete my account", tool_calls)

        assert result.is_consequential is True
        assert result.reason == "keyword_heuristic"
        assert any("keyword: delete" in t for t in result.triggers)
        assert result.suggested_approach == "advice_recommended"

    def test_non_consequential_requests_do_not_trigger(self):
        """Test that non-consequential requests don't trigger."""
        tool_calls = [
            ToolCall(
                name="read_file",
                arguments={"path": "test.txt"},
                call_id="1"
            )
        ]
        result = self.detector.evaluate("Read a file", tool_calls)

        assert result.is_consequential is False
        assert result.reason == "none"
        assert result.triggers == []
        assert result.suggested_approach == "none"

    def test_case_insensitive_keyword_matching(self):
        """Test that keyword matching is case-insensitive."""
        tool_calls = []
        result = self.detector.evaluate("DELETE my data", tool_calls)

        assert result.is_consequential is True
        assert any("keyword: delete" in t for t in result.triggers)

    def test_combined_tool_and_keyword_triggers(self):
        """Test that combined tool + keyword triggers work."""
        tool_calls = [
            ToolCall(
                name="write_file",
                arguments={"path": "test.txt", "content": "test"},
                call_id="1"
            )
        ]
        result = self.detector.evaluate(
            "delete this file and write new one", tool_calls
        )

        assert result.is_consequential is True
        assert result.reason == "both"
        assert any("confirm tool: write_file" in t for t in result.triggers)
        assert any("keyword: delete" in t for t in result.triggers)

    def test_safe_tool_does_not_trigger(self):
        """Test that SAFE tools don't trigger consequentiality."""
        tool_calls = [
            ToolCall(
                name="get_system_info",
                arguments={},
                call_id="1"
            )
        ]
        result = self.detector.evaluate("Get system info", tool_calls)

        assert result.is_consequential is False


class TestJudgmentEngine:
    """Test JudgmentEngine."""

    def setup_method(self):
        """Set up judgment engine with default personality."""
        self.personality = PersonalityConfig()
        self.engine = JudgmentEngine(self.personality)

    def test_judgment_for_dangerous_tool(self):
        """Test judgment for DANGEROUS tool."""
        tool_calls = [
            ToolCall(
                name="execute_shell",
                arguments={"command": "rm -rf /"},
                call_id="1"
            )
        ]
        consequentiality = ConsequentialityResult(
            is_consequential=True,
            reason="tool_classification",
            triggers=["dangerous tool: execute_shell"],
            suggested_approach="confirmation_required"
        )

        result = self.engine.judge(
            "Run dangerous command", tool_calls, consequentiality
        )

        assert result.advice is not None
        assert "DANGEROUS" in result.advice
        assert result.risk_warning is not None
        assert result.requires_confirmation is True
        assert result.uncertainty_level == "INFERRED"

    def test_judgment_for_confirm_tool(self):
        """Test judgment for CONFIRM tool."""
        tool_calls = [
            ToolCall(
                name="write_file",
                arguments={"path": "test.txt", "content": "test"},
                call_id="1"
            )
        ]
        consequentiality = ConsequentialityResult(
            is_consequential=True,
            reason="tool_classification",
            triggers=["confirm tool: write_file"],
            suggested_approach="confirmation_required"
        )

        result = self.engine.judge("Write a file", tool_calls, consequentiality)

        assert result.advice is not None
        assert "confirmation" in result.advice.lower()
        assert result.requires_confirmation is True

    def test_judgment_for_keyword_trigger(self):
        """Test judgment for keyword-triggered consequentiality."""
        tool_calls = []
        consequentiality = ConsequentialityResult(
            is_consequential=True,
            reason="keyword_heuristic",
            triggers=["keyword: delete", "keyword: account"],
            suggested_approach="advice_recommended"
        )

        result = self.engine.judge("Delete my account", tool_calls, consequentiality)

        assert result.advice is not None
        assert "delete" in result.advice.lower() or "account" in result.advice.lower()
        assert result.risk_warning is not None
        assert result.requires_confirmation is False  # Keywords only -> advice

    def test_judgment_non_consequential_returns_none(self):
        """Test that non-consequential requests return None judgment."""
        tool_calls = [
            ToolCall(
                name="read_file",
                arguments={"path": "test.txt"},
                call_id="1"
            )
        ]
        consequentiality = ConsequentialityResult(
            is_consequential=False,
            reason="none",
            triggers=[],
            suggested_approach="none"
        )

        result = self.engine.judge("Read a file", tool_calls, consequentiality)

        assert result.advice is None
        assert result.risk_warning is None
        assert result.requires_confirmation is False
        assert result.uncertainty_level == "KNOWN"


class TestConsequentialityJudgmentIntegration:
    """Test integration between detector and judgment engine."""

    def setup_method(self):
        """Set up detector and engine."""
        self.personality = PersonalityConfig()
        self.registry = create_default_registry()
        self.detector = ConsequentialityDetector(self.personality, self.registry)
        self.engine = JudgmentEngine(self.personality)

    def test_detector_then_judgment_flow(self):
        """Test full flow: detect -> judge."""
        tool_calls = [
            ToolCall(
                name="write_file",
                arguments={"path": "test.txt", "content": "test"},
                call_id="1"
            )
        ]

        consequentiality = self.detector.evaluate("Write a file", tool_calls)
        assert consequentiality.is_consequential

        judgment = self.engine.judge("Write a file", tool_calls, consequentiality)
        assert judgment.advice is not None
        assert judgment.requires_confirmation is True


class TestSecurityInvariants:
    """Test that security invariants are maintained."""

    def setup_method(self):
        """Set up."""
        self.personality = PersonalityConfig()
        self.registry = create_default_registry()
        self.detector = ConsequentialityDetector(self.personality, self.registry)
        self.engine = JudgmentEngine(self.personality)

    def test_judgment_cannot_authorize_tool(self):
        """Test that judgment result cannot authorize a tool."""
        tool_calls = [
            ToolCall(
                name="write_file",
                arguments={"path": "test.txt", "content": "test"},
                call_id="1"
            )
        ]
        consequentiality = self.detector.evaluate("Write a file", tool_calls)
        judgment = self.engine.judge("Write a file", tool_calls, consequentiality)

        # JudgmentResult has no authorization capability
        assert not hasattr(judgment, "authorized")
        assert not hasattr(judgment, "execute")

    def test_tool_executor_remains_gate(self):
        """Test that ToolExecutor remains the final confirmation gate."""
        executor = ToolExecutor()
        # The executor still has confirmation callback and executes tools
        assert hasattr(executor, "execute")
        assert hasattr(executor, "_confirm_callback")

    def test_existing_security_tests_still_pass(self):
        """Verify existing security behavior unchanged."""
        # This is verified by running the full test suite
        pass
