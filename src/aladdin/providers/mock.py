"""
Mock AI provider for testing.

This provider implements the BaseProvider interface but returns
pre-configured responses for deterministic testing without requiring
an external AI service.
"""

from __future__ import annotations

from typing import Any

from aladdin.models import GenerationParams, ModelResponse, Prompt, ProviderStatus
from aladdin.providers.base import BaseProvider


class MockProvider(BaseProvider):
    """
    Mock AI provider for testing.

    Returns pre-programmed responses to enable deterministic testing
    of the Core, Orchestrator, and other components without external dependencies.
    """

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)
        self._responses: list[ModelResponse] = []
        self._response_index = 0
        # Use model from config, default to "mock-model"
        model_name = config.get("model", "mock-model")
        self._default_response = ModelResponse(
            text="This is a mock response from the test provider.",
            model=model_name,
            provider=config.get("name", "mock"),
        )
        self._model_info = {
            "name": model_name,
            "provider": config.get("name", "mock"),
            "capabilities": ["text", "tool_calls"],
            "context_window": 4096,
        }
        self._health_status = ProviderStatus.HEALTHY
        self._call_count = 0
        self._last_prompt: Prompt | None = None
        self._last_params: GenerationParams | None = None

    def add_response(self, response: ModelResponse) -> None:
        """Add a response to the queue."""
        self._responses.append(response)

    def set_default_response(self, response: ModelResponse) -> None:
        """Set the default response when queue is exhausted."""
        self._default_response = response

    def set_health_status(self, status: ProviderStatus) -> None:
        """Set the health check status."""
        self._health_status = status

    def get_context_window(self) -> int:
        return 4096

    def health_check(self) -> ProviderStatus:
        return self._health_status

    def get_model_info(self) -> dict[str, Any]:
        return self._model_info

    def generate(self, prompt: Prompt, params: GenerationParams) -> ModelResponse:
        """Generate a mock response."""
        self._call_count += 1
        self._last_prompt = prompt
        self._last_params = params

        if self._responses:
            response = self._responses.pop(0)
        else:
            response = self._default_response

        return response

    # Test inspection methods
    def get_call_count(self) -> int:
        return self._call_count

    def get_last_prompt(self) -> Prompt | None:
        return self._last_prompt

    def get_last_params(self) -> GenerationParams | None:
        return self._last_params

    def reset(self) -> None:
        """Reset the provider state for a new test."""
        self._responses.clear()
        self._response_index = 0
        self._call_count = 0
        self._last_prompt = None
        self._last_params = None
