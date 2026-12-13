# Agentic Coding — FastAPI Backend

> **Audience:** This README is written for **you** (the owner) and **any AI agent**
> picking up this codebase. Read top-to-bottom for a full understanding, or
> jump to the section you need.

---

## 1. What This Is

A **FastAPI web service** that wraps the existing terminal AI coding agent
(`codingaiagent`) and exposes it over HTTP (SSE + REST). It does **not**
reimplement the agent — it *wraps* it. All LLM calls, tool execution, context
management, and safety logic live in the copied agent-core packages
(`agent/`, `client/`, `tools/`, `context/`, etc.).

**The web layer adds:**
- HTTP transport (SSE streaming + REST)
- Session management (in-memory, one agent per session)
- Non-blocking approvals (asyncio.Event bridge)
- Persistence endpoints (save/resume/checkpoint/restore)

**The web layer does NOT add:**
- Any LLM logic
- Any tool execution
- Any context management
- Any new agent behavior

---

## 2. Architecture at a Glance

```
┌─────────────────────────────────────────────────────────────────────────────┐
│  BROWSER (xterm.js terminal, same origin — port 8000)                      │
│                                                                             │
│  • Real terminal in the browser (xterm.js)                                 │
│  • Live token streaming (term.write as events arrive)                      │
│  • Tool-call lines (▸ name … ► RUNNING / ■ done)                          │
│  • Inline approval: "Approve? [y/n] >" (typed in the terminal)            │
│  • [user]> prompt line — keystrokes captured by xterm itself               │
└──────────┬──────────────────────────────────────────────┬───────────────────┘
           │  GET /api/chat/stream (SSE)                  │  POST /api/approve
           │  (message in, events out)                    │  (decision in)
           ▼                                              ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  FastAPI Service (this project, port 8000) — serves API + static files     │
│                                                                             │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │  main.py — app entry, CORS, shutdown hook                            │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
│                                                                             │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │  app/                                                                  │  │
│  │  ├── config.py          → loads agent Config + load_dotenv()          │  │
│  │  ├── agent_factory.py   → create/close real Agent (async ctx mgr)     │  │
│  │  ├── session_store.py   → in-memory session_id → Session              │  │
│  │  ├── approvals.py       → ApprovalBridge (asyncio.Event map)          │  │
│  │  ├── sse.py             → AgentEvent → SSE frame serializer           │  │
│  │  ├── fake_agent.py      → FakeAgent (testing without API key)         │  │
│  │  └── routes/                                                       │  │
│  │      ├── chat.py        → GET  /api/chat/stream (SSE)              │  │
│  │      ├── approve.py     → POST /api/approve                        │  │
│  │      ├── sessions.py    → POST/GET/DELETE /api/sessions + 9 more   │  │
│  │      └── meta.py        → GET /api/tools, GET/PATCH /api/config    │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
│                                                                             │
│  ┌───────────────────────────────────────────────────────────────────────┐  │
│  │  Agent Core (copied from parent project — NOT modified except:       │  │
│  │  agent/events.py +agent/approval_bridge param in agent.py)            │  │
│  │                                                                       │  │
│  │  agent/agent.py     → Agent class, _agentic_loop()                    │  │
│  │  agent/session.py   → Session (composes all subsystems)               │  │
│  │  agent/events.py    → AgentEvent, AgentEventType                      │  │
│  │  agent/persistence.py → SessionSnapshot, PersistenceManager           │  │
│  │  client/llm_client.py → LLMClient (OpenAI async, streaming)           │  │
│  │  tools/registry.py  → ToolRegistry, invoke()                          │  │
│  │  tools/builtin/     → 13 builtin tools                                │  │
│  │  tools/mcp/         → MCP server integration                          │  │
│  │  context/manager.py → ContextManager (history, tokens, pruning)       │  │
│  │  safety/approval.py → ApprovalManager (policy, dangerous patterns)    │  │
│  │  config/config.py   → Config (Pydantic model)                         │  │
│  │  config/loader.py   → load_config() (TOML + env)                      │  │
│  └───────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. File Structure

```
backend/
├── README.md                  ← you are here
├── backend.md                 ← FastAPI architecture deep-dive
├── main.py                    ← FastAPI app entry point (lifespan, CORS, StaticFiles)
├── requirements.txt           ← fastapi + uvicorn
├── .ai-agent/
│   ├── config.toml            ← model config (name, temp, context_window)
│   ├── mcplist.txt            ← sample MCP server config snippet
│   └── tools/                 ← custom discovered tools directory
│
├── app/                       ← THE WEB LAYER (what you wrote / I wrote)
│   ├── __init__.py
│   ├── config.py              ← get_agent_config() + load_dotenv()
│   ├── agent_factory.py       ← create_real_agent() / close_real_agent()
│   ├── session_store.py       ← SessionStore + Session dataclass
│   ├── approvals.py           ← ApprovalBridge (asyncio.Event)
│   ├── sse.py                 ← event_to_sse() / sse_frame()
│   ├── fake_agent.py          ← FakeAgent (for testing)
│   └── routes/
│       ├── __init__.py
│       ├── chat.py            ← GET /api/chat/stream
│       ├── approve.py         ← POST /api/approve
│       ├── sessions.py        ← all session + persistence endpoints
│       └── meta.py            ← tools + config endpoints
│
├── agent/                     ← AGENT CORE (copied, minimal modification)
│   ├── agent.py               ← Agent class + _agentic_loop()
│   ├── events.py              ← AgentEvent + AgentEventType
│   ├── session.py             ← Session (composes subsystems)
│   └── persistence.py         ← SessionSnapshot + PersistenceManager
│
├── client/
│   ├── llm_client.py          ← LLMClient (OpenAI async wrapper)
│   └── response.py            ← StreamEvent, TokenUsage, ToolCall
│
├── config/
│   ├── config.py              ← Config (Pydantic), ApprovalPolicy, etc.
│   └── loader.py              ← load_config(), get_data_dir()
│
├── context/
│   ├── manager.py             ← ContextManager
│   ├── compaction.py          ← ChatCompactor
│   └── loop_detector.py       ← LoopDetector
│
├── tools/
│   ├── base.py                ← Tool ABC, ToolResult, ToolInvocation
│   ├── registry.py            ← ToolRegistry, create_default_registry
│   ├── subagents.py           ← SubagentTool
│   ├── discovery.py           ← ToolDiscoveryManager
│   ├── builtin/               ← 13 builtin tools
│   └── mcp/                   ← MCP client/manager/tool
│
├── safety/
│   └── approval.py            ← ApprovalManager, dangerous/safe patterns
│
├── hooks/
│   └── hook_system.py         ← HookSystem
│
├── prompts/
│   └── system_prompt.py       ← System prompt construction
│
└── utils/
    ├── errors.py              ← AgentError, ConfigError
    ├── paths.py               ← Path utilities
    └── text.py                ← Token counting, truncation
