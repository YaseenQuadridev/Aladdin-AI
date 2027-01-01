"""
Memory Manager for Aladdin AI.

Manages persistent structured preferences and audit records. Active conversation
state and session summaries are not persisted. This is ENG-COMP-006.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from aladdin.memory.storage import Storage
from aladdin.models import Message, Session


@dataclass
class MemoryItem:
    """A retrieved memory item."""
    key: str
    value: str
    source: str
    created_at: datetime
    updated_at: datetime


@dataclass
class SessionSummary:
    """A session summary for long-term memory."""
    session_id: str
    summary: str
    started_at: datetime
    ended_at: datetime | None


class MemoryManager:
    """
    Manages persistent memory for Aladdin.

    Handles:
    - Structured preference storage
    - Retained audit records
    - No transcript, active-session, or session-summary persistence
    """

    def __init__(self, storage: Storage | None = None) -> None:
        """
        Initialize memory manager.

        Args:
            storage: Storage instance. If None, nothing is opened, and audit records
                are reported as not saved.
        """
        self._storage = storage


    # --- Preferences ---

    def store_preference(self, key: str, value: str, source: str = "explicit") -> bool:
        """
        Store a user preference.

        Args:
            key: Preference key
            value: Preference value
            source: 'explicit' or 'inferred'

        Returns:
            True if stored successfully
        """
        # OQ-013 is unresolved. Deny before touching the persistence layer.
        return False

    def get_preference(self, key: str) -> str | None:
        """
        Retrieve a user preference by key.

        Args:
            key: Preference key

        Returns:
            Preference value or None if not found
        """
        # OQ-013 is unresolved. A missing result is the legacy API's deny value.
        return None

    def get_all_preferences(self) -> dict[str, MemoryItem]:
        """Get all preferences as a dictionary."""
        # Bulk retrieval is denied until the approved Core authorization path exists.
        return {}

    def delete_preference(self, key: str) -> bool:
        """Delete a preference by key."""
        # OQ-013 is unresolved. Deny before touching the persistence layer.
        return False

    # --- Ephemeral conversation state ---

    def create_session(self, session: Session) -> bool:
        """Refuse persistent session records; sessions exist only in Core memory."""
        return False

    def end_session(self, session_id: str) -> bool:
        """Persistent session lifecycle is disabled; do not update legacy rows."""
        return False

    def get_session(self, session_id: str) -> Session | None:
        """Never load persisted sessions or transcript context."""
        return None

    def list_sessions(self, limit: int = 50) -> list[Session]:
        """Never enumerate persisted sessions."""
        return []

    def add_message(self, session_id: str, message: Message) -> bool:
        """Never persist active conversation messages."""
        return False

    def get_conversation_history(
        self,
        session_id: str,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[Message]:
        """Never read legacy transcripts for prompt restoration."""
        return []

    def get_recent_history(self, session_id: str, max_turns: int = 20) -> list[Message]:
        """Never read persisted conversation history."""
        return []

    def clear_session_history(self, session_id: str) -> bool:
        """Leave legacy transcript rows untouched pending the OQ-011 migration decision."""
        return False

    def get_session_id_if_exists(self) -> str | None:
        """Never discover persisted sessions for automatic restoration."""
        return None

    def store_session_summary(self, session_id: str, summary: str) -> bool:
        """Session summaries remain disabled pending OQ-010."""
        return False

    def get_session_summary(self, session_id: str) -> str | None:
        """Session summaries remain unavailable pending OQ-010."""
        return None
    # --- Audit Log ---

    def log_audit(
        self,
        component: str,
        event_type: str,
        severity: str,
        message: str,
        metadata: dict | None = None,
        session_id: str | None = None
    ) -> bool:
        """Write an audit log entry. Returns whether it was saved."""
        if self._storage is None:
            return False
        return self._storage.append_audit(
            component,
            event_type,
            severity,
            message,
            json.dumps(metadata) if metadata else None,
            session_id,
        )

    def get_audit_log(
        self,
        limit: int = 100,
        session_id: str | None = None
    ) -> list[dict]:
        """Get recent audit log entries."""
        if self._storage is None:
            return []
        return self._storage.list_audit(limit=limit, session_id=session_id)


def get_memory_manager() -> MemoryManager:
    """Get the global memory manager instance."""
    global _memory_manager_instance
    if _memory_manager_instance is None:
        _memory_manager_instance = MemoryManager()
    return _memory_manager_instance


_memory_manager_instance: MemoryManager | None = None


def reset_memory_manager() -> None:
    """Forget the process-level manager cache without changing stored data."""
    global _memory_manager_instance
    _memory_manager_instance = None
