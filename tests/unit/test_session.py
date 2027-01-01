"""
Unit tests for Session Manager.
"""

from __future__ import annotations

import pytest

from aladdin.models import Message, Session
from aladdin.session import SessionManager, SessionState


class TestSessionManager:
    """Tests for SessionManager."""

    def test_create_session(self):
        """Test creating a new session."""
        manager = SessionManager()
        session = manager.create_session({"test": "data"})

        assert isinstance(session, Session)
        assert session.id is not None
        assert session.metadata == {"test": "data"}

        # Session should be current
        current = manager.get_current_session()
        assert current is not None
        assert current.session.id == session.id

    def test_get_session(self):
        """Test retrieving a session by ID."""
        manager = SessionManager()
        session = manager.create_session()

        retrieved = manager.get_session(session.id)
        assert retrieved is not None
        assert retrieved.session.id == session.id

        # Non-existent session
        assert manager.get_session("nonexistent") is None

    def test_add_message(self):
        """Test adding messages to a session."""
        manager = SessionManager()
        session = manager.create_session()

        msg = Message.user("Hello")
        result = manager.add_message(session.id, msg)
        assert result is True

        messages = manager.get_messages(session.id)
        assert len(messages) == 1
        assert messages[0].content == "Hello"

    def test_add_message_to_nonexistent_session(self):
        """Test adding message to non-existent session fails gracefully."""
        manager = SessionManager()
        msg = Message.user("Hello")
        result = manager.add_message("nonexistent", msg)
        assert result is False

    def test_get_messages_with_limit(self):
        """Test getting messages with limit."""
        manager = SessionManager()
        session = manager.create_session()

        for i in range(10):
            manager.add_message(session.id, Message.user(f"Message {i}"))

        all_messages = manager.get_messages(session.id)
        assert len(all_messages) == 10

        limited = manager.get_messages(session.id, limit=3)
        assert len(limited) == 3
        assert limited[0].content == "Message 7"
        assert limited[-1].content == "Message 9"

    def test_get_history_for_prompt(self):
        """Test getting history formatted for prompt."""
        manager = SessionManager()
        session = manager.create_session()

        # Add 5 turns (10 messages)
        for i in range(5):
            manager.add_message(session.id, Message.user(f"User {i}"))
            manager.add_message(session.id, Message.assistant(f"Assistant {i}"))

        history = manager.get_history_for_prompt(session.id, max_turns=3)
        # Should get last 3 turns = 6 messages
        assert len(history) == 6
        assert history[0].content == "User 2"
        assert history[-1].content == "Assistant 4"

    def test_set_current_session(self):
        """Test setting current session."""
        manager = SessionManager()
        session1 = manager.create_session()
        session2 = manager.create_session()

        # session2 is current
        assert manager.get_current_session().session.id == session2.id

        # Switch to session1
        result = manager.set_current_session(session1.id)
        assert result is True
        assert manager.get_current_session().session.id == session1.id

        # Switch to non-existent
        result = manager.set_current_session("nonexistent")
        assert result is False

    def test_end_session(self):
        """Test ending a session."""
        manager = SessionManager()
        session = manager.create_session()

        result = manager.end_session(session.id)
        assert result is True

        # Ended context is discarded from memory.
        assert manager.get_session(session.id) is None
        assert manager.get_current_session() is None

    def test_end_nonexistent_session(self):
        """Test ending non-existent session."""
        manager = SessionManager()
        result = manager.end_session("nonexistent")
        assert result is False

    def test_list_sessions(self):
        """Test listing all sessions."""
        manager = SessionManager()

        # SessionManager doesn't create initial session automatically
        sessions = manager.list_sessions()
        assert len(sessions) == 0

        manager.create_session()
        sessions = manager.list_sessions()
        assert len(sessions) == 1

        manager.create_session()
        manager.create_session()

        sessions = manager.list_sessions()
        assert len(sessions) == 3

    def test_clear_all(self):
        """Test clearing all sessions."""
        manager = SessionManager()
        manager.create_session()
        manager.create_session()

        manager.clear_all()

        sessions = manager.list_sessions()
        assert len(sessions) == 0
        assert manager.get_current_session() is None


class TestSessionState:
    """Tests for SessionState dataclass."""

    def test_session_state_creation(self):
        """Test creating session state."""
        session = Session.create()
        state = SessionState(session=session)

        assert state.session == session
        assert state.messages == []
        assert state.metadata == {}
        assert state.turn_count == 0

    def test_session_state_turn_count(self):
        """Test turn count increments."""
        session = Session.create()
        state = SessionState(session=session)

        state.messages.append(Message.user("Hello"))
        state.turn_count += 1
        assert state.turn_count == 1

        state.messages.append(Message.assistant("Hi"))
        state.turn_count += 1
        assert state.turn_count == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
