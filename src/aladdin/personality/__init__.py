"""
Personality package for Aladdin AI.

Provides the stable personality layer independent of the underlying model.
"""

from aladdin.personality.config import (
    Boundaries,
    DisagreementConfig,
    PersonalityConfig,
    ToneRules,
    UncertaintyConfig,
    load_personality,
)

__all__ = [
    "PersonalityConfig",
    "ToneRules",
    "Boundaries",
    "DisagreementConfig",
    "UncertaintyConfig",
    "load_personality",
]
