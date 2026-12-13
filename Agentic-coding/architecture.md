# Agentic Coding — Web UI for the Terminal AI Coding Agent

> **Audience:** This document is written so that **another AI agent** (or a new
> developer) can pick up the project and immediately understand *what this is*,
> *how it is put together*, and *where to look next*. Read this file first, then
> read [`backend/backend.md`](backend/backend.md) and
> [`frontend/frontend.md`](frontend/frontend.md) for the deep-dive on each side.

---

## 1. What This Is

This is a **web front-end + web API layer** for an existing **terminal-based AI
coding agent** (the `codingaiagent` project that lives in the *parent* directory).
The existing agent is a mature, async, event-driven ReAct-style agent that already
knows how to:

- Call an LLM (streaming) via an OpenAI-compatible API (OpenRouter)
- Execute a rich tool ecosystem (file ops, shell, web search, MCP servers, sub-agents)
- Manage context (token tracking, pruning, LLM compaction)
- Enforce safety (approval policies, dangerous-command detection)
- **Yield a stream of `AgentEvent`s** as it works

The terminal UI (built on `click` + `rich`) is being **replaced** by a web stack:

| Layer | Technology | Why |
|-------|-----------|-----|
| **Front-end** | **xterm.js** (plain HTML/CSS/JS) | A *real* terminal in the browser (same engine as VS Code / GitHub). The input is a genuine terminal line — no widget seam. |
| **Back-end / API** | **FastAPI** | Native `async`, first-class SSE, and it *serves the static front-end too* (one process, one port) |
| **Transport** | **SSE (Server-Sent Events)** + REST | One-directional event stream + a small REST channel for approvals |

**The agent core is NOT rewritten.** It is *wrapped*. The existing
`Agent` / `Session` / `ToolRegistry` / `ContextManager` classes are reused almost
as-is. The only meaningful change to the agent is making the **approval flow
non-blocking** (see §5).

---

## 2. The Big Picture

```
┌────────────────────────────────────────────────────────────────────────────┐
│                         BROWSER (user's machine)                           │
│                                                                            │
│   ┌────────────────────────────────────────────────────────────────────┐   │
│   │  xterm.js Terminal  (frontend/)                                    │   │
│   │  • A real terminal in the browser (canvas/DOM)                     │   │
│   │  • Live token streaming (term.write as events arrive)              │   │
│   │  • Tool-call lines (▸ name … ► RUNNING / ■ done)                   │   │
│   │  • Approval prompt inline: "Approve? [y/n] >" (in the terminal)    │   │
│   │  • [user]> prompt line — keystrokes captured by xterm itself       │   │
│   └────────────────────────────────────────────────────────────────────┘   │
└──────────────┬─────────────────────────────────────────────┬───────────────┘
               │  (1) GET /api/chat/stream  (SSE)            │  (2) POST /api/approve
               │       message in, events out                │       approval in
               │                                              │
               ▼                                              ▼
┌────────────────────────────────────────────────────────────────────────────┐
│                    FastAPI Service  (backend/)  — port 8000                │
│                                                                            │
│   • /api/chat/stream   → SSE generator that wraps Agent.run()             │
│   • /api/approve       → resumes a paused agent after an approval         │
│   • /api/sessions/*    → create / list / resume / delete sessions         │
│   • /api/tools         → list registered tools                            │
│   • /api/config        → read / patch runtime config (model, policy)      │
│   • / (static)         → serves frontend/ (index.html, app.js, style.css) │
│                                                                            │
│   Session store: in-memory map  session_id → live Agent + state           │
└──────────────┬─────────────────────────────────────────────────────────────┘
               │  (3) async for event in agent.run(message)
               ▼
┌────────────────────────────────────────────────────────────────────────────┐
│              EXISTING AGENT CORE  (copied into backend/)                   │
│                                                                            │
│   Agent → Session → { LLMClient, ToolRegistry, ContextManager,            │
│                       MCPManager, ChatCompactor, ApprovalManager,         │
│                       HookSystem, LoopDetector }                           │
│                                                                            │
│   _agentic_loop()  →  yields AgentEvent (TEXT_DELTA, TOOL_CALL_*, …)      │
└────────────────────────────────────────────────────────────────────────────┘
```

**One process, one port.** The FastAPI back-end serves both the API and the
static xterm.js front-end. The browser talks to the same origin over HTTP.
This keeps everything simple: no CORS, no second server, no port juggling.

---

## 3. The Communication Protocol (SSE + REST)

