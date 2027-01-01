"""
Core data models for Aladdin AI.

These are the fundamental types used throughout the application.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class PermissionLevel(str, Enum):
    """Permission classification levels for tools and operations."""

    SAFE = "safe"
    CONFIRM = "confirm"
    DANGEROUS = "dangerous"


class ProviderStatus(str, Enum):
    """Status of an AI provider."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class UncertaintyLevel(str, Enum):
    """Uncertainty levels for model responses.

    Per PRD-INT-002, TR-INT-005: explicit uncertainty representation.
    Provider-agnostic, works with MockProvider.
    """

    KNOWN = "known"              # Verified fact, direct knowledge
    RETRIEVED = "retrieved"      # From memory/knowledge base with provenance
    INFERRED = "inferred"        # Model reasoning, not directly verified
    UNCERTAIN = "uncertain"      # Low confidence, needs verification
    SPECULATIVE = "speculative"  # Hypothesis, not evidence-based


@dataclass(frozen=True)
class ToolCall:
    """A tool call requested by the AI model."""

    name: str
    arguments: dict[str, Any]
    call_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Tool name cannot be empty")
        if not isinstance(self.arguments, dict):
            raise ValueError("Arguments must be a dictionary")


@dataclass(frozen=True)
class ToolResult:
    """Result of a tool execution."""

    success: bool
    result: str
    call_id: str
    metadata: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    @classmethod
    def success_result(cls, call_id: str, result: str, metadata: dict | None = None) -> ToolResult:
        return cls(success=True, result=result, call_id=call_id, metadata=metadata or {})

    @classmethod
    def error_result(cls, call_id: str, error: str, metadata: dict | None = None) -> ToolResult:
        return cls(success=False, result="", call_id=call_id, metadata=metadata or {}, error=error)


@dataclass(frozen=True)
class ModelResponse:
    """Response from an AI provider."""

    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    model: str = ""
    provider: str = ""
    # AL-005: Uncertainty representation and judgment fields
    uncertainty: UncertaintyLevel = UncertaintyLevel.INFERRED
    judgment: Any = None  # JudgmentResult - avoided circular import
    consequentiality: Any = None  # ConsequentialityResult - avoided circular import
    # How many earlier messages of the owner did not fit, so the model did not see them.
    left_out: int = 0
    # The reply reached its length limit, so its end is missing.
    cut_off: bool = False

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


@dataclass(frozen=True)
class Session:
    """Represents an active conversation session."""

    id: str
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    ended_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(cls, metadata: dict | None = None) -> Session:
        return cls(id=str(uuid.uuid4())[:8], metadata=metadata or {})


@dataclass(frozen=True)
class Message:
    """A single message in a conversation."""

    role: str  # "user", "assistant", "tool", "system"
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    timestamp: datetime = field(default_factory=datetime.now)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def user(cls, content: str, metadata: dict | None = None) -> Message:
        return cls(role="user", content=content, metadata=metadata or {})

    @classmethod
    def assistant(cls, content: str, tool_calls: list[ToolCall] | None = None, metadata: dict | None = None) -> Message:
        return cls(role="assistant", content=content, tool_calls=tool_calls or [], metadata=metadata or {})

    @classmethod
    def tool(cls, tool_call_id: str, result: str, metadata: dict | None = None) -> Message:
        return cls(role="tool", content=result, tool_call_id=tool_call_id, metadata=metadata or {})

    @classmethod
    def system(cls, content: str, metadata: dict | None = None) -> Message:
        return cls(role="system", content=content, metadata=metadata or {})


@dataclass(frozen=True)
class GenerationParams:
    """Parameters for model generation."""

    temperature: float = 0.7
    max_tokens: int = 4096
    top_p: float = 1.0
    stop_sequences: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Prompt:
    """Assembled prompt sent to the AI provider."""

    messages: list[Message]
    system_instructions: str = ""
    available_tools: list[dict[str, Any]] = field(default_factory=list)
    context_window: int = 4096
    metadata: dict[str, Any] = field(default_factory=dict)


# Task types live in their own module and stay importable from here.
from aladdin.task_models import (  # noqa: E402
    Checkpoint,
    CheckpointContract,
    CheckpointStorage,
    EvidenceCategory,
    ProgressEvidence,
    ResearchAssignment,
    StateTransition,
    Task,
    TaskState,
    VALID_TRANSITIONS,
)
