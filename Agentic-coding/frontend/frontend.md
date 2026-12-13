# Front-End Architecture — xterm.js Terminal

> **Read this after** [`../architecture.md`](../architecture.md). This is the
> source of truth for the **web front-end** that talks to the FastAPI back-end
> over SSE + REST.

## 0. What changed (and why)

The front-end was originally built in **Gradio** (see `frontend/gradio/` — that
work is preserved). We hit a hard ceiling: `gr.HTML` is **read-only**, so the
chat transcript and the input box were always *separate* DOM components. No
amount of CSS could make the input feel like it was *inside* the terminal —
there was always a visible "form field glued under the chat" seam.

For a **true terminal replica** (the goal: "feel like Claude Code / Qwen Code"),
the right tool is **xterm.js** — the same terminal engine VS Code and GitHub use.
So the front-end is now plain **HTML + CSS + JS** with xterm.js.

**The back-end is 100% unchanged.** Same FastAPI app, same SSE contract, same
approval bridge. Only the presentation layer was swapped.

---

## 1. Architecture

### 1.1 Single process, single port

The FastAPI back-end now **serves the static front-end itself** (a
`StaticFiles` mount at `/` in `backend/main.py`). So there is **one process and
one port**:

```
browser ──▶ http://127.0.0.1:8000
             ├─ /              → index.html (the terminal UI)
             ├─ /app.js        → the UI logic
             ├─ /style.css     → the UI styling
             ├─ /healthz       → API
             ├─ /api/sessions  → API
             ├─ /api/chat/stream → API (SSE)
             └─ /api/approve   → API
```

- No second server, no 7860 port, no CORS (same origin).
- The `/` mount is registered **after** the `/api/*` routers and `/healthz`, so
  the API always wins; `/` catches everything else (the static files).
- `run.py` starts just this one process.

### 1.2 Why xterm.js kills the Gradio problems

| Gradio problem | xterm.js solution |
|----------------|-------------------|
| `gr.HTML` read-only — input was a separate widget with a visible seam | xterm **captures keystrokes itself** (`onData`); the `[user]>` prompt is a real terminal line, *inside* the scrollback |
| CSS fighting Gradio's DOM to hide the textbox | No input widget to hide — it's all one `<canvas>`/DOM terminal |
| Two servers (7860 + 8000), CORS, "is the other server up?" | One process, one port, same origin |
| Per-message "bubbles" that can't become a flat log | A real terminal scrollback — flat by definition |
| Streaming re-rendered the whole component each yield | `term.write()` appends text incrementally, like a real terminal |

### 1.3 File layout

```
frontend/
├── frontend.md      ← this file
├── package.json     ← {"private": true, "type": "module"} (for Node ESM tests; no npm deps)
├── index.html       ← V2 shell (topbar, collapsible sidebar, #terminal, footer, settings modal)
├── style.css        ← Claude Code / Qwen Code / Hermes-inspired dark theme
├── app.js           ← V2 coordinator (`EventRenderer`, SSE stream, hints, approval bar, footer, panels)
└── js/
    ├── api.js       ← REST + SSE client for all backend endpoints
    ├── ansi.js      ← Theme-aware ANSI palette, MY-PY HARNESS banner, StreamingMarkdownRenderer, renderToolResultBox
    ├── themes.js    ← 6 themes ported from parent UI/themes.py (tokyo-night default)
    ├── terminal.js  ← InputLineEditor + TerminalController (state machine, retro loading bar, shortcuts)
    ├── commands.js  ← 16 slash commands (incl. /theme) + autocomplete suggestions + Tab completion
    └── panels.js    ← V2 sidebar (Sessions/Checkpoints, Tools & MCP, Outputs) + Settings modal (incl. theme)
```

No Node, no npm, no build step, no bundler. xterm.js + the FitAddon load from a
CDN in `index.html`. `app.js` is plain ES2020.

---

## 2. The terminal setup (`terminal.js` + `themes.js`)

- `new Terminal({ theme, fontSize: 14, lineHeight: 1.35, cursorBlink: true, scrollback: 10000 })`
  using the 6 themes ported from parent `UI/themes.py` (`tokyo-night` default `#0f111a` bg,
  `catppuccin-mocha`, `nord-frost`, `gruvbox-amber`, `obsidian-emerald`, `retro-phosphor`),
  live-switched via `/theme` or `⚙ Settings` and persisted in `localStorage`.
