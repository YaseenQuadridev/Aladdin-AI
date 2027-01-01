"""
Aladdin Core - The central application object.

This is the main entry point for the Aladdin AI system. It coordinates
all components: configuration, providers, sessions, tools, and memory.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from aladdin import reminders, web_search
from aladdin.config import Config, get_config, load_config
from aladdin.control import ControlError
from aladdin.control.agent import Agent, Owner, Report
from aladdin.control.chrome import Chrome
from aladdin.control.stop_key import StopKey
from aladdin.control.windows import Windows
from aladdin.knowledge.manager import KnowledgeManager
from aladdin.knowledge.results_view import ViewUnavailable
from aladdin.knowledge.search_screen import SearchOutcome, SearchScreen, create_search_screen
from aladdin.memory import MemoryManager
from aladdin.memory.access import CoreAccess
from aladdin.models import (
    GenerationParams,
    Message,
    ModelResponse,
    Prompt,
    Session,
    ToolCall,
    UncertaintyLevel,
)
from aladdin.orchestration import (
    ConsequentialityDetector,
    JudgmentEngine,
    Orchestrator,
    TaskError,
    TaskResult,
)
from aladdin.personality import PersonalityConfig, load_personality
from aladdin.providers import (
    BaseProvider,
    LocalProvider,
    MockProvider,
    OllamaProvider,
    ProviderStatus,
)
from aladdin.runtime import (
    AuditError,
    AuditWriter,
    ConsentStore,
    OutboundGate,
    Service,
    StateGuard,
    Ticket,
    file_problem,
    folder_problem,
    protected_folder,
)
from aladdin.runtime.audit import Fixed
from aladdin.session import SessionManager, SessionState
from aladdin.tools import ToolExecutor, ToolRegistry, ToolResult, create_default_registry
from aladdin.tools.actions import OWNER_ONLY_RESULTS
from aladdin.tools.permissions import ENABLED_BY_OWNER

# A long conversation can take a local model over 30 seconds to read again.
CHAT_TIMEOUT_SECONDS = 180.0
_TURNS_DROPPED_TOGETHER = 4


class AladdinCore:
    """
    The core Aladdin AI application.

    This class is the central coordinator that brings together all components.
    It is designed to be used by interfaces (CLI, GUI) without embedding
    business logic in the interface layer.

    Architecture:
    - Configuration: Loaded at initialization, provides all settings
    - Provider: Abstract AI provider (swappable)
    - Session Manager: Handles conversation sessions
    - Memory Manager: Handles persistent structured memory
    - Tools: Registered tools with schemas
    """

    def __init__(
        self,
        config: Config | None = None,
        provider: BaseProvider | None = None,
        session_manager: SessionManager | None = None,
        memory_manager: MemoryManager | None = None,
        tool_registry: ToolRegistry | None = None,
        tool_executor: ToolExecutor | None = None,
        personality: PersonalityConfig | None = None,
        gate: OutboundGate | None = None,
        audit: AuditWriter | None = None,
        enabled_tools: frozenset[str] = ENABLED_BY_OWNER,
    ) -> None:
        """
        Initialize the Aladdin Core.

        Args:
            config: Configuration object. If None, loads from default locations.
            provider: AI provider instance. If None, uses a mock provider for testing.
            session_manager: Session manager instance. If None, creates a new one.
            memory_manager: Memory manager instance. If None, creates a new one.
            tool_registry: Tool registry instance. If None, creates default with built-ins.
            tool_executor: Reserved for compatibility; non-None values are rejected so Core owns execution.
            personality: Personality configuration. If None, loads default personality.
            gate: The network exit. If None, one that keeps consent in the protected folder.
        """
        if tool_executor is not None:
            raise ValueError(
                "AladdinCore owns its fail-closed ToolExecutor; injected executors are unsupported"
            )
        self._config = config or get_config()
        self._guard = StateGuard()
        self._audit = audit or AuditWriter(protected_folder() / "audit.jsonl")
        self._gate = gate or OutboundGate(
            ConsentStore(protected_folder() / "services.json", folder_problem, file_problem)
        )
        self._provider = provider or self._create_default_provider()
        self._session_manager = session_manager or SessionManager()
        # Nothing is opened at startup: protected storage stays closed (OQ-013).
        self._memory_manager = memory_manager
        self._tool_registry = tool_registry or create_default_registry()
        self._tool_executor = ToolExecutor(
            config=self._config,
            tool_registry=self._tool_registry,
            audit=self._audit,
            enabled=enabled_tools,
        )
        # Offering a tool that would be refused only costs the model time.
        self._offered_tools = enabled_tools if self._config.tools.enabled else frozenset()
        self._personality = personality or load_personality()
        # AL-005: Orchestration components
        self._consequentiality_detector = ConsequentialityDetector(
            self._personality, self._tool_registry
        )
        self._judgment_engine = JudgmentEngine(self._personality)
        self._initialized = False
        self._shutdown = False
        self._search_screen: SearchScreen | None = None
        # Task text stays in this object's memory only (D-001).
        self._tasks = Orchestrator(self._provider, self._guard, self._audit)
        self._last_task: str | None = None
        self._may_control = False
        self._left_open: Chrome | None = None

    def _create_default_provider(self) -> BaseProvider:
        """Create a default provider based on configuration."""
        provider_config = self._config.providers.primary.model_dump()
        # Recognized provider names that map to implementations
        provider_name = provider_config.get("name", "").lower()
        if provider_name in ("mock", "test", ""):
            return MockProvider(provider_config)
        if provider_name == "ollama":
            return OllamaProvider(provider_config, gate=self._gate)
        if provider_name == "local":
            # LocalProvider handles all OpenAI-compatible endpoints
            # Includes GenieX, vLLM, llama.cpp server, etc.
            return LocalProvider(provider_config, gate=self._gate)
        # Unknown provider name - explicit error instead of silent fallback
        raise ValueError(
            f"Unknown provider '{provider_config.get('name')}'. "
            f"Supported providers: mock, test, ollama, local. "
            f"Or pass a provider instance explicitly to create_core()."
        )

    @property
    def config(self) -> Config:
        """Get the configuration."""
        return self._config

    @property
    def provider(self) -> BaseProvider:
        """Get the AI provider."""
        return self._provider

    @property
    def session_manager(self) -> SessionManager:
        """Get the session manager."""
        return self._session_manager

    @property
    def tool_registry(self) -> ToolRegistry:
        """Get the tool registry."""
        return self._tool_registry

    @property
    def tool_executor(self) -> ToolExecutor:
        """Get the tool executor."""
        return self._tool_executor

    @property
    def personality(self) -> PersonalityConfig:
        """Get the personality configuration."""
        return self._personality

    @property
    def consequentiality_detector(self) -> ConsequentialityDetector:
        """Get the consequentiality detector."""
        return self._consequentiality_detector

    @property
    def judgment_engine(self) -> JudgmentEngine:
        """Get the judgment engine."""
        return self._judgment_engine

    @property
    def is_initialized(self) -> bool:
        """Check if the core has been initialized."""
        return self._initialized

    def initialize(self, require_model: bool = True) -> None:
        """
        Initialize the core components.

        This sets up the provider, validates configuration, and prepares
        the system for use. Must be called before processing any requests.
        With ``require_model=False`` it also starts while the model is unreachable.
        """
        self._ensure_running()
        if self._initialized:
            return

        # Validate provider health
        if require_model and self._provider.health_check() == ProviderStatus.UNAVAILABLE:
            raise RuntimeError(f"Primary provider '{self._provider.name}' is unavailable")

        # Active conversation context is process-local. Never inspect legacy
        # session or transcript rows when starting the application.
        if not self._session_manager.get_current_session():
            self.create_session()

        self._initialized = True

    def _ensure_running(self) -> None:
        if self._shutdown:
            raise RuntimeError("Core has been shut down")

    @property
    def gate(self) -> OutboundGate:
        """The only network exit."""
        return self._gate

    @property
    def audit(self) -> AuditWriter:
        return self._audit

    def allow_service(self, service: Service) -> None:
        """Record the owner's yes for one online chat service (decision O16).

        Only Aladdin's own window may call this. If it cannot be recorded, the
        service stays off.
        """
        store = self._gate.consent
        if store is None:
            raise PermissionError("Consent cannot be stored")
        address = _address_for_log(service)
        self._audit.record("service_allowed", service=service.name, address=address)
        try:
            store.allow(service)
        except OSError:
            self._audit.record("service_not_saved", service=service.name, address=address)
            raise

    def turn_off_service(self, service: Service | None = None) -> None:
        """Turn off one online service, or all of them if none is given.

        Always applies, even when it cannot be recorded or saved.
        """
        store = self._gate.consent
        try:
            if store is not None:
                store.turn_off(service)  # first, so that nothing new can be sent
        finally:
            self._guard.revoke("service turned off", then=self._restart_conversations)
            try:
                self._audit.record(
                    "service_turned_off",
                    service=service.name if service else "all",
                    address=_address_for_log(service) if service else "",
                )
            except AuditError:
                pass  # turning off must never be blocked

    def prepare_model(self) -> None:
        """Get a local model ready in the background, so that the first answer comes sooner."""
        if isinstance(self._provider, OllamaProvider):
            rules = self._get_system_instructions()
            prompt = Prompt(messages=[], system_instructions=rules)
            threading.Thread(target=self._provider.prepare, args=(prompt,), daemon=True).start()

    def cancel(self) -> None:
        """Cancel the running request. Its result is discarded."""
        self._guard.revoke("cancelled")

    def shutdown(self) -> None:
        """Shut down and discard active in-process conversation context."""
        self._shutdown = True
        self._guard.shutdown()
        self._close_chrome()
        if self._search_screen:
            self._search_screen.view.close()
            self._search_screen.view.wait(5)
        self._tasks.discard_all()
        self._session_manager.clear_all()

    def process_message(
        self, user_message: str, on_text: Callable[[str], None] | None = None
    ) -> ModelResponse:
        """
        Process a user message through the core pipeline.

        This is the main entry point for interfaces. It handles:
        1. Session management
        2. Prompt assembly (with tools)
        3. Provider call
        4. Consequentiality evaluation
        5. Judgment/advice for consequential requests
        6. Tool execution with real confirmation
        7. Response parsing

        Args:
            user_message: The user's input text.
            on_text: Gets the pieces of the answer as they arrive, if the provider can.
                They are shown only. A cancelled answer is still not kept.

        Returns:
            ModelResponse with text, tool calls, uncertainty, judgment, consequentiality.

        Raises:
            RuntimeError: If core is not initialized.
            ProviderError: If the AI provider fails.
            BusyError: If another request is still running.
            RequestCancelled: If it was cancelled or Aladdin shut down.
            ConsentRequired: If the provider is an online service not yet allowed.

        A request that does not finish leaves the conversation as it was.
        """
        if not self._initialized:
            raise RuntimeError("Core not initialized. Call initialize() first.")

        self._ensure_running()

        with self._guard.request() as ticket:
            return self._process(_whole_characters(user_message), ticket, on_text)

    def _process(
        self, user_message: str, ticket: Ticket, on_text: Callable[[str], None] | None = None
    ) -> ModelResponse:
        # Get current session
        session_state = self._session_manager.get_current_session()
        if not session_state:
            self.create_session()
            session_state = self._session_manager.get_current_session()
        if session_state is None:
            raise RuntimeError("Unable to create active in-memory session")

        session_id = session_state.session.id

        # New content waits here and joins the conversation only on success.
        pending = [Message.user(user_message)]

        def keep() -> None:
            for message in pending:
                self._session_manager.add_message(session_id, message)

        if reminders.only_a_request(user_message):
            pending.append(Message.assistant(reminders.REPLY))
            self._guard.check(ticket)
            if on_text:
                on_text(reminders.REPLY)
            self._guard.commit(ticket, keep)
            return ModelResponse(text=reminders.REPLY, provider="aladdin")

        streamed = False

        def show(piece: str) -> None:
            nonlocal streamed
            streamed = True
            on_text(piece)

        shown = show if on_text else None

        # Build prompt with available tools
        prompt = self._build_prompt(session_state, pending)
        waiting = {
            "check": lambda: self._guard.check(ticket),
            "min_timeout": CHAT_TIMEOUT_SECONDS,
        }
        prompt.metadata.update(waiting)
        if not prompt.available_tools:  # otherwise this may not be the answer yet
            prompt.metadata["on_text"] = shown

        # Call provider
        self._guard.check(ticket)
        response = self._provider.generate(prompt, self._get_generation_params())
        self._guard.check(ticket)

        # Execute any tool calls with consequentiality evaluation and judgment
        if response.has_tool_calls:
            # AL-005: Evaluate consequentiality
            consequentiality = self._consequentiality_detector.evaluate(
                user_message, response.tool_calls
            )

            # AL-005: Generate judgment for consequential requests
            judgment = self._judgment_engine.judge(
                user_message, response.tool_calls, consequentiality
            )

            # Permission evaluation is independent of model judgment. The model
            # cannot lower the effective permission or skip confirmation.
            said = _whole_characters(response.text)
            pending.append(Message.assistant(said, response.tool_calls))
            self._run_tools(response.tool_calls, session_state.session, ticket, pending)

            self._guard.check(ticket)
            # Re-prompt provider with tool results
            prompt = self._build_prompt(session_state, pending)
            prompt.metadata.update(waiting, on_text=shown)
            response = self._provider.generate(prompt, self._get_generation_params())

            # Set uncertainty, judgment, consequentiality on final response
            response = replace(
                response,
                uncertainty=(
                    judgment.uncertainty_level
                    if judgment.requires_confirmation
                    else UncertaintyLevel.INFERRED
                ),
                judgment=judgment,
                consequentiality=consequentiality,
            )
        else:
            # No tool calls - still set uncertainty
            response = replace(
                response,
                uncertainty=UncertaintyLevel.INFERRED,
                judgment=None,
                consequentiality=None,
            )

        # Add the whole exchange to in-memory history as one step.
        # Calls asked for in a second reply are never run, so they are not kept:
        # a call without a result would break the next request.
        unanswered = any(message.role == "tool" for message in pending)
        calls = [] if unanswered else response.tool_calls
        text = _whole_characters(response.text)
        note = reminders.note_for(user_message, text)
        if note and streamed:  # otherwise the caller shows the returned text
            self._guard.check(ticket)
            show(note)
        response = replace(
            response,
            text=text + note,
            left_out=prompt.metadata["left_out"],
        )
        pending.append(Message.assistant(response.text, calls))
        self._guard.commit(ticket, keep)

        return response

    def _run_tools(
        self, calls: list[ToolCall], session: Session, ticket: Ticket, pending: list[Message]
    ) -> None:
        """Ask for each tool in turn and add every result to the waiting messages."""
        for tool_call in calls:
            self._guard.check(ticket)
            tool = self._tool_registry.get(tool_call.name)
            if tool:
                result = self._tool_executor.execute(
                    tool,
                    tool_call.arguments,
                    session,
                    check=lambda: self._guard.check(ticket),
                )
                # Add tool result to history
                tool_msg = Message.tool(
                    tool_call_id=tool_call.call_id,
                    result=_for_model(tool_call.name, result),
                    metadata={"tool": tool_call.name, "success": result.success},
                )
                pending.append(tool_msg)
            else:
                # Unknown tool
                error_msg = f"Unknown tool: {tool_call.name}"
                tool_msg = Message.tool(
                    tool_call_id=tool_call.call_id,
                    result=error_msg,
                    metadata={"tool": tool_call.name, "success": False},
                )
                pending.append(tool_msg)

    def _build_prompt(
        self, session_state: SessionState, pending: list[Message] | None = None
    ) -> Prompt:
        """Build a prompt for the provider."""
        # Build messages: system + history + current user message
        messages = []

        # System instructions (from personality)
        system_content = self._get_system_instructions()
        if system_content:
            messages.append(Message.system(system_content))

        # KD-001: personal knowledge retrieval is denied until Core has a
        # verified owner identity. KD-002 separately requires cloud-use approval.
        # Neither positive authorization flow exists, so no knowledge passage
        # is loaded into this prompt or sent to the provider.
        # History
        room = (
            self._provider.get_context_window()
            - self._get_generation_params().max_tokens
            - sum(_tokens(message) for message in [*messages, *(pending or [])])
        )
        if room < 0:
            raise ValueError(
                "This text is too long for the model to read at once. Send it in smaller parts."
            )
        history = self._session_manager.get_history_for_prompt(
            session_state.session.id,
            max_turns=self._config.memory.max_history_turns,
        )
        kept = _newest_that_fit(history, room)
        messages.extend(kept)
        messages.extend(pending or [])
        left_out = _questions(session_state.messages) - _questions(kept)

        # Get available tool schemas
        available_tools = self._tool_registry.get_schemas(self._offered_tools)

        return Prompt(
            messages=messages,
            system_instructions=system_content,
            available_tools=available_tools,
            context_window=self._config.memory.context_window,
            metadata={"left_out": left_out},
        )

    def _knowledge_search(self, query: str, limit: int = 3) -> list[dict]:
        """Fail closed until KD-001 and KD-002 authorization flows exist."""
        return []
    def _get_system_instructions(self) -> str:
        """Get system instructions for the prompt from personality configuration."""
        return self._personality.format_system_prompt()

    def _get_generation_params(self) -> GenerationParams:
        """Get generation parameters from config."""
        return GenerationParams(
            temperature=0.7,
            # The reply shares the context window with the conversation.
            max_tokens=min(4096, self._provider.get_context_window() // 4),
        )

    def create_session(self, metadata: dict | None = None) -> Session:
        """Create a new session and make it current."""
        self._ensure_running()
        session_metadata = dict(metadata or {})
        session_metadata["workspace_dir"] = self._config.tools.file_access.get(
            "workspace_dir", "~/.aladdin/workspace"
        )
        session_metadata["allow_outside_workspace"] = self._config.tools.file_access.get(
            "allow_outside_workspace", False
        )
        return self._session_manager.create_session(session_metadata)

    def get_current_session(self) -> SessionState | None:
        """Get the current session state."""
        return self._session_manager.get_current_session()

    def list_sessions(self) -> list[Session]:
        """List all sessions."""
        return self._session_manager.list_sessions()

    def switch_session(self, session_id: str) -> bool:
        """Switch to a different session."""
        return self._session_manager.set_current_session(session_id)

    def end_session(self, session_id: str) -> bool:
        """End a session and immediately discard its in-process context and tasks."""
        ended: list[bool] = []

        def end() -> None:
            self._forget_tasks()
            ended.append(self._session_manager.end_session(session_id))

        self._guard.revoke("conversation ended", then=end)
        return ended[0]

    def search_documents(self) -> tuple[SearchOutcome, SearchScreen | None]:
        """Run the private search screen. The question and results never come back.

        Refused today, because no owner can be verified (KD-001).
        """
        self._ensure_running()
        with self._guard.request() as ticket:
            access = CoreAccess(self._guard, ticket)
            try:
                screen = create_search_screen(KnowledgeManager(access=access), access)
            except (ViewUnavailable, OSError):  # no console to draw on or type into
                return SearchOutcome.NO_SCREEN, None
            self._search_screen = screen
            try:
                return screen.run(), screen
            finally:
                self._search_screen = None

    def search_web(self, words: str) -> web_search.Found:
        """Search the web for words the owner has just seen and approved.

        Only Aladdin's own window may call this, after asking. The words are not recorded.
        """
        self._ensure_running()
        with self._guard.request() as ticket:
            self._audit.record("web_search")
            self._guard.check(ticket)
            found = web_search.search(self._gate, words)
            self._guard.check(ticket)
            return found

    def answer_from_web(self, words: str, results: list[web_search.WebResult]) -> str:
        """Let the model sum up web results. They never join the conversation.

        The results are untrusted, so the model gets no tools here, and a tool call in its
        reply is ignored. Allowing an online model covers the chat only, so it gets none.
        """
        self._ensure_running()
        if self._provider.online_service():
            raise web_search.WebSearchError(
                "the chat model is an online service, and it does not get web searches"
            )
        with self._guard.request() as ticket:
            prompt = web_search.prompt_for(words, results)
            prompt.metadata.update(
                check=lambda: self._guard.check(ticket), min_timeout=CHAT_TIMEOUT_SECONDS
            )
            self._guard.check(ticket)
            response = self._provider.generate(prompt, self._get_generation_params())
            self._guard.check(ticket)
            return web_search.without_links(_whole_characters(response.text)).strip()

    @property
    def may_control(self) -> bool:
        """Whether the owner turned computer control on. It is off at every start."""
        return self._may_control

    def allow_control(self, allowed: bool) -> None:
        """Only Aladdin's own window may call this, after the owner said so."""
        if allowed:
            self._audit.record("control_on")
        else:
            self._close_chrome()
        self._may_control = allowed

    def control(self, task: str, owner: Owner) -> Report:
        """Do one task in Chrome or in Windows apps. Only the owner's typed ``/do`` calls this.

        What is on the screen goes to a model on this computer only, and never joins the
        conversation. ``owner`` is asked before every step that needs a yes.
        """
        self._ensure_running()
        if not self._may_control:
            raise ControlError("Computer control is off.")
        provider = self._control_provider()
        if provider.online_service():
            raise ControlError("The model is an online service, and it must not see the screen.")
        with self._guard.request() as ticket:

            def check() -> None:
                self._guard.check(ticket)

            def think(messages: list[tuple[str, str]], fields: dict, longest: int) -> dict:
                check()
                answer = provider.generate(
                    Prompt(
                        messages=[Message(role=role, content=text) for role, text in messages],
                        metadata={
                            "check": check, "min_timeout": CHAT_TIMEOUT_SECONDS,
                            "thinking": False, "max_retries": 0,
                            "schema": {
                                "type": "object", "properties": fields, "required": list(fields),
                            },
                        },
                    ),
                    GenerationParams(temperature=0.0, max_tokens=longest),
                )
                check()
                try:
                    found = json.loads(answer.text)
                except ValueError:
                    found = None
                if not isinstance(found, dict):
                    raise ControlError("The model gave an answer without sense.")
                return found

            def record(do: str, where: str) -> Callable[[str], None]:
                number = self._audit.record("about_to", action=f"control_{do}", where=where)

                def finish(how: str) -> None:
                    self._audit.record("outcome", about=number, result=how)

                return finish

            with StopKey(self.cancel):
                self._close_chrome()
                agent = Agent(
                    think, owner, lambda own: Chrome(check, own), lambda: Windows(check),
                    record, check,
                )
                report = agent.run(task)
                self._left_open = agent.open_chrome
                return report

    @property
    def has_open_chrome(self) -> bool:
        """Whether the last task left Aladdin's Chrome window open for the owner."""
        return self._left_open is not None

    def _close_chrome(self) -> None:
        chrome, self._left_open = self._left_open, None
        if chrome is not None:
            chrome.close()

    def _control_provider(self) -> BaseProvider:
        """The model that chooses steps. Only Ollama can hold a second one."""
        model = self._config.control.model
        main = self._provider
        if not isinstance(main, OllamaProvider) or main.online_service():
            return main
        if not main.has_model(model):
            return main
        settings = self._config.providers.primary.model_dump()
        settings.update(model=model, context_window=4096, thinking=False)
        return OllamaProvider(settings, gate=self._gate)

    def run_task(self, request: str) -> TaskResult:
        """Run one task through the Primary, Research and Reviewer agents."""
        self._ensure_running()
        with self._guard.request() as ticket:
            self._forget_tasks()  # or /resume could continue an older one
            self._last_task = self._tasks.create_task(request, ticket)
            return self._tasks.run(self._last_task, ticket)

    @property
    def has_task(self) -> bool:
        """Whether there is a task that ``resume_task`` could continue."""
        return self._last_task is not None

    def _forget_tasks(self) -> None:
        self._tasks.discard_all()
        self._last_task = None

    def resume_task(self) -> TaskResult:
        """Continue the latest task from its last checkpoint."""
        self._ensure_running()
        if self._last_task is None:
            raise TaskError("There is no task to continue")
        return self._tasks.run(self._last_task)

    def get_provider_status(self) -> ProviderStatus:
        """Get the current provider health status."""
        return self._provider.health_check()

    # --- Preference Management ---

    def store_preference(self, key: str, value: str, source: str = "explicit") -> bool:
        """Store through approved owner authorization; denied while OQ-013 is open."""
        return False

    def get_preference(self, key: str) -> str | None:
        """Retrieve only after approved owner authorization; denied while OQ-013 is open."""
        return None

    def get_all_preferences(self) -> dict:
        """Bulk memory retrieval is disabled."""
        return {}

    def delete_preference(self, key: str) -> bool:
        """Delete only after approved owner authorization; denied while OQ-013 is open."""
        return False

    def set_provider(self, provider: BaseProvider) -> None:
        """Replace the provider. Old conversation text is not sent to the new one."""

        def change() -> None:
            self._provider = provider
            self._restart_conversations()

        self._guard.revoke("provider changed", then=change)

    def _restart_conversations(self) -> None:
        """Forget every conversation and task, so none can be resumed and resent."""
        self._forget_tasks()
        self._tasks = Orchestrator(self._provider, self._guard, self._audit)
        had_one = self._session_manager.get_current_session() is not None
        self._session_manager.clear_all()
        if had_one:
            self.create_session()


