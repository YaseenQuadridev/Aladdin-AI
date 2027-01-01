"""
Tools package for Aladdin AI.

Exports the tool architecture and built-in tools.
"""

from aladdin.tools.base import (
    Tool,
    ToolClassification,
    ToolExecutor,
    ToolParameter,
    ToolRegistry,
    ToolResult,
    ToolSchema,
)
from aladdin.tools.builtin import (
    ExecuteShellTool,
    GetPreferenceTool,
    GetSystemInfoTool,
    IngestDocumentTool,
    ListDirectoryTool,
    ReadFileTool,
    SearchKnowledgeTool,
    SetPreferenceTool,
    WebSearchTool,
    WriteFileTool,
)
from aladdin.tools.permissions import (
    EffectivePermission,
    PermissionEvaluator,
    PermissionResult,
)


def create_default_registry() -> ToolRegistry:
    """Create a ToolRegistry with all built-in tools registered."""
    registry = ToolRegistry()
    registry.register(ReadFileTool())
    registry.register(WriteFileTool())
    registry.register(ListDirectoryTool())
    registry.register(GetSystemInfoTool())
    registry.register(SetPreferenceTool())
    registry.register(GetPreferenceTool())
    registry.register(WebSearchTool())
    registry.register(ExecuteShellTool())
    registry.register(IngestDocumentTool())
    # search_knowledge is deliberately not registered: only the owner can search
    # (design 11.1, A21).
    return registry


__all__ = [
    # Base
    "Tool",
    "ToolClassification",
    "ToolParameter",
    "ToolResult",
    "ToolSchema",
    "ToolExecutor",
    "ToolRegistry",
    "EffectivePermission",
    "PermissionEvaluator",
    "PermissionResult",
    # Built-ins
    "ReadFileTool",
    "WriteFileTool",
    "ListDirectoryTool",
    "GetSystemInfoTool",
    "SetPreferenceTool",
    "GetPreferenceTool",
    "WebSearchTool",
    "ExecuteShellTool",
    "IngestDocumentTool",
    "SearchKnowledgeTool",
    # Factory
    "create_default_registry",
]
