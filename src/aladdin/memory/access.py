"""The permission seam between Core and the personal data layer.

Personal memories and documents are locked (OQ-013, KD-001). This module names the
operations, the verification each one needs, and the questions the data layer asks
before it touches anything. Nothing in Aladdin says yes: ``LockedAccess`` refuses
everything, and ``CoreAccess`` refuses until an owner sign-in exists and is approved.

Lock order: the store's lock first, then the state guard's lock, then the results
view's lock.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol, TypeVar

from aladdin.runtime.state import RequestCancelled, StateGuard, Ticket

T = TypeVar("T")


class AccessDenied(Exception):
    """The operation is not permitted. The message is always the same."""

    def __init__(self) -> None:
        super().__init__(
            "Personal data is locked: verified owner identity is unavailable (OQ-013)."
        )


class Verification(Enum):
    """How recently the owner must have been verified (design, Section 10.2)."""

    SESSION = "session"
    RECENT = "recent"
    FRESH = "fresh"


class Operation(Enum):
    """Everything that can be done with personal data."""

    KNOWLEDGE_SEARCH = "knowledge.search"
    KNOWLEDGE_READ = "knowledge.read"
    KNOWLEDGE_ADD = "knowledge.add"
    KNOWLEDGE_DELETE = "knowledge.delete"
    MEMORY_READ = "memory.read"
    MEMORY_READ_SENSITIVE = "memory.read_sensitive"
    MEMORY_SAVE = "memory.save"
    MEMORY_DELETE = "memory.delete"


REQUIRED_VERIFICATION: dict[Operation, Verification] = {
    Operation.KNOWLEDGE_SEARCH: Verification.RECENT,
    Operation.KNOWLEDGE_READ: Verification.RECENT,
    Operation.KNOWLEDGE_ADD: Verification.SESSION,
    Operation.KNOWLEDGE_DELETE: Verification.FRESH,
    Operation.MEMORY_READ: Verification.SESSION,
    Operation.MEMORY_READ_SENSITIVE: Verification.RECENT,
    Operation.MEMORY_SAVE: Verification.SESSION,
    Operation.MEMORY_DELETE: Verification.FRESH,
}


USED_ONCE = frozenset(
    {Operation.KNOWLEDGE_DELETE, Operation.MEMORY_SAVE, Operation.MEMORY_DELETE}
)
APPROVAL_SECONDS = 60.0  # how long an approval to save or delete may wait (O6)


@dataclass(frozen=True)
class Action:
    """One unchangeable description of what will be done.

    ``target`` is the exact subject: the file to add, the record to delete, or the full
    text of a memory to save. It can be personal, so it is left out of ``repr``.
    """

    operation: Operation
    target: str = field(default="", repr=False)


@dataclass(frozen=True)
class Permit:
    """Core's answer to a request. The reference is a secret and is never logged."""

    reference: str = field(repr=False)


class AccessControl(Protocol):
    """What the data layer needs from Core."""

    def request(self, action: Action) -> Permit:
        """Return a permit for this exact action, or raise ``AccessDenied``."""

    def check(self, permit: Permit, action: Action) -> None:
        """Raise ``AccessDenied`` unless the permit still covers this exact action."""

    def start(self, permit: Permit, action: Action) -> None:
        """Check, and mark a permit for a save or a delete as used.

        Called once, before the first audit record. A second attempt with the same
        permit is refused, even if the first one never got as far as saving.
        """

    def on_end(self, step: Callable[[], object]) -> Callable[[], None]:
        """Run ``step`` at once when the session ends. Returns how to stop that.

        ``step`` runs under Core's lock, so it must be short and must not wait.
        """

    def commit(self, permit: Permit, action: Action, step: Callable[[], T]) -> T:
        """Check again and run ``step`` while Core's lock is held.

        Used for the two short steps that must not race with a logout: saving to the
        local store and handing a page to the screen. ``step`` must not wait. A permit
        for a save or a delete is used up here.
        """


class LockedAccess:
    """Refuses every operation. Used wherever Core did not supply an access check."""

    def request(self, action: Action) -> Permit:
        raise AccessDenied

    def check(self, permit: Permit, action: Action) -> None:
        raise AccessDenied

    def start(self, permit: Permit, action: Action) -> None:
        raise AccessDenied

    def on_end(self, step: Callable[[], object]) -> Callable[[], None]:
        raise AccessDenied

    def commit(self, permit: Permit, action: Action, step: Callable[[], T]) -> T:
        raise AccessDenied


class CoreAccess:
    """Permits for one running request, tied to Core's state guard.

    A logout, a cancellation or a shutdown changes the guard's session number, and that
    ends every permit given here. No permit can be given today: the guard never has an
    owner session, and ``_verified`` has no approved way to say yes.
    """

    def __init__(self, guard: StateGuard, ticket: Ticket) -> None:
        self._guard = guard
        self._ticket = ticket
        self._permits: dict[str, tuple[Action, float]] = {}  # with the time it was given
        self._started: set[str] = set()

    def _verified(self, needed: Verification) -> bool:
        """Whether the owner proved who they are, recently enough.

        Always no. Changing this turns private features on, which needs the owner
        sign-in, the safety tests, a separate review and the owner's final yes (O14).
        It runs while the guard's lock is held, so it must not wait or call the guard.
        """
        return False

    def request(self, action: Action) -> Permit:
        def give() -> Permit:
            if not self._has_owner(REQUIRED_VERIFICATION[action.operation]):
                raise AccessDenied
            permit = Permit(secrets.token_hex(32))
            self._permits[permit.reference] = (action, time.monotonic())
            return permit

        return self._locked(give)

    def check(self, permit: Permit, action: Action) -> None:
        self._locked(lambda: self._require_permit(permit, action))

    def start(self, permit: Permit, action: Action) -> None:
        def mark() -> None:
            self._require_permit(permit, action)
            if action.operation in USED_ONCE:
                if permit.reference in self._started:
                    raise AccessDenied
                self._started.add(permit.reference)

        self._locked(mark)

    def on_end(self, step: Callable[[], object]) -> Callable[[], None]:
        return self._guard.on_revoke(step)

    def commit(self, permit: Permit, action: Action, step: Callable[[], T]) -> T:
        def run() -> T:
            self._require_permit(permit, action)
            if action.operation in USED_ONCE:
                del self._permits[permit.reference]
            return step()

        return self._locked(run)

    def _require_permit(self, permit: Permit, action: Action) -> None:
        # "Recent" and "fresh" are asked for when the permit is given. After that the
        # same owner session must still be running.
        if not self._has_owner(Verification.SESSION):
            raise AccessDenied
        given, since = self._permits.get(permit.reference, (None, 0.0))
        if given != action:
            raise AccessDenied
        if action.operation in USED_ONCE and time.monotonic() - since > APPROVAL_SECONDS:
            raise AccessDenied

    def _has_owner(self, needed: Verification) -> bool:
        return self._guard.owner_session is not None and self._verified(needed)

    def _locked(self, step: Callable[[], T]) -> T:
        try:
            return self._guard.commit(self._ticket, step)
        except RequestCancelled:
            pass
        raise AccessDenied


class AuditSink(Protocol):
    """The part of Core's audit writer used here. It raises when it cannot save."""

    def record(self, event: str, **facts: Any) -> str: ...
