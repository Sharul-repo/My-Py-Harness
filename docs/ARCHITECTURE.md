# Coding AI Agent — Codebase Understanding

## 1. Project Overview

**Name:** `codingaiagent` (v0.1.0)  
**Description:** A terminal-based AI coding agent that autonomously reads, writes, and executes code in a user's workspace. It integrates with LLMs via the OpenAI API (through OpenRouter), supports a rich tool ecosystem (file operations, shell, web search, MCP servers), and features a full agentic loop with context management, safety approvals, and sub-agent spawning.

**Python:** ≥3.12  
**Key Dependencies:** `openai`, `click`, `rich`, `pydantic`, `tiktoken`, `fastmcp`, `ddgs`, `httpx`, `langchain-sandbox`, `platformdirs`, `dotenv`

---

## 2. Architecture at a Glance

```
┌─────────────────────────────────────────────────────────────────────────┐
│                              main.py (CLI)                              │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                         CLI Class                                 │  │
│  │  • run_single(prompt)  — one-shot mode                           │  │
│  │  • run_interactive()   — REPL loop                               │  │
│  │  • _process_message()  — event dispatch to TUI                   │  │
│  │  • _handle_command()   — slash commands                          │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                         Agent (agent/agent.py)                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │  run(message) → AsyncGenerator[AgentEvent]                        │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  _agentic_loop() — the core ReAct-style loop                │  │  │
│  │  │  1. Check compression → compress if needed                  │  │  │
│  │  │  2. Call LLM (streaming) with tool schemas                  │  │  │
│  │  │  3. Process stream events → text deltas / tool calls        │  │  │
│  │  │  4. Execute tools (with approval)                           │  │  │
│  │  │  5. Loop detection → inject breaker prompt                  │  │  │
│  │  │  6. Repeat until no tool calls or max_turns reached         │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                         │
│  Composed via Session:                                                  │
│  • LLMClient         — API communication (streaming)                    │
│  • ToolRegistry      — tool registration & invocation                   │
│  • ContextManager    — message history, token tracking, pruning         │
│  • MCPManager        — MCP server connections                           │
│  • ChatCompactor     — context compression via LLM                      │
│  • ApprovalManager   — safety/approval decisions                        │
│  • HookSystem        — lifecycle hooks (before/after agent/tool)        │
│  • LoopDetector      — detects repetitive agent behavior                │
└─────────────────────────────────────────────────────────────────────────┘
                              │
              ┌───────────────┼───────────────┐
              ▼               ▼               ▼
     ┌──────────────┐ ┌──────────────┐ ┌──────────────┐
     │   Tools      │ │    MCP       │ │    UI (TUI)  │
     │  (13 builtin │ │  (fastmcp)   │ │  (rich)      │
     │  + subagents │ │  servers     │ │              │
     └──────────────┘ └──────────────┘ └──────────────┘
```

---

## 3. Entry Point & CLI (`main.py`)

### `CLI` Class

The CLI is the top-level orchestrator. It:
1. Loads configuration via `load_config(cwd)`
2. Validates the config
3. Runs in either **single-shot mode** (prompt as CLI argument) or **interactive mode** (REPL)

### CLI Modes

| Mode | Trigger | Behavior |
|------|---------|----------|
| **Single-shot** | `python main.py "your prompt"` | Creates Agent, processes one message, exits |
| **Interactive** | `python main.py` | REPL loop with slash commands |

### Slash Commands

| Command | Description |
|---------|-------------|
| `/help` | Show available commands |
| `/clear` | Clear conversation context |
| `/config` | Show current configuration |
| `/model <name>` | Switch LLM model at runtime |
| `/approval <policy>` | Change approval policy |
| `/stats` | Show session statistics |
| `/tools` | List available tools |
| `/mcp` | List MCP servers and status |
| `/save` | Save current session to disk |
| `/sessions` | List saved sessions |
| `/resume <id>` | Resume a saved session |
| `/checkpoint` | Create a checkpoint |
| `/restore <id>` | Restore from a checkpoint |
| `/exit` / `/quit` | Exit the REPL |

### Event Dispatch (`_process_message`)

The CLI subscribes to `AgentEvent` stream and routes each event to the TUI:
- `TEXT_DELTA` → `tui.stream_assistant_delta()`
- `TEXT_COMPLETE` → `tui.end_assistant()`
- `TOOL_CALL_START` → `tui.tool_call_start()`
- `TOOL_CALL_COMPLETE` → `tui.tool_call_complete()`
- `AGENT_ERROR` → console error print

---

## 4. Core Agent System (`agent/`)

### 4.1 `Agent` Class (`agent.py`)

**Role:** The main orchestrator. Wraps a `Session` and exposes an async `run()` method that yields `AgentEvent`s.

**Lifecycle:**
```python
async with Agent(config) as agent:
    async for event in agent.run("user message"):
        # process event
```

