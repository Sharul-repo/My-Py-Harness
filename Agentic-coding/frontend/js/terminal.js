import { C, CLEAR_LINE, CR, renderWelcomeBanner } from "./ansi.js";
import { DEFAULT_THEME, THEMES, toXtermTheme } from "./themes.js";

const ESC = "\x1b[";
const LOADING_FRAMES = [
  "░░░", "▒░░", "▓░░", "▓▒░", "▓▓░", "▓▓▒",
  "▓▓▓", "▓▓▒", "▓▓░", "▓▒░", "▓░░", "▒░░",
];
const LOADING_SPINNER = ["|", "/", "-", "\\"];
const THINKING_MSGS = [
  "thinking",
  "cooking up a response",
  "baking some pixels",
  "consulting the oracle",
  "stroking the digital cat",
  "warming up the circuits",
  "caffeinating the neurons",
  "polishing the logic",
  "summoning the code spirits",
  "tuning the quantum bits",
];

/**
 * Pure line editor with cursor tracking and command history (browser + Node testable).
 */
export class InputLineEditor {
  constructor(storage = null, storageKey = "agentic.cmd_history", maxHistory = 100) {
    this.storage = storage;
    this.storageKey = storageKey;
    this.maxHistory = maxHistory;
    this.buffer = "";
    this.cursor = 0;
    this.history = this._loadHistory();
    this.historyIdx = -1;
    this.draftBuffer = "";
  }

  _loadHistory() {
    if (!this.storage) return [];
    try {
      const raw = this.storage.getItem(this.storageKey);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed.filter((x) => typeof x === "string") : [];
    } catch {
      return [];
    }
  }

  _saveHistory() {
    if (!this.storage) return;
    try {
      this.storage.setItem(this.storageKey, JSON.stringify(this.history));
    } catch {
      // ignore storage quota errors
    }
  }

  pushHistory(text) {
    const trimmed = (text || "").trim();
    if (!trimmed) return;
    if (this.history[this.history.length - 1] !== trimmed) {
      this.history.push(trimmed);
      if (this.history.length > this.maxHistory) {
        this.history = this.history.slice(-this.maxHistory);
      }
      this._saveHistory();
    }
    this.historyIdx = -1;
    this.draftBuffer = "";
  }

  insert(text) {
    if (!text) return;
    const clean = text.replace(/\r\n/g, " ").replace(/[\r\n]/g, " ");
    this.buffer =
      this.buffer.slice(0, this.cursor) + clean + this.buffer.slice(this.cursor);
    this.cursor += clean.length;
    this.historyIdx = -1;
  }

  backspace() {
    if (this.cursor <= 0) return false;
    this.buffer =
      this.buffer.slice(0, this.cursor - 1) + this.buffer.slice(this.cursor);
    this.cursor -= 1;
    return true;
  }

  deleteForward() {
    if (this.cursor >= this.buffer.length) return false;
    this.buffer =
      this.buffer.slice(0, this.cursor) + this.buffer.slice(this.cursor + 1);
    return true;
  }

  deleteWordBackward() {
    if (this.cursor <= 0) return false;
    let i = this.cursor;
    while (i > 0 && this.buffer[i - 1] === " ") i--;
    while (i > 0 && this.buffer[i - 1] !== " ") i--;
    this.buffer = this.buffer.slice(0, i) + this.buffer.slice(this.cursor);
    this.cursor = i;
    return true;
  }

  moveLeft() {
    if (this.cursor > 0) this.cursor -= 1;
  }

  moveRight() {
    if (this.cursor < this.buffer.length) this.cursor += 1;
  }

  moveHome() {
    this.cursor = 0;
  }

  moveEnd() {
    this.cursor = this.buffer.length;
  }

  clear() {
    this.buffer = "";
    this.cursor = 0;
    this.historyIdx = -1;
  }

  setText(text) {
    this.buffer = text || "";
    this.cursor = this.buffer.length;
  }

  historyUp() {
    if (this.history.length === 0) return false;
    if (this.historyIdx === -1) {
      this.draftBuffer = this.buffer;
      this.historyIdx = this.history.length - 1;
    } else if (this.historyIdx > 0) {
      this.historyIdx -= 1;
    }
    this.buffer = this.history[this.historyIdx];
    this.cursor = this.buffer.length;
    return true;
  }

  historyDown() {
    if (this.historyIdx === -1) return false;
    if (this.historyIdx < this.history.length - 1) {
      this.historyIdx += 1;
      this.buffer = this.history[this.historyIdx];
    } else {
      this.historyIdx = -1;
      this.buffer = this.draftBuffer;
    }
    this.cursor = this.buffer.length;
    return true;
  }
}

/**
 * Coordinates xterm.js rendering, keystroke state machine, spinner, and inline approvals.
 */
