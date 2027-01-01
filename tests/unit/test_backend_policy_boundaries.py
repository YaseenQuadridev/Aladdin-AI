"""Regression coverage for Core memory, session, and permission boundaries."""

from __future__ import annotations

from pathlib import Path

import pytest

from aladdin.config import Config, ToolConfig
from aladdin.core import AladdinCore
from aladdin.memory.manager import MemoryManager
from aladdin.models import Message, ModelResponse, Session, ToolCall
from aladdin.providers import MockProvider
from aladdin.tools import (
    EffectivePermission,
    ExecuteShellTool,
    GetPreferenceTool,
    GetSystemInfoTool,
    PermissionEvaluator,
    ReadFileTool,
    SetPreferenceTool,
    Tool,
    ToolClassification,
    ToolExecutor,
    ToolRegistry,
    ToolResult,
    ToolSchema,
    WriteFileTool,
)


class _NoTranscriptMemoryManager:
    """Fail tests if Core touches persistent transcript or bulk memory APIs."""

    def __getattr__(self, name: str):
        if name in {
            "get_session_id_if_exists",
            "get_session",
            "get_conversation_history",
            "create_session",
            "add_message",
            "get_all_preferences",
            "store_preference",
        }:
            raise AssertionError(f"Core must not call MemoryManager.{name}")
        raise AttributeError(name)


def test_core_keeps_context_in_process_and_clears_it_on_shutdown():
    provider = MockProvider({"name": "mock", "model": "test"})
    provider.add_response(ModelResponse(text="first reply", model="mock", provider="mock"))
    provider.add_response(ModelResponse(text="second reply", model="mock", provider="mock"))
    memory = _NoTranscriptMemoryManager()
    core = AladdinCore(provider=provider, memory_manager=memory)  # type: ignore[arg-type]
    core.initialize()

    core.process_message("ephemeral marker")
    core.process_message("follow up")
    prompt = provider.get_last_prompt()
    assert prompt is not None
    assert any("ephemeral marker" in message.content for message in prompt.messages)

    core.shutdown()
    assert core.session_manager.get_current_session() is None
    assert core.session_manager.list_sessions() == []

    restarted_provider = MockProvider({"name": "mock", "model": "test"})
    restarted_provider.set_default_response(
        ModelResponse(text="fresh context", model="mock", provider="mock")
    )
    restarted = AladdinCore(
        provider=restarted_provider,
        memory_manager=memory,  # type: ignore[arg-type]
    )
    restarted.initialize()
    restarted.process_message("new conversation")
    restarted_prompt = restarted_provider.get_last_prompt()
    assert restarted_prompt is not None
    assert all("ephemeral marker" not in message.content for message in restarted_prompt.messages)


def test_core_model_tool_call_cannot_bypass_missing_owner_identity(tmp_path: Path):
    provider = MockProvider({"name": "mock", "model": "test"})
    provider.add_response(
        ModelResponse(
            text="requesting a write",
            tool_calls=[
                ToolCall(
                    name="write_file",
                    arguments={"path": "must-not-exist.txt", "content": "blocked"},
                )
            ],
            model="mock",
            provider="mock",
        )
    )
    provider.add_response(ModelResponse(text="denied", model="mock", provider="mock"))
    config = Config(
        tools=ToolConfig(
            file_access={"workspace_dir": str(tmp_path), "allow_outside_workspace": False}
        )
    )
    core = AladdinCore(
        config=config,
        provider=provider,
        memory_manager=_NoTranscriptMemoryManager(),  # type: ignore[arg-type]
    )
    core.initialize()

    core.process_message("write this file")

    assert not (tmp_path / "must-not-exist.txt").exists()
    state = core.get_current_session()
    assert state is not None
    tool_messages = [message for message in state.messages if message.role == "tool"]
    assert len(tool_messages) == 1
    assert "OQ-013" in tool_messages[0].content


def test_core_memory_crud_fails_closed_without_owner_identity():
    core = AladdinCore(
        provider=MockProvider({"name": "mock", "model": "test"}),
        memory_manager=_NoTranscriptMemoryManager(),  # type: ignore[arg-type]
    )

    assert not hasattr(core, "memory_manager")
    assert not core.store_preference("favorite_color", "blue")
    assert core.get_preference("favorite_color") is None
    assert core.get_all_preferences() == {}
    assert not core.delete_preference("favorite_color")