**`run(message)` Flow:**
1. Trigger `before_agent` hook
2. Yield `AGENT_START`
3. Add user message to `ContextManager`
4. Delegate to `_agentic_loop()`
5. Capture final response from `TEXT_COMPLETE` events
6. Trigger `after_agent` hook

**`_agentic_loop()` — The Core ReAct Loop:**

```
for turn in range(max_turns):
    1. increment_turn()
    2. IF needs_compression() → compress context
    3. Get tool schemas from registry
    4. Call LLM with (messages + tools) → stream events
    5. Accumulate text + tool calls from stream
    6. Add assistant message to context
    7. IF no tool calls → prune old outputs, RETURN (done)
    8. FOR each tool call:
       a. Yield TOOL_CALL_START
       b. Record in loop_detector
       c. Invoke tool (with approval)
       d. Yield TOOL_CALL_COMPLETE
       e. Add tool result to context
    9. IF loop_detector detects loop → inject breaker prompt, CONTINUE
```

### 4.2 Event System (`events.py`)

**`AgentEventType` Enum:**

| Event | Purpose |
|-------|---------|
| `AGENT_START` | Agent begins processing a message |
| `AGENT_END` | Agent finishes (currently unused) |
| `AGENT_ERROR` | An error occurred |
| `TOOL_CALL_START` | A tool invocation is about to begin |
| `TOOL_CALL_COMPLETE` | A tool invocation finished |
| `TEXT_DELTA` | A chunk of streaming text |
| `TEXT_COMPLETE` | Full text response is complete |
| `AGENT_USAGE` | Token usage report (unused) |

**`AgentEvent` Dataclass:**
```python
@dataclass
class AgentEvent:
    type: AgentEventType
    data: dict[str, Any]
```

Events flow **upward** via `yield` from async generators. No pub/sub pattern — the CLI is the sole consumer.

### 4.3 `Session` Class (`session.py`)

**Role:** Composes all the agent's subsystems. Acts as the "brain" that the `Agent` class delegates to.

**Components:**

| Component | Type | Purpose |
|-----------|------|---------|
| `client` | `LLMClient` | LLM API communication |
| `tool_registry` | `ToolRegistry` | Tool registration & invocation |
| `context_manager` | `ContextManager` | Message history, token tracking |
| `mcp_manager` | `MCPManager` | MCP server/tool integration |
| `chat_compactor` | `ChatCompactor` | Context compression |
| `approval_manager` | `ApprovalManager` | Tool approval/confirmation |
| `hook_system` | `HookSystem` | Lifecycle hooks |
| `loop_detector` | `LoopDetector` | Repetition detection |
| `session_id` | `str (uuid4)` | Unique identifier |
| `turn_count` | `int` | Current turn number |

**`initialize()`** connects MCP servers, registers MCP tools, and creates the `ContextManager`.

**`_load_memory()`** reads `user_memory.json` and formats entries as a bullet-list for the system prompt.

### 4.4 Persistence (`persistence.py`)

**`SessionSnapshot`** — serializable representation of a session:
```python
@dataclass
class SessionSnapshot:
    session_id: str
    created_at: datetime
    updated_at: datetime
    turn_count: int
    messages: list[dict[str, Any]]
    total_usage: TokenUsage
```

**`PersistenceManager`** — file-based storage:
```
<data_dir>/
├── sessions/
│   └── {session_id}.json
├── checkpoints/
│   └── {session_id}_{YYYYMMDD_HHMMSS}.json
└── user_memory.json
```

**Methods:** `save_session`, `load_session`, `list_sessions`, `save_checkpoint`, `load_checkpoint`

> **Note:** Persistence is NOT automatic — it's triggered via `/save`, `/checkpoint` slash commands.

---

## 5. LLM Client (`client/`)

### 5.1 `LLMClient` (`llm_client.py`)

**Role:** Wraps the OpenAI Async API client. Handles streaming, retries, and error handling.

**Key Method:**
```python
async def chat_completion(
    self,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    reasoning: str = 'low',
    stream: bool = True
) -> AsyncGenerator[StreamEvent, None]:
```

**Features:**
- **Lazy client initialization** — `AsyncOpenAI` created on first use
- **Retry with exponential backoff** — up to 3 retries for `RateLimitError`/`APIConnectionError`
- **Streaming** — iterates async chunks, yields `StreamEvent`s
- **Tool call accumulation** — fragments tool calls by index across chunks, yields `TOOL_CALL_COMPLETE` at end
- **Usage tracking** — captures `TokenUsage` from stream (including `cached_tokens`, `reasoning_tokens`)
- **`stream_options: {"include_usage": True}`** — ensures usage is in the final chunk

**Configuration:**
- `base_url` from `BASE_URL` env var (defaults to OpenRouter)
- `api_key` from `API_KEY` env var