export class TerminalController {
  constructor({
    containerEl = null,
    term = null,
    fitAddon = null,
    storage = typeof localStorage !== "undefined" ? localStorage : null,
    onSubmit = async () => {},
    onCancel = () => {},
    onTabComplete = null,
    onInputChange = () => {},
    onStateChange = () => {},
    onApprovalPrompt = () => {},
    onApprovalResolve = async () => {},
  } = {}) {
    this.containerEl = containerEl;
    this.onSubmit = onSubmit;
    this.onCancel = onCancel;
    this.onTabComplete = onTabComplete;
    this.onInputChange = onInputChange;
    this.onStateChange = onStateChange;
    this.onApprovalPrompt = onApprovalPrompt;
    this.onApprovalResolve = onApprovalResolve;

    this.editor = new InputLineEditor(storage);
    this.approvalBuffer = "";
    this.state = "idle"; // idle | streaming | approving_yn | approving_comment
    this.approvalPending = null;
    this.loadTimer = null;
    this.loadStart = 0;
    this.resizeObserver = null;

    if (term) {
      this.term = term;
      this.fitAddon = fitAddon;
    } else {
      const TerminalCtor = globalThis.Terminal;
      const FitCtor = globalThis.FitAddon?.FitAddon;
      this.term = new TerminalCtor({
        theme: toXtermTheme(THEMES[DEFAULT_THEME]),
        fontFamily:
          "'Cascadia Code','JetBrains Mono','Fira Code',Consolas,'Courier New',monospace",
        fontSize: 14,
        lineHeight: 1.15,
        customGlyphs: true,
        cursorBlink: true,
        scrollback: 10000,
        allowProposedApi: true,
      });
      this.fitAddon = FitCtor ? new FitCtor() : null;
      if (this.fitAddon) this.term.loadAddon(this.fitAddon);
      if (this.containerEl) {
        this.term.open(this.containerEl);
        const CanvasCtor = globalThis.CanvasAddon?.CanvasAddon;
        if (CanvasCtor) {
          try {
            this.term.loadAddon(new CanvasCtor());
          } catch {
            // fallback to DOM renderer if canvas addon fails
          }
        }
        this.fit();
        this._attachResize();
      }
    }

    this.term.onData((data) => this.handleRawData(data));
  }

  _attachResize() {
    if (typeof window !== "undefined") {
      window.addEventListener("resize", () => this.fit());
    }
    if (typeof ResizeObserver !== "undefined" && this.containerEl) {
      this.resizeObserver = new ResizeObserver(() => this.fit());
      this.resizeObserver.observe(this.containerEl);
    }
  }

  fit() {
    try {
      this.fitAddon?.fit();
    } catch {
      // ignore fit errors when container is hidden
    }
  }

  focus() {
    this.term.focus?.();
  }

  write(text) {
    this.term.write(text);
  }

  writeln(text = "") {
    this.term.write(text + "\r\n");
  }

  clearScreen() {
    this.term.clear?.();
    if (this.state === "idle") {
      this.renderPrompt();
    }
  }

  resetScreen() {
    this.stopSpinner();
    this.editor.clear();
    this.onInputChange("");
    // Clear both visible viewport and scrollback buffer so old session text is gone
    this.term.write?.("\x1b[2J\x1b[3J\x1b[H");
    this.term.clear?.();
  }

  setState(next) {
    this.state = next;
    this.onStateChange(next);
  }

  setTheme(themeSpec) {
    if (!themeSpec) return;
    if (this.term?.options) {
      this.term.options.theme = toXtermTheme(themeSpec);
      if (typeof this.term.refresh === "function" && this.term.rows > 0) {
        this.term.refresh(0, this.term.rows - 1);
      }
    }
    if (this.containerEl) {
      this.containerEl.style.backgroundColor = themeSpec.bgCanvas;
      const xtermEl = this.containerEl.querySelector?.(".xterm");
      if (xtermEl) xtermEl.style.backgroundColor = themeSpec.bgCanvas;
      const vp = this.containerEl.querySelector?.(".xterm-viewport");
      if (vp) vp.style.backgroundColor = themeSpec.bgCanvas;
    }
  }

  renderWelcome(info = {}) {
    const box = renderWelcomeBanner({
      ...info,
      maxWidth: Math.min(Math.max(54, (this.term?.cols || 82) - 2), 82),
    });
    this.write(box + "\r\n");
  }

  renderPrompt() {
    const line = `${CR}${CLEAR_LINE}${C.coral("❯")} ${this.editor.buffer}`;
    const tail = this.editor.buffer.length - this.editor.cursor;
    this.write(tail > 0 ? `${line}${ESC}${tail}D` : line);
    this.onInputChange(this.editor.buffer);
  }

