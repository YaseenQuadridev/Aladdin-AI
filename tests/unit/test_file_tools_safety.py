"""The file tools and their guards. The tools stay turned off; made-up files only."""

import os
from dataclasses import replace
from pathlib import Path

import pytest

from aladdin.config import Config
from aladdin.models import Session
from aladdin.runtime import AuditWriter
from aladdin.tools import ToolExecutor, create_default_registry
from aladdin.tools import builtin
from aladdin.tools.base import _TOOL_EXECUTOR_CAPABILITY, ToolClassification, ToolResult
from aladdin.tools.paths import PathRefused, resolve_target
from aladdin.tools.permissions import EffectivePermission, PermissionEvaluator

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows folders")


@pytest.fixture
def workspace(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


def _use(name, workspace, **arguments):
    """Run a tool behind its lock, as if the owner had allowed it."""
    session = Session.create({"workspace_dir": str(workspace)})
    tool = create_default_registry().get(name)
    return tool._execute_via_executor(arguments, session, _TOOL_EXECUTOR_CAPABILITY)


def _config(workspace, **file_access):
    return Config(tools={"file_access": {"workspace_dir": str(workspace), **file_access}})


@pytest.mark.parametrize(
    "path",
    ["\\\\srv\\share\\f", "//srv/share/f", "\\/srv/share/f", "/\\srv\\share\\f", "\\\\?\\C:\\f",
     "\\\\.\\nul", "C:f", "\\f", "/f", "a/../../f", "notes.txt:hidden", "NUL", "nul.txt",
     "a/COM1", "a.txt.", "a ", "", "  ", "a\0b"],
)
def test_special_paths_are_refused_before_they_are_looked_up(workspace, path, monkeypatch):
    looked_up = []
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: looked_up.append(self) or self)
    with pytest.raises(PathRefused):
        resolve_target(str(workspace), path)
    assert looked_up == []


@pytest.mark.parametrize("setting", ["", " ", ".", "work", "\\\\srv\\share"])
def test_a_wrong_workspace_setting_is_refused(setting):
    with pytest.raises(PathRefused):
        resolve_target(setting, "a.txt")


def test_aladdins_own_files_are_refused_even_with_a_wide_workspace():
    home = Path.home()
    for workspace, path in (
        (home, ".aladdin/aladdin.db"), (home / ".aladdin", "a.txt"),
        (home / ".aladdin" / "protected", "audit.jsonl"),
        (home / ".aladdin" / "workspace", str(home / ".aladdin" / "config.yaml")),
    ):
        with pytest.raises(PathRefused):
            resolve_target(str(workspace), path)
    assert resolve_target(str(home / ".aladdin" / "workspace"), "a.txt")[1]


def test_a_tilde_in_a_name_is_only_a_sign(workspace):
    target, inside = resolve_target(str(workspace), "~$doc.txt")
    assert inside and target.name == "~$doc.txt"


def test_saving_never_replaces_or_empties_a_file(workspace):
    assert _use("write_file", workspace, path="a.txt", content="سلام\r\n").metadata["bytes"] == 10
    assert (workspace / "a.txt").read_bytes() == "سلام\r\n".encode()
    for content in ("other", "hi \ud800"):
        assert not _use("write_file", workspace, path="a.txt", content=content).success
    assert _use("read_file", workspace, path="a.txt").result == "سلام\r\n"
    assert not _use("write_file", workspace, path="b.txt", content="hi \ud800").success
    assert not (workspace / "b.txt").exists()


def test_reading_has_a_limit_and_clear_errors(workspace, monkeypatch):
    monkeypatch.setattr(builtin, "MAX_FILE_BYTES", 10)
    (workspace / "big.txt").write_bytes(b"x" * 11)
    (workspace / "bom.txt").write_bytes("hi".encode("utf-8-sig"))
    (workspace / "utf16.txt").write_bytes("hi".encode("utf-16"))
    assert "too large" in _use("read_file", workspace, path="big.txt").error
    assert _use("read_file", workspace, path="bom.txt").result == "hi"
    assert "not UTF-8" in _use("read_file", workspace, path="utf16.txt").error


