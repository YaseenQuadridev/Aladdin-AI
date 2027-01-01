"""
Built-in tools for Aladdin AI V1.

Implements the V1 tool set per Engineering Specification:
- read_file (safe)
- write_file (confirm)
- list_directory (safe)
- web_search (confirm)
- execute_shell (never in V1)
- get_system_info (safe)
- set_preference (confirm; refused until owner sign-in exists)
- get_preference (safe; refused until owner sign-in exists)
- ingest_document (confirm)
- search_knowledge (never offered to a model)
"""

from __future__ import annotations

import os
import platform
import sys
from itertools import islice
from pathlib import Path
from typing import Any

from aladdin.models import Session
from aladdin.tools.base import (
    Tool,
    ToolClassification,
    ToolParameter,
    ToolResult,
    ToolSchema,
)
from aladdin.tools.paths import PathRefused, opened_at, resolve_target

MAX_FILE_BYTES = 1_000_000
MAX_ENTRIES = 1000
_JUNCTION = 0xA0000003  # how Windows marks a folder that leads to another one


def _resolve_workspace_path(
    workspace: str,
    path: str,
    allow_outside_workspace: bool = False,
) -> Path | None:
    """The real location, or None if the path is refused. The rules are in ``paths``."""
    try:
        target, inside = resolve_target(workspace, path)
    except PathRefused:
        return None
    return target if inside or allow_outside_workspace is True else None


def _fixed_place(path: str, session: Session) -> Path | None:
    """The place to use, or None if it is refused or is no longer the one that was fixed.

    A folder can be swapped for a link while the owner reads the question.
    """
    place = _resolve_workspace_path(
        session.metadata.get("workspace_dir", "~/.aladdin/workspace"),
        path,
        session.metadata.get("allow_outside_workspace", False),
    )
    fixed = session.metadata.get("fixed_target")
    return place if fixed is None or str(place) == fixed else None


class ReadFileTool(Tool):
    """Read contents of a file within workspace. Safe tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="read_file",
            description="Read the contents of a file",
            parameters=[
                ToolParameter(
                    name="path",
                    type="string",
                    description="Path to the file to read (relative to workspace)",
                    required=True,
                ),
            ],
            classification=ToolClassification.SAFE,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        path = arguments["path"]
        file_path = _fixed_place(path, session)
        if file_path is None:
            return ToolResult.error_result(
                f"Path '{path}' is outside workspace or invalid"
            )

        try:
            if not file_path.exists():
                return ToolResult.error_result(f"File not found: {path}")

            if not file_path.is_file():
                return ToolResult.error_result(f"Path is not a file: {path}")

            with file_path.open("rb") as handle:
                if not opened_at(handle, file_path):
                    return ToolResult.error_result("The file moved during the check; not read")
                if os.fstat(handle.fileno()).st_nlink != 1:
                    # Its other name can be outside the workspace.
                    return ToolResult.error_result("The file has a second name; not read")
                data = handle.read(MAX_FILE_BYTES + 1)
            if len(data) > MAX_FILE_BYTES:
                return ToolResult.error_result("The file is too large to read")
            return ToolResult.success_result(data.decode("utf-8-sig"))
        except UnicodeDecodeError:
            return ToolResult.error_result("The file is not UTF-8 text")
        except OSError:
            return ToolResult.error_result("Failed to read file")


class WriteFileTool(Tool):
    """Write contents to a file. Confirm tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="write_file",
            description="Write content to a file",
            parameters=[
                ToolParameter(
                    name="path",
                    type="string",
                    description="Path to the file to write (relative to workspace)",
                    required=True,
                ),
                ToolParameter(
                    name="content",
                    type="string",
                    description="Content to write",
                    required=True,
                ),
            ],
            classification=ToolClassification.CONFIRM,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        path = arguments["path"]
        content = arguments["content"]
        file_path = _fixed_place(path, session)
        if file_path is None:
            return ToolResult.error_result(
                f"Path '{path}' is outside workspace or invalid"
            )

        try:
            data = content.encode("utf-8")  # before anything is touched
            file_path.parent.mkdir(parents=True, exist_ok=True)
            # "x": only a new file. Replacing one would lose the old text unasked.
            with file_path.open("xb") as handle:
                in_place = opened_at(handle, file_path)
                if in_place:
                    handle.write(data)
            if not in_place:
                return ToolResult.error_result("The folder moved during the check; not written")
            return ToolResult.success_result(
                f"File written: {path}", metadata={"bytes": len(data)}
            )
        except FileExistsError:
            return ToolResult.error_result("There is already a file with this name; not written")
        except (OSError, UnicodeEncodeError):
            return ToolResult.error_result("Failed to write file")


def _describe(entry: os.DirEntry[str]) -> dict[str, Any]:
    """One line of a listing. A link is named as one, without details of its target."""
    try:
        info = entry.stat(follow_symlinks=False)
        if entry.is_symlink() or getattr(info, "st_reparse_tag", 0) == _JUNCTION:
            return {"name": entry.name, "type": "link", "size": None}
        if entry.is_dir(follow_symlinks=False):
            return {"name": entry.name, "type": "directory", "size": None}
        return {"name": entry.name, "type": "file", "size": info.st_size}
    except OSError:  # it vanished, or may not be looked at
        return {"name": entry.name, "type": "unknown", "size": None}