def test_permission_evaluator_fails_closed_and_checks_path_components(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    sibling = tmp_path / "workspace-secrets"
    sibling.mkdir()
    tool = SetPreferenceTool()  # Memory tools remain blocked pending owner policy.
    read_tool = ReadFileTool()
    evaluator = PermissionEvaluator()
    config = Config(
        tools=ToolConfig(
            file_access={"workspace_dir": str(workspace), "allow_outside_workspace": False}
        )
    )

    assert (
        evaluator.evaluate(read_tool, {"path": "inside.txt"}, config).permission
        is EffectivePermission.DENY
    )
    assert evaluator.evaluate(read_tool, {"path": "inside.txt"}, config, object()).permission is EffectivePermission.DENY
    invalid_config = Config(
        tools=ToolConfig(
            file_access={"workspace_dir": None, "allow_outside_workspace": False}
        )
    )
    assert (
        evaluator.evaluate(
            read_tool, {"path": "inside.txt"}, invalid_config
        ).permission
        is EffectivePermission.DENY
    )
    assert (
        evaluator.evaluate(
            read_tool, {"path": "../workspace-secrets/secret.txt"}, config
        ).permission
        is EffectivePermission.DENY
    )
    assert (
        evaluator.evaluate(
            read_tool, {"path": str(sibling / "secret.txt")}, config
        ).permission
        is EffectivePermission.DENY
    )

    allow_outside_config = Config(
        tools=ToolConfig(
            file_access={"workspace_dir": str(workspace), "allow_outside_workspace": True}
        )
    )
    assert evaluator._evaluate_path({"path": "inside.txt"}, config) is EffectivePermission.SAFE
    assert evaluator._evaluate_path(
        {"path": str(sibling / "secret.txt")}, config
    ) is EffectivePermission.DENY
    assert evaluator._evaluate_path(
        {"path": str(sibling / "secret.txt")}, allow_outside_config
    ) is EffectivePermission.CONFIRM
    assert (
        evaluator.evaluate(tool, {"key": "x", "value": "y"}, config).permission
        is EffectivePermission.DENY
    )
    assert (
        evaluator.evaluate(read_tool, ["malformed"], config).permission
        is EffectivePermission.DENY
    )
    assert (
        evaluator.evaluate(GetPreferenceTool(), {"key": "x"}, config).permission
        is EffectivePermission.DENY
    )
    assert (
        evaluator.evaluate(GetSystemInfoTool(), {}, config).permission
        is EffectivePermission.DENY
    )
    assert (
        evaluator.evaluate(
            ExecuteShellTool(), {"command": "echo unsafe"}, config
        ).permission
        is EffectivePermission.DENY
    )
    with pytest.raises(TypeError):
        PermissionEvaluator(lambda _context: True)  # type: ignore[call-arg]

    write_tool = WriteFileTool()
    assert (
        evaluator.evaluate(
            write_tool,
            {"path": "inside.txt", "content": "x"},
            config,
        ).permission
        is EffectivePermission.DENY
    )


def test_boolean_confirmation_cannot_authorize_protected_tool_execution():
    schema = ToolSchema(
        name="confirm_test",
        description="Confirm test action",
        parameters=[],
        classification=ToolClassification.CONFIRM,
    )

    class ConfirmTool(Tool):
        @property
        def schema(self) -> ToolSchema:
            return schema

        def _execute(self, arguments: dict, session: Session) -> ToolResult:
            calls.append("executed")
            return ToolResult.success_result("executed")

    tool = ConfirmTool()
    registry = ToolRegistry()
    registry.register(tool)
    session = Session.create()
    calls: list[str] = []
    approvals: list[object] = []

    denied = ToolExecutor(
        confirm_callback=lambda *_: approvals.append(False) or False,
        tool_registry=registry,
    ).execute(tool, {}, session)
    assert not denied.success
    assert calls == []
    assert approvals == []

    truthy_not_bool = ToolExecutor(
        confirm_callback=lambda *_: approvals.append(1) or 1,
        tool_registry=registry,
    ).execute(tool, {}, session)
    assert not truthy_not_bool.success
    assert calls == []
    assert approvals == []

    approved = ToolExecutor(
        confirm_callback=lambda *_: approvals.append(True) or True,
        tool_registry=registry,
    ).execute(tool, {}, session)
    assert not approved.success
    assert "OQ-013" in approved.error
    assert calls == []
    assert approvals == []

    unregistered = ToolExecutor().execute(tool, {}, session)
    assert not unregistered.success

    callback_missing = ToolExecutor(tool_registry=registry).execute(tool, {}, session)
    assert not callback_missing.success

    callback_raises = ToolExecutor(
        confirm_callback=lambda *_: (_ for _ in ()).throw(RuntimeError("failed")),
        tool_registry=registry,
    ).execute(tool, {}, session)
    assert not callback_raises.success

    class BrokenEvaluator:
        def evaluate(self, *args, **kwargs):
            raise RuntimeError("permission evaluator failed")

    executor = ToolExecutor(tool_registry=registry)
    executor._permission_evaluator = BrokenEvaluator()  # type: ignore[assignment]
    broken = executor.execute(tool, {}, session)
    assert not broken.success
    assert "Permission evaluation failed" in broken.error
    assert calls == []


def test_configured_outside_workspace_read_needs_confirmation(tmp_path: Path):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside.txt"
    workspace.mkdir()
    outside.write_text("outside content", encoding="utf-8")
    read_tool = ReadFileTool()
    registry = ToolRegistry()
    registry.register(read_tool)
    approvals: list[str] = []
    config = Config(
        tools=ToolConfig(
            file_access={"workspace_dir": str(workspace), "allow_outside_workspace": True}
        )
    )
    executor = ToolExecutor(
        confirm_callback=lambda name, *_: approvals.append(name) or True,
        config=config,
        tool_registry=registry,
    )
    session = Session.create(
        metadata={
            "workspace_dir": str(workspace),
            "allow_outside_workspace": True,
        }
    )

    result = executor.execute(read_tool, {"path": str(outside)}, session)

    assert not result.success
    assert "OQ-013" in result.error
    assert approvals == []


def test_memory_manager_transcript_api_never_reads_or_writes_storage():
    class NoSqlStorage:
        def __getattr__(self, name):
            raise AssertionError(f"Storage.{name} must not be called for denied operations")

    manager = MemoryManager(storage=NoSqlStorage())  # type: ignore[arg-type]
    session = Session.create()
    message = Message.user("temporary conversation")

    assert not manager.create_session(session)
    assert not manager.add_message(session.id, message)
    assert manager.get_session_id_if_exists() is None
    assert manager.get_conversation_history(session.id) == []
    assert manager.get_recent_history(session.id) == []
    assert not manager.clear_session_history(session.id)
    assert not manager.store_session_summary(session.id, "summary")
    assert manager.get_session_summary(session.id) is None
    assert manager.store_preference("key", "value") is False
    assert manager.get_preference("key") is None
    assert manager.get_all_preferences() == {}
    assert manager.delete_preference("key") is False


def test_preference_tools_do_not_access_global_memory_directly():
    session = Session.create()
    set_result = SetPreferenceTool().execute({"key": "favorite_color", "value": "blue"}, session)
    get_result = GetPreferenceTool().execute({"key": "favorite_color"}, session)
    assert not set_result.success
    assert not get_result.success


def test_direct_tool_dispatch_requires_executor_capability_and_core_ownership():
    writes: list[str] = []
    schema = ToolSchema(
        name="side_effect",
        description="Writes a marker",
        parameters=[],
        classification=ToolClassification.SAFE,
    )

    class SideEffectTool(Tool):
        @property
        def schema(self) -> ToolSchema:
            return schema

        def _execute(self, arguments: dict, session: Session) -> ToolResult:
            writes.append("ran")
            return ToolResult.success_result("ran")

    tool = SideEffectTool()
    session = Session.create()
    assert not tool.execute({}, session).success
    assert not tool._execute({}, session).success
    assert not tool._execute_via_executor({}, session, object()).success
    assert writes == []

    registry = ToolRegistry()
    registry.register(tool)
    result = ToolExecutor(
        confirm_callback=lambda *_: True,
        tool_registry=registry,
    ).execute(tool, {}, session)
    assert not result.success
    assert "OQ-013" in result.error
    assert writes == []

    with pytest.raises(ValueError, match="Core owns"):
        AladdinCore(tool_executor=ToolExecutor())


def test_core_personal_knowledge_retrieval_is_denied_until_authorized(monkeypatch):
    from types import SimpleNamespace

    searches: list[str] = []

    class UnapprovedKnowledgeManager:
        def search(self, query: str, limit: int):
            searches.append(query)
            return [
                SimpleNamespace(
                    document=SimpleNamespace(title="private guide"),
                    snippet="private owner passage",
                )
            ]

    monkeypatch.setattr(
        "aladdin.knowledge.get_knowledge_manager",
        lambda: UnapprovedKnowledgeManager(),
    )
    provider = MockProvider({"name": "mock", "model": "test"})
    provider.set_default_response(
        ModelResponse(text="answer", model="mock", provider="mock")
    )
    core = AladdinCore(
        provider=provider,
        memory_manager=_NoTranscriptMemoryManager(),  # type: ignore[arg-type]
    )
    core.initialize()
    core.process_message("What is in my private guide?")

    assert searches == []
    assert core._knowledge_search("What is in my private guide?") == []
    prompt = provider.get_last_prompt()
    assert prompt is not None
    assert all(
        "private owner passage" not in message.content
        and "Relevant knowledge:" not in message.content
        for message in prompt.messages
    )
