import test from "node:test";
import assert from "node:assert/strict";

import { InputLineEditor, TerminalController } from "../frontend/js/terminal.js";
import {
  COMMANDS,
  parseSlashCommand,
  getCommandSuggestions,
  completeSlashCommand,
  executeSlashCommand,
} from "../frontend/js/commands.js";
import { EventRenderer, formatToolParams } from "../frontend/app.js";
import {
  renderToolStartBox,
  renderToolResultBox,
  guessLanguage,
  highlightCodeLine,
  visibleWidth,
} from "../frontend/js/ansi.js";

const stripAnsi = (s) => s.replace(/\x1b\[[0-9;]*m/g, "");

function makeMockStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
  };
}

function makeMockTerm() {
  let onDataCb = null;
  const written = [];
  let cleared = 0;
  return {
    written,
    get cleared() {
      return cleared;
    },
    text() {
      return stripAnsi(written.join(""));
    },
    onData(cb) {
      onDataCb = cb;
    },
    emitData(d) {
      onDataCb?.(d);
    },
    write(s) {
      written.push(s);
    },
    clear() {
      cleared += 1;
    },
    focus() {},
  };
}

test("InputLineEditor supports cursor editing, paste normalization, and persistent history", () => {
  const storage = makeMockStorage();
  const ed = new InputLineEditor(storage);
  ed.insert("hello world");
  ed.moveHome();
  ed.moveRight();
  ed.insert("!");
  assert.equal(ed.buffer, "h!ello world");

  ed.moveEnd();
  ed.deleteWordBackward();
  assert.equal(ed.buffer, "h!ello ");

  ed.clear();
  ed.insert("line1\r\nline2");
  assert.equal(ed.buffer, "line1 line2");

  ed.pushHistory("/stats");
  ed.pushHistory("/tools");
  ed.pushHistory("/tools"); // duplicate ignored

  const ed2 = new InputLineEditor(storage);
  assert.deepEqual(ed2.history, ["/stats", "/tools"]);
  ed2.insert("draft");
  assert.equal(ed2.historyUp(), true);
  assert.equal(ed2.buffer, "/tools");
  assert.equal(ed2.historyUp(), true);
  assert.equal(ed2.buffer, "/stats");
  assert.equal(ed2.historyDown(), true);
  assert.equal(ed2.buffer, "/tools");
  assert.equal(ed2.historyDown(), true);
  assert.equal(ed2.buffer, "draft");
});

test("TerminalController handles Tab completion, Ctrl+C cancel, Ctrl+L, and inline approvals", async () => {
  const term = makeMockTerm();
  const submitted = [];
  const resolved = [];
  let cancelled = 0;

  const ctrl = new TerminalController({
    term,
    storage: makeMockStorage(),
    onSubmit: (msg) => submitted.push(msg),
    onCancel: () => {
      cancelled += 1;
    },
    onTabComplete: (buf) => completeSlashCommand(buf),
    onApprovalResolve: async (id, approved, comment) => {
      resolved.push({ id, approved, comment });
    },
  });

  // Tab-complete `/st` -> `/stats` and submit (echo=false so prompt isn't duplicated)
  let lastMeta = null;
  const ctrl2 = new TerminalController({
    term,
    storage: makeMockStorage(),
    onSubmit: (msg, meta) => {
      submitted.push(msg);
      lastMeta = meta;
    },
    onTabComplete: (buf) => completeSlashCommand(buf),
  });
  ctrl2.handleRawData("/st");
  ctrl2.handleRawData("\t");
  assert.equal(ctrl2.editor.buffer, "/stats");
  ctrl2.handleRawData("\r");
  assert.deepEqual(submitted, ["/stats"]);
  assert.deepEqual(lastMeta, { echo: false });
  const promptMatches = term.text().match(/❯ \/stats/g) || [];
  assert.equal(promptMatches.length, 1, "prompt must appear only once on Enter");

  // Ctrl+C while streaming calls onCancel
  ctrl.setState("streaming");
  ctrl.handleRawData("\x03");
  assert.equal(cancelled, 1);

  // Ctrl+L while idle clears screen
  ctrl.setState("idle");
  ctrl.handleRawData("\x0c");
  assert.equal(term.cleared, 1);

  // Inline approval: y -> comment -> Enter
  const approvalPromise = ctrl.waitForApproval({
    approval_id: "appr-1",
    name: "shell",
    command: "ls",
  });
  assert.equal(ctrl.state, "approving_yn");
  ctrl.handleRawData("y\r");
  assert.equal(ctrl.state, "approving_comment");
  ctrl.handleRawData("looks safe\r");
  const res = await approvalPromise;
  assert.deepEqual(res, { approved: true, comment: "looks safe" });
  assert.deepEqual(resolved, [{ id: "appr-1", approved: true, comment: "looks safe" }]);

  // Quick reject
  const p2 = ctrl.waitForApproval({ approval_id: "appr-2", name: "shell" });
  await ctrl.submitQuickApproval(false, "no");
  const r2 = await p2;
  assert.deepEqual(r2, { approved: false, comment: "no" });
  ctrl.stopSpinner();
});

