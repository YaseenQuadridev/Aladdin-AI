"""
Tool Architecture for Aladdin AI.

Provides the tool abstraction layer with safety classifications,
argument validation, and execution framework. This is ENG-INTF-003.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

from aladdin.config import Config
from aladdin.models import Session
from aladdin.runtime.audit import AuditError, AuditWriter, Fixed
from aladdin.tools.actions import PATH_TOOLS, FrozenAction
from aladdin.tools.paths import PathRefused, resolve_target
from aladdin.tools.permissions import ENABLED_BY_OWNER, PermissionEvaluator


class ToolClassification(str, Enum):
    """Tool safety classification per ENG-SEC-001/002."""

    SAFE = "safe"
    CONFIRM = "confirm"
    DANGEROUS = "dangerous"


@dataclass(frozen=True)
class ToolParameter:
    """A single tool parameter definition."""

    name: str
    type: str  # "string", "number", "boolean", "array", "object"
    description: str
    required: bool = True
    default: Any = None
    enum: list[Any] | None = None


@dataclass(frozen=True)
class ToolSchema:
    """JSON Schema-like tool definition."""

    name: str
    description: str
    parameters: list[ToolParameter] = field(default_factory=list)
    classification: ToolClassification = ToolClassification.CONFIRM
    implemented: bool = True

    def to_json_schema(self) -> dict[str, Any]:
        """Convert to JSON Schema format for LLM function calling."""
        properties = {}
        required = []
        for param in self.parameters:
            prop: dict[str, Any] = {
                "type": param.type,
                "description": param.description,
            }
            if param.enum:
                prop["enum"] = param.enum
            if param.default is not None:
                prop["default"] = param.default
            properties[param.name] = prop
            if param.required:
                required.append(param.name)

        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                },
            },
        }


class ToolResult:
    """Result of a tool execution."""

    def __init__(
        self,
        success: bool,
        result: str | dict[str, Any] | None = None,
        error: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.success = success
        self.result = result
        self.error = error
        self.metadata = metadata or {}

    @classmethod
    def success_result(
        cls, result: str | dict[str, Any], metadata: dict[str, Any] | None = None
    ) -> ToolResult:
        return cls(success=True, result=result, metadata=metadata)

    @classmethod
    def error_result(
        cls, error: str, metadata: dict[str, Any] | None = None
    ) -> ToolResult:
        return cls(success=False, result=None, error=error, metadata=metadata)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "success": self.success,
            "result": self.result,
            "error": self.error,
            "metadata": self.metadata,
        }


class Tool(ABC):
    """Base class for all Aladdin tools."""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "execute" in cls.__dict__ or "_execute_via_executor" in cls.__dict__:
            raise TypeError("Tool subclasses cannot replace the guarded execution boundary")
        # The same through a second parent class, whose methods would not be guarded.
        for parent in cls.__mro__[1:]:
            if parent is not object and not issubclass(parent, Tool) and (
                {"execute", "_execute", "_execute_via_executor"} & parent.__dict__.keys()
            ):
                raise TypeError("A tool may inherit its actions only from Tool")
        implementation = cls.__dict__.get("_execute")
        if implementation is None:
            return
        def guarded_execute(self, arguments, session, *, _capability=None):
            if _capability is not _TOOL_EXECUTOR_CAPABILITY:
                return ToolResult.error_result(
                    "Direct tool invocation denied; use the Core-owned execution pipeline"
                )
            return implementation(self, arguments, session)

        cls._execute = guarded_execute

    @property
    @abstractmethod
    def schema(self) -> ToolSchema:
        """Tool schema definition."""
        pass

    def execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        """Reject direct invocation outside the Core-owned executor."""
        return ToolResult.error_result(
            "Direct tool invocation denied; use the Core-owned execution pipeline"
        )

    @abstractmethod
    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        """Perform the operation after the executor has approved dispatch."""
        pass

    def _execute_via_executor(
        self,
        arguments: dict[str, Any],
        session: Session,
        capability: object,
    ) -> ToolResult:
        if capability is not _TOOL_EXECUTOR_CAPABILITY:
            return ToolResult.error_result("Tool execution capability missing; execution denied")
        return self._execute(arguments, session, _capability=capability)

    def validate_arguments(self, arguments: dict[str, Any]) -> tuple[bool, str | None]:
        """
        Validate arguments against schema.

        Returns:
            (is_valid, error_message)
        """
        if not isinstance(arguments, dict):
            return False, "Arguments must be an object"

        schema_params = {p.name: p for p in self.schema.parameters}

        # Check required parameters
        for param in self.schema.parameters:
            if param.required and param.name not in arguments:
                return False, f"Missing required parameter: {param.name}"

        # Check for unknown parameters
        for key in arguments:
            if key not in schema_params:
                return False, f"Unknown parameter: {key}"

        # Type validation (basic)
        for key, value in arguments.items():
            param = schema_params.get(key)
            if not param:
                continue

            if param.type == "string" and not isinstance(value, str):
                return False, f"Parameter '{key}' must be a string"
            elif param.type == "number" and (
                isinstance(value, bool) or not isinstance(value, (int, float))
            ):
                return False, f"Parameter '{key}' must be a number"
            elif param.type == "boolean" and not isinstance(value, bool):
                return False, f"Parameter '{key}' must be a boolean"
            elif param.type == "array" and not isinstance(value, list):
                return False, f"Parameter '{key}' must be an array"
            elif param.type == "object" and not isinstance(value, dict):
                return False, f"Parameter '{key}' must be an object"

            # Enum validation
            if param.enum and value not in param.enum:
                return False, f"Parameter '{key}' must be one of: {param.enum}"

        return True, None


def _without_contents(arguments: dict[str, Any]) -> dict[str, Any]:
    """For the log: what is written or stored is private, so only its length is kept."""
    return {
        name: f"[{len(str(value))} characters]" if name in ("content", "value") else value
        for name, value in arguments.items()
    }


def _target_of(tool: str, arguments: dict[str, Any], workspace: str) -> tuple[str, bool]:
    """The real place a file tool would use, and whether it is outside the workspace."""
    if tool not in PATH_TOOLS:
        return "", False
    try:
        target, inside = resolve_target(workspace, arguments.get("path", "."))
    except PathRefused:
        return "", False  # the permission check refuses this path and says why
    return str(target), not inside


class ToolExecutor:
    """
    Executes tools with confirmation flow per ENG-SEC-002.

    Handles the confirmation pause for confirm/dangerous tools.
    """

    def __init__(
        self,
        confirm_callback: Callable[[str, str, dict[str, Any]], object] | None = None,
        *,
        config: Config | None = None,
        tool_registry: ToolRegistry | None = None,
        audit: AuditWriter | None = None,
        enabled: frozenset[str] = ENABLED_BY_OWNER,
    ) -> None:
        """
        Initialize tool executor.

        Args:
            confirm_callback: Function to call for confirm/dangerous tools.
                             Should accept (tool_name, description, arguments) -> bool.
                             The description names the exact place and the workspace.
            tool_registry: The list of tools. It is locked here: none can be added later.
        """
        self._confirm_callback = confirm_callback
        self._permission_evaluator = PermissionEvaluator(enabled=enabled)
        self._audit = audit
        self._config = config or Config()
        self._tool_registry = tool_registry
        if tool_registry is not None:
            tool_registry.lock()

    def execute(
        self,
        tool: Tool,
        arguments: dict[str, Any],
        session: Session,
        check: Callable[[], None] = lambda: None,
    ) -> ToolResult:
        """
        Execute a tool after permission evaluation and, when required,
        explicit confirmation.

        Args:
            tool: Tool instance
            arguments: Arguments to pass to tool
            session: Current session
            check: Raises if the request was cancelled. Its error passes through.
        Returns:
            ToolResult
        """
        try:
            if self._tool_registry is None:
                return ToolResult.error_result("Tool registry unavailable; execution denied")
            if self._tool_registry.get(tool.schema.name) is not tool:
                return ToolResult.error_result("Unknown or unregistered tool")
        except Exception:
            return ToolResult.error_result("Tool registry validation failed; execution denied")

        # Validate arguments
        try:
            valid, error = tool.validate_arguments(arguments)
        except Exception:
            return ToolResult.error_result("Argument validation failed; execution denied")
        if valid is not True:
            return ToolResult.error_result(error)

        # One fixed action is checked, shown, recorded and run. The workspace
        # comes from Core's settings, never from the conversation.
        try:
            file_access = self._config.tools.file_access
            workspace = str(file_access.get("workspace_dir"))
            name = tool.schema.name
            action = FrozenAction.freeze(
                name, arguments, workspace, *_target_of(name, arguments, workspace)
            )
            session = replace(
                session,
                metadata={
                    **session.metadata,
                    "workspace_dir": action.workspace,
                    "fixed_target": action.target,
                    "allow_outside_workspace": file_access.get("allow_outside_workspace", False),
                },
            )
        except Exception:
            return ToolResult.error_result("The action could not be fixed; execution denied")

        try:
            permission = self._permission_evaluator.evaluate(
                tool, action.arguments(), self._config
            )
        except Exception:
            return ToolResult.error_result("Permission evaluation failed; execution denied")
        if not permission.allowed:
            self._record_refusal(action, permission.reason)
            return ToolResult.error_result(permission.reason)

        if permission.requires_confirmation:
            if self._confirm_callback is None:
                self._record_refusal(action, "no way to ask")
                return ToolResult.error_result("Confirmation unavailable; execution denied")
            try:
                confirmed = self._confirm_callback(
                    tool.schema.name,
                    action.describe(tool.schema.description),
                    action.arguments(),
                )
            except Exception:
                self._record_refusal(action, "the question failed")
                return ToolResult.error_result("Confirmation failed; execution denied")
            if confirmed is not True:
                self._record_refusal(action, "not confirmed")
                return ToolResult.error_result("User denied confirmation")
            check()  # it may have been cancelled while the question was open

        # Record first. An action that cannot be recorded does not run (O12).
        if self._audit is None:
            return ToolResult.error_result("Audit log unavailable; execution denied")
        try:
            record = self._audit.record(
                "about_to",
                tool=action.tool,
                arguments=_without_contents(action.arguments()),
                level=permission.permission.value,
                confirmed=permission.requires_confirmation,
            )
        except AuditError:
            return ToolResult.error_result("The audit record could not be saved; not run")

        try:
            check()
        except Exception:
            try:
                self._audit.record("outcome", about=record, result="cancelled, not run")
            except AuditError:
                pass  # the cancel still counts, and nothing ran
            raise

        # Execute tool
        try:
            result = tool._execute_via_executor(
                action.arguments(), session, _TOOL_EXECUTOR_CAPABILITY
            )
            if not isinstance(result, ToolResult):
                result = ToolResult.error_result("The tool gave no proper result")
        except Exception:
            # The error could name private files, and the result goes to the model.
            result = ToolResult.error_result("Tool execution failed")

        try:
            self._audit.record(
                "outcome", about=record, result="ok" if result.success else "failed"
            )
        except AuditError:
            return ToolResult.error_result(
                "Outcome unknown: the action ran but its result could not be recorded"
            )
        return result

    def _record_refusal(self, action: FrozenAction, reason: str) -> None:
        """The action is refused either way, so a failed record changes nothing."""
        if self._audit is None:
            return
        try:
            self._audit.record(
                "tool_refused",
                tool=action.tool,
                # A refused call never ran, so its contents are not needed.
                argument_lengths={k: len(str(v)) for k, v in action.arguments().items()},
                reason=Fixed(reason),  # always one of the texts in this package
            )
        except AuditError:
            pass  # still refused

    def set_confirm_callback(
        self, callback: Callable[[str, str, dict[str, Any]], object] | None
    ) -> None:
        """Set how the owner is asked. Only once, so that nothing can replace it later."""
        if self._confirm_callback is not None:
            raise RuntimeError("The way to ask the owner is already set")
        self._confirm_callback = callback


class ToolRegistry:
    """Registry of available tools."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._locked = False

    def register(self, tool: Tool) -> None:
        """Register a tool. A name can be used once, and only until the list is locked."""
        name = tool.schema.name
        if self._locked:
            raise RuntimeError("The list of tools is locked")
        if name in self._tools:
            raise ValueError(f"There is already a tool named {name}")
        self._tools[name] = tool

    def lock(self) -> None:
        """No more tools from now on."""
        self._locked = True

    def get(self, name: str) -> Tool | None:
        """Get a tool by name."""
        return self._tools.get(name)

    def list_tools(self) -> list[Tool]:
        """List all registered tools."""
        return list(self._tools.values())

    def list_implemented_tools(self) -> list[Tool]:
        """List only implemented (non-stubbed) tools."""
        return [tool for tool in self._tools.values() if tool.schema.implemented]

    def get_schemas(self, names: frozenset[str] | None = None) -> list[dict[str, Any]]:
        """Get implemented tool schemas in JSON Schema format: all, or only those named."""
        return [
            tool.schema.to_json_schema()
            for name, tool in self._tools.items()
            if tool.schema.implemented and (names is None or name in names)
        ]

    def has_tool(self, name: str) -> bool:
        """Check if tool exists."""
        return name in self._tools

    def has_implemented_tool(self, name: str) -> bool:
        """Check if an implemented tool exists."""
        tool = self._tools.get(name)
        return tool is not None and tool.schema.implemented


# An internal dispatch capability is not an owner identity or authorization
# grant. PermissionEvaluator continues to deny until OQ-013 is resolved.
_TOOL_EXECUTOR_CAPABILITY = object()
