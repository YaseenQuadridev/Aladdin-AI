"""
Tests for the personality module (Stage 1).
"""

from __future__ import annotations

import inspect
import tempfile
from pathlib import Path

import pytest

# Import for provider independence test
import aladdin.personality.config as personality_config_module
from aladdin.core import AladdinCore
from aladdin.personality import (
    Boundaries,
    DisagreementConfig,
    PersonalityConfig,
    ToneRules,
    UncertaintyConfig,
    load_personality,
)

# Constants for tests
DEFAULT_TRAIT_COUNT = 8
MIN_PROMPT_LENGTH = 100


class TestPersonalityConfig:
    """Test PersonalityConfig creation and defaults."""

    REQUIRED_TRAITS = {
        "trustworthy",
        "supportive",
        "intelligent",
        "adaptive",
        "disagreement_capable",
        "non_manipulative",
        "uncertainty_transparent",
        "protective",
    }

    def test_default_personality_creation(self):
        """Test that default personality config can be created."""
        config = PersonalityConfig()
        assert isinstance(config, PersonalityConfig)
        assert len(config.traits) == DEFAULT_TRAIT_COUNT

    def test_default_traits_complete(self):
        """Test that all required traits are present."""
        config = PersonalityConfig()
        assert set(config.traits) == self.REQUIRED_TRAITS

    def test_default_tone_rules(self):
        """Test default tone rules are present."""
        config = PersonalityConfig()
        assert isinstance(config.tone_rules, ToneRules)
        assert config.tone_rules.normal_conversation
        assert config.tone_rules.teaching
        assert config.tone_rules.serious_issue
        assert config.tone_rules.accountability
        assert config.tone_rules.celebration

    def test_default_boundaries(self):
        """Test default boundaries are all True."""
        config = PersonalityConfig()
        assert isinstance(config.boundaries, Boundaries)
        assert config.boundaries.never_override_user_decisions is True
        assert config.boundaries.never_access_unauthorized_data is True
        assert config.boundaries.never_pretend_to_be_human is True
        assert config.boundaries.never_make_psychological_diagnoses is True
        assert config.boundaries.never_silently_escalate_permissions is True
        assert config.boundaries.never_manipulate_user is True

    def test_default_disagreement_config(self):
        """Test default disagreement configuration."""
        config = PersonalityConfig()
        assert isinstance(config.disagreement, DisagreementConfig)
        assert config.disagreement.enabled is True
        assert "confirm" in config.disagreement.triggers["tool_classification"]
        assert "dangerous" in config.disagreement.triggers["tool_classification"]
        assert "delete" in config.disagreement.triggers["keywords"]
        assert "quit" in config.disagreement.triggers["keywords"]

    def test_default_uncertainty_config(self):
        """Test default uncertainty configuration."""
        config = PersonalityConfig()
        assert isinstance(config.uncertainty, UncertaintyConfig)
        assert config.uncertainty.communicate_explicitly is True
        assert "known_fact" in config.uncertainty.distinguish
        assert "retrieved_evidence" in config.uncertainty.distinguish
        assert "model_inference" in config.uncertainty.distinguish
        assert "uncertain" in config.uncertainty.distinguish
        assert "speculative" in config.uncertainty.distinguish


