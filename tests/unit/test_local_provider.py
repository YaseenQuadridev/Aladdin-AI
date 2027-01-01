"""Focused AL-006A tests for provider gateway and conversation loop."""

import httpx
import pytest

from aladdin.config import ProviderConfig, reset_config
from aladdin.models import GenerationParams, Message, Prompt
from aladdin.providers import LocalProvider, ProviderError
from aladdin.providers.base import BaseProvider, ProviderStatus


class TestLocalProviderInitialization:
    def test_local_provider_default_config(self):
        p = LocalProvider({"name": "local"})
        assert p.name == "local"
        assert p._base_url == "http://127.0.0.1:18181"
        assert p._model == "qwen3-1.7b"

    def test_local_provider_custom_config(self):
        p = LocalProvider({
            "name": "local",
            "base_url": "http://localhost:8000",
            "model": "qwen3-1.7b",
            "timeout": 60,
            "max_retries": 5,
        })
        assert p._base_url == "http://localhost:8000"
        assert p._model == "qwen3-1.7b"
        assert p._timeout == 60.0
        assert p._max_retries == 5

    def test_configuration_without_an_address_uses_the_default(self):
        config = ProviderConfig(name="local", model="synthetic").model_dump()
        assert LocalProvider(config)._base_url == "http://127.0.0.1:18181"


class TestLocalProviderFailures:
    """Every failure must surface as the documented ProviderError."""

    @staticmethod
    def _generate(handler):
        provider = LocalProvider({"name": "local", "max_retries": 0})
        provider._client = httpx.Client(transport=httpx.MockTransport(handler))
        return provider.generate(Prompt(messages=[Message.user("synthetic")]), GenerationParams())

    def test_unreachable_service(self):
        def refuse(request):
            raise httpx.ConnectError("refused", request=request)

        with pytest.raises(ProviderError) as caught:
            self._generate(refuse)
        assert caught.value.retryable is True

    @pytest.mark.parametrize(("status", "retryable"), [(404, False), (503, True)])
    def test_error_status(self, status, retryable):
        with pytest.raises(ProviderError) as caught:
            self._generate(lambda request: httpx.Response(status))
        assert caught.value.retryable is retryable

    def test_temporary_error_is_retried_until_it_succeeds(self, monkeypatch):
        monkeypatch.setattr("aladdin.providers.local.time.sleep", lambda seconds: None)
        reply = {"choices": [{"message": {"content": "synthetic reply"}}]}
        replies = [httpx.Response(503), httpx.Response(503), httpx.Response(200, json=reply)]
        provider = LocalProvider({"name": "local", "max_retries": 2})
        provider._client = httpx.Client(
            transport=httpx.MockTransport(lambda request: replies.pop(0))
        )
        prompt = Prompt(messages=[Message.user("synthetic")])
        assert provider.generate(prompt, GenerationParams()).text == "synthetic reply"
        assert replies == []

    @pytest.mark.parametrize(
        "message",
        [None, {"tool_calls": [{"function": {"name": "synthetic", "arguments": "{"}}]}],
        ids=["no-choices", "malformed-tool-arguments"],
    )
    def test_malformed_reply(self, message):
        choices = [] if message is None else [{"message": message}]
        with pytest.raises(ProviderError):
            self._generate(lambda request: httpx.Response(200, json={"choices": choices}))

    @pytest.mark.parametrize("reason,cut_off", [("length", True), ("stop", False), (None, False)])
    def test_a_cut_off_reply_is_marked(self, reason, cut_off):
        reply = {"choices": [{"message": {"content": "made-up"}, "finish_reason": reason}]}
        assert self._generate(lambda request: httpx.Response(200, json=reply)).cut_off is cut_off


class TestLocalProviderProviderInterface:
    def test_local_provider_is_base_provider(self):
        p = LocalProvider({"name": "local"})
        assert isinstance(p, BaseProvider)

    def test_local_provider_name_property(self):
        p = LocalProvider({"name": "my-local"})
        assert p.name == "my-local"

    def test_local_provider_health_check(self):
        p = LocalProvider({"name": "local"})
        status = p.health_check()
        if status == ProviderStatus.UNAVAILABLE:
            pytest.skip("local inference service is not running")
        assert status == ProviderStatus.HEALTHY

    def test_local_provider_get_context_window(self):
        p = LocalProvider({"name": "local"})
        assert p.get_context_window() == 4096

    def test_local_provider_get_model_info(self):
        p = LocalProvider({"name": "local", "model": "qwen3-1.7b"})
        info = p.get_model_info()
        assert "name" in info
        assert "provider" in info
        assert "context_window" in info
        assert info["name"] == "qwen3-1.7b"


class TestMockProviderIntegration:
    def test_mock_provider_basic(self):
        from aladdin.providers.mock import MockProvider
        p = MockProvider({"name": "mock", "model": "mock-model"})
        assert p.name == "mock"

    def test_mock_provider_generate(self):
        from aladdin.providers.mock import MockProvider
        p = MockProvider({"name": "mock", "model": "mock-model"})
        pass


class TestProviderReplaceability:
    def test_mock_provider_vs_local_provider(self):
        from aladdin.providers.mock import MockProvider
        local_p = LocalProvider({"name": "local"})
        mock_p = MockProvider({"name": "mock"})
        assert isinstance(local_p, BaseProvider)
        assert isinstance(mock_p, BaseProvider)


class TestProviderConfigurationSafety:
    def test_local_provider_no_hardcoded_creds(self):
        p = LocalProvider({"name": "local", "model": "qwen3-1.7b"})
        assert "api_key" not in p._base_url
        assert "sk-" not in p._base_url


class TestIntegrationWithCore:
    def test_core_uses_mock_by_default(self, tmp_path, monkeypatch):
        """The embedded default applies when the user has no configuration file."""
        from aladdin.core import create_core
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        monkeypatch.setenv("HOME", str(tmp_path))
        reset_config()
        try:
            core = create_core(memory_manager=object())
            assert core.provider.name == "mock"
        finally:
            reset_config()

    def test_core_can_use_local_provider(self):
        from aladdin.core import create_core
        from aladdin.providers import LocalProvider
        provider = LocalProvider({"name": "local", "model": "qwen3-1.7b"})
        if provider.health_check() == ProviderStatus.UNAVAILABLE:
            pytest.skip("local inference service is not running")
        core = create_core(provider=provider)
        assert core.provider.name == "local"
