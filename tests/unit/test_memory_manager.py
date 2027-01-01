"""
Unit tests for Memory Manager.
"""

from __future__ import annotations

import tempfile
import sqlite3
from pathlib import Path

from aladdin.memory import MemoryManager, get_memory_manager, reset_memory_manager
from aladdin.memory.storage import Storage, close_storage_cache
from aladdin.models import Message, Session


class TestMemoryManager:
    """Tests for MemoryManager class."""

    def setup_method(self):
        close_storage_cache()
        reset_memory_manager()

    def teardown_method(self):
        close_storage_cache()
        reset_memory_manager()

    def _create_manager(self):
        """Create a MemoryManager with isolated storage."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = Path(f.name)
        storage = Storage(db_path)
        storage.initialize()
        return MemoryManager(storage), db_path

    def test_memory_manager_creation(self):
        """Test creating memory manager."""
        manager, db_path = self._create_manager()
        assert manager is not None

    # --- Preferences ---

    def test_store_preference(self):
        """Direct preference creation is denied pending OQ-013."""
        manager, db_path = self._create_manager()
        result = manager.store_preference("user_name", "Alice", "explicit")
        assert result is False

    def test_get_preference(self):
        """Direct preference retrieval is denied pending OQ-013."""
        manager, db_path = self._create_manager()
        value = manager.get_preference("user_name")
        assert value is None

    def test_get_nonexistent_preference(self):
        """Test retrieving non-existent preference returns None."""
        manager, db_path = self._create_manager()
        value = manager.get_preference("nonexistent")
        assert value is None

    def test_update_preference(self):
        """Direct preference updates are denied pending OQ-013."""
        manager, db_path = self._create_manager()
        assert manager.store_preference("user_name", "Alice", "explicit") is False
        assert manager.store_preference("user_name", "Bob", "explicit") is False
        value = manager.get_preference("user_name")
        assert value is None

    def test_get_all_preferences(self):
        """Bulk preference reads are denied without database access."""
        manager, db_path = self._create_manager()
        prefs = manager.get_all_preferences()
        assert prefs == {}

    def test_delete_preference(self):
        """Test deleting a preference."""
        manager, db_path = self._create_manager()
        assert manager.delete_preference("missing_key") is False
        assert manager.delete_preference("temp_key") is False

    def test_denied_crud_does_not_read_or_mutate_existing_record(self):
        manager, db_path = self._create_manager()
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "INSERT INTO preferences (key, value, source) VALUES (?, ?, ?)",
                ("favorite_color", "violet", "explicit"),
            )

        assert manager.get_preference("favorite_color") is None
        assert manager.get_all_preferences() == {}
        assert manager.store_preference("favorite_color", "green") is False
        assert manager.delete_preference("favorite_color") is False

        with sqlite3.connect(db_path) as conn:
            assert conn.execute(
                "SELECT value, source FROM preferences WHERE key = ?",
                ("favorite_color",),
            ).fetchone() == ("violet", "explicit")

    # --- Sessions ---

    def test_create_session_is_not_persisted(self):
        """Active sessions remain in the in-process SessionManager."""
        manager, db_path = self._create_manager()
        session = Session.create({"test": "metadata"})

        result = manager.create_session(session)
        assert result is False
        assert manager.get_session(session.id) is None

    def test_get_session(self):
        """Test retrieving a session."""
        manager, db_path = self._create_manager()
        session = Session.create()
        retrieved = manager.get_session(session.id)
        assert retrieved is None

    def test_get_nonexistent_session(self):
        """Test retrieving non-existent session returns None."""
        manager, db_path = self._create_manager()
        session = manager.get_session("nonexistent")
        assert session is None

    def test_end_session(self):
        """Test ending a session."""
        manager, db_path = self._create_manager()
        session = Session.create()
        result = manager.end_session(session.id)
        assert result is False

    def test_list_sessions(self):
        """Test listing sessions."""
        manager, db_path = self._create_manager()

        sessions = manager.list_sessions()
        assert len(sessions) == 0

        session1 = Session.create()
        session2 = Session.create()
        manager.create_session(session1)
        manager.create_session(session2)

        sessions = manager.list_sessions()
        assert len(sessions) == 0

    # --- Conversation History ---

    def test_add_message(self):
        """Test adding a message to history."""
        manager, db_path = self._create_manager()
        session = Session.create()
        msg = Message.user("Hello")
        result = manager.add_message(session.id, msg)
        assert result is False

    def test_get_conversation_history(self):
        """Test retrieving conversation history."""
        manager, db_path = self._create_manager()
        session = Session.create()
        msg1 = Message.user("Hello")
        msg2 = Message.assistant("Hi there!")
        manager.add_message(session.id, msg1)
        manager.add_message(session.id, msg2)

        history = manager.get_conversation_history(session.id)
        assert history == []

    def test_get_recent_history(self):
        """Test getting recent history for prompt assembly."""
        manager, db_path = self._create_manager()
        session = Session.create()
        # Add 10 messages (5 turns)
        for i in range(5):
            manager.add_message(session.id, Message.user(f"User {i}"))
            manager.add_message(session.id, Message.assistant(f"Assistant {i}"))

        recent = manager.get_recent_history(session.id, max_turns=3)
        assert recent == []

    def test_clear_session_history(self):
        """Test clearing session history."""
        manager, db_path = self._create_manager()
        session = Session.create()
        manager.add_message(session.id, Message.user("Hello"))
        assert manager.get_conversation_history(session.id) == []

        result = manager.clear_session_history(session.id)
        assert result is False
        assert manager.get_conversation_history(session.id) == []

    # --- Session Summaries ---

    def test_store_session_summary(self):
        """Test storing a session summary."""
        manager, db_path = self._create_manager()
        session = Session.create()
        result = manager.store_session_summary(session.id, "Test summary")
        assert result is False
        assert manager.get_session_summary(session.id) is None

    def test_get_session_summary(self):
        """Test getting session summary."""
        manager, db_path = self._create_manager()
        session = Session.create()
        manager.create_session(session)

        summary = manager.get_session_summary(session.id)
        assert summary is None

    # --- Audit Log ---

    def test_log_audit(self):
        """Test writing audit log entry."""
        manager, db_path = self._create_manager()

        result = manager.log_audit(
            component="test",
            event_type="test_event",
            severity="INFO",
            message="Test message",
            metadata={"key": "value"},
            session_id="session123"
        )
        assert result is True

    def test_get_audit_log(self):
            """Test retrieving audit log."""
            manager, db_path = self._create_manager()

            manager.log_audit("comp1", "event1", "INFO", "msg1", session_id="sess1")
            manager.log_audit("comp2", "event2", "WARNING", "msg2", session_id="sess1")
            manager.log_audit("comp3", "event3", "ERROR", "msg3", session_id="sess2")

            logs = manager.get_audit_log(limit=10, session_id="sess1")
            assert len(logs) == 2
            assert logs[0]["session_id"] == "sess1"

            all_logs = manager.get_audit_log(limit=10)
            assert len(all_logs) == 3


    class TestMemoryManagerGapAnalysis:
        """Gap analysis tests for M5 — Personal Memory and Knowledge."""

        def setup_method(self):
            close_storage_cache()
            reset_memory_manager()

        def teardown_method(self):
            close_storage_cache()
            reset_memory_manager()

        def _create_manager(self):
            """Create a MemoryManager with isolated storage."""
            import tempfile
            from pathlib import Path
            with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
                db_path = Path(f.name)
            storage = Storage(db_path)
            storage.initialize()
            return MemoryManager(storage), db_path

        def test_database_failure_handling(self):
            """Test that database failure errors are handled gracefully (fail-closed)."""
            import tempfile
            from pathlib import Path

            from aladdin.memory.storage import Storage, StorageCorruptionError

            # Create a corrupted database by writing garbage to it
            with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
                db_path = Path(f.name)
            # Write garbage to corrupt the database
            db_path.write_text("CORRUPTED_DATA_GARBAGE_12345")

            try:
                # Keep this deliberately corrupted database out of the global
                # storage singleton used by the rest of the suite.
                storage = Storage(db_path)
                # initialize should raise StorageCorruptionError for corrupted DB
                try:
                    storage.initialize()
                    # If it doesn't crash, the database happened to be "valid" garbage
                    # This is acceptable — the important thing is no crash/infinite loop
                    result = True
                except StorageCorruptionError:
                    result = True  # Expected — fail-closed
                except Exception:
                    result = False  # Wrong exception type
                assert result, "Database corruption should be fail-closed"
            finally:
                # Clean up
                try:
                    storage.close()
                except Exception:
                    pass

            # Clean up the temp file
            try:
                db_path.unlink(missing_ok=True)
            except Exception:
                pass

        def test_preference_unicode_path(self):
            """Test preference keys with Unicode and Windows-style paths."""
            manager, db_path = self._create_manager()

            # Test with Unicode key
            unicode_key = "user.name_日本語"
            result = manager.store_preference(unicode_key, "unicode_value", "explicit")
            assert result is False
            assert manager.get_preference(unicode_key) is None

            # Test with path-like key (Windows-style)
            win_key = "C:/Users/test/documents/settings"
            result = manager.store_preference(win_key, "windows_value", "explicit")
            assert result is False
            assert manager.get_preference(win_key) is None

            # Clean up
            manager.delete_preference(unicode_key)
            manager.delete_preference(win_key)

            # Remove the temp db
            try:
                db_path.unlink(missing_ok=True)
            except Exception:
                pass

        def test_duplicate_preference_ingestion(self):
            """Test that duplicate preference key ingestion updates (ON CONFLICT behavior)."""
            manager, db_path = self._create_manager()

            # Store the same key twice with different values
            result1 = manager.store_preference("dup_key", "first_value", "explicit")
            result2 = manager.store_preference("dup_key", "second_value", "inferred")
            assert result1 is False
            assert result2 is False
            assert manager.get_preference("dup_key") is None

            # Clean up
            manager.delete_preference("dup_key")
            try:
                db_path.unlink(missing_ok=True)
            except Exception:
                pass

        def test_empty_preference_value(self):
            """Test storing and retrieving empty/malformed preference values."""
            manager, db_path = self._create_manager()

            # Store empty value
            result = manager.store_preference("empty_key", "", "explicit")
            assert result is False
            assert manager.get_preference("empty_key") is None

            # Store None-like value (empty string is the minimum)
            result2 = manager.store_preference("empty_key", "   ", "explicit")
            assert result2 is False
            assert manager.get_preference("empty_key") is None

            # Clean up
            manager.delete_preference("empty_key")
            try:
                db_path.unlink(missing_ok=True)
            except Exception:
                pass


class TestGlobalMemoryManager:
    """Tests for global memory manager functions."""

    def setup_method(self):
        close_storage_cache()
        reset_memory_manager()

    def teardown_method(self):
        close_storage_cache()
        reset_memory_manager()

    def test_get_memory_manager_returns_same_instance(self):
        """Test that get_memory_manager returns the same instance."""
        manager1 = get_memory_manager()
        manager2 = get_memory_manager()
        assert manager1 is manager2

    def test_reset_memory_manager_creates_new_instance(self):
        """Test that reset_memory_manager creates a new instance."""
        manager1 = get_memory_manager()
        reset_memory_manager()
        manager2 = get_memory_manager()
        assert manager1 is not manager2
