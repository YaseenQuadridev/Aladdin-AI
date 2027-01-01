"""Security and regression tests for the application-facing storage facade."""

from __future__ import annotations

import sqlite3

import pytest

import aladdin.memory.storage as storage_module
from aladdin.memory.storage import Storage, _SQLiteBackend, close_storage_cache, get_storage


def test_storage_does_not_expose_generic_sql_or_raw_connections(tmp_path):
    storage = Storage(tmp_path / "synthetic.db")
    storage.initialize()

    for name in (
        "execute", "execute_one", "execute_insert", "transaction",
        "_get_connection", "backup", "db_path",
    ):
        assert not hasattr(storage, name)
    assert not hasattr(storage, "reset")
    assert not hasattr(storage, "knowledge")
    assert not hasattr(storage_module, "reset_storage")


def test_cache_close_does_not_delete_data_or_change_legacy_transcripts(tmp_path):
    db_path = tmp_path / "synthetic.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE marker (value TEXT NOT NULL)")
        conn.execute("INSERT INTO marker VALUES ('preserve-me')")
        conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, summary TEXT)")
        conn.execute("INSERT INTO sessions VALUES ('legacy-session', 'legacy-summary')")
        conn.execute(
            "CREATE TABLE conversation_turns "
            "(id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT)"
        )
        conn.execute(
            "INSERT INTO conversation_turns VALUES (1, 'legacy-session', 'user', 'legacy-turn')"
        )

    storage = get_storage(db_path)
    with pytest.raises(AttributeError):
        storage.execute("DELETE FROM conversation_turns")  # type: ignore[attr-defined]
    close_storage_cache()

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT value FROM marker").fetchone() == ("preserve-me",)
        assert conn.execute("SELECT * FROM sessions").fetchall() == [
            ("legacy-session", "legacy-summary")
        ]
        assert conn.execute("SELECT * FROM conversation_turns").fetchall() == [
            (1, "legacy-session", "user", "legacy-turn")
        ]

    assert db_path.exists()


def test_close_cache_returns_a_new_facade_without_resetting_database(tmp_path):
    db_path = tmp_path / "synthetic.db"
    first = get_storage(db_path)
    close_storage_cache()
    second = get_storage(db_path)

    assert first is not second
    assert db_path.exists()
    close_storage_cache()


def test_database_backup_implementation_is_not_on_public_storage_facade(tmp_path):
    db_path = tmp_path / "source.db"
    backup_path = tmp_path / "backup.db"
    backend = _SQLiteBackend(db_path)
    backend.initialize()
    backend._execute_insert(
        "INSERT INTO preferences (key, value, source) VALUES (?, ?, ?)",
        ("synthetic", "backup-marker", "test"),
    )
    backend.backup(backup_path)
    backend.close()

    with sqlite3.connect(backup_path) as conn:
        row = conn.execute("SELECT value FROM preferences WHERE key = ?", ("synthetic",)).fetchone()
    assert row == ("backup-marker",)


def test_audit_storage_is_domain_scoped(tmp_path):
    storage = Storage(tmp_path / "audit.db")
    storage.initialize()

    assert storage.append_audit("test", "event", "INFO", "message")
    rows = storage.list_audit(limit=10)
    assert len(rows) == 1
    assert rows[0]["event_type"] == "event"