This is the heart of the design. Understand this and the rest follows.

### 3.1 Why SSE and not WebSocket?

The agent is fundamentally a **one-directional stream**: it produces events and
the user watches. SSE is simpler than WebSocket for this:

- SSE is plain HTTP → trivial to serve behind proxies, no upgrade handshake
- FastAPI's `StreamingResponse` maps 1:1 onto the agent's async generator
- The *only* thing that needs to go back up (approvals) is a rare, discrete
  action that fits perfectly in a tiny REST POST

### 3.2 The SSE stream (`GET /api/chat/stream`)

The back-end opens an SSE stream for each user message. Each `AgentEvent`
produced by the agent is serialized as one SSE frame:

```
event: TEXT_DELTA
data: {"type": "TEXT_DELTA", "content": "Let me read "}

event: TOOL_CALL_START
data: {"type": "TOOL_CALL_START", "call_id": "c1", "name": "read_file", "arguments": {"path": "main.py"}}

event: TOOL_CALL_COMPLETE
data: {"type": "TOOL_CALL_COMPLETE", "call_id": "c1", "name": "read_file", "success": true, "output": "…", "error": null, "metadata": {}, "diff": null, "truncated": false, "exit_code": null}

event: APPROVAL_REQUEST
data: {"type": "APPROVAL_REQUEST", "approval_id": "a1", "call_id": "c2", "name": "shell", "description": "Run: rm -rf build/", "command": "rm -rf build/", "is_dangerous": true}

   … (stream pauses here; the agent is waiting on an asyncio.Event) …

event: TOOL_CALL_START
data: {"type": "TOOL_CALL_START", "call_id": "c2", "name": "shell", …}

event: TEXT_COMPLETE
data: {"type": "TEXT_COMPLETE", "content": "Done. I deleted the build directory.", "usage": "TokenUsage(...)"}
```

The front-end (`frontend/app.js`) consumes these with the browser's native
`fetch()` + `ReadableStream` API and renders each frame into the xterm.js
terminal. `TEXT_DELTA` frames are appended to the live terminal output;
`TOOL_CALL_*` frames render tool panels; `APPROVAL_REQUEST` frames trigger an
inline `Approve? [y/n] >` prompt in the terminal.

### 3.3 The approval channel (`POST /api/approve`)

When the agent hits a tool that needs approval, it does **not** block the whole
HTTP request. Instead:

1. The agent **yields** an `APPROVAL_REQUEST` event and **pauses** on an
   `asyncio.Event` (one per pending approval).
2. The SSE stream forwards that event to the browser.
3. The front-end renders an **approval panel** in the terminal, then shows
   `Approve? [y/n] >` — the user types `y`/`n` directly in the terminal.
4. On Enter, the front-end calls `POST /api/approve` with the `approval_id` and
   the decision.
5. The back-end sets the `asyncio.Event`, the agent **resumes**, and the SSE
   stream continues.

This is the single most important design decision — it is covered in depth in
both [`backend/backend.md`](backend/backend.md) (§6) and
[`frontend/frontend.md`](frontend/frontend.md) (§4).

### 3.4 Session identity

Every HTTP request carries a `session_id` (a UUID). The back-end keeps an
in-memory registry:

```
session_id  →  { agent: Agent, config: Config, state: str, … }
```

The `session_id` ties together the SSE stream, the approval posts, and the
session-management REST calls, so the *same* live agent (with its conversation
history) is reused across a chat.

---

## 4. Repository Layout

