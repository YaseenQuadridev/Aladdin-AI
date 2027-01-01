"""M1: one request at a time, one network exit, honest audit records."""

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.models import GenerationParams, Message, ModelResponse, Prompt
from aladdin.providers import LocalProvider, MockProvider, ProviderError
from aladdin.runtime import (
    AuditError,
    AuditWriter,
    BusyError,
    ConsentRequired,
    ConsentStore,
    OutboundGate,
    RequestCancelled,
    Service,
    StateGuard,
    file_problem,
    folder_problem,
)

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aladdin"
REPLY = {"choices": [{"message": {"content": "synthetic reply"}}]}
ONLINE = "https://api.example.test"


def _core(provider):
    core = AladdinCore(config=Config(), provider=provider)
    core.initialize()
    return core


def _contents(core):
    return [m.content for m in core.get_current_session().messages]


class _Provider(MockProvider):
    """Runs ``during`` while the model call is in progress."""

    def __init__(self, during=None):
        super().__init__({"name": "mock", "model": "test"})
        self.during = during

    def generate(self, prompt, params):
        if self.during:
            self.during()
        return super().generate(prompt, params)


def test_a_second_request_is_refused_while_one_runs():
    started, release, results = threading.Event(), threading.Event(), []

    def wait():
        started.set()
        release.wait(5)

    core = _core(_Provider(wait))
    worker = threading.Thread(target=lambda: results.append(core.process_message("first")))
    worker.start()
    assert started.wait(5)
    with pytest.raises(BusyError):
        core.process_message("second")
    release.set()
    worker.join(5)
    assert results and "second" not in _contents(core)


def test_a_failed_request_leaves_the_conversation_unchanged():
    provider = _Provider()
    core = _core(provider)
    core.process_message("kept")
    before = _contents(core)

    def fail():
        raise ProviderError("synthetic failure", "mock")

    provider.during = fail
    with pytest.raises(ProviderError):
        core.process_message("dropped")
    assert _contents(core) == before


@pytest.mark.parametrize("action", ["cancel", "end", "switch_provider"])
def test_revoking_during_a_model_call_discards_the_result(action):
    provider = _Provider()
    core = _core(provider)
    state = core.get_current_session()
    actions = {
        "cancel": core.cancel,
        "end": lambda: core.end_session(state.session.id),
        "switch_provider": lambda: core.set_provider(MockProvider({"name": "mock"})),
    }
    provider.during = actions[action]
    with pytest.raises(RequestCancelled):
        core.process_message("synthetic")
    assert state.messages == []


def test_a_new_provider_never_receives_old_text():
    core = _core(_Provider())
    core.process_message("told to the first provider")
    second = MockProvider({"name": "mock"})
    core.set_provider(second)
    core.process_message("hello")
    sent = [m.content for m in second.get_last_prompt().messages]
    assert "told to the first provider" not in sent


def test_the_guard_checks_and_commits_as_one_step():
    guard, done = StateGuard(), []
    with guard.request() as ticket:
        guard.revoke()
        with pytest.raises(RequestCancelled):
            guard.commit(ticket, lambda: done.append(1))
    assert done == []
    assert guard.owner_session is None
    with guard.request() as ticket:
        guard.check(ticket)


# --- the network exit --------------------------------------------------------


def _gate(tmp_path, sent, folder=lambda path: None):
    def handler(request):
        sent.append(str(request.url))
        return httpx.Response(200, json=REPLY)

    store = ConsentStore(tmp_path / "services.json", folder)
    return OutboundGate(store, httpx.MockTransport(handler)), store


def _ask(gate, url, model="synthetic"):
    provider = LocalProvider(
        {"name": "local", "base_url": url, "model": model, "max_retries": 0}, gate=gate
    )
    return provider.generate(Prompt(messages=[Message.user("synthetic")]), GenerationParams())


def test_a_model_on_this_computer_needs_no_consent(tmp_path):
    sent = []
    gate, _ = _gate(tmp_path, sent)
    assert _ask(gate, "http://127.0.0.1:11434").text == "synthetic reply"
    assert len(sent) == 1


@pytest.mark.parametrize(
    ("url", "model"),
    [(ONLINE, "synthetic"), ("http://127.0.0.1:11434", "big-model:120b-cloud"),
     ("http://127.0.0.1.example.test", "synthetic")],
)
def test_nothing_reaches_an_online_service_without_consent(tmp_path, url, model):
    sent = []
    gate, _ = _gate(tmp_path, sent)
    with pytest.raises(ConsentRequired):
        _ask(gate, url, model)
    assert sent == []


