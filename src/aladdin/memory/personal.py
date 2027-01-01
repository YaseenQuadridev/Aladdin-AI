"""Personal memories the owner chose to keep.

Locked by default: without an ``AccessControl`` from Core, every call is refused before
the store or the audit log is used. Only text the owner approved word for word can be
saved. Memories guessed from a conversation are not supported (OQ-012), and conversations
are never stored (D-001).
"""

from __future__ import annotations

import json
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from sqlite3 import Connection, Row
from typing import TypeVar

from aladdin.memory.access import (
    USED_ONCE,
    AccessControl,
    Action,
    AuditSink,
    LockedAccess,
    Operation,
    Permit,
)
from aladdin.memory.classification import get_category_for_key
from aladdin.memory.protected_store import ProtectedStore, StoreError

MAX_CATEGORY_LENGTH = 100
MAX_CONTENT_LENGTH = 4_000
_LEVELS = ("M0", "M1", "M2", "M3")
_SENSITIVE_LEVELS = ("M2", "M3")

T = TypeVar("T")


class OutcomeUnknownError(Exception):
    """The operation ran, but its result could not be recorded in the audit log."""

    def __init__(self) -> None:
        super().__init__("The result could not be recorded, so its outcome is unknown.")


def run_recorded(
    audit: AuditSink,
    access: AccessControl,
    permit: Permit,
    action: Action,
    work: Callable[[], T],
    count: Callable[[T], int] | None = None,
) -> T:
    """Check, record "about to", do the work once, record the outcome.

    The log gets the operation, a random record number and a count. It never gets the
    question, the text, a title or a file name.
    """
    access.start(permit, action)
    number = audit.record("about_to", action=action.operation.value)
    try:
        result = work()
    except BaseException as error:
        # Interrupted while saving: the save may have worked, so "failed" could be wrong.
        unknown = getattr(error, "outcome_unknown", False)
        _record_outcome(audit, number, "unknown" if unknown else "failed")
        raise
    facts = {} if count is None else {"results": count(result)}
    _record_outcome(audit, number, "done", **facts)
    if action.operation not in USED_ONCE:
        access.check(permit, action)  # The session may have ended during the last record.
    return result


def _record_outcome(audit: AuditSink, number: str, result: str, **facts: int) -> None:
    try:
        audit.record("outcome", about=number, result=result, **facts)
        return
    except Exception:  # Reported below, without the original error.
        pass
    raise OutcomeUnknownError


def _has_hidden_characters(text: str) -> bool:
    """Characters that could make the approved text look different from the saved one.

    The two joiners are allowed, because Hindi and Urdu need them.
    """
    return any(
        unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") and c not in "\n\r\t\u200c\u200d"
        for c in text
    )


@dataclass(frozen=True)
class MemoryDraft:
    """The exact text the owner is asked to approve."""

    category: str
    content: str = field(repr=False)
    classification: str = "M1"
    replaces: str | None = None

    def __post_init__(self) -> None:
        if not self.category.strip() or len(self.category) > MAX_CATEGORY_LENGTH:
            raise ValueError("The memory category is empty or too long")
        if not self.content.strip() or len(self.content) > MAX_CONTENT_LENGTH:
            raise ValueError("The memory text is empty or too long")
        if _has_hidden_characters(self.category + self.content):
            raise ValueError("The memory has hidden control characters")
        if self.classification not in _LEVELS:
            raise ValueError("Unknown memory classification")
        # A sensitive word can only raise the level the caller chose, never lower it.
        least = get_category_for_key(f"{self.category} {self.content}").level
        object.__setattr__(self, "classification", max(self.classification, least))

    def action(self) -> Action:
        frozen = json.dumps([self.category, self.content, self.classification, self.replaces])
        return Action(Operation.MEMORY_SAVE, frozen)


@dataclass(frozen=True)
class PersonalMemory:
    """One stored memory."""

    id: str
    category: str
    content: str = field(repr=False)
    classification: str
    provenance: str
    owner_scope: str
    approval: str
    created_at: datetime
    updated_at: datetime