### 5.2 Response Models (`response.py`)

| Class | Purpose |
|-------|---------|
| `StreamEventType` | Enum: `TEXT_DELTA`, `MESSAGE_COMPLETE`, `ERROR`, `TOOL_CALL_START`, `TOOL_CALL_DELTA`, `TOOL_CALL_COMPLETE` |
| `StreamEvent` | Union container for all stream event types |
| `TokenUsage` | `prompt_tokens`, `completion_tokens`, `total_tokens`, `cached_tokens`, `reasoning_tokens`; supports `__add__` |
| `ToolCall` | `call_id`, `name`, `arguments` (JSON string) |
| `ToolCallDelta` | `call_id`, `name`, `arguments_delta` (partial) |
| `ToolResultMessage` | `tool_call_id`, `content`, `is_error`; has `to_openai_message()` |

---

## 6. Context Management (`context/`)

### 6.1 `ContextManager` (`manager.py`)

**Role:** Stores conversation history, tracks token usage, and manages context size.

**Data Structure:**
```python
@dataclass
class MessageItem:
    role: str
    content: str
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    token_count: int | None = None
    pruned_at: datetime | None = None
```

**Key Methods:**

| Method | Purpose |
|--------|---------|
| `add_user_messages(content)` | Append user message |
| `add_assistant_messages(content, tool_calls)` | Append assistant message |
| `add_tool_result(tool_call_id, content)` | Append tool result |
| `get_messages() → list[dict]` | Full message list (system + all) |
| `needs_compression() → bool` | True if `total_tokens > context_window * 0.8` |
| `set_latest_usage(usage)` | Update latest token usage |
| `add_usage(usage)` | Accumulate into total |
| `replace_with_summary(summary)` | Wipe all messages, insert summary + "continue" |
| `prune_tool_outputs() → int` | Prune old tool results (see below) |
| `clear()` | Clear all messages |

**Pruning Logic (`prune_tool_outputs`):**
- Protects the most recent 40,000 tokens of tool output
- Only prunes if 20,000+ tokens can be saved
- Replaces pruned content with `"[Old tool result content cleared]"`
- Marks pruned messages with `pruned_at` timestamp

**Token Counting:** Uses `tiktoken` with model-specific encodings.

### 6.2 `ChatCompactor` (`compaction.py`)

**Role:** Compresses the full conversation into a summary via a separate LLM call.

**Flow:**
1. Format messages into readable text (truncated: tool=2000, assistant=3000, user=1500 chars)
2. Send to LLM with a structured compression prompt
3. Return summary text + token usage
4. Caller uses `ContextManager.replace_with_summary()` to rebuild context

**Compression Prompt Sections:**
- ORIGINAL GOAL
- COMPLETED ACTIONS
- CURRENT STATE
- IN-PROGRESS WORK
- REMAINING TASKS
- NEXT STEP
- KEY CONTEXT

### 6.3 `LoopDetector` (`loop_detector.py`)

**Role:** Prevents the agent from getting stuck in repetitive loops.

**Detection Methods:**
1. **Exact repeat:** Same action signature 3 times consecutively
2. **Cycle detection:** Repeating pattern of length 2 or 3 (compares last `2*N` entries)

**Action Signatures:**
- Tool calls: `"{tool_name}|{key1}={val1}|{key2}={val2}|..."` (sorted keys)
- Text: `"{text_content}"`

**History:** `deque(maxlen=20)`

**Response:** Returns a description string → agent injects a "loop breaker prompt" as a user message.

---

## 7. Tool System (`tools/`)

### 7.1 Base Tool (`base.py`)

**`ToolKind` Enum:** `READ`, `WRITE`, `SHELL`, `NETWORK`, `MEMORY`, `MCP`

**`Tool` ABC Interface:**
```python
class Tool(abc.ABC):
    name: str
    description: str
    kind: ToolKind
    
    @property
    def schema(self) -> dict | type[BaseModel]: ...
    
    @abc.abstractmethod
    async def execute(self, invocation: ToolInvocation) -> ToolResult: ...
    
    def validate_params(self, params) -> list[str]: ...
    def is_mutating(self, params) -> bool: ...
    async def get_confirmation(self, invocation) -> ToolConfirmation | None: ...
    def to_openai_schema(self) -> dict: ...
```

**Key Data Structures:**

| Class | Purpose |
|-------|---------|
| `ToolResult` | `success`, `output`, `error`, `metadata`, `truncated`, `diff`, `exit_code` |
| `ToolInvocation` | `params: dict`, `cwd: Path` |
| `ToolConfirmation` | `tool_name`, `params`, `description`, `diff`, `affected_paths`, `command`, `is_dangerous` |
| `FileDiff` | `path`, `old_content`, `new_content`, `is_new_file`, `is_deletion`; has `to_diff()` |

