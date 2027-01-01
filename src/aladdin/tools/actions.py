"""Frozen actions and the owner's rules for what each action needs.

Design sections 10.2, 10.3 and 13 (owner decision O7). Model text is untrusted
input here. No owner can be verified while OQ-013 is open, so only actions that
need no verification can ever run.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import Any


class Verification(str, Enum):
    NONE = "none"  # harmless and without private data: no question, no identity
    SESSION = "session"  # needs a verified owner session
    FRESH = "fresh"  # needs a new identity check for every action
    NEVER = "never"  # not available in the first version


# The only tools that touch no private data. Listing one here does not turn it on.
HARMLESS_TOOLS = frozenset({"get_system_info"})
_SESSION_TOOLS = frozenset(
    {"read_file", "list_directory", "write_file", "ingest_document", "web_search",
     "get_preference", "set_preference"}
)
PATH_TOOLS = frozenset({"read_file", "list_directory", "write_file", "ingest_document"})
# Their results are for the owner only and never go to a model (design 10.2).
OWNER_ONLY_RESULTS = frozenset({"read_file", "list_directory", "get_preference"})
_NEVER_TOOLS = frozenset({"execute_shell", "search_knowledge"})


def verification_for(tool_name: str) -> Verification:
    """Anything not named is treated as risky."""
    if tool_name in HARMLESS_TOOLS:
        return Verification.NONE
    if tool_name in _SESSION_TOOLS:
        return Verification.SESSION
    if tool_name in _NEVER_TOOLS:
        return Verification.NEVER
    return Verification.FRESH


@dataclass(frozen=True)
class FrozenAction:
    """One unchangeable description, used to check, show, record and run."""

    tool: str
    arguments_json: str
    workspace: str
    target: str = ""  # the real place of the file or folder, for the tools that use one
    outside: bool = False  # whether that place is outside the workspace

    @classmethod
    def freeze(
        cls,
        tool: str,
        arguments: dict[str, Any],
        workspace: str,
        target: str = "",
        outside: bool = False,
    ) -> FrozenAction:
        """Raises ``TypeError`` or ``ValueError`` for arguments that cannot be fixed."""
        if not isinstance(arguments, dict):
            raise TypeError("Arguments must be an object")
        text = json.dumps(arguments, sort_keys=True, allow_nan=False, ensure_ascii=True)
        return cls(tool, text, workspace, target, outside)

    def arguments(self) -> dict[str, Any]:
        """A new copy each time, so no holder can change the action."""
        return json.loads(self.arguments_json)

    def describe(self, purpose: str) -> str:
        """What the owner is asked about. ``repr`` keeps a name from disturbing the window."""
        if not self.target:
            return purpose
        place = "OUTSIDE the workspace" if self.outside else "inside the workspace"
        return (
            f"{purpose}\n   Exact place: {self.target!r} ({place})"
            f"\n   Workspace: {self.workspace!r}"
        )

    @property
    def fingerprint(self) -> str:
        whole = json.dumps(
            [self.tool, self.arguments_json, self.workspace, self.target, self.outside]
        )
        return hashlib.sha256(whole.encode("ascii")).hexdigest()