test("commands.js parses, suggests, and completes slash commands", () => {
  assert.equal(parseSlashCommand("hello world"), null);
  assert.deepEqual(parseSlashCommand("  /resume  abc-123  "), {
    cmd: "/resume",
    args: ["abc-123"],
    rawArgs: "abc-123",
  });
  assert.ok(COMMANDS.length >= 15);
  assert.deepEqual(
    getCommandSuggestions("/re").map((c) => c.name),
    ["/resume", "/restore", "/reasoning"]
  );
  assert.equal(completeSlashCommand("/re"), "/re");
  assert.equal(completeSlashCommand("/res"), "/res");
  assert.equal(completeSlashCommand("/rest"), "/restore ");
  assert.equal(completeSlashCommand("/che"), "/checkpoint");
  assert.equal(completeSlashCommand("/mod"), "/model ");
});

test("executeSlashCommand covers all 15 terminal commands against API", async () => {
  const apiCalls = [];
  let sid = "sess-1";
  const recordedCheckpoints = [];
  let metaRefreshed = 0;
  let panelsRefreshed = 0;
  const term = makeMockTerm();
  const fakeCtrl = {
    term,
    writeln: (s = "") => term.write(s + "\n"),
  };

  const mockApi = {
    createSession: async (fake) => {
      apiCalls.push(["createSession", fake]);
      return { session_id: fake ? "fake-1" : "real-2" };
    },
    clearSession: async (id) => {
      apiCalls.push(["clearSession", id]);
      return { status: "cleared" };
    },
    getSessionStats: async (id) => {
      apiCalls.push(["getSessionStats", id]);
      return {
        session_id: id,
        turn_count: 3,
        message_count: 7,
        tools_count: 15,
        mcp_servers: 1,
        token_usage: { prompt_tokens: 100, completion_tokens: 50, total_tokens: 150 },
      };
    },
    getSessionMcp: async (id) => {
      apiCalls.push(["getSessionMcp", id]);
      return { servers: [{ name: "ddg", status: "connected", tools: 2 }] };
    },
    listTools: async (id) => {
      apiCalls.push(["listTools", id]);
      return {
        tools: [
          { name: "read_file", kind: "READ", description: "Read a file" },
          { name: "shell", kind: "SHELL", description: "Run shell" },
        ],
      };
    },
    saveSession: async (id) => {
      apiCalls.push(["saveSession", id]);
      return { status: "saved" };
    },
    listSessions: async () => ({ sessions: [{ session_id: sid, state: "idle" }] }),
    listSavedSessions: async () => ({
      sessions: [{ session_id: "old-1", turn_count: 2, updated_at: "2026-12-06" }],
    }),
    resumeSession: async (id) => {
      apiCalls.push(["resumeSession", id]);
      return { session_id: id };
    },
    createCheckpoint: async (id) => {
      apiCalls.push(["createCheckpoint", id]);
      return { checkpoint_id: "cp-99" };
    },
    restoreCheckpoint: async (id, cp) => {
      apiCalls.push(["restoreCheckpoint", id, cp]);
      return { checkpoint_id: cp };
    },
    getConfig: async (id) => {
      apiCalls.push(["getConfig", id]);
      return {
        model: "m1",
        approval: "on-request",
        reasoning: "low",
        temperature: 0.6,
        context_window: 204800,
        max_turns: 100,
        cwd: "/work",
        mcp_servers: ["ddg"],
      };
    },
    patchConfig: async (id, patch) => {
      apiCalls.push(["patchConfig", id, patch]);
      return { status: "ok", updated: patch };
    },
  };

  const switchedThemes = [];
  const ctx = {
    api: mockApi,
    term: fakeCtrl,
    getSessionId: () => sid,
    setSessionId: (next) => {
      sid = next;
    },
    ensureSession: async () => sid,
    refreshMeta: async () => {
      metaRefreshed += 1;
    },
    refreshPanels: async () => {
      panelsRefreshed += 1;
    },
    recordCheckpoint: (cp) => recordedCheckpoints.push(cp),
    getThemeKey: () => "tokyo-night",
    setTheme: (k) => switchedThemes.push(k),
  };

  for (const line of [
    "/help",
    "/theme",
    "/themes",
    "/theme 2",
    "/theme badtheme",
    "/new fake",
    "/clear",
    "/stats",
    "/mcp",
    "/tools shell",
    "/save",
    "/sessions",
    "/resume old-1",
    "/checkpoint",
    "/restore cp-99",
    "/model openai/gpt-4o",
    "/approval yolo",
    "/reasoning high",
    "/config",
    "/unknowncmd",
  ]) {
    await executeSlashCommand(parseSlashCommand(line), ctx);
  }

  assert.deepEqual(switchedThemes, ["catppuccin-mocha"]);
  assert.ok(term.text().includes("Themes · Active: Tokyo Night"));
  assert.ok(term.text().includes("Available themes: tokyo-night, catppuccin-mocha"));
  assert.ok(term.text().includes("Tokyo Night (tokyo-night)"));

  assert.equal(sid, "old-1");
  assert.deepEqual(recordedCheckpoints, ["cp-99"]);
  assert.ok(metaRefreshed >= 6);
  assert.ok(panelsRefreshed >= 5);
  assert.ok(apiCalls.some((c) => c[0] === "createSession" && c[1] === true));
  assert.ok(apiCalls.some((c) => c[0] === "patchConfig" && c[2].model === "openai/gpt-4o"));
  assert.ok(apiCalls.some((c) => c[0] === "patchConfig" && c[2].approval === "yolo"));
  assert.ok(apiCalls.some((c) => c[0] === "patchConfig" && c[2].reasoning === "high"));
  assert.ok(term.text().includes("Unknown command: /unknowncmd"));
  assert.ok(term.text().includes("Available Commands"));
});