```

---

## 4. Data Flow: A Message, End to End

This is the **most important section**. Follow a single user message from
browser to LLM and back.

```
User types: "Read main.py and tell me what it does"
    │
    ▼
[xterm.js] Enter key captured by onData() → sendMessage()
    │  fetch("GET", "/api/chat/stream", params={session_id, message})
    ▼
[FastAPI] routes/chat.py → chat_stream()
    │  1. store.get(session_id) → Session (with live Agent)
    │  2. session.state = "streaming"
    │  3. Returns StreamingResponse(gen())
    ▼
[Async Generator gen()]
    │  async for event in session.agent.run(message):
    │      yield event_to_sse(event)
    ▼
[Agent] agent.py → run(message)
    │  1. hook_system.trigger_before_agent()
    │  2. yield AGENT_START
    │  3. context_manager.add_user_messages(message)
    │  4. _agentic_loop():
    │      for turn in range(max_turns):
    │          a. Check compression → compress if needed
    │          b. Get tool schemas
    │          c. LLMClient.chat_completion(messages, tools) → stream
    │          d. For each stream event:
    │              - TEXT_DELTA → yield AgentEvent.text_delta(content)
    │              - TOOL_CALL_COMPLETE → collect tool calls
    │          e. Add assistant message to context
    │          f. IF no tool calls → prune → RETURN
    │          g. FOR each tool call:
    │              - yield TOOL_CALL_START
    │              - [APPROVAL CHECK — see §6]
    │              - tool_registry.invoke() → ToolResult
    │              - yield TOOL_CALL_COMPLETE
    │              - Add tool result to context
    │          h. LoopDetector check
    ▼
