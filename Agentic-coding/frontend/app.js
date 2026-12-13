import * as api from "./js/api.js";
import {
  C,
  CR,
  CLEAR_LINE,
  StreamingMarkdownRenderer,
  renderToolStartBox,
  renderToolResultBox,
  parseUsageString,
  setAnsiTheme,
} from "./js/ansi.js";
import {
  THEMES,
  resolveTheme,
  getPreferredThemeKey,
  saveThemePreference,
  applyThemeToDocument,
} from "./js/themes.js";
import { TerminalController } from "./js/terminal.js";
import {
  parseSlashCommand,
  getCommandSuggestions,
  completeSlashCommand,
  executeSlashCommand,
} from "./js/commands.js";
import { PanelsController } from "./js/panels.js";

/**
 * Format primary tool parameters concisely for terminal display.
 */
export function formatToolParams(name, args) {
  if (!args || !Object.keys(args).length) return "";
  const primary = {
    read_file: (a) => a.path,
    write_file: (a) => a.path,
    edit_file: (a) => a.path,
    list_dir: (a) => a.path || ".",
    grep: (a) => `${a.pattern} in ${a.path || "."}`,
    glob: (a) => a.pattern,
    shell: (a) =>
      String(a.command || "")
        .replace(/[\r\n]+/g, " ")
        .trim()
        .slice(0, 60),
    Sandbox_execute_code: (a) =>
      String(a.code || "")
        .trim()
        .split("\n")[0]
        .slice(0, 40) || "python",
    web_search: (a) => (a.query || "").slice(0, 50),
    web_fetch: (a) => (a.url || "").slice(0, 50),
    todos: (a) => `${a.action || ""}${a.content ? ": " + a.content : ""}`,
    memory: (a) => `${a.action || ""}${a.key ? " " + a.key : ""}`,
  };
  if (name?.startsWith("subagent_")) {
    return String(args.goal || "").slice(0, 52);
  }
  const fn = primary[name];
  if (fn) return String(fn(args) || "").slice(0, 64);
  const first = Object.values(args)[0];
  return String(first == null ? "" : first).slice(0, 48);
}

/**
 * Stateful SSE event renderer (usable with TerminalController or a mock writer in tests).
 */
export class EventRenderer {
  constructor(
    term,
    { onToolStart = () => {}, onToolOutput = () => {}, onUsage = () => {}, onBeforePrint = () => {} } = {}
  ) {
    this.term = term;
    this.onToolStart = onToolStart;
    this.onToolOutput = onToolOutput;
    this.onUsage = onUsage;
    this.onBeforePrint = onBeforePrint;
    this.md = new StreamingMarkdownRenderer((s) => this.term.write(s), "  ");
    this.aiOpen = false;
    this.toolStartTimes = {};
    this.toolArgsByCallId = {};
  }

  resetTurn() {
    if (this.aiOpen) {
      this.md.finish();
      this.aiOpen = false;
    }
    this.md.reset();
    this.toolStartTimes = {};
    this.toolArgsByCallId = {};
  }

