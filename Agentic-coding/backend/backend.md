# Back-End Architecture — FastAPI Service

> **Read this after** [`../architecture.md`](../architecture.md). This file is the
> source of truth for the **FastAPI back-end** that wraps the existing AI coding
> agent and exposes it over SSE + REST.

---

## 1. Purpose

The back-end is a thin **async web service** that:

1. Owns **live agent sessions** (one `Agent` per `session_id`).
2. Streams the agent's `AgentEvent`s to the front-end as **SSE**.
3. Bridges **approvals** (front-end decision → paused agent) over **REST**.
4. Exposes **session management** and **metadata** (tools, config) endpoints.

It does **no** LLM logic, no tool execution, no context management — all of that
delegates to the existing agent core. The back-end is a *transport + lifecycle*
layer.

---

## 2. File Layout

```
backend/
├── backend.md             ← this file
├── README.md              ← owner-facing deep-dive (API reference, examples, debugging)
├── main.py                ← FastAPI entry point (lifespan, CORS, StaticFiles mount)
├── requirements.txt
├── .ai-agent/             ← local agent config (config.toml, mcplist.txt, custom tools)
├── (agent/ client/ config/ context/ tools/ safety/ hooks/ prompts/ utils/)
│                          ← copied agent core (imported locally via sys.path[0])
└── app/
    ├── __init__.py
    ├── config.py          ← get_agent_config() + load_dotenv()
    ├── session_store.py   ← in-memory registry of live sessions
    ├── sse.py             ← AgentEvent → SSE frame (de)serialization
    ├── approvals.py       ← non-blocking approval bridge (asyncio.Event map)
    ├── agent_factory.py   ← create_real_agent() / close_real_agent()
    ├── fake_agent.py      ← FakeAgent (SSE pipeline testing without API key)
    └── routes/
        ├── __init__.py
        ├── chat.py        ← GET  /api/chat/stream        (SSE)
        ├── approve.py     ← POST /api/approve            (approval decision)
        ├── sessions.py    ← POST/GET/DELETE /api/sessions + 9 persistence endpoints
        └── meta.py        ← GET  /api/tools, GET/PATCH /api/config
```

---

## 3. The FastAPI App (`main.py`)

```python
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.routes import chat, approve, sessions, meta
from app.session_store import SessionStore


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    from app.agent_factory import close_real_agent
    for session in app.state.store.list():
        if session.is_real:
            await close_real_agent(session.agent)
    app.state.store._sessions.clear()


app = FastAPI(title="Agentic Coding API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.state.store = SessionStore()

app.include_router(chat.router, prefix="/api")
app.include_router(sessions.router, prefix="/api")
app.include_router(approve.router, prefix="/api")
app.include_router(meta.router, prefix="/api")


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "active_sessions": app.state.store.count()}


# Mounted last so /api/* and /healthz always take precedence:
_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if _FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIR), html=True), name="frontend")
```

**Run:** `uvicorn main:app --host 127.0.0.1 --port 8000`
**Base URL:** `http://127.0.0.1:8000`

> CORS: The front-end is served from the same origin (the FastAPI app mounts
> the static files at `/`), so CORS is not needed in practice. A
> `CORSMiddleware` is included for safety in case the front-end is ever
> served from a different origin during development.

---

## 4. Configuration (`app/config.py`)

The agent core already has a `Config` (Pydantic) loaded from
`.ai-agent/config.toml` + env vars. The back-end **reuses the local copied loader**
(`backend/config/loader.py`, resolved via `sys.path[0] == backend/`) and calls
`load_dotenv()` on `backend/.env` early so `Config` properties pick up API keys:

```python
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from config.loader import load_config          # local copy in backend/config/
from config.config import Config

def get_agent_config(cwd: Path | None = None) -> Config:
    """Build the agent Config the same way the terminal main.py does."""
    cwd = cwd or Path.cwd()
    config = load_config(cwd)
    ...
```

Runtime-switchable bits (model name, approval policy) are exposed via
`GET/PATCH /api/config` and applied to the *live session's* config object.

---

## 5. Session Store (`app/session_store.py`)

The single most important back-end concept. It maps `session_id → live agent`.

