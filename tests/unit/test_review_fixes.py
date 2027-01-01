"""One test for each finding of the first review of the joined M1 to M5 code."""

import io
import json
import os
import sqlite3
import threading
from pathlib import Path

import httpx
import pytest

from aladdin import __main__ as cli
from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.knowledge.search_screen import SearchScreen
from aladdin.memory.access import LockedAccess
from aladdin.memory.storage import Storage, StorageError
from aladdin.models import Message, ModelResponse, Session, ToolCall
from aladdin.orchestration import TaskError
from aladdin.providers import MockProvider, ProviderStatus
from aladdin.runtime import (
    AuditError,
    AuditWriter,
    ConsentRequired,
    ConsentStore,
    OutboundGate,
    RequestCancelled,
    Service,
)
from aladdin.runtime.audit import Fixed, redact
from aladdin.session import SessionManager
from aladdin.tools import ToolExecutor, create_default_registry
from aladdin.tools.permissions import EffectivePermission, PermissionResult

ONLINE = Service.of("local", "https://models.example.test")
GOOD = {"record": "1", "time": "2026-12-30T10:00:00+00:00", "event": "about_to"}


def _core(tmp_path, folder=lambda path: None, reply="NONE"):
    provider = MockProvider({"name": "mock"})
    provider.set_default_response(ModelResponse(text=reply))
    store = ConsentStore(tmp_path / "services.json", folder)
    core = AladdinCore(
        config=Config(), provider=provider, audit=AuditWriter(tmp_path / "audit.jsonl"),
        gate=OutboundGate(store, httpx.MockTransport(lambda request: httpx.Response(200))),
    )
    core.initialize()
    return core, store


def _run_cli(monkeypatch, capsys, core, typed):
    monkeypatch.setattr(cli, "create_core", lambda **options: core)
    monkeypatch.setattr("sys.stdin", io.StringIO(typed + "\n/exit\n"))
    assert cli.run_cli() == 0
    return capsys.readouterr().out


# --- 1 and 12: the log -------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [{"record": "1", "event": "x"}, {"record": "1", "time": GOOD["time"]},
     {**GOOD, "time": "2026-12-30T10:00:00"}, {**GOOD, "time": 5}, {**GOOD, "record": []}, []],
)
def test_a_line_with_bad_fields_is_damage_and_does_not_stop_aladdin(
    tmp_path, monkeypatch, capsys, line
):
    path = tmp_path / "audit.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    log = AuditWriter(path)
    for use in (log.read, log.prune, log.unfinished, lambda: log.record("x")):
        with pytest.raises(AuditError):
            use()
    core, _ = _core(tmp_path)
    assert "damaged" in _run_cli(monkeypatch, capsys, core, "/status")


def test_a_fact_cannot_replace_the_record_number_or_time(tmp_path):
    log = AuditWriter(tmp_path / "audit.jsonl")
    number = log.record("x", record="fake", time="fake", tool="t")
    [entry] = log.read()
    assert entry["record"] == number and entry["time"] != "fake" and entry["tool"] == "t"


@pytest.mark.parametrize(
    "text",
    # check: ignore privacy-query-data a made-up secret, to test that it is hidden
    ["https://example.test/?token=abc123", "password is abc123", "Authorization: Bearer abc123",
     "my API key: abc123", "https://example.test/?code=abc123"],
)
def test_text_that_mentions_a_secret_is_hidden(tmp_path, text):
    log = AuditWriter(tmp_path / "audit.jsonl")
    log.record("x", arguments={"value": text, "items": [text], "path": "src/code.py"})
    assert "abc123" not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert log.read()[0]["arguments"]["path"] == "src/code.py"


def test_a_half_written_record_is_taken_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("aladdin.runtime.audit.time.sleep", lambda s: None)
    path = tmp_path / "audit.jsonl"
    log = AuditWriter(path)
    log.record("first")
    before = path.read_bytes()
    real_open = Path.open

    class Full:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *error):
            self.handle.close()

        def seek(self, *place):
            return self.handle.seek(*place)

        def truncate(self, size):
            return self.handle.truncate(size)

        def write(self, line):
            return self.handle.write(line[:20])

    def full_disk(self, mode="r", *args, **options):
        handle = real_open(self, mode, *args, **options)
        return Full(handle) if mode == "ab" else handle

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", full_disk)
        with pytest.raises(AuditError):
            log.record("second")
    assert path.read_bytes() == before
    assert "could not be saved" in capsys.readouterr().err
    log.record("third")  # there is space again
    assert [entry["event"] for entry in log.read()] == ["first", "third"]


