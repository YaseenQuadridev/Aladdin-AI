# Aladdin AI — Architecture Decision Records (ADR)

**Document ID:** ADR-ALADDIN-001  
**Version:** 1.1-CORRECTED  
**Status:** PROPOSED  
**Date:** 2025-01-16 (Corrected 2025-01-XX)  
**Author:** Lead Systems Architect (AI-assisted)  
**Classification:** Internal — Architecture Decisions

---

## Table of Contents

1. [ADR-001: Monolithic Single-Process Architecture](#adr-001-monolithic-single-process-architecture)
2. [ADR-002: SQLite as Primary Data Store](#adr-002-sqlite-as-primary-data-store)
3. [ADR-003: Python as Implementation Language](#adr-003-python-as-implementation-language)
4. [ADR-004: Provider Abstraction for AI Models](#adr-004-provider-abstraction-for-ai-models)
5. [ADR-005: Dynamic Permission Classification](#adr-005-dynamic-permission-classification)
6. [ADR-006: Keyword Search for V1 Knowledge Base](#adr-006-keyword-search-for-v1-knowledge-base)
7. [ADR-007: No Background Services in V1](#adr-007-no-background-services-in-v1)
8. [ADR-008: Synchronous Core Architecture](#adr-008-synchronous-core-architecture)
9. [ADR-009: CLI as V1 Primary Interface](#adr-009-cli-as-v1-primary-interface)
10. [ADR-010: Local-First Data Storage by Default](#adr-010-local-first-data-storage-by-default)
11. [ADR-011: Ephemeral Conversation Context and Structured Memory](#adr-011-ephemeral-conversation-context-and-structured-memory)
12. [Decision Required](#decision-required)

---

## ADR-001: Monolithic Single-Process Architecture

| Field | Value |
|-------|-------|
| **ID** | ADR-001 |
| **Title** | Monolithic Single-Process Architecture |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Foundational |

### Context

Aladdin AI is a personal assistant for a single user on a Windows laptop. The owner intends to develop it incrementally with AI assistance. The system must be resource-conscious and simple to reason about.

### Problem

How should the system be structured at the highest level? Should it use microservices, a modular monolith, a plugin-based architecture, or something else?

### Decision

**Aladdin V1 shall be a single-process, modular monolith.** All components (interface, orchestrator, memory, knowledge base, tools, logging) run in one Python process. Components communicate via in-memory method calls, not network APIs or message queues.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **Microservices** | Massive overkill for a single-user system. Requires orchestration, networking, and operational complexity. Violates simplicity principle. |
| **Plugin architecture with dynamic loading** | Adds complexity for V1. We can add dynamic tool loading later without a full plugin framework. |
| **Client-server (local API + frontend)** | Adds a network boundary where none is needed. The CLI can call Python directly. Re-evaluate for GUI (V1.x). |
| **Multi-process architecture** | IPC overhead is unnecessary. Python's GIL is not a bottleneck for I/O-bound AI API calls. |

### Reasons for Decision

1. **Simplicity:** A single process is easier to debug, test, and reason about.
2. **Resource efficiency:** No inter-process communication, no duplicate memory footprints, no background services.
3. **Deployment:** One command to run (`python -m aladdin`). No setup scripts, no service management.
4. **Development speed:** Method calls are faster to implement and test than HTTP/gRPC APIs.
5. **Extensibility:** The modular structure within the monolith allows future extraction if needed. Components have clean interfaces.

### Consequences

- **Positive:** Fast development, low resource use, simple debugging.
- **Negative:** Cannot scale horizontally (irrelevant for personal use). A crash in one component brings down the whole system (mitigated by error handling and fast restart).
- **Neutral:** If V2 ever needs a web UI, a lightweight local HTTP server can be added as an additional interface layer without changing the core.

### Risks

| Risk | Mitigation |
|------|------------|
| Memory leak in one component affects whole process | Profile regularly; use context managers; restart is acceptable for personal use. |
| Blocking I/O stalls the whole process | Use timeouts; consider threading for I/O-bound operations (web requests, file reads). |

### Revisit Conditions

- If background task execution becomes a core feature and needs isolation from the main process.
- If a web UI requires a separate frontend process.
- If local model inference needs GPU isolation.

### Related Requirements

- PRD-FR-001, PRD-NFR-003, PRD-NFR-004, PRD-RES-004
- ENG-COMP-003, ENG-PRIN-001, ENG-PRIN-004

---

## ADR-002: SQLite as Primary Data Store

| Field | Value |
|-------|-------|
| **ID** | ADR-002 |
| **Title** | SQLite as Primary Data Store |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Data Layer |

### Context

Aladdin needs durable storage for approved structured memories, knowledge base data, audit/security records, and configuration. Active conversation context is temporary process state, not persistent data.

### Problem

What storage technology should be used for V1? The choice affects complexity, resource use, backup strategy, and future flexibility.

### Decision

**Aladdin V1 shall use SQLite (embedded, file-based) as its sole persistent data store for approved structured memories, knowledge base indexing, audit/security records, and configuration.** Completed conversation transcripts and active-session context are not persistent SQLite records. SQLite FTS5 is used for full-text search in the knowledge base. ADR-011 defines the transcript-retention policy.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **PostgreSQL** | Requires a server process, user setup, and ongoing administration. Overkill for single-user personal data. |
| **MongoDB** | Same as PostgreSQL — requires server process. Document model offers no clear advantage over SQLite for our structured data. |
| **JSON files on disk** | No transaction support, no querying capability, prone to corruption on crash, difficult to search. |
| **ChromaDB / Pinecone (vector DB)** | V1 uses keyword search, not semantic search. Adding a vector DB in V1 would be premature. Re-evaluate for V2 semantic search. |
| **LevelDB / RocksDB** | Key-value stores lack the querying and FTS capabilities needed for structured memory and the knowledge base. |

### Reasons for Decision

1. **Zero configuration:** SQLite is included in Python's standard library. No installation or setup required.
2. **No background process:** The database is a file. No daemon runs when Aladdin is not active.
3. **ACID transactions:** Ensures data integrity for preferences and audit logs.
4. **Adequate performance:** SQLite handles millions of rows comfortably on a laptop — far beyond V1 needs.
5. **FTS5 extension:** Provides full-text search for the knowledge base without additional dependencies.
6. **Backup simplicity:** A database backup is a file copy.

### Consequences

- **Positive:** Minimal dependencies, zero admin overhead, reliable, well-understood.
- **Negative:** SQLite has limited concurrent write performance (mitigated by single-user design). Not ideal for vector search (V2 will need an embedding strategy, possibly sqlite-vec or a separate index).
- **Neutral:** Schema migrations must be managed manually (engineered via a simple migration system).

### Risks

| Risk | Mitigation |
|------|------------|
| Database file corruption | WAL mode + periodic backups. |
| FTS5 not available on some builds | Detect at startup; fall back to simple LIKE search with warning. |
| V2 semantic search needs vectors | Design knowledge base with swappable backend (ENG-SCALE-002). |

### Revisit Conditions

- Knowledge base exceeds 10,000 documents and search latency degrades.
- User requires concurrent access from multiple processes.
- Semantic search requires a vector index that SQLite cannot support efficiently.

### Related Requirements

- PRD-FR-020, PRD-NFR-007, PRD-DATA-001, PRD-RES-004
- ENG-COMP-012, ENG-DATA-010, ENG-DATA-011, ENG-SCALE-002

---

## ADR-003: Python as Implementation Language

| Field | Value |
|-------|-------|
| **ID** | ADR-003 |
| **Title** | Python as Implementation Language |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Platform |

### Context

The owner is developing Aladdin on a Windows laptop using AI assistance. The choice of language determines the entire ecosystem, library availability, and development experience.

### Problem

What programming language should be used for V1? This is a foundational decision affecting development speed, library availability, AI integration ease, and resource efficiency.

### Decision

**Aladdin V1 shall be implemented in Python 3.10+.**

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **TypeScript / Node.js** | Good for web UIs, but AI/ML ecosystem is weaker than Python. File system and shell tool integration is more complex cross-platform. |
| **Rust** | Excellent performance and safety, but steeper learning curve, slower development velocity, fewer AI SDKs. Re-evaluate for performance-critical components in V2+. |
| **Go** | Good for services and CLI tools, but AI/ML ecosystem is limited. Less suitable for rapid prototyping. |
| **C# / .NET** | Native Windows integration is good, but cross-platform AI libraries are less mature. Heavier runtime. |
| **Java / Kotlin** | Too heavy for a personal CLI tool. JVM startup and memory overhead violate resource constraints. |

### Reasons for Decision

1. **AI ecosystem:** Python is the dominant language for AI integration. All major providers (OpenAI, Anthropic, local models via llama.cpp) have first-class Python SDKs.
2. **Development velocity:** Rapid prototyping, excellent for AI-assisted development.
3. **Library richness:** SQLite, HTTP clients, HTML parsing, PDF extraction, and CLI frameworks are all mature and well-documented.
4. **Kimi Works compatibility:** **OPEN — REQUIRES VALIDATION.** Kimi Works may expose a Python SDK or REST API; this cannot be confirmed from available documentation. If Kimi Works is unavailable, an OpenAI-compatible provider serves as the V1 primary.
5. **Cross-platform:** Python runs well on Windows without WSL.

### Consequences

- **Positive:** Fast development, vast library ecosystem, easy AI integration.
- **Negative:** Python's GIL limits true parallelism (acceptable for I/O-bound assistant). Slower than compiled languages (acceptable for V1). Type safety is opt-in (mitigated by Pydantic and mypy).
- **Neutral:** Distribution requires Python installation or bundling (PyInstaller in V1.x).

### Risks

| Risk | Mitigation |
|------|------------|
| Dependency hell | Use `pyproject.toml`, pin versions, minimal dependencies. |
| Performance issues | Profile before optimizing; extract hot paths to Rust/C in V2 if needed. |
| Windows path handling issues | Use `pathlib` consistently; canonicalize paths per ENG-PATH-001; test on Windows. |

### Revisit Conditions

- Performance requirements cannot be met with Python.
- A critical component (e.g., local model inference) has a significantly better native implementation.

### Related Requirements

- PRD-NFR-016, PRD-RES-001, CONS-001
- ENG-DEP-002, ENG-DEP-005

---

## ADR-004: Provider Abstraction for AI Models

| Field | Value |
|-------|-------|
| **ID** | ADR-004 |
| **Title** | Provider Abstraction for AI Models |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Intelligence Layer |

### Context

Aladdin relies on external AI providers for language understanding and generation. The owner intends to use Kimi Works free local version, but this may have limitations (rate limits, availability, capability gaps). Future versions may need to switch or combine providers.

### Problem

How should Aladdin integrate with AI models? Should it be tightly coupled to one provider, or should there be an abstraction layer?

### Decision

**Aladdin shall implement an abstract `BaseProvider` interface, with concrete implementations for each supported AI provider.** The orchestrator and prompt assembler interact only with `BaseProvider`, never with provider-specific APIs directly.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **Direct integration with Kimi Works only** | Creates vendor lock-in. If Kimi Works changes its API, is unavailable, or has rate limits, the system breaks. |
| **Use LangChain / LiteLLM** | Adds a heavy dependency for V1. These libraries have their own abstractions and complexity. We can adopt them in V2 if the custom abstraction proves insufficient. |
| **OpenAI-compatible API only** | Not all providers are OpenAI-compatible. Kimi Works may have a native API that differs. |

### Reasons for Decision

1. **Replaceability:** Switching providers requires only a new class implementation, no changes to orchestration logic.
2. **Testing:** Mock providers enable comprehensive unit and integration testing without API keys.
3. **Fallback:** Multiple providers can be configured; the system tries each in order.
4. **Simplicity:** A custom interface is ~100 lines of code — far lighter than adopting LangChain for V1.

### Consequences

- **Positive:** No vendor lock-in. Easy to test. Supports fallback.
- **Negative:** Must maintain provider-specific code for each new provider (minimal cost — typically <200 lines per provider).
- **Neutral:** Feature parity across providers is not guaranteed (e.g., tool calling support varies). The abstraction normalizes common cases; provider-specific features are accessed via optional parameters.

### Risks

| Risk | Mitigation |
|------|------------|
| Provider API changes break integration | Monitor provider changelogs; version-pin SDKs; health checks detect breakage early. |
| Feature mismatch between providers (e.g., tool calling) | Abstract to lowest common denominator for V1; expose advanced features via provider-specific params in V1.x. |
| **Kimi Works interface unknown** | **OPEN — REQUIRES VALIDATION.** The Kimi Works provider (`kimi.py`) cannot be implemented until its API is confirmed. Design the abstraction to accept OpenAI-compatible providers as the V1 primary if Kimi Works remains unavailable. |

### Revisit Conditions

- If maintaining provider integrations becomes burdensome (consider LiteLLM as a backend).
- If a unified local inference framework (e.g., llama.cpp Python bindings) becomes the primary path.
- When Kimi Works API is validated and the `kimi.py` provider can be fully implemented.

### Related Requirements

- PRD-AI-001, PRD-AI-002, PRD-AI-008, PRD-NFR-012
- ENG-COMP-005, ENG-INTF-001, ENG-INTF-002, ENG-DATA-006

---

## ADR-005: Dynamic Permission Classification

| Field | Value |
|-------|-------|
| **ID** | ADR-005 |
| **Title** | Dynamic Permission Classification |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 (Corrected) |
| **Classification** | Security |

### Context

Aladdin can execute tools that affect the user's system (file operations, web requests, knowledge base operations). A permission model is needed to balance capability with safety. The original design used a static three-tier classification, but the adversarial audit revealed that a tool's risk level depends on its arguments — for example, `write_file` to the workspace directory is different from `write_file` to `C:\Windows\System32`.

### Problem

How should Aladdin decide when to ask for user confirmation? A static per-tool classification is too coarse because the same tool can be safe or dangerous depending on its target path, operation type, and configuration. A per-action confirmation model is too annoying for routine safe operations.

### Decision

**Aladdin V1 shall implement a two-layer permission model:**

1. **`base_classification`:** Every tool has a static default classification into three tiers — `safe`, `confirm`, and `dangerous`.
2. **`effective_permission`:** At execution time, the **Permission Evaluator** (ENG-COMP-013) computes the effective permission level by combining the `base_classification` with runtime context:
   - Target path (inside workspace vs. outside, system directories, user data)
   - Operation type (read vs. write vs. delete)
   - Configuration overrides (`aladdin.yaml` user preferences)

The effective permission determines the actual confirmation behavior:
- **safe effective:** Execute without confirmation.
- **confirm effective:** Execute after one-time per-session confirmation (user can revoke).
- **dangerous effective:** Execute only after explicit per-action confirmation with full detail display.

**Enforcement is in application code, not in the AI model.** The model may request a tool; the executor checks the effective permission independently before execution. Every protected invocation is evaluated before execution. Missing context, an unknown tool, malformed input, or evaluator failure denies execution. Confirmation requirements come from trusted tool policy and authorization state; model output and caller-supplied flags cannot bypass them.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **Binary safe/unsafe** | Too coarse. Reading a file is very different from deleting system files. Either everything asks (annoying) or too much is automatic (unsafe). |
| **Per-user-configurable policy for every tool** | Too complex for V1. The two-layer system is simple and covers 95% of cases. Fine-grained ACL can be added in V2. |
| **AI decides whether to ask** | Unreliable. Model hallucinations or prompt injection could bypass safety. Human-in-the-loop for dangerous actions is non-negotiable. |
| **Capability-based security (e.g., seccomp, AppArmor)** | Platform-specific, complex to set up on Windows, overkill for V1. Consider for V2 hardening. |
| **Static three-tier only (original design)** | Insufficient. The audit demonstrated that `read_file` on a workspace file is safe, but `read_file` on a sensitive config file may warrant confirmation. Static classification cannot represent this. |

### Reasons for Decision

1. **Usability:** Safe tools and safe paths run without friction.
2. **Safety:** Dangerous tools and dangerous paths always require explicit approval.
3. **Transparency:** The classification is explicit and auditable.
4. **Simplicity:** The base tier is easy to understand; the dynamic evaluator adds one deterministic computation step.
5. **Determinism:** Effective permission is computed by code, not by model inference. No guesswork.

### Consequences

- **Positive:** Clear safety boundary that adapts to context. Users trust the system because dangerous actions are gated. Path-dependent permissions are enforceable.
- **Negative:** The Permission Evaluator adds a small amount of complexity. Must be thoroughly tested (TS-TOOL-016).
- **Neutral:** Classification remains tool-centric. User-specific per-directory ACLs can be added in V2.

### Risks

| Risk | Mitigation |
|------|------------|
| Tool misclassified as safe when it should be confirm | Review all tool `base_classification` values in security audit. Default to "confirm" when in doubt. |
| User blindly confirms dangerous actions | Display full command/details. Require typed "yes" (not just Enter). Log for review. |
| Prompt injection tricks model into bypassing confirmation | Confirmation is enforced by code, not the model. Model can request a tool; executor checks effective permission independently. |
| Path traversal bypasses workspace boundary | Canonicalize all paths (ENG-PATH-001, ENG-PATH-002). Reject paths outside workspace unless explicitly permitted. |

### Revisit Conditions

- If user requests fully automated operation for specific trusted tasks.
- If per-user per-directory ACLs are needed.
- If sandboxed execution (e.g., restricted shell whitelist) is implemented in V1.x.

### Related Requirements

- PRD-FR-011, PRD-SAF-001, PRD-SAF-002, PRD-SAF-003, PRD-SAF-004, PRD-NFR-008
- ENG-COMP-008, ENG-COMP-009, ENG-COMP-013, ENG-SEC-001, ENG-SEC-002

### Change Log (from ADR-005 v1.0)

- **2025-01-XX:** Replaced static three-tier classification with two-layer dynamic model (`base_classification` + `effective_permission` via Permission Evaluator ENG-COMP-013). This resolves the audit finding that static classifications conflict with path-dependent behavior (e.g., `read_file` inside vs. outside workspace).

---

## ADR-006: Keyword Search for V1 Knowledge Base

| Field | Value |
|-------|-------|
| **ID** | ADR-006 |
| **Title** | Keyword Search for V1 Knowledge Base |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Knowledge Layer |

### Context

Aladdin needs to retrieve information from ingested documents. Semantic search (embeddings) is the state-of-the-art approach, but it introduces complexity and resource requirements.

### Problem

Should V1 implement semantic search with embeddings, or is keyword-based search sufficient for the initial release?

### Decision

**V1 shall use keyword-based full-text search (SQLite FTS5) for the knowledge base.** Semantic search with embeddings is deferred to V2.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **Semantic search with local embeddings (sentence-transformers)** | Requires downloading and running an embedding model (~100MB–1GB, RAM and disk). Adds latency to ingestion. Overkill for V1 document count. |
| **Semantic search with API embeddings (OpenAI, etc.)** | Requires network calls and API costs for every ingestion and query. Violates local-first and free-resource principles for V1. |
| **Hybrid search (keyword + semantic)** | Combines the complexity of both. Defer to V2. |
| **Simple substring search (LIKE queries)** | Too slow and inaccurate for even modest document collections. FTS5 is a minimal-effort upgrade. |

### Reasons for Decision

1. **Resource efficiency:** No embedding model to download, load, or run. FTS5 is built into SQLite.
2. **Simplicity:** Ingestion is just text extraction + INSERT. No vector math, no dimensionality concerns.
3. **Sufficient for V1 scale:** Keyword search works well for 1,000 documents when users search for specific terms.
4. **Foundation for V2:** The document storage and retrieval pipeline is established. Swapping the search backend later is straightforward.

### Consequences

- **Positive:** Fast implementation, no extra dependencies, no model loading.
- **Negative:** Cannot find conceptually related content without keyword overlap (e.g., "automobile" won't match "car" unless synonyms are handled).
- **Neutral:** V1.x may add basic synonym expansion; V2 will add semantic search.

### Risks

| Risk | Mitigation |
|------|------------|
| User expects semantic search and is disappointed | Document the limitation clearly; set expectations that V2 will improve this. |
| Keyword search returns too many or too few results | Tune FTS5 tokenization; allow user to refine queries; use ranking. |

### Revisit Conditions

- V1.x: If synonym expansion or basic embeddings become feasible with minimal overhead.
- V2: When semantic search is prioritized.

### Related Requirements

- PRD-FR-013, PRD-FR-014, PRD-FR-015, PRD-NFR-015, PRD-RES-002
- ENG-COMP-007, ENG-DATA-007, ENG-SCALE-001

---

## ADR-007: No Background Services in V1

| Field | Value |
|-------|-------|
| **ID** | ADR-007 |
| **Title** | No Background Services in V1 |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Deployment |

### Context

The owner runs Aladdin on a Windows laptop. Background processes consume resources even when not in use and may be killed by the OS or antivirus software.

### Problem

Should Aladdin run as a background service (daemon) that is always on, or should it run only when the user explicitly starts it?

### Decision

**V1 shall not install or require any background services, daemons, or auto-start processes.** Aladdin runs only when the user explicitly starts it and exits when the user closes it.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **Windows Service / systemd daemon** | Requires installation, privileges, and ongoing resource use. Complicates development and debugging. |
| **Scheduled tasks (cron / Task Scheduler)** | V1 does not support scheduled tasks. This may be added in V1.x but will be opt-in, not mandatory. |
| **Tray icon app running constantly** | Consumes RAM and CPU. Re-evaluate if a GUI is added in V1.x, but even then, closing the window should exit the process. |

### Reasons for Decision

1. **Resource conservation:** A personal laptop assistant should not compete with other applications for RAM and CPU.
2. **Simplicity:** No service management, no installation scripts, no privilege elevation.
3. **Predictability:** User knows exactly when Aladdin is running.
4. **Debugging:** Easier to attach debugger, inspect logs, and restart.

### Consequences

- **Positive:** Zero idle resource use. Simple deployment.
- **Negative:** No "always-on" features (e.g., proactive notifications, monitoring). These are deferred to V1.x with explicit opt-in.
- **Neutral:** Approved structured memories and other retained data persist in SQLite; active conversation context remains in process memory and is discarded at session end. Restart does not restore a transcript.

### Risks

| Risk | Mitigation |
|------|------------|
| User expects proactive behavior ("tell me when X happens") | Document that proactive features are V1.x. Offer manual checks in V1. |
| Slow startup perceived as inconvenient | Optimize startup (< 5 seconds). Most state is in SQLite, which opens instantly. |

### Revisit Conditions

- V1.x: When background task scheduling is implemented.
- V2: If always-on monitoring becomes a core use case.

### Related Requirements

- PRD-RES-004, CONS-002, PRD-NFR-004
- ENG-DEP-003

---

## ADR-008: Synchronous Core Architecture

| Field | Value |
|-------|-------|
| **ID** | ADR-008 |
| **Title** | Synchronous Core Architecture |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Concurrency |

### Context

Python supports both synchronous and asynchronous (`asyncio`) programming. Async can improve I/O-bound performance but adds complexity.

### Problem

Should Aladdin's core architecture be synchronous or asynchronous? Should it use `asyncio`, `threading`, or plain blocking code?

### Decision

**V1 core architecture shall be synchronous.** The orchestrator, memory manager, and tool executor use blocking calls. I/O-bound operations (AI provider API calls, web requests) may use `httpx` with optional threading to avoid blocking the CLI, but the logical flow is sequential.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **Full asyncio architecture** | Adds complexity (`async`/`await` contagion, event loop management, harder debugging). For a single-user CLI, the concurrency benefits are marginal. |
| **Multi-threaded core** | Python's GIL limits parallelism. Threads add synchronization complexity without significant benefit for our workload. |
| **Reactive / event-driven architecture** | Over-engineered for V1. Event loops and reactive streams are powerful but harder to reason about and debug. |

### Reasons for Decision

1. **Simplicity:** Synchronous code is easier to write, read, debug, and test.
2. **Adequate performance:** For a single-user assistant, sequential processing is fast enough. AI API latency dominates response time, not local CPU.
3. **Developer experience:** AI-assisted development works better with straightforward flow.
4. **Tool execution:** Many tools (file operations, web requests) are inherently synchronous. Wrapping them in async adds boilerplate.

### Consequences

- **Positive:** Simple, testable, debuggable code.
- **Negative:** A slow tool (e.g., large file read, slow API) blocks the entire turn. Mitigated by timeouts and the fact that only one user is waiting.
- **Neutral:** V1.x GUI may introduce async for responsiveness, but this can be isolated to the interface layer.

### Risks

| Risk | Mitigation |
|------|------------|
| Tool timeout hangs the app | Enforce timeouts on all I/O. Use `signal` or `threading.Timer` for hard limits on sync code. |
| Web search is slow, user sees no feedback | Display "Searching..." before the blocking call. |

### Revisit Conditions

- If V1.x adds a GUI that requires non-blocking UI updates.
- If multiple concurrent tool executions become a requirement.
- If a local model inference needs to run in parallel with other tasks.

### Related Requirements

- PRD-NFR-002, PRD-NFR-005
- ENG-PRIN-001, ENG-PERF-001

---

## ADR-009: CLI as V1 Primary Interface

| Field | Value |
|-------|-------|
| **ID** | ADR-009 |
| **Title** | CLI as V1 Primary Interface |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | User Interface |

### Context

Aladdin needs a user interface. The owner is technical and comfortable with command-line tools.

### Problem

What interface should V1 use? CLI, TUI (text user interface), web UI, or native GUI?

### Decision

**V1 shall use a simple command-line interface (CLI) as its primary and only interface.** Input is via standard input; output is via standard output with optional formatting via `rich`.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **TUI (Textual, curses, etc.)** | Adds dependency and complexity. Full-screen interfaces can be finicky on Windows. Re-evaluate if CLI feels too limited. |
| **Web UI (Flask/FastAPI + browser)** | Requires running a local web server, dealing with CORS, browser tabs, and frontend code. Too much for V1. |
| **Native GUI (PyQt, Tkinter, etc.)** | Heavy dependencies, platform-specific issues, much more code. Defer to V1.x. |
| **Voice interface** | Requires speech recognition and synthesis libraries. Complex and error-prone. Future only. |

### Reasons for Decision

1. **Simplicity:** No frontend framework, no browser, no event loops beyond Python's standard input.
2. **Reliability:** CLI works everywhere Python runs, including SSH sessions.
3. **Development speed:** Can be implemented in hours, not days.
4. **Resource efficiency:** No GPU for rendering, no browser memory overhead.
5. **Foundation:** The orchestrator is interface-agnostic. A GUI can be added later as a new interface layer.

### Consequences

- **Positive:** Fastest path to a working V1. Lowest resource use.
- **Negative:** Less accessible to non-technical users (not a concern for V1 target user). No rich visual elements.
- **Neutral:** V1.x may add a simple web UI or TUI without changing core logic.

### Risks

| Risk | Mitigation |
|------|------------|
| User experience feels primitive | Use `rich` for colored output, markdown rendering, and progress indicators. |
| No support for file drag-and-drop | Accept file paths as text input. |

### Revisit Conditions

- V1.x: When a GUI or web UI is prioritized.
- If the owner requests a richer interface before V1 ships.

### Related Requirements

- PRD-FR-001, PRD-NFR-013, PRD-NFR-014
- ENG-COMP-001, ENG-DEP-005

---

## ADR-010: Local-First Data Storage by Default

| Field | Value |
|-------|-------|
| **ID** | ADR-010 |
| **Title** | Local-First Data Storage by Default |
| **Status** | PROPOSED |
| **Date** | 2025-01-16 |
| **Classification** | Privacy / Data Governance |

### Context

The owner values privacy and wants control over personal data. Many AI assistants store conversation history and preferences on vendor servers.

### Problem

Where should Aladdin store user data (conversations, preferences, knowledge base, audit logs)?

### Decision

**Persistent personal data shall be stored locally by default.** Approved structured memories and retained knowledge data are not sent externally except when the Core includes the minimum relevant information in a provider request. Active conversation context exists only in process memory; the current request may be sent to the configured provider for inference.

### Alternatives Considered

| Alternative | Reason Rejected |
|-------------|-----------------|
| **Cloud-synced storage (encrypted)** | Adds complexity, requires cloud account, network dependency. May be offered as an opt-in V2 feature. |
| **Hybrid local + cloud** | Violates the default privacy principle. Cloud can be opt-in, not default. |
| **Server-based personal assistant** | Requires server infrastructure, networking, and ongoing maintenance. Not suitable for a laptop-based personal system. |

### Reasons for Decision

1. **Privacy:** User data never leaves the machine unless explicitly sent to an AI provider for inference.
2. **Control:** User owns all data. Can export, delete, or back up at any time.
3. **Reliability:** Works offline (for local operations). No network dependency for data access.
4. **Cost:** No cloud storage fees.

### Consequences

- **Positive:** Maximum privacy. No vendor lock-in for data. Offline capability for local features.
- **Negative:** No cross-device sync (unless user manually syncs the data directory). Data is lost if the laptop is destroyed and not backed up.
- **Neutral:** AI provider API calls inherently send prompt data. This is unavoidable but limited to the minimum necessary. User is informed of this.

### Risks

| Risk | Mitigation |
|------|------------|
| Data loss due to hardware failure | Automatic local backups; user can configure cloud backup of the data directory if desired. |
| AI provider retains prompt data | Use providers with clear no-training policies; avoid sending sensitive data if concerned. |
| User wants cross-device access | Document manual sync options; consider optional encrypted sync in V2. |

### Revisit Conditions

- V2: If encrypted cloud sync or multi-device access is requested.
- If a local model eliminates the need for any external data transmission.

### Related Requirements

- PRD-DATA-001, PRD-DATA-002, PRD-DATA-003, PRD-DATA-004, CONS-004
- ENG-DATA-010, ENG-SEC-003, ENG-SEC-004

---

## ADR-011: Ephemeral Conversation Context and Structured Memory

| Field | Value |
|-------|-------|
| **ID** | ADR-011 |
| **Title** | Ephemeral Conversation Context and Structured Memory |
| **Status** | PROPOSED - D-001 owner-approved; cross-document review complete; formal ADR review and implementation verification pending |
| **Date** | 2026-12-09 |
| **Classification** | Privacy / Data Governance |

### Context

The existing PRD, ADR-002, engineering schema, and tests describe saving and restoring conversation transcripts. The owner has approved D-001, which applies to the existing CLI and any future desktop interface through the same Core. Persistent personal information belongs in controlled structured memory, not a transcript archive.

### Decision

1. The Core may retain the active conversation in process memory so follow-up messages work.
2. The Core, CLI, and future interfaces must not write completed user, assistant, tool, or system conversation messages to a persistent transcript archive. A restart begins without previous transcript context.
3. Persistent user information is limited to supported structured memories that follow the applicable approval, classification, provenance, ownership, inspection, correction, and deletion rules.
4. A model can request relevant memory only through an explicitly registered Core-controlled interface. The Core validates the request, authorization, classification, and relevance. The model cannot query storage directly.
5. The Core must not inject the entire preference or memory store into every prompt.
6. A conversation, its tool results, or a generated session summary must not be silently converted into persistent memory.
7. Retention of non-transcript session summaries remains unresolved under OQ-010. Whether particular inferred memories may persist automatically remains unresolved under OQ-012. No permanent rule is inferred here; automatic inferred-memory implementation remains on hold pending that decision.
8. Existing sessions and conversation_turns rows are a migration concern. This task does not read or modify the owner's live database. The migration must stop restoration and writes, and the owner must review the safe cleanup approach under OQ-011 before legacy records are destroyed.
9. This decision does not change ADR-009's V1 CLI interface decision. Any later desktop interface must use the same Core policy.

### Consequences

- Multi-turn context is temporary and lost when the active session ends.
- Approved structured memories and other explicitly retained data may persist locally.
- Memory retrieval, writes, and deletion remain backend responsibilities.
- Existing code and tests that expect transcript persistence must be updated.
- Full D-001 compliance is blocked until legacy transcript handling and the open memory-policy questions are resolved.

### Related Requirements

- PRD-FR-002, PRD-FR-003, PRD-FR-005 through PRD-FR-008, PRD-AI-004, PRD-DATA-001, PRD-DATA-003 through PRD-DATA-006
- ENG-COMP-003, ENG-COMP-004, ENG-COMP-006, ENG-DATA-001, ENG-DATA-007, ENG-DATA-008, ENG-DATA-012
- TS-CONV-002, TS-CONV-003, TS-MEM-001, TS-MEM-006, TS-MEM-007, TS-MEM-008, TS-DATA-001

---

## ADR-012: A desktop window with Qt Quick

- **Status:** Accepted by the owner on 2027-01-01.

### Context

Aladdin had a text chat only. The owner asked for a Windows desktop app that keeps the backend and every rule as they are.

### Decision

The window is made with Qt Quick (PySide6-Essentials and shiboken6) in `src/aladdin/desktop/` and runs in the same Python program as the core, with no local server. The packages live in `D:\Aladdin-desktop-venv` and are an optional extra, so the terminal does not need them. The owner also approved these points:

- The window may start a `/do` task, from typed text only, with the same questions and the same stop key.
- A button may open the microphone. Until then only Enter did.
- Settings are shown and cannot be changed in the window at first.
- Aladdin may download a model through Ollama on this computer, after a yes for each download.
- Only one window is open at a time.

### Consequences

- The window shows what the core does. It decides nothing about permissions.
- No file of the backend was changed for it, as the owner asked. `desktop/beside_core.py` reads two private parts of the core, so a change there can break the window. Tests cover both.
- The terminal does not know about the window. Both at once would share one activity log and one Chrome profile.
- `Aladdin.exe` starts the window as `pythonw.exe`, which the rules of `/do` block. So a task cannot press buttons in Aladdin's own window. Without that, computer control stays off in the window.
- Text from a model or a website is shown as plain text, so it cannot load anything.
- No conversation is written to disk (D-001).

---

## Decision Required

The following decisions are important but have NOT been fully resolved. They are recorded here to ensure they are not forgotten or silently assumed.

### DR-001: Web Search Provider

- **Context:** Aladdin needs a web search tool.
- **Options:** DuckDuckGo scraping (free, no key, fragile), Bing API (requires key, reliable), Google Custom Search (requires key, paid), SearXNG instance (self-hosted).
- **Status:** PROPOSED — DuckDuckGo for V1 due to zero configuration.
- **Blocking:** Validation that DuckDuckGo HTML scraping is reliable enough and does not violate terms of service.

### DR-002: Asynchronous Tool Execution Boundary

- **Context:** Some tools (web search) may be slow.
- **Options:** Keep core sync and accept blocking (simplest), use `threading` for I/O-bound tools, use `asyncio` for the provider layer only.
- **Status:** NOT YET DECIDED
- **Blocking:** Performance testing during implementation.

### DR-003: Configuration File Format

- **Context:** Aladdin needs a human-readable config file.
- **Options:** YAML (human-friendly, comments), TOML (standard for Python, simpler), JSON (no comments, verbose).
- **Status:** PROPOSED — YAML for user-facing config, TOML for `pyproject.toml`.
- **Blocking:** None; easily changed.

### DR-004: Exact Kimi Works Integration Method

- **Context:** Kimi Works free local version is the PROPOSED primary provider.
- **Options:** REST API, local SDK, file-based interface, MCP server.
- **Status:** **OPEN — REQUIRES VALIDATION.** The exact API endpoint, authentication method, request/response format, context window size, and SDK availability for Kimi Works have not been confirmed.
- **Blocking:** **Blocks provider implementation.** The `kimi.py` provider module cannot be written until this is resolved. If Kimi Works remains unavailable, an OpenAI-compatible provider must be selected as the V1 primary.
- **Validation needed:**
  1. What is the exact API endpoint and authentication method?
  2. Is there a Python SDK? If not, what is the REST interface?
  3. What are the rate limits and context window sizes?
  4. Does it support tool calling / function calling?

### DR-005: Restricted Shell Execution for V1.x

- **Context:** Unrestricted `execute_shell` was removed from V1 per security audit.
- **Options:** (a) Never add shell execution; (b) Add whitelist-only restricted shell in V1.x with explicit permitted commands, argument validation, working-directory restrictions, and mandatory confirmation; (c) Add sandboxed execution (e.g., Windows Sandbox, container) in V2.
- **Status:** **DEFERRED to V1.x.** The security risk of unrestricted shell execution on Windows exceeds its utility for V1.
- **Blocking:** V1 implementation is NOT blocked — shell execution is excluded from V1 scope.
- **Decision needed before V1.x:** Define the whitelist format, permitted commands, argument sanitization rules, and sandbox mechanism.

---

**End of ADR**