  render(type, data = {}) {
    switch (type) {
      case "AGENT_START":
        break;

      case "TEXT_DELTA": {
        const txt = data.content || "";
        if (!txt) break;
        if (!this.aiOpen && !txt.trim()) break;
        let out = txt;
        if (!this.aiOpen) {
          this.onBeforePrint("text");
          this.term.writeln("");
          this.term.writeln(C.coral("  ✦") + C.faint(" assistant"));
          this.aiOpen = true;
          out = txt.replace(/^[\r\n]+/, "");
          if (!out) break;
        }
        this.md.push(out);
        break;
      }

      case "TEXT_COMPLETE": {
        const cleanText = String(data.content || "").replace(/^[\r\n]+/, "");
        if (!this.aiOpen && cleanText.trim()) {
          this.onBeforePrint("text");
          this.term.writeln("");
          this.term.writeln(C.coral("  ✦") + C.faint(" assistant"));
          this.aiOpen = true;
          this.md.push(cleanText);
        }
        if (this.aiOpen) {
          this.md.finish();
          this.aiOpen = false;
        }
        const parsedUsage = parseUsageString(data.usage);
        if (parsedUsage) this.onUsage(parsedUsage);
        break;
      }

      case "AGENT_USAGE": {
        const parsedUsage = parseUsageString(data.usage);
        if (parsedUsage) this.onUsage(parsedUsage);
        break;
      }

      case "TOOL_CALL_START": {
        this.onBeforePrint("tool_start");
        if (this.aiOpen) {
          this.md.finish();
          this.aiOpen = false;
        }
        const name = data.name || "?";
        const callId = data.call_id;
        if (callId) {
          this.toolStartTimes[callId] = Date.now();
          this.toolArgsByCallId[callId] = data.arguments || {};
        }
        const boxWidth = Math.max(40, Math.min((this.term.cols || 88) - 4, 108));
        const startBox = renderToolStartBox(
          {
            call_id: callId || "",
            name,
            arguments: data.arguments || {},
          },
          { maxWidth: boxWidth }
        );
        this.term.writeln("");
        this.term.writeln(startBox);
        const params = formatToolParams(name, data.arguments);
        this.onToolStart({ call_id: callId, name, params, args: data.arguments || {} });
        break;
      }

      case "TOOL_CALL_COMPLETE": {
        this.onBeforePrint("tool_complete");
        const name = data.name || "?";
        const callId = data.call_id;
        const ok = !!data.success;
        const startT = callId ? this.toolStartTimes[callId] : null;
        const dur = startT ? `${((Date.now() - startT) / 1000).toFixed(1)}s` : "";
        const cachedArgs = callId ? this.toolArgsByCallId[callId] : null;
        const args = data.arguments || cachedArgs || {};
        const params = formatToolParams(name, args);
        const out = data.output || data.error || "";

        const boxWidth = Math.max(40, Math.min((this.term.cols || 88) - 4, 108));
        const box = renderToolResultBox(
          {
            call_id: callId || "",
            name,
            params,
            args,
            success: ok,
            output: data.output || "",
            error: data.error || "",
            metadata: data.metadata || {},
            diff: data.diff || null,
            truncated: !!data.truncated,
            exit_code: data.exit_code ?? null,
            duration: dur,
          },
          { maxWidth: boxWidth }
        );
        this.term.writeln("");
        this.term.writeln(box);

        this.onToolOutput({
          call_id: callId,
          name,
          args,
          success: ok,
          output: out,
          diff: data.diff || null,
          exit_code: data.exit_code ?? null,
          duration: dur,
          timestamp: new Date().toISOString(),
        });
        break;
      }

      case "AGENT_ERROR": {
        this.onBeforePrint("error");
        if (this.aiOpen) {
          this.md.finish();
          this.aiOpen = false;
        }
        this.term.writeln(
          "  " + C.redBright("⚠") + " " + C.red(data.error || "unknown error")
        );
        break;
      }

      default:
        break;
    }
  }
}

function formatCompactNum(n) {
  const num = Number(n || 0);
  if (num >= 1000) return `${(num / 1000).toFixed(1)}k`;
  return String(num);
}