```
Agentic-coding/
├── architecture.md               ← you are here (overview + pointers)
├── run.py                        ← one-shot launcher: starts the single FastAPI process
├── tests/
│   ├── test_run.py               ← smoke test for run.py (launch, /, /healthz, teardown)
│   ├── test_ui.py                ← TestClient check for V2 static UI + /healthz
│   ├── test_web.py               ← full-stack static + fake-session SSE test (21 checks)
│   ├── test_live_e2e.py          ← live LLM + V2 assets + session/persistence E2E test (40 checks)
│   ├── test_shell_e2e.py         ← thorough live shell tool E2E test (exit 0 + exit 2 stderr, 11 checks)
│   ├── test_frontend_phase1.mjs  ← Node ESM unit tests for Phase 1 modules + themes/banner (10 checks)
│   ├── test_frontend_phase2.mjs  ← Node ESM unit tests for Phase 2 terminal/commands/Rich-box events (8 checks)
│   ├── test_frontend_phase3.mjs  ← Node ESM unit tests for Phase 3 sidebar/settings panels (1 check)
│   └── backend/
│       ├── test_backend.py       ← full endpoint test (fake + real) — 53 checks
│       ├── test_approval.py      ← approval flow test (approve + reject) — 6 checks
│       ├── test_comprehensive.py ← comprehensive approval + session endpoint test
│       └── test_sse_deep.py      ← SSE pipeline deep-dive test (writes test_trace_*.txt)
│
├── backend/
│   ├── backend.md                ← READ THIS: FastAPI back-end deep-dive
│   ├── README.md                 ← owner-facing API reference + examples + debugging
│   ├── main.py                   ← FastAPI app entry point (lifespan, CORS, StaticFiles mount)
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py        ← get_agent_config() + load_dotenv()
│   │   ├── session_store.py ← in-memory session registry
│   │   ├── sse.py           ← AgentEvent → SSE frame serializer
│   │   ├── approvals.py     ← non-blocking approval bridge (asyncio.Event)
│   │   ├── agent_factory.py ← create_real_agent() / close_real_agent()
│   │   ├── fake_agent.py    ← FakeAgent (SSE testing without API key)
│   │   ├── saved_sessions.py ← manually saved sessions store (`backend/.ai-agent/saved_sessions.json`)
│   │   └── routes/
│   │       ├── __init__.py
│   │       ├── chat.py      ← /api/chat/stream (SSE)
│   │       ├── approve.py   ← /api/approve
│   │       ├── sessions.py  ← /api/sessions/* + 8 persistence/session endpoints
│   │       └── meta.py      ← /api/tools, GET/PATCH /api/config
│   ├── requirements.txt
│   └── (agent/ client/ config/ context/ tools/ safety/ hooks/ prompts/ utils/)
│        ← AGENT CORE, COPIED here (byte-identical to parent except the two
│          approval files: agent/events.py + agent/agent.py)
│
└── frontend/
    ├── frontend.md          ← READ THIS: xterm.js front-end deep-dive
    ├── package.json         ← `"type": "module"` (enables Node ESM tests; zero build/npm deps)
    ├── index.html           ← V2 workspace shell (header, sidebar, terminal, footer, settings modal)
    ├── style.css            ← Claude Code / Qwen Code / Hermes-inspired dark theme
    ├── app.js               ← V2 coordinator (`EventRenderer`, SSE stream, footer/hints/approvals, panels)
    └── js/
        ├── api.js           ← REST + SSE client for all backend endpoints (POST /api/sessions fixed)
        ├── ansi.js          ← Theme-aware ANSI palette, MY-PY HARNESS welcome banner, StreamingMarkdownRenderer, renderToolStartBox, renderToolResultBox, highlightCodeLine
        ├── themes.js        ← 6 themes ported from parent UI/themes.py (tokyo-night default)
        ├── terminal.js      ← InputLineEditor + TerminalController (shortcuts, retro loading bar, approval state machine)
        ├── commands.js      ← 16 terminal slash commands (/help, /theme .. /config) + autocomplete + Tab completion
        └── panels.js        ← V2 sidebar (Sessions/Checkpoints, Tools & MCP, Tool Outputs) + Settings modal (incl. theme)
```

> The agent core is **copied into `backend/`** (not imported from the parent),
> so the web stack is self-contained. The only differences from the parent are
> the two approval files (see §5). The `frontend/gradio/` folder is the previous
> iteration, preserved for reference but no longer served.

---

## 5. The Change to the Agent Core

Everything in this project is additive *except* the approval flow, which is
**synchronous/blocking** in the terminal (the TUI calls `handle_confirmation()`
and blocks for a `y/n`).

For the web stack the approval must be **non-blocking** so the SSE stream can
keep flowing while the user thinks. The change is small and contained, and is
**already made** in the *copied* core that lives inside `backend/`:

- **Where:** `backend/agent/agent.py` (`_agentic_loop`) + `backend/agent/events.py`.
- **What:**
  - `events.py` — added `APPROVAL_REQUEST` to `AgentEventType` + a classmethod.
  - `agent.py` — `__init__` accepts an `approval_bridge` param; `_agentic_loop`
    does a pre-approval check before `tool_registry.invoke()`. On
    `NEEDS_CONFIRMATION` it calls `bridge.register(id)`, yields
    `APPROVAL_REQUEST`, `await bridge.wait(id)` (pauses), then installs a
    one-shot `confirmation_callback` so `invoke()`'s internal re-check
    auto-resolves with the user's decision.
