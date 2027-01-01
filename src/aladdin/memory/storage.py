from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 3

SCHEMA_SQL = """-- Schema version tracking
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT DEFAULT (datetime('now'))
);

-- preferences: key-value store
CREATE TABLE IF NOT EXISTS preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    source TEXT,          -- 'explicit', 'inferred'
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

-- sessions: conversation sessions
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    summary TEXT,         -- generated at session end (V1.x)
    started_at TEXT DEFAULT (datetime('now')),
    ended_at TEXT
);

-- conversation_turns: individual messages
CREATE TABLE IF NOT EXISTS conversation_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,   -- 'user', 'assistant', 'tool', 'system'
    content TEXT NOT NULL,
    tool_call TEXT,       -- JSON if role='assistant' with tool call
    tool_result TEXT,     -- JSON if role='tool'
    tool_call_id TEXT,    -- For tool messages
    timestamp TEXT DEFAULT (datetime('now'))
);

-- Index for faster session history queries
CREATE INDEX IF NOT EXISTS idx_conversation_turns_session_id
ON conversation_turns(session_id, timestamp);

-- audit_log: structured audit trail
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT DEFAULT (datetime('now')),
    component TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL,  -- DEBUG, INFO, WARNING, ERROR
    message TEXT,
    metadata TEXT,  -- JSON
    session_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_log_timestamp
ON audit_log(timestamp);

CREATE INDEX IF NOT EXISTS idx_audit_log_session_id
ON audit_log(session_id);

-- focus_sessions: owner-controlled focus session state
CREATE TABLE IF NOT EXISTS focus_sessions (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    goal TEXT NOT NULL,
    allowed_context TEXT,   -- comma-separated allowed application names
    started_at TEXT DEFAULT (datetime('now')),
    ended_at TEXT,
    paused INTEGER DEFAULT 0,  -- 0 = false, 1 = true
    check_in_interval INTEGER DEFAULT 0,  -- minutes between check-ins (0 = none)
    max_duration_minutes INTEGER DEFAULT 0,  -- 0 = no limit
    inferences TEXT,  -- JSON string of inference records
    status TEXT DEFAULT 'active'  -- 'active', 'paused', 'completed', 'disabled'
);

CREATE INDEX IF NOT EXISTS idx_focus_sessions_owner_id
ON focus_sessions(owner_id);

CREATE INDEX IF NOT EXISTS idx_focus_sessions_status
ON focus_sessions(status);

-- reminders: owner-controlled proactivity and reminder state
CREATE TABLE IF NOT EXISTS reminders (
    reminder_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    trigger_type TEXT NOT NULL,  -- 'once', 'interval', 'time'
    trigger_data TEXT,  -- JSON string of trigger configuration
    goal TEXT NOT NULL,
    allowed_actions TEXT,  -- comma-separated allowed actions
    quiet_hours_start INTEGER DEFAULT -1,  -- -1 = disabled
    quiet_hours_end INTEGER DEFAULT -1,   -- -1 = disabled
    frequency_cap INTEGER DEFAULT 0,  -- 0 = unlimited
    snooze_minutes INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',  -- 'active', 'paused', 'disabled'
    created_at TEXT DEFAULT (datetime('now')),
    last_triggered TEXT,
    times_triggered INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_reminders_owner_id
ON reminders(owner_id);

CREATE INDEX IF NOT EXISTS idx_reminders_status
ON reminders(status);

"""

class StorageError(Exception):
    pass

class StorageCorruptionError(StorageError):
    pass

class StorageLockError(StorageError):
    pass

def _is_older_database(path: Path) -> bool:
    """Compares the file itself too, because one file can be written in several ways."""
    older = Path.home() / ".aladdin" / "aladdin.db"
    text = os.path.abspath(path)
    for prefix in ("\\\\?\\", "\\\\.\\"):
        text = text.removeprefix(prefix)
    if Path(text) == older:
        return True
    try:
        return os.path.samefile(path, older)
    except FileNotFoundError:
        return False
    except OSError:
        return True  # it cannot be ruled out


