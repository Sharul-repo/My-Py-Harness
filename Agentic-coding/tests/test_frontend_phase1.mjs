import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const TESTS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WEB_DIR = path.resolve(TESTS_DIR, "..");

import {
  ApiError,
  healthz,
  createSession,
  listSessions,
  deleteSession,
  clearSession,
  getSessionStats,
  getSessionMcp,
  saveSession,
  listSavedSessions,
  resumeSession,
  createCheckpoint,
  restoreCheckpoint,
  listTools,
  getConfig,
  patchConfig,
  approveAction,
  streamChat,
} from "../frontend/js/api.js";

import {
  StreamingMarkdownRenderer,
  formatInlineMarkdown,
  formatMarkdownLine,
  renderUnifiedDiff,
  parseUsageString,
  BANNER_ART,
  renderWelcomeBanner,
  renderThemesTable,
  visibleWidth,
  C,
} from "../frontend/js/ansi.js";
import {
  listThemes,
  resolveTheme,
  getPreferredThemeKey,
  saveThemePreference,
  applyThemeToDocument,
  THEMES,
} from "../frontend/js/themes.js";

const stripAnsi = (s) => s.replace(/\x1b\[[0-9;]*m/g, "");

test("legacy frontend/gradio directory is removed", () => {
  assert.equal(fs.existsSync(path.resolve(WEB_DIR, "frontend/gradio")), false);
});

test("index.html has V2 shell elements and module entrypoint", () => {
  const html = fs.readFileSync(path.resolve(WEB_DIR, "frontend/index.html"), "utf8");
  assert.match(html, /<script type="module" src="app\.js"><\/script>/);
  for (const id of [
    "topbar",
    "sidebar",
    "terminal",
    "approval-bar",
    "cmd-hints",
    "statusbar",
    "settings-modal",
  ]) {
    assert.ok(html.includes(`id="${id}"`), `missing #${id} in index.html`);
  }
});

test("api.js sends correct HTTP methods, URLs, and bodies (including POST /api/sessions)", async () => {
  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || "GET", body: opts.body || null });
    return new Response(JSON.stringify({ ok: true, session_id: "s-1" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  try {
    await healthz();
    await createSession(false);
    await createSession(true);
    await listSessions();
    await deleteSession("s/1");
    await clearSession("s-1");
    await getSessionStats("s-1");
    await getSessionMcp("s-1");
    await saveSession("s-1");
    await listSavedSessions();
    await resumeSession("s-old");
    await createCheckpoint("s-1");
    await restoreCheckpoint("s-1", "cp-1");
    await listTools("s-1");
    await listTools(null);
    await getConfig("s-1");
    await patchConfig("s-1", { model: "openai/gpt-4o", approval: "yolo", reasoning: "high" });
    await approveAction("s-1", "a-1", true, "ok");

    assert.deepEqual(calls[0], { url: "/healthz", method: "GET", body: null });
    assert.deepEqual(calls[1], { url: "/api/sessions?fake=false", method: "POST", body: null });
    assert.deepEqual(calls[2], { url: "/api/sessions?fake=true", method: "POST", body: null });
    assert.deepEqual(calls[3], { url: "/api/sessions", method: "GET", body: null });
    assert.deepEqual(calls[4], { url: "/api/sessions/s%2F1", method: "DELETE", body: null });
    assert.deepEqual(calls[5], { url: "/api/sessions/s-1/clear", method: "POST", body: null });
    assert.deepEqual(calls[6], { url: "/api/sessions/s-1/stats", method: "GET", body: null });
    assert.deepEqual(calls[7], { url: "/api/sessions/s-1/mcp", method: "GET", body: null });
    assert.deepEqual(calls[8], { url: "/api/sessions/s-1/save", method: "POST", body: null });
    assert.deepEqual(calls[9], { url: "/api/sessions/saved", method: "GET", body: null });
    assert.deepEqual(calls[10], {
      url: "/api/sessions/resume",
      method: "POST",
      body: JSON.stringify({ session_id: "s-old" }),
    });
    assert.deepEqual(calls[11], { url: "/api/sessions/s-1/checkpoint", method: "POST", body: null });
    assert.deepEqual(calls[12], {
      url: "/api/sessions/s-1/restore",
      method: "POST",
      body: JSON.stringify({ checkpoint_id: "cp-1" }),
    });
    assert.deepEqual(calls[13], { url: "/api/tools?session_id=s-1", method: "GET", body: null });
    assert.deepEqual(calls[14], { url: "/api/tools", method: "GET", body: null });
    assert.deepEqual(calls[15], { url: "/api/config?session_id=s-1", method: "GET", body: null });
    assert.deepEqual(calls[16], {
      url: "/api/config?session_id=s-1",
      method: "PATCH",
      body: JSON.stringify({ model: "openai/gpt-4o", approval: "yolo", reasoning: "high" }),
    });
    assert.deepEqual(calls[17], {
      url: "/api/approve",
      method: "POST",
      body: JSON.stringify({ session_id: "s-1", approval_id: "a-1", approved: true, comment: "ok" }),
    });
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("api.js throws ApiError with FastAPI detail on non-2xx", async () => {
  const origFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(JSON.stringify({ detail: "Session not found" }), { status: 404 });
  try {
    await assert.rejects(
      () => getSessionStats("missing"),
      (err) => err instanceof ApiError && err.status === 404 && err.message === "Session not found"
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("streamChat parses split SSE chunks and CRLF frames cleanly", async () => {
  const origFetch = globalThis.fetch;
  const encoder = new TextEncoder();
  const chunks = [
    encoder.encode("event: TEXT_DE"),
    encoder.encode('LTA\r\ndata: {"type":"TEXT_DELTA","content":"hi "}\r\n\r\n'),
    encoder.encode('event: TEXT_COMPLETE\ndata: {"type":"TEXT_COMPLETE","content":"hi "}'),
  ];
  globalThis.fetch = async () =>
    new Response(
      new ReadableStream({
        start(controller) {
          for (const c of chunks) controller.enqueue(c);
          controller.close();
        },
      }),
      { status: 200 }
    );

  try {
    const out = [];
    for await (const ev of streamChat("s-1", "hello")) {
      out.push(ev);
    }
    assert.equal(out.length, 2);
    assert.deepEqual(out[0], { event: "TEXT_DELTA", data: { type: "TEXT_DELTA", content: "hi " } });
    assert.deepEqual(out[1], {
      event: "TEXT_COMPLETE",
      data: { type: "TEXT_COMPLETE", content: "hi " },
    });
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("StreamingMarkdownRenderer handles split tokens, headings, lists, and fenced code blocks", () => {
  const parts = [];
  const renderer = new StreamingMarkdownRenderer((s) => parts.push(s), "  ");
  const sample = [
    "# Title\n",
    "Hello **bo",
    "ld** and `co",
    "de`!\n",
    "- bullet item\n",
    "```py\n",
    "x = 1\n",
    "```\n",
    "Trailing line",
  ];
  for (const chunk of sample) {
    renderer.push(chunk);
  }
  renderer.finish();

  const joined = parts.join("");
  const plain = stripAnsi(joined);
  assert.ok(joined.includes("\x1b[1m"), "bold ANSI code expected");
  assert.ok(joined.includes(C.cyan("code")), "inline code cyan ANSI expected");
  assert.ok(plain.includes("  Title\r\n"));
  assert.ok(plain.includes("  Hello bold and code!\r\n"));
  assert.ok(plain.includes("  • bullet item\r\n"));
  assert.ok(plain.includes("  ┌─ py ─"));
  assert.ok(plain.includes("  │ x = 1\r\n"));
  assert.ok(plain.includes("  └─"));
  assert.ok(plain.includes("  Trailing line\r\n"));
});

test("formatInlineMarkdown preserves markdown inside inline code spans", () => {
  const rendered = stripAnsi(formatInlineMarkdown("Use `**raw**` and **bold**"));
  assert.equal(rendered, "Use **raw** and bold");
  assert.ok(stripAnsi(formatMarkdownLine("> quote")).includes("▎ quote"));
});

test("renderUnifiedDiff colorizes headers, hunks, additions, and deletions", () => {
  const diff = "--- a/foo.py\n+++ b/foo.py\n@@ -1,2 +1,2 @@\n-old\n+new\n ctx\n";
  const out = renderUnifiedDiff(diff);
  assert.ok(out.includes(C.cyan("@@ -1,2 +1,2 @@")));
  assert.ok(out.includes(C.red("-old")));
  assert.ok(out.includes(C.green("+new")));
});

test("themes.js and welcome banner match parent TUI themes and MY-PY HARNESS art", () => {
  assert.equal(listThemes().length, 6);
  assert.equal(resolveTheme("2")?.key, "catppuccin-mocha");
  assert.equal(resolveTheme("nord")?.key, "nord-frost");
  assert.equal(resolveTheme("tokyo-night")?.name, "Tokyo Night");

  const map = new Map();
  const storage = { getItem: (k) => map.get(k) ?? null, setItem: (k, v) => map.set(k, v) };
  assert.equal(getPreferredThemeKey(storage), "tokyo-night");
  saveThemePreference("gruvbox-amber", storage);
  assert.equal(getPreferredThemeKey(storage), "gruvbox-amber");

  const welcome = stripAnsi(
    renderWelcomeBanner({
      title: "Agentic Coding",
      model: "local/Qwen4-35B-A3B",
      approval: "on-request",
      themeName: "Tokyo Night",
      themeKey: "tokyo-night",
      cwd: "backend",
    })
  );
  assert.ok(BANNER_ART.includes("███╗   ███╗"));
  assert.ok(welcome.includes("███╗   ███╗"));
  assert.ok(welcome.includes("Agentic Coding"));
  assert.ok(welcome.includes("local/Qwen4-35B-A3B"));
  assert.ok(welcome.includes("Tokyo Night (tokyo-night)"));

  for (const w of [76, 84, 104]) {
    const rawThemes = renderThemesTable(listThemes(), "tokyo-night", w);
    const themesBox = stripAnsi(rawThemes);
    assert.ok(themesBox.includes("Themes · Active: Tokyo Night"));
    assert.ok(themesBox.includes("catppuccin-mocha"));
    assert.ok(themesBox.includes("retro-phosphor"));
    // Ensure swatch blocks retain truecolor fg+bg ANSI codes at every width
    const swatchRows = rawThemes.split("\r\n").filter((l) => stripAnsi(l).includes("██"));
    assert.equal(swatchRows.length, 6);
    for (const sr of swatchRows) {
      assert.ok(sr.includes("\x1b[38;2;") && sr.includes(";48;2;"), `swatch row missing fg+bg ANSI color at width ${w}: ${sr}`);
    }
  }

  // Exact xterm cell width for symbols used in box borders & warnings
  assert.equal(visibleWidth("✓ done"), 6);
  assert.equal(visibleWidth("✗ failed"), 8);
  assert.equal(visibleWidth("● running"), 9);
  assert.equal(visibleWidth("⚠ output truncated"), 18);

  // Distinct coffee & phosphor backgrounds applied uniformly to CSS vars
  const cssVars = {};
  const fakeDoc = { documentElement: { style: { setProperty: (k, v) => { cssVars[k] = v; } } } };
  applyThemeToDocument(THEMES["catppuccin-mocha"], fakeDoc);
  assert.equal(cssVars["--bg-canvas"], THEMES["catppuccin-mocha"].bgCanvas);
  assert.equal(cssVars["--bg-surface"], THEMES["catppuccin-mocha"].bgSurface);
  assert.ok(cssVars["--coral-glow"] && cssVars["--scroll-thumb"]);
  applyThemeToDocument(THEMES["retro-phosphor"], fakeDoc);
  assert.equal(cssVars["--bg-canvas"], THEMES["retro-phosphor"].bgCanvas);
  assert.notEqual(THEMES["catppuccin-mocha"].bgCanvas, THEMES["retro-phosphor"].bgCanvas);
});

test("parseUsageString parses TokenUsage string and ignores None", () => {
  assert.equal(parseUsageString("None"), null);
  assert.equal(parseUsageString(""), null);
  const parsed = parseUsageString(
    "prompt_tokens = 120,\n            completion_tokens = 45\n            total_tokens = 165\n            cached_tokens = 30\n            reasoning_tokens = 12"
  );
  assert.deepEqual(parsed, {
    prompt_tokens: 120,
    completion_tokens: 45,
    total_tokens: 165,
    cached_tokens: 30,
    reasoning_tokens: 12,
  });
});
