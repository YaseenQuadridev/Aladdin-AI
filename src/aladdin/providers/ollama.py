"""Ollama through its own interface, which allows settings the shared one does not.

Measured on the owner's laptop (see PERFORMANCE-RECORD.md), these matter:

- ``num_ctx``: without it Ollama reserved memory for 40,960 tokens, over 6 GB.
- ``think``: hidden thinking takes most of the time of an answer, and gives more right
  answers. The owner chose right answers on 2026-12-31, so it is on by default.
- ``num_thread``: Ollama used 4 of the 8 equal cores.
- streaming: the first words show at once, and a cancelled answer stops being computed.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
from collections.abc import Callable
from typing import Any

from aladdin.models import GenerationParams, Message, ModelResponse, Prompt, ToolCall
from aladdin.providers.base import ProviderError
from aladdin.providers.local import LocalProvider
from aladdin.runtime.outbound import OutboundGate

DEFAULT_CONTEXT = 8192
# Digits, or a sum written in words, such as "seven times eight".
_NUMBERS = re.compile(
    r"\d|\bhow (many|much|old|long|far)\b|\b(percent|calculat|multipl|subtract|divid)"
    r"|\b(times|plus|minus|sum|average|half|twice|double|triple|dozen|prime)\b",
    re.IGNORECASE,
)


def _best_threads() -> int | None:
    """All cores on an ARM laptop, where they are alike. Elsewhere Ollama decides."""
    if os.name != "nt":
        return None
    try:
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.IsWow64Process2.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        process, machine = ctypes.c_ushort(), ctypes.c_ushort()
        # Python itself may run translated, so it cannot be asked.
        if kernel.IsWow64Process2(
            kernel.GetCurrentProcess(), ctypes.byref(process), ctypes.byref(machine)
        ) and machine.value == 0xAA64:
            return os.cpu_count()
    except (AttributeError, OSError):
        pass  # an older Windows cannot tell, so Ollama decides
    return None


class OllamaProvider(LocalProvider):
    _path = "/api/chat"
    # A repeated request would only do the same slow work again on this computer.
    _repeat_after_timeout = False

    def __init__(self, config: dict[str, Any], gate: OutboundGate | None = None) -> None:
        super().__init__(config, gate)
        self._base_url = self._base_url.rstrip("/").removesuffix("/v1")
        self._context = int(config.get("context_window") or DEFAULT_CONTEXT)
        self._thinking: bool | None = config.get("thinking", True)  # None: only for numbers
        self._threads = config.get("threads") or _best_threads()
        self._can_think = True  # until the model says otherwise

    def get_context_window(self) -> int:
        return self._context

    def get_model_info(self) -> dict[str, Any]:
        return {**super().get_model_info(), "context_window": self._context}

    def has_model(self, model: str) -> bool:
        """Whether Ollama has this model on this computer."""
        try:
            answer = self._client.get(f"{self._base_url}/v1/models", timeout=5.0)
            return any(entry["id"] == model for entry in answer.json()["data"] or [])
        except Exception:
            return False

    def prepare(self, prompt: Prompt) -> None:
        """Load the model and let it read the fixed rules, before the first question.

        Sends nothing the owner typed. A failure does not matter: the first question then
        does the same work, and reports what is wrong.
        """
        try:
            self._client.post(
                f"{self._base_url}{self._path}",
                json={**self._payload(prompt, GenerationParams(max_tokens=1)), "stream": False},
                timeout=60.0,
            )
        except Exception:
            pass  # the first question reports the problem

    def _payload(self, prompt: Prompt, params: GenerationParams) -> dict[str, Any]:
        payload = {
            "model": self._model,
            "messages": self._messages(prompt),
            "stream": True,
            "think": self._should_think(prompt),
            "options": {
                "num_ctx": self._context,
                "num_predict": params.max_tokens,
                "temperature": params.temperature,
            },
        }
        if self._threads:
            payload["options"]["num_thread"] = self._threads
        if "schema" in prompt.metadata:
            payload["format"] = prompt.metadata["schema"]  # the answer must have this form
        if prompt.available_tools:
            payload["tools"] = prompt.available_tools
        return payload

    def _should_think(self, prompt: Prompt) -> bool:
        if not self._can_think:
            return False
        chosen = prompt.metadata.get("thinking", self._thinking)
        if chosen is not None:
            return chosen
        asked = [message.content for message in prompt.messages if message.role == "user"]
        return bool(asked and _NUMBERS.search(asked[-1]))

    @staticmethod
    def _message(message: Message) -> dict[str, Any]:
        entry: dict[str, Any] = {"role": message.role, "content": message.content}
        if message.role == "tool":
            entry["tool_name"] = message.metadata.get("tool", "")
        if message.tool_calls:
            entry["tool_calls"] = [
                {"function": {"name": call.name, "arguments": call.arguments}}
                for call in message.tool_calls
            ]
        return entry

    def _send(
        self, url: str, payload: dict[str, Any], options: dict[str, Any],
        check: Callable[[], None], on_text: Callable[[str], None] | None,
    ) -> dict[str, Any]:
        with self._client.stream("POST", url, json=payload, **options) as response:
            if not self._refuses_thinking(response, payload):
                return self._collect(response, check, on_text)
        self._can_think = False
        return self._send(url, {**payload, "think": False}, options, check, on_text)

    @staticmethod
    def _refuses_thinking(response: Any, payload: dict[str, Any]) -> bool:
        """Many models cannot think. Ollama answers those with an error instead."""
        if response.status_code == 400 and payload["think"]:
            response.read()
            if "does not support thinking" in response.text:
                return True
        response.raise_for_status()
        return False

    def _collect(
        self, response: Any, check: Callable[[], None], on_text: Callable[[str], None] | None
    ) -> dict[str, Any]:
        """Collect the pieces of one answer. The time limit counts from piece to piece."""
        text: list[str] = []
        calls: list[Any] = []
        for line in response.iter_lines():
            if not line.strip():
                continue
            piece = json.loads(line)
            if "error" in piece:
                raise ProviderError("The local model reported an error", self.name, True)
            check()  # leaving this block also makes Ollama stop
            message = piece.get("message") or {}
            calls += message.get("tool_calls") or []
            if content := message.get("content"):
                text.append(content)
                if on_text:
                    on_text(content)
            if piece.get("done"):
                return {**piece, "message": {"content": "".join(text), "tool_calls": calls}}
        raise ProviderError("The answer ended too early", self.name, retryable=True)

    def _read(self, data: dict[str, Any]) -> ModelResponse:
        message = data["message"]
        try:
            calls = [
                ToolCall(name=c["function"]["name"], arguments=c["function"]["arguments"])
                for c in message["tool_calls"]
            ]
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError(
                f"Malformed tool-call in response from '{self.name}'", self.name, retryable=True
            ) from error
        if data.get("done_reason") == "length" and not message["content"].strip() and not calls:
            raise ProviderError("The model thought too long and gave no answer", self.name, False)
        return ModelResponse(
            text=message["content"],
            tool_calls=calls,
            usage={
                "prompt_tokens": int(data.get("prompt_eval_count") or 0),
                "completion_tokens": int(data.get("eval_count") or 0),
            },
            model=data.get("model", self._model),
            provider=self.name,
            cut_off=data.get("done_reason") == "length",
        )
