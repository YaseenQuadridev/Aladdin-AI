"""AI Provider package for Aladdin AI.

Exports the provider abstraction and available implementations.
"""

from aladdin.providers.base import (
    BaseProvider,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderStatus,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from aladdin.providers.mock import MockProvider
from aladdin.providers.local import LocalProvider
from aladdin.providers.ollama import OllamaProvider

__all__ = [
    "BaseProvider",
    "ProviderError",
    "ProviderTimeoutError",
    "ProviderRateLimitError",
    "ProviderAuthError",
    "ProviderUnavailableError",
    "ProviderStatus",
    "MockProvider",
    "LocalProvider",
    "OllamaProvider",
]
