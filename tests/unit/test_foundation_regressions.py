"""Regression coverage for defects reproduced in the memory and permission foundation."""

from __future__ import annotations

import importlib
import logging
import sqlite3
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from pydantic import ValidationError

import aladdin.memory.storage as storage_module
from aladdin.config import MemoryConfig
from aladdin.core import AladdinCore
from aladdin.knowledge import KnowledgeAccessDenied
from aladdin.knowledge.repository import KnowledgeRepository
from aladdin.memory.manager import MemoryManager
from aladdin.memory.storage import Storage, StorageError, _SQLiteBackend
from aladdin.models import Message, ModelResponse, ToolCall
from aladdin.providers import MockProvider
from aladdin.session import SessionManager


def _core(provider: MockProvider | None = None) -> AladdinCore:
    if provider is None:
        provider = MockProvider({"name": "mock", "model": "test"})
        provider.set_default_response(ModelResponse(text="reply", model="mock", provider="mock"))
    return AladdinCore(provider=provider, memory_manager=object())  # type: ignore[arg-type]


def test_knowledge_repository_cannot_be_obtained_without_owner_identity(tmp_path):
    backend = _SQLiteBackend(tmp_path / "synthetic.db")
    storage = Storage(tmp_path / "synthetic.db")
    storage.initialize()

    with pytest.raises(KnowledgeAccessDenied, match="KD-001"):
        KnowledgeRepository(backend)
    assert not hasattr(storage_module, "_get_knowledge_repository")
    assert not hasattr(storage_module, "_knowledge_repositories")

    storage.close()
    with sqlite3.connect(tmp_path / "synthetic.db") as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
    assert not any(name.startswith("knowledge") for name in tables)


def test_failed_insert_does_not_leave_the_database_locked(tmp_path):
    storage = Storage(tmp_path / "synthetic.db")
    storage.initialize()

    assert not storage.append_audit(None, "event", "INFO", "message")  # type: ignore[arg-type]

    other = sqlite3.connect(tmp_path / "synthetic.db", timeout=0.2)
    other.execute("INSERT INTO preferences (key, value) VALUES ('synthetic', 'x')")
    other.commit()
    other.close()
    assert storage.append_audit("test", "event", "INFO", "message")
    storage.close()


def test_backup_refuses_an_existing_target_and_preserves_it(tmp_path):
    existing = tmp_path / "existing.db"
    with sqlite3.connect(existing) as conn:
        conn.execute("CREATE TABLE keep_me (value TEXT)")
    backend = _SQLiteBackend(tmp_path / "source.db")
    backend.initialize()

    with pytest.raises(StorageError, match="already exists"):
        backend.backup(existing)

    with sqlite3.connect(existing) as conn:
        assert conn.execute("SELECT name FROM sqlite_master").fetchall() == [("keep_me",)]
    backend.close()


@pytest.mark.parametrize("source_exists", [True, False])
def test_backup_onto_its_own_source_is_refused(tmp_path, source_exists):
    (tmp_path / "folder").mkdir()
    source = tmp_path / "source.db"
    backend = _SQLiteBackend(source)
    if source_exists:
        backend.initialize()
        backend._execute_insert("INSERT INTO preferences (key, value) VALUES ('synthetic', 'x')")

    for target in (source, tmp_path / "folder" / ".." / "source.db"):
        with pytest.raises(StorageError, match="own source"):
            backend.backup(target)

    assert source.exists() is source_exists
    if source_exists:
        assert backend._execute_one("SELECT value FROM preferences")[0] == "x"
    backend.close()


def test_backup_of_a_missing_source_is_refused_and_creates_nothing(tmp_path):
    backend = _SQLiteBackend(tmp_path / "mistyped.db")

    with pytest.raises(StorageError, match="does not exist"):
        backend.backup(tmp_path / "backup.db")

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_backup_onto_a_working_file_of_its_source_is_refused(tmp_path, suffix):
    backend = _SQLiteBackend(tmp_path / "source.db")
    backend.initialize()
    backend.close()

    with pytest.raises(StorageError, match="own source"):
        backend.backup(tmp_path / f"source.db{suffix}")