def test_the_log_is_read_again_only_when_someone_else_changed_it(tmp_path, monkeypatch):
    path = tmp_path / "audit.jsonl"
    log, reads = AuditWriter(path), []
    read = log.read
    monkeypatch.setattr(log, "read", lambda: reads.append(1) or read())
    for _ in range(5):
        log.record("x")
    assert reads == []
    with path.open("a", encoding="utf-8") as handle:
        handle.write("damage")
    with pytest.raises(AuditError):
        log.record("x")
    assert reads == [1]


def test_the_ticket_of_a_finished_request_does_not_work_again():
    from aladdin.runtime import StateGuard

    guard = StateGuard()
    with guard.request() as old:
        guard.check(old)
    for use in (guard.check, lambda ticket: guard.commit(ticket, lambda: None)):
        with pytest.raises(RequestCancelled):
            use(old)
    with guard.request() as new:
        guard.check(new)
        with pytest.raises(RequestCancelled):
            guard.check(old)


# --- 2, 3 and 11: online services --------------------------------------------


@pytest.mark.parametrize(
    ("url", "model"),
    [("http://localhost:11434", "synthetic"), ("http://127.0.0.1:11434", "big:120b-cloud ")],
)
def test_the_name_localhost_and_padded_cloud_names_need_consent(url, model):
    gate = OutboundGate(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    with pytest.raises(ConsentRequired):
        gate.send("local", model, "POST", url)
    for literal in ("http://127.0.0.1:11434", "http://[::1]:11434"):
        assert gate.needs_consent("local", literal, "synthetic") is None


def test_turnoff_is_saved_even_while_the_folder_check_fails(tmp_path, monkeypatch, capsys):
    ConsentStore(tmp_path / "services.json", lambda path: None).allow(ONLINE)
    core, store = _core(tmp_path, folder=lambda path: "it is shared")
    out = _run_cli(monkeypatch, capsys, core, "/services\n/turnoff\n/services")
    assert "saved, but not used now" in out and "it is shared" in out
    assert "All online services are turned off." in out
    assert out.rstrip().count("No online service is allowed.") == 1
    assert ConsentStore(tmp_path / "services.json", lambda path: None).allowed() == {}


def test_turnoff_repairs_a_list_that_cannot_be_read(tmp_path, monkeypatch, capsys):
    (tmp_path / "services.json").write_text("damaged", encoding="utf-8")
    core, store = _core(tmp_path)
    with pytest.raises(OSError):
        store.turn_off(ONLINE)
    out = _run_cli(monkeypatch, capsys, core, "/services\n/turnoff\n/services")
    assert "is damaged" in out and "All online services are turned off." in out
    assert store.saved() == {}


def test_a_turnoff_that_cannot_be_saved_says_so_and_still_applies(tmp_path, monkeypatch, capsys):
    core, store = _core(tmp_path)
    store.allow(ONLINE)
    other = Service.of("local", "https://other.example.test")

    def fail(entries):
        raise OSError("synthetic")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_save", fail)
        out = _run_cli(monkeypatch, capsys, core, "/turnoff")
    assert "could not be saved" in out and "are turned off" not in out
    assert not store.is_allowed(ONLINE)
    store.allow(other)  # a later yes to one service must not bring the first one back
    assert set(store.allowed()) == {other}


# --- 4: tasks ----------------------------------------------------------------


def test_a_new_conversation_forgets_the_last_task(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)
    core.run_task("synthetic")
    core.end_session(core.get_current_session().session.id)
    with pytest.raises(TaskError):
        core.resume_task()
    core, _ = _core(tmp_path, reply="synthetic answer")
    out = _run_cli(monkeypatch, capsys, core, "/task synthetic\n/new\n/resume")
    assert "There is no task to continue" in out.split("Started a new conversation.")[1]


# --- 5 and 6: actions --------------------------------------------------------


class _Asks:
    """Stands in for the evaluator, because no real tool can reach the question today."""

    def evaluate(self, tool, arguments, config):
        return PermissionResult(EffectivePermission.CONFIRM, "synthetic")


@pytest.mark.parametrize("cancelled_at", [1, 2])
def test_a_cancelled_action_does_not_run_after_a_yes(tmp_path, cancelled_at):
    registry = create_default_registry()
    log = AuditWriter(tmp_path / "audit.jsonl")
    executor = ToolExecutor(
        confirm_callback=lambda *a: True, config=Config(), tool_registry=registry, audit=log
    )
    executor._permission_evaluator = _Asks()
    tool = registry.get("get_system_info")
    ran, checks = [], []
    tool._execute_via_executor = lambda *a: ran.append(1)

    def check():
        checks.append(1)
        if len(checks) == cancelled_at:
            raise RequestCancelled("synthetic")

    with pytest.raises(RequestCancelled):
        executor.execute(tool, {}, Session.create(), check=check)
    assert ran == []
    assert log.unfinished() == []


def test_core_passes_the_cancel_check_to_the_tool_executor(tmp_path, monkeypatch):
    core, _ = _core(tmp_path)
    core.provider.add_response(
        ModelResponse(text="", tool_calls=[ToolCall(name="get_system_info", arguments={})])
    )

    def execute(tool, arguments, session, check):
        check()
        core.cancel()
        check()

    monkeypatch.setattr(core.tool_executor, "execute", execute)
    with pytest.raises(RequestCancelled):
        core.process_message("synthetic")


def test_actions_without_a_known_result_are_counted_at_startup(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)
    core.audit.record("about_to", tool="synthetic_private_name")
    out = _run_cli(monkeypatch, capsys, core, "/status")
    assert "Actions with no known result: 1." in out and "synthetic_private_name" not in out


def test_a_tool_never_starts_without_its_record(tmp_path):
    registry = create_default_registry()

    class Broken:
        def record(self, event, **facts):
            raise AuditError("synthetic")

    executor = ToolExecutor(
        config=Config(), tool_registry=registry, audit=Broken(),
        enabled=frozenset({"get_system_info"}),
    )
    tool = registry.get("get_system_info")
    ran = []
    tool._execute_via_executor = lambda *a: ran.append(1)
    assert not executor.execute(tool, {}, Session.create()).success
    assert ran == []


# --- gaps in the older tests -------------------------------------------------


@pytest.mark.parametrize("late", [1, 2])
def test_a_reply_that_arrives_after_a_cancel_is_dropped(tmp_path, monkeypatch, late):
    core, _ = _core(tmp_path)
    call = ToolCall(name="get_system_info", arguments={})
    replies = [ModelResponse(text="", tool_calls=[call]), ModelResponse(text="late")]
    calls = []

    def generate(prompt, params):
        calls.append(1)
        if len(calls) == late:
            core.cancel()
        return replies[len(calls) - 1]

    monkeypatch.setattr(core.provider, "generate", generate)
    with pytest.raises(RequestCancelled):
        core.process_message("synthetic")
    assert len(calls) == late
    assert core.get_current_session().messages == []


def test_proxy_settings_are_ignored(monkeypatch):
    """A proxy would receive the chat without having been allowed."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://proxy.example.test:9")
    assert httpx.Client()._mounts  # shows that the setting would otherwise be used
    assert not OutboundGate()._client._mounts


# --- 8: the older database ---------------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="Windows paths")
@pytest.mark.parametrize("exists", [True, False])
def test_the_older_database_stays_closed_however_its_path_is_written(exists):
    older = Path.home() / ".aladdin" / "aladdin.db"  # a made-up home, set by conftest
    older.parent.mkdir(parents=True, exist_ok=True)
    if exists:
        sqlite3.connect(older).close()
        older.touch()
    try:
        for text in (str(older), "\\\\?\\" + str(older), "\\\\.\\" + str(older),
                     str(older).upper()):
            with pytest.raises(StorageError):
                Storage(text)
    finally:
        older.unlink(missing_ok=True)


# --- 9 and 10: the window ----------------------------------------------------


def test_model_text_cannot_control_the_window(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)
    reply = ModelResponse(text="a\x1b[2Jb\u202ec\nd")
    monkeypatch.setattr(core.provider, "generate", lambda prompt, params: reply)
    out = _run_cli(monkeypatch, capsys, core, "hello")
    assert "a[2Jbc\nd" in out and "\x1b" not in out and "\u202e" not in out


def test_ctrl_c_after_a_search_goes_back_to_the_chat():
    class Keys:
        discarded = 0

        def read(self, seconds):
            raise KeyboardInterrupt

        def discard(self):
            self.discarded += 1

    keys = Keys()
    SearchScreen(None, LockedAccess(), None, keys).return_to_chat(lambda text: None)
    assert keys.discarded == 2


class _Typed:
    """A keyboard. ``None`` stands for a pause, and what is left over is "typed ahead"."""

    def __init__(self, *keys):
        self.keys = list(keys)

    def read(self, seconds):
        return self.keys.pop(0) if self.keys else None

    def discard(self):
        pass


@pytest.mark.parametrize(
    "question",
    [
        [*"find my zebrafish diagnosis\r"],
        [*"first line\rsecond line\r"],  # pasted
        [*"first line\r", None, *"second line\r"],  # typed one after the other
        [*"first line\r\rthird line\r"],  # pasted with an empty line
        ["", "", *"after shift\r"],
    ],
)
def test_a_question_typed_after_a_refused_search_never_reaches_the_chat(question):
    keys, shown = _Typed(*question, None, "\r", None), []
    SearchScreen(None, LockedAccess(), None, keys).return_to_chat(shown.append)
    assert keys.keys == []  # nothing is left for the chat to read
    assert "thrown away" in shown[-1]


def test_enter_alone_goes_back_to_the_chat():
    keys, shown = _Typed(None, "", "\r", "\r", None, *"hello"), []
    SearchScreen(None, LockedAccess(), None, keys).return_to_chat(shown.append)
    assert keys.keys == [*"hello"]
    assert len(shown) == 1


def test_input_from_a_file_ends_after_a_search(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)
    out = _run_cli(monkeypatch, capsys, core, "/search secret\nfind my diagnosis")
    assert "Aladdin closes now" in out
    assert core.provider.get_call_count() == 0


def test_an_unexpected_error_still_shuts_aladdin_down(tmp_path, monkeypatch):
    core, _ = _core(tmp_path)
    monkeypatch.setattr(cli, "create_core", lambda **options: core)
    monkeypatch.setattr("sys.stdin", io.StringIO("/search\n"))
    monkeypatch.setattr(core, "search_documents", lambda: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        cli.run_cli()
    with pytest.raises(RuntimeError):
        core.create_session()


# --- second round: secrets, consent, conversations and the command line -------


@pytest.mark.parametrize(
    "name", ["passwd", "db_pwd", "PIN", "X-API-Key", "private key", "passphrase", "Set-Cookie",
             "credentials", "code"],
)
def test_more_secret_names_are_hidden(name):
    for value in ({name: "s3cret"}, {"name": name, "value": "s3cret"}):
        assert "s3cret" not in str(redact(value))


def test_harmless_names_stay_readable():
    value = {"country_code": "IN", "opinion": "good", "file": "decode.py"}
    assert redact(value) == value


def test_a_consent_file_that_cannot_be_checked_counts_as_a_problem(tmp_path, monkeypatch):
    core, store = _core(tmp_path)

    def broken(path):
        raise OSError("synthetic")

    monkeypatch.setattr(store, "_folder_problem", broken)
    assert "could not be checked" in store.problem()
    assert not store.is_allowed(ONLINE)


def test_the_gate_accepts_only_a_body_and_a_time_limit(tmp_path):
    core, _ = _core(tmp_path)
    for option in ({"follow_redirects": True}, {"headers": {"X": "1"}}, {"auth": ("a", "b")}):
        with pytest.raises(TypeError):
            core.gate.send("local", "m", "POST", "http://127.0.0.1:1", **option)


def test_a_new_provider_never_sees_an_old_conversation(tmp_path):
    core, _ = _core(tmp_path)
    old = core.get_current_session().session.id
    core.process_message("private words")
    core._session_manager._current_session_id = None  # no conversation is open
    core.set_provider(MockProvider({"name": "mock"}))
    assert core._session_manager.get_session(old) is None


def test_no_request_can_start_between_a_cancel_and_the_change(tmp_path):
    core, _ = _core(tmp_path)
    seen = []

    def change():
        # The guard is still held here, so a new request on another thread has to wait.
        waiting = threading.Thread(target=lambda: seen.append(core.process_message("hi").text))
        waiting.start()
        waiting.join(0.2)
        assert waiting.is_alive()
        seen.append("changed")
        threads.append(waiting)

    threads = []
    core._guard.revoke("test", then=change)
    threads[0].join(5)
    assert seen == ["changed", "NONE"]


def test_a_refused_task_leaves_nothing_to_resume(tmp_path):
    core, _ = _core(tmp_path, reply="ACCEPT")
    core.run_task("Name a fruit")
    assert core.has_task
    with pytest.raises(ValueError):
        core.run_task("   ")
    assert not core.has_task
    with pytest.raises(TaskError):
        core.resume_task()


def test_half_a_character_typed_by_the_owner_is_replaced(tmp_path):
    core, _ = _core(tmp_path)
    core.process_message("hi \ud83d")
    assert core.get_current_session().messages[0].content == "hi \ufffd"


def test_aladdin_starts_with_a_warning_when_its_model_is_missing(tmp_path, monkeypatch, capsys):
    provider = MockProvider({"name": "local"})
    monkeypatch.setattr(provider, "health_check", lambda: ProviderStatus.UNAVAILABLE)
    monkeypatch.setattr(cli, "MockProvider", type("Other", (), {}))
    core = AladdinCore(config=Config(), provider=provider,
                       audit=AuditWriter(tmp_path / "audit.jsonl"))
    with pytest.raises(RuntimeError):
        core.initialize()
    core.initialize(require_model=False)
    out = _run_cli(monkeypatch, capsys, core, "/session")
    assert "is unavailable" in out and "Session ID" in out


def test_ctrl_c_during_a_command_does_not_end_aladdin(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)

    def interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr(core, "get_provider_status", interrupted)
    out = _run_cli(monkeypatch, capsys, core, "/status\n/session")
    assert "Cancelled." in out and "Session ID" in out


def test_ctrl_c_during_a_search_closes_the_chat(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)

    def interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr(core, "search_documents", interrupted)
    out = _run_cli(monkeypatch, capsys, core, "/search\nmy private question")
    assert "Aladdin closes now" in out
    assert core.provider.get_call_count() == 0


@pytest.mark.parametrize("count", [3, 4, 5, 6, 9])
def test_history_begins_with_the_owners_words_and_keeps_whole_turns(count):
    manager = SessionManager()
    session = manager.create_session()
    state = manager.get_session(session.id)
    for number in range(count):
        call = ToolCall("get_system_info", {}, call_id=str(number))
        state.messages += [Message.user(f"q{number}"), Message.assistant("", [call]),
                           Message.tool(str(number), "r"), Message.assistant("a")]
    history = manager.get_history_for_prompt(session.id, max_turns=4)
    assert history[0].role == "user" and history[-4].content == f"q{count - 1}"
    assert 3 * 4 <= len(history) <= 4 * 4


def test_the_status_counts_the_owners_messages_and_reads_well(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)
    out = _run_cli(monkeypatch, capsys, core, "one\ntwo\n/status")
    assert "(2 turns)" in out and "Provider status: healthy" in out


# --- third round: what the separate reviewer found ---------------------------


def test_the_person_is_told_when_an_earlier_message_was_left_out(tmp_path, monkeypatch, capsys):
    core, _ = _core(tmp_path)
    long = "word " * 1800
    out = _run_cli(monkeypatch, capsys, core, f"{long}\nshort\n{long}")
    assert out.count("Too long to read again") == 1
    assert "1 earlier message(s) of yours" in out


def test_the_log_keeps_the_reason_and_the_address_readable(tmp_path):
    core, _ = _core(tmp_path)
    tool = core._tool_registry.get("get_preference")
    core.tool_executor.execute(tool, {"key": "x"}, Session.create())
    # check: ignore privacy-query-data a made-up address, to test that only its host is kept
    core.allow_service(Service.of("local", "https://token.example.test/v1?token=abc"))
    refused, allowed = core.audit.read()[-2:]
    assert "until owner authorization is approved" in refused["reason"]
    assert allowed["address"] == "https://token.example.test"


def test_only_aladdins_own_text_is_exempt_from_hiding():
    assert redact(Fixed("needs authorization")) == "needs authorization"
    assert redact("needs authorization") == "[19 characters]"
    assert redact(Fixed("x" * 201)) == "[201 characters]"
    assert redact({"token": Fixed("abc")}) == {"token": "[redacted]"}
    assert redact({"name": "pin", "value": Fixed("1234")})["value"] == "[redacted]"
