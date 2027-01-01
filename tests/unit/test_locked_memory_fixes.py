"""Bugs found behind the memory lock, with made-up text and a pretend sign-in."""

from __future__ import annotations

import os
import sqlite3

import pytest
from personal_data_helpers import (
    PretendAccess,
    RecordingAudit,
    SignedInGuard,
    new_store,
    reopen,
)

import aladdin.memory.access as access_module
import aladdin.memory.protected_store as store_module
from aladdin.memory.access import AccessDenied, Action, Operation
from aladdin.memory.classification import get_category_for_key
from aladdin.memory.personal import MemoryDraft, PersonalMemories
from aladdin.memory.protected_store import ProtectedStore, StoreError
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


def _saved(store):
    return store.read("SELECT COUNT(*) FROM memories")[0][0]


def test_an_approval_works_once_even_if_the_first_try_stopped_early(world):
    _, access, audit, store, memories = world
    permit = access.request(TEA.action())
    audit.fail_on = "about_to"
    with pytest.raises(AuditError):
        memories.save(TEA, permit)
    audit.fail_on = None
    with pytest.raises(AccessDenied):
        memories.save(TEA, permit)
    assert _saved(store) == 0


def test_an_approval_ends_after_a_minute(world, monkeypatch):
    _, access, _, store, memories = world
    memory_id = memories.save(TEA, access.request(TEA.action()))
    action = Action(Operation.MEMORY_DELETE, memory_id)
    permit, reading = access.request(action), access.request(Action(Operation.MEMORY_READ))
    now = access_module.time.monotonic()
    monkeypatch.setattr(access_module.time, "monotonic", lambda: now + 61)
    with pytest.raises(AccessDenied):
        memories.delete(memory_id, permit)
    assert _saved(store) == 1
    assert len(memories.read(reading)) == 1  # reading lasts as long as the session


def test_deleted_text_is_not_left_in_a_helper_file_while_open(world, tmp_path):
    _, access, _, _, memories = world
    memory_id = memories.save(TEA, access.request(TEA.action()))
    memories.delete(memory_id, access.request(Action(Operation.MEMORY_DELETE, memory_id)))
    journal = tmp_path / "protected" / "personal.db-journal"
    assert not journal.exists() or journal.stat().st_size == 0


def test_a_store_in_the_other_journal_mode_is_put_right(tmp_path):
    new_store(tmp_path).close()
    path = tmp_path / "protected" / "personal.db"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.close()
    store = reopen(tmp_path)
    assert store.read("PRAGMA journal_mode")[0][0] == "truncate"
    store.close()


def test_a_correction_cannot_make_a_private_memory_ordinary(world):
    _, access, _, _, memories = world
    private = MemoryDraft("note", "A made-up secret wish", "M3")
    memory_id = memories.save(private, access.request(private.action()))
    for level, works in (("M1", False), ("M2", False), ("M3", True)):
        fixed = MemoryDraft("note", "A made-up corrected wish", level, replaces=memory_id)
        permit = access.request(fixed.action())
        if works:
            assert memories.save(fixed, permit) == memory_id
        else:
            with pytest.raises(StoreError, match="lower-level"):
                memories.save(fixed, permit)
    assert memories.read(access.request(Action(Operation.MEMORY_READ))) == []


def test_ctrl_c_right_after_the_save_is_logged_as_unknown(world, monkeypatch):
    _, access, audit, store, memories = world
    commit = access.commit

    def interrupted(permit, action, step):
        commit(permit, action, step)
        raise KeyboardInterrupt

    permit = access.request(TEA.action())
    monkeypatch.setattr(access, "commit", interrupted)
    with pytest.raises(KeyboardInterrupt):
        memories.save(TEA, permit)
    assert _saved(store) == 1
    assert audit.records[-1]["result"] == "unknown"


def test_a_refused_save_is_still_logged_as_failed(world, monkeypatch):
    guard, access, audit, store, memories = world
    permit = access.request(TEA.action())
    commit = access.commit

    def log_out_first(*args):
        guard.revoke("logout")
        return commit(*args)

    monkeypatch.setattr(access, "commit", log_out_first)
    with pytest.raises(AccessDenied):
        memories.save(TEA, permit)
    assert _saved(store) == 0
    assert audit.records[-1]["result"] == "failed"


