"""Fixed queries for personal documents, with a permission check of their own.

``KnowledgeManager`` asks Core first. This class asks again, so calling it directly gains
nothing. It accepts no caller-provided SQL and returns no database connections. It does
not protect against hostile code in the same process.
"""

from __future__ import annotations

from sqlite3 import Connection, Row
from typing import Any

from aladdin.knowledge.errors import KnowledgeAccessDenied
from aladdin.knowledge.text import question_words, unspaced_words
from aladdin.memory.access import AccessControl, Action, LockedAccess, Permit
from aladdin.memory.protected_store import ProtectedStore

_DOCUMENTS = (
    "SELECT d.*, (SELECT COUNT(*) FROM passages WHERE document_id = d.id) AS chunk_count"
    " FROM documents d"
)


class KnowledgeRepository:
    """Documents and their passages."""

    def __init__(self, store: ProtectedStore, access: AccessControl | None = None) -> None:
        if access is None or isinstance(access, LockedAccess):
            raise KnowledgeAccessDenied("repository access")
        self.__store = store
        self.__access = access

    def _read(
        self, permit: Permit, action: Action, query: str, values: tuple[Any, ...] = ()
    ) -> list[Row]:
        self.__access.check(permit, action)
        rows = self.__store.read(query, values)
        self.__access.check(permit, action)  # A result that arrives late is thrown away.
        return rows

    def add(
        self, permit: Permit, action: Action, document: dict[str, Any], passages: list[str]
    ) -> Row:
        """Save a document with all its passages, or nothing. Returns what is stored.

        The row is read in the same step, so a logout right after the save cannot make
        a saved document look like a failed one.
        """
        self.__access.check(permit, action)

        def work(connection: Connection) -> Row:
            added = connection.execute(
                "INSERT INTO documents (id, title, source_path, mime_type, size_bytes,"
                " content_hash, created_at) VALUES (:id, :title, :source_path, :mime_type,"
                " :size_bytes, :content_hash, :created_at) ON CONFLICT (content_hash) DO NOTHING",
                document,
            )
            if added.rowcount == 1:  # otherwise the same content is already stored
                connection.executemany(
                    "INSERT INTO passages (document_id, position, content) VALUES (?, ?, ?)",
                    [(document["id"], number, text) for number, text in enumerate(passages, 1)],
                )
            return connection.execute(
                f"{_DOCUMENTS} WHERE content_hash = ?", (document["content_hash"],)
            ).fetchone()

        return self.__store.write(work, lambda step: self.__access.commit(permit, action, step))

    def search(self, permit: Permit, action: Action, question: str, limit: int) -> list[Row]:
        """Best passages first: those with every word, otherwise those with any word."""
        words = question_words(question)
        if not words:
            self.__access.check(permit, action)
            return []
        for joiner in (" AND ", " OR "):
            rows = self._read(
                permit,
                action,
                "SELECT d.*, p.content AS passage, p.position, passages_fts.rank AS score,"
                " (SELECT COUNT(*) FROM passages WHERE document_id = d.id) AS chunk_count"
                " FROM passages_fts JOIN passages p ON p.id = passages_fts.rowid"
                " JOIN documents d ON d.id = p.document_id"
                " WHERE passages_fts MATCH ? ORDER BY passages_fts.rank, p.id LIMIT ?",
                (joiner.join(words), limit),
            )
            if rows:
                return rows
        # Chinese, Japanese and Thai have no spaces, so a word inside a sentence is not
        # in the index. Such words are looked for in the text itself.
        whole = unspaced_words(question)
        if not whole:
            return []
        return self._read(
            permit,
            action,
            "SELECT d.*, p.content AS passage, p.position, 0.0 AS score,"
            " (SELECT COUNT(*) FROM passages WHERE document_id = d.id) AS chunk_count"
            " FROM passages p JOIN documents d ON d.id = p.document_id"
            f" WHERE {' AND '.join(['instr(p.content, ?) > 0'] * len(whole))}"
            " ORDER BY p.id LIMIT ?",
            (*whole, limit),
        )

    def get(self, permit: Permit, action: Action, document_id: str) -> tuple[Row, str] | None:
        """A document and its full text, read in one step so that they always fit."""
        rows = self._read(
            permit,
            action,
            "SELECT d.*, p.content AS passage, COUNT(*) OVER () AS chunk_count"
            " FROM documents d JOIN passages p ON p.document_id = d.id"
            " WHERE d.id = ? ORDER BY p.position",
            (document_id,),
        )
        return (rows[0], "".join(row["passage"] for row in rows)) if rows else None

    def list(self, permit: Permit, action: Action, limit: int, offset: int) -> list[Row]:
        return self._read(
            permit,
            action,
            f"{_DOCUMENTS} ORDER BY d.created_at DESC, d.id LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def delete(self, permit: Permit, action: Action, document_id: str) -> bool:
        """Delete a document, its passages and their index entries."""
        self.__access.check(permit, action)

        def work(connection: Connection) -> bool:
            gone = connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            return gone.rowcount == 1

        return self.__store.write(work, lambda step: self.__access.commit(permit, action, step))

    def statistics(self, permit: Permit, action: Action) -> dict[str, int]:
        row = self._read(
            permit,
            action,
            "SELECT (SELECT COUNT(*) FROM documents) AS document_count,"
            " (SELECT COUNT(*) FROM passages) AS chunk_count,"
            " (SELECT COALESCE(SUM(size_bytes), 0) FROM documents) AS total_size_bytes",
        )[0]
        return dict(row)