class ListDirectoryTool(Tool):
    """List files in a directory. Safe tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="list_directory",
            description="List files in a directory",
            parameters=[
                ToolParameter(
                    name="path",
                    type="string",
                    description="Directory path (relative to workspace, '.' for workspace root)",
                    required=False,
                    default=".",
                ),
            ],
            classification=ToolClassification.SAFE,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        path = arguments.get("path", ".")
        dir_path = _fixed_place(path, session)
        if dir_path is None:
            return ToolResult.error_result(
                f"Path '{path}' is outside workspace or invalid"
            )

        try:
            if not dir_path.exists():
                return ToolResult.error_result(f"Directory not found: {path}")

            if not dir_path.is_dir():
                return ToolResult.error_result(f"Path is not a directory: {path}")

            with os.scandir(dir_path) as found:
                first = list(islice(found, MAX_ENTRIES + 1))
            entries = [_describe(e) for e in sorted(first[:MAX_ENTRIES], key=lambda e: e.name)]
            result = {"entries": entries, "path": str(path)}
            if len(first) > MAX_ENTRIES:
                result["more"] = True
            return ToolResult.success_result(result)
        except OSError:
            return ToolResult.error_result("Failed to list directory")


class GetSystemInfoTool(Tool):
    """Get system information. Safe tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="get_system_info",
            description="Get system information (OS, Python version, Aladdin version)",
            parameters=[],
            classification=ToolClassification.SAFE,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        import aladdin

        info = {
            "os": platform.system(),
            "os_version": platform.version(),
            "architecture": platform.machine(),
            "python_version": sys.version,
            "aladdin_version": aladdin.__version__,
        }
        return ToolResult.success_result(info)


class SetPreferenceTool(Tool):
    """Request a Core-controlled, explicitly approved preference write."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="set_preference",
            description="Store a user preference in memory",
            parameters=[
                ToolParameter(
                    name="key",
                    type="string",
                    description="Preference key",
                    required=True,
                ),
                ToolParameter(
                    name="value",
                    type="string",
                    description="Preference value",
                    required=True,
                ),
            ],
            classification=ToolClassification.CONFIRM,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        return ToolResult.error_result(
            "Preference writes require the unavailable Core owner-authorization path"
        )


class GetPreferenceTool(Tool):
    """Retrieve a user preference. Safe tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="get_preference",
            description="Retrieve a user preference from memory",
            parameters=[
                ToolParameter(
                    name="key",
                    type="string",
                    description="Preference key to retrieve",
                    required=True,
                ),
            ],
            classification=ToolClassification.SAFE,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        return ToolResult.error_result(
            "Preference retrieval requires the unavailable Core owner-authorization path"
        )


class WebSearchTool(Tool):
    """Search the web via external API. Confirm tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="web_search",
            description="Search the web for information",
            parameters=[
                ToolParameter(
                    name="query",
                    type="string",
                    description="Search query",
                    required=True,
                ),
                ToolParameter(
                    name="max_results",
                    type="number",
                    description="Maximum number of results",
                    required=False,
                    default=5,
                ),
            ],
            classification=ToolClassification.CONFIRM,
            implemented=False,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        # Placeholder - actual implementation in later milestone
        return ToolResult.error_result(
            "Web search not yet implemented. Requires search API configuration."
        )


class ExecuteShellTool(Tool):
    """Execute a shell command. Dangerous tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="execute_shell",
            description="Execute a shell command (DANGEROUS - always requires confirmation)",
            parameters=[
                ToolParameter(
                    name="command",
                    type="string",
                    description="Shell command to execute",
                    required=True,
                ),
                ToolParameter(
                    name="cwd",
                    type="string",
                    description="Working directory (relative to workspace)",
                    required=False,
                    default=".",
                ),
            ],
            classification=ToolClassification.DANGEROUS,
            implemented=False,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        # Placeholder - actual implementation in later milestone with strict safety checks
        return ToolResult.error_result(
            "Shell execution not yet implemented. Requires strict safety validation."
        )


class IngestDocumentTool(Tool):
    """Add a document to the knowledge base. Confirm tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="ingest_document",
            description="Add a document to the knowledge base",
            parameters=[
                ToolParameter(
                    name="path",
                    type="string",
                    description="Path to document file",
                    required=True,
                ),
                ToolParameter(
                    name="title",
                    type="string",
                    description="Document title",
                    required=False,
                ),
            ],
            classification=ToolClassification.CONFIRM,
            implemented=False,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        # Placeholder - actual implementation in later milestone
        return ToolResult.error_result(
            "Document ingestion not yet implemented. Requires knowledge base."
        )


class SearchKnowledgeTool(Tool):
    """Search the knowledge base. Safe tool."""

    @property
    def schema(self) -> ToolSchema:
        return ToolSchema(
            name="search_knowledge",
            description="Search the knowledge base for relevant documents",
            parameters=[
                ToolParameter(
                    name="query",
                    type="string",
                    description="Search query",
                    required=True,
                ),
                ToolParameter(
                    name="limit",
                    type="number",
                    description="Maximum results",
                    required=False,
                    default=10,
                ),
            ],
            classification=ToolClassification.SAFE,
            implemented=False,
        )

    def _execute(self, arguments: dict[str, Any], session: Session) -> ToolResult:
        # Placeholder - actual implementation in later milestone
        return ToolResult.error_result(
            "Knowledge search not yet implemented. Requires knowledge base."
        )
