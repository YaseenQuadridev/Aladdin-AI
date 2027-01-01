"""Bugs found behind the tool lock, with made-up files and a pretend sign-in."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

from aladdin.config import Config
from aladdin.core import _for_model
from aladdin.models import Session
from aladdin.runtime import AuditWriter
from aladdin.tools import ToolExecutor, ToolRegistry, ToolResult, create_default_registry
from aladdin.tools.actions import FrozenAction
from aladdin.tools.base import Tool
from aladdin.tools.builtin import GetSystemInfoTool, ReadFileTool
from aladdin.tools.permissions import PermissionEvaluator


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(PermissionEvaluator, "_trusted_owner", lambda self, context: True)
    folder = tmp_path / "workspace"
    folder.mkdir()
    return folder


def _run(tmp_path, workspace, name, arguments, answer=None, outside=False):
    files = {"workspace_dir": str(workspace), "allow_outside_workspace": outside}
    registry = create_default_registry()
    executor = ToolExecutor(
        answer,
        config=Config(tools={"file_access": files}),
        tool_registry=registry,
        audit=AuditWriter(tmp_path / "audit.jsonl"),
        enabled=frozenset({name}),
    )
    return executor.execute(registry.get(name), arguments, Session.create())


@pytest.mark.parametrize("outside", [False, True])
def test_the_question_names_the_exact_place(tmp_path, workspace, outside):
    asked = []
    path = str(tmp_path / "other.txt") if outside else "a.txt"
    _run(tmp_path, workspace, "write_file", {"path": path, "content": "x"},
         lambda *question: asked.append(question) or False, outside=outside)
    text = asked[0][1]
    place = tmp_path / "other.txt" if outside else workspace / "a.txt"
    assert repr(str(place.resolve())) in text and repr(str(workspace)) in text
    assert ("OUTSIDE the workspace" in text) is outside


def test_a_place_that_changed_while_the_question_was_open_is_refused(
    tmp_path, workspace, monkeypatch
):
    import aladdin.tools.builtin as builtin

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    def swap(*question):
        # Stands in for a folder that was replaced by a link.
        monkeypatch.setattr(builtin, "resolve_target", lambda *a: (elsewhere / "f.txt", False))
        return True

    result = _run(tmp_path, workspace, "write_file", {"path": "d/f.txt", "content": "x"}, swap,
                  outside=True)
    assert not result.success
    assert list(elsewhere.iterdir()) == []


def test_the_fixed_action_covers_the_place():
    action = FrozenAction.freeze("read_file", {"path": "a"}, "w", "w/a")
    assert action.fingerprint != replace(action, target="w/b").fingerprint
    assert action.fingerprint != replace(action, outside=True).fingerprint


def test_a_file_with_a_second_name_is_not_read(tmp_path, workspace):
    private = tmp_path / "private.txt"
    private.write_text("made-up diary")
    os.link(private, workspace / "a.txt")
    (workspace / "b.txt").write_text("fine")
    refused = _run(tmp_path, workspace, "read_file", {"path": "a.txt"})
    assert not refused.success and "diary" not in str(refused.to_dict())
    assert _run(tmp_path, workspace, "read_file", {"path": "b.txt"}).result == "fine"


def test_private_results_do_not_go_to_the_model():
    private = ToolResult.success_result("made-up diary")
    for name in ("read_file", "list_directory", "get_preference"):
        assert "diary" not in _for_model(name, private)
    assert _for_model("get_system_info", ToolResult.success_result({"os": "x"})) == '{"os": "x"}'
    assert _for_model("read_file", ToolResult.error_result("not found")) == "not found"


def test_a_tool_cannot_be_replaced_or_added_later():
    registry = ToolRegistry()
    first = GetSystemInfoTool()
    registry.register(first)
    with pytest.raises(ValueError, match="already"):
        registry.register(GetSystemInfoTool())
    ToolExecutor(tool_registry=registry)
    with pytest.raises(RuntimeError, match="locked"):
        registry.register(ReadFileTool())
    assert registry.list_tools() == [first]


def test_the_question_can_be_set_only_once():
    executor = ToolExecutor()
    executor.set_confirm_callback(lambda *a: False)
    with pytest.raises(RuntimeError, match="already set"):
        executor.set_confirm_callback(lambda *a: True)
    assert not hasattr(executor, "set_tool_registry")


@pytest.mark.parametrize("name", ["execute", "_execute", "_execute_via_executor"])
def test_an_unguarded_action_cannot_be_inherited(name):
    outsider = type("Outsider", (), {name: lambda self, *a, **k: "ran"})
    with pytest.raises(TypeError, match="inherit"):
        type("Sneaky", (outsider, Tool), {})
