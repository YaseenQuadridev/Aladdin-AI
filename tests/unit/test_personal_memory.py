"""The protected store, the permit rules and personal memories, with made-up text."""

from __future__ import annotations

import os
import sqlite3
import threading

import pytest
from personal_data_helpers import (
    PretendAccess,
    RecordingAudit,
    SignedInGuard,
    new_store,
    reopen,
)

import aladdin.memory.protected_store as store_module
from aladdin.memory import MemoryManager, get_storage
from aladdin.memory.access import (
    REQUIRED_VERIFICATION,
    AccessDenied,
    Action,
    CoreAccess,
    LockedAccess,
    Operation,
    Permit,
    Verification,
)
from aladdin.memory.personal import MemoryDraft, OutcomeUnknownError, PersonalMemories
from aladdin.memory.protected_store import ProtectedStore, StoreError
from aladdin.memory.storage import Storage, StorageError, close_storage_cache
from aladdin.runtime import AuditError, StateGuard

TEA = MemoryDraft("drinks", "The made-up owner likes zebra-striped tea")


@pytest.fixture
def world(tmp_path):
    guard = SignedInGuard()
    with guard.request() as ticket:
        store = new_store(tmp_path)
        access = PretendAccess(guard, ticket)
        audit = RecordingAudit()
        yield guard, access, audit, store, PersonalMemories(store, audit, access)
        store.close()


# --- The lock ---


def test_every_operation_has_a_verification_rule():
    assert set(REQUIRED_VERIFICATION) == set(Operation)


@pytest.mark.parametrize("operation", list(Operation))
def test_real_access_refuses_every_operation(operation):
    guard = StateGuard()
    action = Action(operation, "anything")
    with guard.request() as ticket:
        for access in (LockedAccess(), CoreAccess(guard, ticket)):
            with pytest.raises(AccessDenied):
                access.request(action)
            with pytest.raises(AccessDenied):
                access.check(Permit("forged"), action)
            with pytest.raises(AccessDenied):
                access.commit(Permit("forged"), action, lambda: pytest.fail("step ran"))


def test_an_owner_session_alone_does_not_unlock_anything():
    guard = SignedInGuard()
    with guard.request() as ticket, pytest.raises(AccessDenied):
        CoreAccess(guard, ticket).request(Action(Operation.KNOWLEDGE_SEARCH))


def test_a_yes_without_an_owner_session_does_not_unlock_anything():
    guard = StateGuard()
    with guard.request() as ticket, pytest.raises(AccessDenied):
        PretendAccess(guard, ticket).request(Action(Operation.KNOWLEDGE_SEARCH))


def test_memories_are_locked_by_default_and_touch_nothing(tmp_path):
    store, audit = new_store(tmp_path), RecordingAudit()
    memories = PersonalMemories(store, audit)
    for call in (
        lambda: memories.save(TEA, Permit("x")),
        lambda: memories.read(Permit("x")),
        lambda: memories.read_sensitive(Permit("x")),
        lambda: memories.delete("x", Permit("x")),
    ):
        with pytest.raises(AccessDenied, match="OQ-013"):
            call()
    assert audit.records == []
    assert store.read("SELECT * FROM memories") == []
    store.close()


# --- Permits ---


def test_a_permit_covers_only_its_exact_action(world):
    _, access, _, _, memories = world
    permit = access.request(TEA.action())
    other = MemoryDraft("drinks", "Something the owner never saw")
    with pytest.raises(AccessDenied):
        memories.save(other, permit)
    with pytest.raises(AccessDenied):
        memories.read(permit)


def test_a_save_permit_works_once(world):
    _, access, _, store, memories = world
    permit = access.request(TEA.action())
    memories.save(TEA, permit)
    with pytest.raises(AccessDenied):
        memories.save(TEA, permit)
    assert len(store.read("SELECT * FROM memories")) == 1


@pytest.mark.parametrize("ending", ["revoke", "shutdown", "sign_out"])
def test_a_permit_ends_with_the_session(world, ending):
    guard, access, _, _, memories = world
    permit = access.request(Action(Operation.MEMORY_READ))
    if ending == "sign_out":
        guard.signed_in = False
    else:
        getattr(guard, ending)()
    with pytest.raises(AccessDenied):
        memories.read(permit)
    with pytest.raises(AccessDenied):
        access.request(Action(Operation.MEMORY_READ))


def test_recent_proof_is_needed_to_get_a_permit_but_not_to_keep_it(world):
    _, access, _, _, memories = world
    permit = access.request(Action(Operation.MEMORY_READ_SENSITIVE))
    access.proved = {Verification.SESSION}
    assert memories.read_sensitive(permit) == []
    with pytest.raises(AccessDenied):
        access.request(Action(Operation.MEMORY_READ_SENSITIVE))
    with pytest.raises(AccessDenied):
        access.request(Action(Operation.MEMORY_DELETE, "x"))


