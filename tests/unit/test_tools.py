"""
Unit tests for Tool Architecture.
"""

from __future__ import annotations

from aladdin.config import Config
from aladdin.models import Session
from aladdin.tools import create_default_registry
from aladdin.tools.base import (
    _TOOL_EXECUTOR_CAPABILITY,
    Tool,
    ToolClassification,
    ToolExecutor,
    ToolParameter,
    ToolRegistry,
    ToolResult,
    ToolSchema,
)
from aladdin.tools.builtin import (
    GetPreferenceTool,
    GetSystemInfoTool,
    ListDirectoryTool,
    ReadFileTool,
    SetPreferenceTool,
    WriteFileTool,
)


def _run_tool_body(tool, arguments, session):
    """Exercise a tool body in isolation; this is not an application call path."""
    return tool._execute_via_executor(
        arguments, session, _TOOL_EXECUTOR_CAPABILITY
    )


def _authorized_executor(registry, confirm_callback=None):
    """Return the same fail-closed executor used by Core."""
    return ToolExecutor(
        confirm_callback=confirm_callback,
        config=Config(),
        tool_registry=registry,
    )


class TestToolSchema:
    """Tests for ToolSchema."""

    def test_schema_creation(self):
        """Test creating a tool schema."""
        schema = ToolSchema(
            name="test_tool",
            description="A test tool",
            parameters=[
                ToolParameter(
                    name="param1",
                    type="string",
                    description="First parameter",
                    required=True,
                ),
                ToolParameter(
                    name="param2",
                    type="number",
                    description="Second parameter",
                    required=False,
                    default=42,
                ),
            ],
            classification=ToolClassification.CONFIRM,
        )
        assert schema.name == "test_tool"
        assert schema.classification == ToolClassification.CONFIRM
        assert len(schema.parameters) == 2

    def test_schema_to_json(self):
        """Test converting schema to JSON Schema format."""
        schema = ToolSchema(
            name="test_tool",
            description="A test tool",
            parameters=[
                ToolParameter(
                    name="param1",
                    type="string",
                    description="First parameter",
                    required=True,
                ),
            ],
        )
        json_schema = schema.to_json_schema()
        assert json_schema["type"] == "function"
        assert json_schema["function"]["name"] == "test_tool"
        assert "param1" in json_schema["function"]["parameters"]["properties"]
        assert "param1" in json_schema["function"]["parameters"]["required"]


class TestToolResult:
    """Tests for ToolResult."""

    def test_success_result(self):
        """Test creating success result."""
        result = ToolResult.success_result("OK", metadata={"key": "value"})
        assert result.success is True
        assert result.result == "OK"
        assert result.error is None
        assert result.metadata == {"key": "value"}

    def test_error_result(self):
        """Test creating error result."""
        result = ToolResult.error_result("Something failed")
        assert result.success is False
        assert result.result is None
        assert result.error == "Something failed"

    def test_to_dict(self):
        """Test serialization to dictionary."""
        result = ToolResult.success_result("OK")
        d = result.to_dict()
        assert d["success"] is True
        assert d["result"] == "OK"