[FastAPI] Each AgentEvent → SSE frame → sent to browser
    │
    │  event: TEXT_DELTA
    │  data: {"type": "TEXT_DELTA", "content": "Let me read "}
    │
    │  event: TOOL_CALL_START
    │  data: {"type": "TOOL_CALL_START", "call_id": "c1", "name": "read_file", ...}
    │
    │  event: TOOL_CALL_COMPLETE
    │  data: {"type": "TOOL_CALL_COMPLETE", "call_id": "c1", "success": true, ...}
    │
    │  event: TEXT_COMPLETE
    │  data: {"type": "TEXT_COMPLETE", "content": "I read main.py. It does..."}
    │
    ▼
[xterm.js] app.js parses each frame, writes to terminal
    │  TEXT_DELTA → term.write(content)
    │  TOOL_CALL_START → render "▸ name ► RUNNING"
    │  TOOL_CALL_COMPLETE → render "■ name ■ done"
    │  TEXT_COMPLETE → render "╰─ END ─╯"
    ▼
User sees the response stream in real-time in the terminal.
```

---

## 5. Session Lifecycle

```
┌─────────────────────────────────────────────────────────────────────┐
│  POST /api/sessions?fake=false                                      │
│  ┌───────────────────────────────────────────────────────────────┐  │
│  │ 1. get_agent_config() → Config (from .ai-agent/config.toml)  │  │
│  │ 2. ApprovalBridge() → bridge                                 │  │
│  │ 3. create_real_agent(config, bridge)                         │  │
│  │    → Agent(config, approval_bridge=bridge)                   │  │
│  │    → await agent.__aenter__()  ← MCP connect, ContextManager │  │
│  │ 4. store.create(agent, is_real=True,                         │  │
│  │                  session_id=agent.session.session_id)         │  │
│  │ 5. session.approval_bridge = bridge                          │  │
│  │ 6. Return {session_id}                                       │  │
│  └───────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────┘
         │
         │  (many messages: GET /api/chat/stream)
         │
         ▼
