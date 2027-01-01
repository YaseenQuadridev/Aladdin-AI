"""
Task, checkpoint and evidence types (ENG-ORCH-001, OB-001).

Kept apart from the conversation types in ``aladdin.models``, which re-exports them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Literal

# ---------------------------------------------------------------------------
# Task lifecycle (ENG-ORCH-001 / ENG-COMP-014)
# ---------------------------------------------------------------------------


class TaskState(str, Enum):
    """Valid task lifecycle states per OB-001 specification.

    Fourteen documented states preserving exact semantics from the design document.
    CANCELLED state removed per OB-001 §4.1; transitions formerly via CANCELLED
    now route through HUMAN_REVIEW or FAILED as appropriate.
    """

    QUEUED = "queued"
    INITIALIZING = "initializing"
    PLANNING = "planning"
    IMPLEMENTING = "implementing"
    FALLBACK = "fallback"
    EVALUATING = "evaluating"
    RECOVERY_ATTEMPT = "recovery_attempt"
    ESCALATING = "escalating"
    VERIFYING = "verifying"
    CHECKPOINT = "checkpoint"
    COMPLETED = "completed"
    FAILED = "failed"
    SAFE_STOP = "safe_stop"
    HUMAN_REVIEW = "human_review"


# Valid state transitions: from -> {to1, to2, ...}
# Enforced by the orchestrator; unknown/invalid states fail safely.
# CANCELLED state removed per OB-001 §4.1; transitions formerly via CANCELLED
# now route through HUMAN_REVIEW or FAILED as appropriate.
# M2 adds what a safe stop needs: SAFE_STOP from every running state (no transition
# led there before), PLANNING -> FAILED, and EVALUATING and VERIFYING -> HUMAN_REVIEW.
VALID_TRANSITIONS: dict[TaskState, set[TaskState]] = {
    # QUEUED -> INITIALIZING or FAILED
    TaskState.QUEUED: {TaskState.INITIALIZING, TaskState.FAILED},
    # INITIALIZING -> PLANNING or FAILED or HUMAN_REVIEW
    TaskState.INITIALIZING: {TaskState.PLANNING, TaskState.FAILED, TaskState.HUMAN_REVIEW},
    # PLANNING -> IMPLEMENTING or CHECKPOINT or FAILED or HUMAN_REVIEW
    TaskState.PLANNING: {
        TaskState.IMPLEMENTING,
        TaskState.CHECKPOINT,
        TaskState.FAILED,
        TaskState.HUMAN_REVIEW,
    },
    # IMPLEMENTING -> EVALUATING or CHECKPOINT or FAILED or HUMAN_REVIEW
    TaskState.IMPLEMENTING: {
        TaskState.EVALUATING,
        TaskState.CHECKPOINT,
        TaskState.FAILED,
        TaskState.HUMAN_REVIEW,
    },
    # FALLBACK -> IMPLEMENTING or EVALUATING or FAILED
    TaskState.FALLBACK: {TaskState.IMPLEMENTING, TaskState.EVALUATING, TaskState.FAILED},
    # EVALUATING -> VERIFYING or CHECKPOINT or FAILED or HUMAN_REVIEW
    TaskState.EVALUATING: {
        TaskState.VERIFYING,
        TaskState.CHECKPOINT,
        TaskState.FAILED,
        TaskState.HUMAN_REVIEW,
    },
    # RECOVERY_ATTEMPT -> IMPLEMENTING or EVALUATING or FAILED
    TaskState.RECOVERY_ATTEMPT: {
        TaskState.IMPLEMENTING,
        TaskState.EVALUATING,
        TaskState.FAILED,
    },
    # ESCALATING -> HUMAN_REVIEW or FAILED
    TaskState.ESCALATING: {TaskState.HUMAN_REVIEW, TaskState.FAILED},
    # VERIFYING -> COMPLETED or CHECKPOINT or FAILED or HUMAN_REVIEW
    TaskState.VERIFYING: {
        TaskState.COMPLETED,
        TaskState.CHECKPOINT,
        TaskState.FAILED,
        TaskState.HUMAN_REVIEW,
    },
    # CHECKPOINT -> PLANNING (resume) or IMPLEMENTING (resume) or COMPLETED (final)
    TaskState.CHECKPOINT: {
        TaskState.PLANNING,
        TaskState.IMPLEMENTING,
        TaskState.COMPLETED,
    },
    # COMPLETED, FAILED, SAFE_STOP, HUMAN_REVIEW are terminal
    TaskState.COMPLETED: set(),
    TaskState.FAILED: set(),
    TaskState.SAFE_STOP: set(),
    TaskState.HUMAN_REVIEW: set(),
}
for _targets in VALID_TRANSITIONS.values():
    if _targets:
        _targets.add(TaskState.SAFE_STOP)


@dataclass(frozen=True)
class Task:
    """Represents a unit of work through the agentic lifecycle.

    Every task has:
    - Unique task ID
    - User request
    - Creation timestamp
    - Current state
    - Task plan (structured execution plan)
    - Agent execution records (Primary/Research/Reviewer traces)
    - Checkpoint reference (for recovery)
    - Final outcome
    - Error information when applicable
    """

    id: str
    user_request: str
    created_at: datetime = field(default_factory=datetime.now)
    current_state: TaskState = TaskState.QUEUED
    task_plan: dict[str, Any] = field(default_factory=dict)
    agent_records: dict[str, list[dict[str, Any]]] = field(
        default_factory=lambda: {"primary": [], "research": [], "reviewer": []}
    )
    checkpoint: Checkpoint | None = None
    final_outcome: str | None = None
    error_info: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def can_transition_to(self, target: TaskState) -> bool:
        """Check if a state transition is valid."""
        return target in VALID_TRANSITIONS.get(self.current_state, set())

    def transition_to(self, target: TaskState) -> "Task | None":
        """Attempt a state transition; returns None if invalid."""
        if not self.can_transition_to(target):
            return None
        # Create new task with updated state (frozen dataclass -> new instance)
        from aladdin.task_models import Task

        return Task(
            id=self.id,
            user_request=self.user_request,
            created_at=self.created_at,
            current_state=target,
            task_plan=self.task_plan,
            agent_records=self.agent_records,
            checkpoint=self.checkpoint,
            final_outcome=self.final_outcome,
            error_info=self.error_info,
            metadata=self.metadata,
        )


# ---------------------------------------------------------------------------
# Provider-independent research assignment model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ResearchAssignment:
    """A bounded research assignment given to the Research Agent."""

    assignment_id: str
    task_id: str
    query: str
    scope: str  # e.g. "hardware_requirements", "performance_comparison"
    max_sources: int
    timeout_seconds: int
    completed: bool = False
    findings: dict[str, Any] | None = None
    uncertainty: str = "unknown"

# ---------------------------------------------------------------------------
# StateTransition validator
# ---------------------------------------------------------------------------

class StateTransition:
    """Validates state transitions per OB-001 specification.

    Provides enforced transition validation, terminal-state prevention,
    and clear error messages. Does not silently repair invalid state.
    """

    @staticmethod
    def validate(current_state: TaskState, target: TaskState) -> bool:
        """Validate a state transition.

        Returns True if the transition is valid, False otherwise.
        Unknown/invalid states fail safely (return False).
        """
        valid_transitions = VALID_TRANSITIONS.get(current_state, set())
        if target in valid_transitions:
            return True
        # Prevent transitions out of terminal states
        terminal_states = {
            TaskState.COMPLETED,
            TaskState.FAILED,
            TaskState.SAFE_STOP,
            TaskState.HUMAN_REVIEW,
        }
        if current_state in terminal_states and target not in valid_transitions:
            return False
        return False

    @staticmethod
    def validate_and_transition(task: Task, target: TaskState) -> Task | None:
        """Validate a transition and return new task if valid.

        Returns the new Task instance if the transition is valid,
        or None if invalid (does not modify the original task).
        """
        if StateTransition.validate(task.current_state, target):
            return task.transition_to(target)
        return None

# ---------------------------------------------------------------------------
# CheckpointContract - Pydantic model per OB-001 §4.2
# ---------------------------------------------------------------------------
from pydantic import BaseModel, ConfigDict, Field


class CheckpointContract(BaseModel):
    """Where a task stopped, per OB-001 section 4.2 as limited by D-001.

    Version 2 has no request summary, outputs or evidence, because task text must
    never reach storage. ``content_digest`` ties the checkpoint to the text that the
    orchestrator holds in memory. Unknown fields are rejected.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]{1,64}$")
    state: TaskState
    stage: str = Field(..., pattern=r"^[a-z_]{1,32}$")
    sequence: int = Field(..., ge=1)
    model_calls: int = Field(default=0, ge=0)
    corrections: int = Field(default=0, ge=0)
    content_digest: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    integrity_hash: str = Field(default="", pattern=r"^([0-9a-f]{64})?$")
    version: Literal[2] = 2
    created_at: datetime = Field(default_factory=datetime.now)