test("EventRenderer caches tool args, renders diffs, and extracts usage", () => {
  const term = makeMockTerm();
  const starts = [];
  const outputs = [];
  const usages = [];
  const beforePrints = [];
  const renderer = new EventRenderer(
    {
      write: (s) => term.write(s),
      writeln: (s) => term.write(s + "\r\n"),
    },
    {
      onBeforePrint: (kind) => beforePrints.push(kind),
      onToolStart: (s) => starts.push(s),
      onToolOutput: (o) => outputs.push(o),
      onUsage: (u) => usages.push(u),
    }
  );

  // AGENT_START, empty/whitespace TEXT_DELTA, and AGENT_USAGE must NOT stop spinner prematurely
  renderer.render("AGENT_START", { message: "hi" });
  renderer.render("TEXT_DELTA", { content: "" });
  renderer.render("TEXT_DELTA", { content: "\n  " });
  renderer.render("AGENT_USAGE", { usage: "prompt_tokens = 2, completion_tokens = 0, total_tokens = 2" });
  assert.equal(beforePrints.length, 0, "spinner must remain active until visible text/tool prints");

  renderer.render("TEXT_DELTA", { content: "Checking **file** and *ital" });
  assert.deepEqual(beforePrints, ["text"]);
  renderer.render("TEXT_DELTA", { content: "ics*.\n" });
  renderer.render("TOOL_CALL_START", {
    call_id: "c1",
    name: "edit_file",
    arguments: { path: "app.js" },
  });
  renderer.render("TOOL_CALL_COMPLETE", {
    call_id: "c1",
    name: "edit_file",
    success: true,
    output: "Edited",
    diff: "--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-old\n+new\n",
  });
  renderer.render("TEXT_DELTA", { content: "Done." });
  renderer.render("TEXT_COMPLETE", {
    content: "Done.",
    usage: "prompt_tokens = 10, completion_tokens = 5, total_tokens = 15",
  });

  const plain = term.text();
  assert.ok(plain.includes("✦ assistant"));
  assert.ok(plain.includes("Checking file and italics."));
  assert.ok(plain.includes("● running"));
  assert.ok(plain.includes("✓ done"));
  assert.ok(plain.includes("[c1]"));
  assert.ok(plain.includes("▸ edit_file · app.js"));
  assert.ok(plain.includes("-old"));
  assert.ok(plain.includes("+new"));
  assert.equal(starts.length, 1);
  assert.equal(starts[0].params, "app.js");
  assert.equal(outputs.length, 1);
  assert.deepEqual(outputs[0].args, { path: "app.js" });
  assert.equal(usages.length, 2);
  assert.equal(usages[0].total_tokens, 2);
  assert.equal(usages[1].total_tokens, 15);
  assert.equal(formatToolParams("shell", { command: "echo hi" }), "echo hi");
  assert.equal(formatToolParams("Sandbox_execute_code", { code: "print(1)\nprint(2)" }), "print(1)");
  assert.equal(formatToolParams("subagent_codebase_investigator", { goal: "Audit" }), "Audit");
});

