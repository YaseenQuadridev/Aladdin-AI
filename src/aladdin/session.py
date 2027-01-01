"""
Session management for Aladdin AI.

This module provides the SessionManager which handles session creation,
lifecycle, and in-memory state. Persistent storage is handled by the
Memory Manager (to be implemented in later milestones).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aladdin.models import Message, Session


@dataclass
class SessionState:
    """In-memory state for an active session."""

    session: Session
    messages: list[Message] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)
    last_activity: datetime = field(default_factory=datetime.now)
    turn_count: int = 0


class SessionManager:
    """
    Manages active conversation sessions.

    For V1, sessions are held in memory. Persistence to SQLite
    will be added in AL-002 (Memory Foundation).
    """

    def __init__(self) -> None:
        self._sessions: dict[str, SessionState] = {}
        self._current_session_id: str | None = None

    def create_session(self, metadata: dict | None = None) -> Session:
        """Create a new session and make it current."""
        session = Session.create(metadata)
        state = SessionState(session=session)
        self._sessions[session.id] = state
        self._current_session_id = session.id
        return session

    def get_session(self, session_id: str) -> SessionState | None:
        """Get session state by ID."""
        return self._sessions.get(session_id)

    def get_current_session(self) -> SessionState | None:
        """Get the currently active session."""
        if self._current_session_id:
            return self._sessions.get(self._current_session_id)
        return None

    def set_current_session(self, session_id: str) -> bool:
        """Set the current session by ID."""
        if session_id in self._sessions:
            self._current_session_id = session_id
            return True
        return False

    def add_message(self, session_id: str, message: Message) -> bool:
        """Add a message to a session."""
        state = self._sessions.get(session_id)
        if state:
            state.messages.append(message)
            state.last_activity = datetime.now()
            state.turn_count += message.role == "user"  # a turn begins with the owner
            return True
        return False

    def get_messages(self, session_id: str, limit: int | None = None) -> list[Message]:
        """Get messages from a session, optionally limited to most recent."""
        state = self._sessions.get(session_id)
        if not state:
            return []
        if limit is not None:
            return state.messages[-limit:] if limit > 0 else []
        return state.messages

    def get_history_for_prompt(self, session_id: str, max_turns: int = 20) -> list[Message]:
        """Get conversation history formatted for prompt assembly."""
        state = self._sessions.get(session_id)
        if not state:
            return []
        if max_turns <= 0:
            return []
        # A turn begins with the user's message. Cutting anywhere else could keep a tool
        # result without the call it answers.
        starts = [i for i, message in enumerate(state.messages) if message.role == "user"]
        if len(starts) <= max_turns:
            return list(state.messages)
        # Whole blocks go at once, so that the beginning stays the same for a while.
        block = max(1, max_turns // 2)
        dropped = -(-(len(starts) - max_turns) // block) * block
        return state.messages[starts[dropped]:]

    def end_session(self, session_id: str) -> bool:
        """End a session and discard all of its in-process context."""
        if session_id not in self._sessions:
            return False
        self._sessions.pop(session_id).messages.clear()
        if self._current_session_id == session_id:
            self._current_session_id = None
        return True

    def list_sessions(self) -> list[Session]:
        """List all sessions."""
        return [state.session for state in self._sessions.values()]

    def clear_all(self) -> None:
        """Clear all sessions (mainly for testing)."""
        for state in self._sessions.values():
            state.messages.clear()
        self._sessions.clear()
        self._current_session_id = None