def test_consent_is_per_address_and_can_be_turned_off(tmp_path):
    sent = []
    gate, store = _gate(tmp_path, sent)
    store.allow(Service.of("local", ONLINE))
    _ask(gate, ONLINE)
    with pytest.raises(ConsentRequired):
        _ask(gate, "https://other.example.test")
    store.turn_off(Service.of("local", ONLINE))
    with pytest.raises(ConsentRequired):
        _ask(gate, ONLINE)
    assert len(sent) == 1


@pytest.mark.parametrize("content", ["not json", "{}", '[{"name": "local"}]'])
def test_a_damaged_consent_file_counts_as_no_consent(tmp_path, content):
    gate, store = _gate(tmp_path, [])
    (tmp_path / "services.json").write_text(content, encoding="utf-8")
    with pytest.raises(ConsentRequired):
        _ask(gate, ONLINE)


def test_an_unsafe_folder_means_no_consent(tmp_path):
    sent = []
    gate, _ = _gate(tmp_path, sent)
    ConsentStore(tmp_path / "services.json", lambda p: None).allow(Service.of("local", ONLINE))
    gate, store = _gate(tmp_path, sent, folder=lambda path: "shared")
    with pytest.raises(ConsentRequired):
        _ask(gate, ONLINE)
    with pytest.raises(PermissionError):
        store.allow(Service.of("local", ONLINE))


def test_redirects_are_not_followed(tmp_path):
    sent = []

    def handler(request):
        sent.append(str(request.url))
        return httpx.Response(302, headers={"location": ONLINE})

    provider = LocalProvider(
        {"name": "local", "max_retries": 0}, gate=OutboundGate(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError):
        provider.generate(Prompt(messages=[Message.user("synthetic")]), GenerationParams())
    assert len(sent) == 1


def test_only_the_gate_imports_a_network_library():
    import ast

    network = {"httpx", "requests", "socket", "http", "urllib3", "aiohttp", "websockets",
               "smtplib", "ftplib", "urllib.request", "speech_recognition"}
    found = []
    for path in SOURCE.rglob("*.py"):
        relative = path.relative_to(SOURCE).as_posix()
        if relative == "runtime/outbound.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            found += [f"{relative}: {n}" for n in names
                      if n in network or n.split(".")[0] in network]
    assert found == []


