"""Personal documents: add, search, read and delete them, if Core allows it.

Everything is refused today (KD-001). Without an access check from Core, or without a
permit from it, each operation stops before a file, the store or the audit log is used.
Results are for the owner's results view only. They must not enter a conversation or be
sent to any model, including a local one (KD-002, O11).
"""

from __future__ import annotations

import hashlib
import os
import stat
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from sqlite3 import Row
from typing import Any, TypeVar

from aladdin.knowledge.errors import (
    KnowledgeAccessDenied,
    KnowledgeCorruptionError,
    KnowledgeError,
)
from aladdin.knowledge.repository import KnowledgeRepository
from aladdin.knowledge.text import MAX_FILE_BYTES, MIME_TYPES, decode, split_passages
from aladdin.memory.access import (
    AccessControl,
    AccessDenied,
    Action,
    AuditSink,
    LockedAccess,
    Operation,
    Permit,
)
from aladdin.memory.personal import run_recorded
from aladdin.memory.protected_store import ProtectedStore

__all__ = [
    "KnowledgeAccessDenied",
    "KnowledgeCorruptionError",
    "KnowledgeDocument",
    "KnowledgeError",
    "KnowledgeManager",
    "SearchResult",
    "get_knowledge_manager",
    "reset_knowledge_manager",
]

MAX_RESULTS = 50
T = TypeVar("T")


# Personal text is left out of repr, so that logging one of these cannot reveal it.
@dataclass
class KnowledgeDocument:
    """A document in the knowledge base. Lists and searches leave ``content_text`` empty."""

    id: str
    title: str = field(repr=False)
    source_path: str | None = field(repr=False)
    mime_type: str
    size_bytes: int
    content_hash: str = field(repr=False)
    content_text: str = field(repr=False)
    created_at: datetime
    updated_at: datetime
    chunk_count: int = 0

    @property
    def preview(self) -> str:
        """Get a preview of the content (first 200 chars)."""
        return self.content_text[:200] + ("..." if len(self.content_text) > 200 else "")


@dataclass
class SearchResult:
    """One matching passage and the document it came from."""

    document: KnowledgeDocument
    snippet: str = field(repr=False)
    rank: float
    position: int = 0


