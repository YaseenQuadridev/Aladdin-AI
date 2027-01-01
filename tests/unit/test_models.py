"""
Unit tests for data models.
"""

from __future__ import annotations

import pytest

from aladdin.models import (
    GenerationParams,
    Message,
    ModelResponse,
    PermissionLevel,
    Prompt,
    ProviderStatus,
    Session,
    ToolCall,
    ToolResult,
)


class TestPermissionLevel:
    """Tests for PermissionLevel enum."""

    def test_values(self):
        assert PermissionLevel.SAFE == "safe"
        assert PermissionLevel.CONFIRM == "confirm"
        assert PermissionLevel.DANGEROUS == "dangerous"


class TestProviderStatus:
    """Tests for ProviderStatus enum."""

    def test_values(self):
        assert ProviderStatus.HEALTHY == "healthy"
        assert ProviderStatus.DEGRADED == "degraded"
        assert ProviderStatus.UNAVAILABLE == "unavailable"
        assert ProviderStatus.UNKNOWN == "unknown"


class TestToolCall:
    """Tests for ToolCall model."""

    def test_create_tool_call(self):
        call = ToolCall(name="read_file", arguments={"path": "test.txt"})
        assert call.name == "read_file"
        assert call.arguments == {"path": "test.txt"}
        assert call.call_id is not None
        assert len(call.call_id) == 8

    def test_tool_call_requires_name(self):
        with pytest.raises(ValueError, match="cannot be empty"):
            ToolCall(name="", arguments={})

    def test_tool_call_requires_dict_arguments(self):
        with pytest.raises(ValueError, match="must be a dictionary"):
            ToolCall(name="test", arguments="not a dict")


class TestToolResult:
    """Tests for ToolResult model."""

    def test_success_result(self):
        result = ToolResult.success_result("call-123", "File content here")
        assert result.success is True
        assert result.result == "File content here"
        assert result.call_id == "call-123"
        assert result.error is None

    def test_error_result(self):
        result = ToolResult.error_result("call-123", "File not found")
        assert result.success is False
        assert result.result == ""
        assert result.call_id == "call-123"
        assert result.error == "File not found"

    def test_metadata_preserved(self):
        result = ToolResult.success_result("call-123", "OK", metadata={"duration": 0.5})
        assert result.metadata["duration"] == 0.5


class TestModelResponse:
    """Tests for ModelResponse model."""

    def test_basic_response(self):
        response = ModelResponse(text="Hello!", model="test-model", provider="test")
        assert response.text == "Hello!"
        assert response.model == "test-model"
        assert response.provider == "test"
        assert response.has_tool_calls is False

    def test_response_with_tool_calls(self):
        calls = [ToolCall(name="read_file", arguments={"path": "test.txt"})]
        response = ModelResponse(text="", tool_calls=calls, model="test", provider="test")
        assert response.has_tool_calls is True
        assert len(response.tool_calls) == 1


class TestSession:
    """Tests for Session model."""

    def test_create_session(self):
        session = Session.create({"user": "test"})
        assert session.id is not None
        assert len(session.id) == 8
        assert session.metadata == {"user": "test"}

    def test_session_immutable(self):
        session = Session.create()
        with pytest.raises(AttributeError):
            session.id = "new-id"


class TestMessage:
    """Tests for Message model."""

    def test_user_message(self):
        msg = Message.user("Hello")
        assert msg.role == "user"
        assert msg.content == "Hello"

    def test_assistant_message(self):
        calls = [ToolCall(name="tool", arguments={})]
        msg = Message.assistant("Response", tool_calls=calls)
        assert msg.role == "assistant"
        assert msg.content == "Response"
        assert msg.tool_calls == calls

    def test_tool_message(self):
        msg = Message.tool("call-123", "Tool result")
        assert msg.role == "tool"
        assert msg.content == "Tool result"
        assert msg.tool_call_id == "call-123"

    def test_system_message(self):
        msg = Message.system("System instructions")
        assert msg.role == "system"
        assert msg.content == "System instructions"


class TestGenerationParams:
    """Tests for GenerationParams model."""

    def test_defaults(self):
        params = GenerationParams()
        assert params.temperature == 0.7
        assert params.max_tokens == 4096
        assert params.top_p == 1.0
        assert params.stop_sequences == []

    def test_custom_values(self):
        params = GenerationParams(temperature=0.0, max_tokens=100, stop_sequences=["END"])
        assert params.temperature == 0.0
        assert params.max_tokens == 100
        assert params.stop_sequences == ["END"]


class TestPrompt:
    """Tests for Prompt model."""

    def test_basic_prompt(self):
        messages = [Message.user("Hello")]
        prompt = Prompt(messages=messages)
        assert prompt.messages == messages
        assert prompt.system_instructions == ""
        assert prompt.available_tools == []
        assert prompt.context_window == 4096

    def test_prompt_with_tools(self):
        tools = [{"name": "read_file", "description": "Read a file"}]
        prompt = Prompt(messages=[], available_tools=tools)
        assert prompt.available_tools == tools


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