**`to_openai_schema()`** converts Pydantic models or raw dicts to OpenAI function-calling format.

### 7.2 Tool Registry (`registry.py`)

**`ToolRegistry`** manages two namespaces:
- `_tools`: builtin + discovered + subagent tools
- `_mcp_tools`: MCP server tools (separate namespace)

**`invoke()` Flow (Critical Path):**
1. Lookup tool by name
2. Validate params against schema
3. Build `ToolInvocation`
4. **Approval check** (if approval_manager present):
   - Get confirmation from tool
   - Check approval policy
   - If `NEEDS_CONFIRMATION` → prompt user via callback
5. Execute tool (`await tool.execute(invocation)`)
6. Trigger `after_tool` hook
7. Return `ToolResult`

**`create_default_registry(config)`** factory:
1. Creates `ToolRegistry`
2. Registers all 13 builtin tools
3. Registers default subagent tools (`codebase_investigator`, `code_reviewer`)

### 7.3 Tool Discovery (`discovery.py`)

**`ToolDiscoveryManager`** loads custom tools from:
1. `{project_cwd}/.ai-agent/tools/*.py`
2. `{global_config_dir}/tools/*.py`

**Flow:** For each `.py` file → dynamic import → scan for `Tool` subclasses → instantiate → register.

### 7.4 Builtin Tools (`tools/builtin/`)

| Tool | Kind | Description |
|------|------|-------------|
| `read_file` | READ | Read file with line numbers, offset/limit, binary detection, token-based truncation (25k) |
| `write_file` | WRITE | Create/overwrite file, auto-creates parent dirs, generates FileDiff for approval |
| `edit_file` | WRITE | Surgical find-and-replace, uniqueness check, smart error messages for no-match |
| `shell` | SHELL | Execute commands (platform-aware), blocked commands list, timeout, env filtering, 100KB output cap |
| `list_dir` | READ | List directory contents (dirs first), hidden file filter |
| `grep` | READ | Regex search across files, excludes node_modules/.git/.venv, max 500 files |
| `glob` | READ | File pattern matching with `**` support, max 1000 results |
| `web_search` | NETWORK | DuckDuckGo search via `ddgs` library |
| `web_fetch` | NETWORK | HTTP GET via `httpx`, 100KB body cap |
| `todos` | MEMORY | In-session task list (add/complete/list/clear), 8-char UUIDs |
| `memory` | MEMORY | Persistent key-value store (`user_memory.json`), set/get/delete/list/clear |
| `datetime` | READ | Get time, convert timezones, format/parse dates, calculate differences |
| `Sandbox_execute_code` | SHELL | Execute Python in Pyodide WASM sandbox (experimental) |

**Notable Implementation Details:**
- `shell` has a `BLOCKED_COMMANDS` set (fork bombs, `rm -rf /`, `mkfs`, etc.)
- `read_file` has a 10MB size guard and binary file detection
- `edit_file` provides smart "did you mean..." suggestions on no-match
- `web_search` (builtin) uses `ddgs` with fixed params; `max_results` param is defined but not passed to the API

### 7.5 Sub-agent System (`subagents.py` + `UI/sub_agent_ui.py`)

**`SubagentDefinition`:**
```python
@dataclass
class SubagentDefinition:
    name: str
    description: str
    goal_prompt: str
    allowed_tools: list[str] | None = None
    max_turns: int = 20
    timeout_seconds: float = 600
```

**`SubagentTool(Tool)`** wraps a full `Agent` instance:
1. Parses `SubagentParams` (single `goal: str` field)
2. Builds a sub-config with restricted `max_turns` and `allowed_tools`
3. Spawns `async with Agent(subagent_config) as agent:`
4. Consumes events with a deadline (timeout)
5. Returns result with termination reason, tools called, and final response

**Default Sub-agents:**

| Name | Allowed Tools | Max Turns | Timeout |
|------|--------------|-----------|---------|
| `subagent_codebase_investigator` | `read_file`, `grep`, `glob`, `list_dir` | 20 | 600s |
| `subagent_code_reviewer` | `read_file`, `grep`, `list_dir` | 10 | 300s |

**Sub-agent UI** (`SubAgentUI`) renders sub-agent activity in a distinct color theme.

---

## 8. MCP Integration (`tools/mcp/`)

### 8.1 `MCPClient` (`client.py`)

**Role:** Wraps a single MCP server connection using `fastmcp`.

**Transport Options:**
- **Stdio:** `config.command` + `config.args` → `StdioTransport`
- **SSE/HTTP:** `config.url` → `SSETransport`

**Flow:**
1. `_create_transport()` → build transport
2. `fastmcp.Client(transport=...)` → create client
3. `await client.__aenter__()` → connect
4. `await client.list_tools()` → discover tools
5. Store as `MCPToolInfo` objects (name, description, input_schema, server_name)