  startSpinner(label = null) {
    this.stopSpinner();
    this.loadStart = Date.now();
    const renderFrame = () => {
      const t = Date.now() - this.loadStart;
      const idx = Math.floor(t / 100);
      const spin = LOADING_SPINNER[idx % LOADING_SPINNER.length];
      const bar = LOADING_FRAMES[idx % LOADING_FRAMES.length];
      const msg =
        label || THINKING_MSGS[Math.floor(t / 1600) % THINKING_MSGS.length];
      const line =
        `${CR}${CLEAR_LINE}` +
        C.coral(spin) +
        " " +
        C.cyan(bar) +
        " " +
        C.warmWhite(msg) +
        C.faint(` [${(t / 1000).toFixed(1)}s]`);
      this.write(line);
    };
    renderFrame();
    this.loadTimer = setInterval(renderFrame, 100);
  }

  stopSpinner() {
    if (this.loadTimer) {
      clearInterval(this.loadTimer);
      this.loadTimer = null;
      this.write(`${CR}${CLEAR_LINE}`);
    }
  }

  renderApprovalPanel(data) {
    const name = data.name || "?";
    const w = 54;
    const title = " APPROVAL REQUIRED ";
    const pad = " ".repeat(Math.max(0, w - title.length));

    this.writeln("");
    this.writeln("  " + C.amber("┌" + "─".repeat(w) + "┐"));
    this.writeln("  " + C.amber("│") + C.bold(C.amber(title)) + C.amber(pad + "│"));
    this.writeln("  " + C.amber("├" + "─".repeat(w) + "┤"));
    this.writeln(
      "  " +
        C.amber("│") +
        " " +
        C.bold(C.warmWhite(name)) +
        " ".repeat(Math.max(0, w - name.length - 1)) +
        C.amber("│")
    );
    if (data.description) {
      const desc =
        data.description.length > w - 2
          ? data.description.slice(0, w - 5) + "…"
          : data.description;
      this.writeln(
        "  " +
          C.amber("│") +
          " " +
          desc +
          " ".repeat(Math.max(0, w - desc.length - 1)) +
          C.amber("│")
      );
    }
    if (data.command) {
      const cmd =
        data.command.length > w - 4
          ? data.command.slice(0, w - 7) + "…"
          : data.command;
      this.writeln(
        "  " +
          C.amber("│") +
          " " +
          C.red(`$ ${cmd}`) +
          " ".repeat(Math.max(0, w - cmd.length - 3)) +
          C.amber("│")
      );
    }
    if (data.is_dangerous) {
      const warn = "⚠ dangerous action";
      this.writeln(
        "  " +
          C.amber("│") +
          " " +
          C.redBright(warn) +
          " ".repeat(Math.max(0, w - warn.length - 1)) +
          C.amber("│")
      );
    }
    this.writeln("  " + C.amber("└" + "─".repeat(w) + "┘"));
  }

  waitForApproval(data) {
    return new Promise((resolve) => {
      this.approvalPending = { data, resolve };
      this.approvalBuffer = "";
      this.setState("approving_yn");
      this.onApprovalPrompt(data);
      this.write("\r\n  " + C.amber("Approve?") + " [y/n] " + C.coral("❯ "));
    });
  }

  async submitQuickApproval(approved, comment = "") {
    if (!this.approvalPending) return;
    this.writeln("");
    await this._finishApproval(approved, comment);
  }

  async _finishApproval(approved, comment) {
    if (!this.approvalPending) return;
    const pending = this.approvalPending;
    this.approvalPending = null;
    this.approvalBuffer = "";
    this.setState("streaming");
    this.onApprovalPrompt(null);

    try {
      await this.onApprovalResolve(pending.data.approval_id, approved, comment);
    } catch (err) {
      this.writeln(C.red(`  approve failed: ${err.message || err}`));
    }

    this.writeln(
      "  " + (approved ? C.green("✓ approved") : C.red("✗ rejected"))
    );
    this.startSpinner();
    pending.resolve({ approved, comment });
  }

