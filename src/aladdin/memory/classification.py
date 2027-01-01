"""Memory access classification per TR-MEM-003 and PRD-ID-002.

These categories define default classifications for memories stored by Aladdin.
They are NOT approved final decisions — they are proposed starting categories
for research and discussion. The LLM must never grant itself access to protected
memories. Authorization must be enforced by application-controlled code.

Classification levels:
  M0 — General preferences. Default access. No authentication required.
  M1 — Personal information, goals, projects. Basic access. Owner identity
       recommended but not required for ordinary access.
  M2 — Sensitive personal information, habits, struggles. Step-up authentication
       required for retrieval. Access denied without step-up.
  M3 — Highly sensitive personal history, psychological observations, confidential
       information. Strong authentication required. Access denied without step-up.

Default classifications (proposed, not approved):
  preference:key -> M0 by default
  session memory -> M1 by default
  preference:key with sensitive keywords -> M2 by default
  N/A -> M3 by default (explicit user designation required)

Who can access:
  M0: Any user communicating with Aladdin
  M1: Authenticated owner session recommended
  M2: Step-up authenticated owner only
  M3: Strongly authenticated owner only

Whether memory retrieval can combine categories:
  No — the highest-access-category wins. If any part of a combined retrieval
  involves M2 or M3, step-up authentication is required for the entire result.

Whether the user can change classifications:
  The user can reclassify memories by explicitly storing them with a different
  source or by using correction operations. The system respects user intent but
  enforcement follows the classification rules.

Do not allow the LLM to grant itself access to protected memories.
Authorization must be enforced by application-controlled code.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass
class MemoryCategory:
    """Represents a memory access classification category."""
    level: str  # "M0", "M1", "M2", or "M3"
    description: str
    auth_required: str  # "none", "owner", "step_up", "strong"

    def __str__(self) -> str:
        return self.level


# Predefined memory categories per TR-MEM-003
M0 = MemoryCategory(level="M0", description="General preferences",
                    auth_required="none")
M1 = MemoryCategory(level="M1", description="Personal information, goals and projects",
                    auth_required="owner")
M2 = MemoryCategory(level="M2", description="Sensitive personal information, habits and struggles",
                    auth_required="step_up")
M3 = MemoryCategory(level="M3", description="Highly sensitive personal history, psychological observations and confidential information",
                    auth_required="strong")

# Category lookup by proposed default
# preference keys default to M0; session memories default to M1
CATEGORY_DEFAULT: dict[str, MemoryCategory] = {
    "general": M0,
    "session": M1,
    "sensitive": M2,
    "highly_sensitive": M3,
}


# Word beginnings that make a memory sensitive. Compared with cleaned text, in which
# hyphens and underscores are spaces. A list like this always misses some words, so the
# owner must also see and confirm the level of every memory.
_SENSITIVE = re.compile(
    r"\b(?:"
    r"habit|struggl|psych|therap|counsel|addict|compuls|disorder|diagnos|trauma|abus|neglect"
    r"|cris[ei]s|emergenc|self ?harm|suicid|depress|anxi|bipolar|schizo|autis|adhd|ptsd|insomnia"
    r"|medic|health|conditions?\b|disease|illness|sick|symptom|cancer|tumou?r|diabet|hiv\b|aids\b"
    r"|std\b|epilep|asthma|disab|surger|hospital|doctor|clinic|prescri|pills?\b|drugs?\b|alcohol"
    r"|pregnan|miscarr|abortion|fertil|sexual|gay\b|lesbian|transgender|religio|divorc|affair\b"
    r"|arrest|convict|criminal|debts?\b|bankrupt|salary|income|loans?\b"
    r"|bank|credit card|passwords?|passcode|passphrase|pin\b|passport|aadhaar|ssn\b|social security"
    r")"
)


def _cleaned(text: str) -> str:
    """Undo spellings that look the same: wide letters, hidden characters, - and _."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return re.sub(r"[\s_\-\u2010-\u2015]+", " ", text)


def _is_unreadable(text: str) -> bool:
    """Whether it has letters of a script the English word list cannot judge."""
    return any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in text)


def get_category_for_key(key: str, source: str = "explicit", context: str = "preference") -> MemoryCategory:
    """Determine the least access category for a memory.

    Args:
        key: The memory's category and text
        source: 'explicit' or 'inferred'. Kept for callers; it does not change the result.
        context: 'preference' or 'session'. Determines the category of harmless text.

    Returns:
        M2 for sensitive text and for text the word list cannot judge, otherwise the
        default of the context. An unknown context raises ``ValueError``.
    """
    defaults = {"session": M1, "preference": M0}
    if context not in defaults:
        raise ValueError("Unknown memory context")
    text = _cleaned(key)
    if _SENSITIVE.search(text) or _is_unreadable(text):
        return M2
    return defaults[context]