**`call_tool(tool_name, arguments)`** → calls tool on server, returns `{"output": str, "is_error": bool}`

### 8.2 `MCPManager` (`mcp_manager.py`)

**Role:** Manages multiple MCP server connections.

**`initialize()`:**
- Iterates `config.mcp_servers`
- Skips disabled servers
- Connects all **concurrently** via `asyncio.gather`
- Per-server timeout via `startup_timeout_sec`
- `return_exceptions=True` — one server failure doesn't block others

**`register_tools(registry)`:**
- Wraps each `MCPToolInfo` in an `MCPTool`
- Naming convention: `{server_name}__{tool_name}` (double underscore)
- Registers via `registry.register_mcp_tool()`

### 8.3 `MCPTool` (`mcp_tool.py`)

**Role:** Adapts an MCP tool to the internal `Tool` interface.
- `kind = ToolKind.MCP`
- `is_mutating()` → always `True` (conservative)
- `execute()` → `client.call_tool()` → `ToolResult`

**Configured MCP Servers (from `.ai-agent/mcplist.txt`):**
- `spacemolt`: SSE at `https://game.spacemolt.com/mcp`
- `duckduckgo-search`: stdio via `uvx duckduckgo-mcp-server`

---

## 9. Safety & Approval (`safety/approval.py`)

### 9.1 `ApprovalPolicy` Enum

| Policy | Behavior |
|--------|----------|
| `ON_REQUEST` | Prompt user for all mutating operations |
| `ON_FAILURE` | Only prompt when a tool fails |
| `AUTO` | Auto-approve everything |
| `AUTO_EDIT` | Auto-approve safe commands, prompt for others |
| `NEVER` | Only allow safe/read-only operations |
| `YOLO` | Approve everything, no prompts |

### 9.2 `ApprovalManager`

**Decision Flow (`check_approval`):**
1. If involves `.env` file → **REJECTED** (hard block)
2. If not mutating → **APPROVED**
3. If command present → `_assess_command_safety()`
4. If paths outside `cwd` → **NEEDS_CONFIRMATION**
5. If marked dangerous → YOLO=APPROVED, else **NEEDS_CONFIRMATION**
6. Default → **APPROVED**

### 9.3 Command Safety Assessment

**`DANGEROUS_PATTERNS`** (regex list):
- `rm -rf /`, `rmdir /`
- `dd if=`, `mkfs`, `fdisk`, `parted`
- `shutdown`, `reboot`, `halt`, `poweroff`
- `chmod -R 777 /`, `chown -R`
- `nc -l`, `netcat -l`
- `curl | bash`, `wget | sh`
- Fork bombs

**`SAFE_PATTERNS`** (auto-approvable):
- `ls`, `cat`, `git status/log/diff`, `grep`, `ps`, etc.

---

## 10. Hook System (`hooks/hook_system.py`)

### 10.1 Triggers

| Trigger | When |
|---------|------|
| `BEFORE_AGENT` | Before agent processes a user message |
| `AFTER_AGENT` | After agent produces a response |
| `BEFORE_TOOL` | Before a tool is executed |
| `AFTER_TOOL` | After a tool completes |
| `ON_ERROR` | When an error occurs |

### 10.2 Configuration

Hooks are defined in `config.toml`:
```toml
hooks_enabled = true

[[hooks]]
name = 'test_before_tool'
trigger = 'before_tool'
command = 'python ./scripts/test_tool.py'
```

Each hook has either a `command` (shell string) or a `script` (written to temp file).

### 10.3 Execution

- Runs in a **new process group** (`start_new_session=True`)
- **Environment variables passed:** `AI_AGENT_TRIGGER`, `AI_AGENT_CWD`, `AI_AGENT_TOOL_NAME`, `AI_AGENT_TOOL_PARAMS`, `AI_AGENT_TOOL_RESULT`, `AI_USER_MESSAGE`, `AI_AGENT_RESPONSE`, `AI_AGENT_USAGE`, `AI_AGENT_ERROR`
- **Timeout:** `asyncio.wait_for` with `hook.timeout_sec`; kills process group on timeout
- **Isolation:** Process group isolation for clean termination

---

## 11. UI / Terminal Rendering (`UI/`)

### 11.1 `TUI` (`tui.py`)

**Role:** Renders all agent events in the terminal using the `rich` library.

**Key Methods:**

| Method | Purpose |
|--------|---------|
| `print_welcome(title, lines)` | Rounded panel with title and info |
| `begin_assistant()` | Print "Assistant" rule header |
| `stream_assistant_delta(content)` | Print text chunk with `end=""` for streaming effect |
| `end_assistant()` | Close streaming block |
| `tool_call_start(call_id, name, tool_kind, arguments)` | Panel with tool name, args table, "running" indicator |
| `tool_call_complete(call_id, name, ...)` | Tool-specific completion rendering |
| `handle_confirmation(confirmation)` | Approval prompt (y/n) |
| `show_help()` | Markdown help text |