Checkpoint = CheckpointContract

# ---------------------------------------------------------------------------
# CheckpointStorage - Abstract interface per OB-001 §5.1
# ---------------------------------------------------------------------------

from typing import Optional, Protocol

class CheckpointStorage(Protocol):
    """Abstract interface for checkpoint persistence per OB-001 §5.1.

    Defines the contract for checkpoint storage backends. Concrete
    implementations must provide the specified methods. No concrete
    persistence backend is implemented in this milestone.
    """

    def save_checkpoint(self, checkpoint: CheckpointContract) -> bool:
        """Save a checkpoint to the storage backend.

        Returns True if the checkpoint was saved successfully,
        False otherwise (e.g., storage error, incompatible backend).
        """
        ...

    def load_checkpoint(self, task_id: str) -> Optional[CheckpointContract]:
        """Load a checkpoint for the given task_id.

        Returns the CheckpointContract if found, or None if no
        checkpoint exists for this task.
        """
        ...

    def list_checkpoint_ids(self) -> list[str]:
        """List all task IDs that have checkpoints saved.

        Returns a list of task IDs. May be empty if no checkpoints
        have been saved.
        """
        ...

    def delete_checkpoint(self, task_id: str) -> bool:
        """Delete the checkpoint for the given task_id.

        Returns True if the checkpoint was deleted successfully,
        False if no checkpoint existed for this task.
        """
        ...

    def checkpoint_exists(self, task_id: str) -> bool:
        """Check if a checkpoint exists for the given task_id.

        Returns True if a checkpoint exists, False otherwise.
        """
        ...