- **Scope:** only those two files. No changes to the LLM client, context
  manager, tool registry, or loop logic.

> The agent core is **copied into `backend/`**, so the parent project is never
> touched. The two-file diff is the *entire* modification. See
> [`backend/README.md`](backend/README.md) §6 for the full approval sequence and
> §13 for a file-by-file comparison against the parent.

---

## 6. Data Flow, End to End

```
User types "read main.py and summarize it" and presses Enter
        │
        ▼
[xterm.js] onData() captures keystrokes; Enter triggers sendMessage()
        │  fetch("GET /api/chat/stream?session_id=…&message=…")
        ▼
[FastAPI] opens SSE StreamingResponse
        │  pulls a live Agent from session_store[session_id]
        ▼
[Agent]  run(message) → _agentic_loop()
        │  yields AgentEvent(s)
        ▼
[FastAPI] serializes each event → SSE frame → sends
        │
        ▼
[xterm.js] app.js parses each frame, writes to terminal
        │  TEXT_DELTA → term.write(content)
        │  TOOL_CALL_START → render "▸ name ► RUNNING"
        │  TOOL_CALL_COMPLETE → render "■ name ■ done"
        │
        │   (if event == APPROVAL_REQUEST:)
        │   [xterm.js] renders approval panel + "Approve? [y/n] >"
        │   [user] types "y" + Enter
        │   [xterm.js] POST /api/approve {approval_id, approved: true}
        │   [FastAPI] sets asyncio.Event
        │   [Agent] resumes, continues yielding events
        ▼
[Agent]  no more tool calls → final TEXT_COMPLETE
        ▼
[xterm.js] renders "╰─ END ─╯", re-enables [user]> prompt
```

---

## 7. Dependencies (at a Glance)

> **Single `pyproject.toml`.** The whole project (terminal UI + FastAPI back-end
> + xterm.js front-end) is managed by **one** `uv` project rooted at the parent
> directory. Every dependency — including `fastapi`, `uvicorn`, `httpx` — is
> declared in the parent `pyproject.toml` and locked in
> `uv.lock`. A fresh machine runs `uv sync` and gets everything. The
> `backend/requirements.txt` file is kept only as a human-readable reference;
> it is **not** the source of truth.

### How to run the whole stack

```bash
# From the parent directory (where pyproject.toml lives):
uv sync                      # install all deps (first time / after dep changes)
python Agentic-coding/run.py # start the single process → http://127.0.0.1:8000
```

`run.py` starts the FastAPI back-end (which serves both the API and the static
xterm.js front-end) on port 8000. Port is overridable via `AGENT_PORT`.

### Back-end
- `fastapi` — ASGI framework
- `uvicorn` — ASGI server
- `pydantic` — request/response models
- the **existing agent** (`agent/`, `client/`, `context/`, `tools/`, …) and its
  dependencies (`openai`, `tiktoken`, `fastmcp`, `ddgs`, …) — reused, not
  reinstalled separately

### Front-end
- **No build step, no npm, no bundler.** Plain HTML + CSS + JS.
- `xterm.js` + `FitAddon` — loaded from CDN (jsDelivr) in `index.html`.
  For offline/air-gapped use, vendor the files locally into `frontend/vendor/`.
- `app.js` — plain ES2020, uses browser-native `fetch()` + `ReadableStream`.

---

## 8. Key Design Decisions (and Why)

1. **One process, one port (FastAPI serves everything).** The back-end mounts
   the static front-end at `/`. No CORS, no second server, no "is the other
   server up?" — just `http://127.0.0.1:8000`.
2. **xterm.js, not a widget-based UI.** A real terminal in the browser. The
   input is a genuine terminal line inside the scrollback — no visible seam
   between "chat area" and "input box". Feels like Claude Code / Qwen Code.
3. **SSE for the event stream, REST for approvals.** Matches the
   one-directional nature of the agent; avoids WebSocket lifecycle pain.
4. **Reuse the agent core; don't fork it.** The agent is the valuable, hard-won
   part. We wrap it.
5. **Non-blocking approvals via `asyncio.Event`.** The minimal, contained change
   that makes the agent web-friendly.
6. **Approvals happen inside the terminal** — the user types `y`/`n` directly,
   exactly like the CLI. No buttons, no modals, no separate UI chrome.
7. **In-memory session store first.** Simple, correct, and enough for a
   single-user local tool. Swappable for Redis/DB later without changing the
   API contract.