**Tool-Specific Rendering:**
- `read_file`: Syntax-highlighted code with language detection
- `write_file`/`edit_file`: Unified diff display
- `shell`: Command + exit code + output
- `list_dir`: Path + entry count
- `grep`: Match count + files searched
- `glob`: Match count
- Others: Metadata summary + truncated output

**Output Truncation:** `truncate_text(output, model, max_tokens=250)` for display.

### 11.2 `SubAgentUI` (`sub_agent_ui.py`)

Similar to TUI but with:
- Distinct color theme (`SUB_AGENT_THEME`)
- No `handle_confirmation` or `show_help`
- `Custom_text()` method for simple panels

---

## 12. Configuration System (`config/`)

### 12.1 `Config` (Pydantic v2 Model)

| Field | Type | Default |
|-------|------|---------|
| `model` | `ModelConfig` | `ModelConfig()` |
| `cwd` | `Path` | `Path.cwd()` |
| `shell_environment` | `ShellEnvironmentPolicy` | default |
| `hooks_enabled` | `bool` | `False` |
| `hooks` | `list[HookConfig]` | `[]` |
| `approval` | `ApprovalPolicy` | `ON_REQUEST` |
| `max_turns` | `int` | `100` |
| `max_tool_output_tokens` | `int` | `50000` |
| `mcp_servers` | `dict[str, MCPServerConfig]` | `{}` |
| `allowed_tools` | `list[str] \| None` | `None` |
| `developer_instructions` | `str \| None` | `None` |
| `user_instructions` | `str \| None` | `None` |
| `debug` | `bool` | `False` |

**Properties (env-var based):**
- `api_key` → `API_KEY`
- `base_url` → `BASE_URL`
- `model_name` → get/set on `model.name`
- `temperature` → get/set on `model.temperature`

**Sub-models:**
- `ModelConfig`: `name`, `temperature` (0-2), `context_window` (default 260000)
- `MCPServerConfig`: `enabled`, `startup_timeout_sec`, `command` XOR `url`
- `HookConfig`: `name`, `trigger`, `command` XOR `script`, `timeout_sec`
- `ShellEnvironmentPolicy`: `ignore_default_excludes`, `exclude_patterns`, `set_vars`

### 12.2 Config Loading (`loader.py`)

**Precedence (low → high):**
1. Pydantic defaults
2. System config: `{user_data_dir}/ai-agent/config.toml`
3. Project config: `{cwd}/.ai-agent/config.toml`
4. `AGENT.MD` file (if `developer_instructions` not set)
5. Environment variables (`API_KEY`, `BASE_URL`)

**Deep merge:** Project config overrides system config recursively.

### 12.3 Current Project Config (`.ai-agent/config.toml`)

```toml
hooks_enabled = true

[model]
name = "dicksondickson/Swift-1.5-Qwen3.8-27b-oQ6e-bf16-mtp-MLX"
temperature = 0.6
context_window = 260000

[[hooks]]
name='test_before_tool'
trigger='before_tool'
command='python ./scripts/test_tool.py'
# ... (4 test hooks configured)
```

---

## 13. System Prompt (`prompts/system_prompt.py`)

### Active Sections:
1. **Identity** — AI coding agent persona, capabilities
2. **Environment** — date, OS, working directory, shell
3. **Tool Guidelines** — all tools with descriptions, best practices, sub-agent guidelines
4. **Memory** — remembered context from `user_memory.json`

### Additional Prompt Functions:
- `get_compression_prompt()` — structured continuation prompt for context compaction
- `create_loop_breaker_prompt(loop_description)` — "[SYSTEM NOTICE: Loop Detected]" prompt

### Commented-Out Sections:
- AGENTS.md spec, Security guidelines, Developer instructions, User instructions, Operational guidelines

---

## 14. Utilities (`utils/`)

### `errors.py`
- `AgentError` — base exception with `message`, `details`, `cause`
- `ConfigError` — adds `config_key`, `config_file`

### `paths.py`
- `resolve_path(base, path)` — absolute stays, relative joins to base
- `is_binary_file(path)` — checks first 8192 bytes for null bytes
- `display_path_rel_to_cwd(path, cwd)` — relative display
- `ensure_parent_directory(path)` — `mkdir(parents=True, exist_ok=True)`

### `text.py`
- `get_tokenizer(model)` — tiktoken with model-specific encoding (fallback: `cl100k_base`)
- `count_tokens(text, model)` — exact token count
- `estimate_tokens(text)` — fallback: `len(text) // 4`
- `truncate_text(text, model, max_tokens)` — token-aware truncation (line-based, then char-based binary search)

---

## 15. Key Design Patterns