- `FitAddon` + `ResizeObserver` resizes the terminal to `#terminal` on window resize and sidebar toggle.
- `@xterm/addon-canvas@0.7.0` with `customGlyphs: true` and `lineHeight: 1.15` renders continuous vector vertical box borders (`│`) matching horizontal (`─`) without row gaps.
- `term.onData(handler)` drives `TerminalController` + `InputLineEditor` (cursor navigation,
  `Up`/`Down` history in `localStorage`, paste normalization, `Ctrl+A`/`E`/`U`/`W`/`L`/`C`,
  `Tab` completion, and inline approvals).

**Colors are 24-bit ANSI escape codes** (`\x1b[38;2;R;G;Bm…\x1b[0m`) driven dynamically
by `setAnsiTheme(themeSpec)` in `js/ansi.js`: `C.coral`, `C.coralBright`, `C.banner`,
`C.warmWhite`, `C.muted`, `C.faint`, `C.green`, `C.red`, `C.amber`, `C.blue`, `C.cyan`,
`C.magenta`, `C.panel`.

**Welcome screen:** on boot, `renderWelcomeBanner()` displays the parent TUI's
`MY-PY HARNESS` `BANNER_ART` and rounded session info box (`Model`, `Approval`, `Theme`, `CWD`).

---

## 3. How events render (`EventRenderer` in `app.js`)

Each SSE event maps to terminal output:

| SSE event | Terminal output |
|-----------|-----------------|
| `TEXT_DELTA` | `  ✦ assistant` header (once) then `StreamingMarkdownRenderer` output (2-space indent) |
| `TEXT_COMPLETE` | Flushes markdown renderer, parses `usage` string to update token footer |
| `TOOL_CALL_START` | Caches `arguments` by `call_id` and updates the retro loading bar (`tool(params)`) |
| `TOOL_CALL_COMPLETE` | Stops loading bar and renders an aligned Rich rounded box (`renderToolResultBox()`), incl. dedicated formatting for `read_file`, `list_dir`, `grep`, `glob`, `write_file`/`edit_file` diffs, `shell` (`$ cmd`, `exit: N`, `stdout`, `─── stderr ───`), `Sandbox_execute_code`, and `subagent_*`; captures full output into per-session Sidebar `Outputs` |
| `APPROVAL_REQUEST` | Rounded approval box (`┌─ APPROVAL REQUIRED ─┐`) + inline `Approve? [y/n] ❯` prompt + `#approval-bar` quick buttons (see §4) |
| `AGENT_ERROR` | `  ⚠ <error>` in red |
| `AGENT_USAGE` | Updates token-usage footer |

**Loading bar:** while waiting through `AGENT_START`, model prefill, approvals, or tool runs, `TerminalController.startSpinner()` renders Frame 0 immediately and updates the parent TUI's retro bar (`| ░░░ thinking [1.2s]` with `░░░`→`▓▓▓` frames and rotating status messages) in place every 100 ms (`\r` + clear-line), stopping only right before visible output prints (`onBeforePrint`).

---

## 4. The state machine (keystrokes)

`term.onData` dispatches on `state`:

