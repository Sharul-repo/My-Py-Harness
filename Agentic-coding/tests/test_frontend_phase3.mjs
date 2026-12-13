import test from "node:test";
import assert from "node:assert/strict";

import { PanelsController } from "../frontend/js/panels.js";

function makeMockStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
  };
}

function makeFakeElement(id = "") {
  const classes = new Set();
  const listeners = {};
  return {
    id,
    value: "",
    innerHTML: "",
    textContent: "",
    dataset: {},
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      toggle: (c, force) => (force === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : force ? classes.add(c) : classes.delete(c)),
      contains: (c) => classes.has(c),
    },
    addEventListener: (evt, cb) => {
      listeners[evt] = listeners[evt] || [];
      listeners[evt].push(cb);
    },
    async trigger(evt, payload = {}) {
      for (const cb of listeners[evt] || []) {
        await cb(payload);
      }
    },
  };
}

function makeFakeDoc() {
  const byId = new Map();
  const ids = [
    "active-sessions-list",
    "saved-sessions-list",
    "checkpoints-list",
    "input-checkpoint-id",
    "btn-restore-id",
    "btn-sidebar-checkpoint",
    "btn-refresh-sessions",
    "mcp-servers-list",
    "tools-list",
    "tools-count-badge",
    "input-tool-filter",
    "btn-refresh-tools",
    "tool-outputs-list",
    "btn-clear-outputs",
    "btn-settings",
    "settings-modal",
    "btn-close-settings",
    "btn-cancel-settings",
    "settings-form",
    "setting-model",
    "setting-approval",
    "setting-reasoning",
    "setting-temp",
    "setting-ctx",
    "setting-max-turns",
    "setting-cwd",
    "setting-theme",
    "setting-persist",
    "setting-config-path",
    "settings-error",
  ];
  for (const id of ids) byId.set(id, makeFakeElement(id));
  byId.get("settings-modal").classList.add("hidden");
  return {
    byId,
    getElementById: (id) => byId.get(id) || null,
    querySelectorAll: () => [],
    addEventListener: () => {},
  };
}