### 15.1 Async Generator Event Flow
The entire agent loop is built on **async generators**. Events flow upward:
```
Agent._agentic_loop() → yield AgentEvent → CLI._process_message() → TUI.render()
```
This enables clean streaming without callbacks.

### 15.2 ReAct Loop
The core loop follows the **ReAct (Reason + Act)** pattern:
- **Reason:** LLM decides what to do (text response or tool call)
- **Act:** Execute the tool
- **Observe:** Feed tool result back to LLM
- Repeat until no more tool calls

### 15.3 Strategy Pattern (Approval)
Different `ApprovalPolicy` values change the approval behavior without modifying the tool execution path.

### 15.4 Adapter Pattern (MCP Tools)
`MCPTool` adapts external MCP server tools to the internal `Tool` ABC interface.

### 15.5 Factory Pattern (Registry)
`create_default_registry()` encapsulates the construction of the full tool set.

### 15.6 Context Manager (Agent Lifecycle)
```python
async with Agent(config) as agent:
    # agent is fully initialized (MCP connected, context created)
    # ... use agent ...
# agent is cleaned up (client closed, MCP disconnected)
```

### 15.7 Configuration Hierarchy
Multi-level config with deep merge: system → project → env vars. Allows per-project overrides.

### 15.8 Token-Aware Text Processing
All text truncation and token counting uses `tiktoken` for accurate model-specific token budgets.

---

## 16. Data Flow Diagram

```
User Input
    │
    ▼
CLI._process_message()
    │
    ▼
Agent.run(message)
    │
    ├──→ HookSystem.trigger_before_agent()
    │
    ▼
ContextManager.add_user_messages()
    │
    ▼
┌─── _agentic_loop() ───────────────────────────────────────────┐
│                                                                │
│  ┌─→ Check compression ──→ ChatCompactor.compress()           │
│  │       │                    │                                │
│  │       │                    ▼                                │
│  │       │         ContextManager.replace_with_summary()       │
│  │       ▼                                                     │
│  │  LLMClient.chat_completion(messages, tools)                │
│  │       │                                                     │
│  │       ▼ (stream events)                                     │
│  │  Process: TEXT_DELTA → yield → TUI                          │
│  │           TOOL_CALL → collect                                │
│  │       │                                                     │
│  │       ▼                                                     │
│  │  ContextManager.add_assistant_messages()                    │
│  │       │                                                     │
│  │       ▼                                                     │
│  │  IF no tool calls → prune → RETURN                          │
│  │  IF tool calls:                                             │
│  │       │                                                     │
│  │       ▼                                                     │
│  │  FOR each tool call:                                        │
│  │       ToolRegistry.invoke(name, params)                     │
│  │           │                                                  │
│  │           ├── validate_params()                             │
│  │           ├── ApprovalManager.check_approval()              │
│  │           │       └──→ TUI.handle_confirmation()           │
│  │           ├── HookSystem.trigger_before_tool()              │
│  │           ├── tool.execute(invocation)                      │
│  │           └── HookSystem.trigger_after_tool()               │
│  │       │                                                     │
│  │       ▼                                                     │
│  │  ContextManager.add_tool_result()                           │
│  │       │                                                     │
│  │       ▼                                                     │
│  │  LoopDetector.check_for_loop()                              │
│  │       │                                                     │
│  │       ├── NO loop → continue loop                           │
│  │       └── LOOP → inject breaker prompt → continue           │
│  │                                                             │
│  └─────────────────────────────────────────────────────────────│
└────────────────────────────────────────────────────────────────┘
    │
    ▼
HookSystem.trigger_after_agent()
    │
    ▼
Final Response → CLI → TUI → User
```

---

## 17. Known Issues & Observations

### Bugs:
1. **`trigger_after_agent` called twice** in `Agent.run()` — once with usage, once with `None`
2. **`AGENT_END` event never yielded** — commented out in `run()`
3. **`web_search` builtin**: `max_results` param defined but not passed to DDGS API
4. **`Sandbox_execute_code`**: `initialize()` hardcodes `allow_net=False` regardless of param
5. **Config field typo**: Both `aproval` (typo) and `approval` fields exist on `Config`
6. **`main.py` `_get_tool_kind()`**: Prints debug `print(f"tool in get tool kind {tool}")` to stdout
7. **`/restore` command**: References undefined `checkpoint_id` variable in success message
8. **`/resume` command**: Calls `add_user_messages` (plural) but `/restore` calls `add_user_message` (singular) — inconsistent