def _tokens(message: Message) -> int:
    """An estimate, measured with qwen3 on English, code, Urdu, Hindi and numbers.

    It is at most 5 percent too low for those. Random letters need more than it says.
    """
    text = message.content
    total = len(text.encode("utf-8", "replace"))
    ascii_only = text.encode("ascii", "ignore")
    letters = len(re.findall(rb"[A-Za-z\s]", ascii_only))
    digits = len(re.findall(rb"\d", ascii_only))
    signs = len(ascii_only) - letters - digits
    return int(letters / 4.3 + digits + signs * 0.6 + (total - len(ascii_only)) / 2.2) + 8


def _address_for_log(service: Service) -> str:
    """The address itself is recorded, even if a word in it looks like a secret (O16)."""
    try:
        # Only the scheme, host and port. A saved list could hold more than that.
        return Fixed(Service.of(service.name, service.address).address)
    except ValueError:
        return service.address


def _questions(messages: list[Message]) -> int:
    return sum(message.role == "user" for message in messages)


def _newest_that_fit(history: list[Message], room: int) -> list[Message]:
    """Drop the oldest turns until the rest fits. A turn is kept or dropped as a whole.

    Turns go in blocks, so that the beginning stays the same for several messages. The
    model keeps its work for an unchanged beginning, and would redo all of it otherwise.
    If no block fits, the newest single turns that fit are kept.
    """
    starts = [i for i, message in enumerate(history) if message.role == "user"]
    sizes = [_tokens(message) for message in history]
    for start in [*starts[::_TURNS_DROPPED_TOGETHER], *starts]:
        if sum(sizes[start:]) <= room:
            return history[start:]
    return []


def _whole_characters(text: str) -> str:
    """Replace half characters. They cannot be sent, so one would end the conversation."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _for_model(tool: str, result: ToolResult) -> str:
    """What the model learns. Private files and memories are never handed to it."""
    if not result.success:
        return result.error or ""
    if tool in OWNER_ONLY_RESULTS:
        return "Done. The result is private, so it is not given to you."
    return _as_text(result.result)


def _as_text(result: object) -> str:
    return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)


def create_core(
        config_path: str | None = None,
        provider: BaseProvider | None = None,
        memory_manager: MemoryManager | None = None,
        auto_initialize: bool = True,
        require_model: bool = True,
    ) -> AladdinCore:
    """
    Factory function to create an AladdinCore instance.

    This is the recommended way to create the core for applications.

    Args:
        config_path: Optional path to configuration file.
        provider: Optional provider instance (uses mock if not provided).
        require_model: Whether an unreachable model is an error at this point.

    Returns:
        Initialized AladdinCore instance.
    """
    config = None
    if config_path:
        config = load_config(Path(config_path))

    core = AladdinCore(config=config, provider=provider, memory_manager=memory_manager)
    if auto_initialize and memory_manager is None:
        core.initialize(require_model)
    return core