┌─────────────────────────────────────────────────────────────────────┐
│  DELETE /api/sessions/{session_id}                                  │
│  ┌───────────────────────────────────────────────────────────────┐  │
│  │ 1. store.pop(session_id) → Session                           │  │
│  │ 2. await close_real_agent(agent)                             │  │
│  │    → await agent.__aexit__()  ← close LLM client             │  │
│  │ 3. Return {status: "deleted"}                                │  │
│  └───────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────┘
```

**Key invariant:** The `session_id` returned by `POST /api/sessions` is the
**same** as `agent.session.session_id`. This means:
- The ID in the URL == the ID in the saved `.json` files
- `/save` writes to `{agent.session.session_id}.json`
- `/resume` loads `{saved_id}.json` and the new session reuses that ID
- No translation layer needed

---

## 6. The Approval Flow (Deep Dive)

This is the most complex part. Here's exactly what happens, step by step.

### 6.1 The Problem

The terminal agent's approval is **synchronous/blocking**:
```python
# In tool_registry.invoke():
confirm_result = approval_manager.request_confirmation(confirmation)
# ↑ This calls confirmation_callback(confirmation) which BLOCKS
#   waiting for the user to type "y/n" in the terminal.
```

In a web app, we **cannot block** the SSE stream. The stream must keep
flowing (the front-end is listening). So we need the agent to:
1. **Yield** an event (so the front-end knows approval is needed)
2. **Pause** (wait for the user's decision)
3. **Resume** (continue with the tool call)

### 6.2 The Solution: `ApprovalBridge` + `asyncio.Event`

```
┌──────────────────────────────────────────────────────────────────────────┐
│  agent.py _agentic_loop() (MODIFIED — our copy only)                    │
│                                                                         │
│  for tool_call in tool_calls:                                           │
│      yield TOOL_CALL_START                                              │
│                                                                         │
│      ┌─────────────────────────────────────────────────────────────┐    │
│      │  NEW: Web approval pre-check (only if approval_bridge set)  │    │
│      │                                                             │    │
│      │  1. tool.get_confirmation(invocation) → ToolConfirmation    │    │
│      │  2. approval_manager.check_approval(context) → decision     │    │
│      │  3. IF decision == NEEDS_CONFIRMATION:                      │    │
│      │       a. yield APPROVAL_REQUEST event                       │    │
│      │       b. await bridge.wait(approval_id)  ← PAUSES HERE     │    │
│      │       c. Install one-shot confirmation_callback             │    │
│      │          (returns the user's decision)                      │    │
│      └─────────────────────────────────────────────────────────────┘    │
│                                                                         │
│      tool_registry.invoke(name, args, ...)                              │
│      │  (inside invoke(): check_approval → NEEDS_CONFIRMATION          │
│      │   → request_confirmation → our one-shot callback → approved)   │
│      ▼                                                                  │
│      yield TOOL_CALL_COMPLETE                                           │
└──────────────────────────────────────────────────────────────────────────┘
         │
         │  (SSE stream carries APPROVAL_REQUEST to the browser)
         ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  Front-end (xterm.js terminal)                                           │
│  • Sees APPROVAL_REQUEST event on SSE stream                            │
│  • Renders approval panel in the terminal                               │
│  • Shows "Approve? [y/n] >" prompt — user types y/n in the terminal    │
│  • On Enter: POST /api/approve {session_id, approval_id, approved: true} │
└──────────────────────────────────────────────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  routes/approve.py                                                      │
│  • store.get(session_id) → session                                     │
│  • session.approval_bridge.resolve(approval_id, True)                   │
│    → sets the asyncio.Event                                             │
└──────────────────────────────────────────────────────────────────────────┘
         │
         │  (asyncio.Event.set() → the agent's await unblocks)
         ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  agent.py resumes                                                       │
│  • bridge.wait() returns (True, "")                                    │
│  • confirmation_callback is set to return approved=True                 │
│  • tool_registry.invoke() proceeds → tool executes                      │
│  • yield TOOL_CALL_COMPLETE                                             │
│  • SSE stream continues                                                 │
└──────────────────────────────────────────────────────────────────────────┘
```

### 6.3 Why a "one-shot callback"?

The agent's `_agentic_loop()` does the approval pre-check **before** calling
`tool_registry.invoke()`. But `invoke()` **also** does its own approval check
internally (it's in the original code). To avoid a **second** approval prompt:

1. We pre-check in `_agentic_loop()` and get the user's decision.
2. We install a **one-shot** `confirmation_callback` that returns that decision.
3. When `invoke()` reaches its internal `request_confirmation()`, it calls our
   one-shot callback → gets the pre-made answer → proceeds.

This means **zero changes to `tool_registry.py`** — we work around it.

### 6.4 The `ApprovalBridge` class

```python
class ApprovalBridge:
    # One per session. Maps approval_id → PendingApproval.

    def register(self, approval_id) → asyncio.Event
        # Create a pending approval, return the event to await.

    async def wait(self, approval_id) → (approved: bool, comment: str)
        # Agent calls this. Pauses until resolve() is called.

    def resolve(self, approval_id, approved, comment) → bool
        # FastAPI /api/approve calls this. Sets the event.
```

All calls happen on the **same uvicorn event loop**, so no locks/threads needed.

---

## 7. The SSE Protocol

### 7.1 Wire Format

Each `AgentEvent` becomes one SSE frame:

```
event: <TYPE>\n
data: <JSON>\n
\n
```

### 7.2 Event Types and Their `data` Fields

| Event | `data` fields | When |
|-------|--------------|------|
| `AGENT_START` | `message` | Agent begins processing |
| `TEXT_DELTA` | `content` | Each chunk of streaming text |
| `TEXT_COMPLETE` | `content`, `usage` | Full text is done |
| `TOOL_CALL_START` | `call_id`, `name`, `arguments` | Tool is about to run |
| `TOOL_CALL_COMPLETE` | `call_id`, `name`, `success`, `output`, `error`, `metadata`, `diff`, `truncated`, `exit_code` | Tool finished |
| `APPROVAL_REQUEST` | `approval_id`, `call_id`, `name`, `description`, `command`, `is_dangerous` | User approval needed |
| `AGENT_ERROR` | `error`, `details` | Something went wrong |
| `AGENT_USAGE` | `usage` | Token usage report |

### 7.3 Example: A Full SSE Stream

```
event: AGENT_START
data: {"type": "AGENT_START", "message": "read main.py"}

event: TEXT_DELTA
data: {"type": "TEXT_DELTA", "content": "Let me "}

event: TEXT_DELTA
data: {"type": "TEXT_DELTA", "content": "read that file."}

event: TOOL_CALL_START
data: {"type": "TOOL_CALL_START", "call_id": "c1", "name": "read_file", "arguments": {"path": "main.py"}}

event: TOOL_CALL_COMPLETE
data: {"type": "TOOL_CALL_COMPLETE", "call_id": "c1", "name": "read_file", "success": true, "output": "def main():...", "error": null, "metadata": {}, "diff": null, "truncated": false, "exit_code": null}

event: TEXT_DELTA
data: {"type": "TEXT_DELTA", "content": "\n\nThe file contains a simple main function."}

event: TEXT_COMPLETE
data: {"type": "TEXT_COMPLETE", "content": "Let me read that file.\n\nThe file contains a simple main function.", "usage": "TokenUsage(...)"}
```

---

## 8. API Reference (All Endpoints)

### 8.1 Health

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/healthz` | `{status, active_sessions}` |

### 8.2 Chat (SSE)

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/chat/stream?session_id=...&message=...` | SSE stream of agent events |

**Response:** `text/event-stream` (see §7)

**Errors:**
- `404` — unknown session_id
- `409` — session is already streaming

### 8.3 Approvals

| Method | Path | Body | Description |
|--------|------|------|-------------|
| `POST` | `/api/approve` | `{session_id, approval_id, approved, comment?}` | Resolve a pending approval |

**Errors:**
- `404` — unknown session or approval_id
- `400` — session has no approval bridge (fake session)

### 8.4 Sessions

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/sessions?fake=true\|false` | Create session |
| `GET` | `/api/sessions` | List active sessions |
| `DELETE` | `/api/sessions/{id}` | Delete session (closes agent) |
| `POST` | `/api/sessions/{id}/clear` | Clear context + loop detector |
| `GET` | `/api/sessions/{id}/stats` | Session statistics |
| `GET` | `/api/sessions/{id}/mcp` | MCP server status |
| `POST` | `/api/sessions/{id}/save` | Save session manually (`backend/.ai-agent/saved_sessions.json`) |
| `GET` | `/api/sessions/saved` | List manually saved sessions |
| `DELETE` | `/api/sessions/saved/{id}` | Remove a manually saved session |
| `GET` | `/api/sessions/{id}/messages` | Fetch non-system conversation history for replay |
| `POST` | `/api/sessions/resume` | `{session_id}` → resume saved session + return messages |
| `POST` | `/api/sessions/{id}/checkpoint` | Create checkpoint |
| `POST` | `/api/sessions/{id}/restore` | `{checkpoint_id}` → restore |

### 8.5 Metadata

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/tools?session_id=...` | List available tools |
| `GET` | `/api/config?session_id=...` | Get config summary |
| `PATCH` | `/api/config?session_id=...` | `{model?, approval?, reasoning?, temperature?, context_window?, max_turns?, cwd?, persist?}` |

---

## 9. Examples (cURL)

```bash
# 1. Create a session
curl -X POST "http://127.0.0.1:8000/api/sessions?fake=false"
# → {"session_id": "abc-123", "state": "idle"}

# 2. Stream a message (SSE)
curl -N "http://127.0.0.1:8000/api/chat/stream?session_id=abc-123&message=Hello"
# → event: AGENT_START
# → event: TEXT_DELTA
# → ...

# 3. List tools
curl "http://127.0.0.1:8000/api/tools?session_id=abc-123"
# → {"tools": [{"name": "read_file", ...}, ...], "count": 15}

# 4. Get config
curl "http://127.0.0.1:8000/api/config?session_id=abc-123"
# → {"model": "dicksondickson/...", "temperature": 0.6, "approval": "on-request", ...}

# 5. Change model
curl -X PATCH "http://127.0.0.1:8000/api/config?session_id=abc-123" \
     -H "Content-Type: application/json" \
     -d '{"model": "openai/gpt-4o"}'

# 6. Change approval policy
curl -X PATCH "http://127.0.0.1:8000/api/config?session_id=abc-123" \
     -H "Content-Type: application/json" \
     -d '{"approval": "yolo"}'

# 7. Change reasoning effort
curl -X PATCH "http://127.0.0.1:8000/api/config?session_id=abc-123" \
     -H "Content-Type: application/json" \
     -d '{"reasoning": "high"}'

# 8. Save session
curl -X POST "http://127.0.0.1:8000/api/sessions/abc-123/save"
# → {"status": "saved", "session_id": "abc-123"}

# 9. List saved sessions
curl "http://127.0.0.1:8000/api/sessions/saved"
# → {"sessions": [{"session_id": "abc-123", ...}], "count": 1}

# 10. Resume a saved session
curl -X POST "http://127.0.0.1:8000/api/sessions/resume" \
     -H "Content-Type: application/json" \
     -d '{"session_id": "abc-123"}'
# → {"status": "resumed", "session_id": "abc-123"}

# 11. Create a checkpoint
curl -X POST "http://127.0.0.1:8000/api/sessions/abc-123/checkpoint"
# → {"status": "checkpoint_created", "checkpoint_id": "abc-123_20261121_143022"}

# 12. Restore from a checkpoint
curl -X POST "http://127.0.0.1:8000/api/sessions/abc-123/restore" \
     -H "Content-Type: application/json" \
     -d '{"checkpoint_id": "abc-123_20261121_143022"}'

# 13. Clear conversation
curl -X POST "http://127.0.0.1:8000/api/sessions/abc-123/clear"
# → {"status": "cleared"}

# 14. Get stats
curl "http://127.0.0.1:8000/api/sessions/abc-123/stats"
# → {"session_id": "abc-123", "turn_count": 5, "message_count": 12, ...}

# 15. Get MCP status
curl "http://127.0.0.1:8000/api/sessions/abc-123/mcp"
# → {"servers": [], "count": 0}

# 16. Approve a pending action
curl -X POST "http://127.0.0.1:8000/api/approve" \
     -H "Content-Type: application/json" \
     -d '{"session_id": "abc-123", "approval_id": "xyz-789", "approved": true}'

# 17. Delete a session
curl -X DELETE "http://127.0.0.1:8000/api/sessions/abc-123"
# → {"status": "deleted"}
```

---

## 10. How to Run

```bash
# Recommended one-command launcher from the Agentic-coding root:
cd Agentic-coding
python run.py

# Or start only the backend server directly from backend/:
# Create your .env in backend/:
#   OPENROUTER_API_KEY=your_api_key_here
#   BASE_URL=https://openrouter.ai/api/v1
cd Agentic-coding/backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

**Required env vars (in `backend/.env`):**
- `OPENROUTER_API_KEY` — your OpenRouter or provider API key
- `BASE_URL` — (optional) defaults to OpenRouter

**Optional (in `backend/.ai-agent/config.toml`):**
- Model name, temperature, context_window
- MCP servers (none configured by default)

---

## 11. How to Test

```bash
# Backend endpoint tests (from Agentic-coding/ root):
python tests\backend\test_backend.py backend
python tests\backend\test_approval.py backend
python tests\backend\test_comprehensive.py backend
python tests\backend\test_sse_deep.py backend

# Full-stack / launcher / static UI / live LLM tests:
python tests\test_ui.py
python tests\test_web.py
python tests\test_live_e2e.py
python tests\test_shell_e2e.py
python tests\test_run.py
```

(These test scripts now live under `Agentic-coding/tests/`.)

---

## 12. Debugging Tips

### 12.1 "The SSE stream is empty / no events"

- Check the server console for exceptions (the `gen()` in `chat.py` catches
  all exceptions and yields an `AGENT_ERROR` frame).
- Verify the session exists: `GET /api/sessions`
- Verify the session is not already streaming: `409` means it is.
- If using `fake=false`, verify `OPENROUTER_API_KEY` is set.

### 12.2 "Approval is not working / agent is stuck"

- Check that `session.approval_bridge` is not `None` (only real sessions have it).
- The `APPROVAL_REQUEST` event should appear in the SSE stream. If it doesn't,
  the approval decision was not `NEEDS_CONFIRMATION` (it was auto-approved or
  rejected by policy).
- The `POST /api/approve` must use the **exact** `approval_id` from the
  `APPROVAL_REQUEST` event.
- If the approval_id is already resolved, you get a `404`.

### 12.3 "Session not found" (404)

- The session was deleted (or the server restarted — in-memory store is wiped).
- Check `GET /api/sessions` for active sessions.
- If you saved a session, use `POST /api/sessions/resume` to bring it back.

### 12.4 "Model changed but LLM still uses old model"

- `PATCH /api/config` updates `config.model_name` AND
  `session.client.config.model_name` (the deep reference the LLMClient reads).
- Verify with `GET /api/config` after the patch.

### 12.5 "MCP servers not connecting"

- Check `backend/.ai-agent/config.toml` for `[mcp_servers]` entries.
- Each server needs either `command` (stdio) or `url` (SSE/HTTP).
- `GET /api/sessions/{id}/mcp` shows connection status.
- MCP errors during `initialize()` are logged but don't crash the session
  (`return_exceptions=True` in `asyncio.gather`).

### 12.6 "The agent is looping / repeating itself"

- The `LoopDetector` (in `context/loop_detector.py`) detects:
  - Same action 3× consecutively
  - Repeating pattern of length 2 or 3
- When detected, it injects a "loop breaker prompt" as a user message.
- You can check `GET /api/sessions/{id}/stats` for `turn_count` — if it's
  very high, the loop detector may be fighting a persistent pattern.

### 12.7 "Context is too large / compression happening"

- `ContextManager.needs_compression()` triggers at 80% of `context_window`.
- `ChatCompactor` summarizes the conversation via a separate LLM call.
- After compression, old messages are replaced with a summary.
- You'll see a `TEXT_DELTA` event with the summary content.

### 12.8 Where to look for specific issues

| Problem area | File to check |
|---|---|
| SSE not streaming | `app/routes/chat.py` → `gen()` |
| Event serialization | `app/sse.py` → `event_to_sse()` |
| Agent loop logic | `agent/agent.py` → `_agentic_loop()` |
| Tool execution | `tools/registry.py` → `invoke()` |
| Approval decision | `safety/approval.py` → `check_approval()` |
| Approval bridge | `app/approvals.py` → `ApprovalBridge` |
| LLM API errors | `client/llm_client.py` → `chat_completion()` |
| Context / tokens | `context/manager.py` → `ContextManager` |
| Config loading | `config/loader.py` → `load_config()` |
| Persistence | `agent/persistence.py` → `PersistenceManager` |
| Session state | `app/session_store.py` → `SessionStore` |

---

## 13. The One Modification to the Agent Core

The **only** change made to the copied agent core (vs. the parent project) is:

| File | Change | Why |
|------|--------|-----|
| `agent/events.py` | Added `APPROVAL_REQUEST` to `AgentEventType` + classmethod | Web UI needs to know when approval is pending |
| `agent/agent.py` | `__init__` accepts `approval_bridge` param; `_agentic_loop()` has a pre-check block before `invoke()` | Non-blocking web approvals |

**Everything else** (LLM client, tools, context, safety, hooks, prompts,
persistence) is **byte-for-byte identical** to the parent project.

If you want to verify:
```bash
# Compare any file (example):
diff "parent\tools\registry.py" "Agentic-coding\backend\tools\registry.py"
# → (no output = identical)

diff "parent\agent\agent.py" "Agentic-coding\backend\agent\agent.py"
# → (shows the approval_bridge and self.config.cwd updates)
```

---

## 14. Design Decisions (and Why)

| Decision | Why |
|----------|-----|
| **In-memory session store** | Single-user local tool. No DB needed. Swappable later. |
| **SSE (not WebSocket)** | Agent is one-directional. SSE is simpler, no upgrade handshake. |
| **REST for approvals** | Approvals are rare, discrete actions. A POST is enough. |
| **`asyncio.Event` for approval** | Same event loop, no threads, no locks. Clean pause/resume. |
| **One-shot callback trick** | Avoids modifying `tool_registry.py`. Works around its internal check. |
| **Web session_id = agent session_id** | Matches terminal. No translation. Save/resume work naturally. |
| **`?fake=true` on session create** | Lets you test the full SSE pipeline without an API key. |
| **`load_dotenv()` in `app/config.py`** | Picks up `backend/.env` early, before Config properties read env. |
| **Hooks disabled in config.toml** | The test hooks (`python ./scripts/test_tool.py`) added subprocess latency to every event. |

---

## 15. What's NOT Here (Yet)

- **Front-end V2 features** — session sidebar, settings panel, diff rendering, token-usage footer (see `frontend/frontend.md` §8)
- **Auth** — local single-user, no auth. Add later if needed.
- **Rate limiting** — the LLM client has retry/backoff, but no explicit rate limit.
- **Multi-user** — in-memory store is per-server. Multi-user needs Redis/DB.
- **WebSocket** — not needed. SSE + REST covers all cases.

---

## 16. Quick Reference: "I want to..."

| I want to... | Look at... |
|---|---|
| Add a new endpoint | `app/routes/` (copy an existing route) |
| Change the model | `PATCH /api/config` or edit `.ai-agent/config.toml` |
| Add an MCP server | Edit `.ai-agent/config.toml` → `[mcp_servers]` |
| Change approval policy | `PATCH /api/config` with `{"approval": "yolo"}` |
| Debug a tool call | `tools/registry.py` → `invoke()` |
| Debug an LLM error | `client/llm_client.py` → `chat_completion()` |
| Add a new tool | `tools/builtin/` (new file) + register in `__init__.py` |
| Change the system prompt | `prompts/system_prompt.py` |
| Add a hook | `.ai-agent/config.toml` → `[[hooks]]` + `hooks_enabled = true` |
| Understand the agent loop | `agent/agent.py` → `_agentic_loop()` |
| Understand context management | `context/manager.py` |
| Understand persistence | `agent/persistence.py` |
