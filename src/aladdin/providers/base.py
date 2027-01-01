"""
AI Provider abstraction layer for Aladdin AI.

This module defines the abstract base class that all AI providers must implement.
The Core depends on this abstraction, not on concrete providers.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from aladdin.models import GenerationParams, ModelResponse, Prompt, ProviderStatus
from aladdin.runtime.outbound import Service


class BaseProvider(ABC):
    """
    Abstract base class for AI providers.

    All concrete providers (Kimi Works, OpenAI, Local LLM, Mock) must implement this interface.
    The Orchestrator and Prompt Assembler interact only with this abstraction.
    """

    def __init__(self, config: dict[str, Any]) -> None:
        """
        Initialize the provider with configuration.

        Args:
            config: Provider-specific configuration dictionary.
        """
        self.config = config
        self._name = config.get("name", self.__class__.__name__)

    @property
    def name(self) -> str:
        """Return the provider's name."""
        return self._name

    def online_service(self) -> Service | None:
        """The online service that gets the prompts, or ``None`` if they stay on this computer."""
        return None

    @abstractmethod
    def generate(self, prompt: Prompt, params: GenerationParams) -> ModelResponse:
        """
        Generate a response from the AI model.

        Args:
            prompt: The assembled prompt with messages, tools, and context.
            params: Generation parameters (temperature, max_tokens, etc.).

        Returns:
            ModelResponse containing text and/or tool calls.

        Raises:
            ProviderError: If generation fails.
        """
        ...

    @abstractmethod
    def get_context_window(self) -> int:
        """
        Return the context window size for this provider/model.

        Returns:
            Maximum number of tokens the model can accept.
        """
        ...

    @abstractmethod
    def health_check(self) -> ProviderStatus:
        """
        Check if the provider is available and healthy.

        Returns:
            ProviderStatus indicating health.
        """
        ...

    @abstractmethod
    def get_model_info(self) -> dict[str, Any]:
        """
        Return information about the current model.

        Returns:
            Dictionary with model details (name, version, capabilities, etc.).
        """
        ...


class ProviderError(Exception):
    """Base exception for provider-related errors."""

    def __init__(self, message: str, provider: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.provider = provider
        self.retryable = retryable


class ProviderTimeoutError(ProviderError):
    """Raised when a provider request times out."""

    def __init__(self, message: str, provider: str) -> None:
        super().__init__(message, provider, retryable=True)


class ProviderRateLimitError(ProviderError):
    """Raised when a provider rate limit is exceeded."""

    def __init__(self, message: str, provider: str, retry_after: float | None = None) -> None:
        super().__init__(message, provider, retryable=True)
        self.retry_after = retry_after


class ProviderAuthError(ProviderError):
    """Raised when authentication with a provider fails."""

    def __init__(self, message: str, provider: str) -> None:
        super().__init__(message, provider, retryable=False)


class ProviderUnavailableError(ProviderError):
    """Raised when a provider is completely unavailable."""

    def __init__(self, message: str, provider: str) -> None:
        super().__init__(message, provider, retryable=True)