```python
import uuid
from dataclasses import dataclass, field
from datetime import datetime

@dataclass
class Session:
    session_id: str
    agent: object                       # FakeAgent (dev) or real Agent
    is_real: bool = False               # True → close via Agent.__aexit__
    created_at: datetime = field(default_factory=datetime.now)
    state: str = "idle"                 # idle | streaming
    approval_bridge: object | None = None  # ApprovalBridge (real sessions only)

class SessionStore:
    def __init__(self):
        self._sessions: dict[str, Session] = {}

    def create(self, agent: object, is_real: bool = False, session_id: str | None = None) -> Session: ...
    def get(self, session_id: str) -> Session: ...   # KeyError if missing
    def pop(self, session_id: str) -> Session | None: ...
    def delete(self, session_id: str) -> bool: ...
    def list(self) -> list[Session]: ...
    def count(self) -> int: ...
```

**Lifecycle rules:**
- **Created** by `POST /api/sessions` (or lazily on first chat if the
  `session_id` is unknown — the front-end should always create first).
- **Destroyed** by `DELETE /api/sessions/{id}` (closes the agent's MCP
  connections / LLM client via the agent's `__aexit__`) or on server shutdown.
- **Never** created inside an SSE handler if it already exists — we *reuse* it,
  so conversation history persists across messages.

> Storage is **in-memory**. For a single-user local tool this is correct. The
> interface (`create/get/delete/list`) is deliberately small so it can be swapped
> for Redis/DB later without touching the routes.

---

## 6. The Approval Bridge (`app/approvals.py`)

This is the crux. It makes the *blocking* approval in the agent core
*non-blocking* from the HTTP layer's perspective.

### 6.1 How it works

```python
import asyncio
from dataclasses import dataclass

@dataclass
class PendingApproval:
    approval_id: str
    event: asyncio.Event                 # set() when the user decides
    result: bool = False                 # True = approved, False = rejected
    comment: str = ""

class ApprovalBridge:
    """One per Session. Maps approval_id → PendingApproval."""
    def __init__(self):
        self._pending: dict[str, PendingApproval] = {}

    def register(self, approval_id: str) -> asyncio.Event:
        pa = PendingApproval(approval_id=approval_id, event=asyncio.Event())
        self._pending[approval_id] = pa
        return pa.event

    async def wait(self, approval_id: str) -> tuple[bool, str]:
        pa = self._pending[approval_id]
        await pa.event.wait()
        return pa.result, pa.comment

    def resolve(self, approval_id: str, approved: bool, comment: str = "") -> bool:
        """Called by POST /api/approve. Returns False if id unknown/expired."""
        pa = self._pending.pop(approval_id, None)
        if pa is None:
            return False
        pa.result = approved
        pa.comment = comment
        pa.event.set()
        return True

    def pending_count(self) -> int:
        return len(self._pending)
```

### 6.2 The two integration strategies

Two ways to integrate the web approval with the agent core existed. **Strategy B
is what is implemented.** (Strategy A is kept here only as the design history.)

**Strategy A — wrap, don't touch the core (NOT used):**
- The back-end *intercepts* the agent's event stream, re-derives the approval
  decision itself, and synthesizes results.
- **Why not used:** it duplicates approval-decision logic in the back-end and
  bypasses the agent's own approval path — two sources of truth.

**Strategy B — non-blocking core (IMPLEMENTED ✅):**
- The agent's tool-execution path (`agent/agent.py` `_agentic_loop`) does a
  pre-approval check *before* `tool_registry.invoke()`. If the decision is
  `NEEDS_CONFIRMATION`, it:
  1. `bridge.register(approval_id)`,
  2. yields an `APPROVAL_REQUEST` event (carried over SSE to the front-end),
  3. `await bridge.wait(approval_id)` — **pauses the agent here**,
  4. installs a **one-shot `confirmation_callback`** returning the user's
     decision, so `invoke()`'s *own* internal re-check auto-resolves without a
     second prompt.
- The back-end's `POST /api/approve` calls `bridge.resolve(...)`, which sets the
  `asyncio.Event` and resumes the agent on the already-open SSE stream.
- **Why the one-shot callback:** `tool_registry.invoke()` also runs its own
  approval check internally (original code). Pre-checking in the loop and
  planting a one-shot answer means **zero changes to `tool_registry.py`** — we
  work around it. See `README.md` §6.3 for the full sequence.

> The `ApprovalBridge` class is identical in both strategies — only *who* calls
> `register`/`wait` moves (the core in B, the back-end in A).

---

## 7. SSE Serialization (`app/sse.py`)

One function: turn an `AgentEvent` into a well-formed SSE frame string.

```python
import json
from agent.events import AgentEvent, AgentEventType

def event_to_sse(event: AgentEvent) -> str:
    """Serialize one AgentEvent into an SSE frame.

    SSE frame format:
        event: <TYPE>\n
        data: <json>\n
        \n
    """
    payload = {
        "type": event.type.name,
        **event.data,
    }
    return f"event: {event.type.name}\n" \
           f"data: {json.dumps(payload, default=str)}\n" \
           f"\n"
```

**Event → front-end meaning map** (the contract; mirrored in `frontend.md`):

| `AgentEventType`   | `data` fields (typical)                        | Front-end action |
|--------------------|------------------------------------------------|------------------|
| `AGENT_START`      | `message`                                      | (optional) reset turn |
| `TEXT_DELTA`       | `content`                                      | append to live message |
| `TEXT_COMPLETE`    | `content`, `usage`                             | finalize assistant message |
| `TOOL_CALL_START`  | `call_id`, `name`, `arguments`                 | render "running" tool panel |
| `TOOL_CALL_COMPLETE`| `call_id`, `name`, `success`, `output`, `error`, `metadata`, `diff`, `truncated`, `exit_code` | finalize tool panel |
| `APPROVAL_REQUEST` | `approval_id`, `call_id`, `name`, `description`, `command`, `is_dangerous` | render approval card |
| `AGENT_ERROR`      | `error`, `details`                             | render error banner |
| `AGENT_USAGE`      | `usage`                                        | (optional) status bar |

> `default=str` in `json.dumps` guards against non-JSON-serializable values
> (e.g. `Path`, `datetime`) leaking from tool metadata.

---

## 8. The Chat / Stream Route (`app/routes/chat.py`)

The heart of the back-end. It opens an SSE stream for one user message.

```python
from fastapi import APIRouter, Query, Request, HTTPException
from fastapi.responses import StreamingResponse
from app.sse import event_to_sse, sse_frame

router = APIRouter()

@router.get("/chat/stream")
async def chat_stream(
    request: Request,
    session_id: str = Query(...),
    message: str = Query(...),
):
    store = request.app.state.store
    session = store.get(session_id)          # 404 if unknown
    session.state = "streaming"

    async def gen():
        try:
            async for event in session.agent.run(message):
                # Strategy B: the agent itself yields APPROVAL_REQUEST and
                # pauses on the bridge (see §6.2). The route just serializes
                # every event — no interception here.
                yield event_to_sse(event)
        except Exception as e:               # never let the stream die silently
            yield sse_frame(
                "AGENT_ERROR",
                {"error": str(e), "details": {"type": type(e).__name__}},
            )
        finally:
            session.state = "idle"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",      # disable proxy buffering
        },
    )
```

**Key points:**
- The response is a `StreamingResponse` over an **async generator** — this is
  exactly the shape the agent's `run()` already has, so the mapping is trivial.
- `session_id` + `message` arrive as **query params** (GET). The front-end
  streams this with `httpx`.
- The `finally` block always returns the session to `idle`, so a dropped
  connection doesn't wedge the session.
- Errors are *yielded* as an `AGENT_ERROR` frame, not raised — the front-end
  sees a clean error event and the stream closes normally.

---

## 9. The Approval Route (`app/routes/approve.py`)

```python
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
from typing import Optional

router = APIRouter()

class ApprovalBody(BaseModel):
    session_id: str
    approval_id: str
    approved: bool
    comment: Optional[str] = ""

@router.post("/approve")
async def approve(request: Request, body: ApprovalBody):
    store = request.app.state.store
    session = store.get(body.session_id)
    bridge = getattr(session, "approval_bridge", None)
    if bridge is None:
        raise HTTPException(status_code=400,
                            detail="Session has no approval bridge (not a real agent session)")
    ok = bridge.resolve(body.approval_id, body.approved, body.comment or "")
    if not ok:
        raise HTTPException(status_code=404, detail="Unknown or already-resolved approval_id")
    return {"status": "ok", "approval_id": body.approval_id, "approved": body.approved}
```

This is the **only** write-path from the front-end during a stream. Setting the
`asyncio.Event` resumes the paused agent, which continues yielding events onto
the *already-open* SSE stream.

---

## 10. Session Management Routes (`app/routes/sessions.py`)

The lifecycle routes plus the **9 features ported 1:1 from the terminal CLI**
(the `main.py` slash-commands). Each endpoint body mirrors its terminal command.

```python
@router.post("/sessions")          # ?fake=true|false  → {session_id, state}
@router.get("/sessions")           # → [{session_id, state, created_at}]
@router.delete("/sessions/{id}")   # → {status}  (closes real agent's client + MCP)

# --- 9 terminal features, ported ---
@router.post("/sessions/{id}/clear")        # /clear      (context + loop detector)
@router.get("/sessions/{id}/stats")         # /stats
@router.get("/sessions/{id}/mcp")           # /mcp
@router.post("/sessions/{id}/save")         # /save
@router.get("/sessions/saved")              # /sessions          (list manually saved only)
@router.delete("/sessions/saved/{id}")       # remove manually saved session
@router.get("/sessions/{id}/messages")       # full conversation history for replay
@router.post("/sessions/{id}/checkpoint")   # /checkpoint
@router.post("/sessions/{id}/restore")      # /restore           {checkpoint_id}
@router.post("/sessions/resume")            # /resume            {session_id} → + messages
```

`create_session` uses the `?fake` query param: `fake=true` returns a `FakeAgent`
(SSE pipeline testing, no API key); `fake=false` creates a real `Agent` via
`agent_factory.create_real_agent()` (MCP + ContextManager + ApprovalBridge).

The real agent's async context is **entered at create** and **exited at delete**
(`agent_factory.close_real_agent`), so MCP stays connected and conversation
history is retained across messages.

`_swap_agent_session()` (used by `/restore` and `/resume`) rebuilds
`agent.session` from a `SessionSnapshot`: fresh `Session`, `initialize()`, copy
snapshot fields, replay messages into the new `ContextManager`, close the old
client + MCP, then swap. Manually saved sessions (`/save`, `/sessions/saved`, `/resume`, `DELETE /sessions/saved/{id}`) are stored in `backend/.ai-agent/saved_sessions.json` via `app/saved_sessions.py` so only explicitly saved conversations appear in Saved Sessions, and both `/resume` and `GET /sessions/{id}/messages` return full non-system messages for UI replay.

> **Key invariant:** the web `session_id` **is** the agent's `session_id`.
> `POST /sessions?fake=false` returns `agent.session.session_id`, so `/save`,
> `/resume`, `/sessions` all work with no ID translation.

---

## 11. Metadata Routes (`app/routes/meta.py`)

```python
@router.get("/tools")     # ?session_id (optional) → [{name, description, kind}]
@router.get("/config")    # ?session_id → {model, temperature, context_window,
                          #              approval, max_turns, cwd, mcp_servers, reasoning, config_path}
@router.patch("/config")  # ?session_id, body {model?, approval?, reasoning?, temperature?, context_window?, max_turns?, cwd?, persist=True}
```

- `GET /tools` is stateless without a `session_id` (builtins + subagents, no
  MCP); with a `session_id` it reads that session's live `ToolRegistry`
  (includes connected MCP tools).
- `GET/PATCH /config` require a **real** session — they return a clean `400`
  on fake sessions (guarded by `session.is_real`).
- `PATCH /config` can change `model`, `temperature`, `context_window`, `approval` policy (live
  `ApprovalManager` updated too), `max_turns`, `cwd` (validated directory; updates `ApprovalManager.cwd` + system prompt), and `reasoning` (`low|medium|high` →
  `client.reasoning_effort`). When `persist=true` (default), it merges changes into `backend/.ai-agent/config.toml` while preserving hooks/MCP sections, and `agent_factory.py` restores saved `reasoning` on new sessions. This powers the front-end **settings panel** and
  **tool list** sidebar.

---

## 12. Concurrency & Correctness Notes

- **One stream per session at a time.** If a second `GET /chat/stream` arrives
  while `session.state == "streaming"`, return `409 Conflict` (the front-end
  disables the input while streaming, so this is a guard, not a normal path).
- **The agent is a single-consumer async generator.** We never fan one agent
  out to multiple SSE clients. One session = one active stream.
- **Approvals are keyed by `approval_id`**, not by tool call, so concurrent
  (sequential) approvals in one turn don't collide.
- **Timeouts.** The SSE stream has no hard timeout by default (agent turns can
  be long). The front-end's `httpx` client sets a generous read timeout
  (e.g. 300s). A future enhancement: a heartbeat SSE comment (`: ping\n\n`)
  every N seconds to keep proxies happy.
- **Graceful shutdown.** On `SIGTERM`, iterate the store and `await _close_agent`
  for each session.

---

## 13. Error Handling Strategy

| Failure | Where handled | Client sees |
|---------|---------------|-------------|
| Unknown `session_id` | routes (404) | HTTP 404 (front-end shows "session gone, create new") |
| LLM API error mid-stream | agent core → `AGENT_ERROR` event | error banner in chat, input re-enabled |
| Tool execution error | agent core → `TOOL_CALL_COMPLETE` with `success:false` | tool panel shows error |
| Approval timeout / unknown id | `POST /api/approve` (404) | approval card shows "expired" |
| Stream broken (client gone) | `finally` in `gen()` | session reset to `idle` |

The principle: **the SSE stream should never crash.** Every foreseeable failure
becomes an event *on* the stream, so the front-end always has a coherent view.

---

## 14. Dependencies (`requirements.txt`)

```
fastapi>=0.110
uvicorn[standard]>=0.29
pydantic>=2.6
# httpx is a front-end dep; listed here only if the back-end ever proxies
# the existing agent deps (openai, tiktoken, fastmcp, ddgs, …) come from the
# parent project's environment and are NOT duplicated here.
```

> The agent core packages (`agent/`, `config/`, `tools/`, etc.) are **copied**
> directly inside `backend/`. Because uvicorn runs with `backend/` on
> `sys.path[0]`, imports resolve to the local copies here rather than the parent
> directory. The parent environment's `.venv` already provides the agent deps;
> `backend/requirements.txt` lists `fastapi` and `uvicorn[standard]`.

---

## 15. Known Issues / Technical Debt (from Code Audit)

- **`tools/registry.py` line 24–26 (`IndentationError` fixed):** A commented-out `logger.warning(...)` inside `if tool.name in self._tools:` had left an empty `if` body; `pass` was added so the backend imports cleanly.
- **`agent/agent.py` working directory (fixed in backend):** `_agentic_loop()` now passes `cwd=self.config.cwd` to `ToolInvocation` and `tool_registry.invoke()` instead of `cwd=Path.cwd()`. (Parent project still has `cwd=Path.cwd()` if syncing back.)
- **`ToolRegistry.get()` for MCP tools:** `tools/registry.py` `get(name)` currently checks `self._tools` but not `self._mcp_tools` (while `get_tools()` / `get_schemas()` include both).
- **`ApprovalPolicy.AUTO_EDIT` typo:** `config/config.py` defines `AUTO_EDIT = "auto-edut"`.
- **`frontend/app.js` session creation:** `ensureSession()` uses `GET /api/sessions?fake=false` instead of `POST /api/sessions?fake=false`.

---

## 15. Build Order (for the back-end)

1. `config.py` + `session_store.py` ✅
2. `sse.py` (event → frame) ✅
3. `routes/chat.py` with a **fake agent** (`fake_agent.py`) → SSE proven ✅
4. Wire the **real agent** into `session_store` (`agent_factory.py`) ✅
5. `routes/approve.py` + `approvals.py` (Strategy B — agent-side bridge) ✅
6. `routes/sessions.py` + `routes/meta.py` (incl. 9 persistence endpoints) ✅
7. CORS, error handling, shutdown hook ✅
8. Persistence / resume / checkpoint / restore routes ✅

**Test coverage:** `../tests/backend/test_backend.py` (53 checks, fake + real) and
`../tests/backend/test_approval.py` (6 checks, approve + reject) — all passing.

---

## 16. Open Questions

**Resolved:**
- **Strategy A vs B** for approvals → **Strategy B** implemented (agent-side pre-check + bridge). See §6.2.
- **Port** for the API (8000) → confirmed default. The front-end is served from the same port.
- **Auth** → none (local single-user).
- **CORS** → enabled in `main.py`; the front-end is served same-origin so browser CORS is not the primary path.

**Still open:**
- **Session lifetime**: kill idle sessions after N minutes, or keep until
  explicit delete / server restart? (Currently: keep until delete / restart.)