class PersonalMemories:
    """Save, read, correct and delete memories, if Core allows it."""

    def __init__(
        self,
        store: ProtectedStore | None = None,
        audit: AuditSink | None = None,
        access: AccessControl | None = None,
    ) -> None:
        self._store = store
        self._audit = audit
        self._access: AccessControl = access or LockedAccess()

    def save(self, draft: MemoryDraft, permit: Permit) -> str:
        """Save a new memory, or correct the one named in ``draft.replaces``.

        A correction that would lower the level is refused, because the text would then
        show up among ordinary memories. Whether the owner may ever do that is undecided.
        """
        action = draft.action()
        store, audit = self._ready(permit, action)
        return run_recorded(
            audit, self._access, permit, action, lambda: self._save(store, draft, permit, action)
        )

    def _save(
        self, store: ProtectedStore, draft: MemoryDraft, permit: Permit, action: Action
    ) -> str:
        now = datetime.now(timezone.utc).isoformat()
        values = (draft.category, draft.content, draft.classification, now)

        def work(connection: Connection) -> str:
            if draft.replaces is None:
                memory_id = uuid.uuid4().hex
                connection.execute(
                    "INSERT INTO memories (id, category, content, classification, updated_at,"
                    " created_at, provenance, owner_scope, approval)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'explicit', 'owner', 'approved')",
                    (memory_id, *values, now),
                )
                return memory_id
            old = connection.execute(
                "SELECT classification FROM memories WHERE id = ?", (draft.replaces,)
            ).fetchone()
            if old is not None and draft.classification < old["classification"]:
                raise StoreError("lower-level")
            changed = connection.execute(
                "UPDATE memories SET category = ?, content = ?, classification = ?,"
                " updated_at = ? WHERE id = ?",
                (*values, draft.replaces),
            )
            if changed.rowcount != 1:
                raise StoreError("not-found")
            return draft.replaces

        return store.write(work, lambda step: self._access.commit(permit, action, step))

    def read(self, permit: Permit, category: str | None = None) -> list[PersonalMemory]:
        """Return ordinary memories (M0 and M1). Sensitive ones are not mentioned."""
        return self._read(Operation.MEMORY_READ, ("M0", "M1"), permit, category)

    def read_sensitive(self, permit: Permit, category: str | None = None) -> list[PersonalMemory]:
        """Return sensitive memories (M2 and M3). They may go only to the results view."""
        return self._read(Operation.MEMORY_READ_SENSITIVE, _SENSITIVE_LEVELS, permit, category)

    def _read(
        self, operation: Operation, levels: tuple[str, ...], permit: Permit, category: str | None
    ) -> list[PersonalMemory]:
        action = Action(operation)
        store, audit = self._ready(permit, action)

        def work() -> list[PersonalMemory]:
            self._access.check(permit, action)
            rows = store.read(
                "SELECT * FROM memories WHERE classification IN (?, ?)"
                " AND (? IS NULL OR category = ?) ORDER BY created_at, id",
                (*levels, category, category),
            )
            self._access.check(permit, action)  # A late result is thrown away.
            return [_memory(row) for row in rows]

        return run_recorded(audit, self._access, permit, action, work, len)

    def delete(self, memory_id: str, permit: Permit) -> bool:
        """Permanently delete one memory. Returns whether it was there."""
        action = Action(Operation.MEMORY_DELETE, memory_id)
        store, audit = self._ready(permit, action)

        def work(connection: Connection) -> bool:
            deleted = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return deleted.rowcount == 1

        return run_recorded(
            audit,
            self._access,
            permit,
            action,
            lambda: store.write(work, lambda step: self._access.commit(permit, action, step)),
        )

    def _ready(self, permit: Permit, action: Action) -> tuple[ProtectedStore, AuditSink]:
        self._access.check(permit, action)
        if self._store is None or self._audit is None:
            raise StoreError("not-connected")
        return self._store, self._audit


def _memory(row: Row) -> PersonalMemory:
    values = dict(row)
    values["created_at"] = datetime.fromisoformat(values["created_at"])
    values["updated_at"] = datetime.fromisoformat(values["updated_at"])
    return PersonalMemory(**values)
