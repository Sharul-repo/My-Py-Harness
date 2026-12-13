# MY-PY Harness

```text
        ███╗   ███╗ ██╗   ██╗        ██████╗  ██╗   ██╗
        ████╗ ████║ ╚██╗ ██╔╝        ██╔══██╗ ╚██╗ ██╔╝
        ██╔████╔██║  ╚████╔╝  █████╗ ██████╔╝  ╚████╔╝
        ██║╚██╔╝██║   ╚██╔╝   ╚════╝ ██╔═══╝    ╚██╔╝
        ██║ ╚═╝ ██║    ██║           ██║         ██║
        ╚═╝     ╚═╝    ╚═╝           ╚═╝         ╚═╝

██╗  ██╗  █████╗  ██████╗  ███╗   ██╗ ███████╗ ███████╗ ███████╗
██║  ██║ ██╔══██╗ ██╔══██╗ ████╗  ██║ ██╔════╝ ██╔════╝ ██╔════╝
███████║ ███████║ ██████╔╝ ██╔██╗ ██║ █████╗   ███████╗ ███████╗
██╔══██║ ██╔══██║ ██╔══██╗ ██║╚██╗██║ ██╔══╝   ╚════██║ ╚════██║
██║  ██║ ██║  ██║ ██║  ██║ ██║ ╚████║ ███████╗ ███████║ ███████║
╚═╝  ╚═╝ ╚═╝  ╚═╝ ╚═╝  ╚═╝ ╚═╝  ╚═══╝ ╚══════╝ ╚══════╝ ╚══════╝
```

**A Python-native agentic coding harness built around a streaming async-generator ReAct runtime — with an interactive Rich Terminal CLI and a single-process FastAPI + `xterm.js` Web Workspace.**

