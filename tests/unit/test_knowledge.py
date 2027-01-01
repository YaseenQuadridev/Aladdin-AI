"""Regression coverage for fail-closed personal knowledge access."""

from __future__ import annotations

from datetime import datetime

import pytest

from aladdin.knowledge import (
    KnowledgeAccessDenied,
    KnowledgeDocument,
    KnowledgeManager,
    SearchResult,
    get_knowledge_manager,
    reset_knowledge_manager,
)


class _StorageTrap:
    """Record and reject any attempt to use storage through a denied manager."""

    def __init__(self) -> None:
        self.accesses: list[str] = []

    def __getattr__(self, name: str):
        self.accesses.append(name)
        raise AssertionError(f"Denied KnowledgeManager accessed storage.{name}")


@pytest.fixture(autouse=True)
def reset_global_manager():
    reset_knowledge_manager()
    yield
    reset_knowledge_manager()


def test_manager_construction_and_global_access_are_storage_lazy(monkeypatch):
    import aladdin.memory.storage as storage_module

    def reject_storage_open(*args, **kwargs):
        pytest.fail("KnowledgeManager must not open storage before owner authorization")

    monkeypatch.setattr(storage_module, "get_storage", reject_storage_open)

    manager = KnowledgeManager()
    assert manager._storage is None
    assert get_knowledge_manager() is get_knowledge_manager()

    with pytest.raises(KnowledgeAccessDenied, match="KD-001"):
        get_knowledge_manager().search("private query")


def test_all_public_knowledge_operations_deny_before_io(tmp_path):
    storage = _StorageTrap()
    manager = KnowledgeManager(storage=storage)
    private_file = tmp_path / "private.txt"
    original_content = "private personal passage"
    private_file.write_text(original_content, encoding="utf-8")


    operations = [
        manager.initialize,
        lambda: manager.ingest_document(private_file),
        lambda: manager._extract_text(private_file),
        lambda: manager.search("private"),
        lambda: manager.get_document("1"),
        manager.list_documents,
        lambda: manager.delete_document("1"),
        manager.get_stats,
    ]

    for operation in operations:
        with pytest.raises(KnowledgeAccessDenied, match="KD-001"):
            operation()

    assert storage.accesses == []
    assert private_file.read_text(encoding="utf-8") == original_content


def test_missing_document_still_denies_before_path_validation(tmp_path):
    manager = KnowledgeManager()

    with pytest.raises(KnowledgeAccessDenied, match="KD-001"):
        manager.ingest_document(tmp_path / "does-not-exist.txt")


def test_knowledge_document_preview_is_bounded():
    now = datetime.now()
    document = KnowledgeDocument(
        id="doc-1",
        title="Private",
        source_path=None,
        mime_type="text/plain",
        size_bytes=205,
        content_hash="hash",
        content_text="x" * 205,
        created_at=now,
        updated_at=now,
    )

    assert document.preview == ("x" * 200) + "..."


def test_search_result_dataclass_remains_constructible():
    now = datetime.now()
    document = KnowledgeDocument(
        id="doc-1",
        title="Private",
        source_path=None,
        mime_type="text/plain",
        size_bytes=7,
        content_hash="hash",
        content_text="private",
        created_at=now,
        updated_at=now,
    )

    result = SearchResult(document=document, snippet="private", rank=0.5)

    assert result.document is document
    assert result.snippet == "private"
    assert result.rank == 0.5