class TestTool:
    """Tests for base Tool class."""

    def test_validate_arguments_success(self):
        """Test argument validation passes."""
        schema = ToolSchema(
            name="test",
            description="Test",
            parameters=[
                ToolParameter(name="req", type="string", description="Required", required=True),
                ToolParameter(name="opt", type="number", description="Optional", required=False, default=1),
            ],
        )

        class TestTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        tool = TestTool()
        valid, error = tool.validate_arguments({"req": "hello", "opt": 42})
        assert valid is True
        assert error is None

    def test_validate_arguments_missing_required(self):
        """Test validation fails on missing required param."""
        schema = ToolSchema(
            name="test",
            description="Test",
            parameters=[
                ToolParameter(name="req", type="string", description="Required", required=True),
            ],
        )

        class TestTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        tool = TestTool()
        valid, error = tool.validate_arguments({})
        assert valid is False
        assert "Missing required parameter" in error

    def test_validate_arguments_unknown(self):
        """Test validation fails on unknown param."""
        schema = ToolSchema(
            name="test",
            description="Test",
            parameters=[
                ToolParameter(name="req", type="string", description="Required", required=True),
            ],
        )

        class TestTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        tool = TestTool()
        valid, error = tool.validate_arguments({"req": "hello", "unknown": "value"})
        assert valid is False
        assert "Unknown parameter" in error

    def test_validate_arguments_type_mismatch(self):
        """Test validation fails on type mismatch."""
        schema = ToolSchema(
            name="test",
            description="Test",
            parameters=[
                ToolParameter(name="num", type="number", description="Number", required=True),
            ],
        )

        class TestTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        tool = TestTool()
        valid, error = tool.validate_arguments({"num": "not a number"})
        assert valid is False
        assert "must be a number" in error

    def test_validate_arguments_enum(self):
        """Test validation with enum."""
        schema = ToolSchema(
            name="test",
            description="Test",
            parameters=[
                ToolParameter(
                    name="choice",
                    type="string",
                    description="Choice",
                    required=True,
                    enum=["a", "b", "c"],
                ),
            ],
        )

        class TestTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        tool = TestTool()
        valid, error = tool.validate_arguments({"choice": "a"})
        assert valid is True

        valid, error = tool.validate_arguments({"choice": "d"})
        assert valid is False
        assert "must be one of" in error


class TestToolExecutor:
    """Tests for ToolExecutor."""

    def test_safe_tool_stays_denied_without_trusted_owner_identity(self):
        """Even non-destructive tools require the unresolved permission context."""
        schema = ToolSchema(
            name="safe_tool",
            description="Safe tool",
            parameters=[],
            classification=ToolClassification.SAFE,
        )

        class SafeTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("Safe result")

        tool = SafeTool()
        registry = ToolRegistry()
        registry.register(tool)
        executor = _authorized_executor(registry)
        session = Session.create()

        result = executor.execute(tool, {}, session)
        assert result.success is False
        assert "OQ-013" in result.error

    def test_true_confirmation_does_not_create_owner_authorization(self):
        """A boolean callback cannot authorize a protected operation."""
        schema = ToolSchema(
            name="confirm_tool",
            description="Confirm tool",
            parameters=[],
            classification=ToolClassification.CONFIRM,
        )

        class ConfirmTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("Confirmed result")

        tool = ConfirmTool()
        registry = ToolRegistry()
        registry.register(tool)
        approvals = []
        executor = _authorized_executor(
            registry, confirm_callback=lambda *_: approvals.append(True) or True
        )
        session = Session.create()

        result = executor.execute(tool, {}, session)
        assert result.success is False
        assert "OQ-013" in result.error
        assert approvals == []

    def test_dangerous_tool_remains_denied_before_confirmation(self):
        """Dangerous tools are denied before the incomplete approval callback."""
        schema = ToolSchema(
            name="dangerous_tool",
            description="Dangerous tool",
            parameters=[],
            classification=ToolClassification.DANGEROUS,
        )

        class DangerousTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("Dangerous result")

        tool = DangerousTool()
        registry = ToolRegistry()
        registry.register(tool)
        executor = _authorized_executor(registry, confirm_callback=lambda *_: True)
        session = Session.create()

        result = executor.execute(tool, {}, session)
        assert result.success is False
        assert "OQ-013" in result.error

    def test_execute_with_validation_error(self):
        """Test execution fails on invalid arguments."""
        schema = ToolSchema(
            name="test",
            description="Test",
            parameters=[
                ToolParameter(name="req", type="string", description="Required", required=True),
            ],
        )

        class TestTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        tool = TestTool()
        registry = ToolRegistry()
        registry.register(tool)
        executor = _authorized_executor(registry)
        session = Session.create()

        result = executor.execute(tool, {}, session)
        assert result.success is False
        assert "Missing required parameter" in result.error


