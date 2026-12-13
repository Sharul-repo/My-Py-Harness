import { C } from "./ansi.js";

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * Manages the V2 Sidebar (Sessions/Checkpoints, Tools & MCP, Tool Outputs)
 * and the Settings Modal (GET/PATCH /api/config).
 */
export class PanelsController {
  constructor({
    doc = typeof document !== "undefined" ? document : null,
    storage = typeof localStorage !== "undefined" ? localStorage : null,
    api,
    getSessionId,
    setSessionId,
    ensureSession,
    refreshMeta,
    termLog = () => {},
    getThemeKey = () => "tokyo-night",
    setTheme = () => {},
    onSessionChange = async () => {},
  }) {
    this.doc = doc;
    this.storage = storage;
    this.api = api;
    this.getSessionId = getSessionId;
    this.setSessionId = setSessionId;
    this.ensureSession = ensureSession;
    this.refreshMeta = refreshMeta;
    this.termLog = termLog;
    this.getThemeKey = getThemeKey;
    this.setTheme = setTheme;
    this.onSessionChange = onSessionChange;

    this.checkpoints = this._loadCheckpoints();
    this.cachedTools = [];
    this.outputsBySession = new Map();
    this.toolOutputs = [];

    if (this.doc) {
      this._bindElements();
      this._bindEvents();
    }
  }