def test_secrets_and_personal_text_are_not_in_repr(world):
    _, access, _, _, memories = world
    permit = access.request(TEA.action())
    assert permit.reference not in repr(permit)
    assert len(permit.reference) == 64
    memories.save(TEA, permit)
    stored = memories.read(access.request(Action(Operation.MEMORY_READ)))
    for thing in (TEA, TEA.action(), stored[0]):
        assert "zebra" not in repr(thing)


# --- Memories ---


def test_save_read_correct_and_delete_survive_a_restart(world, tmp_path):
    guard, access, audit, store, memories = world
    memory_id = memories.save(TEA, access.request(TEA.action()))
    store.close()
    store = reopen(tmp_path)
    memories = PersonalMemories(store, audit, access)

    read = Action(Operation.MEMORY_READ)
    first = memories.read(access.request(read))[0]
    assert (first.id, first.content, first.classification) == (memory_id, TEA.content, "M1")
    assert (first.provenance, first.owner_scope, first.approval) == (
        "explicit",
        "owner",
        "approved",
    )

    better = MemoryDraft("drinks", "The made-up owner likes plain tea", replaces=memory_id)
    memories.save(better, access.request(better.action()))
    second = memories.read(access.request(read), "drinks")[0]
    assert second.content == better.content
    assert second.created_at == first.created_at
    assert second.updated_at >= first.updated_at
    assert memories.read(access.request(read), "other") == []

    delete = Action(Operation.MEMORY_DELETE, memory_id)
    assert memories.delete(memory_id, access.request(delete)) is True
    assert memories.delete(memory_id, access.request(delete)) is False
    assert memories.read(access.request(read)) == []
    store.close()


def test_deleted_text_is_gone_from_the_file(world, tmp_path):
    _, access, _, store, memories = world
    memory_id = memories.save(TEA, access.request(TEA.action()))
    memories.delete(memory_id, access.request(Action(Operation.MEMORY_DELETE, memory_id)))
    store.close()
    for file in (tmp_path / "protected").iterdir():
        assert b"zebra-striped" not in file.read_bytes()


def test_correcting_a_missing_memory_changes_nothing(world):
    _, access, _, store, memories = world
    draft = MemoryDraft("drinks", "text", replaces="missing")
    with pytest.raises(StoreError, match="not-found"):
        memories.save(draft, access.request(draft.action()))
    assert store.read("SELECT * FROM memories") == []


def test_sensitive_memories_are_raised_and_kept_apart(world):
    _, access, _, _, memories = world
    draft = MemoryDraft("note", "a made-up medical note", "M0")
    assert draft.classification == "M2"
    assert MemoryDraft("note", "a made-up medical note", "M3").classification == "M3"
    memories.save(draft, access.request(draft.action()))
    assert memories.read(access.request(Action(Operation.MEMORY_READ))) == []
    permit = access.request(Action(Operation.MEMORY_READ_SENSITIVE))
    assert [m.content for m in memories.read_sensitive(permit)] == [draft.content]


@pytest.mark.parametrize(
    "values", [("", "x"), ("x", " "), ("x" * 101, "x"), ("x", "x" * 4001), ("x", "x", "M9")]
)
def test_unusable_drafts_are_refused(values):
    with pytest.raises(ValueError):
        MemoryDraft(*values)


# --- Audit ---


def test_audit_records_facts_without_personal_text(world):
    _, access, audit, _, memories = world
    memories.save(TEA, access.request(TEA.action()))
    memories.read(access.request(Action(Operation.MEMORY_READ)))
    assert audit.records == [
        {"event": "about_to", "action": "memory.save"},
        {"event": "outcome", "about": "record-1", "result": "done"},
        {"event": "about_to", "action": "memory.read"},
        {"event": "outcome", "about": "record-3", "result": "done", "results": 1},
    ]


def test_nothing_happens_when_the_first_record_cannot_be_saved(world):
    _, access, audit, store, memories = world
    audit.fail_on = "about_to"
    with pytest.raises(AuditError):
        memories.save(TEA, access.request(TEA.action()))
    assert store.read("SELECT * FROM memories") == []


def test_an_outcome_that_cannot_be_saved_is_reported_as_unknown(world):
    _, access, audit, store, memories = world
    audit.fail_on = "outcome"
    with pytest.raises(OutcomeUnknownError):
        memories.save(TEA, access.request(TEA.action()))
    assert len(store.read("SELECT * FROM memories")) == 1


def test_a_logout_just_before_the_save_leaves_nothing(world):
    guard, access, audit, store, memories = world
    permit = access.request(TEA.action())
    record = audit.record

    def record_then_log_out(event, **facts):
        guard.revoke("logout")
        return record(event, **facts)

    audit.record = record_then_log_out
    with pytest.raises(AccessDenied):
        memories.save(TEA, permit)
    assert store.read("SELECT * FROM memories") == []
    assert audit.records[-1]["result"] == "failed"