@windows_only
def test_a_folder_swapped_after_the_check_is_noticed(workspace, tmp_path, monkeypatch):
    import _winapi

    outside, inner = tmp_path / "outside", workspace / "d"
    outside.mkdir()
    (outside / "old.txt").write_text("private")
    inner.mkdir()
    real = builtin._resolve_workspace_path

    def swap_after(*arguments):
        checked = real(*arguments)
        inner.rmdir()
        _winapi.CreateJunction(str(outside), str(inner))
        return checked

    for name, arguments in (
        ("write_file", {"path": "d/new.txt", "content": "x"}), ("read_file", {"path": "d/old.txt"}),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(builtin, "_resolve_workspace_path", swap_after)
            result = _use(name, workspace, **arguments)
        assert not result.success and "moved" in result.error
        os.rmdir(inner)
        inner.mkdir()
    created = outside / "new.txt"
    assert not created.exists() or created.read_bytes() == b""  # nothing was written


@windows_only
def test_a_listing_names_links_and_has_a_limit(workspace, tmp_path, monkeypatch):
    import _winapi

    (workspace / "a.txt").write_text("abc")
    _winapi.CreateJunction(str(tmp_path), str(workspace / "link"))
    result = _use("list_directory", workspace).result
    assert result["entries"] == [
        {"name": "a.txt", "type": "file", "size": 3}, {"name": "link", "type": "link", "size": None}
    ]
    monkeypatch.setattr(builtin, "MAX_ENTRIES", 1)
    result = _use("list_directory", workspace).result
    assert len(result["entries"]) == 1 and result["more"]


# --- the rules in front of the tools, with a sign-in that does not exist yet ---


@pytest.fixture
def signed_in(monkeypatch):
    monkeypatch.setattr(PermissionEvaluator, "_trusted_owner", lambda self, context: True)


def _evaluate(name, arguments, config, enabled=()):
    tool = create_default_registry().get(name)
    return PermissionEvaluator(enabled=frozenset(enabled)).evaluate(tool, arguments, config)


def test_a_sign_in_alone_turns_no_tool_on(signed_in, workspace):
    config = _config(workspace)
    assert not _evaluate("read_file", {"path": "a"}, config).allowed
    assert _evaluate("read_file", {"path": "a"}, config, {"read_file"}).allowed
    for never in ("execute_shell", "search_knowledge"):
        assert not _evaluate(never, {}, config, {never}).allowed


def test_the_settings_can_turn_every_tool_off(workspace):
    on, off = Config(), Config(tools={"enabled": False})
    assert _evaluate("get_system_info", {}, on, {"get_system_info"}).allowed
    assert not _evaluate("get_system_info", {}, off, {"get_system_info"}).allowed


def test_a_risky_tool_stays_risky_outside_the_workspace(signed_in, workspace, tmp_path):
    tool = create_default_registry().get("read_file")
    schema = replace(tool.schema, classification=ToolClassification.DANGEROUS)

    class Risky(type(tool)):
        @property
        def schema(self):
            return schema

    config = _config(workspace, allow_outside_workspace=True)
    result = PermissionEvaluator(enabled=frozenset({"read_file"})).evaluate(
        Risky(), {"path": str(tmp_path / "x.txt")}, config
    )
    assert result.permission is EffectivePermission.DANGEROUS


def _execute(tmp_path, workspace, name, arguments, answer=None):
    registry, log = create_default_registry(), AuditWriter(tmp_path / "audit.jsonl")
    executor = ToolExecutor(answer, config=_config(workspace), tool_registry=registry, audit=log,
                            enabled=frozenset({name}))
    return executor.execute(registry.get(name), arguments, Session.create()), log.read()


def test_the_log_keeps_the_length_and_not_the_words(signed_in, tmp_path, workspace):
    arguments = {"path": "a.txt", "content": "made-up diagnosis"}
    result, log = _execute(tmp_path, workspace, "write_file", arguments, lambda *a: True)
    assert result.success and [entry["event"] for entry in log] == ["about_to", "outcome"]
    assert "diagnosis" not in str(log) and "[17 characters]" in str(log)


def _broken_question(*arguments):
    raise RuntimeError("synthetic")


@pytest.mark.parametrize("answer", [None, lambda *a: False, lambda *a: "yes", _broken_question])
def test_without_a_clear_yes_nothing_runs_and_the_refusal_is_logged(
    signed_in, tmp_path, workspace, answer
):
    arguments = {"path": "a.txt", "content": "x"}
    result, log = _execute(tmp_path, workspace, "write_file", arguments, answer)
    assert not result.success and not (workspace / "a.txt").exists()
    assert [entry["event"] for entry in log] == ["tool_refused"]


@pytest.mark.parametrize("outcome", [None, "text", OSError("made-up/diary.txt")])
def test_a_broken_tool_fails_quietly(tmp_path, workspace, monkeypatch, outcome):
    def broken(self, arguments, session):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(builtin.GetSystemInfoTool, "_execute", broken)
    result, log = _execute(tmp_path, workspace, "get_system_info", {})
    assert isinstance(result, ToolResult) and not result.success
    assert "diary" not in result.error
    assert log[-1]["result"] == "failed"
