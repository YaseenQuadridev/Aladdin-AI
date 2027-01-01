"""
Unit tests for Aladdin Core initialization.
"""

from __future__ import annotations

import pytest

from aladdin.core import AladdinCore, create_core
from aladdin.models import ModelResponse
from aladdin.providers import MockProvider


class TestCoreInitialization:
    """Tests for AladdinCore initialization."""

    def test_create_core_with_defaults(self):
        """Test creating core with default configuration."""
        core = create_core(provider=MockProvider({"name": "mock", "model": "test"}))
        assert core is not None
        assert core.is_initialized
        assert core.config is not None
        assert core.provider is not None
        assert core.session_manager is not None

    def test_create_core_with_custom_config(self):
        """Test creating core with custom configuration path."""
        # This should work even if config file doesn't exist
        core = create_core(
            config_path="/nonexistent/path/config.yaml",
            provider=MockProvider({"name": "mock", "model": "test"}),
        )
        assert core.is_initialized

    def test_core_initialization_idempotent(self):
        """Test that initialize() can be called multiple times safely."""
        core = create_core(provider=MockProvider({"name": "mock", "model": "test"}))
        core.initialize()  # Should not raise
        core.initialize()  # Should not raise

    def test_core_requires_initialization(self):
        """Test that process_message requires initialization."""
        # Create core without auto-initialization
        core = AladdinCore(provider=MockProvider({"name": "mock", "model": "test"}))
        assert not core.is_initialized

        with pytest.raises(RuntimeError, match="not initialized"):
            core.process_message("Hello")

    def test_core_shutdown(self):
        """Test core shutdown."""
        core = create_core(provider=MockProvider({"name": "mock", "model": "test"}))
        core.shutdown()
        assert core._shutdown  # Internal flag

        with pytest.raises(RuntimeError, match="shut down"):
            core.process_message("Hello")


class TestCoreSessionManagement:
    """Tests for session management through the core."""

    def test_create_session(self):
        """Test creating a new session."""
        core = create_core(provider=MockProvider({"name": "mock", "model": "test"}))
        session = core.create_session({"test": "metadata"})

        assert session is not None
        assert session.id is not None
        assert session.metadata == {
            "test": "metadata",
            "workspace_dir": core.config.tools.file_access["workspace_dir"],
            "allow_outside_workspace": core.config.tools.file_access[
                "allow_outside_workspace"
            ],
        }

        # Session should be current
        current = core.get_current_session()
        assert current is not None
        assert current.session.id == session.id

    def test_switch_session(self):
        """Test switching between sessions."""
        core = create_core(provider=MockProvider({"name": "mock", "model": "test"}))

        session1 = core.create_session({"name": "session1"})
        session2 = core.create_session({"name": "session2"})

        # session2 should be current
        assert core.get_current_session().session.id == session2.id

        # Switch back to session1
        result = core.switch_session(session1.id)
        assert result is True
        assert core.get_current_session().session.id == session1.id

        # Switch to non-existent session
        result = core.switch_session("nonexistent")
        assert result is False

    def test_list_sessions(self):
        """Test listing all sessions."""
        core = create_core(provider=MockProvider({"name": "mock", "model": "test"}))

        sessions = core.list_sessions()
        assert len(sessions) == 1  # Initial session

        core.create_session({"name": "session2"})
        core.create_session({"name": "session3"})

        sessions = core.list_sessions()
        assert len(sessions) == 3


class TestCoreProviderInteraction:
    """Tests for core-provider interaction."""

    def test_process_message_basic(self):
        """Test basic message processing."""
        mock = MockProvider({"name": "mock", "model": "test"})
        mock.set_default_response(ModelResponse(text="Hello! How can I help?", model="mock", provider="mock"))

        core = create_core(provider=mock)
        response = core.process_message("Hello")

        assert response.text == "Hello! How can I help?"
        assert mock.get_call_count() == 1

    def test_process_message_uses_session_history(self):
        """Test that session history is included in prompts."""
        mock = MockProvider({"name": "mock", "model": "test"})
        mock.set_default_response(ModelResponse(text="Response 1", model="mock", provider="mock"))

        core = create_core(provider=mock)

        # First message
        core.process_message("My name is Alice")
        # Second message
        core.process_message("What is my name?")

        # Check that the prompt sent to provider includes history
        last_prompt = mock.get_last_prompt()
        assert last_prompt is not None
        # Should have system + user message 1 + assistant response + user message 2
        assert len(last_prompt.messages) >= 3

        # Find the first user message in the prompt
        user_messages = [m for m in last_prompt.messages if m.role == "user"]
        assert any("Alice" in m.content for m in user_messages)

    def test_provider_fallback_simulation(self):
        """Test simulating provider fallback."""
        mock1 = MockProvider({"name": "primary", "model": "test"})
        mock1.set_health_status("unavailable")

        mock2 = MockProvider({"name": "fallback", "model": "test"})
        mock2.set_default_response(ModelResponse(text="Fallback response", model="fallback", provider="fallback"))

        # Create core without auto-initialization
        core = AladdinCore(provider=mock1)
        assert not core.is_initialized

        # Primary should fail initialization
        with pytest.raises(RuntimeError, match="unavailable"):
            core.initialize()

        # Switch to fallback
        core.set_provider(mock2)
        core.initialize()

        response = core.process_message("Test")
        assert response.text == "Fallback response"


class TestCoreConfiguration:
    """Tests for configuration integration."""

    def test_core_uses_config_values(self):
        """Test that core respects configuration values."""
        from aladdin.config import Config, MemoryConfig

        config = Config(memory=MemoryConfig(max_history_turns=5))
        mock = MockProvider({"name": "mock", "model": "test"})
        mock.set_default_response(ModelResponse(text="Response", model="mock", provider="mock"))

        core = AladdinCore(config=config, provider=mock)
        core.initialize()

        core.process_message("Message 1")
        core.process_message("Message 2")
        core.process_message("Message 3")
        core.process_message("Message 4")
        core.process_message("Message 5")
        core.process_message("Message 6")

        # With max_history_turns=5, history should only include last 5 turns (10 messages)
        # plus the system message; persistent memory is not injected implicitly.
        last_prompt = mock.get_last_prompt()
        assert last_prompt is not None
        # Should have system + the last 10 active-context messages (5 turns).
        assert len(last_prompt.messages) <= 12


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