class TestPersonalityYAMLLoading:
    """Test loading personality from YAML files."""

    def test_load_default_personality(self):
        """Test loading the default personality YAML file."""
        config = load_personality()
        assert isinstance(config, PersonalityConfig)
        assert len(config.traits) == DEFAULT_TRAIT_COUNT

    def test_load_custom_personality_file(self):
        """Test loading a custom personality YAML file."""
        custom_yaml = """
traits:
  - trustworthy
  - supportive
tone_rules:
  normal_conversation: "custom tone"
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write(custom_yaml)
            temp_path = f.name

        try:
            config = load_personality(temp_path)
            assert isinstance(config, PersonalityConfig)
            assert config.traits == ["trustworthy", "supportive"]
            assert config.tone_rules.normal_conversation == "custom tone"
            # Other fields should have defaults
            assert config.tone_rules.teaching == ToneRules().teaching
        finally:
            Path(temp_path).unlink()

    def test_load_invalid_yaml_rejected(self):
        """Test that invalid YAML raises clear error."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write("invalid: yaml: [")
            temp_path = f.name

        try:
            with pytest.raises(Exception) as exc_info:
                load_personality(temp_path)
            error_msg = str(exc_info.value)
            assert "Personality config not found" in error_msg or "yaml" in error_msg.lower()
        finally:
            Path(temp_path).unlink()

    def test_load_nonexistent_file_rejected(self):
        """Test that nonexistent file raises clear error."""
        with pytest.raises(FileNotFoundError) as exc_info:
            load_personality("/nonexistent/path.yaml")
        assert "Personality config not found" in str(exc_info.value)


class TestPersonalityFormatting:
    """Test deterministic system prompt formatting."""

    def test_format_system_prompt_deterministic(self):
        """Test that formatting is deterministic."""
        config = PersonalityConfig()
        prompt1 = config.format_system_prompt()
        prompt2 = config.format_system_prompt()
        assert prompt1 == prompt2

    def test_format_contains_required_traits(self):
        """Test that formatted prompt contains required traits."""
        config = PersonalityConfig()
        prompt = config.format_system_prompt()
        for trait in ["trustworthy", "supportive", "intelligent", "adaptive"]:
            assert trait in prompt

    def test_format_contains_boundaries(self):
        """Test that formatted prompt contains boundaries."""
        config = PersonalityConfig()
        prompt = config.format_system_prompt()
        assert "You must NEVER:" in prompt
        assert "override the user's final decisions" in prompt
        assert "pretend to be human" in prompt

    def test_format_contains_tone_rules(self):
        """Test that formatted prompt contains tone rules."""
        config = PersonalityConfig()
        prompt = config.format_system_prompt()
        assert "Adapt your tone to context:" in prompt
        assert "normal conversation" in prompt
        assert "teaching" in prompt

    def test_format_contains_disagreement_behavior(self):
        """Test that formatted prompt contains disagreement behavior."""
        config = PersonalityConfig()
        prompt = config.format_system_prompt()
        assert "For consequential requests, you should:" in prompt
        assert "identify risk" in prompt
        assert "advise" in prompt
        assert "request confirmation" in prompt

    def test_format_contains_uncertainty_rules(self):
        """Test that formatted prompt contains uncertainty communication rules."""
        config = PersonalityConfig()
        prompt = config.format_system_prompt()
        assert "Always communicate uncertainty explicitly" in prompt
        assert "known fact" in prompt
        assert "retrieved evidence" in prompt
        assert "model inference" in prompt


class TestPersonalityProviderAgnostic:
    """Test that personality has no provider-specific dependencies."""

    def test_no_provider_imports(self):
        """Test that personality module doesn't import provider code."""
        source = inspect.getsource(personality_config_module)
        # More practical: verify no import of provider classes
        assert "BaseProvider" not in source
        assert "MockProvider" not in source

    def test_personality_works_without_provider(self):
        """Test personality can be used without any provider."""
        config = PersonalityConfig()
        prompt = config.format_system_prompt()
        assert len(prompt) > MIN_PROMPT_LENGTH  # Substantial prompt generated


class TestPersonalityIntegration:
    """Test personality integration with core (basic)."""

    def test_core_can_load_personality(self):
        """Test that core can accept personality config."""
        personality = PersonalityConfig()
        # Should not raise
        core = AladdinCore(personality=personality)
        assert core.personality is personality

    def test_core_loads_default_personality(self):
        """Test that core loads default personality when none provided."""
        core = AladdinCore()
        assert core.personality is not None
        assert isinstance(core.personality, PersonalityConfig)
        assert len(core.personality.traits) == DEFAULT_TRAIT_COUNT