# ---------------------------------------------------------------------------
# ProgressEvidence per OB-001 §7.2
# ---------------------------------------------------------------------------

from enum import Enum as StrEnum

class EvidenceCategory(StrEnum):
    """Four evidence categories per OB-001 §7.2.

    Keeps evidence separate from assumptions and model-generated claims.
    """
    ACTIVITY = "activity"        # What activity occurred
    PROGRESS = "progress"        # Progress toward completion
    CORRECTNESS = "correctness"  # Correctness of outputs/results
    ACCEPTANCE = "acceptance"    # User/ stakeholder acceptance


class ProgressEvidence:
    """Evidence structure for OB-001 §7.2.

    Preserves the four evidence categories:
    - Activity: what activity occurred
    - Progress: progress toward completion
    - Correctness: correctness of outputs/results
    - Acceptance: user/stakeholder acceptance

    Evidence is kept separate from assumptions and model-generated claims.
    """

    def __init__(
        self,
        activity: str | None = None,
        progress: str | None = None,
        correctness: str | None = None,
        acceptance: str | None = None,
    ):
        self.activity = activity
        self.progress = progress
        self.correctness = correctness
        self.acceptance = acceptance

    def to_dict(self) -> dict[str, str | None]:
        """Convert to dictionary representation."""
        return {
            "activity": self.activity,
            "progress": self.progress,
            "correctness": self.correctness,
            "acceptance": self.acceptance,
        }

    @classmethod
    def from_dict(cls, data: dict[str, str | None]) -> "ProgressEvidence":
        """Create ProgressEvidence from dictionary."""
        return cls(
            activity=data.get("activity"),
            progress=data.get("progress"),
            correctness=data.get("correctness"),
            acceptance=data.get("acceptance"),
        )

    def __bool__(self) -> bool:
        """Return True if any evidence category has content."""
        return any(
            getattr(self, cat) is not None
            for cat in ["activity", "progress", "correctness", "acceptance"]
        )

    def __str__(self) -> str:
        """String summary of evidence."""
        parts = []
        if self.activity:
            parts.append(f"activity: {self.activity}")
        if self.progress:
            parts.append(f"progress: {self.progress}")
        if self.correctness:
            parts.append(f"correctness: {self.correctness}")
        if self.acceptance:
            parts.append(f"acceptance: {self.acceptance}")
        return " | ".join(parts) if parts else "No evidence recorded"