def test_failed_backup_leaves_no_partial_file(tmp_path):
    source = tmp_path / "corrupt.db"
    source.write_bytes(b"not a database" * 100)
    backend = _SQLiteBackend(source)

    with pytest.raises((StorageError, sqlite3.DatabaseError)):
        backend.backup(tmp_path / "backup.db")

    assert not (tmp_path / "backup.db").exists()


def test_backup_that_cannot_open_its_source_leaves_no_file(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    backend = _SQLiteBackend(blocker / "source.db")

    with pytest.raises(StorageError, match="Backup failed"):
        backend.backup(tmp_path / "backup.db")

    assert not (tmp_path / "backup.db").exists()


@pytest.mark.parametrize("turns", [0, -1])
def test_non_positive_history_limit_never_returns_history(turns):
    manager = SessionManager()
    session = manager.create_session()
    for index in range(6):
        manager.add_message(session.id, Message.user(str(index)))

    assert manager.get_history_for_prompt(session.id, max_turns=turns) == []
    assert manager.get_messages(session.id, limit=turns) == []
    with pytest.raises(ValidationError):
        MemoryConfig(max_history_turns=turns)


@pytest.mark.parametrize("action", ["shutdown", "end_session", "clear_all"])
def test_ended_context_is_erased_even_for_code_holding_the_session_state(action):
    core = _core()
    core.initialize()
    core.process_message("synthetic private words")
    state = core.get_current_session()
    assert state is not None and state.messages

    if action == "shutdown":
        core.shutdown()
    elif action == "end_session":
        assert core.end_session(state.session.id)
    else:
        core.session_manager.clear_all()

    assert state.messages == []


def test_core_does_not_accept_new_context_after_shutdown():
    core = _core()
    core.shutdown()

    with pytest.raises(RuntimeError, match="shut down"):
        core.initialize()
    with pytest.raises(RuntimeError, match="shut down"):
        core.create_session()
    assert not core.is_initialized
    assert core.list_sessions() == []


def test_shutdown_during_a_provider_call_stops_the_turn():
    class ShutdownProvider(MockProvider):
        calls = 0

        def generate(self, prompt, params):
            self.calls += 1
            core.shutdown()
            return ModelResponse(
                text="late",
                tool_calls=[ToolCall(name="get_system_info", arguments={})],
                model="mock",
                provider="mock",
            )

    provider = ShutdownProvider({"name": "mock", "model": "test"})
    core = _core(provider)
    core.initialize()

    with pytest.raises(RuntimeError, match="shut down"):
        core.process_message("synthetic")

    assert provider.calls == 1
    assert core.list_sessions() == []


def test_shutdown_during_a_tool_call_stops_the_turn():
    provider = MockProvider({"name": "mock", "model": "test"})
    calls = [ToolCall(name="get_system_info", arguments={}) for _ in range(2)]
    provider.set_default_response(
        ModelResponse(text="", tool_calls=calls, model="mock", provider="mock")
    )
    core = _core(provider)
    core.initialize()
    executed, prompts = [], []
    generate = provider.generate
    provider.generate = lambda *args: prompts.append(1) or generate(*args)  # type: ignore[method-assign]

    def execute(tool, arguments, session, check):
        executed.append(tool)
        core.shutdown()
        return SimpleNamespace(success=False, result=None, error="denied")

    core._tool_executor = SimpleNamespace(execute=execute)  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="shut down"):
        core.process_message("synthetic")

    assert len(executed) == 1
    assert len(prompts) == 1