class _SQLiteBackend:
    """Low-level SQLite implementation used only by narrow repositories."""

    def __init__(self, db_path=None):
        # There is no default: the older database stays closed (O8), and new personal
        # data has its own store (protected_store.py).
        if not db_path:
            raise StorageError("A database path is required")
        self._db_path = Path(db_path)
        if _is_older_database(self._db_path):
            raise StorageError("The older database stays closed")
        self._local = threading.local()
        self._initialized = False

    def _get_db_path(self):
        return self._db_path

    def _get_connection(self):
            os.makedirs(self._db_path.parent, exist_ok=True)
            if not hasattr(self._local, "conn") or self._local.conn is None:
                conn = sqlite3.connect(str(self._db_path))
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA busy_timeout=5000")
                self._local.conn = conn
            return self._local.conn

    @contextmanager
    def transaction(self):
        conn = self._get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def initialize(self):
            if self._initialized:
                return
            try:
                conn = self._get_connection()
                conn.executescript(SCHEMA_SQL)
                cursor = conn.execute("SELECT version FROM schema_version ORDER BY version DESC LIMIT 1")
                row = cursor.fetchone()
                current_version = row[0] if row else 0
                if current_version < SCHEMA_VERSION:
                    self._run_migrations(conn, current_version)
                    conn.execute("INSERT OR REPLACE INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
                conn.commit()
                self._initialized = True
            except sqlite3.DatabaseError as e:
                raise StorageCorruptionError(f"Database initialization failed: {e}") from e

    def _run_migrations(self, conn, from_version):
        for version in range(from_version + 1, SCHEMA_VERSION + 1):
            if version == 2:
                conn.execute("INSERT OR REPLACE INTO schema_version (version) VALUES (?)", (version,))
            if version == 3:
                conn.execute("INSERT OR REPLACE INTO schema_version (version) VALUES (?)", (version,))

    def _execute_script(self, script):
        conn = self._get_connection()
        try:
            conn.executescript(script)
            conn.commit()
        except sqlite3.DatabaseError as e:
            raise StorageError(f"Schema operation failed: {e}") from e

    def _execute(self, query, params=()):
        conn = self._get_connection()
        try:
            cursor = conn.execute(query, params)
            return cursor.fetchall()
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower():
                raise StorageLockError(f"Database locked: {e}") from e
            raise StorageError(f"Query failed: {e}") from e

    def _execute_one(self, query, params=()):
        conn = self._get_connection()
        try:
            cursor = conn.execute(query, params)
            return cursor.fetchone()
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower():
                raise StorageLockError(f"Database locked: {e}") from e
            raise StorageError(f"Query failed: {e}") from e

    def _execute_insert(self, query, params=()):
        conn = self._get_connection()
        try:
            cursor = conn.execute(query, params)
            conn.commit()
            return cursor.lastrowid
        except sqlite3.DatabaseError as e:
            conn.rollback()
            if "locked" in str(e).lower():
                raise StorageLockError(f"Database locked: {e}") from e
            raise StorageError(f"Insert failed: {e}") from e

    def backup(self, backup_path):
        backup_path = Path(backup_path)
        source = self._db_path.resolve()
        own_files = [Path(f"{source}{suffix}") for suffix in ("", "-wal", "-shm", "-journal")]
        if backup_path.resolve() in own_files:
            raise StorageError("A database cannot be backed up onto its own source")
        if not source.is_file():
            raise StorageError("Backup failed: the source database does not exist")
        try:
            backup_path.touch(exist_ok=False)
        except FileExistsError as e:
            raise StorageError(f"Backup target already exists: {backup_path}") from e
        except OSError as e:
            raise StorageError(f"Backup target cannot be created: {e}") from e
        try:
            target = sqlite3.connect(str(backup_path))
            try:
                self._get_connection().backup(target)
            finally:
                target.close()
        except Exception as e:
            backup_path.unlink(missing_ok=True)
            raise StorageError(f"Backup failed: {e}") from e

    def close(self):
        if hasattr(self._local, "conn") and self._local.conn is not None:
            self._local.conn.close()
            self._local.conn = None


class Storage:
    """Application-facing storage facade with domain-scoped operations.

    Arbitrary SQL, raw connections, whole-database backup, and database paths
    are confined to the private implementation. Application components receive
    only named audit operations and close.
    """

    def __init__(self, db_path=None):
        self.__backend = _SQLiteBackend(db_path)

    def initialize(self) -> None:
        self.__backend.initialize()

    def append_audit(
        self,
        component: str,
        event_type: str,
        severity: str,
        message: str,
        metadata: str | None = None,
        session_id: str | None = None,
    ) -> bool:
        try:
            self.__backend._execute_insert(
                """
                INSERT INTO audit_log (component, event_type, severity, message, metadata, session_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (component, event_type, severity, message, metadata, session_id),
            )
            return True
        except Exception:
            return False

    def list_audit(self, limit: int = 100, session_id: str | None = None) -> list[dict]:
        try:
            if session_id:
                rows = self.__backend._execute(
                    "SELECT id, timestamp, component, event_type, severity, message, metadata, session_id "
                    "FROM audit_log WHERE session_id = ? ORDER BY timestamp DESC LIMIT ?",
                    (session_id, limit),
                )
            else:
                rows = self.__backend._execute(
                    "SELECT id, timestamp, component, event_type, severity, message, metadata, session_id "
                    "FROM audit_log ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                )
            return [dict(row) for row in rows]
        except Exception:
            return []

    def close(self) -> None:
        self.__backend.close()


_global_storage_instance = None

def get_storage(db_path: str | Path | None = None) -> Storage:
    global _global_storage_instance
    if _global_storage_instance is None:
        _global_storage_instance = Storage(db_path)
        try:
            _global_storage_instance.initialize()
        except StorageCorruptionError:
            # Corrupted database — still return the instance so callers can
            # handle the error individually (e.g. the failure-handling test).
            pass
    return _global_storage_instance

def close_storage_cache() -> None:
    """Close and forget the process cache without changing database contents."""
    global _global_storage_instance
    if _global_storage_instance is not None:
        _global_storage_instance.close()
        _global_storage_instance = None
