"""
Configuration management for Aladdin AI.

Loads configuration from multiple sources with priority:
1. Environment variables (highest priority, for secrets)
2. User config file (~/.aladdin/config.yaml)
3. Default configuration (embedded)
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator


class AppConfig(BaseModel):
    """Application-level configuration."""

    name: str = "Aladdin"
    version: str = "0.1.0"
    log_level: str = "INFO"
    log_retention_days: int = 30
    data_dir: str = "~/.aladdin"


class InterfaceConfig(BaseModel):
    """Interface configuration."""

    type: str = "cli"
    command_prefix: str = "/"


class ProviderConfig(BaseModel):
    """Single provider configuration."""

    name: str
    model: str = "default"
    timeout: int = 30
    max_retries: int = 3
    base_url: str | None = None
    api_key_secret: str | None = None
    # Used by Ollama only. More context needs more memory, and thinking more time.
    context_window: int = Field(default=8192, ge=2048)
    # The owner prefers right answers to fast ones. Empty: only for questions with numbers.
    thinking: bool | None = True
    threads: int | None = Field(default=None, ge=1)  # processor cores to use
    extra: dict[str, Any] = Field(default_factory=dict)


class ProvidersConfig(BaseModel):
    """AI provider configuration."""

    primary: ProviderConfig = Field(
        default_factory=lambda: ProviderConfig(name="mock", model="test")
    )
    fallback: list[ProviderConfig] = Field(default_factory=list)


class MemoryConfig(BaseModel):
    """Memory configuration."""

    context_window: int = 4096
    max_history_turns: int = Field(default=20, ge=1)
    summarize_after: int = 10


class KnowledgeConfig(BaseModel):
    """Knowledge base configuration."""

    enabled: bool = True
    search_type: str = "keyword"
    max_passages: int = 5


class ToolConfig(BaseModel):
    """Tool configuration."""

    enabled: bool = True
    max_iterations: int = 10
    web_search: dict[str, Any] = Field(default_factory=lambda: {"provider": "duckduckgo"})
    shell: dict[str, Any] = Field(default_factory=lambda: {"allowed_commands": [], "blocked_commands": ["rm", "format", "fdisk", "dd"]})
    file_access: dict[str, Any] = Field(default_factory=lambda: {"workspace_dir": "~/.aladdin/workspace", "allow_outside_workspace": False})


class PermissionsConfig(BaseModel):
    """Permissions configuration."""

    default_level: str = "confirm"
    session_approvals: bool = True


class SecurityConfig(BaseModel):
    """Security configuration."""

    audit_log: bool = True
    redact_secrets: bool = True


class ControlConfig(BaseModel):
    """The model that chooses the steps of ``/do``. It must run in Ollama on this computer.

    Of the installed ones, this chose best: 23 of 27 made-up screens, against 9 to 10 for the
    chat model. If it is missing, the chat model is used.
    """

    model: str = "qwen2.5:7b"


class Config(BaseModel):
    """Main configuration container."""

    app: AppConfig = Field(default_factory=AppConfig)
    interface: InterfaceConfig = Field(default_factory=InterfaceConfig)
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    knowledge: KnowledgeConfig = Field(default_factory=KnowledgeConfig)
    tools: ToolConfig = Field(default_factory=ToolConfig)
    permissions: PermissionsConfig = Field(default_factory=PermissionsConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    control: ControlConfig = Field(default_factory=ControlConfig)

    @field_validator("app", mode="before")
    @classmethod
    def expand_data_dir(cls, v: Any) -> Any:
        if isinstance(v, dict) and "data_dir" in v:
            v["data_dir"] = os.path.expanduser(v["data_dir"])
        return v


# Default configuration (embedded)
DEFAULT_CONFIG = Config()


def load_config(config_path: Path | None = None) -> Config:
    """
    Load configuration from file and environment.

    Priority order (highest to lowest):
    1. Environment variables (ALADDIN_*)
    2. User config file
    3. Default configuration
    """
    config_data = DEFAULT_CONFIG.model_dump()

    # 1. Load from user config file
    if config_path is None:
        config_path = Path(os.path.expanduser("~/.aladdin/config.yaml"))

    if config_path.exists():
        with open(config_path) as f:
            file_config = yaml.safe_load(f) or {}
        _deep_merge(config_data, file_config)

    # 2. Load from environment variables
    env_config = _load_from_env()
    _deep_merge(config_data, env_config)

    return Config(**config_data)


def _load_from_env() -> dict[str, Any]:
    """Load configuration from ALADDIN_* environment variables.

    Uses double underscore (__) as namespace separator:
    ALADDIN_APP__LOG_LEVEL -> app.log_level
    ALADDIN_MEMORY__MAX_HISTORY_TURNS -> memory.max_history_turns
    ALADDIN_TOOLS__SHELL__BLOCKED_COMMANDS -> tools.shell.blocked_commands
    """
    config = {}
    prefix = "ALADDIN_"
    for key, value in os.environ.items():
        if key.startswith(prefix):
            # Convert ALADDIN_APP__LOG_LEVEL -> ["app", "log_level"]
            path_str = key[len(prefix):].lower()
            path = path_str.split("__")
            _set_nested(config, path, _parse_value(value))
    return config


def _parse_value(value: str) -> Any:
    """Parse a string value to appropriate type."""
    # Boolean
    if value.lower() in ("true", "false"):
        return value.lower() == "true"
    # Integer
    try:
        return int(value)
    except ValueError:
        pass
    # Float
    try:
        return float(value)
    except ValueError:
        pass
    # List (comma-separated)
    if "," in value:
        return [v.strip() for v in value.split(",")]
    return value


def _set_nested(d: dict, path: list[str], value: Any) -> None:
    """Set a nested dictionary value by path."""
    for key in path[:-1]:
        d = d.setdefault(key, {})
    d[path[-1]] = value


def _deep_merge(base: dict, override: dict) -> None:
    """Deep merge override into base."""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def get_config() -> Config:
    """Get the global configuration instance (lazy-loaded)."""
    global _config_instance
    if _config_instance is None:
        _config_instance = load_config()
    return _config_instance


def reset_config() -> None:
    """Reset the global configuration (mainly for testing)."""
    global _config_instance
    _config_instance = None


_config_instance: Config | None = None