test("PanelsController loads sessions, tools/MCP, checkpoints, outputs, and updates settings", async () => {
  const doc = makeFakeDoc();
  const storage = makeMockStorage();
  let sid = "sess-active-1";
  const patches = [];
  const logs = [];
  const switches = [];

  const mockApi = {
    listSessions: async () => ({
      sessions: [
        { session_id: "sess-active-1", state: "idle" },
        { session_id: "sess-active-2", state: "idle" },
      ],
    }),
    listSavedSessions: async () => ({
      sessions: [
        {
          session_id: "sess-saved-9",
          title: "Fix sidebar resume",
          turn_count: 4,
          updated_at: "2026-12-06T20:00:00",
        },
      ],
    }),
    deleteSavedSession: async () => ({ status: "deleted" }),
    getSessionMessages: async () => ({ session_id: "sess-active-1", messages: [] }),
    listTools: async () => ({
      tools: [
        { name: "read_file", kind: "READ", description: "Read file" },
        { name: "shell", kind: "SHELL", description: "Run command" },
      ],
    }),
    getSessionMcp: async () => ({
      servers: [{ name: "ddg", status: "connected", tools: 2 }],
    }),
    getConfig: async () => ({
      model: "qwen/qwen3",
      approval: "on-request",
      reasoning: "low",
      temperature: 0.6,
      context_window: 204800,
      max_turns: 100,
      cwd: "/repo",
    }),
    patchConfig: async (id, patch) => {
      patches.push({ id, patch });
      return { status: "ok", updated: patch };
    },
    createCheckpoint: async () => ({ checkpoint_id: "cp-101" }),
    restoreCheckpoint: async (_, cp) => ({ checkpoint_id: cp }),
    deleteSession: async () => ({ status: "deleted" }),
    resumeSession: async (id) => ({
      session_id: id,
      messages: [
        { role: "user", content: "hi" },
        { role: "assistant", content: "hello" },
      ],
    }),
  };

  const panels = new PanelsController({
    doc,
    storage,
    api: mockApi,
    getSessionId: () => sid,
    setSessionId: (next) => {
      sid = next;
    },
    ensureSession: async () => sid,
    refreshMeta: async () => {},
    termLog: (m) => logs.push(m),
    onSessionChange: async (nextId, opts) => {
      switches.push({ nextId, opts });
      sid = nextId;
      panels.syncSessionOutputs(nextId);
    },
  });

  await panels.refreshAll();
  assert.ok(doc.byId.get("active-sessions-list").innerHTML.includes("sess-active-1"));
  assert.ok(doc.byId.get("saved-sessions-list").innerHTML.includes("Fix sidebar resume"));
  assert.ok(doc.byId.get("saved-sessions-list").innerHTML.includes("Remove"));
  assert.equal(doc.byId.get("tools-count-badge").textContent, "2");
  assert.ok(doc.byId.get("mcp-servers-list").innerHTML.includes("ddg"));

  // Filter tools
  doc.byId.get("input-tool-filter").value = "shell";
  panels.renderToolsList();
  assert.ok(doc.byId.get("tools-list").innerHTML.includes("shell"));
  assert.ok(!doc.byId.get("tools-list").innerHTML.includes("read_file"));

  // Record checkpoint & persist
  panels.recordCheckpoint("cp-101");
  assert.ok(doc.byId.get("checkpoints-list").innerHTML.includes("cp-101"));
  const panelsReloaded = new PanelsController({
    doc: null,
    storage,
    api: mockApi,
    getSessionId: () => sid,
    setSessionId: () => {},
    ensureSession: async () => sid,
    refreshMeta: async () => {},
  });
  assert.deepEqual(panelsReloaded.checkpoints, ["cp-101"]);

  // Tool output capture
  panels.addToolOutput({
    name: "edit_file",
    success: true,
    output: "Updated",
    diff: "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b",
    duration: "0.2s",
  });
  assert.ok(doc.byId.get("tool-outputs-list").innerHTML.includes("edit_file"));
  assert.ok(doc.byId.get("tool-outputs-list").innerHTML.includes("+b"));

  // Settings modal load & save (all editable fields + persist)
  await panels.openSettings();
  assert.equal(doc.byId.get("settings-modal").classList.contains("hidden"), false);
  assert.equal(doc.byId.get("setting-model").value, "qwen/qwen3");
  assert.equal(doc.byId.get("setting-temp").value, "0.6");
  assert.equal(doc.byId.get("setting-ctx").value, "204800");
  assert.equal(doc.byId.get("setting-max-turns").value, "100");
  assert.equal(doc.byId.get("setting-cwd").value, "/repo");

  doc.byId.get("setting-model").value = "openai/gpt-4o";
  doc.byId.get("setting-approval").value = "yolo";
  doc.byId.get("setting-reasoning").value = "high";
  doc.byId.get("setting-temp").value = "0.25";
  doc.byId.get("setting-ctx").value = "131072";
  doc.byId.get("setting-max-turns").value = "50";
  doc.byId.get("setting-cwd").value = "/repo/web";
  doc.byId.get("setting-persist").value = "true";

  await panels.saveSettings();
  assert.equal(doc.byId.get("settings-modal").classList.contains("hidden"), true);
  assert.deepEqual(patches, [
    {
      id: "sess-active-1",
      patch: {
        model: "openai/gpt-4o",
        approval: "yolo",
        reasoning: "high",
        persist: true,
        temperature: 0.25,
        context_window: 131072,
        max_turns: 50,
        cwd: "/repo/web",
      },
    },
  ]);
  assert.ok(logs.some((l) => l.includes("Settings updated")));

  // Per-session tool output isolation on session switch
  assert.equal(panels.toolOutputs.length, 1);
  await panels.onSessionChange("sess-active-2", { mode: "switch" });
  assert.equal(panels.toolOutputs.length, 0);
  assert.ok(doc.byId.get("tool-outputs-list").innerHTML.includes("Tool results"));
  await panels.onSessionChange("sess-active-1", { mode: "switch" });
  assert.equal(panels.toolOutputs.length, 1);
  assert.equal(switches.length, 2);
});
