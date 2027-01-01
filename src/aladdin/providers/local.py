from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from aladdin.models import (
    GenerationParams,
    Message,
    ModelResponse,
    Prompt,
    ProviderStatus,
    ToolCall,
)
from aladdin.providers.base import (
    BaseProvider,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from aladdin.runtime.outbound import (
    ConnectError,
    ConsentRequired,
    HTTPStatusError,
    OutboundGate,
    Service,
    TimeoutException,
)
from aladdin.runtime.state import RequestCancelled


class LocalProvider(BaseProvider):
    """Local AI provider adapter for OpenAI-compatible inference endpoints.

    Supports local model inference via an OpenAI-compatible API endpoint.
    The endpoint URL, model name, and timeout are fully configurable.
    This adapter does NOT permanently select a final model or runtime.
    The configuration determines the active endpoint/model for this session,
    but any of these may be changed at any time via configuration or
    by replacing the provider instance.
    """

    _path = "/v1/chat/completions"
    _repeat_after_timeout = True

    def __init__(self, config: dict[str, Any], gate: OutboundGate | None = None) -> None:
        super().__init__(config)
        self._base_url = config.get("base_url") or "http://127.0.0.1:18181"
        self._model = config.get("model", "qwen3-1.7b")
        self._timeout = float(config.get("timeout", "30"))
        self._max_retries = int(config.get("max_retries", "3"))
        # The gate owns the network client. Without one, only this computer is reachable.
        self._gate = gate or OutboundGate()
        self._client = self._gate.client_for(self.name, self._model, self._timeout)

    def online_service(self) -> Service | None:
        return self._gate.needs_consent(self.name, self._base_url, self._model)

    def generate(self, prompt: Prompt, params: GenerationParams) -> ModelResponse:
        """Generate a response from the local OpenAI-compatible endpoint.

        Sends a chat completion request to the configured GenieX/OpenAI-compatible
        server and returns the ModelResponse.

        Args:
            prompt: The assembled prompt with messages, tools, and context.
            params: Generation parameters (temperature, max_tokens, etc.).

        Returns:
            ModelResponse containing the generated text.

        Raises:
            ProviderError: If the generation request fails.
            ProviderTimeoutError: If the request times out.
        """
        url = f"{self._base_url}{self._path}"
        payload = self._payload(prompt, params)

        retry_count = 0
        # Core's cancellation check: run before every send and after a failure.
        check = prompt.metadata.get("check", lambda: None)

        max_retries = prompt.metadata.get("max_retries", self._max_retries)
        options = {}
        if "min_timeout" in prompt.metadata:
            options["timeout"] = max(self._timeout, prompt.metadata["min_timeout"])

        while retry_count <= max_retries:
            check()
            try:
                data = self._send(
                    url, payload, options, check, prompt.metadata.get("on_text")
                )
                return self._read(data)

            except TimeoutException as e:
                check()
                retry_count += 1
                if retry_count > max_retries or not self._repeat_after_timeout:
                    raise ProviderTimeoutError(
                        "The model took too long to answer",
                        self.name,
                    ) from e
                time.sleep(0.5 * retry_count)
            except HTTPStatusError as e:
                check()
                retryable = e.response.status_code in (500, 502, 503, 504)
                if retryable and retry_count < max_retries:
                    retry_count += 1
                    time.sleep(0.5 * retry_count)
                    continue
                raise ProviderError(
                    f"Generation request failed: {str(e)}",
                    self.name,
                    retryable=retryable,
                ) from e
            except (ProviderError, ConsentRequired, RequestCancelled):
                # Re-raise ProviderError — this is a real failure, not a retry
                raise
            except ConnectError as e:
                check()
                raise ProviderUnavailableError(
                    "The model program does not answer. Is it running?", self.name
                ) from e
            except Exception as e:
                check()
                raise ProviderError(
                    f"Generation request failed: {str(e)}",
                    self.name,
                    retryable=True,
                ) from e

        # Exhausted retries
        raise ProviderTimeoutError(
            f"Generation request failed after {self._max_retries} retries",
            self.name,
        )

    def _messages(self, prompt: Prompt) -> list[dict[str, Any]]:
        messages = [self._message(message) for message in prompt.messages]
        system = {"role": "system", "content": prompt.system_instructions}
        # Core also puts them first in the conversation. Once is enough.
        if prompt.system_instructions and messages[:1] != [system]:
            messages.insert(0, system)
        return messages

    @staticmethod
    def _message(message: Message) -> dict[str, Any]:
        entry: dict[str, Any] = {"role": message.role, "content": message.content}
        if message.tool_call_id:
            entry["tool_call_id"] = message.tool_call_id
        if message.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": call.call_id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
                for call in message.tool_calls
            ]
        return entry

    def _payload(self, prompt: Prompt, params: GenerationParams) -> dict[str, Any]:
        payload = {
            "model": self._model,
            "messages": self._messages(prompt),
            "temperature": params.temperature,
            "max_tokens": params.max_tokens,
        }
        if prompt.available_tools:
            payload["tools"] = prompt.available_tools
        return payload

    def _send(
        self, url: str, payload: dict[str, Any], options: dict[str, Any],
        check: Callable[[], None], on_text: Callable[[str], None] | None,
    ) -> dict[str, Any]:
        """Send once and return the reply. This interface shows nothing before the end."""
        response = self._client.post(url, json=payload, **options)
        response.raise_for_status()
        return response.json()

    def _read(self, data: dict[str, Any]) -> ModelResponse:
        choices = data.get("choices")
        if not choices:
            raise ProviderError(
                f"Unexpected response structure from '{self.name}': no valid choices",
                self.name,
                retryable=True,
            )
        message = choices[0].get("message") or {}
        return ModelResponse(
            text=message.get("content") or "",
            tool_calls=[self._read_call(call) for call in message.get("tool_calls") or []],
            model=data.get("model", self._model),
            provider=self.name,
            cut_off=choices[0].get("finish_reason") == "length",
        )

    def _read_call(self, call: dict[str, Any]) -> ToolCall:
        try:
            function = call["function"]
            arguments = json.loads(function.get("arguments") or "{}")
            return ToolCall(function["name"], arguments, call_id=call.get("id", ""))
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError(
                f"Malformed tool-call arguments in response from '{self.name}'",
                self.name,
                retryable=True,
            ) from error

    def get_context_window(self) -> int:
        return 4096

    def health_check(self) -> ProviderStatus:
        try:
            url = f"{self._base_url}/v1/models"
            response = self._client.get(url, timeout=5.0)
            if response.status_code == 200:
                return ProviderStatus.HEALTHY
        except ConsentRequired:
            return ProviderStatus.UNKNOWN
        except Exception:
            return ProviderStatus.UNAVAILABLE
        return ProviderStatus.UNAVAILABLE

    def get_model_info(self) -> dict[str, Any]:
        return {"name": self._model, "provider": self.name, "context_window": 4096}