def test_conversation_text_never_reaches_disk_or_logs(tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)
    storage = Storage(tmp_path / "synthetic.db")
    storage.initialize()
    provider = MockProvider({"name": "mock", "model": "test"})
    provider.add_response(
        ModelResponse(
            text="synthetic-interim",
            tool_calls=[
                ToolCall(name="set_preference", arguments={"key": "k", "value": "synthetic-args"}),
                ToolCall(name="synthetic-tool", arguments={}),
            ],
            model="mock",
            provider="mock",
        )
    )
    provider.set_default_response(
        ModelResponse(text="synthetic-reply", model="mock", provider="mock")
    )
    core = AladdinCore(provider=provider, memory_manager=MemoryManager(storage))

    with caplog.at_level(logging.DEBUG):
        core.initialize()
        assert core.process_message("synthetic-question").text == "synthetic-reply"
        during = b"".join(path.read_bytes() for path in tmp_path.rglob("*") if path.is_file())
        core.shutdown()
        storage.close()

    after = b"".join(path.read_bytes() for path in tmp_path.rglob("*") if path.is_file())
    assert b"conversation_turns" in after  # the empty legacy table is on disk and was scanned
    assert b"synthetic-" not in during + after
    assert "synthetic-" not in caplog.text
    with sqlite3.connect(tmp_path / "synthetic.db") as conn:
        for table in ("sessions", "conversation_turns", "audit_log"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)


@pytest.fixture
def voice(monkeypatch):
    tts = ModuleType("pyttsx3")
    tts.Engine = object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyttsx3", tts)
    monkeypatch.setitem(sys.modules, "speech_recognition", None)  # importing it fails
    sys.modules.pop("aladdin.voice", None)
    yield importlib.import_module("aladdin.voice")
    sys.modules.pop("aladdin.voice", None)


def test_voice_has_no_speech_recognition_of_its_own(voice):
    """Google recognition is gone, so without a local listener nothing can listen."""
    used = []
    core = SimpleNamespace(process_message=lambda text: used.append("core"))
    system = voice.VoiceSystem(voice.VoiceConfig(enabled=True), core=core)

    system._enabled = True
    refused = system.push_to_talk()

    assert refused.status is voice.VoiceStatus.ERROR
    assert refused.text is None
    assert "not available" in refused.error
    assert used == []
    source = Path(voice.__file__).read_text(encoding="utf-8").lower()
    assert "google" not in source
    assert "speech_recognition" not in source


def test_frontend_refuses_browser_speech_recognition_before_using_it():
    # Chrome's speech recognition sends the recording to Google.
    source = Path(__file__).parents[2] / "src/aladdin/frontend/app.js"
    lines = [line.strip() for line in source.read_text(encoding="utf-8").splitlines()]
    code = [line for line in lines if line and not line.startswith("//")]
    start = code.index("async function recognizeSpeechBrowser() {")
    end = code.index("return new Promise((resolve) => {", start)
    users = [index for index, line in enumerate(code) if "SpeechRecognition" in line]

    assert code[start - 1] == "const BROWSER_SPEECH_AUTHORIZED = false;"
    assert code[start + 1] == "if (!BROWSER_SPEECH_AUTHORIZED) return null;"
    assert users == [end + 1, end + 5]  # the availability check and the one constructor


def test_voice_audit_and_logs_never_contain_conversation_text(voice, caplog):
    spoken, reply = "synthetic spoken words", "synthetic assistant answer"
    core = SimpleNamespace(
        process_message=lambda text: ModelResponse(text=reply, model="mock", provider="mock"),
        get_current_session=lambda: None,
    )
    listener = SimpleNamespace(
        name="fake",
        listen=lambda *args: voice.VoiceResult(status=voice.VoiceStatus.OK, text=spoken),
    )
    system = voice.VoiceSystem(voice.VoiceConfig(enabled=True), core=core, listener=listener)
    system._enabled = True
    system._speak = lambda *args, **kwargs: voice.VoiceResult(status=voice.VoiceStatus.OK)

    with caplog.at_level(logging.DEBUG):
        result = system.push_to_talk()

    assert result.text == spoken
    retained = repr(system.get_last_audit()) + caplog.text
    assert system.get_last_audit()[0].success is True
    assert spoken not in retained
    assert reply not in retained