  handleRawData(data) {
    if (!data) return;

    // Strip bracketed paste wrappers if present
    if (data.startsWith("\x1b[200~")) {
      data = data.replace(/^\x1b\[200~/, "").replace(/\x1b\[201~$/, "");
    }

    // Ctrl+C
    if (data === "\x03") {
      if (this.state === "streaming") {
        this.stopSpinner();
        this.writeln(" " + C.amber("^C (cancelling…)"));
        this.onCancel();
      } else if (
        this.state === "approving_yn" ||
        this.state === "approving_comment"
      ) {
        this.writeln(" " + C.red("^C"));
        this._finishApproval(false, "Cancelled by user");
      } else {
        this.editor.clear();
        this.writeln("^C");
        this.renderPrompt();
      }
      return;
    }

    // Ctrl+L
    if (data === "\x0c") {
      if (this.state === "idle") {
        this.clearScreen();
      }
      return;
    }

    if (this.state === "streaming") return;

    if (this.state === "approving_yn") {
      this._handleApprovalYN(data);
      return;
    }

    if (this.state === "approving_comment") {
      this._handleApprovalComment(data);
      return;
    }

    this._handleIdleInput(data);
  }

  _handleIdleInput(data) {
    // Handle common ANSI escape sequences (arrows, home, end, delete)
    if (data.startsWith("\x1b")) {
      if (data === "\x1b[A") {
        if (this.editor.historyUp()) this.renderPrompt();
      } else if (data === "\x1b[B") {
        if (this.editor.historyDown()) this.renderPrompt();
      } else if (data === "\x1b[C") {
        this.editor.moveRight();
        this.renderPrompt();
      } else if (data === "\x1b[D") {
        this.editor.moveLeft();
        this.renderPrompt();
      } else if (data === "\x1b[H" || data === "\x1b[1~") {
        this.editor.moveHome();
        this.renderPrompt();
      } else if (data === "\x1b[F" || data === "\x1b[4~") {
        this.editor.moveEnd();
        this.renderPrompt();
      } else if (data === "\x1b[3~") {
        this.editor.deleteForward();
        this.renderPrompt();
      }
      return;
    }

    // Ctrl+A / Ctrl+E / Ctrl+U / Ctrl+W
    if (data === "\x01") {
      this.editor.moveHome();
      this.renderPrompt();
      return;
    }
    if (data === "\x05") {
      this.editor.moveEnd();
      this.renderPrompt();
      return;
    }
    if (data === "\x15") {
      this.editor.clear();
      this.renderPrompt();
      return;
    }
    if (data === "\x17") {
      this.editor.deleteWordBackward();
      this.renderPrompt();
      return;
    }

    if (data === "\t") {
      if (this.onTabComplete) {
        const completed = this.onTabComplete(this.editor.buffer);
        if (typeof completed === "string" && completed !== this.editor.buffer) {
          this.editor.setText(completed);
          this.renderPrompt();
        }
      }
      return;
    }

    if (data === "\r") {
      const raw = this.editor.buffer.trim();
      this.editor.clear();
      this.onInputChange("");
      if (raw) {
        this.editor.pushHistory(raw);
        this.writeln("");
        this.onSubmit(raw, { echo: false });
      } else {
        this.writeln("");
        this.renderPrompt();
      }
      return;
    }

    if (data === "\x7f" || data === "\b") {
      this.editor.backspace();
      this.renderPrompt();
      return;
    }

    // Filter out remaining non-printable control characters except space
    const printable = data.replace(/[\x00-\x08\x0b-\x1f\x7f]/g, "");
    if (!printable) return;
    this.editor.insert(printable);
    this.renderPrompt();
  }

  _handleApprovalYN(data) {
    if (data.startsWith("\x1b")) return;
    if (data.includes("\r") || data.includes("\n")) {
      const before = data.split(/[\r\n]/)[0].replace(/[\x00-\x1f\x7f]/g, "");
      if (before) {
        this.approvalBuffer += before;
        this.write(before);
      }
      const ans = this.approvalBuffer.trim().toLowerCase();
      this.approvalBuffer = "";
      this.writeln("");
      if (ans === "y" || ans === "yes") {
        this.setState("approving_comment");
        this.write(
          "  " +
            C.amber("comment") +
            C.faint(" (optional, Enter to skip) ") +
            C.coral("❯ ")
        );
      } else {
        this._finishApproval(false, "");
      }
      return;
    }
    if (data === "\x7f" || data === "\b") {
      if (this.approvalBuffer.length > 0) {
        this.approvalBuffer = this.approvalBuffer.slice(0, -1);
        this.write("\b \b");
      }
      return;
    }
    const clean = data.replace(/[\x00-\x1f\x7f]/g, "");
    if (!clean) return;
    this.approvalBuffer += clean;
    this.write(clean);
  }

  _handleApprovalComment(data) {
    if (data.startsWith("\x1b")) return;
    if (data.includes("\r") || data.includes("\n")) {
      const before = data.split(/[\r\n]/)[0].replace(/[\x00-\x1f\x7f]/g, "");
      if (before) {
        this.approvalBuffer += before;
        this.write(before);
      }
      const comment = this.approvalBuffer.trim();
      this.approvalBuffer = "";
      this.writeln("");
      this._finishApproval(true, comment);
      return;
    }
    if (data === "\x7f" || data === "\b") {
      if (this.approvalBuffer.length > 0) {
        this.approvalBuffer = this.approvalBuffer.slice(0, -1);
        this.write("\b \b");
      }
      return;
    }
    const clean = data.replace(/[\x00-\x1f\x7f]/g, "");
    if (!clean) return;
    this.approvalBuffer += clean;
    this.write(clean);
  }
}
