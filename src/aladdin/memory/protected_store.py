"""The local database for personal memories and documents.

It is a new, separate file. It has one fixed name inside a folder called ``protected``,
so no caller can point it at Aladdin's older database, which stays closed (O8). Creating
a store never opens an existing one, and opening one never creates it.

The file is not encrypted (O5). Error messages carry a fixed code only, because the
original database error can contain the owner's text.

Nothing here decides who may use the data. Only ``PersonalMemories`` and
``KnowledgeRepository`` may use this class, and both ask Core first.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from aladdin.runtime.folders import file_problem, folder_problem

PROTECTED_FOLDER_NAME = "protected"
STORE_FILE_NAME = "personal.db"
APPLICATION_ID = 0x414C4450  # "ALDP"
SCHEMA_VERSION = 1
OLDEST_SQLITE = (3, 42, 0)  # the first one that can wipe deleted text from the index
_HELPER_FILES = ("-journal", "-wal", "-shm")

T = TypeVar("T")
FolderCheck = Callable[[Path], "str | None"]

_SCHEMA = (
    """CREATE TABLE store_info (
        only_row INTEGER PRIMARY KEY CHECK (only_row = 1),
        store_id TEXT NOT NULL
    )""",
    """CREATE TABLE memories (
        id TEXT PRIMARY KEY,
        category TEXT NOT NULL,
        content TEXT NOT NULL,
        classification TEXT NOT NULL CHECK (classification IN ('M0', 'M1', 'M2', 'M3')),
        provenance TEXT NOT NULL CHECK (provenance = 'explicit'),
        owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
        approval TEXT NOT NULL CHECK (approval = 'approved'),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE documents (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        source_path TEXT NOT NULL,
        mime_type TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        content_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE passages (
        id INTEGER PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        content TEXT NOT NULL,
        UNIQUE (document_id, position)
    )""",
    # Marks (M*) are part of words, so that Hindi and Urdu words are not cut apart.
    """CREATE VIRTUAL TABLE passages_fts USING fts5(
        content, content='passages', content_rowid='id',
        tokenize="porter unicode61 categories 'L* N* Co M*'"
    )""",
    """CREATE TRIGGER passages_added AFTER INSERT ON passages BEGIN
        INSERT INTO passages_fts (rowid, content) VALUES (new.id, new.content);
    END""",
    """CREATE TRIGGER passages_removed AFTER DELETE ON passages BEGIN
        INSERT INTO passages_fts (passages_fts, rowid, content)
        VALUES ('delete', old.id, old.content);
    END""",
)


class StoreError(Exception):
    """A store problem, described only by a fixed code."""

    def __init__(self, code: str) -> None:
        super().__init__(f"The personal data store reported a problem ({code}).")
        self.code = code
        self.outcome_unknown = False  # True if the save may have worked all the same


def _error_code(error: BaseException) -> str:
    if isinstance(error, sqlite3.OperationalError) and "locked" in str(error).lower():
        return "busy"
    if type(error) is sqlite3.DatabaseError:
        return "damaged"
    return "failed"


def _content_free(work: Callable[[], T]) -> T:
    """Replace database errors with a fixed code.

    The new error is raised after the ``except`` block, so Python does not attach the
    original one to it.
    """
    try:
        return work()
    except (sqlite3.Error, sqlite3.Warning, OSError, UnicodeError) as error:
        code = _error_code(error)
        unknown = getattr(error, "outcome_unknown", False)
    replaced = StoreError(code)
    replaced.outcome_unknown = unknown
    raise replaced


def _is_redirect(path: Path) -> bool:
    details = os.lstat(path)
    reparse = getattr(details, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    return stat.S_ISLNK(details.st_mode) or bool(reparse)


def _check_file(path: Path, file_check: FolderCheck) -> None:
    """Refuse a file that leads elsewhere, or that another account can use."""
    details = os.lstat(path)
    if _is_redirect(path) or not stat.S_ISREG(details.st_mode) or details.st_nlink != 1:
        raise StoreError("wrong-file")
    if file_check(path) is not None:
        raise StoreError("unsafe-file")


def _check_folder(folder: Path, folder_check: FolderCheck) -> None:
    if sqlite3.sqlite_version_info < OLDEST_SQLITE:
        raise StoreError("old-sqlite")
    if not folder.is_absolute() or folder.name != PROTECTED_FOLDER_NAME:
        raise StoreError("wrong-folder")
    if not folder.is_dir() or _is_redirect(folder):
        raise StoreError("wrong-folder")
    if folder_check(folder) is not None:
        raise StoreError("unsafe-folder")


class ProtectedStore:
    """One open personal data store. Use ``create`` or ``open``."""

    def __init__(self, connection: sqlite3.Connection, store_id: str) -> None:
        self._connection = connection
        self._lock = threading.RLock()
        self._closed = False
        self.store_id = store_id

    @classmethod
    def create(
        cls, folder: Path, store_id: str, folder_check: FolderCheck = folder_problem
    ) -> ProtectedStore:
        """Make a new, empty store. Refused if a store file is already there."""
        if not store_id:
            raise StoreError("wrong-store")
        return cls(_content_free(lambda: cls._create(folder, store_id, folder_check)), store_id)

    @classmethod
    def _create(cls, folder: Path, store_id: str, folder_check: FolderCheck) -> sqlite3.Connection:
        _check_folder(folder, folder_check)
        path = folder / STORE_FILE_NAME
        if any(os.path.lexists(f"{path}{end}") for end in ("", *_HELPER_FILES)):
            raise StoreError("already-exists")
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        connection = None
        try:
            connection = cls._connect(path)
            connection.execute("BEGIN IMMEDIATE")
            for statement in _SCHEMA:
                connection.execute(statement)
            connection.execute("INSERT INTO store_info VALUES (1, ?)", (store_id,))
            connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.execute("COMMIT")
            cls._prepare(connection)
        except BaseException:
            if connection is not None:
                connection.close()
            path.unlink(missing_ok=True)  # Only the empty file made above.
            raise
        return connection

    @classmethod
    def open(
        cls,
        folder: Path,
        store_id: str,
        folder_check: FolderCheck = folder_problem,
        file_check: FolderCheck = file_problem,
    ) -> ProtectedStore:
        """Open an existing store that carries this store number."""
        return cls(
            _content_free(lambda: cls._open(folder, store_id, folder_check, file_check)), store_id
        )

    @classmethod
    def _open(
        cls, folder: Path, store_id: str, folder_check: FolderCheck, file_check: FolderCheck
    ) -> sqlite3.Connection:
        _check_folder(folder, folder_check)
        path = folder / STORE_FILE_NAME
        if not os.path.lexists(path):
            raise StoreError("missing")
        _check_file(path, file_check)
        for end in _HELPER_FILES:  # The database writes old text into these.
            helper = Path(f"{path}{end}")
            if os.path.lexists(helper):
                _check_file(helper, file_check)
        connection = cls._connect(path)
        try:
            if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise StoreError("wrong-file")
            if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                raise StoreError("wrong-version")
            found = connection.execute("SELECT store_id FROM store_info").fetchone()
            if found is None or found[0] != store_id:
                raise StoreError("wrong-store")
            if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise StoreError("damaged")
            cls._prepare(connection)
            cls._repair_index(connection)
        except BaseException:
            connection.close()
            raise
        return connection

    @staticmethod
    def _connect(path: Path) -> sqlite3.Connection:
        # mode=rw never creates a file. isolation_level=None: transactions are explicit.
        connection = sqlite3.connect(
            f"{path.as_uri()}?mode=rw",
            uri=True,
            timeout=0.3,
            isolation_level=None,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        # Personal text must not be left in helper files or in freed space.
        connection.execute("PRAGMA temp_store = MEMORY")
        connection.execute("PRAGMA secure_delete = ON")
        connection.execute("PRAGMA foreign_keys = ON")
        # One Aladdin at a time: the lock is taken here and kept until the store closes.
        connection.execute("PRAGMA locking_mode = EXCLUSIVE")
        return connection

    @staticmethod
    def _prepare(connection: sqlite3.Connection) -> None:
        # The journal holds the old text of a change. This empties it after every save.
        if connection.execute("PRAGMA journal_mode = TRUNCATE").fetchone()[0] != "truncate":
            raise StoreError("failed")
        connection.execute("BEGIN EXCLUSIVE")
        try:
            connection.execute(
                "INSERT INTO passages_fts (passages_fts, rank) VALUES ('secure-delete', 1)"
            )
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise

    @staticmethod
    def _repair_index(connection: sqlite3.Connection) -> None:
        """The index is built from the stored passages, so it can be rebuilt from them."""
        try:
            connection.execute(
                "INSERT INTO passages_fts (passages_fts, rank) VALUES ('integrity-check', 1)"
            )
        except sqlite3.DatabaseError:
            connection.execute("INSERT INTO passages_fts (passages_fts) VALUES ('rebuild')")

    def read(self, query: str, values: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        """Run one fixed query from a repository."""
        with self._lock:
            self._require_open()
            return _content_free(lambda: self._connection.execute(query, values).fetchall())

    def write(
        self,
        work: Callable[[sqlite3.Connection], T],
        commit_step: Callable[[Callable[[], object]], object],
    ) -> T:
        """Save everything ``work`` does, or nothing.

        ``commit_step`` receives the final step and must run it under Core's lock, after
        checking the permit again. If it refuses, or anything else goes wrong, the store
        is left as it was.
        """
        with self._lock:
            self._require_open()
            return _content_free(lambda: self._write(work, commit_step))

    def _write(
        self,
        work: Callable[[sqlite3.Connection], T],
        commit_step: Callable[[Callable[[], object]], object],
    ) -> T:
        committing = False

        def save() -> None:
            nonlocal committing
            committing = True
            self._connection.execute("COMMIT")

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            result = work(self._connection)
            commit_step(save)
        except BaseException as error:
            if self._connection.in_transaction:
                self._connection.execute("ROLLBACK")
            elif committing:
                error.outcome_unknown = True  # type: ignore[attr-defined]
            raise
        return result

    def _require_open(self) -> None:
        if self._closed:
            raise StoreError("closed")

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._connection.close()