```
idle              → InputLineEditor (`❯ ` line); Enter => submits without duplicate prompt echo (`echo: false`)
streaming         → ignore typing; `Ctrl+C` aborts active SSE stream (`AbortController`)
approving_yn      → capture "y"/"n"; Enter => reject or advance to comment (or click `#approval-bar` buttons)
approving_comment → capture comment text; Enter => `POST /api/approve` with comment
```

**Keyboard shortcuts:** `Up`/`Down` command history, `Left`/`Right`/`Home`/`End`/`Delete`,
`Ctrl+A`/`E`/`U`/`W`, `Ctrl+L` clear screen, `Ctrl+C` cancel/abort, `Ctrl+B` toggle sidebar,
`Tab` slash-command completion.

---

## 5. The back-end contract (unchanged)

| Call | Use |
|------|-----|
| `POST /api/sessions?fake=false` | create a session (on first send) |
| `GET /api/chat/stream?session_id=…&message=…` | stream events (SSE) |
| `POST /api/approve` | `{session_id, approval_id, approved, comment}` |
| `DELETE /api/sessions/{id}` | (future: session management) |

The SSE line format is exactly what `backend/app/sse.py` emits:
`event: <TYPE>` / `data: {json}` / blank-line frame separators. `app.js` parses
it with the same logic as the (deleted-from-use) Python `sse_client.py`.

---

## 6. Running

```bash
uv sync                          # all deps (one pyproject at the parent)
python Agentic-coding/run.py     # one process → http://127.0.0.1:8000
```

Port override: `AGENT_PORT`.

---

## 7. Testing

- `tests/test_frontend_phase1.mjs` — Node ESM unit tests (`node --test tests/test_frontend_phase1.mjs`, 10/10 passing, incl. `themes.js` & `MY-PY HARNESS` welcome banner).
- `tests/test_frontend_phase2.mjs` — Node ESM unit tests (`node --test tests/test_frontend_phase2.mjs`, 8/8 passing, incl. two-phase `renderToolStartBox` / `renderToolResultBox`, `highlightCodeLine` syntax highlighting across all tools, and uniform single-blank-line spacing).
- `tests/test_frontend_phase3.mjs` — Node ESM unit tests (`node --test tests/test_frontend_phase3.mjs`, 1/1 passing): verifies `PanelsController` (active/saved sessions, checkpoints persistence, tools & MCP filtering, tool output capture, settings modal load/save).
- `tests/test_ui.py` — `TestClient` check that `/`, `/app.js`, `/style.css`, `/js/*.js`, and `/healthz` return 200 and `frontend/gradio/` is absent.
- `tests/test_web.py` — **full-stack**: starts the backend, asserts it serves all V2 static assets + ES modules (incl. `addon-canvas`), `/healthz` + `/api/*` are not shadowed, and fake-session SSE streams work (21/21 checks).
- `tests/test_live_e2e.py` — **live LLM E2E**: creates a real session, runs 3 live LLM prompts (`list_dir`, `read_file`, `grep`), verifies stats/save/messages/checkpoint/restore/resume/config/clear/delete (40/40 checks).
- `tests/test_shell_e2e.py` — **live `shell` tool E2E**: verifies `shell` `exit_code == 0` stdout and `exit_code == 2` stdout+stderr (11/11 checks) plus Node `EventRenderer` Rich-box replay.
- `tests/test_run.py` — smoke-tests `run.py` end-to-end (launch, confirm `/` + `/healthz`, kill the process tree).

> Note: `chrome_devtools` browser automation failed to initialize in this environment because `chrome-devtools-mcp@1.15.0` requires Node `>=20.19.0` while the machine has Node `v18.17.1`. Live server SSE frames were captured in `tests/test_live_e2e.py` and replayed directly through `EventRenderer` in Node to verify Rich-box width alignment and token usage parsing.

---

## 8. Current Phase Status & Next Steps

- **Phase 1 complete:**
  - Removed legacy `frontend/gradio/`.
  - Added [js/api.js](js/api.js) (fixes `POST /api/sessions?fake=false` and wraps all session, checkpoint, approval, tools, and config endpoints) and [js/ansi.js](js/ansi.js) (`StreamingMarkdownRenderer`, `renderUnifiedDiff`, `parseUsageString`).
  - Upgraded [index.html](index.html) and [style.css](style.css) to the V2 workspace shell (topbar, collapsible sidebar, approval quick-action bar, command-hint strip, status footer, settings modal) and added `package.json` (`"type": "module"`).
- **Phase 2 complete:**
  - Built [js/terminal.js](js/terminal.js) (`InputLineEditor` with cursor navigation, `Up`/`Down` `localStorage` history, `Ctrl+A`/`E`/`U`/`W`/`L`/`C` abort, paste normalization, `ResizeObserver` fit, and `TerminalController` approval state machine).
  - Built [js/commands.js](js/commands.js) (all 16 terminal slash commands: `/help`, `/theme`, `/new`, `/clear`, `/stats`, `/mcp`, `/tools`, `/save`, `/sessions`, `/resume`, `/checkpoint`, `/restore`, `/model`, `/approval`, `/reasoning`, `/config`, plus autocomplete suggestions & Tab completion).
  - Upgraded [index.html](index.html), [style.css](style.css), [js/ansi.js](js/ansi.js), and [app.js](app.js) with the V2 workspace layout (topbar with `+ New` / `Save` / `Checkpoint` / `Clear` / `⚙ Settings`, collapsible 3-tab sidebar, labeled status/token footer, spinner-based tool progress, and aligned Rich tool boxes including `read_file`, `list_dir`, `grep`, `glob`, `write_file`/`edit_file` diffs, `shell`, `Sandbox_execute_code`, and `subagent_*`).
  - Fixed duplicate user-prompt echo on Enter (`terminal.js` passes `{ echo: false }` on keyboard submit while topbar buttons pass `{ echo: true }`).
  - Fixed `StreamingMarkdownRenderer` italic/bold/code split-chunk buffering and removed heavy background blocks on inline code.
- **Phase 3 & Parent TUI Parity complete:**
  - Built [js/panels.js](js/panels.js) (`PanelsController`) for Sidebar (`Sessions` active/saved/checkpoints, `Tools & MCP`, `Outputs`) and Settings modal (`GET/PATCH /api/config` + theme selector).
  - Added [js/themes.js](js/themes.js) porting all 6 themes from parent `UI/themes.py` (`tokyo-night` default, `catppuccin-mocha`, `nord-frost`, `gruvbox-amber`, `obsidian-emerald`, `retro-phosphor`), live-applied across CSS variables, xterm.js, and ANSI escape codes.
  - Added `BANNER_ART` (`MY-PY HARNESS`), `renderWelcomeBanner()`, and `renderThemesTable()` in [js/ansi.js](js/ansi.js), `/theme [key|number]` + `Theme:` in `/config` in [js/commands.js](js/commands.js), Theme selector in [index.html](index.html) / [js/panels.js](js/panels.js), and the parent TUI's `░░░`/`▒░░` loading bar in [js/terminal.js](js/terminal.js).
  - Replicated parent `UI/tui.py` two-phase Rich-style tool boxes across all tools in [js/ansi.js](js/ansi.js) + [app.js](app.js): `renderToolStartBox()` on `TOOL_CALL_START` (`[call_id[:8]]`, ordered args with `<N lines | B bytes>` summaries, `● running` footer) and `renderToolResultBox()` on `TOOL_CALL_COMPLETE` (`✓ done` / `✗ failed` footer, green/red borders, `guessLanguage()` + `highlightCodeLine()` syntax-highlighted numbered `read_file` code with `lines X-Y of Z`, `web_search`, `web_fetch`, `todos`, `memory`, `write_file`/`edit_file` diff, `shell`, `list_dir`, `grep`, `glob`, `Sandbox_execute_code`, `subagent_*`, and `⚠ output truncated` warning).
  - Fixed `shell` tool Rich box UI (`$ command`, `exit: N`, stdout + `─── stderr ───`, stray `\r`/ANSI sanitization), added per-session terminal/output clearing on session switch/resume/new (`switchSession()` + `outputsBySession`), and loaded `@xterm/addon-canvas@0.7.0` with `customGlyphs: true` + `lineHeight: 1.15` for gap-free vertical box borders.
  - Fixed `/theme` (and `/themes` alias) palette swatches with fg+bg truecolor (`fbgHex`), no-cache static asset headers in [backend/main.py](../backend/main.py), enriched distinct theme backgrounds (`catppuccin-mocha` warm espresso coffee `#211815`, `retro-phosphor` CRT green `#081c0d`, etc.) applied uniformly across CSS variables and xterm canvas/viewport, fixed `visibleWidth()` for 1-cell symbols (`✓`, `✗`, `⚠`) + tab expansion so Rich box bottoms align cleanly, kept the loading bar active until first visible output (`onBeforePrint` + Frame 0 draw), made `temperature`, `context_window`, `max_turns`, `cwd`, and `persist` (`config.toml`) editable in Settings, and wired manually saved sessions (`backend/.ai-agent/saved_sessions.json`) + full conversation history replay on Resume/Switch (`replayConversationHistory()`).
- **CDN dependency** — xterm.js loads from jsDelivr. For an offline/air-gapped
  ship, vendor the two files locally (drop into `frontend/vendor/`, update the
  `<script>` tags).
- **No auth** — local single-user, same as before.
- **Scrollback** is capped at 10 000 lines (`scrollback` option).
