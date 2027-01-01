"""M4: frozen actions, the O7 rules and recorded tool use."""

import pytest

from aladdin.config import Config
from aladdin.core import AladdinCore
from aladdin.models import ModelResponse, Session, ToolCall
from aladdin.providers import MockProvider
from aladdin.runtime import AuditWriter
from aladdin.tools import ToolExecutor, create_default_registry
from aladdin.tools.actions import FrozenAction, Verification, verification_for
from aladdin.tools.permissions import ENABLED_BY_OWNER

ALL_NAMES = frozenset(tool.schema.name for tool in create_default_registry().list_tools())


def _run(tmp_path, name, arguments, enabled=ALL_NAMES, audit=True, confirm=None):
    registry = create_default_registry()
    log = AuditWriter(tmp_path / "audit.jsonl")
    executor = ToolExecutor(
        confirm_callback=confirm,
        config=Config(),
        tool_registry=registry,
        audit=log if audit else None,
        enabled=enabled,
    )
    return executor.execute(registry.get(name), arguments, Session.create()), log


def test_nothing_is_turned_on_until_the_owner_says_so(tmp_path):
    assert ENABLED_BY_OWNER == frozenset()
    result, _ = _run(tmp_path, "get_system_info", {}, enabled=ENABLED_BY_OWNER)
    assert not result.success


def test_an_enabled_harmless_tool_runs_and_is_recorded(tmp_path):
    result, log = _run(tmp_path, "get_system_info", {})
    assert result.success
    assert [entry["event"] for entry in log.read()] == ["about_to", "outcome"]
    assert log.unfinished() == []


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("read_file", {"path": "notes.txt"}),
        ("list_directory", {}),
        ("write_file", {"path": "notes.txt", "content": "synthetic"}),
        ("set_preference", {"key": "k", "value": "v"}),
        ("get_preference", {"key": "k"}),
    ],
)
def test_anything_needing_the_owner_is_refused_even_when_enabled(tmp_path, name, arguments):
    asked = []
    result, log = _run(tmp_path, name, arguments, confirm=lambda *a: asked.append(1) or True)
    assert not result.success
    assert asked == []
    assert [entry["event"] for entry in log.read()] == ["tool_refused"]


def test_a_tool_that_cannot_be_recorded_does_not_run(tmp_path, monkeypatch):
    monkeypatch.setattr("aladdin.runtime.audit.time.sleep", lambda s: None)
    (tmp_path / "audit.jsonl").mkdir()
    for audit in (True, False):
        result, _ = _run(tmp_path, "get_system_info", {}, audit=audit)
        assert not result.success and result.result is None


def test_owner_rules():
    assert verification_for("get_system_info") is Verification.NONE
    assert verification_for("write_file") is Verification.SESSION
    assert verification_for("delete_file") is Verification.FRESH
    assert verification_for("execute_shell") is Verification.NEVER


def test_a_frozen_action_cannot_be_changed():
    original = {"path": "a.txt", "options": {"keep": True}}
    action = FrozenAction.freeze("synthetic", original, "work")
    fingerprint = action.fingerprint
    original["path"] = "b.txt"
    action.arguments()["options"]["keep"] = False
    assert action.arguments() == {"path": "a.txt", "options": {"keep": True}}
    assert action.fingerprint == fingerprint
    assert FrozenAction.freeze("synthetic", original, "work").fingerprint != fingerprint
    with pytest.raises(TypeError):
        FrozenAction.freeze("synthetic", {"x": object()}, "work")


def test_the_model_can_use_an_enabled_harmless_tool_through_core(tmp_path):
    provider = MockProvider({"name": "mock"})
    provider.add_response(
        ModelResponse(text="", tool_calls=[ToolCall(name="get_system_info", arguments={})])
    )
    provider.add_response(ModelResponse(text="done"))
    core = AladdinCore(
        config=Config(), provider=provider, audit=AuditWriter(tmp_path / "a.jsonl"),
        enabled_tools=frozenset({"get_system_info"}),
    )
    core.initialize()
    assert core.process_message("synthetic").text == "done"
    tool = [m for m in core.get_current_session().messages if m.role == "tool"]
    assert tool[0].metadata["success"] is True
    assert "knowledge" not in str(core.tool_registry.get_schemas())
