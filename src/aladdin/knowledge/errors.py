"""Errors of the knowledge package. No message contains a question, a title or a path."""

from __future__ import annotations

from aladdin.memory.access import AccessDenied


class KnowledgeError(Exception):
    """Base exception for knowledge errors."""


class KnowledgeCorruptionError(KnowledgeError):
    """Raised when knowledge base corruption is detected."""


class KnowledgeAccessDenied(KnowledgeError, AccessDenied):
    """Raised when owner identity is unavailable for personal knowledge."""

    def __init__(self, operation: str = "access") -> None:
        Exception.__init__(
            self,
            f"Personal knowledge {operation} denied: verified owner identity "
            "is unavailable (KD-001).",
        )