class KnowledgeManager:
    """The way in to personal documents. Locked unless Core supplies its access check."""

    def __init__(
        self,
        storage: ProtectedStore | None = None,
        audit: AuditSink | None = None,
        access: AccessControl | None = None,
    ) -> None:
        # Construction is side-effect free. No database connection is opened.
        self._storage = storage
        self._audit = audit
        self._access: AccessControl = access or LockedAccess()

    def _require(self, permit: Permit | None, action: Action, operation: str) -> Permit:
        if permit is not None:
            try:
                self._access.check(permit, action)
                return permit
            except AccessDenied:
                pass
        raise KnowledgeAccessDenied(operation)

    def _run(
        self,
        permit: Permit | None,
        action: Action,
        operation: str,
        work: Callable[[KnowledgeRepository, Permit], T],
        count: Callable[[T], int] | None = None,
    ) -> T:
        allowed = self._require(permit, action, operation)
        if self._storage is None or self._audit is None:
            raise KnowledgeError("The personal data store is not connected")
        repository = KnowledgeRepository(self._storage, self._access)
        return run_recorded(
            self._audit, self._access, allowed, action, lambda: work(repository, allowed), count
        )

    def initialize(self) -> None:
        """Always refused. Only owner setup may create the store."""
        raise KnowledgeAccessDenied("schema initialization")

    def _extract_text(self, file_path: Path, permit: Permit | None = None) -> tuple[bytes, str]:
        """Read one text file the owner named. Returns its bytes and its text."""
        self._require(permit, _add_action(file_path), "document file read")
        # Refused before Windows looks it up, which would contact the other computer.
        if str(file_path).replace("/", "\\").startswith("\\\\"):
            raise KnowledgeError("Files on a network or a device cannot be added")
        if Path(file_path).suffix.lower() not in MIME_TYPES:
            raise KnowledgeError("Only .txt and .md files can be added")
        if not Path(file_path).is_absolute():
            raise KnowledgeError("The full path of the file is needed")
        data: bytes | None = None
        try:
            # Opening something that is not a file, such as a pipe, could wait forever.
            if not stat.S_ISREG(os.lstat(file_path).st_mode):
                raise OSError
            with open(file_path, "rb") as handle:
                # Checked on the opened file, so it cannot be swapped in between.
                if stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    data = handle.read(MAX_FILE_BYTES + 1)
        except OSError:
            pass
        if data is None:
            raise KnowledgeError("The file could not be read")
        if len(data) > MAX_FILE_BYTES:
            raise KnowledgeError("The file is too large")
        text = decode(data)
        if text is None:
            raise KnowledgeError("The file is not readable text")
        if not text.strip():
            raise KnowledgeError("The file is empty")
        return data, text

    def ingest_document(self, file_path: Path, permit: Permit | None = None) -> KnowledgeDocument:
        """Add one file. The same content is stored once."""
        action = _add_action(file_path)

        def work(repository: KnowledgeRepository, allowed: Permit) -> KnowledgeDocument:
            data, text = self._extract_text(file_path, allowed)
            path = Path(file_path)
            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            document = {
                "id": uuid.uuid4().hex,
                "title": path.stem,
                "source_path": str(path.absolute()),
                "mime_type": MIME_TYPES[path.suffix.lower()],
                "size_bytes": len(data),
                "content_hash": content_hash,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            return _document(repository.add(allowed, action, document, split_passages(text)))

        return self._run(permit, action, "document ingestion", work)

    def search(
        self, query: str, limit: int = 10, permit: Permit | None = None
    ) -> list[SearchResult]:
        """Find matching passages. No answer is written and no model is involved (O15)."""

        def work(repository: KnowledgeRepository, allowed: Permit) -> list[SearchResult]:
            wanted = max(1, min(limit, MAX_RESULTS))
            return [
                SearchResult(_document(row), row["passage"], row["score"], row["position"])
                for row in repository.search(allowed, SEARCH, query, wanted)
            ]

        return self._run(permit, SEARCH, "document search", work, len)

    def get_document(self, doc_id: str, permit: Permit | None = None) -> KnowledgeDocument | None:
        """Read one document in full."""

        def work(repository: KnowledgeRepository, allowed: Permit) -> KnowledgeDocument | None:
            found = repository.get(allowed, READ, doc_id)
            return _document(*found) if found else None

        return self._run(permit, READ, "document read", work)

    def list_documents(
        self, limit: int = 50, offset: int = 0, permit: Permit | None = None
    ) -> list[KnowledgeDocument]:
        """List documents without their text, newest first."""
        return self._run(
            permit,
            READ,
            "document listing",
            lambda repository, allowed: [
                _document(row)
                for row in repository.list(allowed, READ, max(1, limit), max(0, offset))
            ],
            len,
        )

    def delete_document(self, doc_id: str, permit: Permit | None = None) -> bool:
        """Permanently delete one document from Aladdin. The original file is not touched."""
        action = Action(Operation.KNOWLEDGE_DELETE, doc_id)
        return self._run(
            permit,
            action,
            "document deletion",
            lambda repository, allowed: repository.delete(allowed, action, doc_id),
        )

    def get_stats(self, permit: Permit | None = None) -> dict[str, Any]:
        """Counts and sizes. They are as private as the documents (O9)."""
        return self._run(
            permit,
            READ,
            "knowledge statistics",
            lambda repository, allowed: repository.statistics(allowed, READ),
        )


SEARCH = Action(Operation.KNOWLEDGE_SEARCH)
READ = Action(Operation.KNOWLEDGE_READ)


def _add_action(file_path: Path) -> Action:
    return Action(Operation.KNOWLEDGE_ADD, str(file_path))


def _document(row: Row, text: str = "") -> KnowledgeDocument:
    created = datetime.fromisoformat(row["created_at"])
    return KnowledgeDocument(
        id=row["id"],
        title=row["title"],
        source_path=row["source_path"],
        mime_type=row["mime_type"],
        size_bytes=row["size_bytes"],
        content_hash=row["content_hash"],
        content_text=text,
        created_at=created,
        updated_at=created,
        chunk_count=row["chunk_count"],
    )


# Global knowledge manager instance
_knowledge_manager_instance: KnowledgeManager | None = None


def get_knowledge_manager() -> KnowledgeManager:
    """Get the global knowledge manager instance. It is always locked."""
    global _knowledge_manager_instance
    if _knowledge_manager_instance is None:
        _knowledge_manager_instance = KnowledgeManager()
    return _knowledge_manager_instance


def reset_knowledge_manager() -> None:
    """Forget the process-level manager cache without changing stored data."""
    global _knowledge_manager_instance
    _knowledge_manager_instance = None