def test_starting_the_core_opens_no_storage(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    _core(MockProvider({"name": "mock"})).process_message("synthetic")
    assert list(tmp_path.iterdir()) == []


# --- audit records -----------------------------------------------------------


def test_records_keep_arguments_but_not_secrets_or_long_text(tmp_path):
    log = AuditWriter(tmp_path / "audit.jsonl")
    log.record("tool", arguments={"path": "notes.txt", "content": "x" * 500, "api_key": "abc"})
    saved = log.read()[0]["arguments"]
    assert saved == {"path": "notes.txt", "content": "[500 characters]", "api_key": "[redacted]"}


def test_a_record_that_cannot_be_saved_raises(tmp_path, monkeypatch):
    monkeypatch.setattr("aladdin.runtime.audit.time.sleep", lambda s: None)
    blocked = tmp_path / "file"
    blocked.write_text("x", encoding="utf-8")
    with pytest.raises(AuditError):
        AuditWriter(blocked / "audit.jsonl").record("tool")


def test_unfinished_actions_old_records_and_damage(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditWriter(path)
    first = log.record("about_to", tool="synthetic")
    second = log.record("about_to", tool="synthetic")
    log.record("outcome", about=first, result="ok")
    assert log.unfinished() == [second]
    assert log.prune(datetime.now(timezone.utc) + timedelta(days=31)) == 3
    path.write_text("damaged", encoding="utf-8")
    with pytest.raises(AuditError):
        log.read()
    assert path.read_text(encoding="utf-8") == "damaged"


# --- protected folder --------------------------------------------------------

ME, OTHER = "S-1-5-21-1-1-1-1001", "S-1-5-21-1-1-1-1002"


def _reader(extra_on=None, ace=None, owner=ME):
    def read(path):
        entries = [(0, 0, 0x1F01FF, ME), (0, 0, 0x1F01FF, "S-1-5-18")]
        if path == extra_on:
            entries.append(ace)
        return owner, entries

    return read


def test_folder_check(tmp_path):
    folder = tmp_path / "parent" / "protected"
    folder.mkdir(parents=True)

    def problem(**kwargs):
        return folder_problem(folder, top=tmp_path, reader=_reader(**kwargs), user_sid=ME)

    assert problem() is None
    assert problem(extra_on=folder, ace=(0, 0, 0x1, OTHER))  # read
    assert problem(extra_on=folder.parent, ace=(0, 0, 0x2, OTHER))  # add a file above
    assert problem(extra_on=folder.parent, ace=(0, 0, 0x1, OTHER)) is None
    assert problem(extra_on=folder, ace=(0, 0x08, 0x1F01FF, OTHER)) is None  # inherit only
    assert problem(owner=OTHER)
    assert folder_problem(Path("relative"), reader=_reader(), user_sid=ME)
    assert folder_problem(folder / "missing", top=tmp_path, reader=_reader(), user_sid=ME)
    assert folder_problem(folder, top=folder / "elsewhere", reader=_reader(), user_sid=ME)


def test_a_service_stays_off_when_the_yes_cannot_be_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr("aladdin.runtime.audit.time.sleep", lambda s: None)
    blocked = tmp_path / "file"
    blocked.write_text("x", encoding="utf-8")
    gate, store = _gate(tmp_path, [])
    core = AladdinCore(
        config=Config(), provider=MockProvider({"name": "mock"}), gate=gate,
        audit=AuditWriter(blocked / "audit.jsonl"),
    )
    service = Service.of("local", ONLINE)
    with pytest.raises(AuditError):
        core.allow_service(service)
    assert not store.is_allowed(service)
    store.allow(service)
    core.turn_off_service(service)
    assert not store.is_allowed(service)


# --- found by the code check --------------------------------------------------


def test_rules_passed_down_to_new_files_fail_the_folder_check(tmp_path):
    reader = _reader(extra_on=tmp_path, ace=(0, 0x0B, 0x1F01FF, OTHER))
    assert folder_problem(tmp_path, top=tmp_path, reader=reader, user_sid=ME)


def test_a_consent_file_others_can_change_counts_as_no_consent(tmp_path):
    path = tmp_path / "services.json"
    path.write_text("[]", encoding="utf-8")
    reader = _reader(extra_on=path, ace=(0, 0, 0x2, OTHER))
    assert file_problem(path, reader=reader, user_sid=ME)
    assert file_problem(path, reader=_reader(), user_sid=ME) is None
    assert ConsentStore(path, lambda p: None, lambda p: "shared").problem() == "shared"


def test_no_secret_reaches_an_address_or_a_record(tmp_path):
    with pytest.raises(ValueError):
        Service.of("local", "https://user:secret@api.example.test")
    log = AuditWriter(tmp_path / "audit.jsonl")
    log.record("tool", arguments={"key": "bank_password", "value": "hunter2"})
    assert "hunter2" not in (tmp_path / "audit.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize("damage", ['{"record":"1","event":"x","ti', '{"record":"1","event":"x"}'])
def test_nothing_is_appended_to_a_damaged_log(tmp_path, damage):
    path = tmp_path / "audit.jsonl"
    path.write_text(damage, encoding="utf-8")
    with pytest.raises(AuditError):
        AuditWriter(path).record("about_to")
    assert path.read_text(encoding="utf-8") == damage


def test_a_cancelled_message_is_not_sent_again(monkeypatch):
    monkeypatch.setattr("aladdin.providers.local.time.sleep", lambda s: None)
    sent = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={})
        sent.append(1)
        core.cancel()
        raise httpx.ReadTimeout("slow", request=request)

    gate = OutboundGate(transport=httpx.MockTransport(handler))
    core = _core(LocalProvider({"name": "local", "max_retries": 3}, gate=gate))
    with pytest.raises(RequestCancelled):
        core.process_message("synthetic")
    assert len(sent) == 1


@pytest.mark.parametrize("action", ["turn_off", "switch_provider"])
def test_old_conversations_cannot_be_resent(tmp_path, action):
    core = AladdinCore(config=Config(), provider=_Provider(), gate=_gate(tmp_path, [])[0])
    core.initialize()
    core.process_message("FIRST")
    old = core.get_current_session().session.id
    if action == "turn_off":
        core.turn_off_service(Service.of("local", ONLINE))
    else:
        core.set_provider(MockProvider({"name": "mock"}))
    assert not core.switch_session(old)
    assert _contents(core) == []
