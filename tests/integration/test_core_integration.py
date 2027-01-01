"""
Integration tests for Aladdin Core with MockProvider.
"""

from __future__ import annotations

import pytest

from aladdin.core import AladdinCore, create_core
from aladdin.models import ModelResponse, ToolCall
from aladdin.providers import MockProvider


class TestCoreIntegration:
    """Integration tests for the full core pipeline."""

    def test_full_conversation_flow(self):
        """Test a complete conversation turn through the core."""
        mock = MockProvider({"name": "mock", "model": "test"})
        mock.set_default_response(ModelResponse(
            text="Hello! I'm Aladdin, your personal AI assistant.",
            model="mock",
            provider="mock",
        ))

        core = create_core(provider=mock)

        # Process a message
        response = core.process_message("Hello, Aladdin!")

        assert response.text == "Hello! I'm Aladdin, your personal AI assistant."
        assert mock.get_call_count() == 1

        # Verify session has the messages
        session = core.get_current_session()
        assert session is not None
        assert len(session.messages) == 2  # user + assistant

        user_msgs = [m for m in session.messages if m.role == "user"]
        assert len(user_msgs) == 1
        assert user_msgs[0].content == "Hello, Aladdin!"

        assistant_msgs = [m for m in session.messages if m.role == "assistant"]
        assert len(assistant_msgs) == 1
        assert assistant_msgs[0].content == response.text

    def test_multi_turn_conversation(self):
        """Test multiple turns in a conversation."""
        mock = MockProvider({"name": "mock", "model": "test"})
        responses = [
            ModelResponse(text="Nice to meet you, Alice!", model="mock", provider="mock"),
            ModelResponse(text="Your name is Alice.", model="mock", provider="mock"),
        ]
        for r in responses:
            mock.add_response(r)

        core = create_core(provider=mock)

        # Turn 1
        r1 = core.process_message("Hi, I'm Alice")
        assert r1.text == "Nice to meet you, Alice!"

        # Turn 2
        r2 = core.process_message("What's my name?")
        assert r2.text == "Your name is Alice."

        # Verify history was passed to provider
        last_prompt = mock.get_last_prompt()
        assert last_prompt is not None

        # Should have system + user1 + assistant1 + user2
        user_messages = [m for m in last_prompt.messages if m.role == "user"]
        assert len(user_messages) == 2
        assert user_messages[0].content == "Hi, I'm Alice"
        assert user_messages[1].content == "What's my name?"

    def test_tool_call_handling(self):
        """Test that tool calls in responses are preserved."""
        mock = MockProvider({"name": "mock", "model": "test"})
        tool_call = ToolCall(name="read_file", arguments={"path": "test.txt"})
        mock.set_default_response(ModelResponse(
            text="I'll read that file for you.",
            tool_calls=[tool_call],
            model="mock",
            provider="mock",
        ))

        core = create_core(provider=mock)
        response = core.process_message("Read test.txt")

        assert response.text == "I'll read that file for you."
        assert response.has_tool_calls is True
        assert len(response.tool_calls) == 1
        assert response.tool_calls[0].name == "read_file"

        # Tool call should be in session history
        session = core.get_current_session()
        assistant_msgs = [m for m in session.messages if m.role == "assistant"]
        # The request for the tool, then the final answer with no unanswered call.
        assert len(assistant_msgs) == 2
        assert assistant_msgs[1].tool_calls == []
        assert len(assistant_msgs[0].tool_calls) == 1
        assert assistant_msgs[0].tool_calls[0].name == "read_file"

    def test_session_isolation(self):
        """Test that sessions are isolated from each other."""
        mock = MockProvider({"name": "mock", "model": "test"})
        mock.set_default_response(ModelResponse(text="Response", model="mock", provider="mock"))

        core = create_core(provider=mock)

        # Session 1
        core.process_message("Session 1 message")
        session1 = core.get_current_session()

        # Create session 2
        session2_obj = core.create_session({"name": "session2"})
        core.process_message("Session 2 message")
        session2 = core.get_current_session()

        # Session 1 should have 1 user message
        session1_msgs = [m for m in session1.messages if m.role == "user"]
        assert len(session1_msgs) == 1
        assert session1_msgs[0].content == "Session 1 message"

        # Session 2 should have 1 user message
        session2_msgs = [m for m in session2.messages if m.role == "user"]
        assert len(session2_msgs) == 1
        assert session2_msgs[0].content == "Session 2 message"

    def test_provider_fallback_integration(self):
        """Test provider fallback at the core level."""
        primary = MockProvider({"name": "primary", "model": "test"})
        primary.set_health_status("unavailable")

        fallback = MockProvider({"name": "fallback", "model": "test"})
        fallback.set_default_response(ModelResponse(
            text="Fallback response",
            model="fallback",
            provider="fallback",
        ))

        core = AladdinCore(provider=primary)

        # Primary should fail initialization
        with pytest.raises(RuntimeError, match="unavailable"):
            core.initialize()

        # Switch to fallback
        core.set_provider(fallback)
        core._initialized = False
        core.initialize()

        response = core.process_message("Test")
        assert response.text == "Fallback response"
        assert response.provider == "fallback"

    def test_config_respected_in_integration(self):
        """Test that configuration values are respected in integration."""
        from aladdin.config import Config, MemoryConfig

        config = Config(memory=MemoryConfig(max_history_turns=2))
        mock = MockProvider({"name": "mock", "model": "test"})
        mock.set_default_response(ModelResponse(text="OK", model="mock", provider="mock"))

        core = AladdinCore(config=config, provider=mock)
        core.initialize()

        # Send 5 messages (exceeds max_history_turns=2)
        for i in range(5):
            core.process_message(f"Message {i}")

        # Active in-process history is limited to last 2 turns plus the system message.
        last_prompt = mock.get_last_prompt()
        assert last_prompt is not None

        # Persistent memory is not injected without Core authorization.
        assert len(last_prompt.messages) <= 6


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
