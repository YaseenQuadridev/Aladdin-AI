"""
Unit tests for Configuration management.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
import yaml

from aladdin.config import (
    DEFAULT_CONFIG,
    AppConfig,
    MemoryConfig,
    ProviderConfig,
    get_config,
    load_config,
    reset_config,
)


class TestConfigModels:
    """Tests for configuration Pydantic models."""

    def test_default_config(self):
        """Test default configuration values."""
        config = DEFAULT_CONFIG

        assert config.app.name == "Aladdin"
        assert config.app.log_level == "INFO"
        assert config.interface.type == "cli"
        assert config.providers.primary.name == "mock"
        assert config.memory.context_window == 4096
        assert config.memory.max_history_turns == 20

    def test_app_config_validation(self):
        """Test AppConfig validation."""
        config = AppConfig(name="Test", log_level="DEBUG")
        assert config.name == "Test"
        assert config.log_level == "DEBUG"

    def test_memory_config_validation(self):
        """Test MemoryConfig validation."""
        config = MemoryConfig(context_window=8192, max_history_turns=50)
        assert config.context_window == 8192
        assert config.max_history_turns == 50

    def test_provider_config_validation(self):
        """Test ProviderConfig validation."""
        config = ProviderConfig(
            name="openai",
            model="gpt-4o",
            timeout=60,
            max_retries=5,
            base_url="https://api.openai.com/v1",
        )
        assert config.name == "openai"
        assert config.model == "gpt-4o"
        assert config.timeout == 60
        assert config.base_url == "https://api.openai.com/v1"


class TestConfigLoading:
    """Tests for configuration loading."""

    def test_load_default_config(self):
        """Test loading default configuration when no file exists."""
        reset_config()
        config = load_config(Path("/nonexistent/path.yaml"))

        assert config.app.name == "Aladdin"
        assert config.providers.primary.name == "mock"

    def test_load_config_from_file(self):
        """Test loading configuration from YAML file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({
                "app": {"name": "CustomAladdin", "log_level": "DEBUG"},
                "memory": {"context_window": 8192, "max_history_turns": 50},
                "providers": {
                    "primary": {"name": "custom", "model": "custom-model", "timeout": 60}
                }
            }, f)
            config_path = Path(f.name)

        try:
            reset_config()
            config = load_config(config_path)

            assert config.app.name == "CustomAladdin"
            assert config.app.log_level == "DEBUG"
            assert config.memory.context_window == 8192
            assert config.memory.max_history_turns == 50
            assert config.providers.primary.name == "custom"
            assert config.providers.primary.model == "custom-model"
            assert config.providers.primary.timeout == 60
        finally:
            config_path.unlink()

    def test_load_config_partial_override(self):
        """Test that config file partially overrides defaults."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({
                "app": {"log_level": "WARNING"},
                # Other sections use defaults
            }, f)
            config_path = Path(f.name)

        try:
            reset_config()
            config = load_config(config_path)

            assert config.app.log_level == "WARNING"
            # Other values should be defaults
            assert config.app.name == "Aladdin"
            assert config.memory.context_window == 4096
        finally:
            config_path.unlink()

    def test_load_config_expands_tilde(self):
        """Test that data_dir expands tilde."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({
                "app": {"data_dir": "~/.custom_aladdin"},
            }, f)
            config_path = Path(f.name)

        try:
            reset_config()
            config = load_config(config_path)

            assert "~" not in config.app.data_dir
            assert config.app.data_dir.endswith(".custom_aladdin")
        finally:
            config_path.unlink()


class TestEnvironmentVariables:
    """Tests for environment variable configuration."""

    def test_env_var_override(self):
        """Test that environment variables override config file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({
                "app": {"log_level": "INFO"},
            }, f)
            config_path = Path(f.name)

        try:
            # Set environment variable (using __ as separator)
            os.environ["ALADDIN_APP__LOG_LEVEL"] = "DEBUG"
            reset_config()
            config = load_config(config_path)

            assert config.app.log_level == "DEBUG"
        finally:
            config_path.unlink()
            os.environ.pop("ALADDIN_APP__LOG_LEVEL", None)

    def test_env_var_nested_override(self):
        """Test nested environment variable override."""
        os.environ["ALADDIN_MEMORY__MAX_HISTORY_TURNS"] = "100"
        try:
            reset_config()
            config = load_config(Path("/nonexistent.yaml"))
            assert config.memory.max_history_turns == 100
        finally:
            os.environ.pop("ALADDIN_MEMORY__MAX_HISTORY_TURNS", None)

    def test_env_var_list_parsing(self):
        """Test comma-separated list parsing."""
        os.environ["ALADDIN_TOOLS__SHELL__BLOCKED_COMMANDS"] = "rm,format,dd,shutdown"
        try:
            reset_config()
            config = load_config(Path("/nonexistent.yaml"))
            assert config.tools.shell["blocked_commands"] == ["rm", "format", "dd", "shutdown"]
        finally:
            os.environ.pop("ALADDIN_TOOLS__SHELL__BLOCKED_COMMANDS", None)

    def test_env_var_boolean_parsing(self):
        """Test boolean parsing from environment."""
        os.environ["ALADDIN_KNOWLEDGE__ENABLED"] = "false"
        try:
            reset_config()
            config = load_config(Path("/nonexistent.yaml"))
            assert config.knowledge.enabled is False
        finally:
            os.environ.pop("ALADDIN_KNOWLEDGE__ENABLED", None)


class TestGlobalConfig:
    """Tests for global configuration singleton."""

    def test_get_config_returns_same_instance(self):
        """Test that get_config returns the same instance."""
        reset_config()
        config1 = get_config()
        config2 = get_config()
        assert config1 is config2

    def test_reset_config_creates_new_instance(self):
        """Test that reset_config creates a new instance."""
        reset_config()
        config1 = get_config()
        reset_config()
        config2 = get_config()
        assert config1 is not config2


class TestConfigPriority:
    """Tests for configuration priority order."""

    def test_priority_env_over_file(self):
        """Test env vars have priority over config file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({
                "app": {"log_level": "INFO"},
            }, f)
            config_path = Path(f.name)

        try:
            os.environ["ALADDIN_APP__LOG_LEVEL"] = "DEBUG"
            reset_config()
            config = load_config(config_path)
            assert config.app.log_level == "DEBUG"
        finally:
            config_path.unlink()
            os.environ.pop("ALADDIN_APP__LOG_LEVEL", None)

    def test_priority_file_over_default(self):
        """Test config file has priority over defaults."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({
                "app": {"name": "FromFile"},
            }, f)
            config_path = Path(f.name)

        try:
            reset_config()
            config = load_config(config_path)
            assert config.app.name == "FromFile"
        finally:
            config_path.unlink()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