---

## 9. What an AI Agent Should Do Next (Checklist)

If you are a new agent picking this up:

1. **Read** `backend/backend.md` + `backend/README.md` — the FastAPI service is
   **fully built and tested**. Understand the SSE contract, session store, and
   the approval bridge (Strategy B).
2. **Read** `frontend/frontend.md` — the xterm.js front-end is **built (V1)**.
   Understand the state machine, event rendering, and SSE client.
3. **Read** the parent project's `docs/ARCHITECTURE.md` — understand the
   agent core being wrapped (event types, the `Agent` class, the tool system,
   the approval manager).
4. **Do not** modify the parent project's files unless requested. Web UI changes stay inside
   `Agentic-coding/`.
5. **V2 & Parent TUI Parity (completed):** session/checkpoint sidebar, tools/MCP inspector, full outputs tab, settings modal, 6 parent themes (`/theme` + `MY-PY HARNESS` welcome banner), Rich-style tool boxes, and token-usage footer. See `frontend/frontend.md` §8 for details.

---

## 10. Status

- [x] Folder structure created (`backend/`, `frontend/`)
- [x] `architecture.md` (this file)
- [x] `backend/backend.md`
- [x] `frontend/frontend.md`
- [x] `backend/` implementation (FastAPI app) — **all endpoints working, tested**
- [x] Agent-core approval integration (Strategy B: `approval_bridge` param + pre-check in `_agentic_loop`)
- [x] `frontend/` V1 — **xterm.js terminal: chat + streaming + tool panels + inline approvals + loading bar**
- [x] **Phase 1 (V2 scaffold & cleanup):** removed `frontend/gradio/`, built `frontend/js/api.js` (fixing `POST /api/sessions`) and `frontend/js/ansi.js` (streaming markdown, unified diff, usage parser), upgraded `frontend/index.html` + `frontend/style.css` to V2 shell (`tests/test_frontend_phase1.mjs` 10/10 passing)
- [x] **Phase 2 (V2 terminal & CLI parity):** `frontend/js/terminal.js`, `frontend/js/commands.js`, and V2 `frontend/app.js` wired (`tests/test_frontend_phase2.mjs` 8/8 passing)
- [x] **Phase 3 (V2 panels, parent TUI themes/banner & E2E):** `frontend/js/panels.js`, `frontend/js/themes.js` (6 distinct background/accent themes applied uniformly across CSS + xterm, `/theme` & `/themes` fg+bg color swatches, `MY-PY HARNESS` banner, immediate Frame-0 / `onBeforePrint` retro loading bar), duplicate-prompt fix, two-phase Rich-style tool boxes (`● running` start + `✓ done`/`✗ failed` complete + `read_file` ANSI syntax highlighting across all tools, xterm-matched `visibleWidth` for `✓`/`✗`/`⚠` + tab expansion), editable Settings modal (`temperature`, `context_window`, `max_turns`, `cwd`, `persist` → `backend/.ai-agent/config.toml`), dedicated manually saved sessions (`backend/app/saved_sessions.py` + `GET /api/sessions/{id}/messages` + full conversation replay on Resume/Switch), per-session terminal/output clearing on switch, `@xterm/addon-canvas` continuous box borders + `tests/test_ui.py` / `tests/test_web.py` (21/21) / `tests/test_frontend_phase1..3.mjs` (19/19) / `tests/backend/test_backend.py backend` (53/53) / `tests/test_live_e2e.py` (40/40) / `tests/test_shell_e2e.py` (11/11) passing
- [x] **Backend CWD fix:** `backend/agent/agent.py` now passes `cwd=self.config.cwd` instead of `cwd=Path.cwd()` in `_agentic_loop()` (so Settings/`config.toml` `cwd` updates apply to tools; candidate to sync to parent core)
- [x] **Parent TUI sync (`../UI/` & `../tests/test_parent_themes.py`):** Synced the 6 web themes into parent `UI/themes.py`, added `"minimal-black"` as parent default (pure `#000000` canvas/surface, sky-blue `#38bdf8` banner & `● Assistant`), updated `show_themes()` 8 fg+bg swatches + `/themes` alias + `panel_bg`/`Syntax` surface backgrounds + `_LoadingBar` theme colors, restored `read_file` block preview truncation (`suffix=f"\n... [truncated {total_lines} total lines]"`), and verified 8/8 tests passing in `../tests/test_parent_themes.py`
