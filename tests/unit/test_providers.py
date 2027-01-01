"""
Unit tests for AI Provider abstraction and MockProvider.
"""

from __future__ import annotations

import pytest

from aladdin.models import GenerationParams, ModelResponse, Prompt, ProviderStatus
from aladdin.providers import MockProvider
from aladdin.providers.base import (
    BaseProvider,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


class TestMockProvider:
    """Tests for MockProvider."""

    def test_mock_provider_basic(self):
        """Test basic mock provider functionality."""
        provider = MockProvider({"name": "test", "model": "test-model"})

        assert provider.name == "test"
        assert provider.get_context_window() == 4096
        assert provider.health_check() == ProviderStatus.HEALTHY

    def test_mock_provider_generate(self):
        """Test generating responses."""
        provider = MockProvider({"name": "test", "model": "test-model"})

        expected = ModelResponse(text="Test response", model="test-model", provider="test")
        provider.set_default_response(expected)

        prompt = Prompt(messages=[])
        params = GenerationParams()

        response = provider.generate(prompt, params)

        assert response.text == "Test response"
        assert response.model == "test-model"
        assert provider.get_call_count() == 1

    def test_mock_provider_response_queue(self):
        """Test queued responses."""
        provider = MockProvider({"name": "test", "model": "test-model"})

        response1 = ModelResponse(text="First", model="test", provider="test")
        response2 = ModelResponse(text="Second", model="test", provider="test")
        response3 = ModelResponse(text="Default", model="test", provider="test")

        provider.add_response(response1)
        provider.add_response(response2)
        provider.set_default_response(response3)

        prompt = Prompt(messages=[])
        params = GenerationParams()

        # First two calls use queued responses
        r1 = provider.generate(prompt, params)
        assert r1.text == "First"

        r2 = provider.generate(prompt, params)
        assert r2.text == "Second"

        # Third call uses default
        r3 = provider.generate(prompt, params)
        assert r3.text == "Default"

    def test_mock_provider_health_status(self):
        """Test setting health status."""
        provider = MockProvider({"name": "test", "model": "test-model"})

        assert provider.health_check() == ProviderStatus.HEALTHY

        provider.set_health_status(ProviderStatus.DEGRADED)
        assert provider.health_check() == ProviderStatus.DEGRADED

        provider.set_health_status(ProviderStatus.UNAVAILABLE)
        assert provider.health_check() == ProviderStatus.UNAVAILABLE

    def test_mock_provider_model_info(self):
        """Test getting model info."""
        provider = MockProvider({"name": "test", "model": "test-model"})

        info = provider.get_model_info()

        assert info["name"] == "test-model"
        assert info["provider"] == "test"
        assert "capabilities" in info
        assert info["context_window"] == 4096

    def test_mock_provider_inspects_prompt_and_params(self):
        """Test that provider captures prompt and params for inspection."""
        provider = MockProvider({"name": "test", "model": "test-model"})
        provider.set_default_response(ModelResponse(text="OK", model="test", provider="test"))

        prompt = Prompt(messages=[], system_instructions="Test system")
        params = GenerationParams(temperature=0.5, max_tokens=100)

        provider.generate(prompt, params)

        last_prompt = provider.get_last_prompt()
        last_params = provider.get_last_params()

        assert last_prompt is not None
        assert last_prompt.system_instructions == "Test system"

        assert last_params is not None
        assert last_params.temperature == 0.5
        assert last_params.max_tokens == 100

    def test_mock_provider_reset(self):
        """Test resetting provider state."""
        provider = MockProvider({"name": "test", "model": "test-model"})
        provider.add_response(ModelResponse(text="Queued", model="test", provider="test"))
        provider.generate(Prompt(messages=[]), GenerationParams())

        assert provider.get_call_count() == 1

        provider.reset()

        assert provider.get_call_count() == 0
        assert provider.get_last_prompt() is None
        assert provider.get_last_params() is None


class TestProviderExceptions:
    """Tests for provider exception hierarchy."""

    def test_provider_error_base(self):
        """Test base provider error."""
        error = ProviderError("Test error", "test-provider", retryable=True)
        assert str(error) == "Test error"
        assert error.provider == "test-provider"
        assert error.retryable is True

    def test_provider_timeout_error(self):
        """Test timeout error."""
        error = ProviderTimeoutError("Timeout", "test-provider")
        assert error.retryable is True

    def test_provider_rate_limit_error(self):
        """Test rate limit error."""
        error = ProviderRateLimitError("Rate limited", "test-provider", retry_after=60.0)
        assert error.retryable is True
        assert error.retry_after == 60.0

    def test_provider_auth_error(self):
        """Test auth error (non-retryable)."""
        error = ProviderAuthError("Invalid key", "test-provider")
        assert error.retryable is False

    def test_provider_unavailable_error(self):
        """Test unavailable error."""
        error = ProviderUnavailableError("Down", "test-provider")
        assert error.retryable is True


class TestBaseProviderInterface:
    """Tests that verify the BaseProvider interface contract."""

    def test_base_provider_is_abstract(self):
        """Test that BaseProvider cannot be instantiated directly."""
        with pytest.raises(TypeError):
            BaseProvider({})

    def test_mock_provider_implements_interface(self):
        """Test that MockProvider implements all abstract methods."""
        provider = MockProvider({"name": "test", "model": "test"})

        # All abstract methods should be callable
        assert callable(provider.generate)
        assert callable(provider.get_context_window)
        assert callable(provider.health_check)
        assert callable(provider.get_model_info)
        assert hasattr(provider, "name")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