  _loadCheckpoints() {
    if (!this.storage) return [];
    try {
      const raw = this.storage.getItem("agentic.checkpoints");
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  _saveCheckpoints() {
    if (!this.storage) return;
    try {
      this.storage.setItem(
        "agentic.checkpoints",
        JSON.stringify(this.checkpoints.slice(0, 30))
      );
    } catch {
      // ignore storage errors
    }
  }

  recordCheckpoint(checkpointId) {
    if (!checkpointId) return;
    this.checkpoints = [
      checkpointId,
      ...this.checkpoints.filter((id) => id !== checkpointId),
    ].slice(0, 30);
    this._saveCheckpoints();
    this.renderCheckpoints();
  }

  addToolOutput(item) {
    const sid = this.getSessionId() || "__pending__";
    if (!this.outputsBySession.has(sid)) {
      this.outputsBySession.set(sid, []);
    }
    const bucket = this.outputsBySession.get(sid);
    bucket.unshift(item);
    if (bucket.length > 50) bucket.pop();
    this.toolOutputs = bucket;
    this.renderToolOutputs();
  }

  syncSessionOutputs(sid) {
    const key = sid || "__pending__";
    if (!this.outputsBySession.has(key)) {
      this.outputsBySession.set(key, []);
    }
    this.toolOutputs = this.outputsBySession.get(key);
    this.renderToolOutputs();
  }

  _bindElements() {
    const q = (id) => this.doc.getElementById(id);
    this.tabs = Array.from(this.doc.querySelectorAll(".sidebar-tab"));
    this.panels = Array.from(this.doc.querySelectorAll(".sidebar-panel"));

    this.activeSessionsEl = q("active-sessions-list");
    this.savedSessionsEl = q("saved-sessions-list");
    this.checkpointsEl = q("checkpoints-list");
    this.inputCheckpointId = q("input-checkpoint-id");
    this.btnRestoreId = q("btn-restore-id");
    this.btnSidebarCheckpoint = q("btn-sidebar-checkpoint");
    this.btnRefreshSessions = q("btn-refresh-sessions");

    this.mcpServersEl = q("mcp-servers-list");
    this.toolsListEl = q("tools-list");
    this.toolsCountBadge = q("tools-count-badge");
    this.inputToolFilter = q("input-tool-filter");
    this.btnRefreshTools = q("btn-refresh-tools");

    this.toolOutputsEl = q("tool-outputs-list");
    this.btnClearOutputs = q("btn-clear-outputs");

    this.btnSettings = q("btn-settings");
    this.settingsModal = q("settings-modal");
    this.btnCloseSettings = q("btn-close-settings");
    this.btnCancelSettings = q("btn-cancel-settings");
    this.settingsForm = q("settings-form");
    this.settingModel = q("setting-model");
    this.settingApproval = q("setting-approval");
    this.settingReasoning = q("setting-reasoning");
    this.settingTheme = q("setting-theme");
    this.settingTemp = q("setting-temp");
    this.settingCtx = q("setting-ctx");
    this.settingMaxTurns = q("setting-max-turns");
    this.settingCwd = q("setting-cwd");
    this.settingPersist = q("setting-persist");
    this.settingConfigPath = q("setting-config-path");
    this.settingsError = q("settings-error");
  }

  _bindEvents() {
    this.tabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        const target = tab.dataset.tab;
        this.tabs.forEach((t) => t.classList.toggle("active", t === tab));
        this.panels.forEach((p) =>
          p.classList.toggle("active", p.id === `tab-${target}`)
        );
      });
    });

    this.btnRefreshSessions?.addEventListener("click", () => this.refreshSessions());
    this.btnRefreshTools?.addEventListener("click", () => this.refreshToolsAndMcp());
    this.inputToolFilter?.addEventListener("input", () => this.renderToolsList());

    this.btnSidebarCheckpoint?.addEventListener("click", async () => {
      try {
        const sid = await this.ensureSession();
        const res = await this.api.createCheckpoint(sid);
        this.recordCheckpoint(res.checkpoint_id);
        this.termLog(`  ${C.green("✓")} Checkpoint created: ${C.cyan(res.checkpoint_id)}`);
      } catch (err) {
        this.termLog(`  ${C.red("⚠")} ${err.message || err}`);
      }
    });

    this.btnRestoreId?.addEventListener("click", async () => {
      const cpId = this.inputCheckpointId?.value.trim();
      if (!cpId) return;
      await this._handleRestoreCheckpoint(cpId);
    });

    this.btnClearOutputs?.addEventListener("click", () => {
      const sid = this.getSessionId() || "__pending__";
      this.outputsBySession.set(sid, []);
      this.toolOutputs = [];
      this.renderToolOutputs();
    });

    // Delegated clicks inside dynamic lists
    this.activeSessionsEl?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-action]");
      if (!btn) return;
      const sid = btn.dataset.id;
      if (btn.dataset.action === "switch") {
        await this.onSessionChange(sid, { mode: "switch" });
      } else if (btn.dataset.action === "delete") {
        try {
          const wasCurrent = this.getSessionId() === sid;
          await this.api.deleteSession(sid);
          this.outputsBySession.delete(sid);
          if (wasCurrent) {
            await this.onSessionChange(null, { mode: "deleted" });
          } else {
            await this.refreshAll();
            this.termLog(`  ${C.muted("Deleted session")} ${C.cyan(sid)}`);
          }
        } catch (err) {
          this.termLog(`  ${C.red("⚠")} ${err.message || err}`);
        }
      }
    });

    this.savedSessionsEl?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-action]");
      if (!btn) return;
      const sid = btn.dataset.id;
      if (btn.dataset.action === "resume") {
        try {
          const res = await this.api.resumeSession(sid);
          await this.onSessionChange(res.session_id, {
            mode: "resume",
            initialMessages: res.messages || [],
          });
        } catch (err) {
          this.termLog(`  ${C.red("⚠")} ${err.message || err}`);
        }
      } else if (btn.dataset.action === "delete-saved") {
        try {
          await this.api.deleteSavedSession(sid);
          await this.refreshSessions();
          this.termLog(`  ${C.muted("Removed saved session")} ${C.cyan(sid)}`);
        } catch (err) {
          this.termLog(`  ${C.red("⚠")} ${err.message || err}`);
        }
      }
    });

    this.checkpointsEl?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-action='restore']");
      if (!btn) return;
      await this._handleRestoreCheckpoint(btn.dataset.id);
    });

    // Settings modal wiring
    this.btnSettings?.addEventListener("click", () => this.openSettings());
    this.btnCloseSettings?.addEventListener("click", () => this.closeSettings());
    this.btnCancelSettings?.addEventListener("click", () => this.closeSettings());
    this.settingsModal?.addEventListener("click", (e) => {
      if (e.target === this.settingsModal) this.closeSettings();
    });
    this.doc.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !this.settingsModal?.classList.contains("hidden")) {
        this.closeSettings();
      }
    });

    this.settingsForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      await this.saveSettings();
    });
  }

  async _handleRestoreCheckpoint(cpId) {
    try {
      const sid = await this.ensureSession();
      const res = await this.api.restoreCheckpoint(sid, cpId);
      if (this.inputCheckpointId) this.inputCheckpointId.value = "";
      await this.refreshMeta();
      await this.refreshSessions();
      this.termLog(`  ${C.green("✓")} Restored checkpoint ${C.cyan(res.checkpoint_id)}`);
    } catch (err) {
      this.termLog(`  ${C.red("⚠")} ${err.message || err}`);
    }
  }

  async refreshAll() {
    await Promise.all([
      this.refreshSessions(),
      this.refreshToolsAndMcp(),
    ]);
    this.renderCheckpoints();
    this.renderToolOutputs();
  }

  async refreshSessions() {
    if (!this.activeSessionsEl || !this.savedSessionsEl) return;
    const currentId = this.getSessionId();
    try {
      const [activeRes, savedRes] = await Promise.all([
        this.api.listSessions(),
        this.api.listSavedSessions(),
      ]);
      const active = activeRes?.sessions || [];
      const saved = savedRes?.sessions || [];

      if (!active.length) {
        this.activeSessionsEl.innerHTML = `<div class="empty-hint">No active session yet</div>`;
      } else {
        this.activeSessionsEl.innerHTML = active
          .map((s) => {
            const isCur = s.session_id === currentId;
            return `<div class="list-card ${isCur ? "active-card" : ""}">
              <div class="list-card-top">
                <span class="list-card-title" title="${escapeHtml(s.session_id)}">${escapeHtml(s.session_id.slice(0, 14))}…</span>
                <span class="kind-badge">${escapeHtml(s.state || "idle")}</span>
              </div>
              <div class="list-card-actions">
                ${isCur ? `<span class="list-card-meta">current</span>` : `<button class="mini-btn" data-action="switch" data-id="${escapeHtml(s.session_id)}">Switch</button>`}
                <button class="mini-btn" data-action="delete" data-id="${escapeHtml(s.session_id)}">Delete</button>
              </div>
            </div>`;
          })
          .join("");
      }

      if (!saved.length) {
        this.savedSessionsEl.innerHTML = `<div class="empty-hint">None manually saved yet</div>`;
      } else {
        this.savedSessionsEl.innerHTML = saved
          .map(
            (s) => `<div class="list-card">
              <div class="list-card-top">
                <span class="list-card-title" title="${escapeHtml(s.session_id)}">${escapeHtml(s.title || s.session_id.slice(0, 14) + "…")}</span>
                <span class="list-card-meta">${escapeHtml(String(s.turn_count ?? 0))} turns</span>
              </div>
              <div class="list-card-meta">${escapeHtml(s.session_id.slice(0, 12))} · ${escapeHtml((s.updated_at || "").slice(0, 19).replace("T", " "))}</div>
              <div class="list-card-actions">
                <button class="mini-btn" data-action="resume" data-id="${escapeHtml(s.session_id)}">Resume</button>
                <button class="mini-btn" data-action="delete-saved" data-id="${escapeHtml(s.session_id)}">Remove</button>
              </div>
            </div>`
          )
          .join("");
      }
    } catch (err) {
      this.activeSessionsEl.innerHTML = `<div class="empty-hint">${escapeHtml(err.message || "Failed to load")}</div>`;
    }
  }

  renderCheckpoints() {
    if (!this.checkpointsEl) return;
    if (!this.checkpoints.length) {
      this.checkpointsEl.innerHTML = `<div class="empty-hint">No checkpoints recorded</div>`;
      return;
    }
    this.checkpointsEl.innerHTML = this.checkpoints
      .map(
        (id) => `<div class="list-card">
          <div class="list-card-top">
            <span class="list-card-title" title="${escapeHtml(id)}">${escapeHtml(id)}</span>
          </div>
          <div class="list-card-actions">
            <button class="mini-btn" data-action="restore" data-id="${escapeHtml(id)}">Restore</button>
          </div>
        </div>`
      )
      .join("");
  }

  async refreshToolsAndMcp() {
    if (!this.toolsListEl || !this.mcpServersEl) return;
    const sid = this.getSessionId();
    try {
      const toolsRes = await this.api.listTools(sid || null);
      this.cachedTools = toolsRes?.tools || [];
      if (this.toolsCountBadge) {
        this.toolsCountBadge.textContent = String(this.cachedTools.length);
      }
      this.renderToolsList();
    } catch {
      this.toolsListEl.innerHTML = `<div class="empty-hint">Failed to load tools</div>`;
    }

    if (!sid) {
      this.mcpServersEl.innerHTML = `<div class="empty-hint">Create a session to inspect MCP</div>`;
      return;
    }
    try {
      const mcpRes = await this.api.getSessionMcp(sid);
      const servers = mcpRes?.servers || [];
      if (!servers.length) {
        this.mcpServersEl.innerHTML = `<div class="empty-hint">No MCP servers configured</div>`;
      } else {
        this.mcpServersEl.innerHTML = servers
          .map(
            (srv) => `<div class="list-card">
              <div class="list-card-top">
                <span class="list-card-title">${escapeHtml(srv.name)}</span>
                <span class="kind-badge">${escapeHtml(srv.status || "unknown")}</span>
              </div>
              <div class="list-card-meta">${escapeHtml(String(srv.tools ?? 0))} tools</div>
            </div>`
          )
          .join("");
      }
    } catch {
      this.mcpServersEl.innerHTML = `<div class="empty-hint">MCP unavailable (fake session)</div>`;
    }
  }

  renderToolsList() {
    if (!this.toolsListEl) return;
    const filter = (this.inputToolFilter?.value || "").trim().toLowerCase();
    const items = this.cachedTools.filter(
      (t) =>
        !filter ||
        t.name.toLowerCase().includes(filter) ||
        (t.kind || "").toLowerCase().includes(filter)
    );
    if (!items.length) {
      this.toolsListEl.innerHTML = `<div class="empty-hint">No matching tools</div>`;
      return;
    }
    this.toolsListEl.innerHTML = items
      .map(
        (t) => `<div class="list-card">
          <div class="list-card-top">
            <span class="list-card-title">${escapeHtml(t.name)}</span>
            <span class="kind-badge">${escapeHtml(t.kind || "tool")}</span>
          </div>
          <div class="list-card-meta">${escapeHtml((t.description || "").slice(0, 110))}</div>
        </div>`
      )
      .join("");
  }

  renderToolOutputs() {
    if (!this.toolOutputsEl) return;
    if (!this.toolOutputs.length) {
      this.toolOutputsEl.innerHTML = `<div class="empty-hint">Tool results &amp; diffs appear here</div>`;
      return;
    }
    this.toolOutputsEl.innerHTML = this.toolOutputs
      .map((item) => {
        const body = item.diff ? `${item.diff}\n${item.output || ""}`.trim() : item.output || "(empty)";
        return `<div class="list-card">
          <div class="list-card-top">
            <span class="list-card-title">${escapeHtml(item.name)}</span>
            <span class="kind-badge">${item.success ? "ok" : "err"}${item.duration ? " · " + escapeHtml(item.duration) : ""}</span>
          </div>
          <pre class="output-pre">${escapeHtml(body.slice(0, 4000))}</pre>
        </div>`;
      })
      .join("");
  }

  async openSettings() {
    if (!this.settingsModal) return;
    this.settingsError?.classList.add("hidden");
    if (this.settingTheme) this.settingTheme.value = this.getThemeKey();
    if (this.settingPersist) this.settingPersist.value = "true";
    this.settingsModal.classList.remove("hidden");
    try {
      const sid = await this.ensureSession();
      const cfg = await this.api.getConfig(sid);
      if (this.settingModel) this.settingModel.value = cfg.model || "";
      if (this.settingApproval) this.settingApproval.value = cfg.approval || "on-request";
      if (this.settingReasoning) this.settingReasoning.value = cfg.reasoning || "low";
      if (this.settingTemp) {
        this.settingTemp.value = cfg.temperature != null ? String(cfg.temperature) : "";
      }
      if (this.settingCtx) {
        this.settingCtx.value = cfg.context_window != null ? String(cfg.context_window) : "";
      }
      if (this.settingMaxTurns) {
        this.settingMaxTurns.value = cfg.max_turns != null ? String(cfg.max_turns) : "";
      }
      if (this.settingCwd) {
        this.settingCwd.value = cfg.cwd || "";
      }
      if (this.settingConfigPath && cfg.config_path) {
        this.settingConfigPath.textContent = cfg.config_path;
      }
    } catch (err) {
      if (this.settingsError) {
        this.settingsError.textContent = err.message || "Unable to load config";
        this.settingsError.classList.remove("hidden");
      }
    }
  }

  closeSettings() {
    this.settingsModal?.classList.add("hidden");
  }

  async saveSettings() {
    this.settingsError?.classList.add("hidden");
    try {
      const sid = this.getSessionId() || (await this.ensureSession());
      if (!sid) throw new Error("Unable to resolve active session");

      const patch = {
        model: this.settingModel?.value.trim() || undefined,
        approval: this.settingApproval?.value || undefined,
        reasoning: this.settingReasoning?.value || undefined,
        persist: this.settingPersist ? this.settingPersist.value !== "false" : true,
      };

      const rawTemp = this.settingTemp?.value?.trim();
      if (rawTemp !== undefined && rawTemp !== "") {
        const t = Number(rawTemp);
        if (!Number.isFinite(t) || t < 0 || t > 2) {
          throw new Error("Temperature must be a number between 0.0 and 2.0");
        }
        patch.temperature = t;
      }

      const rawCtx = this.settingCtx?.value?.trim();
      if (rawCtx !== undefined && rawCtx !== "") {
        const c = Number.parseInt(rawCtx, 10);
        if (!Number.isFinite(c) || c < 1024) {
          throw new Error("Context window must be an integer >= 1024");
        }
        patch.context_window = c;
      }

      const rawTurns = this.settingMaxTurns?.value?.trim();
      if (rawTurns !== undefined && rawTurns !== "") {
        const mt = Number.parseInt(rawTurns, 10);
        if (!Number.isFinite(mt) || mt < 1 || mt > 2000) {
          throw new Error("Max turns must be an integer between 1 and 2000");
        }
        patch.max_turns = mt;
      }

      const rawCwd = this.settingCwd?.value?.trim();
      if (rawCwd) {
        patch.cwd = rawCwd;
      }

      if (this.settingTheme?.value) {
        this.setTheme(this.settingTheme.value);
      }
      const res = await this.api.patchConfig(sid, patch);
      await this.refreshMeta();
      await this.refreshAll();
      this.closeSettings();
      const savedNote = res?.persisted ? " · saved to config.toml" : "";
      this.termLog(
        `  ${C.green("✓")} Settings updated (${C.cyan(patch.model || "")} · ${patch.approval} · ${patch.reasoning}${savedNote})`
      );
    } catch (err) {
      if (this.settingsError) {
        this.settingsError.textContent = err.message || "Failed to update settings";
        this.settingsError.classList.remove("hidden");
      }
    }
  }
}
