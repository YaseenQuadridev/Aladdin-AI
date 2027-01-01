# Aladdin AI — Engineering Specification

**Document ID:** ENG-ALADDIN-001  
**Version:** 1.1 (Corrected)  
**Status:** CORRECTED — Pending Independent Review  
**Date:** 2025-01-16  
**Author:** Lead Systems Architect (AI-assisted)  
**Classification:** Internal — Technical Blueprint

---

## Table of Contents

1. [Purpose](#1-purpose)
2. [Scope](#2-scope)
3. [Architecture Principles](#3-architecture-principles)
4. [System Context](#4-system-context)
5. [High-Level Architecture](#5-high-level-architecture)
6. [Component Architecture](#6-component-architecture)
7. [Data Flow](#7-data-flow)
8. [AI / Model Architecture](#8-ai--model-architecture)
9. [Memory Architecture](#9-memory-architecture)
10. [Tool Architecture](#10-tool-architecture)
11. [Agent / Orchestration Architecture](#11-agent--orchestration-architecture)
12. [Storage Architecture](#12-storage-architecture)
13. [Configuration Architecture](#13-configuration-architecture)
14. [Security Architecture](#14-security-architecture)
15. [Windows Path Handling](#15-windows-path-handling)
16. [Resource Management](#16-resource-management)
17. [Error Handling](#17-error-handling)
18. [Observability](#18-observability)
19. [Performance Requirements](#19-performance-requirements)
20. [Deployment / Development Environment](#20-deployment--development-environment)
21. [Repository / Code Organization](#21-repository--code-organization)
22. [API / Interface Contracts](#22-api--interface-contracts)
23. [Dependency Management](#23-dependency-management)
24. [Versioning](#24-versioning)
25. [Migration / Upgrade Strategy](#25-migration--upgrade-strategy)
26. [Failure Recovery](#26-failure-recovery)
27. [Future Scalability](#27-future-scalability)
28. [Technical Debt Strategy](#28-technical-debt-strategy)
29. [Open Engineering Questions](#29-open-engineering-questions)

---

## 1. Purpose

This document is the primary technical blueprint for Aladdin AI. It specifies the architecture, components, interfaces, data flows, and implementation details required to satisfy the Product Requirements Document (PRD-ALADDIN-001). It is intended to be read by the implementing engineer (with AI assistance) and by any future maintainer.

**Goal:** Provide sufficient detail that a competent engineer can begin implementation without repeatedly asking for clarification.

**Status:** CORRECTED — This document has been revised based on adversarial audit findings. See `Documentation-Revision-Changelog.md` for details.

---

## 2. Scope

This specification covers:
- The V1 architecture and its extension points for V1.x and V2.
- All components, their responsibilities, inputs, outputs, and interfaces.
- Data flows for key operations.
- Security boundaries and permission models.
- Resource management strategies.
- Error handling and observability.
- Development and deployment practices.
- **Windows path normalization and validation strategy.**

This specification does NOT cover:
- Implementation code (pseudocode is provided only where necessary for clarity).
- Detailed UI/UX design (V1 interface is primarily CLI; GUI is V1.x).
- Specific AI model training or fine-tuning.
- Marketing or business strategy.

---

## 3. Architecture Principles

| ID | Principle | Application |
|----|-----------|-------------|
| ENG-PRIN-001 | **Simplicity before complexity** | Prefer a single-process monolith over services. Prefer SQLite over a database server. Prefer synchronous execution where async adds no value. |
| ENG-PRIN-002 | **Modular but not over-engineered** | Components have clear responsibilities and interfaces, but abstractions are introduced only when they solve a concrete problem. |
| ENG-PRIN-003 | **Local-first where practical** | Data stays local. Processing happens locally when feasible. External APIs are used only when local execution is impossible or clearly inferior. |
| ENG-PRIN-004 | **Resource-aware** | Every component must consider RAM, CPU, disk, and network. No component may assume unlimited resources. |
| ENG-PRIN-005 | **Replaceability** | AI providers, storage backends, and tools are replaceable via well-defined interfaces. |
| ENG-PRIN-006 | **Observable** | All significant behavior is logged or measurable. Silent failures are unacceptable. |
| ENG-PRIN-007 | **Testable** | Components are designed to be unit and integration testable. |
| ENG-PRIN-008 | **Secure by design** | Least privilege. Explicit confirmation for dangerous actions. Secrets are not hardcoded. |
| ENG-PRIN-009 | **Incremental development** | V1 must be shippable without V2 features. The architecture must support adding features without rewriting the foundation. |
| ENG-PRIN-010 | **Fail safe** | When in doubt, stop and ask. Do not execute unverified actions. |

---

## 4. System Context

Aladdin AI operates as a user-space application on a Windows laptop. It interacts with:

```
┌─────────────────────────────────────────────────────────────┐
│                      System Context                          │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│   ┌──────────┐        ┌──────────────┐        ┌──────────┐  │
│   │  User    │◄──────►│  Aladdin AI  │◄──────►│  AI      │  │
│   │          │  Text  │  (V1: CLI)   │  API   │  Provider│  │
│   └──────────┘        └──────┬───────┘        └──────────┘  │
│                              │                              │
│         ┌────────────────────┼────────────────────┐         │
│         ▼                    ▼                    ▼         │
│   ┌──────────┐        ┌──────────┐        ┌──────────┐     │
│   │  Local   │        │  Local   │        │  External│     │
│   │  Files   │        │  SQLite  │        │  Services│     │
│   │  & Tools │        │  Storage │        │  (Web)   │     │
│   └──────────┘        └──────────┘        └──────────┘     │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

**User:** Human operator via CLI (V1), potentially GUI (V1.x).

**AI Provider:** Primary is PROPOSED to be Kimi Works free local version. **OPEN — REQUIRES VALIDATION:** No API endpoint, authentication method, or SDK has been confirmed. Fallback providers (OpenAI, Anthropic, local LLM via llama.cpp) are V1.x.

**Local Files & Tools:** File system operations, web search via external API. **Unrestricted shell command execution is excluded from V1.**

**SQLite Storage:** Local embedded database for preferences, memory, knowledge base, logs.

**External Services:** Web search APIs, AI provider APIs, optionally external integrations (V2+).

---

## 5. High-Level Architecture

Aladdin V1 is a **single-process, modular monolith**. There are no microservices, no containers, and no background daemons. The application runs when the user starts it and exits when the user closes it.

```
User Input
    │
    ▼
┌─────────────────┐
│   Interface     │  ──► CLI (V1), GUI (V1.x)
│   Layer         │
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│  Input Parser   │  ──► Normalize, validate, detect special commands
│  & Router       │
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│   Orchestrator  │  ──► Decides: direct answer? tool? memory? knowledge?
│   (Core Loop)   │
└────────┬────────┘
         │
    ┌────┴────┐
    ▼         ▼         ▼
┌───────┐ ┌───────┐ ┌───────────┐
│Memory │ │Knowledge│ │  Tool     │
│Manager│ │ Base    │ │  Registry │
└───┬───┘ └───┬───┘ └─────┬─────┘
    │         │             │
    ▼         ▼             ▼
┌─────────────────────────────────┐
│      Prompt Assembler           │  ──► Builds the final prompt
│      (System + Context + Tools) │
└─────────────┬───────────────────┘
              │
              ▼
┌─────────────────────────────────┐
│      AI Provider Layer          │  ──► Abstracts Kimi / OpenAI / etc.
│      (with fallback)            │
└─────────────┬───────────────────┘
              │
              ▼
┌─────────────────────────────────┐
│      Response Parser            │  ──► Parse text, tool calls, errors
│      & Validator                │
└─────────────┬───────────────────┘
              │
         ┌────┴────┐
         ▼         ▼
    ┌────────┐ ┌────────┐
    │  Tool  │ │  User  │
    │Executor│ │Response│
    └───┬────┘ └────────┘
        │
        ▼
┌─────────────────┐
│   Audit Logger  │  ──► All actions logged
└─────────────────┘
```

**Key design decision:** The Orchestrator is a simple loop, not a multi-agent system. For V1, the cognitive load of multi-agent orchestration outweighs its benefits. The loop is:

1. Receive user input.
2. Load relevant memory and knowledge.
3. Assemble prompt (system + memory + knowledge + tools + history).
4. Call AI provider.
5. Parse response (text or tool call).
6. If tool call: validate, check permissions, execute, append result, goto 3 (with max iteration limit).
7. If text: present to user.
8. Update memory.
9. Log.

---

## 6. Component Architecture

### 6.1 Interface Layer

**ID:** ENG-COMP-001

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Accept user input and display system output. V1: CLI. V1.x: optional GUI. |
| **Inputs** | User keystrokes/text, system events. |
| **Outputs** | Displayed text, prompts for confirmation, status indicators. |
| **Dependencies** | Orchestrator, Configuration. |
| **Interfaces** | `send_message(user_text: str) -> None`, `display_response(response: Response) -> None`, `request_confirmation(action: ActionDescription) -> bool` |
| **Failure Modes** | Terminal closed unexpectedly → graceful shutdown via signal handler. |
| **Security** | Interface itself has no privileged access; all dangerous actions go through Orchestrator. |
| **Resource** | Minimal RAM/CPU. No background threads. |
| **Test Strategy** | Unit tests with mock input/output streams. |

**Related PRD:** PRD-FR-001, PRD-FR-002, PRD-NFR-013, PRD-NFR-014

### 6.2 Input Parser & Router

**ID:** ENG-COMP-002

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Normalize raw input, detect special commands (e.g., `/config`, `/memory`, `/exit`), and route to appropriate handlers. Non-command input is passed to Orchestrator. |
| **Inputs** | Raw user text. |
| **Outputs** | Parsed command or normalized user message. |
| **Dependencies** | Configuration (for command prefixes). |
| **Interfaces** | `parse_input(raw: str) -> Union[Command, UserMessage]` |
| **Failure Modes** | Unknown command → helpful error message listing available commands. |
| **Security** | Commands are validated against a whitelist. |
| **Resource** | Trivial. |
| **Test Strategy** | Unit tests for command parsing and routing. |

**Related PRD:** PRD-FR-001

### 6.3 Orchestrator (Core Loop)

**ID:** ENG-COMP-003

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Central controller. Decides how to process each user request: direct model call, memory retrieval, knowledge query, or tool execution. Manages the turn loop and enforces iteration limits. |
| **Inputs** | Parsed user message, active in-memory conversation context, available tools, and memory results returned through Core-controlled authorized retrieval. |
| **Outputs** | Final response to user, side effects (memory updates, tool executions, log entries). |
| **Dependencies** | Memory Manager, Knowledge Base, Tool Registry, AI Provider Layer, Prompt Assembler, Audit Logger. |
| **Interfaces** | `process_turn(user_message: str, session_id: str) -> Response` |
| **Failure Modes** | Infinite tool loop → max iteration limit (default 10). Model timeout → fallback or error. Corrupted memory → load defaults, log warning. |
| **Security** | All tool calls pass through permission checks. No direct external access. |
| **Resource** | Holds conversation context in memory. Must manage context window size. |
| **Test Strategy** | Integration tests with mocked dependencies. Test loop limits, error propagation. |

**Related PRD:** PRD-FR-002, PRD-FR-004, PRD-FR-010, PRD-AI-003, PRD-AI-004, PRD-AI-005

### 6.4 Prompt Assembler

**ID:** ENG-COMP-004

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Construct the final provider prompt from system instructions, persona, available tool schemas, relevant knowledge, active-session context, and only relevant authorized memory returned through the Core-controlled memory interface. |
| **Inputs** | System config, tool schemas, Core-authorized memory results, knowledge passages, and active-session context. |
| **Outputs** | Formatted prompt string (or message array) within context window. |
| **Dependencies** | Configuration, Memory Manager, Knowledge Base, Tool Registry. |
| **Interfaces** | `assemble_prompt(session: Session, tools: List[Tool], context_window: int) -> Prompt` |
| **Failure Modes** | Context too large: truncate the active session context or drop least-relevant knowledge. Do not persist a summary as a fallback. |
| **Security** | System instructions must be resistant to prompt injection. Sensitive data in context must be minimized. |
| **Resource** | Memory for holding the assembled prompt. Should stream or reference, not copy unnecessarily. |
| **Test Strategy** | Unit tests for token counting, truncation logic, schema inclusion. |

**Related PRD:** PRD-AI-003, PRD-AI-004

### 6.5 AI Provider Layer

**ID:** ENG-COMP-005

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Abstract interaction with AI models. Supports multiple providers via a common interface. Handles API calls, retries, timeouts, and fallback. |
| **Inputs** | Assembled prompt, model parameters (temperature, max_tokens). |
| **Outputs** | Raw model response (text + optional tool call). |
| **Dependencies** | Configuration (API keys, endpoints), network (for remote models). |
| **Interfaces** | `generate(prompt: Prompt, model: str, params: GenerationParams) -> ModelResponse` |
| **Failure Modes** | API timeout → retry with backoff (max 3). Rate limit → queue or fallback. Invalid API key → clear error. No providers available → graceful degradation message. |
| **Security** | API keys stored in secrets manager, never logged. Requests validated for injection. |
| **Resource** | Network I/O (blocking or async). Response streaming to reduce latency perception. |
| **Test Strategy** | Mock provider for unit tests. Integration tests with real APIs (manual). |

**Related PRD:** PRD-FR-004, PRD-AI-001, PRD-AI-002, PRD-AI-008, PRD-NFR-006

**Note on Kimi Works:** The exact API for Kimi Works free local version is **OPEN — REQUIRES VALIDATION**. The provider abstraction is designed to accommodate Kimi Works once its interface is confirmed. If Kimi Works is unavailable, an OpenAI-compatible provider must be configured as primary for V1.

### 6.6 Memory Manager

**ID:** ENG-COMP-006

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Manage persistent, supported structured user memories and preferences. Conversation context and session transcripts are owned by the in-process Core/session layer and are not persistent memory. |
| **Inputs** | Authorized memory-write requests and Core-controlled retrieval queries. |
| **Outputs** | Retrieved memory items, confirmation of writes. |
| **Dependencies** | Storage Layer (SQLite). |
| **Interfaces** | Structured memory CRUD and get_relevant_memories(query, authorization_context, limit) through Core; no model-facing database API. Writes require the applicable explicit user approval. Session-summary persistence remains unresolved under OQ-010; automatic inferred-memory persistence remains unresolved under OQ-012. |
| **Failure Modes** | DB locked -> retry with jitter and surface write failure. Corrupted record -> log and skip without reporting a successful write. |
| **Security** | Enforce authorization and classification at the backend boundary; preserve category, provenance, ownership, and supported metadata. |
| **Resource** | SQLite is disk-light, memory-efficient. Caches hot data in memory (LRU). |
| **Test Strategy** | Isolated SQLite tests for persistence, relevance, authorization, approval, correction, and deletion. |

**Related PRD:** PRD-FR-003, PRD-FR-005, PRD-FR-006, PRD-FR-007, PRD-FR-008

### 6.7 Knowledge Base

**ID:** ENG-COMP-007

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Store and retrieve ingested documents. V1: keyword-based search (SQLite FTS or inverted index). V2: semantic search (embeddings). |
| **Inputs** | Document ingestion requests (file paths), user queries. |
| **Outputs** | Relevant document passages with source citations. |
| **Dependencies** | Storage Layer (SQLite), File System (for ingestion). |
| **Interfaces** | `ingest_document(path: Path, metadata: Dict) -> bool`, `search(query: str, top_k: int) -> List[Passage]` |
| **Failure Modes** | File unreadable → log and skip. Index corruption → rebuild from stored docs. |
| **Security** | Only ingest files user explicitly points to. No automatic filesystem crawling. |
| **Resource** | Index size proportional to document corpus. Must be bounded. |
| **Test Strategy** | Unit tests with sample documents. Test retrieval precision. |

**Related PRD:** PRD-FR-013, PRD-FR-014, PRD-FR-015, PRD-NFR-015

### 6.8 Tool Registry

**ID:** ENG-COMP-008

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Maintain a registry of available tools. Each tool has a schema, implementation, and safety classification. Provides schema discovery for the AI provider. |
| **Inputs** | Tool registration requests (at startup or dynamically), tool execution requests. |
| **Outputs** | Tool schemas (for prompts), execution results. |
| **Dependencies** | Tool implementations, Configuration. |
| **Interfaces** | `register_tool(tool: Tool) -> None`, `get_tool_schemas() -> List[ToolSchema]`, `execute_tool(name: str, arguments: Dict, session: Session) -> ToolResult` |
| **Failure Modes** | Tool not found → clear error. Tool crashes → caught exception, error result. |
| **Security** | All tools classified by risk level. Dangerous tools require confirmation. Arguments validated against JSON schema before execution. |
| **Resource** | Tool implementations may consume arbitrary resources; timeouts enforced by executor. |
| **Test Strategy** | Unit tests for each tool. Integration tests for registry + executor. |

**Related PRD:** PRD-FR-009, PRD-FR-010, PRD-FR-011, PRD-FR-012, PRD-SAF-001, PRD-SAF-002, PRD-SAF-003, PRD-SAF-004

### 6.9 Tool Executor

**ID:** ENG-COMP-009

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Execute tool calls safely. Enforces timeouts, captures stdout/stderr, handles exceptions. For tools with effective permission "confirm" or "dangerous", blocks until user confirms. |
| **Inputs** | Validated tool call (name + arguments), session context, user confirmation status. |
| **Outputs** | Tool result (success or error), execution metadata (duration, resource use). |
| **Dependencies** | Tool Registry, Interface Layer (for confirmation), Audit Logger. |
| **Interfaces** | `execute(call: ToolCall, session: Session) -> ToolResult` |
| **Failure Modes** | Timeout → return timeout error. Permission denied → return auth error. Exception → return error with traceback (to log, not user). |
| **Security** | Permission evaluation occurs before execution. No privilege escalation. |
| **Resource** | Enforces CPU time and memory limits where OS permits. |
| **Test Strategy** | Unit tests with mock tools. Test timeout and error handling. |

**Related PRD:** PRD-FR-010, PRD-FR-011, PRD-SAF-004, PRD-SAF-005

### 6.10 Response Parser & Validator

**ID:** ENG-COMP-010

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Parse raw model responses into structured objects (text, tool call, error). Validate tool call arguments against schemas. |
| **Inputs** | Raw model response string. |
| **Outputs** | Parsed `Response` object (text or tool call). Validation errors if applicable. |
| **Dependencies** | Tool Registry (for schemas). |
| **Interfaces** | `parse(raw: str) -> Response`, `validate_tool_call(call: ToolCall) -> ValidationResult` |
| **Failure Modes** | Unparseable response → return error to Orchestrator, which may retry or ask user. Invalid tool arguments → reject and inform model (retry loop). |
| **Security** | Validates all tool arguments before execution. Rejects malformed or oversized inputs. |
| **Resource** | Minimal. |
| **Test Strategy** | Unit tests with sample model outputs (valid, invalid, edge cases). |

**Related PRD:** PRD-AI-005, PRD-AI-006

### 6.11 Audit Logger

**ID:** ENG-COMP-011

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Write structured audit logs of all significant events: metadata for user messages and model responses (never their text, per D-001 and ENG-DATA-012), tool executions, permission checks, errors. |
| **Inputs** | Log events from all components. |
| **Outputs** | Structured log entries (JSON Lines or similar). |
| **Dependencies** | File system (log directory), Configuration (log levels, retention). |
| **Interfaces** | `log(event: LogEvent) -> None`, `rotate_logs() -> None` |
| **Failure Modes** | Log file unwritable → write to stderr, attempt retry. |
| **Security** | Secrets redacted before writing. Logs are local-only. |
| **Resource** | Disk I/O. Log rotation prevents unbounded growth. |
| **Test Strategy** | Unit tests with temp log files. Test redaction. |

**Related PRD:** PRD-FR-019, PRD-SAF-005, PRD-NFR-010, PRD-DATA-005

### 6.12 Storage Layer

**ID:** ENG-COMP-012

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Provide durable persistence via SQLite. Manages connections, schema, migrations, and backups. |
| **Inputs** | SQL queries from Memory Manager, Knowledge Base, Configuration. |
| **Outputs** | Query results, transaction confirmations. |
| **Dependencies** | SQLite (Python standard library + `sqlite3`). |
| **Interfaces** | `execute(query: str, params: Tuple) -> List[Row]`, `transaction() -> ContextManager`, `migrate(target_version: int) -> None` |
| **Failure Modes** | DB locked → retry. Corruption → restore from backup if available. |
| **Security** | DB file permissions restricted to user. No network access. |
| **Resource** | File I/O. WAL mode for concurrency. |
| **Test Strategy** | Unit tests with in-memory DB. Migration tests. |

**Related PRD:** PRD-FR-020, PRD-NFR-007, PRD-DATA-001

### 6.13 Permission Evaluator (NEW)

**ID:** ENG-COMP-013

| Attribute | Description |
|-----------|-------------|
| **Responsibility** | Compute the **effective permission level** for a tool invocation at execution time. Evaluates base classification, path, operation type, and configuration to determine whether the action is safe, requires confirmation, or is dangerous. |
| **Inputs** | Tool name, tool arguments, user configuration, and trusted owner context supplied by Core. |
| **Outputs** | Effective permission level: `Literal["safe", "confirm", "dangerous"]`. |
| **Dependencies** | Configuration, Tool Registry. |
| **Interfaces** | `evaluate(tool_name: str, arguments: Dict, config: Config) -> PermissionLevel` |
| **Failure Modes** | Unknown tool, missing or invalid owner context, malformed input, evaluator error, or path-resolution failure -> deny execution. No permission or confirmation bypass is available to model output or caller flags. |
| **Security** | This is the authoritative permission decision point. Must be deterministic and independent of model output. |
| **Resource** | Minimal. |
| **Test Strategy** | Unit tests for every tool/path/permission combination. Test Windows path edge cases. |

**Related PRD:** PRD-SAF-001, PRD-SAF-002, PRD-SAF-003, PRD-SAF-004

---

## 7. Data Flow

### 7.1 Normal Conversation Flow

The CLI and any future desktop interface use the same Core. Active turns exist only in process memory.

- User interface -> Aladdin Core -> active in-process session context.
- Core -> Prompt Assembler -> AI Provider. Include active context and only relevant authorized memories returned by the Core.
- AI Provider -> Core -> user interface -> user.
- Clear context on explicit session end or normal shutdown. Never restore a transcript.
- Memory retrieval: model request -> Response Parser -> registered Core memory interface -> trusted identity, authorization, classification, and relevance checks -> Memory Manager -> limited persistent record -> Core Prompt Assembler.

The model has no direct database interface. The Core does not load the full memory store automatically.

### 7.2 Tool Use Flow

```
User ──► Interface ──► Input Parser ──► Orchestrator
                                              │
                        ┌─────────────────────┘
                        ▼
                   Prompt Assembler (includes tool schemas)
                        │
                        ▼
                   AI Provider Layer
                        │
                        ▼
                   Response Parser ──► Tool Call detected
                        │
                        ▼
                   Validator (schema check)
                        │
                        ▼
                   Permission Evaluator
                        │
              ┌─────────┴─────────┐
              ▼                   ▼
         Dangerous?          Safe?
              │                   │
              ▼                   ▼
    Request Confirmation    Execute directly
              │                   │
              ▼                   ▼
         User approves ──► Tool Executor
              │                   │
              └─────────┬─────────┘
                        ▼
                   Tool Result
                        │
                        ▼
                   Orchestrator (append result, loop)
                        │
                        ▼
                   Prompt Assembler (with tool result)
                        │
                        ▼
                   AI Provider Layer (final response)
                        │
                        ▼
                   Interface ──► User
                        │
                        ▼
                   Audit Logger (tool + result)
```

**Max tool iterations:** 10 (configurable). Prevents infinite loops.

### 7.3 Memory Write Flow

- User request or proposed memory -> registered Core memory interface.
- Core verifies trusted owner context, required explicit per-record approval, supported category, classification, provenance, and ownership.
- Core passes the approved record to the Memory Manager for persistent SQLite storage.
- Audit Logger records metadata only; it does not record full transcript text or secret values.

No model inference or conversation message is written automatically as persistent memory. Whether particular inferred memories may persist automatically remains unresolved under OQ-012. That path is not implemented pending an owner decision. Missing or unverifiable identity or approval denies the write.

### 7.4 Knowledge Base Ingestion Flow

```
User requests ingestion ──► Knowledge Base
                                 │
                                 ▼
                           Validate path (exists, readable)
                                 │
                                 ▼
                           Extract text (txt, md, pdf via library)
                                 │
                                 ▼
                           Chunk into passages (configurable size)
                                 │
                                 ▼
                           Index (SQLite FTS or inverted index)
                                 │
                                 ▼
                           Storage Layer (INSERT)
                                 │
                                 ▼
                           Audit Logger (ingestion event)
```

### 7.5 Error Flow

```
Any Component Error
       │
       ▼
Categorize (transient / permanent / user / system)
       │
       ▼
Log to Audit Logger (always)
       │
       ▼
Can retry? ──Yes──► Retry with backoff (max 3)
       │
      No
       │
       ▼
Return error to Orchestrator
       │
       ▼
Format user-friendly message
       │
       ▼
Display to user + suggest action
```

---

## 8. AI / Model Architecture

### 8.1 Provider Abstraction

The AI Provider Layer (ENG-COMP-005) uses an abstract base class:

```
┌─────────────────────────────┐
│   BaseProvider (ABC)        │
│   - generate()              │
│   - get_context_window()    │
│   - health_check()          │
└─────────────┬───────────────┘
              │
    ┌─────────┼─────────┐
    ▼         ▼         ▼
┌───────┐ ┌───────┐ ┌───────────┐
│ Kimi  │ │OpenAI │ │ LocalLLM  │
│Works  │ │       │ │ (llama.cpp│
│       │ │       │ │  etc.)    │
└───────┘ └───────┘ └───────────┘
```

**ENG-INTF-001:** `BaseProvider` interface defines:
- `generate(prompt, params) -> ModelResponse`
- `get_context_window() -> int`
- `health_check() -> bool`
- `name() -> str`

**ENG-INTF-002:** Provider configuration specifies:
- `primary_provider`: string name
- `fallback_providers`: ordered list
- Per-provider settings: `api_key_secret_name`, `base_url`, `model`, `timeout`, `max_retries`

**Note on Kimi Works Provider:** The Kimi Works provider implementation cannot be completed until the exact API is validated. The `BaseProvider` interface is designed to accommodate Kimi Works once confirmed. If Kimi Works is unavailable, an OpenAI-compatible provider must be configured as primary for V1. The architecture supports this swap with zero changes to the Orchestrator.

### 8.2 Context Management

**ENG-DATA-001:** The Prompt Assembler manages context window usage:
1. System instructions (fixed, reserved space ~10% of context window).
2. Tool schemas (included only if tools are enabled for this turn; truncated if too large).
3. Relevant memory requested through the registered Core-controlled interface, after authorization, classification, and relevance checks; never the whole memory store.
4. Knowledge base passages retrieved by the Knowledge Base, limited to top-K passages.
5. Recent turns from the active in-memory session only. Truncate or drop old active turns when needed; do not summarize them into persistent session records.

**ENG-DATA-002:** Token counting is APPROXIMATE. Use the provider's tokenizer if available; otherwise use character-based heuristics with safety margin (20%). Exact count is less important than staying well under the limit.

### 8.3 Structured Outputs

**ENG-DATA-003:** Tool call responses must be parseable. V1 supports two patterns:
1. **Native tool calling:** Provider supports structured tool calls (e.g., OpenAI function calling, Kimi tool use).
2. **JSON mode:** Provider supports JSON output, and we parse the response.

If neither is available, V1 falls back to text parsing with regex/JSON extraction, but this is less reliable.

### 8.4 Model Lifecycle

**ENG-DATA-004:** For remote providers, no model "loading" occurs — API calls are stateless.

**ENG-DATA-005:** For local models (V1.x+), model lifecycle is managed by the LocalLLM provider:
- Lazy loading on first use.
- Unloading after configurable idle time (to free RAM).
- Optional: keep loaded if user requests fast response.

### 8.5 Fallback Strategy

**ENG-DATA-006:** Fallback chain:
1. Attempt primary provider.
2. On failure (timeout, rate limit, error): log, notify user, attempt next provider.
3. If all providers fail: return graceful error message with suggestion (check config, internet).

---

## 9. Memory Architecture

### 9.1 Memory Types

| Type | Description | V1 | V1.x | V2 |
|------|-------------|----|------|-----|
| **Conversation Context** | Full turns in the active session, in process memory only | Yes | Yes | Yes |
| **Working Memory** | Inferred facts from current conversation; automatic persistence policy is unresolved | No | Owner decision required | Owner decision required |
| **User Preferences / Structured Memories** | Supported, user-approved records with classification, provenance, and ownership metadata | Yes | Yes | Yes |
| **Session Summaries** | Condensed summaries of past sessions | Not persisted | Deferred pending OQ-010 | Deferred pending OQ-010 |
| **Episodic Memory** | Specific events with timestamps | No | No | Yes |
| **Semantic Knowledge** | General facts from ingested documents | Yes (keyword) | Yes | Yes (embeddings) |

### 9.2 Implementation (V1)

**ENG-DATA-007:** V1 persistent data uses the existing local SQLite store for supported structured memories/preferences, knowledge indexes, configuration, and retained audit/security records. The active session is in process memory and is not represented by persistent sessions or conversation_turns rows. Write supported memories through the Core-controlled path only, with required explicit approval and metadata.

The persistent memory record contract must preserve the supported category, content, classification, provenance, ownership scope, approval state where applicable, and creation/update metadata. The current preferences schema contains only key, value, source, created_at, and updated_at; it does not yet meet the full metadata and ownership contract. Extend the existing memory architecture and SQLite schema rather than adding an independent database.

Legacy sessions and conversation_turns tables may exist in databases created by earlier versions. They must not be read for prompt restoration or receive new transcript writes. Safe cleanup of existing rows is tracked by OQ-011; no destructive migration is implied by this schema statement.

**ENG-DATA-008:** Retrieval:
- Structured memories: requested through the Core-controlled interface; validate trusted identity, authorization, classification, and relevance; return only relevant supported records. Model-facing tools cannot access SQLite directly. Missing identity denies the request.
- Active conversation context: read from the current in-process session only; never query a persistent transcript table.
- Knowledge: keyword search via SQLite FTS (PROPOSED for V1).

**ENG-DATA-012:** Conversation retention and lifecycle:
- All interfaces use the same Core policy. Keep active conversation turns only in process memory.
- Do not persist user, assistant, system, or tool transcript content; do not restore a prior conversation after restart.
- Clear active context on explicit session end and normal shutdown.
- Do not persist session summaries until OQ-010 is resolved.
- Do not implement automatic inferred-memory persistence while OQ-012 is unresolved; this is an implementation hold, not a new permanent product rule.
- Existing legacy transcript rows must not be restored or sent to a provider. Handle cleanup only through an owner-reviewed migration (OQ-011).
- Apply PRD-DATA-005 to audit/security events. Audit records must not contain full transcript text, secret values, or unrestricted memory payloads.

---

## 10. Tool Architecture

### 10.1 Tool Schema

**ENG-INTF-003:** Every tool implements:
```python
class Tool:
    name: str
    description: str
    parameters: JSONSchema
    base_classification: Literal["safe", "confirm", "dangerous"]
    
    def execute(self, arguments: dict, session: Session) -> ToolResult: ...
```

**Note:** `base_classification` is the tool's default classification. The **effective permission level** is computed at execution time by the Permission Evaluator (ENG-COMP-013), considering the target path, operation type, and configuration.

### 10.2 V1 Tool Set

| Tool | Base Classification | Dynamic Behavior | Description |
|------|---------------------|------------------|-------------|
| `read_file` | safe | Effective = confirm if outside workspace; blocked if outside and `allow_outside_workspace=false` | Read contents of a file. |
| `write_file` | confirm | Always confirm (writes are inherently destructive) | Write contents to a file. |
| `list_directory` | safe | Effective = confirm if outside workspace; blocked if outside and `allow_outside_workspace=false` | List files in a directory. |
| `web_search` | confirm | Per-session confirmation (configurable) | Search the web via external API. |
| `get_system_info` | safe | No dynamic change | Get OS, Python version, Aladdin version. |
| set_preference | dangerous | Every proposed write requires per-record explicit user approval through Core; no write occurs before approval. | Store an approved supported preference through the registered Core memory interface. |
| get_preference | safe | Core validates trusted owner context, authorization, classification, and relevance; returns only the permitted record. | Request a preference through the registered Core memory interface; no direct storage access. |
| `ingest_document` | confirm | Always confirm | Add a document to the knowledge base. |
| `search_knowledge` | safe | No dynamic change | Search the knowledge base. |

**Excluded from V1:** `execute_shell` (unrestricted shell command execution). **Rationale:** The security risk of unrestricted shell execution on Windows far exceeds its utility for V1. Even with confirmation gates, a single misconfirmation or prompt injection could destroy data or compromise the system. This capability is deferred to V1.x with a mandatory whitelist-only restriction and proper sandboxing.

### 10.3 Permission Evaluation Rules

**ENG-SEC-001:** The Permission Evaluator (ENG-COMP-013) computes effective permission as follows:

1. Start with the tool's `base_classification`.
2. If the tool accepts a path argument:
   a. Resolve the path to an absolute, canonical path (see Section 15: Windows Path Handling).
   b. Check if the resolved path is within the workspace root.
   c. If outside workspace and `allow_outside_workspace=false` → **block** (return `dangerous` with blocking flag).
   d. If outside workspace and `allow_outside_workspace=true` → effective = `confirm`.
3. If the operation is a write (creates, modifies, or deletes data) → effective = `confirm` (minimum).
4. Return the computed effective level.

### 10.4 Tool Execution Safety

**ENG-SEC-002:** Argument validation:
1. Parse arguments against JSON Schema.
2. Reject unknown parameters.
3. Reject path arguments containing `..` before resolution, and reject absolute paths outside permitted roots (unless explicitly allowed).
4. Resolve symlinks and junctions before path validation (see Section 15).

**ENG-SEC-003:** Confirmation flow:
1. Permission Evaluator computes effective level.
2. If effective level is `confirm` or `dangerous`, Executor pauses and asks Interface Layer to display action details.
3. User must explicitly approve ("yes", "y", not empty string).
4. Approval is logged.
5. Tool executes.

---

## 11. Agent / Orchestration Architecture

### 11.1 Decision Logic

The Orchestrator (ENG-COMP-003) uses a simple rule-based + model-assisted approach:

1. **Special command?** → Route to Input Parser (e.g., `/exit`, `/config`).
2. **Memory update requested?** -> Use the registered Core memory interface; validate owner context, explicit approval, category, classification, and provenance before a write. Do not implement automatic inferred-memory persistence while OQ-012 is unresolved.
3. **Knowledge query?** → If query matches knowledge base patterns, retrieve passages.
4. **Tool needed?** → Include tool schemas in prompt; let model decide.
5. **Direct answer?** → Standard conversation.

**Important:** V1 does NOT use a separate "planner" model or multi-agent system. The single model handles reasoning, tool selection, and response generation. This is a deliberate simplicity choice.

### 11.2 Iteration Limit

**ENG-DATA-009:** Max tool call iterations per turn: 10. Prevents:
- Infinite loops
- Excessive API costs
- Runaway tool execution

### 11.3 Stopping Conditions

The Orchestrator stops and returns to user when:
- Model returns text (not a tool call).
- Max iterations reached.
- User interrupts (Ctrl+C).
- Fatal error occurs.

---

## 12. Storage Architecture

### 12.1 Technology Selection

**Decision:** SQLite (embedded, file-based) for all V1 persistence.

**Rationale:**
- Zero configuration, zero background processes.
- Python standard library support.
- ACID transactions.
- Sufficient performance for personal scale (thousands to millions of rows).
- Full-text search extension (FTS5) available for knowledge base.

**Rejected alternatives:**
- PostgreSQL: requires server process, overkill for single-user.
- MongoDB: requires server process, overkill.
- Dedicated vector DB (Pinecone, Weaviate, Chroma): V1 uses keyword search; V2 may use local embeddings (sqlite-vec or similar).

### 12.2 Data Directory Layout

```
%USERPROFILE%\.aladdin\           # Windows user data directory
    config.yaml                  # Main configuration
    aladdin.db                   # SQLite database
    aladdin.db-wal               # SQLite WAL
    logs/
        aladdin_YYYYMMDD.log     # Rotated logs
    knowledge/
        raw/                     # Original ingested files (optional)
        index/                   # Search index data
    backups/
        aladdin_YYYYMMDD_HHMMSS.db  # Periodic DB backups
```

**ENG-DATA-010:** On Windows, the data directory is `%USERPROFILE%\.aladdin\`. The application resolves this at startup using `pathlib.Path.home() / ".aladdin"`. Configuration may override this path, but the override must also be resolved through the canonical path resolver (Section 15).

**Note:** Earlier versions of this document used Unix-style `~/.aladdin` notation. The canonical Windows path is `%USERPROFILE%\.aladdin\`, resolved via Python's `pathlib`.

### 12.3 Backup Strategy

**ENG-DATA-011:** SQLite backups:
- Automatic backup on startup (copy to `backups/` with timestamp).
- Retain last 10 backups, delete older.
- User can trigger manual backup via command.

---

## 13. Configuration Architecture

### 13.1 Configuration Sources (Priority Order)

1. **Environment variables** (override everything, for secrets).
2. **User config file** (`%USERPROFILE%\.aladdin\config.yaml`).
3. **Default config** (embedded in application).

### 13.2 Configuration Schema (V1)

```yaml
# Configuration structure
app:
  name: "Aladdin"
  version: "1.0.0"
  log_level: "INFO"          # DEBUG, INFO, WARNING, ERROR
  log_retention_days: 30
  data_dir: "~/.aladdin"     # Resolved via canonical path resolver at runtime

interface:
  type: "cli"                # cli, gui (V1.x)
  command_prefix: "/"

providers:
  primary:
    name: "kimi_works"       # OPEN — REQUIRES VALIDATION
    model: "default"
    timeout: 30
    max_retries: 3
  fallback: []
    # - name: "openai"
    #   model: "gpt-4o-mini"

memory:
  context_window: 4096       # Target context window size
  max_history_turns: 20      # Max full turns to keep
  summarize_after: 10        # Summarize older turns after N turns

knowledge:
  enabled: true
  search_type: "keyword"     # keyword (V1), semantic (V2)
  max_passages: 5            # Max passages to include in prompt

tools:
  enabled: true
  max_iterations: 10
  
  # Tool-specific config
  web_search:
    provider: "duckduckgo"   # PROPOSED: free, no API key
    
  file_access:
    workspace_dir: "~/.aladdin/workspace"  # Resolved via canonical path resolver
    allow_outside_workspace: false         # If false, outside reads are blocked

permissions:
  default_level: "confirm"   # safe, confirm, dangerous
  session_approvals: true    # Remember approvals per session

security:
  audit_log: true
  redact_secrets: true
```

**Note:** The `shell:` configuration block has been removed from V1. Shell execution is deferred to V1.x.

### 13.3 Secrets Management

**ENG-SEC-004:** API keys and secrets are stored outside the config file:
- **Preferred:** Python `keyring` library (uses Windows Credential Manager on Windows, Keychain on macOS, Secret Service on Linux).
- **Fallback:** Environment variables (`ALADDIN_KIMI_API_KEY`, etc.).
- **Last resort:** `.env` file in data directory (warn user about security).

**ENG-SEC-005:** Secrets are NEVER logged, printed, or included in prompts.

---

## 14. Security Architecture

### 14.1 Threat Model (V1)

| Threat | Likelihood | Impact | Mitigation |
|--------|------------|--------|------------|
| Prompt injection leading to unauthorized tool use | Medium | High | Strict schema validation; confirmation gates for confirm/dangerous tools; system instruction hardening. |
| Secret leakage in logs | Low | High | Automated redaction; secrets never in config. |
| Malicious file ingestion | Low | Medium | Ingest only explicit paths; no auto-crawl; scan for suspicious content if feasible. |
| Path traversal via file tools | Medium | High | Canonical path resolution; reject `..`; resolve symlinks/junctions; enforce workspace boundaries. |
| Data loss due to bug | Medium | High | Backups; confirmation for destructive ops; WAL mode for DB. |
| Privilege escalation | Low | High | Run as standard user. No admin operations. |

**Removed from V1 threat model:** Shell command injection (unrestricted shell execution is excluded from V1).

### 14.2 Defense Layers

1. **Input sanitization:** Prompt injection detection (basic pattern matching in V1; heuristic in V2).
2. **Schema validation:** All tool arguments validated against JSON Schema.
3. **Permission evaluation:** Dynamic effective permission computed by Permission Evaluator (ENG-COMP-013). Independent of model output.
4. **Path validation:** Canonical resolution, symlink/junction checking, workspace boundary enforcement.
5. **User confirmation:** Human-in-the-loop for risky actions.
6. **Audit logging:** All actions logged for review.
7. **Least privilege:** Aladdin runs with the user's standard permissions. No UAC elevation.

### 14.3 Prompt Injection Resistance

**ENG-SEC-006:** V1 mitigations:
- System instructions are placed at the start of the prompt, followed by delimiters (`### User Input ###`) to separate them from user content.
- User content is not trusted as instructions.
- Model is instructed to ignore attempts to override system behavior.
- **Limitation:** This is not foolproof. The primary defense is the confirmation gate for confirm/dangerous tools, enforced by code, not the model.

---

## 15. Windows Path Handling

**This section is new.** It establishes the authoritative Windows path strategy for Aladdin V1.

### 15.1 Path Resolution Strategy

**ENG-PATH-001:** All paths are resolved through a canonical path resolver:

```python
def resolve_canonical_path(path_input: str, base_dir: Optional[Path] = None) -> Path:
    """
    1. Expand user home directory (~ → %USERPROFILE%).
    2. Expand environment variables (%VAR%).
    3. If relative, resolve against base_dir (or cwd if None).
    4. Call .resolve(strict=False) to get absolute path.
    5. Resolve symlinks and junctions.
    6. Return the canonical Path object.
    """
```

**ENG-PATH-002:** Path validation rules:
1. **Reject traversal:** Any path containing `..` components before resolution is rejected.
2. **Resolve symlinks/junctions:** The canonical resolver follows symlinks and junctions. The final resolved path is checked against permitted roots.
3. **Workspace boundary:** A path is "inside workspace" if its canonical form starts with the canonical workspace directory path.
4. **UNC paths:** Supported but require explicit opt-in via configuration. Default: blocked.
5. **Long paths (`\\?\`):** Supported on Windows 10/11. The resolver handles the `\\?\` prefix transparently.

### 15.2 Path Terminology

| Term | Definition |
|------|------------|
| **Workspace root** | The canonical path of `workspace_dir` from config. Default: `%USERPROFILE%\.aladdin\workspace`. |
| **Data directory** | The canonical path of `data_dir` from config. Default: `%USERPROFILE%\.aladdin`. |
| **Canonical path** | Absolute path with symlinks/junctions resolved, normalized separators, no `..` components. |
| **Permitted root** | A directory that the user has explicitly allowed access to. Workspace root is always permitted. Additional roots may be configured in V1.x. |

### 15.3 Windows-Specific Considerations

**ENG-PATH-003:** Case sensitivity:
- Path comparison on Windows is case-insensitive.
- The canonical resolver normalizes to lowercase for boundary checks.

**ENG-PATH-004:** Drive letters:
- Absolute paths with drive letters (e.g., `C:\Users\...`) are supported.
- Cross-drive access is allowed if the path passes permission checks.

**ENG-PATH-005:** Path separator normalization:
- Input may contain forward slashes (`/`). The resolver normalizes to `os.sep` (backslash on Windows) internally.

### 15.4 Extension Point for V1.x

**ENG-PATH-006:** Future enhancements:
- Multiple workspace roots.
- Per-directory permission overrides.
- Explicit user-approved paths outside workspace (session-scoped).

---

## 16. Resource Management

### 16.1 CPU

**ENG-PERF-001:** Aladdin is single-threaded for core logic. Tool execution may spawn subprocesses (file operations) which run on separate OS threads/processes.

**ENG-PERF-002:** No busy-waiting loops. All polling is event-driven or uses appropriate sleep intervals.

### 16.2 RAM

**ENG-PERF-003:** Target RAM budget: 500 MB max during active use (excluding any loaded local model).

**Strategies:**
- Stream large file reads (don't load entire files into RAM unless necessary).
- Limit context window to stay within model limits.
- SQLite caches are kept small (default or configurable).
- No in-memory caches of unbounded size; LRU caches with max sizes.

### 16.3 Disk

**ENG-PERF-004:** Log rotation: daily rotation, 30-day retention default.

**ENG-PERF-005:** DB size monitoring: warn user if DB exceeds 1 GB.

**ENG-PERF-006:** Knowledge base: store only extracted text, not full file copies (unless user requests archival).

### 16.4 Network

**ENG-PERF-007:** API calls use streaming where supported to reduce latency.

**ENG-PERF-008:** Web search results are cached briefly (configurable TTL, default 5 minutes) to avoid redundant searches within a session.

### 16.5 Model Loading

**ENG-PERF-009:** No local models in V1. If local models are added in V1.x:
- Lazy load on first use.
- Unload after idle timeout (configurable, default 10 minutes).
- Optional: preload on startup for faster first response (user-configurable).

---

## 17. Error Handling

### 17.1 Error Categories

| Category | Examples | Handling |
|----------|----------|----------|
| **Transient** | Network timeout, rate limit, DB locked | Retry with exponential backoff (max 3). |
| **Permanent** | Invalid API key, file not found, schema violation | Log, inform user, do not retry. |
| **User** | Invalid command, permission denied | Inform user with helpful message. |
| **System** | Bug, unexpected exception | Log full traceback. Inform user of internal error. Suggest restart. |

### 17.2 Component-Specific Error Handling

**ENG-ERR-001:** Model failure:
- Timeout → retry → fallback provider → error message.
- Invalid response → retry once with clarification → error message.
- Rate limit → wait (respect Retry-After) → fallback.

**ENG-ERR-002:** Tool failure:
- Timeout → return timeout error to model.
- Exception → return error message (no stack trace to user).
- Invalid arguments → reject before execution, ask model to correct.
- **Permission denied** → return permission error to model, log to audit.

**ENG-ERR-003:** Storage failure:
- DB locked → retry after 100ms jitter.
- DB corrupted → attempt restore from backup. If no backup, start fresh with warning.

**ENG-ERR-004:** Insufficient resources:
- Context window exceeded → truncate/summarize.
- Disk full → stop ingestion, warn user, rotate logs aggressively.
- Memory pressure → drop caches, unload local model.

---

## 18. Observability

### 18.1 Logging

**ENG-OBS-001:** Log levels:
- **DEBUG:** Detailed flow, prompt contents, model raw responses.
- **INFO:** Turn start/end, tool execution, memory updates, provider switches.
- **WARNING:** Retries, deprecated feature use, resource warnings.
- **ERROR:** Failures, exceptions, invalid states.

**ENG-OBS-002:** Log format (JSON Lines):
```json
{"timestamp":"2025-01-16T10:00:00Z","level":"INFO","component":"orchestrator","event":"turn_start","session_id":"abc123","message":"User: What is the weather?"}
```

**ENG-OBS-003:** Sensitive data redaction:
- API keys replaced with `<REDACTED>`.
- File contents over 100 chars summarized.
- User passwords never logged.

### 18.2 Metrics (V1.x)

**ENG-OBS-004:** Optional metrics collection (local only, no telemetry):
- Response latency per provider.
- Tool execution count and duration.
- Error rate.
- Context window utilization.

Stored in SQLite table for user inspection.

### 18.3 Diagnostics

**ENG-OBS-005:** Built-in diagnostic commands:
- `/status` — show provider health, memory usage, DB size.
- `/logs` — show recent log entries.
- `/config` — show current configuration (secrets redacted).
- `/memory` — show stored preferences and summaries.

---

## 19. Performance Requirements

| ID | Requirement | Target | Status |
|----|-------------|--------|--------|
| ENG-PERF-010 | Cold startup time (CLI, no model load) | < 5 seconds | REQUIRES VALIDATION |
| ENG-PERF-011 | Response latency (simple text query) | < 3 seconds | REQUIRES VALIDATION |
| ENG-PERF-012 | Response latency (with tool use) | < 10 seconds | REQUIRES VALIDATION |
| ENG-PERF-013 | RAM usage (idle / waiting for input) | < 100 MB | ASSUMPTION |
| ENG-PERF-014 | RAM usage (active turn) | < 500 MB | ASSUMPTION |
| ENG-PERF-015 | Context window management overhead | < 100 ms | ASSUMPTION |
| ENG-PERF-016 | Knowledge base search (1,000 docs) | < 1 second | ASSUMPTION |
| ENG-PERF-017 | DB write latency (preference store) | < 50 ms | ASSUMPTION |

---

## 20. Deployment / Development Environment

### 20.1 Runtime Environment

**ENG-DEP-001:** Target platform: Windows 10/11, x86_64.

**ENG-DEP-002:** PROPOSED runtime: Python 3.10+. Rationale:
- Excellent ecosystem for AI integration.
- SQLite built-in.
- Cross-platform libraries available.
- Kimi Works likely has Python SDK or REST API. **ASSUMPTION — REQUIRES VALIDATION.**

**ENG-DEP-003:** No containerization (Docker) required for V1. The app runs as a standard Python process.

### 20.2 Installation

**ENG-DEP-004:** V1 installation (PROPOSED):
```bash
# Clone or extract
pip install -r requirements.txt
# Configure
aladdin configure
# Run
aladdin
```

Or standalone executable via PyInstaller (V1.x).

### 20.3 Development Workflow

**ENG-DEP-005:** Development uses virtual environment (`venv`).

**ENG-DEP-006:** Testing: `pytest`.

**ENG-DEP-007:** Linting: `ruff` or `flake8`.

**ENG-DEP-008:** Type checking: `mypy` (recommended but not enforced in V1).

---

## 21. Repository / Code Organization

```
aladdin/
├── pyproject.toml           # Package metadata, dependencies
├── README.md
├── requirements.txt
├── requirements-dev.txt
├── .gitignore
├── docs/                    # Documentation (this spec, ADR, etc.)
├── src/
│   └── aladdin/
│       ├── __init__.py
│       ├── __main__.py      # Entry point: python -m aladdin
│       ├── cli.py           # CLI interface implementation
│       ├── config.py        # Configuration loading and management
│       ├── orchestrator.py  # Core loop
│       ├── models.py        # Pydantic/dataclass models
│       ├── exceptions.py    # Custom exceptions
│       ├── providers/       # AI provider implementations
│       │   ├── __init__.py
│       │   ├── base.py
│       │   ├── kimi.py      # Kimi Works provider — OPEN, REQUIRES VALIDATION
│       │   └── openai.py    # OpenAI-compatible provider
│       ├── memory/          # Memory management
│       │   ├── __init__.py
│       │   ├── manager.py
│       │   └── storage.py   # SQLite storage
│       ├── knowledge/       # Knowledge base
│       │   ├── __init__.py
│       │   ├── base.py
│       │   └── keyword.py   # V1 keyword search
│       ├── tools/           # Tool implementations
│       │   ├── __init__.py
│       │   ├── registry.py
│       │   ├── executor.py
│       │   ├── file_tools.py
│       │   ├── web_tools.py
│       │   └── system_tools.py
│       ├── security/        # Security utilities
│       │   ├── __init__.py
│       │   ├── permissions.py  # Permission Evaluator
│       │   ├── paths.py        # Canonical path resolver
│       │   └── audit.py
│       └── utils/           # Utilities
│           ├── __init__.py
│           ├── logging.py
│           └── helpers.py
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
└── scripts/                 # Helper scripts
```

---

## 22. API / Interface Contracts

### 22.1 Internal Interfaces

**ENG-INTF-004:** `Orchestrator.process_turn()`:
```
Input:  user_message: str, session_id: str
Output: Response object containing:
        - content: str (text to display)
        - tool_calls: List[ToolCall] (if any were executed)
        - metadata: dict (latency, provider used, tokens used)
```

**ENG-INTF-005:** `Tool.execute()`:
```
Input:  arguments: dict, session: Session
Output: ToolResult object containing:
        - success: bool
        - result: str (output or error message)
        - metadata: dict (duration, resource usage)
```

**ENG-INTF-006:** `BaseProvider.generate()`:
```
Input:  prompt: Prompt, params: GenerationParams
Output: ModelResponse object containing:
        - text: str
        - tool_calls: Optional[List[ToolCall]]
        - usage: dict (prompt_tokens, completion_tokens)
        - model: str
```

**ENG-INTF-007:** `PermissionEvaluator.evaluate()`:
```
Input:  tool_name: str, arguments: Dict, config: Config
Output: PermissionLevel object containing:
        - level: Literal["safe", "confirm", "dangerous"]
        - blocked: bool (if true, execution is prohibited regardless of user intent)
        - reason: str (human-readable explanation)
```

### 22.2 External Interfaces

**ENG-INTF-008:** AI Provider APIs:
- **Kimi Works:** OPEN — REQUIRES VALIDATION. Exact interface unknown. The `kimi.py` provider cannot be implemented until this is resolved.
- **OpenAI:** OpenAI-compatible REST API.
- **Web search:** DuckDuckGo HTML scraping or API (PROPOSED; free, no key).

---

## 23. Dependency Management

**ENG-DEP-009:** V1 dependencies should be minimal and well-established:

| Category | PROPOSED Library | Rationale |
|----------|-----------------|-----------|
| HTTP client | `httpx` | Modern, async-capable, standard choice. |
| Data validation | `pydantic` | Schema validation, config parsing, type safety. |
| CLI framework | `rich` + standard `input()` | Rich for formatted output; no heavy framework needed. |
| SQLite access | `sqlite3` (stdlib) | No extra dependency. |
| FTS search | `sqlite3` with FTS5 | Built-in extension. |
| Secrets | `keyring` | Cross-platform OS secret storage. |
| Web search | `duckduckgo-search` or `requests` + HTML parsing | Free, no API key. |
| PDF text extraction | `pymupdf` or `pypdf` | V1.x; optional for knowledge base. |
| Config format | `PyYAML` | Human-readable config. |
| Testing | `pytest` | Standard. |

**Rejected:**
- `langchain` / `llamaindex`: Too heavy, too opinionated for V1. Re-evaluate for V2.
- `fastapi` / `flask`: No web server in V1.
- `sqlalchemy`: Adds abstraction without benefit for single SQLite DB. Raw SQL with helpers is sufficient.
- `docker` / `kubernetes`: Not applicable.

---

## 24. Versioning

**ENG-DEP-010:** Semantic versioning for releases: `MAJOR.MINOR.PATCH`.
- MAJOR: breaking changes.
- MINOR: new features, backward compatible.
- PATCH: bug fixes.

**ENG-DEP-011:** Database schema versioning:
- Schema version stored in SQLite (`PRAGMA user_version`).
- Migrations are Python scripts executed on startup if schema version < app version.
- Migrations are idempotent where possible.

---

## 25. Migration / Upgrade Strategy

**ENG-DEP-012:** On startup:
1. Check database schema version.
2. If outdated, run migration scripts sequentially.
3. Backup DB before migration.
4. If migration fails, restore backup and report error.

**ENG-DEP-013:** Config migration:
- New config options use defaults if absent.
- Deprecated options are ignored with a warning.

---

## 26. Failure Recovery

**ENG-DEP-014:** Application crash recovery:
- SQLite WAL mode ensures transactions are durable.
- On restart, WAL is checkpointed.
- Sessions table tracks open sessions; orphaned sessions are marked as ended on next startup.

**ENG-DEP-015:** Corruption recovery:
- If DB is corrupted, attempt to open backup.
- If backup available, restore and notify user.
- If no backup, start fresh (data loss acknowledged).

---

## 27. Future Scalability

**ENG-SCALE-001:** The architecture supports these V2+ additions without rewrite:
- New AI provider: implement `BaseProvider`.
- New tool: implement `Tool` interface, register.
- New memory type: add table, update Memory Manager.
- Semantic search: replace `keyword.py` with `semantic.py` (using local embeddings or API).
- Background tasks: add scheduler component, run in separate thread.
- GUI: replace `cli.py` with new interface layer; reuse Orchestrator.
- Restricted shell execution: add `shell_tools.py` with whitelist-only commands and sandboxing.

**ENG-SCALE-002:** If SQLite becomes a bottleneck:
- Storage Layer interface abstracts the DB.
- PostgreSQL backend can be implemented later.
- This is NOT expected in V1–V2 for personal use.

---

## 28. Technical Debt Strategy

**ENG-DEBT-001:** Acceptable debt for V1:
- Hardcoded prompt templates (extract to config in V1.x).
- Simple regex for prompt injection detection (replace with NLP classifier in V2).
- No comprehensive benchmark suite (add in V1.x).
- Minimal type checking enforcement (add strict mypy in V1.x).

**ENG-DEBT-002:** Unacceptable debt:
- No tests for core logic.
- Secrets in code or logs.
- No error handling.
- No audit trail.
- No path validation.

**ENG-DEBT-003:** Track debt:
- Mark known debt with `# TODO(v1.x): description` or `# DEBT: description`.
- Review debt before each release.

---

## 29. Open Engineering Questions

| ID | Question | Impact | Status |
|----|----------|--------|--------|
| OQE-001 | What is the exact API format for Kimi Works free local version? | **Blocks provider implementation** | **OPEN — REQUIRES VALIDATION** |
| OQE-002 | Should we use `asyncio` or synchronous code for V1? | Affects entire codebase structure | NOT YET DECIDED |
| OQE-003 | Should the knowledge base use SQLite FTS5 or a simple inverted index in Python? | Affects search quality and complexity | NOT YET DECIDED |
| OQE-004 | What is the best free web search option without API keys? | Affects tool implementation | PROPOSED (DuckDuckGo) |
| OQE-005 | Should V1 include a simple TUI (e.g., with `rich` live display) or plain CLI? | Affects user experience | NOT YET DECIDED |
| OQE-006 | How should we handle Windows path separators and long paths correctly? | Affects file tool reliability | **Addressed in Section 15** |
| OQE-007 | Should we package as a standalone executable (PyInstaller) or remain source-only? | Affects distribution | NOT YET DECIDED |
| OQE-008 | What is the exact tokenization behavior of the primary model? | Affects context window management | OPEN QUESTION |
| OQE-009 | Should we use Pydantic v1 or v2? | Affects dependency and code style | PROPOSED (v2) |
| OQE-010 | How do we handle encoding issues with local files (UTF-8 vs Windows-1252)? | Affects file reading reliability | REQUIRES VALIDATION |

---

**End of Engineering Specification**
