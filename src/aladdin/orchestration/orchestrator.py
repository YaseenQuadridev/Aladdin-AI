"""Runs a task through the three agents in small, resumable steps (M2, M3).

    start -> plan -> research (0 or more) -> draft -> check -> review -> finished
                          ^                    ^         |        |
                          +--------------------+---------+--------+  (limited corrections)

Rules this module keeps:

- The orchestrator alone changes task states, along ``VALID_TRANSITIONS``.
- A checkpoint is saved before and after each step. Whatever interrupts a step, the
  task stays at its last checkpoint and ``run`` continues from there.
- Model calls are counted before they are made, so repeated interruptions cannot get
  around the limits.
- Task text lives only in this object's memory. Checkpoints and audit records carry
  ids, states and counts. Tasks therefore do not survive closing the program.
- ``guard.check`` runs before every model call, save and result. Its exception passes
  through untouched, and a reply that arrives after a logout is dropped.
- The caller must use ``discard_all`` at logout and shutdown.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import asdict, dataclass, replace
from enum import Enum
from typing import Any, Protocol

from aladdin import reminders
from aladdin.models import GenerationParams, Message, Prompt
from aladdin.orchestration.agents import (
    MAX_QUESTION_CHARS,
    Finding,
    MessageTooLong,
    PrimaryAgent,
    ResearchAgent,
    ReviewerAgent,
    Verdict,
    clean_reply,
)
from aladdin.orchestration.checkpoints import (
    CheckpointError,
    CheckpointSealer,
    InMemoryCheckpointStore,
)
from aladdin.providers.base import BaseProvider, ProviderError
from aladdin.task_models import (
    CheckpointContract,
    CheckpointStorage,
    StateTransition,
    TaskState,
)


class Guard(Protocol):
    """The part of ``aladdin.runtime.StateGuard`` used here."""

    def request(self) -> AbstractContextManager[Any]: ...

    def check(self, ticket: Any) -> None: ...

    def commit(self, ticket: Any, action: Callable[[], Any]) -> Any: ...


class Audit(Protocol):
    """The part of ``aladdin.runtime.AuditWriter`` used here."""

    def record(self, event: str, **facts: Any) -> Any: ...


class TaskError(Exception):
    """The task is unknown, already running or was discarded."""


class Step(str, Enum):
    START = "start"
    PLAN = "plan"
    RESEARCH = "research"
    DRAFT = "draft"
    CHECK = "check"
    REVIEW = "review"
    END = "end"


_STEP_STATE = {
    Step.START: TaskState.INITIALIZING,
    Step.PLAN: TaskState.PLANNING,
    Step.RESEARCH: TaskState.IMPLEMENTING,
    Step.DRAFT: TaskState.IMPLEMENTING,
    Step.CHECK: TaskState.EVALUATING,
    Step.REVIEW: TaskState.VERIFYING,
}
# Local reasoning models count hidden thinking as reply tokens. Without extra room the
# visible reply can come back empty.
REASONING_ROOM = 1000
# One local call has taken over three minutes, far past the chat default.
TASK_CALL_TIMEOUT_SECONDS = 300.0
# Tokens are only estimated. English has about 4 characters in one, other scripts fewer.
_CHARS_PER_TOKEN = 3.5
_PROBLEM_NOTES = {
    "": "",
    "no_answer": "Your last attempt was empty. Write the complete answer.",
    "answer_cut_off": "Your last attempt was too long and was cut off. Write a shorter answer.",
}
_MODEL_STEPS = {Step.PLAN, Step.RESEARCH, Step.DRAFT, Step.REVIEW}
TERMINAL_STATES = frozenset(
    {TaskState.COMPLETED, TaskState.FAILED, TaskState.SAFE_STOP, TaskState.HUMAN_REVIEW}
)


@dataclass(frozen=True)
class Limits:
    max_request_chars: int = 4000
    max_corrections: int = 2
    # The longest allowed path needs 15: a plan, 3 notes, a draft and 2 reviews, then twice
    # a note, a draft and 2 reviews.
    max_model_calls: int = 16
    max_unclear_reviews: int = 2
    max_active_seconds: float = 30 * 60


@dataclass(frozen=True)
class _Work:
    """Everything needed to continue a task. Kept in memory only."""

    request: str
    state: TaskState = TaskState.QUEUED
    step: Step = Step.START
    questions: tuple[str, ...] = ()
    findings: tuple[Finding, ...] = ()
    draft: str = ""  # the last complete one, or a cut-off one while there is no other
    draft_cut_off: bool = False
    problem: str = ""  # why the last attempt at a draft was not usable
    feedback: str = ""
    reason: str = ""
    sequence: int = 0
    model_calls: int = 0
    corrections: int = 0
    unclear_reviews: int = 0
    active_seconds: float = 0.0


@dataclass(frozen=True)
class TaskResult:
    """What a call to ``run`` ended with.

    ``answer`` is set only for a completed task. ``draft`` is set when the
    task ended without an accepted answer but had written something. Research comes from the
    model's own knowledge, so no part of an answer has been checked against a source.
    """

    task_id: str
    state: TaskState
    paused: bool
    reason: str
    answer: str | None = None
    draft: str | None = None
    reviewer_comments: str | None = None
    model_calls: int = 0
    corrections: int = 0


class Orchestrator:
    def __init__(
        self,
        provider: BaseProvider,
        guard: Guard,
        audit: Audit,
        *,
        limits: Limits | None = None,
        store: CheckpointStorage | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._provider = provider
        self._guard = guard
        self._audit = audit
        self._limits = limits or Limits()
        self._store = store if store is not None else InMemoryCheckpointStore()
        self._clock = clock
        self._sealer = CheckpointSealer()
        self._primary = PrimaryAgent()
        self._research = ResearchAgent()
        self._reviewer = ReviewerAgent()
        self._tasks: dict[str, _Work] = {}
        # The step being saved. If an interruption comes after the checkpoint was saved and
        # before ``_tasks`` was updated, ``run`` takes the step from here.
        self._saving: dict[str, _Work] = {}
        self._running: dict[str, object] = {}
        self._pausing: set[str] = set()
        # Held only for short in-memory work and checkpoint saves, never a model call.
        self._lock = threading.RLock()

    # --- What the Core uses ---

    def create_task(self, request: str, ticket: Any = None) -> str:
        """Register a task without running it. Pass the ticket of an open request, if any."""
        if not isinstance(request, str) or not request.strip():
            raise ValueError("The request is empty")
        if len(request) > self._limits.max_request_chars:
            raise ValueError("The request is too long")
        task_id = f"task-{uuid.uuid4().hex}"
        with self._request(ticket) as active:
            self._commit(active, task_id, None, _Work(request=request))
        return task_id

    def run(self, task_id: str, ticket: Any = None) -> TaskResult:
        """Run a task, or continue it from its last checkpoint, until it ends or pauses."""
        with self._request(ticket) as active:
            run = object()
            try:
                with self._lock:
                    if task_id in self._running:
                        raise TaskError("The task is already running")
                    work = self._load(task_id)
                    self._running[task_id] = run
                    self._pausing.discard(task_id)
                return self._loop(active, task_id, work)
            finally:
                with self._lock:
                    if self._running.get(task_id) is run:
                        del self._running[task_id]
                        self._pausing.discard(task_id)

    def pause(self, task_id: str) -> bool:
        """Ask a running task to pause after its current step. Never waits."""
        with self._lock:
            if task_id not in self._running:
                return False
            self._pausing.add(task_id)
            return True

    def state(self, task_id: str) -> TaskState:
        with self._lock:
            return self._require(task_id).state

    def discard(self, task_id: str) -> None:
        """Forget a task and its text. A running step can no longer save anything."""
        with self._lock:
            self._tasks.pop(task_id, None)
            self._saving.pop(task_id, None)
            self._store.delete_checkpoint(task_id)

    def discard_all(self) -> None:
        with self._lock:
            # Text first, so that a failing store cannot keep it alive.
            self._tasks.clear()
            self._saving.clear()
            for task_id in self._store.list_checkpoint_ids():
                self._store.delete_checkpoint(task_id)

    # --- Steps ---

    def _loop(self, ticket: Any, task_id: str, work: _Work) -> TaskResult:
        started = self._clock()

        def save(new: _Work) -> _Work:
            nonlocal work, started
            now = self._clock()
            new = replace(new, active_seconds=work.active_seconds + max(0.0, now - started))
            work = self._commit(ticket, task_id, work, new)
            started = now
            return work

        while work.state not in TERMINAL_STATES:
            with self._lock:
                pausing = task_id in self._pausing
            if pausing:
                return self._result(ticket, task_id, work, "pause_requested")

            uses_model = work.step in _MODEL_STEPS
            spent = work.active_seconds + max(0.0, self._clock() - started)
            if spent >= self._limits.max_active_seconds:
                save(_end(work, TaskState.SAFE_STOP, "time_limit"))
                break
            if uses_model and work.model_calls >= self._limits.max_model_calls:
                save(_end(work, TaskState.SAFE_STOP, "model_call_limit"))
                break

            work = save(replace(work, state=_STEP_STATE[work.step],
                                model_calls=work.model_calls + uses_model))
            try:
                after = self._do_step(ticket, work)
            except ProviderError as error:
                # The error text can quote the request, so only a code is kept.
                if error.retryable:
                    save(work)
                    return self._result(ticket, task_id, work, "model_unavailable")
                after = _end(work, TaskState.FAILED, "model_error")
            except MessageTooLong:
                state = TaskState.HUMAN_REVIEW if work.draft else TaskState.FAILED
                after = _end(work, state, "too_long_for_model")
            save(after)
        return self._result(ticket, task_id, work, None)

    def _do_step(self, ticket: Any, work: _Work) -> _Work:
        cut_off = False

        def ask(system: str, message: str, max_tokens: int) -> str:
            nonlocal cut_off
            window = self._provider.get_context_window()
            reply_room = min(max_tokens + REASONING_ROOM, window // 2)
            if _tokens(system + message) > window - reply_room:
                raise MessageTooLong
            self._guard.check(ticket)
            response = self._provider.generate(
                Prompt(
                    messages=[Message.user(message)],
                    system_instructions=system,
                    # Cancellation is checked before every send. A slow call is not
                    # repeated: the task can be resumed from its checkpoint instead.
                    metadata={
                        "check": lambda: self._guard.check(ticket),
                        "min_timeout": TASK_CALL_TIMEOUT_SECONDS,
                        "max_retries": 0,
                        # Without thinking, the small model accepted a wrong draft.
                        # The other steps follow the owner's setting.
                        **({"thinking": True} if work.step is Step.REVIEW else {}),
                    },
                ),
                GenerationParams(temperature=0.2, max_tokens=reply_room),
            )
            cut_off = response.cut_off
            # No tools are offered, so a tool request in the reply is ignored.
            return clean_reply(response.text)

        if work.step is Step.START:
            return replace(work, step=Step.PLAN)

        if work.step is Step.PLAN:
            questions = self._primary.plan(ask, work.request)
            return replace(work, questions=questions,
                           step=Step.RESEARCH if questions else Step.DRAFT)

        if work.step is Step.RESEARCH:
            finding = self._research.research(ask, work.questions[0])
            left = work.questions[1:]
            return replace(work, questions=left, findings=(*work.findings, finding),
                           step=Step.RESEARCH if left else Step.DRAFT)

        if work.step is Step.DRAFT:
            draft = self._primary.write(
                ask, work.request, work.findings, work.draft, work.feedback,
                _PROBLEM_NOTES[work.problem],
            )
            if draft and not cut_off:
                return replace(work, draft=draft, draft_cut_off=False, problem="", feedback="",
                               step=Step.CHECK)
            # An unusable attempt never replaces a complete draft or its comments.
            if draft and (work.draft_cut_off or not work.draft):
                work = replace(work, draft=draft, draft_cut_off=True)
            return replace(work, problem="answer_cut_off" if draft else "no_answer",
                           step=Step.CHECK)

        if work.step is Step.CHECK:
            if not work.problem:
                return replace(work, step=Step.REVIEW)
            if work.corrections >= self._limits.max_corrections:
                state = TaskState.HUMAN_REVIEW if work.draft else TaskState.FAILED
                return _end(work, state, work.problem)
            return _correct(work, Step.DRAFT, work.feedback)

        review = self._reviewer.review(ask, work.request, work.draft, work.findings)
        if review.verdict is Verdict.ACCEPT:
            return replace(_end(work, TaskState.COMPLETED, "accepted_by_reviewer"), feedback="")
        if review.verdict is Verdict.UNCLEAR:
            unclear = work.unclear_reviews + 1
            if unclear >= self._limits.max_unclear_reviews:
                return replace(_end(work, TaskState.HUMAN_REVIEW, "review_unclear"),
                               unclear_reviews=unclear, feedback="")
            return replace(work, unclear_reviews=unclear)
        if work.corrections >= self._limits.max_corrections:
            return replace(_end(work, TaskState.HUMAN_REVIEW, "corrections_used_up"),
                           feedback=review.feedback)
        if review.verdict is Verdict.RESEARCH:
            question = review.feedback.splitlines()[0][:MAX_QUESTION_CHARS]
            return replace(_correct(work, Step.RESEARCH, review.feedback), questions=(question,))
        return _correct(work, Step.DRAFT, review.feedback)

    # --- Saving ---

    def _commit(self, ticket: Any, task_id: str, old: _Work | None, new: _Work) -> _Work:
        """Save one step completely or not at all."""
        if old is not None and new.state is not old.state:
            if not StateTransition.validate(old.state, new.state):
                raise TaskError(f"Not allowed: {old.state.value} to {new.state.value}")
        new = replace(new, sequence=new.sequence + 1)
        self._guard.check(ticket)
        # Recorded first: if the log fails, the step does not count.
        self._audit.record(
            "task_step", task_id=task_id, state=new.state.value, step=new.step.value,
            reason=new.reason, model_calls=new.model_calls, corrections=new.corrections,
        )
        checkpoint = self._sealer.seal(CheckpointContract(
            task_id=task_id, state=new.state, stage=new.step.value,
            sequence=new.sequence, model_calls=new.model_calls,
            corrections=new.corrections, content_digest=self._sealer.digest(asdict(new)),
        ))

        def save() -> None:
            # Lock order: the guard's lock first, then this one.
            with self._lock:
                if old is not None and self._tasks.get(task_id) is not old:
                    raise TaskError("The task was discarded")
                if old is not None:
                    self._saving[task_id] = new
                if self._store.save_checkpoint(checkpoint) is not True:
                    raise CheckpointError("The checkpoint could not be saved")
                self._tasks[task_id] = new
                self._saving.pop(task_id, None)

        self._guard.commit(ticket, save)
        return new

    def _result(
        self, ticket: Any, task_id: str, work: _Work, pause_reason: str | None
    ) -> TaskResult:
        self._guard.check(ticket)
        unaccepted = work.state in TERMINAL_STATES and work.state is not TaskState.COMPLETED
        note = reminders.note_for(work.request, work.draft) if work.draft else ""
        cut = "\n[The end of this draft is missing.]" if work.draft_cut_off else ""
        text = work.draft + cut + note
        return TaskResult(
            task_id=task_id,
            state=work.state,
            paused=pause_reason is not None,
            reason=pause_reason or work.reason,
            answer=text if work.state is TaskState.COMPLETED else None,
            draft=text or None if unaccepted else None,
            reviewer_comments=work.feedback or None if unaccepted else None,
            model_calls=work.model_calls,
            corrections=work.corrections,
        )

    def _request(self, ticket: Any) -> AbstractContextManager[Any]:
        return self._guard.request() if ticket is None else nullcontext(ticket)

    def _load(self, task_id: str) -> _Work:
        """The task as its checkpoint describes it, or CheckpointError."""
        work = self._require(task_id)
        checkpoint = self._store.load_checkpoint(task_id)
        saving = self._saving.get(task_id)
        if saving is not None:
            try:
                self._sealer.verify(checkpoint, task_id, asdict(saving))
            except CheckpointError:
                pass  # this step was never saved, so the one before it counts
            else:
                self._tasks[task_id] = work = saving
        self._sealer.verify(checkpoint, task_id, asdict(work))
        self._saving.pop(task_id, None)
        return work

    def _require(self, task_id: str) -> _Work:
        work = self._tasks.get(task_id)
        if work is None:
            raise TaskError("Unknown task")
        return work


def _tokens(text: str) -> int:
    plain = sum(character < "\x80" for character in text)
    return int(plain / _CHARS_PER_TOKEN) + len(text) - plain


def _end(work: _Work, state: TaskState, reason: str) -> _Work:
    return replace(work, state=state, step=Step.END, reason=reason, questions=(), findings=())


def _correct(work: _Work, step: Step, feedback: str) -> _Work:
    return replace(work, state=TaskState.CHECKPOINT, step=step, feedback=feedback,
                   corrections=work.corrections + 1, unclear_reviews=0)