### Design Observations:
1. **No automatic persistence** — sessions must be manually saved
2. **`print_hi.py`** appears to be a template file from project scaffolding, not part of the agent
3. **`scripts/test_tool.py`** — test hook script referenced in config
4. **`tools/web_search.py`** (top-level) is a separate, stub-like implementation vs. the working `tools/builtin/web_search.py`
5. **The `langchain_sandbox_trial.py`** is experimental with extensive commented-out examples
6. **MCP tool naming** uses double underscore (`{server}__{tool}`) which could conflict with legitimate tool names
7. **No rate limiting** on LLM calls beyond retry/backoff
8. **Sub-agent timeout** uses `asyncio.get_event_loop().time()` which is deprecated in Python 3.12+

---

## 18. File Structure

```
till09-11-2026/
├── main.py                    # CLI entry point
├── print_hi.py                # Template file (not part of agent)
├── pyproject.toml             # Project metadata & dependencies
├── requirements.txt           # (empty)
├── uv.lock                    # Lock file
├── README.md                  # (contains an error message, not actual docs)
│
├── agent/
│   ├── agent.py               # Agent class, agentic loop
│   ├── events.py              # AgentEvent, AgentEventType
│   ├── persistence.py         # SessionSnapshot, PersistenceManager
│   └── session.py             # Session class (composes subsystems)
│
├── client/
│   ├── llm_client.py          # LLMClient (OpenAI async wrapper)
│   └── response.py            # StreamEvent, TokenUsage, ToolCall models
│
├── config/
│   ├── config.py              # Config (Pydantic model), sub-models, enums
│   └── loader.py              # Config loading, TOML parsing, deep merge
│
├── context/
│   ├── manager.py             # ContextManager (messages, tokens, pruning)
│   ├── compaction.py          # ChatCompactor (LLM-based compression)
│   └── loop_detector.py       # LoopDetector (repeat/cycle detection)
│
├── hooks/
│   └── hook_system.py         # HookSystem (lifecycle hooks)
│
├── prompts/
│   └── system_prompt.py       # System prompt construction
│
├── safety/
│   └── approval.py            # ApprovalManager, dangerous/safe patterns
│
├── tools/
│   ├── base.py                # Tool ABC, ToolResult, ToolInvocation
│   ├── discovery.py           # ToolDiscoveryManager (dynamic loading)
│   ├── registry.py            # ToolRegistry, create_default_registry
│   ├── subagents.py           # SubagentTool, SubagentDefinition
│   ├── web_search.py          # (stub, not used)
│   │
│   ├── builtin/
│   │   ├── __init__.py        # get_all_builtin_tools()
│   │   ├── read_file.py
│   │   ├── write_file.py
│   │   ├── edit_file.py
│   │   ├── shell.py
│   │   ├── list_dir.py
│   │   ├── grep.py
│   │   ├── glob.py
│   │   ├── web_search.py
│   │   ├── web_fetch.py
│   │   ├── todos.py
│   │   ├── memory.py
│   │   ├── datetime.py
│   │   └── langchain_sandbox_trial.py
│   │
│   └── mcp/
│       ├── client.py          # MCPClient (fastmcp wrapper)
│       ├── mcp_manager.py     # MCPManager (multi-server)
│       └── mcp_tool.py        # MCPTool (adapter)
│
├── UI/
│   ├── tui.py                 # Main terminal UI (rich)
│   └── sub_agent_ui.py        # Sub-agent UI
│
├── utils/
│   ├── errors.py              # AgentError, ConfigError
│   ├── paths.py               # Path utilities
│   └── text.py                # Token counting, truncation
│
├── scripts/
│   └── test_tool.py           # Test hook script
│
└── .ai-agent/
    ├── config.toml            # Project config (model, hooks)
    ├── mcplist.txt            # MCP server list (reference)
    └── tools/
        └── tes_tool.py        # Custom discovered tool
```

---

## 19. How to Run

```bash
# Install dependencies
uv sync

# Single-shot mode
python main.py "Read the file main.py and explain what it does"

# Interactive mode
python main.py

# With specific working directory
python main.py --cwd /path/to/project
```

**Required Environment Variables:**
- `API_KEY` — API key for the LLM provider
- `BASE_URL` — (optional) API base URL (defaults to OpenRouter)

---

## 20. Summary

This is a well-structured, modular terminal-based AI coding agent that implements a **ReAct-style agentic loop** with:

- **Streaming LLM integration** via OpenAI-compatible APIs
- **Rich tool ecosystem** (13 builtin tools + dynamic discovery + MCP + sub-agents)
- **Smart context management** (token tracking, pruning, LLM-based compaction)
- **Safety layer** (approval policies, dangerous command detection, path restrictions)
- **Extensibility** (hooks, custom tools, MCP servers, sub-agent definitions)
- **Session persistence** (save/resume/checkpoint)
- **Polished TUI** (rich-based terminal rendering with tool-specific display)

The codebase demonstrates solid software engineering patterns (async generators, strategy, adapter, factory) while maintaining readability. The primary areas for improvement are around the identified bugs, the stub `web_search.py` at the top level, and the experimental sandbox tool.