def test_nothing_is_returned_after_a_logout_during_the_last_record(world, monkeypatch):
    guard, access, audit, _, memories = world
    memories.save(TEA, access.request(TEA.action()))
    record = audit.record

    def record_then_log_out(event, **facts):
        number = record(event, **facts)
        if event == "outcome":
            guard.revoke("logout")
        return number

    permit = access.request(Action(Operation.MEMORY_READ))
    monkeypatch.setattr(audit, "record", record_then_log_out)
    with pytest.raises(AccessDenied):
        memories.read(permit)


def test_a_file_that_others_can_use_is_refused(tmp_path):
    new_store(tmp_path).close()
    with pytest.raises(StoreError, match="unsafe-file"):
        ProtectedStore.open(
            tmp_path / "protected", "store-1", lambda _: None, lambda _: "open to everyone"
        )


@pytest.mark.parametrize("end", ["-journal", "-wal", "-shm"])
def test_a_helper_file_with_a_second_name_is_refused_and_untouched(tmp_path, end):
    new_store(tmp_path).close()
    other = tmp_path / "other.txt"
    other.write_bytes(b"someone's file")
    helper = tmp_path / "protected" / f"personal.db{end}"
    helper.unlink(missing_ok=True)
    os.link(other, helper)
    with pytest.raises(StoreError, match="wrong-file"):
        reopen(tmp_path)
    assert other.read_bytes() == b"someone's file"


def test_an_old_database_program_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module.sqlite3, "sqlite_version_info", (3, 40, 1))
    with pytest.raises(StoreError, match="old-sqlite"):
        new_store(tmp_path)
    assert list((tmp_path / "protected").iterdir()) == []


def test_a_failed_connection_does_not_block_the_next_setup(tmp_path, monkeypatch):
    def fail(path):
        raise sqlite3.OperationalError("made-up failure")

    with monkeypatch.context() as patch:
        patch.setattr(ProtectedStore, "_connect", staticmethod(fail))
        with pytest.raises(StoreError, match="failed"):
            new_store(tmp_path)
    new_store(tmp_path).close()


@pytest.mark.parametrize("sign", ["\x1b", "\u202e", "\u200b", "\x00", "\u2028", "\ud800"])
def test_hidden_characters_are_refused_in_a_memory(sign):
    for category, content in ((f"note{sign}", "text"), ("note", f"a{sign}b")):
        with pytest.raises(ValueError, match="hidden"):
            MemoryDraft(category, content)
    assert MemoryDraft("note", "one\ntwo\tthree می\u200cخواهم").content


@pytest.mark.parametrize(
    "text",
    [
        "self harm", "self-harm", "self_harm", "suicidal thoughts", "depression",
        "I have cancer", "I am HIV positive", "addicted to pills", "my therapist said",
        "pregnant", "my bank PIN is 0000", "bank password is made-up",
        "\uff4d\uff45\uff44\uff49\uff43\uff41\uff4c", "med\u200bical", "मुझे मधुमेह है",
    ],
)
def test_sensitive_text_gets_the_sensitive_level(text):
    assert get_category_for_key(text).level == "M2"


@pytest.mark.parametrize("text", ["air conditioner", "likes tea", "pink shirts", "café noir"])
def test_ordinary_text_stays_ordinary(text):
    assert get_category_for_key(text).level == "M0"
    assert get_category_for_key(text, context="session").level == "M1"


def test_an_unknown_context_is_an_error_not_the_weakest_level():
    with pytest.raises(ValueError, match="context"):
        get_category_for_key("tea", context="made-up")


def test_a_revocation_runs_every_step_even_if_one_fails():
    guard, ran = StateGuard(), []
    guard.on_revoke(lambda: 1 / 0)
    stop = guard.on_revoke(lambda: ran.append("closed"))
    guard.revoke("logout")
    stop()
    stop()
    guard.revoke("logout")
    assert ran == ["closed"]
    guard.on_revoke(lambda: ran.append("end"))
    guard.shutdown()
    assert ran == ["closed", "end"]
