"""
Knowledge package for Aladdin AI.

Exports the fail-closed knowledge manager and related data types.
"""

from aladdin.knowledge.manager import (
    KnowledgeAccessDenied,
    KnowledgeCorruptionError,
    KnowledgeDocument,
    KnowledgeError,
    KnowledgeManager,
    SearchResult,
    get_knowledge_manager,
    reset_knowledge_manager,
)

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