test("EventRenderer keeps uniform single-blank-line spacing and strips leading newlines", () => {
  const term = makeMockTerm();
  const io = {
    write: (s) => term.write(s),
    writeln: (s) => term.write(s + "\r\n"),
  };
  const renderer = new EventRenderer(io);
  io.writeln("❯ hello");
  renderer.render("TEXT_DELTA", { content: "\n\nHi there" });
  renderer.render("TEXT_COMPLETE", { content: "Hi there" });
  const plain = stripAnsi(term.text()).replace(/\r\n/g, "\n");
  assert.equal(plain, "❯ hello\n\n  ✦ assistant\n  Hi there\n");
});

test("renderToolResultBox renders aligned Rich-style boxes for list_dir, read_file, grep, glob, shell, and errors", () => {
  const assertAlignedBox = (boxStr, expectedWidth = 72) => {
    const lines = boxStr.split("\r\n");
    assert.ok(lines.length >= 3);
    assert.ok(stripAnsi(lines[0]).startsWith("  ╭─ "));
    assert.ok(stripAnsi(lines[lines.length - 1]).startsWith("  ╰─"));
    for (const line of lines) {
      assert.equal(
        visibleWidth(line),
        expectedWidth + 2, // 2-space left indent + boxWidth
        `misaligned box line: ${stripAnsi(line)}`
      );
    }
  };

  // list_dir
  const dirBox = renderToolResultBox(
    {
      name: "list_dir",
      params: ".",
      success: true,
      output: "backend/\nfrontend/\nREADME.md\nrun.py",
      metadata: { path: ".", entries: 4 },
      duration: "0.1s",
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(dirBox, 72);
  const plainDir = stripAnsi(dirBox);
  assert.ok(plainDir.includes("4 entries (2 dirs, 2 files)"));
  assert.ok(plainDir.includes("▸ backend/"));
  assert.ok(plainDir.includes("· run.py"));
  assert.ok(plainDir.includes("✓ done"));

  // read_file
  const readBox = renderToolResultBox(
    {
      call_id: "rf12345678",
      name: "read_file",
      params: "run.py",
      success: true,
      output: "Showing lines 1-2 of 34\n\n     1|import os\n     2|print('hello world from a very long line that should wrap inside the rich box cleanly without breaking borders')",
      metadata: { path: "run.py", total_lines: 34, shown_start: 1, shown_end: 2 },
      duration: "0.1s",
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(readBox, 72);
  const plainRead = stripAnsi(readBox);
  assert.ok(plainRead.includes("▸ read_file · run.py"));
  assert.ok(plainRead.includes("[rf123456] 0.1s"));
  assert.ok(plainRead.includes("lines 1-2 of 34"));
  assert.ok(plainRead.includes("1 │ import os"));
  assert.ok(plainRead.includes("✓ done"));
  assert.ok(readBox.includes("\x1b[38;2;"), "read_file should include syntax-highlighting ANSI colors");

  // grep & glob
  const grepBox = renderToolResultBox(
    {
      name: "grep",
      params: "FastAPI in backend",
      success: true,
      output: "=== backend/main.py ===\n16:from fastapi import FastAPI",
      metadata: { matches: 1, files_searched: 10 },
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(grepBox, 72);
  assert.ok(stripAnsi(grepBox).includes("=== backend/main.py ==="));

  const globBox = renderToolResultBox(
    {
      name: "glob",
      params: "*.py",
      success: true,
      output: "run.py\n_test_run.py",
      metadata: { matches: 2 },
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(globBox, 72);
  assert.ok(stripAnsi(globBox).includes("▸ 2 matches"));

  // shell with exit_code=0, exit_code=1 (stdout+stderr), stray \r/ANSI, and empty output
  const shellBox = renderToolResultBox(
    {
      name: "shell",
      params: "echo hi",
      args: { command: "echo hi" },
      success: true,
      output: "hi",
      exit_code: 0,
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(shellBox, 72);
  const plainShellOk = stripAnsi(shellBox);
  assert.ok(plainShellOk.includes("exit 0"));
  assert.ok(plainShellOk.includes("$ echo hi"));
  assert.ok(plainShellOk.includes("exit: 0"));
  assert.ok(plainShellOk.includes("hi"));

  const shellFailBox = renderToolResultBox(
    {
      name: "shell",
      params: "python -c 'bad'",
      args: { command: "python -c 'bad'\necho done", cwd: "backend" },
      success: false,
      output: "stdout line\r\n\x1b[31mcolorized\x1b[0m\r\n--- stderr ---\r\nsome error\r\nExit code: 1",
      error: "some error",
      exit_code: 1,
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(shellFailBox, 72);
  const plainShellFail = stripAnsi(shellFailBox);
  assert.ok(plainShellFail.includes("exit 1"));
  assert.ok(plainShellFail.includes("$ python -c 'bad' echo done"));
  assert.ok(plainShellFail.includes("cwd: backend"));
  assert.ok(plainShellFail.includes("stdout line"));
  assert.ok(plainShellFail.includes("colorized"));
  assert.ok(plainShellFail.includes("─── stderr ───"));
  assert.ok(plainShellFail.includes("some error"));
  assert.ok(!plainShellFail.includes("Exit code: 1"), "duplicate trailing exit code should be stripped");

  const shellEmptyBox = renderToolResultBox(
    {
      name: "shell",
      params: "true",
      args: { command: "true" },
      success: true,
      output: "",
      exit_code: 0,
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(shellEmptyBox, 72);
  assert.ok(stripAnsi(shellEmptyBox).includes("(no output)"));

  const errBox = renderToolResultBox(
    {
      name: "read_file",
      params: "missing.py",
      success: false,
      error: "File not found: missing.py",
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(errBox, 72);
  const plainErr = stripAnsi(errBox);
  assert.ok(plainErr.includes("File not found: missing.py"));
  assert.ok(plainErr.includes("✗ failed"));

  // Sandbox_execute_code
  const sandboxBox = renderToolResultBox(
    {
      name: "Sandbox_execute_code",
      args: { code: "print(2 + 2)", timeout_seconds: 10, allow_net: false, memory_limit_mb: 128 },
      success: true,
      output: "Output CodeExecutionResult(status='success', stdout='4\\n', stderr='', result=None)",
      duration: "0.4s",
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(sandboxBox, 72);
  const plainSandbox = stripAnsi(sandboxBox);
  assert.ok(plainSandbox.includes("timeout 10s · mem 128MB · net off"));
  assert.ok(plainSandbox.includes("› print(2 + 2)"));
  assert.ok(plainSandbox.includes("stdout: 4"));

  // subagent_*
  const subBox = renderToolResultBox(
    {
      name: "subagent_codebase_investigator",
      args: { goal: "Inspect routes" },
      success: true,
      output:
        "Sub-agent 'codebase_investigator' completed. \n" +
        "        Termination: goal\n" +
        "        Tools called: read_file, grep\n\n" +
        "        Result:\n" +
        "        - Found **chat.py** and `sessions.py`\n",
      duration: "1.2s",
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(subBox, 72);
  const plainSub = stripAnsi(subBox);
  assert.ok(plainSub.includes("subagent · codebase_investigator"));
  assert.ok(plainSub.includes("status: goal · tools: read_file, grep"));
  assert.ok(plainSub.includes("• Found chat.py and sessions.py"));

  // Long title still aligns cleanly
  const longTitleBox = renderToolResultBox(
    {
      name: "read_file",
      params: "a/very/deeply/nested/folder/structure/that/exceeds/the/box/width/file.py",
      success: true,
      output: "     1|x = 1",
      metadata: { path: "a/very/deeply/nested/folder/structure/that/exceeds/the/box/width/file.py" },
    },
    { maxWidth: 56 }
  );
  assertAlignedBox(longTitleBox, 56);

  // web_search, web_fetch, todos, memory, and truncated warning
  const wsBox = renderToolResultBox(
    {
      call_id: "ws11",
      name: "web_search",
      args: { query: "fastapi sse" },
      success: true,
      output: "1. FastAPI Docs\nhttps://fastapi.tiangolo.com",
      metadata: { results: 1 },
      truncated: true,
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(wsBox, 72);
  const plainWs = stripAnsi(wsBox);
  assert.ok(plainWs.includes('▸ "fastapi sse"  |  1 results'));
  assert.ok(plainWs.includes("⚠ output truncated"));

  // Tabs inside body lines must expand cleanly and never misalign borders
  const tabBox = renderToolResultBox(
    {
      call_id: "tb1",
      name: "read_file",
      params: "Makefile",
      success: true,
      output: "     1|all:\n     2|\techo\thello",
      metadata: { path: "Makefile", total_lines: 2, shown_start: 1, shown_end: 2 },
      truncated: true,
    },
    { maxWidth: 68 }
  );
  assertAlignedBox(tabBox, 68);
  assert.ok(!tabBox.includes("\t"), "literal tabs inside boxes must be expanded");

  const wfBox = renderToolResultBox(
    {
      call_id: "wf22",
      name: "web_fetch",
      args: { url: "https://example.com" },
      success: true,
      output: "Hello example",
      metadata: { status_code: 200, bytes: 13 },
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(wfBox, 72);
  assert.ok(stripAnsi(wfBox).includes("HTTP 200  |  13 bytes  |  https://example.com"));

  const todoBox = renderToolResultBox(
    {
      name: "todos",
      args: { action: "list" },
      success: true,
      output: "[x] Write tests\n[-] Verify UI",
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(todoBox, 72);
  assert.ok(stripAnsi(todoBox).includes("▸ list"));

  const memBox = renderToolResultBox(
    {
      name: "memory",
      args: { action: "get", key: "style" },
      success: true,
      output: "concise",
      metadata: { found: true },
    },
    { maxWidth: 72 }
  );
  assertAlignedBox(memBox, 72);
  assert.ok(stripAnsi(memBox).includes("▸ get  |  style  |  ✓ found"));
});

test("renderToolStartBox renders ordered args, byte/line summaries, running footer, and exact box widths", () => {
  const assertStartAligned = (boxStr, expectedWidth = 72) => {
    const lines = boxStr.split("\r\n");
    assert.ok(lines.length >= 3);
    assert.ok(stripAnsi(lines[0]).startsWith("  ╭─ "));
    assert.ok(stripAnsi(lines[lines.length - 1]).startsWith("  ╰─"));
    assert.ok(stripAnsi(lines[lines.length - 1]).includes("● running"));
    for (const line of lines) {
      assert.equal(visibleWidth(line), expectedWidth + 2, `misaligned start box: ${stripAnsi(line)}`);
    }
  };

  const rfStart = renderToolStartBox(
    { call_id: "abcdef123456", name: "read_file", arguments: { limit: 10, path: "backend/agent.py", offset: 1 } },
    { maxWidth: 72 }
  );
  assertStartAligned(rfStart, 72);
  const rfPlain = stripAnsi(rfStart);
  assert.ok(rfPlain.includes("▸ read_file"));
  assert.ok(rfPlain.includes("[abcdef12]"));
  assert.ok(rfPlain.indexOf("path") < rfPlain.indexOf("offset"));
  assert.ok(rfPlain.indexOf("offset") < rfPlain.indexOf("limit"));

  const wfStart = renderToolStartBox(
    { call_id: "w1", name: "write_file", arguments: { path: "a.py", content: "a = 1\nb = 2" } },
    { maxWidth: 72 }
  );
  assertStartAligned(wfStart, 72);
  assert.ok(stripAnsi(wfStart).includes("<2 lines | 11 bytes>"));

  const shStart = renderToolStartBox(
    { call_id: "s1", name: "shell", arguments: { command: "pytest -q" } },
    { maxWidth: 72 }
  );
  assertStartAligned(shStart, 72);
  assert.ok(stripAnsi(shStart).includes("▶ shell"));
  assert.ok(stripAnsi(shStart).includes("pytest -q"));

  const emptyStart = renderToolStartBox({ call_id: "e1", name: "todos", arguments: {} }, { maxWidth: 72 });
  assertStartAligned(emptyStart, 72);
  assert.ok(stripAnsi(emptyStart).includes("(no arguments)"));

  // Syntax helper integrity
  assert.equal(guessLanguage("backend/app.py"), "python");
  assert.equal(guessLanguage("frontend/app.js"), "javascript");
  assert.equal(guessLanguage("unknown.bin"), "text");
  const sample = 'def greet(name="world"): # hi';
  assert.equal(stripAnsi(highlightCodeLine(sample, "python")), sample);
  assert.ok(highlightCodeLine(sample, "python").includes("\x1b[38;2;"));
});