class TestToolRegistry:
    """Tests for ToolRegistry."""

    def test_register_and_get(self):
        """Test registering and retrieving tools."""
        schema = ToolSchema(name="tool1", description="Tool 1", parameters=[])

        class Tool1(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("1")

        registry = ToolRegistry()
        registry.register(Tool1())

        assert registry.has_tool("tool1")
        assert registry.get("tool1") is not None
        assert registry.get("nonexistent") is None

    def test_list_tools(self):
        """Test listing all tools."""
        registry = ToolRegistry()
        assert len(registry.list_tools()) == 0

        schema = ToolSchema(name="tool1", description="Tool 1", parameters=[])

        class Tool1(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("1")

        registry.register(Tool1())
        assert len(registry.list_tools()) == 1

    def test_get_schemas(self):
        """Test getting all schemas in JSON format."""
        registry = ToolRegistry()
        schema = ToolSchema(name="tool1", description="Tool 1", parameters=[])

        class Tool1(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("1")

        registry.register(Tool1())
        schemas = registry.get_schemas()
        assert len(schemas) == 1
        assert schemas[0]["function"]["name"] == "tool1"


class TestBuiltinTools:
    """Tests for built-in tools."""

    def test_read_file_tool_schema(self):
        """Test ReadFileTool schema."""
        tool = ReadFileTool()
        assert tool.schema.name == "read_file"
        assert tool.schema.classification == ToolClassification.SAFE
        assert len(tool.schema.parameters) == 1
        assert tool.schema.parameters[0].name == "path"

    def test_write_file_tool_schema(self):
        """Test WriteFileTool schema."""
        tool = WriteFileTool()
        assert tool.schema.name == "write_file"
        assert tool.schema.classification == ToolClassification.CONFIRM
        assert len(tool.schema.parameters) == 2

    def test_list_directory_tool_schema(self):
        """Test ListDirectoryTool schema."""
        tool = ListDirectoryTool()
        assert tool.schema.name == "list_directory"
        assert tool.schema.classification == ToolClassification.SAFE

    def test_get_system_info_tool_schema(self):
        """Test GetSystemInfoTool schema."""
        tool = GetSystemInfoTool()
        assert tool.schema.name == "get_system_info"
        assert tool.schema.classification == ToolClassification.SAFE
        assert len(tool.schema.parameters) == 0

    def test_set_preference_tool_schema(self):
        """Test SetPreferenceTool schema."""
        tool = SetPreferenceTool()
        assert tool.schema.name == "set_preference"
        assert tool.schema.classification == ToolClassification.CONFIRM

    def test_get_preference_tool_schema(self):
        """Test GetPreferenceTool schema."""
        tool = GetPreferenceTool()
        assert tool.schema.name == "get_preference"
        assert tool.schema.classification == ToolClassification.SAFE

    def test_create_default_registry(self):
        """Test default registry has all built-in tools."""
        registry = create_default_registry()
        tools = registry.list_tools()
        assert len(tools) == 9  # search_knowledge is not registered

        names = {t.schema.name for t in tools}
        expected = {
            "read_file", "write_file", "list_directory", "get_system_info",
            "set_preference", "get_preference", "web_search", "execute_shell",
            "ingest_document",
        }
        assert names == expected


class TestToolExecution:
    """Integration tests for tool execution flow."""

    def test_read_file_tool(self, tmp_path):
        """Test read_file tool execution."""
        # Create test file
        test_file = tmp_path / "test.txt"
        test_file.write_text("Hello, World!")

        tool = ReadFileTool()
        session = Session.create(metadata={"workspace_dir": str(tmp_path)})

        result = _run_tool_body(tool, {"path": "test.txt"}, session)
        assert result.success is True
        assert result.result == "Hello, World!"

    def test_write_file_tool(self, tmp_path):
        """Test write_file tool execution."""
        tool = WriteFileTool()
        session = Session.create(metadata={"workspace_dir": str(tmp_path)})

        result = _run_tool_body(tool, {"path": "new.txt", "content": "New content"}, session)
        assert result.success is True

        # Verify file was written
        written = (tmp_path / "new.txt").read_text()
        assert written == "New content"

    def test_list_directory_tool(self, tmp_path):
        """Test list_directory tool execution."""
        # Create test structure
        (tmp_path / "file1.txt").write_text("a")
        (tmp_path / "subdir").mkdir()
        (tmp_path / "subdir" / "file2.txt").write_text("b")

        tool = ListDirectoryTool()
        session = Session.create(metadata={"workspace_dir": str(tmp_path)})

        result = _run_tool_body(tool, {"path": "."}, session)
        assert result.success is True
        assert isinstance(result.result, dict)
        assert len(result.result["entries"]) == 2

    def test_get_system_info_tool(self):
        """Test get_system_info tool execution."""
        tool = GetSystemInfoTool()
        session = Session.create()

        result = _run_tool_body(tool, {}, session)
        assert result.success is True
        assert isinstance(result.result, dict)
        assert "os" in result.result
        assert "python_version" in result.result
        assert "aladdin_version" in result.result

    def test_set_get_preference_tool(self):
        """Test set_preference and get_preference tools."""
        from aladdin.memory import reset_memory_manager
        from aladdin.memory.storage import close_storage_cache

        reset_memory_manager()
        close_storage_cache()

        session = Session.create()
        memory = session.metadata.get("memory")  # Not used directly

        set_tool = SetPreferenceTool()
        get_tool = GetPreferenceTool()

        # Direct built-in invocation cannot write through a global memory manager.
        result = _run_tool_body(set_tool, {"key": "test_key", "value": "test_value"}, session)
        assert result.success is False

        # Direct built-in invocation cannot retrieve persistent memory either.
        result = _run_tool_body(get_tool, {"key": "test_key"}, session)
        assert result.success is False

        # Get non-existent
        result = _run_tool_body(get_tool, {"key": "nonexistent"}, session)
        assert result.success is False


class TestToolSecurity:
    """Security and negative tests for tool architecture."""

    def test_read_file_rejects_path_traversal(self, tmp_path):
        """Test that read_file rejects directory traversal attempts."""
        tool = ReadFileTool()
        session = Session.create(metadata={"workspace_dir": str(tmp_path)})

        # Create a legitimate file
        (tmp_path / "safe.txt").write_text("safe")

        # Test ../ traversal
        result = _run_tool_body(tool, {"path": "../etc/passwd"}, session)
        assert result.success is False
        assert "outside workspace" in result.error.lower() or "invalid" in result.error.lower()

        # Test absolute path
        result = _run_tool_body(tool, {"path": "/etc/passwd"}, session)
        assert result.success is False

        # Test Windows absolute path
        result = _run_tool_body(tool, {"path": "C:\\Windows\\System32"}, session)
        assert result.success is False

        # Test UNC path
        result = _run_tool_body(tool, {"path": "\\\\server\\share\\file"}, session)
        assert result.success is False

        # Test device path
        result = _run_tool_body(tool, {"path": "\\\\?\\C:\\Windows"}, session)
        assert result.success is False

        # Legitimate relative path should work
        result = _run_tool_body(tool, {"path": "safe.txt"}, session)
        assert result.success is True
        assert result.result == "safe"

    def test_write_file_rejects_path_traversal(self, tmp_path):
        """Test that write_file rejects directory traversal attempts."""
        tool = WriteFileTool()
        session = Session.create(metadata={"workspace_dir": str(tmp_path)})

        # Test ../ traversal
        result = _run_tool_body(tool, {"path": "../evil.txt", "content": "evil"}, session)
        assert result.success is False

        # Test absolute path
        result = _run_tool_body(tool, {"path": "/tmp/evil.txt", "content": "evil"}, session)
        assert result.success is False

        # Test Windows absolute path
        result = _run_tool_body(tool, {"path": "C:\\evil.txt", "content": "evil"}, session)
        assert result.success is False

        # Legitimate write should work
        result = _run_tool_body(tool, {"path": "safe.txt", "content": "safe"}, session)
        assert result.success is True

    def test_list_directory_rejects_path_traversal(self, tmp_path):
        """Test that list_directory rejects directory traversal attempts."""
        tool = ListDirectoryTool()
        session = Session.create(metadata={"workspace_dir": str(tmp_path)})

        # Test ../ traversal
        result = _run_tool_body(tool, {"path": ".."}, session)
        assert result.success is False

        # Test absolute path
        result = _run_tool_body(tool, {"path": "/"}, session)
        assert result.success is False

        # Legitimate listing should work
        result = _run_tool_body(tool, {"path": "."}, session)
        assert result.success is True

    def test_unknown_tool_cannot_execute(self):
        """Test that unknown/hallucinated tool names cannot execute anything."""
        registry = ToolRegistry()
        executor = ToolExecutor()

        # Try to get a non-existent tool
        tool = registry.get("nonexistent_tool")
        assert tool is None

        # Even if model returns a tool call for unknown tool, executor handles it
        class FakeTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return ToolSchema(name="fake", description="Fake", parameters=[])

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("fake")

        # Register a real tool
        registry.register(FakeTool())

        # Unknown tool should return None
        assert registry.get("unknown") is None
        assert registry.has_tool("unknown") is False

    def test_confirmation_gate_cannot_be_bypassed(self):
        """CONFIRM and DANGEROUS tools require explicit approval."""
        schema = ToolSchema(
            name="confirm_tool",
            description="Confirm tool",
            parameters=[],
            classification=ToolClassification.CONFIRM,
        )

        class ConfirmTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("Should not execute")

        tool = ConfirmTool()
        registry = ToolRegistry()
        registry.register(tool)
        executor = _authorized_executor(registry, confirm_callback=lambda *args: False)
        session = Session.create()

        result = executor.execute(tool, {}, session)
        assert result.success is False
        assert "OQ-013" in result.error

        # DANGEROUS tool same test
        schema_d = ToolSchema(
            name="dangerous_tool",
            description="Dangerous tool",
            parameters=[],
            classification=ToolClassification.DANGEROUS,
        )

        class DangerousTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema_d

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("Should not execute")

        tool_d = DangerousTool()
        registry = ToolRegistry()
        registry.register(tool_d)
        executor = _authorized_executor(registry, confirm_callback=lambda *args: False)
        result = executor.execute(tool_d, {}, session)
        assert result.success is False
        assert "OQ-013" in result.error

    def test_model_output_cannot_authorize_dangerous_tool(self):
        """Test that model output (tool call) cannot bypass authorization."""
        # This test verifies the chain: model output -> tool lookup -> validation -> confirmation -> execution
        # The model might return a tool call, but execution requires:
        # 1. Tool exists in registry
        # 2. Arguments pass validation
        # 3. Confirmation callback approves (for confirm/dangerous)

        registry = ToolRegistry()
        schema = ToolSchema(
            name="dangerous_tool",
            description="Dangerous tool",
            parameters=[],
            classification=ToolClassification.DANGEROUS,
        )

        class DangerousTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("Executed")

        registry.register(DangerousTool())

        # Simulate model requesting dangerous tool
        tool = registry.get("dangerous_tool")
        assert tool is not None
        assert tool.schema.classification == ToolClassification.DANGEROUS

        # Without confirmation, executor should block
        executor = _authorized_executor(registry, confirm_callback=lambda *args: False)
        session = Session.create()

        result = executor.execute(tool, {}, session)
        assert result.success is False
        assert "OQ-013" in result.error

        # The public execution API exposes no caller-controlled bypass flag.
        import inspect
        assert "skip_confirmation" not in inspect.signature(ToolExecutor.execute).parameters

    def test_validation_runs_before_confirmation(self):
        """Test that argument validation runs before confirmation check."""
        schema = ToolSchema(
            name="confirm_tool",
            description="Confirm tool",
            parameters=[
                ToolParameter(name="req", type="string", description="Required", required=True),
            ],
            classification=ToolClassification.CONFIRM,
        )

        class ConfirmTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema

            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        tool = ConfirmTool()
        registry = ToolRegistry()
        registry.register(tool)
        executor = _authorized_executor(registry, confirm_callback=lambda *args: True)
        session = Session.create()

        # Missing required argument should fail validation BEFORE confirmation
        result = executor.execute(tool, {}, session)
        assert result.success is False
        assert "Missing required parameter" in result.error

        # Valid arguments pass validation, then confirmation runs
        result = executor.execute(tool, {"req": "value"}, session)
        assert result.success is False
        assert "OQ-013" in result.error

    def test_direct_invocation_is_denied_before_read_or_write_side_effects(self, tmp_path):
        existing = tmp_path / "private.txt"
        existing.write_text("private-content", encoding="utf-8")
        target = tmp_path / "new.txt"
        session = Session.create(metadata={"workspace_dir": str(tmp_path)})

        read_result = ReadFileTool().execute({"path": "private.txt"}, session)
        write_result = WriteFileTool().execute(
            {"path": "new.txt", "content": "must-not-write"}, session
        )

        assert not read_result.success
        assert "private-content" not in str(read_result.result)
        assert not write_result.success
        assert not target.exists()


class TestToolSchemaImplemented:
    """Tests for tool implementation status tracking."""

    def test_schema_implemented_flag_defaults_to_true(self):
        """Test that ToolSchema.implemented defaults to True."""
        schema = ToolSchema(name="test", description="Test", parameters=[])
        assert schema.implemented is True

    def test_schema_implemented_can_be_set_false(self):
        """Test that ToolSchema.implemented can be set to False."""
        schema = ToolSchema(name="test", description="Test", parameters=[], implemented=False)
        assert schema.implemented is False

    def test_registry_filters_unimplemented_tools(self):
        """Test that get_schemas and list_implemented_tools filter by implemented flag."""
        registry = ToolRegistry()

        # Implemented tool
        schema1 = ToolSchema(name="implemented", description="Implemented", parameters=[], implemented=True)
        class ImplementedTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema1
            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        # Unimplemented tool
        schema2 = ToolSchema(name="unimplemented", description="Unimplemented", parameters=[], implemented=False)
        class UnimplementedTool(Tool):
            @property
            def schema(self) -> ToolSchema:
                return schema2
            def _execute(self, arguments: dict, session: Session) -> ToolResult:
                return ToolResult.success_result("OK")

        registry.register(ImplementedTool())
        registry.register(UnimplementedTool())

        # list_tools returns all
        all_tools = registry.list_tools()
        assert len(all_tools) == 2

        # list_implemented_tools returns only implemented
        impl_tools = registry.list_implemented_tools()
        assert len(impl_tools) == 1
        assert impl_tools[0].schema.name == "implemented"

        # get_schemas returns only implemented
        schemas = registry.get_schemas()
        assert len(schemas) == 1
        assert schemas[0]["function"]["name"] == "implemented"

        # has_implemented_tool works
        assert registry.has_implemented_tool("implemented") is True
        assert registry.has_implemented_tool("unimplemented") is False
        assert registry.has_tool("unimplemented") is True  # has_tool checks registration, not implementation


class TestBuiltinToolsImplementedStatus:
    """Tests for built-in tool implementation status."""

    def test_implemented_tools_are_available(self):
        """Test that implemented tools have implemented=True."""
        registry = create_default_registry()

        # These should be implemented
        implemented_names = {"read_file", "write_file", "list_directory", "get_system_info", "set_preference", "get_preference"}
        for name in implemented_names:
            tool = registry.get(name)
            assert tool is not None, f"{name} not registered"
            assert tool.schema.implemented is True, f"{name} should be implemented"

    def test_stubbed_tools_are_marked_unimplemented(self):
        """Test that stubbed tools have implemented=False."""
        registry = create_default_registry()

        # These are stubbed
        stubbed_names = {"web_search", "execute_shell", "ingest_document"}
        for name in stubbed_names:
            tool = registry.get(name)
            assert tool is not None, f"{name} not registered"
            assert tool.schema.implemented is False, f"{name} should be unimplemented"

    def test_model_schemas_only_include_implemented_tools(self):
        """Test that model-facing schemas only include implemented tools."""
        registry = create_default_registry()
        schemas = registry.get_schemas()

        # Should only have 6 implemented tools
        assert len(schemas) == 6
        names = {s["function"]["name"] for s in schemas}
        expected = {"read_file", "write_file", "list_directory", "get_system_info", "set_preference", "get_preference"}
        assert names == expected

        # Stubbed tools should NOT be in schemas
        stubbed_names = {"web_search", "execute_shell", "ingest_document"}
        for name in stubbed_names:
            assert name not in names, f"{name} should not be advertised to model"