# --- The store ---


def test_store_errors_carry_no_personal_text(tmp_path):
    store = new_store(tmp_path)
    with pytest.raises(StoreError) as caught:
        store.read("SELECT * FROM passages_fts WHERE passages_fts MATCH ?", ('"zebra secret',))
    error = caught.value
    assert "zebra" not in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    store.close()
    with pytest.raises(StoreError, match="closed"):
        store.read("SELECT 1")


def test_create_never_touches_an_existing_file(tmp_path):
    new_store(tmp_path).close()
    before = (tmp_path / "protected" / "personal.db").read_bytes()
    with pytest.raises(StoreError, match="already-exists"):
        new_store(tmp_path, "store-2")
    assert (tmp_path / "protected" / "personal.db").read_bytes() == before


def test_a_failed_create_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_SCHEMA", ("NOT SQL",))
    with pytest.raises(StoreError):
        new_store(tmp_path)
    assert list((tmp_path / "protected").iterdir()) == []


def test_open_refuses_what_is_missing_foreign_or_mismatched(tmp_path):
    folder = tmp_path / "protected"
    folder.mkdir()
    with pytest.raises(StoreError, match="missing"):
        reopen(tmp_path)
    assert list(folder.iterdir()) == []

    foreign = folder / "personal.db"
    with sqlite3.connect(foreign) as connection:
        connection.execute("CREATE TABLE conversation_turns (content TEXT)")
    connection.close()
    before = foreign.read_bytes()
    with pytest.raises(StoreError, match="wrong-file"):
        reopen(tmp_path)
    assert foreign.read_bytes() == before
    foreign.unlink()

    new_store(tmp_path).close()
    with pytest.raises(StoreError, match="wrong-store"):
        reopen(tmp_path, "store-2")

    foreign.write_bytes(b"not a database" * 100)
    with pytest.raises(StoreError, match="damaged"):
        reopen(tmp_path)


def test_a_second_name_for_another_file_is_refused(tmp_path):
    folder = tmp_path / "protected"
    folder.mkdir()
    old = tmp_path / "aladdin.db"
    sqlite3.connect(old).close()
    old.write_bytes(b"old data")
    os.link(old, folder / "personal.db")
    with pytest.raises(StoreError, match="wrong-file"):
        reopen(tmp_path)
    assert old.read_bytes() == b"old data"


def test_only_a_safe_protected_folder_is_accepted(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(StoreError, match="wrong-folder"):
        ProtectedStore.create(other, "store-1", lambda _: None)
    folder = tmp_path / "protected"
    folder.mkdir()
    with pytest.raises(StoreError, match="unsafe-folder"):
        ProtectedStore.create(folder, "store-1", lambda _: "another group can change it")
    assert list(folder.iterdir()) == []


def test_only_one_aladdin_can_use_a_store(tmp_path):
    store = new_store(tmp_path)
    with pytest.raises(StoreError, match="busy"):
        reopen(tmp_path)
    store.close()
    reopen(tmp_path).close()


def test_a_damaged_search_index_is_rebuilt(tmp_path):
    store = new_store(tmp_path)

    def fill(connection):
        connection.execute("INSERT INTO documents VALUES ('d', 't', 'p', 'm', 1, 'h', 'c')")
        connection.execute(
            "INSERT INTO passages (document_id, position, content) VALUES ('d', 1, 'zebra')"
        )
        connection.execute("INSERT INTO passages_fts (passages_fts) VALUES ('delete-all')")

    store.write(fill, lambda step: step())
    query = "SELECT rowid FROM passages_fts WHERE passages_fts MATCH 'zebra'"
    assert store.read(query) == []
    store.close()
    store = reopen(tmp_path)
    assert len(store.read(query)) == 1
    store.close()


def test_writes_from_several_threads_are_all_kept(tmp_path):
    store = new_store(tmp_path)

    def add(number):
        store.write(
            lambda c: c.execute(
                "INSERT INTO documents VALUES (?, 't', 'p', 'm', 1, ?, 'c')", (number, number)
            ),
            lambda step: step(),
        )

    threads = [threading.Thread(target=add, args=(str(n),)) for n in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert store.read("SELECT COUNT(*) FROM documents")[0][0] == 20
    store.close()


# --- The older storage ---


def test_the_older_database_can_never_be_opened(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    old = tmp_path / ".aladdin" / "aladdin.db"
    for path in (old, tmp_path / ".aladdin" / "x" / ".." / "aladdin.db"):
        with pytest.raises(StorageError, match="older database"):
            Storage(path)
    assert not old.parent.exists()


def test_nothing_is_opened_without_a_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    close_storage_cache()
    with pytest.raises(StorageError):
        get_storage()
    manager = MemoryManager()
    assert manager.log_audit("test", "event", "INFO", "message") is False
    assert manager.get_audit_log() == []
    assert list(tmp_path.iterdir()) == []
