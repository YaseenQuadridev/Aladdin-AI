"""Fail-closed permission evaluation while trusted owner identity is unresolved."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from aladdin.config import Config
from aladdin.tools.actions import Verification, verification_for
from aladdin.tools.paths import PathRefused, resolve_target

if TYPE_CHECKING:
    from aladdin.tools.base import Tool


class EffectivePermission(str, Enum):
    SAFE = "safe"
    CONFIRM = "confirm"
    DANGEROUS = "dangerous"
    DENY = "deny"


@dataclass(frozen=True)
class PermissionResult:
    permission: EffectivePermission
    reason: str

    @property
    def allowed(self) -> bool:
        return self.permission is not EffectivePermission.DENY

    @property
    def requires_confirmation(self) -> bool:
        return self.permission in {
            EffectivePermission.CONFIRM,
            EffectivePermission.DANGEROUS,
        }


# Tools the owner has turned on. Empty until the owner says yes (decision O14).
ENABLED_BY_OWNER: frozenset[str] = frozenset()


class PermissionEvaluator:
    """Compute permission without accepting caller-defined identity validators.

    OQ-013 remains open, so this evaluator denies all tool operations. A
    context object, confirmation result, or callback cannot establish owner
    identity. A harmless tool runs only if it has also been turned on.
    """

    def __init__(self, *, enabled: frozenset[str] = ENABLED_BY_OWNER) -> None:
        self._enabled = frozenset(enabled)

    def evaluate(
        self,
        tool: Tool,
        arguments: object,
        config: Config,
        owner_context: object | None = None,
    ) -> PermissionResult:
        try:
            if not isinstance(arguments, dict):
                return self._deny("Malformed tool arguments")
            schema = tool.schema
            if not schema.name or getattr(schema.classification, "value", None) not in {
                "safe",
                "confirm",
                "dangerous",
            }:
                return self._deny("Unknown or invalid tool classification")
            if not schema.implemented:
                return self._deny("Tool is not implemented")
            if config.tools.enabled is not True:
                return self._deny("Tools are turned off in the settings")

            if schema.name in {"set_preference", "get_preference"}:
                return self._deny(
                    "Memory access is unavailable until owner authorization is approved"
                )

            if schema.name == "execute_shell":
                return self._deny("Shell execution is excluded from V1")

            # Harmless tools need no identity (O7). The name must be on the fixed
            # harmless list and turned on, and the tool must call itself safe.
            if (
                schema.name in self._enabled
                and verification_for(schema.name) is Verification.NONE
                and schema.classification.value == "safe"
            ):
                return PermissionResult(EffectivePermission.SAFE, "Harmless tool")

            # OQ-013 is open. Caller-provided context is not evidence of owner
            # identity, and this evaluator has no configurable trust callback.
            if not self._trusted_owner(owner_context):
                return self._deny("Trusted owner identity is unavailable (OQ-013)")

            # A sign-in alone turns nothing on, whatever a tool says about itself.
            if (
                schema.name not in self._enabled
                or verification_for(schema.name) is Verification.NEVER
            ):
                return self._deny("The owner has not turned this tool on")

            permission = EffectivePermission(schema.classification.value)
            if schema.name in {"read_file", "list_directory", "write_file", "ingest_document"}:
                path_result = self._evaluate_path(arguments, config)
                if path_result is None:
                    return self._deny("Path is malformed or cannot be resolved")
                if path_result is EffectivePermission.DENY:
                    return self._deny("Target path is outside permitted roots")
                if path_result is EffectivePermission.CONFIRM:
                    permission = self._at_least_confirm(permission)

            if schema.name in {"write_file", "ingest_document"}:
                permission = self._at_least_confirm(permission)

            return PermissionResult(permission, "Permission evaluated")
        except Exception:
            return self._deny("Permission evaluation failed")

    def _trusted_owner(self, _context: object | None) -> bool:
        return False

    @staticmethod
    def _at_least_confirm(permission: EffectivePermission) -> EffectivePermission:
        if permission is EffectivePermission.DANGEROUS:
            return permission
        return EffectivePermission.CONFIRM

    def _evaluate_path(
        self, arguments: dict[str, Any], config: Config
    ) -> EffectivePermission | None:
        path_value = arguments.get("path", ".")
        if not isinstance(path_value, str) or not path_value:
            return None

        file_access = config.tools.file_access
        workspace_value = file_access.get("workspace_dir")
        allow_outside = file_access.get("allow_outside_workspace", False)
        if not isinstance(workspace_value, str) or type(allow_outside) is not bool:
            return None

        try:
            _, inside = resolve_target(workspace_value, path_value)
        except PathRefused:
            return EffectivePermission.DENY
        if inside:
            return EffectivePermission.SAFE
        return EffectivePermission.CONFIRM if allow_outside else EffectivePermission.DENY

    @staticmethod
    def _deny(reason: str) -> PermissionResult:
        return PermissionResult(EffectivePermission.DENY, reason)