// ── Browser Boot (only executes in a DOM environment) ───────────────────────
if (typeof document !== "undefined" && document.getElementById("terminal")) {
  const dom = {
    sidebar: document.getElementById("sidebar"),
    btnSidebarToggle: document.getElementById("btn-sidebar-toggle"),
    btnSessionPill: document.getElementById("btn-session-pill"),
    headerSessionId: document.getElementById("header-session-id"),
    headerStateBadge: document.getElementById("header-state-badge"),
    btnNew: document.getElementById("btn-new-session"),
    btnSave: document.getElementById("btn-save-session"),
    btnCheckpoint: document.getElementById("btn-checkpoint"),
    btnClear: document.getElementById("btn-clear-chat"),
    btnSettings: document.getElementById("btn-settings"),
    approvalBar: document.getElementById("approval-bar"),
    approvalBarDesc: document.getElementById("approval-bar-desc"),
    btnApproveYes: document.getElementById("btn-approve-yes"),
    btnApproveNo: document.getElementById("btn-approve-no"),
    cmdHints: document.getElementById("cmd-hints"),
    footerModel: document.getElementById("footer-model"),
    footerPolicy: document.getElementById("footer-policy"),
    footerReasoning: document.getElementById("footer-reasoning"),
    footerTokens: document.getElementById("footer-tokens"),
    footerContext: document.getElementById("footer-context"),
    footerCwd: document.getElementById("footer-cwd"),
  };

  let sessionId = null;
  let activeAbort = null;
  let latestConfig = null;
  let panels = null;
  let activeThemeKey = getPreferredThemeKey();

  let terminal;

  function applyActiveTheme(keyOrQuery, persist = true) {
    const spec = resolveTheme(keyOrQuery) || THEMES[activeThemeKey];
    activeThemeKey = spec.key;
    if (persist) saveThemePreference(spec.key);
    setAnsiTheme(spec);
    applyThemeToDocument(spec);
    terminal?.setTheme(spec);
    return spec;
  }

  function setSessionId(nextId) {
    sessionId = nextId;
    if (nextId) {
      dom.headerSessionId.textContent = nextId.slice(0, 10);
      dom.btnSessionPill.classList.add("connected");
      dom.btnSessionPill.title = `Session: ${nextId} (click to copy)`;
    } else {
      dom.headerSessionId.textContent = "no session";
      dom.btnSessionPill.classList.remove("connected");
    }
  }

  function updateHeaderState(st) {
    const label = st.startsWith("approving") ? "approving" : st;
    dom.headerStateBadge.textContent = label;
    dom.headerStateBadge.className = `pill pill-state state-${label}`;
  }

  function updateFooterUsage(usage) {
    if (!usage) return;
    const total = usage.total_tokens || 0;
    dom.footerTokens.textContent = `tokens: ${formatCompactNum(total)} (in ${formatCompactNum(usage.prompt_tokens)} / out ${formatCompactNum(usage.completion_tokens)})`;
    if (latestConfig?.context_window) {
      const pct = Math.min(
        100,
        Math.round((total / latestConfig.context_window) * 100)
      );
      dom.footerContext.textContent = `ctx: ${formatCompactNum(total)}/${formatCompactNum(latestConfig.context_window)} (${pct}%)`;
    }
  }

  function resetFooter() {
    latestConfig = null;
    dom.footerModel.textContent = "—";
    dom.footerPolicy.textContent = "—";
    dom.footerReasoning.textContent = "—";
    dom.footerTokens.textContent = "tokens: 0";
    dom.footerContext.textContent = "ctx: 0%";
    dom.footerCwd.textContent = "—";
    dom.footerCwd.title = "";
  }

  async function refreshMeta() {
    if (!sessionId) {
      resetFooter();
      return null;
    }
    try {
      const [cfg, stats] = await Promise.all([
        api.getConfig(sessionId),
        api.getSessionStats(sessionId),
      ]);
      latestConfig = cfg;
      dom.footerModel.textContent = cfg.model || "—";
      dom.footerPolicy.textContent = cfg.approval || "—";
      dom.footerReasoning.textContent = cfg.reasoning || "—";
      dom.footerCwd.textContent = cfg.cwd || "—";
      dom.footerCwd.title = cfg.cwd || "";
      if (stats?.token_usage) updateFooterUsage(stats.token_usage);
      return { cfg, stats };
    } catch {
      // ignore if fake session (400 on /config)
      return null;
    }
  }

  function replayConversationHistory(messages = []) {
    if (!Array.isArray(messages) || !messages.length) return;
    const toolByCallId = new Map();
    for (const m of messages) {
      if (m?.role === "tool" && m.tool_call_id) {
        toolByCallId.set(m.tool_call_id, m.content || "");
      }
    }

    const boxWidth = Math.max(40, Math.min((terminal?.term?.cols || 88) - 4, 108));
    for (const m of messages) {
      if (!m || m.role === "system" || m.role === "tool") continue;
      if (m.role === "user") {
        terminal.writeln("");
        terminal.writeln(`${C.coral("❯")} ${C.warmWhite(m.content || "")}`);
      } else if (m.role === "assistant") {
        const content = String(m.content || "").replace(/^[\r\n]+/, "");
        if (content.trim()) {
          terminal.writeln("");
          terminal.writeln(C.coral("  ✦") + C.faint(" assistant"));
          const md = new StreamingMarkdownRenderer((s) => terminal.write(s), "  ");
          md.push(content);
          md.finish();
        }
        const toolCalls = Array.isArray(m.tool_calls) ? m.tool_calls : [];
        for (const tc of toolCalls) {
          const fn = tc?.function || {};
          const fnName = fn.name || "?";
          let argsObj = {};
          try {
            argsObj =
              typeof fn.arguments === "string"
                ? JSON.parse(fn.arguments || "{}")
                : fn.arguments || {};
          } catch {
            argsObj = {};
          }
          const rawOut = String(toolByCallId.get(tc.id) || "");
          const isErr =
            rawOut.startsWith("Error:") ||
            rawOut.startsWith("Tool execution failed");
          const box = renderToolResultBox(
            {
              call_id: tc.id || "",
              name: fnName,
              params: formatToolParams(fnName, argsObj),
              args: argsObj,
              success: !isErr,
              output: isErr ? "" : rawOut,
              error: isErr ? rawOut : "",
            },
            { maxWidth: boxWidth }
          );
          terminal.writeln("");
          terminal.writeln(box);
        }
      }
    }
  }

  async function switchSession(
    nextSid,
    { mode = "switch", renderPromptAfter = false, initialMessages = null } = {}
  ) {
    activeAbort?.abort();
    renderer.resetTurn();
    terminal.resetScreen();
    resetFooter();
    setSessionId(nextSid);
    panels?.syncSessionOutputs(nextSid);

    const meta = await refreshMeta();
    await panels?.refreshAll();

    const themeSpec = THEMES[activeThemeKey];
    if (mode === "new" || mode === "new-fake" || mode === "deleted") {
      terminal.renderWelcome({
        title: "Agentic Coding",
        model: meta?.cfg?.model || (mode === "new-fake" ? "fake-agent" : "configured on server"),
        approval: meta?.cfg?.approval || "on-request",
        themeName: themeSpec.name,
        themeKey: themeSpec.key,
        cwd: meta?.cfg?.cwd || "backend",
      });
      if (nextSid) {
        terminal.writeln(
          `  ${C.green("✓")} ${mode === "new-fake" ? "New fake session" : "New session"}: ${C.cyan(nextSid)}`
        );
      } else {
        terminal.writeln(`  ${C.muted("Session closed. Ready for a new conversation.")}`);
      }
    } else if (nextSid) {
      let messages = Array.isArray(initialMessages) ? initialMessages : null;
      if (!messages) {
        try {
          const hist = await api.getSessionMessages(nextSid);
          messages = hist?.messages || [];
        } catch {
          messages = [];
        }
      }
      const turns = meta?.stats?.turn_count ?? 0;
      const msgs = meta?.stats?.message_count ?? messages.length;
      const verb = mode === "resume" ? "Resumed" : "Switched to";
      terminal.writeln("");
      terminal.writeln(
        `  ${C.green("✓")} ${verb} session ${C.cyan(nextSid)} ${C.faint(`(${turns} turns, ${msgs} messages)`)}`
      );
      replayConversationHistory(messages);
    }

    if (renderPromptAfter && terminal.state === "idle") {
      terminal.writeln("");
      terminal.renderPrompt();
    }
  }

  async function ensureSession() {
    if (sessionId) return sessionId;
    const res = await api.createSession(false);
    setSessionId(res.session_id);
    await refreshMeta();
    await panels?.refreshAll();
    return sessionId;
  }

  function renderCmdHints(input) {
    const suggestions = getCommandSuggestions(input);
    if (!suggestions.length) {
      dom.cmdHints.classList.add("hidden");
      dom.cmdHints.innerHTML = "";
      return;
    }
    dom.cmdHints.classList.remove("hidden");
    dom.cmdHints.innerHTML = suggestions
      .slice(0, 6)
      .map(
        (c) =>
          `<button class="cmd-hint-chip" data-cmd="${c.name}"><strong>${c.name}</strong> ${c.args ? `<span>${c.args}</span>` : ""}</button>`
      )
      .join("");
  }

  const renderer = new EventRenderer(
    {
      write: (s) => terminal.write(s),
      writeln: (s) => terminal.writeln(s),
      get cols() {
        return terminal?.term?.cols || 88;
      },
    },
    {
      onBeforePrint: () => terminal.stopSpinner(),
      onToolStart: ({ name, params }) => {
        terminal.startSpinner(params ? `${name}(${params})` : name);
      },
      onToolOutput: (item) => {
        panels?.addToolOutput(item);
      },
      onUsage: (u) => updateFooterUsage(u),
    }
  );

  async function handleUserSubmit(rawText, { echo = true } = {}) {
    const parsed = parseSlashCommand(rawText);
    if (parsed) {
      if (echo) {
        terminal.writeln(`${CR}${CLEAR_LINE}${C.coral("❯")} ${C.cyan(rawText)}`);
      }
      terminal.setState("streaming");
      try {
        await executeSlashCommand(parsed, {
          api,
          term: terminal,
          getSessionId: () => sessionId,
          setSessionId,
          ensureSession,
          refreshMeta,
          refreshPanels: () => panels?.refreshAll(),
          recordCheckpoint: (id) => panels?.recordCheckpoint(id),
          getThemeKey: () => activeThemeKey,
          setTheme: (k) => applyActiveTheme(k, true),
          switchSession: (id, opts) => switchSession(id, { ...opts, renderPromptAfter: false }),
        });
      } catch (err) {
        terminal.writeln("  " + C.redBright("⚠") + " " + C.red(err.message || String(err)));
      } finally {
        terminal.setState("idle");
        terminal.writeln("");
        terminal.renderPrompt();
      }
      return;
    }

    terminal.setState("streaming");
    if (echo) {
      terminal.writeln(`${CR}${CLEAR_LINE}${C.coral("❯")} ${C.warmWhite(rawText)}`);
    }
    terminal.startSpinner("Thinking");
    renderer.resetTurn();
    activeAbort = new AbortController();

    try {
      const sid = await ensureSession();
      for await (const ev of api.streamChat(sid, rawText, {
        signal: activeAbort.signal,
      })) {
        if (ev.event === "APPROVAL_REQUEST") {
          terminal.stopSpinner();
          terminal.renderApprovalPanel(ev.data);
          await terminal.waitForApproval(ev.data);
          terminal.startSpinner("Running tool");
          continue;
        }
        renderer.render(ev.event, ev.data);
        if (ev.event === "TOOL_CALL_COMPLETE") {
          terminal.startSpinner("Thinking");
        }
      }
    } catch (err) {
      terminal.stopSpinner();
      if (err?.name === "AbortError") {
        terminal.writeln("  " + C.amber("■ Stream aborted"));
      } else {
        terminal.writeln(
          "  " + C.redBright("⚠") + " " + C.red(err.message || String(err))
        );
      }
    } finally {
      activeAbort = null;
      terminal.stopSpinner();
      renderer.resetTurn();
      terminal.setState("idle");
      terminal.writeln("");
      terminal.renderPrompt();
      await refreshMeta();
    }
  }

  terminal = new TerminalController({
    containerEl: document.getElementById("terminal"),
    onSubmit: handleUserSubmit,
    onCancel: () => activeAbort?.abort(),
    onTabComplete: (buf) => completeSlashCommand(buf),
    onInputChange: renderCmdHints,
    onStateChange: updateHeaderState,
    onApprovalPrompt: (data) => {
      if (!data) {
        dom.approvalBar.classList.add("hidden");
      } else {
        dom.approvalBarDesc.textContent = `${data.name}: ${data.command || data.description || ""}`;
        dom.approvalBar.classList.remove("hidden");
      }
    },
    onApprovalResolve: (approvalId, approved, comment) =>
      api.approveAction(sessionId, approvalId, approved, comment),
  });

  // Wire command hint chips & approval quick buttons
  dom.cmdHints.addEventListener("click", (e) => {
    const chip = e.target.closest(".cmd-hint-chip");
    if (!chip) return;
    const cmd = chip.dataset.cmd;
    terminal.editor.setText(cmd + " ");
    terminal.renderPrompt();
    terminal.focus();
  });

  dom.btnApproveYes.addEventListener("click", () => {
    terminal.submitQuickApproval(true, "");
    terminal.focus();
  });
  dom.btnApproveNo.addEventListener("click", () => {
    terminal.submitQuickApproval(false, "");
    terminal.focus();
  });

  dom.btnSidebarToggle.addEventListener("click", () => {
    dom.sidebar.classList.toggle("collapsed");
    setTimeout(() => terminal.fit(), 20);
  });

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.key.toLowerCase() === "b") {
      e.preventDefault();
      dom.sidebar.classList.toggle("collapsed");
      setTimeout(() => terminal.fit(), 20);
    }
  });

  dom.btnSessionPill.addEventListener("click", () => {
    if (sessionId && navigator.clipboard) {
      navigator.clipboard.writeText(sessionId).catch(() => {});
    }
  });

  // Topbar quick actions (run matching slash commands cleanly)
  dom.btnNew.addEventListener("click", () => {
    if (terminal.state === "idle") handleUserSubmit("/new");
  });
  dom.btnSave.addEventListener("click", () => {
    if (terminal.state === "idle") handleUserSubmit("/save");
  });
  dom.btnCheckpoint.addEventListener("click", () => {
    if (terminal.state === "idle") handleUserSubmit("/checkpoint");
  });
  dom.btnClear.addEventListener("click", () => {
    if (terminal.state === "idle") handleUserSubmit("/clear");
  });

  const initialTheme = applyActiveTheme(activeThemeKey, false);
  terminal.renderWelcome({
    title: "Agentic Coding",
    model: "configured on server",
    approval: "on-request",
    themeName: initialTheme.name,
    themeKey: initialTheme.key,
    cwd: "backend",
  });
  terminal.renderPrompt();
  terminal.focus();

  panels = new PanelsController({
    api,
    getSessionId: () => sessionId,
    setSessionId,
    ensureSession,
    refreshMeta,
    getThemeKey: () => activeThemeKey,
    setTheme: (k) => applyActiveTheme(k, true),
    onSessionChange: (id, opts) => switchSession(id, { ...opts, renderPromptAfter: true }),
    termLog: (msg) => {
      terminal.writeln("\r\n" + msg);
      if (terminal.state === "idle") terminal.renderPrompt();
    },
  });
  panels.refreshAll();
}