[Interface Preview](#interface-preview) · [Architecture](#architecture) · [Capabilities](#capabilities) · [Installation & Setup](#installation--setup) · [Quick Start](#quick-start) · [How to Use MY-PY Harness](#how-to-use-my-py-harness) · [Future Scope](#future-scope)

---

## Interface Preview

| Terminal CLI (`minimal-black`) | Web Workspace (`obsidian-emerald`) |
|---|---|
| ![MY-PY Harness Terminal CLI](terminalui.png) | ![MY-PY Harness Web Workspace](webui.png) |

---

## Architecture

Every turn streams upward from `Agent._agentic_loop()` as typed `AgentEvent` records (`AGENT_START`, `TEXT_DELTA`, `TOOL_CALL_START`, `APPROVAL_REQUEST`, `TOOL_CALL_COMPLETE`, `TEXT_COMPLETE`, `AGENT_ERROR`). Both frontends consume the exact same runtime semantics:

```text
  Terminal CLI (main.py + UI/tui.py)       Web Workspace (Agentic-coding/)
  ─ Rich rounded panels & Syntax           ─ FastAPI SSE server + xterm.js Canvas UI
  ─ Blocking y/n terminal approvals        ─ Non-blocking ApprovalBridge + /api/approve
                   │                                       │
                   └───────────────────┬───────────────────┘
                                       ▼
                        Agent (agent/agent.py) · ReAct Loop
                                       │
         ┌─────────────────────────────┼─────────────────────────────┐
         ▼                             ▼                             ▼
  Session Subsystems            Context & Safety               Tool Ecosystem
  • LLMClient (OpenAI async)    • ContextManager (tiktoken)    • 14 Built-in Tools (13 in Web)
  • ToolRegistry                • ChatCompactor (~80% cap)     • Sub-agents (Investigator/Reviewer)
  • MCPManager (fastmcp)        • LoopDetector (20-step ring)  • Custom .ai-agent/tools/*.py
  • PersistenceManager          • ApprovalManager + Hooks      • MCP stdio & HTTP/SSE servers
```

---

## Capabilities

- **Streaming ReAct Engine (`agent/` & `client/`):** Async OpenAI-compatible streaming (`OpenRouter`, `vLLM`, `LM Studio`, `Ollama`, or `MLX` endpoints) with exponential backoff retries, chunked tool-call argument assembly, and cached/reasoning token accounting.
- **Built-in Tooling & WASM Sandbox (`tools/builtin/`):**
  - *Code & Filesystem:* `read_file` (line-numbered, binary guard, display truncation), `write_file`, `edit_file` (unified diff preview + near-match hints), `list_dir`, `grep`, `glob`.
  - *Execution:* `shell` (platform-aware safety classification & dangerous-command blocks), `shell_kill` (CLI core), `Sandbox_execute_code` (Pyodide WASM execution via `langchain-sandbox`).
  - *Web, Tasks & Memory:* `web_search` (`ddgs`), `web_fetch` (`httpx`), `todos`, `memory` (`user_memory.json`), `datetime`.
- **Sub-agents & Dynamic Tool Discovery (`tools/subagents.py`, `tools/discovery.py`):** Pre-configured `subagent_codebase_investigator` and `subagent_code_reviewer` running isolated child `Agent` loops with restricted tools and turn/timeout limits, plus auto-discovery of custom `Tool` subclasses in `.ai-agent/tools/*.py`.
- **MCP Support (`tools/mcp/`):** Concurrent connections to `stdio` and `SSE/HTTP` Model Context Protocol servers via `fastmcp`, auto-registered into `ToolRegistry` as `{server}__{tool}`.
- **Token-Aware Context Management (`context/`):** Exact `tiktoken` counting, automatic stale tool-output pruning (protecting the most recent 40,000 tokens), LLM-driven context summarization (`ChatCompactor` above 80% of `context_window`), and `LoopDetector` repetition breaking.
- **Safety, Approvals & Hooks (`safety/`, `hooks/`):** Six approval policies (`on-request`, `on-failure`, `auto`, `auto-edut`, `never`, `yolo`), hard protection blocking `.env` access, and process-group-isolated hooks (`before_agent`, `after_agent`, `before_tool`, `after_tool`, `on_error`).
- **Dual Interface & Live Themes:**
  - *Terminal CLI (`main.py`, `UI/`):* Pure-black `minimal-black` default theme with sky-blue (`#38bdf8`) banner and assistant indicator plus 6 additional themes (`tokyo-night`, `catppuccin-mocha`, `nord-frost`, `gruvbox-amber`, `obsidian-emerald`, `retro-phosphor`), TTY OSC 11/10 background sync, and `/theme` palette swatches.
  - *Web Workspace (`Agentic-coding/`):* Single-port FastAPI + `xterm.js` Canvas terminal featuring two-phase running/completed tool boxes, syntax-highlighted `read_file` previews, inline + toolbar approvals, Active & manually Saved Sessions (`saved_sessions.json` with full conversation replay), Checkpoints, Tools/MCP inspector, and a Settings modal that updates `config.toml`.

---

## Installation & Setup

### Prerequisites
- **Python `>= 3.12`**
- **`uv`** (recommended) or `pip`

```bash
git clone <your-repository-url>
cd fastapiv1
uv sync
```

### 1. API Key & Base URL (`.env`)

Copy `.env.example` to `.env` in your target runtime folder (`./.env` for the Terminal CLI, `./Agentic-coding/backend/.env` for the Web Workspace). Any OpenAI-compatible provider works:

- **Terminal CLI (`main.py` -> `./.env`):** uses `API_KEY` and `BASE_URL` (matches `./.env.example`).
- **Web Workspace (`Agentic-coding/run.py` -> `./Agentic-coding/backend/.env`):** uses `OPENROUTER_API_KEY` and `BASE_URL` (matches `./Agentic-coding/backend/.env.example`).

```env
# Terminal CLI (.env): API_KEY=...
# Web Backend (Agentic-coding/backend/.env): OPENROUTER_API_KEY=...
API_KEY=your_api_key_here

# OpenRouter or local inference server URL
BASE_URL=https://openrouter.ai/api/v1
# Example for local server (LM Studio / Ollama / MLX / vLLM):
# BASE_URL=http://127.0.0.1:1234/v1
```

### 2. Model, Policies & MCP Servers (`config.toml`)

Config merges in order: `{user_data_dir}/ai-agent/config.toml` -> `{cwd}/.ai-agent/config.toml` -> `{cwd}/AGENT.MD` -> `.env` variables.

Edit `.ai-agent/config.toml` (or `Agentic-coding/backend/.ai-agent/config.toml` for the Web UI) to configure the model and optional MCP servers (see `.ai-agent/mcplist.txt`):

```toml
approval = "on-request"
max_turns = 100
hooks_enabled = false

[model]
name = "openai/gpt-4o"
temperature = 0.6
context_window = 204800

# MCP server over stdio (npx / uvx)
[mcp_servers.duckduckgo-search]
enabled = true
command = "uvx"
args = ["duckduckgo-mcp-server"]

# MCP server over HTTP/SSE
[mcp_servers.spacemolt]
enabled = false
url = "https://game.spacemolt.com/mcp"
```

---

## Quick Start

### Terminal CLI

```bash
# Start interactive REPL in the current directory
uv run python main.py

# Target another repository directory
uv run python main.py --cwd /path/to/your/project

# Run a single prompt non-interactively
uv run python main.py "Inspect main.py and summarize the CLI startup flow"
```

### Web Workspace (`xterm.js` + FastAPI)

```bash
# Serves both REST/SSE endpoints and the xterm.js UI on one port
uv run python Agentic-coding/run.py
```

Open `http://127.0.0.1:8000` in your browser (set `AGENT_PORT=8080` to change the port).

---

## How to Use MY-PY Harness

### Slash Commands

| Command | Environment | Action |
|---|---|---|
| `/help` | CLI + Web | Show available commands and keyboard shortcuts |
| `/theme [key\|num]` (`/themes`) | CLI + Web | Display color swatches or switch theme live |
| `/model [name]` | CLI + Web | Show or switch the active LLM model |
| `/approval [mode]` | CLI + Web | Change policy (`on-request`, `on-failure`, `auto`, `never`, `yolo`) |
| `/reasoning [low\|medium\|high]` | CLI + Web | Adjust `reasoning_effort` per session |
| `/config` | CLI + Web | Print current model, temperature, context window, CWD, and theme |
| `/stats` | CLI + Web | Show turn count, messages, active tools, MCP count, and token usage |
| `/tools [filter]` | CLI + Web | List built-in, sub-agent, custom, and MCP tools |
| `/mcp` | CLI + Web | Show connected MCP servers and registered tool counts |
| `/save` | CLI + Web | Manually save the current conversation snapshot |
| `/sessions` | CLI + Web | List saved sessions on disk |
| `/resume <session_id>` | CLI + Web | Resume a saved session (Web replays full conversation history) |
| `/checkpoint` | CLI + Web | Save a point-in-time checkpoint |
| `/restore <checkpoint_id>` | CLI + Web | Restore conversation state to a checkpoint |
| `/clear` | CLI + Web | Clear context history and loop detector |
| `/new [fake]` | Web | Start a new real session (or `fake` SSE test session) |
| `/loading <on\|off>` | CLI | Toggle the terminal progress indicator |
| `/exit` / `/quit` | CLI | Exit the interactive CLI |

### Web UI Workflow
- **Sidebar:** Switch or delete **Active Sessions**, load/remove manually saved conversations in **Saved Sessions**, restore **Checkpoints**, filter **Tools & MCP**, and inspect untruncated tool outputs/diffs in **Outputs**.
- **Settings Modal:** Edit `Model Name`, `Approval Policy`, `Reasoning Effort`, `Theme`, `Temperature`, `Context Window`, `Max Turns`, and `CWD` and persist changes directly to `Agentic-coding/backend/.ai-agent/config.toml`.
- **Shortcuts:** `Up`/`Down` history, `Tab` command completion, `Ctrl+L` clear, `Ctrl+C` abort stream, `Ctrl+B` toggle sidebar.

---

## Future Scope

- **CodeMode (Currently in Development):** Moves multi-step agent operations from repetitive turn-by-turn JSON tool calls into programmatic code-mode orchestration, composing searches, file reads, transformations, and checks inside a unified execution flow. In internal beta testing, **CodeMode cuts token consumption by 60–70%+** on multi-step codebase tasks while reducing round-trip latency.

---

## Further Reading & Tests

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Core agent loop, tools, context compaction, approvals, hooks, and UI architecture
- [Agentic-coding/architecture.md](Agentic-coding/architecture.md) — Full-stack FastAPI + `xterm.js` web architecture
- [Agentic-coding/backend/backend.md](Agentic-coding/backend/backend.md) & [Agentic-coding/backend/README.md](Agentic-coding/backend/README.md) — API routes, SSE format, and backend guide
- [Agentic-coding/frontend/frontend.md](Agentic-coding/frontend/frontend.md) — Modular frontend architecture and rendering pipeline
- [LICENSE](LICENSE) — MIT License

```bash
# Parent TUI & theme suite
.venv/Scripts/python.exe tests/test_parent_themes.py

# Web frontend ESM unit tests & backend/E2E suites
cd Agentic-coding
node --test tests/test_frontend_phase1.mjs tests/test_frontend_phase2.mjs tests/test_frontend_phase3.mjs
..\.venv\Scripts\python.exe tests/test_ui.py
..\.venv\Scripts\python.exe tests/test_web.py
..\.venv\Scripts\python.exe tests/backend/test_backend.py backend
```
