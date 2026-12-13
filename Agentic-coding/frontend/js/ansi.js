/**
 * ANSI color helpers, streaming markdown-to-ANSI renderer, unified diff formatter,
 * Rich-style boxed tool result renderer, and TokenUsage parser.
 */

import { DEFAULT_THEME, THEMES, hexToRgb } from "./themes.js";

const ESC = "\x1b[";

export const CLEAR_LINE = `${ESC}2K`;
export const CR = "\r";

export const BANNER_ART = [
  "        ███╗   ███╗ ██╗   ██╗        ██████╗  ██╗   ██╗",
  "        ████╗ ████║ ╚██╗ ██╔╝        ██╔══██╗ ╚██╗ ██╔╝",
  "        ██╔████╔██║  ╚████╔╝  █████╗ ██████╔╝  ╚████╔╝",
  "        ██║╚██╔╝██║   ╚██╔╝   ╚════╝ ██╔═══╝    ╚██╔╝",
  "        ██║ ╚═╝ ██║    ██║           ██║         ██║",
  "        ╚═╝     ╚═╝    ╚═╝           ╚═╝         ╚═╝",
  "",
  "██╗  ██╗  █████╗  ██████╗  ███╗   ██╗ ███████╗ ███████╗ ███████╗",
  "██║  ██║ ██╔══██╗ ██╔══██╗ ████╗  ██║ ██╔════╝ ██╔════╝ ██╔════╝",
  "███████║ ███████║ ██████╔╝ ██╔██╗ ██║ █████╗   ███████╗ ███████╗",
  "██╔══██║ ██╔══██║ ██╔══██╗ ██║╚██╗██║ ██╔══╝   ╚════██║ ╚════██║",
  "██║  ██║ ██║  ██║ ██║  ██║ ██║ ╚████║ ███████╗ ███████║ ███████║",
  "╚═╝  ╚═╝ ╚═╝  ╚═╝ ╚═╝  ╚═╝ ╚═╝  ╚═══╝ ╚══════╝ ╚══════╝ ╚══════╝",
].join("\r\n");

export function fgHex(hex) {
  const [r, g, b] = hexToRgb(hex);
  return (s) => `${ESC}38;2;${r};${g};${b}m${s}${ESC}0m`;
}

export function fbgHex(hex) {
  const [r, g, b] = hexToRgb(hex);
  return (s) => `${ESC}38;2;${r};${g};${b};48;2;${r};${g};${b}m${s}${ESC}0m`;
}

let _theme = THEMES[DEFAULT_THEME];

export function setAnsiTheme(themeSpec) {
  if (themeSpec) _theme = themeSpec;
}

export const C = {
  reset: (s) => `${ESC}0m${s}`,
  bold: (s) => `${ESC}1m${s}${ESC}0m`,
  dim: (s) => `${ESC}2m${s}${ESC}0m`,
  italic: (s) => `${ESC}3m${s}${ESC}0m`,
  underline: (s) => `${ESC}4m${s}${ESC}0m`,
  coral: (s) => fgHex(_theme.primary)(s),
  coralBright: (s) => `${ESC}1m${fgHex(_theme.secondary)(s)}`,
  banner: (s) => `${ESC}1m${fgHex(_theme.primary)(s)}`,
  warmWhite: (s) => fgHex(_theme.fg)(s),
  muted: (s) => fgHex(_theme.muted)(s),
  faint: (s) => fgHex(_theme.faint)(s),
  green: (s) => fgHex(_theme.ok)(s),
  greenDim: (s) => fgHex(_theme.ok)(s),
  red: (s) => fgHex(_theme.err)(s),
  redBright: (s) => `${ESC}1m${fgHex(_theme.err)(s)}`,
  amber: (s) => fgHex(_theme.warn)(s),
  amberDim: (s) => fgHex(_theme.warn)(s),
  blue: (s) => fgHex(_theme.primary)(s),
  cyan: (s) => fgHex(_theme.secondary)(s),
  cyanDim: (s) => fgHex(_theme.primaryBorder)(s),
  magenta: (s) => fgHex(_theme.subAccent)(s),
  magentaDim: (s) => fgHex(_theme.subAccent)(s),
  panel: (s) => fgHex(_theme.primaryBorder)(s),
};

const ANSI_RE = /\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;

export function stripAnsi(str) {
  return String(str || "").replace(ANSI_RE, "");
}

/**
 * Compute terminal column width of a string (ignoring ANSI escapes).
 * Matches xterm.js cell widths (symbols like ✓ ✗ ⚠ ● ▸ ▶ are 1 cell wide).
 */
export function visibleWidth(str) {
  const plain = stripAnsi(str);
  let w = 0;
  for (const ch of plain) {
    const cp = ch.codePointAt(0);
    if (cp === 0xfe0f || cp === 0x200d) continue;
    if (
      (cp >= 0x1100 && cp <= 0x115f) ||
      (cp >= 0x2e80 && cp <= 0xa4cf) ||
      (cp >= 0xac00 && cp <= 0xd7a3) ||
      (cp >= 0xf900 && cp <= 0xfaff) ||
      (cp >= 0xfe10 && cp <= 0xfe19) ||
      (cp >= 0xfe30 && cp <= 0xfe6f) ||
      (cp >= 0xff00 && cp <= 0xff60) ||
      (cp >= 0xffe0 && cp <= 0xffe6) ||
      (cp >= 0x1f300 && cp <= 0x1faff)
    ) {
      w += 2;
    } else {
      w += 1;
    }
  }
  return w;
}

/**
 * Format inline markdown spans (bold, italic, inline code, links) on a single line.
 */
export function formatInlineMarkdown(text) {
  if (!text) return "";
  const codeSpans = [];
  let out = text.replace(/`([^`]+)`/g, (_, code) => {
    const idx = codeSpans.length;
    codeSpans.push(C.cyan(code));
    return `\x00CODE${idx}\x00`;
  });

  // Markdown links: [label](url)
  out = out.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, url) => {
    return `${C.underline(C.blue(label))} ${C.faint(`(${url})`)}`;
  });

  // Bold: **text** or __text__
  out = out.replace(/\*\*(.+?)\*\*/g, (_, s) => C.bold(C.warmWhite(s)));
  out = out.replace(/__(.+?)__/g, (_, s) => C.bold(C.warmWhite(s)));

  // Italic: *text*
  out = out.replace(/(^|[^\w*])\*([^*]+?)\*([^\w*]|$)/g, (_, pre, s, post) => {
    return `${pre}${C.italic(C.muted(s))}${post}`;
  });

  out = out.replace(/\x00CODE(\d+)\x00/g, (_, idx) => codeSpans[Number(idx)] || "");
  return out;
}

/**
 * Format a single complete markdown line (non-fenced) into ANSI.
 */
export function formatMarkdownLine(line) {
  if (!line) return "";

  const headingMatch = line.match(/^(#{1,6})\s+(.+)$/);
  if (headingMatch) {
    const level = headingMatch[1].length;
    const text = stripAnsi(formatInlineMarkdown(headingMatch[2]));
    return level <= 2 ? C.coralBright(text) : C.bold(C.warmWhite(text));
  }

  if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
    return C.panel("────────────────────────────────────────");
  }

  const quoteMatch = line.match(/^(\s*)>\s?(.*)$/);
  if (quoteMatch) {
    return `${quoteMatch[1]}${C.coral("▎")} ${C.muted(formatInlineMarkdown(quoteMatch[2]))}`;
  }

  const bulletMatch = line.match(/^(\s*)[-*+]\s+(.*)$/);
  if (bulletMatch) {
    return `${bulletMatch[1]}${C.coral("•")} ${formatInlineMarkdown(bulletMatch[2])}`;
  }

  const numMatch = line.match(/^(\s*)(\d+)\.\s+(.*)$/);
  if (numMatch) {
    return `${numMatch[1]}${C.amber(numMatch[2] + ".")} ${formatInlineMarkdown(numMatch[3])}`;
  }

  return formatInlineMarkdown(line);
}

function hasUnclosedInlineMarkers(str) {
  const backtickCount = (str.match(/`/g) || []).length;
  if (backtickCount % 2 === 1) return true;
  const boldCount = (str.match(/\*\*/g) || []).length;
  if (boldCount % 2 === 1) return true;
  const singleStarCount = (str.replace(/\*\*/g, "").match(/\*/g) || []).length;
  if (singleStarCount % 2 === 1) return true;
  if (/\[[^\]]*$/.test(str) || /\]\([^)]*$/.test(str)) return true;
  if (str.endsWith("*")) return true;
  return false;
}

/**
 * Stateful streaming markdown-to-ANSI renderer.
 */
export class StreamingMarkdownRenderer {
  constructor(writeFn, indent = "  ") {
    this.write = writeFn;
    this.indent = indent;
    this.reset();
  }

  reset() {
    this.lineBuffer = "";
    this.inCodeBlock = false;
    this.codeLang = "";
    this.linePrefixEmitted = false;
  }

  push(chunk) {
    if (!chunk) return;
    const normalized = chunk.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    for (let i = 0; i < normalized.length; i++) {
      const ch = normalized[i];
      if (ch === "\n") {
        this._flushLine(true);
      } else {
        this.lineBuffer += ch;
        this._tryStreamSafePrefix();
      }
    }
  }

  finish() {
    if (this.lineBuffer.length > 0 || this.linePrefixEmitted) {
      this._flushLine(false);
      this.write("\r\n");
    }
    if (this.inCodeBlock) {
      this.write(`${this.indent}${C.panel("└────────────────────────────────────────")}\r\n`);
    }
    this.reset();
  }

  _canStreamLive() {
    if (this.inCodeBlock || this.linePrefixEmitted) return false;
    const trimmed = this.lineBuffer.trimStart();
    if (!trimmed) return false;
    if (/^(`{1,3}|#{1,6}|[-*+>|]|\d+\.?)$/.test(trimmed)) return false;
    if (/^(#{1,6}|[-*+>])\s/.test(trimmed) || /^\d+\.\s/.test(trimmed) || /^```/.test(trimmed)) {
      return false;
    }
    return !hasUnclosedInlineMarkers(this.lineBuffer);
  }

  _tryStreamSafePrefix() {
    if (!/[ \t,.;:!?)\]]$/.test(this.lineBuffer)) return;
    if (this.inCodeBlock) return;
    if (!this.linePrefixEmitted && !this._canStreamLive()) return;
    if (hasUnclosedInlineMarkers(this.lineBuffer)) return;

    if (!this.linePrefixEmitted) {
      this.write(this.indent);
      this.linePrefixEmitted = true;
    }

    const formatted = formatInlineMarkdown(this.lineBuffer);
    this.write(formatted);
    this.lineBuffer = "";
  }

  _flushLine(hasNewline) {
    const raw = this.lineBuffer;
    this.lineBuffer = "";

    if (this.linePrefixEmitted) {
      this.write(formatInlineMarkdown(raw) + (hasNewline ? "\r\n" : ""));
      this.linePrefixEmitted = false;
      return;
    }

    const fenceMatch = raw.match(/^\s*```(.*)$/);
    if (fenceMatch) {
      if (!this.inCodeBlock) {
        this.inCodeBlock = true;
        this.codeLang = (fenceMatch[1] || "").trim();
        const label = this.codeLang ? ` ${this.codeLang} ` : "";
        const ruleLen = Math.max(4, 38 - label.length);
        this.write(
          `${this.indent}${C.panel("┌─")}${C.cyan(label)}${C.panel("─".repeat(ruleLen))}` +
            (hasNewline ? "\r\n" : "")
        );
      } else {
        this.inCodeBlock = false;
        this.codeLang = "";
        this.write(
          `${this.indent}${C.panel("└────────────────────────────────────────")}` +
            (hasNewline ? "\r\n" : "")
        );
      }
      return;
    }

    if (this.inCodeBlock) {
      this.write(`${this.indent}${C.panel("│")} ${C.cyan(raw)}` + (hasNewline ? "\r\n" : ""));
      return;
    }

    if (raw === "") {
      this.write(hasNewline ? "\r\n" : "");
      return;
    }

    const formatted = formatMarkdownLine(raw);
    this.write(`${this.indent}${formatted}` + (hasNewline ? "\r\n" : ""));
  }
}

/**
 * Colorize a unified diff string for xterm output.
 */
export function renderUnifiedDiff(diffText, indent = "     ") {
  if (!diffText) return "";
  const lines = diffText.replace(/\r\n/g, "\n").split("\n");
  const out = [];
  for (const line of lines) {
    if (!line && out.length === lines.length - 1) continue;
    if (line.startsWith("+++") || line.startsWith("---")) {
      out.push(`${indent}${C.bold(C.muted(line))}`);
    } else if (line.startsWith("@@")) {
      out.push(`${indent}${C.cyan(line)}`);
    } else if (line.startsWith("+")) {
      out.push(`${indent}${C.green(line)}`);
    } else if (line.startsWith("-")) {
      out.push(`${indent}${C.red(line)}`);
    } else {
      out.push(`${indent}${C.faint(line)}`);
    }
  }
  return out.join("\r\n");
}

function truncatePlain(str, maxWidth) {
  if (visibleWidth(str) <= maxWidth) return str;
  const plain = stripAnsi(str);
  let out = "";
  let w = 0;
  for (const ch of plain) {
    const cw = visibleWidth(ch);
    if (w + cw > Math.max(1, maxWidth - 1)) break;
    out += ch;
    w += cw;
  }
  return out + "…";
}

function wrapPlainLine(line, maxWidth) {
  const expanded = String(line || "").replace(/\t/g, "  ");
  if (!expanded) return [""];
  const chunks = [];
  let cur = "";
  let curW = 0;
  for (const ch of expanded) {
    const cw = visibleWidth(ch);
    if (curW + cw > maxWidth && cur.length > 0) {
      chunks.push(cur);
      cur = ch;
      curW = cw;
    } else {
      cur += ch;
      curW += cw;
    }
  }
  if (cur.length > 0 || chunks.length === 0) chunks.push(cur);
  return chunks;
}

function padRightVisible(ansiStr, targetWidth) {
  const w = visibleWidth(ansiStr);
  if (w >= targetWidth) return ansiStr;
  return ansiStr + " ".repeat(targetWidth - w);
}

function buildRichBox({
  titleText,
  titleTarget = "",
  badge = "",
  subtitle = "",
  footerBadge = "",
  bodyLines = [],
  borderColor = C.cyanDim,
  width = 80,
  indent = "  ",
}) {
  const boxWidth = Math.max(38, Math.min(width, 108));
  const innerWidth = boxWidth - 4; // "│ " + content + " │"

  // Guarantee exact top border width == boxWidth even with long titles
  const leftFixedW = 4; // "╭─ " + " "
  const rightFixedW = badge ? visibleWidth(badge) + 4 : 2; // " <badge> ─╮" or "─╮"
  const availTitleW = Math.max(10, boxWidth - (leftFixedW + rightFixedW + 1)); // +1 min fill "─"

  let renderedTitle = titleText;
  if (titleTarget) {
    const baseW = visibleWidth(titleText) + 3; // " · "
    const maxTargetW = Math.max(4, availTitleW - baseW);
    const trimmedTarget =
      visibleWidth(titleTarget) > maxTargetW
        ? "…" + titleTarget.slice(Math.max(0, titleTarget.length - (maxTargetW - 1)))
        : titleTarget;
    renderedTitle = titleText + C.faint(" · ") + C.muted(trimmedTarget);
  }
  if (visibleWidth(renderedTitle) > availTitleW) {
    renderedTitle = C.warmWhite(truncatePlain(renderedTitle, availTitleW));
  }

  const leftStr = `${borderColor("╭─")} ${renderedTitle} `;
  const rightStr = badge
    ? ` ${badge} ${borderColor("─╮")}`
    : `${borderColor("─╮")}`;
  const fillCount = Math.max(
    1,
    boxWidth - visibleWidth(leftStr) - visibleWidth(rightStr)
  );
  const topLine = `${indent}${leftStr}${borderColor("─".repeat(fillCount))}${rightStr}`;

  const rows = [topLine];

  if (subtitle) {
    const safeSub = String(subtitle).replace(/\t/g, "  ");
    const subTrunc = visibleWidth(safeSub) > innerWidth
      ? C.muted(truncatePlain(safeSub, innerWidth))
      : safeSub;
    rows.push(
      `${indent}${borderColor("│")} ${padRightVisible(subTrunc, innerWidth)} ${borderColor("│")}`
    );
    rows.push(`${indent}${borderColor("├" + "─".repeat(boxWidth - 2) + "┤")}`);
  }

  for (const entry of bodyLines) {
    const lineStr = (typeof entry === "string" ? entry : entry.ansi).replace(/\t/g, "  ");
    const rawPlain = (typeof entry === "string" ? stripAnsi(entry) : entry.plain).replace(/\t/g, "  ");
    if (visibleWidth(lineStr) <= innerWidth) {
      rows.push(
        `${indent}${borderColor("│")} ${padRightVisible(lineStr, innerWidth)} ${borderColor("│")}`
      );
    } else if (typeof entry === "object" && entry.gutterWidth) {
      // Preserve code line-number gutter alignment when wrapping long code lines
      const gw = entry.gutterWidth;
      const codeBody = rawPlain.slice(gw);
      const contGutter = " ".repeat(Math.max(0, gw - 2)) + "│ ";
      const wrapped = wrapPlainLine(codeBody, Math.max(12, innerWidth - gw));
      wrapped.forEach((part, idx) => {
        const renderPart = entry.highlightFn
          ? entry.highlightFn(part)
          : entry.style
            ? entry.style(part)
            : part;
        const styled =
          idx === 0
            ? entry.gutterAnsi + renderPart
            : C.panel(contGutter) + renderPart;
        rows.push(
          `${indent}${borderColor("│")} ${padRightVisible(styled, innerWidth)} ${borderColor("│")}`
        );
      });
    } else {
      const wrapped = wrapPlainLine(rawPlain, innerWidth);
      const styleFn = typeof entry === "object" && entry.style ? entry.style : (s) => s;
      for (const part of wrapped) {
        const styled = styleFn(part);
        rows.push(
          `${indent}${borderColor("│")} ${padRightVisible(styled, innerWidth)} ${borderColor("│")}`
        );
      }
    }
  }

  let bottomLine = `${indent}${borderColor("╰" + "─".repeat(boxWidth - 2) + "╯")}`;
  if (footerBadge) {
    let rightFooter = ` ${footerBadge} ${borderColor("─╯")}`;
    if (visibleWidth(rightFooter) + 2 > boxWidth) {
      const trimmedFooter = truncatePlain(footerBadge, Math.max(4, boxWidth - 6));
      rightFooter = ` ${C.muted(trimmedFooter)} ${borderColor("─╯")}`;
    }
    const footerFill = Math.max(1, boxWidth - 1 - visibleWidth(rightFooter));
    bottomLine = `${indent}${borderColor("╰" + "─".repeat(footerFill))}${rightFooter}`;
  }
  rows.push(bottomLine);
  return rows.join("\r\n");
}

function getFileColorStyle(filename) {
  if (filename.endsWith("/")) return (s) => C.bold(C.blue(s));
  if (/\.(py|js|mjs|ts|tsx|jsx|go|rs)$/i.test(filename)) return C.cyan;
  if (/\.(json|toml|ya?ml|env|ini)$/i.test(filename)) return C.amber;
  if (/\.(md|txt|rst)$/i.test(filename)) return C.green;
  return C.warmWhite;
}

function parseSandboxOutput(output) {
  const raw = String(output || "").trim();
  const stripped = raw.startsWith("Output ") ? raw.slice(7).trim() : raw;
  const fields = [];
  const statusMatch = stripped.match(/status=['"]([^'"]+)['"]/);
  const stdoutMatch = stripped.match(/stdout=(['"])([\s\S]*?)\1(?:,\s*stderr=|,\s*result=|\))/);
  const stderrMatch = stripped.match(/stderr=(['"])([\s\S]*?)\1(?:,\s*result=|\))/);
  const resultMatch = stripped.match(/result=([^,)]+)/);

  if (statusMatch || stdoutMatch || stderrMatch || resultMatch) {
    if (statusMatch) fields.push({ k: "status", v: statusMatch[1] });
    if (stdoutMatch && stdoutMatch[2]) {
      fields.push({ k: "stdout", v: stdoutMatch[2].replace(/\\n/g, "\n") });
    }
    if (stderrMatch && stderrMatch[2]) {
      fields.push({ k: "stderr", v: stderrMatch[2].replace(/\\n/g, "\n") });
    }
    if (resultMatch && resultMatch[1] && resultMatch[1].trim() !== "None") {
      fields.push({ k: "result", v: resultMatch[1].trim() });
    }
  }
  return { raw: stripped, fields };
}

function parseSubagentOutput(output) {
  const lines = String(output || "")
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((l) => l.replace(/^\s{4,8}/, ""));

  let termination = "";
  let toolsCalled = "";
  const resultLines = [];
  let inResult = false;

  for (const l of lines) {
    const trimmed = l.trim();
    if (!inResult && trimmed.startsWith("Sub-agent ")) continue;
    if (!inResult && trimmed.startsWith("Termination:")) {
      termination = trimmed.slice("Termination:".length).trim();
      continue;
    }
    if (!inResult && trimmed.startsWith("Tools called:")) {
      toolsCalled = trimmed.slice("Tools called:".length).trim();
      continue;
    }
    if (!inResult && trimmed === "Result:") {
      inResult = true;
      continue;
    }
    if (inResult) resultLines.push(l);
    else if (trimmed) resultLines.push(l);
  }

  return { termination, toolsCalled, resultLines };
}

const TOOL_START_ORDER = {
  read_file: ["path", "offset", "limit"],
  write_file: ["path", "create_directories", "content"],
  edit_file: ["path", "replace_all", "old_string", "new_string"],
  shell: ["command", "timeout", "cwd"],
  list_dir: ["path", "include_hidden"],
  grep: ["path", "case_insensitive", "pattern"],
  glob: ["path", "pattern"],
  todos: ["id", "action", "content"],
  memory: ["action", "key", "value"],
  Sandbox_execute_code: ["language", "timeout", "code"],
};

const TOOL_SUMMARIZE_FIELDS = new Set(["content", "old_string", "new_string", "code"]);

const LANG_EXT_MAP = {
  ".py": "python",
  ".js": "javascript",
  ".mjs": "javascript",
  ".cjs": "javascript",
  ".jsx": "javascript",
  ".ts": "typescript",
  ".tsx": "typescript",
  ".json": "json",
  ".md": "markdown",
  ".sh": "bash",
  ".bash": "bash",
  ".zsh": "bash",
  ".ps1": "bash",
  ".yml": "yaml",
  ".yaml": "yaml",
  ".toml": "toml",
  ".rs": "rust",
  ".go": "go",
  ".java": "java",
  ".c": "c",
  ".h": "c",
  ".cpp": "cpp",
  ".hpp": "cpp",
  ".css": "css",
  ".html": "html",
  ".xml": "html",
  ".sql": "sql",
  ".txt": "text",
};

const CODE_KEYWORDS = new Set([
  "def", "class", "return", "import", "from", "as", "if", "elif", "else",
  "for", "while", "in", "not", "and", "or", "is", "try", "except", "finally",
  "with", "async", "await", "yield", "raise", "pass", "break", "continue",
  "lambda", "global", "nonlocal", "del", "assert",
  "function", "const", "let", "var", "export", "default", "switch", "case",
  "new", "this", "typeof", "instanceof", "throw", "catch", "extends",
  "interface", "type", "enum", "implements", "public", "private",
  "fn", "pub", "use", "mod", "struct", "impl", "match", "mut", "crate",
  "func", "package", "go", "defer", "select", "chan", "range",
  "SELECT", "FROM", "WHERE", "INSERT", "INTO", "VALUES", "UPDATE", "SET",
  "DELETE", "CREATE", "TABLE", "JOIN", "ON", "ORDER", "BY", "GROUP", "LIMIT",
]);

const CODE_BUILTINS = new Set([
  "True", "False", "None", "true", "false", "null", "undefined", "NaN",
  "self", "cls", "super", "print", "len", "range", "str", "int", "float",
  "bool", "list", "dict", "set", "tuple", "Exception", "ValueError", "TypeError",
  "console", "Promise", "Error", "Object", "Array", "Map", "Set", "Math", "JSON",
]);

export function guessLanguage(filePath = "") {
  const lower = String(filePath || "").toLowerCase();
  const dot = lower.lastIndexOf(".");
  if (dot >= 0) {
    const ext = lower.slice(dot);
    if (LANG_EXT_MAP[ext]) return LANG_EXT_MAP[ext];
  }
  const base = lower.split(/[\\/]/).pop() || "";
  if (base === "dockerfile") return "bash";
  if (base === "makefile") return "bash";
  return "text";
}

/**
 * Lightweight single-line syntax highlighter matching dark terminal themes.
 * Guarantees `stripAnsi(highlightCodeLine(line, lang)) === line`.
 */
export function highlightCodeLine(line, lang = "text") {
  const src = String(line ?? "");
  if (!src || !lang || lang === "text") return C.warmWhite(src);

  const hashCommentLangs = new Set(["python", "bash", "yaml", "toml"]);
  const slashCommentLangs = new Set(["javascript", "typescript", "rust", "go", "java", "c", "cpp", "css"]);

  if (lang === "markdown") {
    if (/^\s*#{1,6}\s/.test(src)) return C.bold(C.cyan(src));
    if (/^\s*[-*+]\s/.test(src) || /^\s*\d+\.\s/.test(src)) return C.warmWhite(src);
    if (/^\s*>/.test(src)) return C.muted(src);
    if (/^\s*```/.test(src)) return C.amber(src);
    return C.warmWhite(src);
  }

  let out = "";
  let i = 0;
  const n = src.length;

  while (i < n) {
    const ch = src[i];

    // Comments
    if (
      (ch === "#" && hashCommentLangs.has(lang)) ||
      (ch === "/" && src[i + 1] === "/" && slashCommentLangs.has(lang)) ||
      (ch === "-" && src[i + 1] === "-" && lang === "sql")
    ) {
      out += C.faint(src.slice(i));
      break;
    }

    // Strings ("...", '...', `...`)
    if (ch === '"' || ch === "'" || ch === "`") {
      let j = i + 1;
      while (j < n) {
        if (src[j] === "\\") {
          j += 2;
          continue;
        }
        if (src[j] === ch) {
          j++;
          break;
        }
        j++;
      }
      const strTok = src.slice(i, j);
      const afterStr = src.slice(j).trimStart();
      if (lang === "json" && ch === '"' && afterStr.startsWith(":")) {
        out += C.cyan(strTok);
      } else {
        out += C.green(strTok);
      }
      i = j;
      continue;
    }

    // Decorators
    if (ch === "@" && /[A-Za-z_]/.test(src[i + 1] || "")) {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_.]/.test(src[j])) j++;
      out += C.amber(src.slice(i, j));
      i = j;
      continue;
    }

    // Numbers
    if (/[0-9]/.test(ch) && (i === 0 || !/[A-Za-z0-9_]/.test(src[i - 1]))) {
      let j = i + 1;
      if (ch === "0" && (src[j] === "x" || src[j] === "X")) {
        j++;
        while (j < n && /[0-9a-fA-F_]/.test(src[j])) j++;
      } else {
        while (j < n && /[0-9._]/.test(src[j])) j++;
      }
      out += C.amber(src.slice(i, j));
      i = j;
      continue;
    }

    // Identifiers / keywords
    if (/[A-Za-z_]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[A-Za-z0-9_]/.test(src[j])) j++;
      const word = src.slice(i, j);
      if (CODE_KEYWORDS.has(word)) {
        out += C.magenta(word);
      } else if (CODE_BUILTINS.has(word)) {
        out += C.cyan(word);
      } else if (src[j] === "(") {
        out += C.cyan(word);
      } else if (/^[A-Z][A-Za-z0-9_]*$/.test(word)) {
        out += C.amber(word);
      } else {
        out += C.warmWhite(word);
      }
      i = j;
      continue;
    }

    // Punctuation / operators
    if ("{}[]()+-=*/<>!&|:%.,;?".includes(ch)) {
      out += C.muted(ch);
      i++;
      continue;
    }

    // Whitespace / other runs
    let j = i + 1;
    while (j < n && /\s/.test(src[j])) j++;
    out += C.warmWhite(src.slice(i, j));
    i = j;
  }

  return out;
}

function getToolIcon(name = "") {
  return name === "shell" ? "▶" : "▸";
}

function summarizeArgValue(key, value) {
  if (typeof value === "string") {
    const clean = value.replace(/\r\n/g, "\n").replace(/\r/g, "");
    if (TOOL_SUMMARIZE_FIELDS.has(key) || clean.length > 240) {
      const lineCount = clean ? clean.split("\n").length : 0;
      const byteCount = new TextEncoder().encode(clean).length;
      return `<${lineCount} lines | ${byteCount} bytes>`;
    }
    return clean.replace(/\n+/g, " ");
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/**
 * Render a Rich-style rounded ANSI box when a tool call starts (`● running`).
 */
export function renderToolStartBox(
  { call_id = "", name = "?", arguments: argsInput = {} } = {},
  { maxWidth = 84 } = {}
) {
  const displayName = name.startsWith("subagent_") ? `subagent · ${name.slice(9)}` : name;
  const icon = getToolIcon(name);
  const titleText = `${C.cyan(icon)} ${C.bold(C.cyan(displayName))}`;
  const callTag = call_id ? `[${String(call_id).slice(0, 8)}]` : "";
  const badge = callTag ? C.faint(callTag) : "";
  const footerBadge = C.amber("● running");

  const argsObj =
    argsInput && typeof argsInput === "object" && !Array.isArray(argsInput)
      ? argsInput
      : {};

  const order = TOOL_START_ORDER[name] || [];
  const orderedKeys = [
    ...order.filter((k) => Object.prototype.hasOwnProperty.call(argsObj, k)),
    ...Object.keys(argsObj).filter((k) => !order.includes(k)),
  ];

  const bodyLines = [];
  if (orderedKeys.length === 0) {
    bodyLines.push({
      plain: "(no arguments)",
      ansi: C.faint("(no arguments)"),
      style: C.faint,
    });
  } else {
    const maxKeyLen = Math.min(20, Math.max(4, ...orderedKeys.map((k) => k.length)));
    for (const k of orderedKeys) {
      const valStr = summarizeArgValue(k, argsObj[k]);
      const keyCol = k.padEnd(maxKeyLen, " ");
      const plain = `${keyCol}  ${valStr}`;
      bodyLines.push({
        plain,
        ansi: `${C.cyan(keyCol)}  ${C.warmWhite(valStr)}`,
        style: C.warmWhite,
      });
    }
  }

  return buildRichBox({
    titleText,
    badge,
    footerBadge,
    bodyLines,
    borderColor: C.cyanDim,
    width: maxWidth,
  });
}

/**
 * Render a Rich-style rounded ANSI box for any completed tool call.
 */
export function renderToolResultBox(
  {
    call_id = "",
    name = "?",
    params = "",
    args = {},
    success = true,
    output = "",
    error = "",
    metadata = {},
    diff = null,
    truncated = false,
    exit_code = null,
    duration = "",
  },
  { maxWidth = 84, maxPreviewLines = 24 } = {}
) {
  const ok = Boolean(success);
  const isSubagent = name.startsWith("subagent_");
  const isSandbox = name === "Sandbox_execute_code";
  const isShell = name === "shell";

  const borderColor = ok ? C.greenDim : C.red;
  const icon = getToolIcon(name);
  const displayName = isSubagent ? `subagent · ${name.slice(9)}` : name;
  const titleText = `${ok ? C.green(icon) : C.redBright(icon)} ${C.bold(
    ok ? C.green(displayName) : C.redBright(displayName)
  )}`;
  const titleTarget = isSubagent ? "" : metadata?.path || params || "";

  const badgeParts = [];
  if (call_id) badgeParts.push(C.faint(`[${String(call_id).slice(0, 8)}]`));
  if (isShell && exit_code !== null && exit_code !== undefined) {
    badgeParts.push(
      exit_code === 0 ? C.green(`exit ${exit_code}`) : C.redBright(`exit ${exit_code}`)
    );
  }
  if (duration) badgeParts.push(C.faint(duration));
  const badge = badgeParts.join(" ");
  const footerBadge = ok ? C.green("✓ done") : C.redBright("✗ failed");

  const cleanStr = (s) =>
    stripAnsi(String(s || ""))
      .replace(/\r\n/g, "\n")
      .replace(/\r/g, "")
      .replace(/\t/g, "  ")
      .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, "");
  const appendTruncatedWarning = (lines) => {
    if (truncated) {
      lines.push({
        ansi: C.amber("⚠ output truncated"),
        plain: "⚠ output truncated",
        style: C.amber,
      });
    }
    return lines;
  };

  if (isShell) {
    const cmdStr = cleanStr(args?.command || params || "").replace(/\n+/g, " ").trim();
    const ecLabel =
      exit_code !== null && exit_code !== undefined
        ? (exit_code === 0 ? C.green(`exit: ${exit_code}`) : C.redBright(`exit: ${exit_code}`))
        : ok
          ? C.green("exit: 0")
          : C.redBright("failed");
    const cwdPart = args?.cwd ? C.faint(` · cwd: ${args.cwd}`) : "";
    const subtitle = `${C.amber("$")} ${C.warmWhite(cmdStr || "(shell)")}  ${ecLabel}${cwdPart}`;

    const combined = cleanStr(output || error || "");
    const lines = combined.split("\n").filter((l, i, arr) => l !== "" || i < arr.length - 1);
    // Strip trailing "Exit code: N" added by backend shell.py since exit code is in header/badge
    if (lines.length && /^Exit code:\s*-?\d+$/.test(lines[lines.length - 1].trim())) {
      lines.pop();
    }
    const shown = lines.slice(0, maxPreviewLines);
    const bodyLines = [];
    if (!shown.length) {
      bodyLines.push({
        ansi: ok ? C.faint("(no output)") : C.red(cleanStr(error || "Command failed")),
        plain: ok ? "(no output)" : cleanStr(error || "Command failed"),
        style: ok ? C.faint : C.red,
      });
    } else {
      let inStderr = false;
      for (const l of shown) {
        if (l.trim() === "--- stderr ---") {
          inStderr = true;
          bodyLines.push({ ansi: C.amber("─── stderr ───"), plain: "─── stderr ───", style: C.amber });
        } else {
          const styleFn = inStderr || !ok ? C.red : C.warmWhite;
          bodyLines.push({ ansi: styleFn(l), plain: l, style: styleFn });
        }
      }
      if (lines.length > shown.length) {
        const more = `… ${lines.length - shown.length} more lines`;
        bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
      }
    }
    appendTruncatedWarning(bodyLines);
    return buildRichBox({
      titleText,
      titleTarget,
      badge,
      subtitle,
      footerBadge,
      bodyLines,
      borderColor,
      width: maxWidth,
    });
  }

  if (!ok) {
    const errText = cleanStr(error || "Tool execution failed");
    const outText = error && output ? cleanStr(output) : "";
    const errLines = errText.split("\n").slice(0, maxPreviewLines);
    const bodyLines = errLines.map((l) => ({
      ansi: C.red(l),
      plain: l,
      style: C.red,
    }));
    if (outText) {
      const rem = Math.max(2, maxPreviewLines - bodyLines.length);
      for (const l of outText.split("\n").slice(0, rem)) {
        bodyLines.push({ ansi: C.muted(l), plain: l, style: C.muted });
      }
    }
    appendTruncatedWarning(bodyLines);
    return buildRichBox({
      titleText,
      titleTarget,
      badge,
      footerBadge,
      bodyLines,
      borderColor: C.red,
      width: maxWidth,
    });
  }

  let subtitle = "";
  const bodyLines = [];
  const rawLines = cleanStr(output).split("\n");

  if (name === "list_dir") {
    const nonEmpty = rawLines.filter((l) => l.length > 0);
    const dirCount = nonEmpty.filter((l) => l.endsWith("/")).length;
    const fileCount = nonEmpty.length - dirCount;
    const totalEntries = metadata?.entries ?? nonEmpty.length;
    subtitle = C.muted(`${totalEntries} entries (${dirCount} dirs, ${fileCount} files)`);
    const shown = nonEmpty.slice(0, maxPreviewLines);
    for (const item of shown) {
      const isDir = item.endsWith("/");
      const styleFn = getFileColorStyle(item);
      const prefix = isDir ? C.blue("▸ ") : C.faint("· ");
      bodyLines.push({
        ansi: prefix + styleFn(item),
        plain: (isDir ? "▸ " : "· ") + item,
        style: styleFn,
      });
    }
    if (nonEmpty.length > shown.length) {
      const more = `… ${nonEmpty.length - shown.length} more items`;
      bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
    }
  } else if (name === "read_file") {
    const filePath = metadata?.path || args?.path || params || "";
    const lang = guessLanguage(filePath);
    let codeLines = rawLines;
    if (codeLines[0]?.startsWith("Showing lines ")) {
      codeLines = codeLines.slice(codeLines[1] === "" ? 2 : 1);
    }
    if (codeLines.length > 1 && codeLines[codeLines.length - 1] === "") {
      codeLines = codeLines.slice(0, -1);
    }
    if (metadata?.total_lines != null) {
      const s = metadata.shown_start ?? 1;
      const e = metadata.shown_end ?? metadata.total_lines;
      subtitle = C.muted(`lines ${s}-${e} of ${metadata.total_lines}`);
    } else if (codeLines.length) {
      subtitle = C.muted(`lines 1-${codeLines.length} of ${codeLines.length}`);
    }

    const shown = codeLines.slice(0, maxPreviewLines);
    const highlightFn = (part) => highlightCodeLine(part, lang);
    shown.forEach((line, idx) => {
      const m = line.match(/^\s*(\d+)\|(.*)$/);
      if (m) {
        const ln = m[1].padStart(4);
        const code = m[2];
        const gutterPlain = `${ln} │ `;
        const gutterAnsi = `${C.faint(ln)} ${C.panel("│")} `;
        bodyLines.push({
          ansi: gutterAnsi + highlightFn(code),
          plain: gutterPlain + code,
          gutterWidth: gutterPlain.length,
          gutterAnsi,
          highlightFn,
          style: C.warmWhite,
        });
      } else {
        const ln = String(idx + 1).padStart(4);
        const gutterPlain = `${ln} │ `;
        const gutterAnsi = `${C.faint(ln)} ${C.panel("│")} `;
        bodyLines.push({
          ansi: gutterAnsi + highlightFn(line),
          plain: gutterPlain + line,
          gutterWidth: gutterPlain.length,
          gutterAnsi,
          highlightFn,
          style: C.warmWhite,
        });
      }
    });
    if (codeLines.length > shown.length) {
      const more = `… ${codeLines.length - shown.length} more lines`;
      bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
    }
  } else if (name === "glob") {
    const nonEmpty = rawLines.filter((l) => l.length > 0);
    const matches = metadata?.matches ?? nonEmpty.length;
    subtitle = `${C.cyan(`▸ ${matches} matches`)}`;
    const shown = nonEmpty.slice(0, maxPreviewLines);
    for (const file of shown) {
      const styleFn = getFileColorStyle(file);
      bodyLines.push({
        ansi: `${C.faint("·")} ${styleFn(file)}`,
        plain: `· ${file}`,
        style: styleFn,
      });
    }
    if (nonEmpty.length > shown.length) {
      const more = `… ${nonEmpty.length - shown.length} more matches`;
      bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
    }
  } else if (name === "grep") {
    const matches = metadata?.matches ?? "?";
    const filesSearched = metadata?.files_searched ?? "?";
    subtitle = `${C.cyan(`▸ ${matches} matches`)}${C.faint("  |  ")}${C.muted(`${filesSearched} files`)}`;
    const nonEmpty = rawLines.filter((l) => l.length > 0);
    const shown = nonEmpty.slice(0, maxPreviewLines);
    for (const line of shown) {
      if (line.startsWith("=== ") && line.endsWith(" ===")) {
        bodyLines.push({ ansi: C.bold(C.cyan(line)), plain: line, style: C.cyan });
      } else {
        const m = line.match(/^(\d+):(.*)$/);
        if (m) {
          const ln = m[1].padStart(4);
          bodyLines.push({
            ansi: `${C.amber(ln)}${C.faint(":")} ${C.warmWhite(m[2])}`,
            plain: `${ln}: ${m[2]}`,
            style: C.warmWhite,
          });
        } else {
          bodyLines.push({ ansi: C.warmWhite(line), plain: line, style: C.warmWhite });
        }
      }
    }
    if (nonEmpty.length > shown.length) {
      const more = `… ${nonEmpty.length - shown.length} more lines`;
      bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
    }
  } else if ((name === "write_file" || name === "edit_file") && diff) {
    const diffLines = diff
      .replace(/\r\n/g, "\n")
      .split("\n")
      .filter((l, i, arr) => l || i < arr.length - 1);
    const added = diffLines.filter((l) => l.startsWith("+") && !l.startsWith("+++")).length;
    const removed = diffLines.filter((l) => l.startsWith("-") && !l.startsWith("---")).length;
    const summary = output ? cleanStr(output).split("\n")[0] : "";
    subtitle = `${C.muted(summary)} ${C.green(`+${added}`)} ${C.red(`-${removed}`)}`.trim();

    const shown = diffLines.slice(0, maxPreviewLines);
    for (const dl of shown) {
      let styleFn = C.faint;
      if (dl.startsWith("+++") || dl.startsWith("---")) styleFn = C.muted;
      else if (dl.startsWith("@@")) styleFn = C.cyan;
      else if (dl.startsWith("+")) styleFn = C.green;
      else if (dl.startsWith("-")) styleFn = C.red;
      bodyLines.push({ ansi: styleFn(dl), plain: dl, style: styleFn });
    }
    if (diffLines.length > shown.length) {
      const more = `… ${diffLines.length - shown.length} more diff lines`;
      bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
    }
  } else if (name === "web_search") {
    const query = args?.query || metadata?.query || params || "";
    const nonEmpty = rawLines.filter((l) => l.length > 0);
    const count =
      metadata?.results ??
      metadata?.count ??
      nonEmpty.filter((l) => /^\d+[.)]\s/.test(l.trim())).length;
    subtitle = `${C.cyan(`▸ "${query}"`)}${count ? C.faint("  |  ") + C.muted(`${count} results`) : ""}`;
    const shown = nonEmpty.slice(0, maxPreviewLines);
    if (!shown.length) {
      bodyLines.push({ ansi: C.faint("(no results)"), plain: "(no results)", style: C.faint });
    } else {
      for (const l of shown) {
        const isUrl = /^https?:\/\//i.test(l.trim()) || l.includes("http://") || l.includes("https://");
        const styleFn = isUrl ? C.cyan : /^\d+[.)]\s/.test(l.trim()) ? C.warmWhite : C.muted;
        bodyLines.push({ ansi: styleFn(l), plain: l, style: styleFn });
      }
      if (nonEmpty.length > shown.length) {
        const more = `… ${nonEmpty.length - shown.length} more lines`;
        bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
      }
    }
  } else if (name === "web_fetch") {
    const url = args?.url || metadata?.url || params || "";
    const statusCode = metadata?.status_code ?? metadata?.status;
    const byteCount = metadata?.bytes ?? metadata?.content_length ?? cleanStr(output).length;
    const subParts = [];
    if (statusCode != null) subParts.push(`HTTP ${statusCode}`);
    if (byteCount != null) subParts.push(`${byteCount} bytes`);
    if (url) subParts.push(url);
    subtitle = subParts.length ? `${C.cyan("▸")} ${C.muted(subParts.join("  |  "))}` : "";
    const trimmed = rawLines.filter((l, i, arr) => l !== "" || i < arr.length - 1);
    const shown = trimmed.slice(0, maxPreviewLines);
    if (!shown.length) {
      bodyLines.push({ ansi: C.faint("(empty response)"), plain: "(empty response)", style: C.faint });
    } else {
      for (const l of shown) {
        bodyLines.push({ ansi: C.warmWhite(l), plain: l, style: C.warmWhite });
      }
      if (trimmed.length > shown.length) {
        const more = `… ${trimmed.length - shown.length} more lines`;
        bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
      }
    }
  } else if (name === "todos") {
    const action = args?.action || metadata?.action || "list";
    subtitle = C.cyan(`▸ ${action}`);
    const nonEmpty = rawLines.filter((l) => l.length > 0);
    const shown = nonEmpty.slice(0, maxPreviewLines);
    if (!shown.length) {
      bodyLines.push({ ansi: C.faint("(no todos)"), plain: "(no todos)", style: C.faint });
    } else {
      for (const l of shown) {
        let styleFn = C.warmWhite;
        if (/\[x\]|completed|✓/i.test(l)) styleFn = C.green;
        else if (/\[-\]|in_progress/i.test(l)) styleFn = C.amber;
        bodyLines.push({ ansi: styleFn(l), plain: l, style: styleFn });
      }
      if (nonEmpty.length > shown.length) {
        const more = `… ${nonEmpty.length - shown.length} more items`;
        bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
      }
    }
  } else if (name === "memory") {
    const action = args?.action || metadata?.action || "memory";
    const key = args?.key || metadata?.key || "";
    const foundTag =
      metadata?.found === true
        ? C.green("✓ found")
        : metadata?.found === false
          ? C.redBright("✗ missing")
          : "";
    subtitle = [C.cyan(`▸ ${action}`), key ? C.warmWhite(key) : "", foundTag]
      .filter(Boolean)
      .join(C.faint("  |  "));
    const nonEmpty = rawLines.filter((l) => l.length > 0);
    const shown = nonEmpty.slice(0, maxPreviewLines);
    if (!shown.length) {
      bodyLines.push({ ansi: C.faint("(empty)"), plain: "(empty)", style: C.faint });
    } else {
      for (const l of shown) {
        bodyLines.push({ ansi: C.warmWhite(l), plain: l, style: C.warmWhite });
      }
    }
  } else if (isSandbox) {
    const subParts = [];
    if (args?.timeout_seconds != null) subParts.push(`timeout ${args.timeout_seconds}s`);
    if (args?.memory_limit_mb != null) subParts.push(`mem ${args.memory_limit_mb}MB`);
    if (args?.allow_net != null) subParts.push(`net ${args.allow_net ? "on" : "off"}`);
    subtitle = subParts.length ? C.muted(subParts.join(" · ")) : C.muted("pyodide sandbox");

    if (args?.code) {
      const codeLang = args?.language || "python";
      const codePreview = String(args.code).replace(/\r\n/g, "\n").split("\n").slice(0, 4);
      for (const cl of codePreview) {
        bodyLines.push({
          ansi: `${C.faint("›")} ${highlightCodeLine(cl, codeLang)}`,
          plain: `› ${cl}`,
          style: C.cyan,
        });
      }
      bodyLines.push({ ansi: C.panel("─".repeat(24)), plain: "─".repeat(24), style: C.panel });
    }

    const parsed = parseSandboxOutput(output);
    if (parsed.fields.length) {
      for (const f of parsed.fields) {
        const valLines = f.v.split("\n");
        valLines.forEach((vl, idx) => {
          const prefix = idx === 0 ? `${f.k}: ` : " ".repeat(f.k.length + 2);
          const color = f.k === "stderr" ? C.red : f.k === "status" ? C.amber : C.warmWhite;
          bodyLines.push({
            ansi: (idx === 0 ? C.muted(`${f.k}: `) : " ".repeat(f.k.length + 2)) + color(vl),
            plain: prefix + vl,
            style: color,
          });
        });
      }
    } else {
      for (const l of parsed.raw.split("\n").slice(0, maxPreviewLines)) {
        bodyLines.push({ ansi: C.warmWhite(l), plain: l, style: C.warmWhite });
      }
    }
  } else if (isSubagent) {
    const parsed = parseSubagentOutput(output);
    const subParts = [];
    if (parsed.termination) subParts.push(`status: ${parsed.termination}`);
    if (parsed.toolsCalled) subParts.push(`tools: ${parsed.toolsCalled}`);
    if (subParts.length) subtitle = C.muted(subParts.join(" · "));

    const trimmed = parsed.resultLines.filter((l, i, arr) => l !== "" || (i > 0 && i < arr.length - 1));
    const shown = trimmed.slice(0, maxPreviewLines);
    for (const l of shown) {
      const formatted = formatMarkdownLine(l);
      bodyLines.push({ ansi: formatted, plain: stripAnsi(formatted), style: C.warmWhite });
    }
    if (trimmed.length > shown.length) {
      const more = `… ${trimmed.length - shown.length} more lines`;
      bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
    }
  } else {
    const trimmedLines = rawLines.filter((l, i, arr) => l !== "" || i < arr.length - 1);
    const shown = trimmedLines.slice(0, maxPreviewLines);
    if (!shown.length) {
      bodyLines.push({
        ansi: C.faint("(no output)"),
        plain: "(no output)",
        style: C.faint,
      });
    } else {
      for (const l of shown) {
        bodyLines.push({ ansi: C.warmWhite(l), plain: l, style: C.warmWhite });
      }
      if (trimmedLines.length > shown.length) {
        const more = `… ${trimmedLines.length - shown.length} more lines`;
        bodyLines.push({ ansi: C.faint(more), plain: more, style: C.faint });
      }
    }
  }

  appendTruncatedWarning(bodyLines);

  return buildRichBox({
    titleText,
    titleTarget,
    badge,
    subtitle,
    footerBadge,
    bodyLines,
    borderColor,
    width: maxWidth,
  });
}

/**
 * Parse backend `str(TokenUsage(...))` string into numeric fields.
 */
export function parseUsageString(usageStr) {
  if (!usageStr || usageStr === "None") return null;
  if (typeof usageStr === "object") return usageStr;
  const pick = (key) => {
    const m = String(usageStr).match(new RegExp(`${key}\\s*=\\s*(\\d+)`));
    return m ? Number(m[1]) : 0;
  };
  const prompt_tokens = pick("prompt_tokens");
  const completion_tokens = pick("completion_tokens");
  const total_tokens = pick("total_tokens");
  const cached_tokens = pick("cached_tokens");
  const reasoning_tokens = pick("reasoning_tokens");
  if (
    prompt_tokens === 0 &&
    completion_tokens === 0 &&
    total_tokens === 0 &&
    cached_tokens === 0 &&
    reasoning_tokens === 0
  ) {
    return null;
  }
  return {
    prompt_tokens,
    completion_tokens,
    total_tokens,
    cached_tokens,
    reasoning_tokens,
  };
}

/**
 * Render the parent TUI intro banner + rounded session info panel.
 */
export function renderWelcomeBanner({
  title = "Agentic Coding",
  model = "configured on server",
  approval = "on-request",
  themeName = _theme.name,
  themeKey = _theme.key,
  cwd = ".",
  maxWidth = 76,
} = {}) {
  const rows = [
    "",
    ...BANNER_ART.split("\r\n").map((line) => C.banner(line)),
    "",
  ];

  const infoBox = buildRichBox({
    titleText: C.bold(C.cyan(title)),
    borderColor: C.panel,
    width: Math.min(Math.max(54, maxWidth), 82),
    bodyLines: [
      {
        ansi: `${C.muted("Model".padEnd(10))} ${C.warmWhite(model)}`,
        plain: `${"Model".padEnd(10)} ${model}`,
      },
      {
        ansi: `${C.muted("Approval".padEnd(10))} ${C.warmWhite(approval)}`,
        plain: `${"Approval".padEnd(10)} ${approval}`,
      },
      {
        ansi: `${C.muted("Theme".padEnd(10))} ${C.warmWhite(`${themeName} (${themeKey})`)}`,
        plain: `${"Theme".padEnd(10)} ${themeName} (${themeKey})`,
      },
      {
        ansi: `${C.muted("CWD".padEnd(10))} ${C.warmWhite(cwd)}`,
        plain: `${"CWD".padEnd(10)} ${cwd}`,
      },
      { ansi: "", plain: "" },
      {
        ansi: C.dim(C.italic(C.muted("Type a message or /help to get started · /theme to switch themes"))),
        plain: "Type a message or /help to get started · /theme to switch themes",
      },
    ],
  });

  rows.push(infoBox);
  rows.push("");
  return rows.join("\r\n");
}

/**
 * Render the `/theme` rounded panel with live palette swatches matching parent UI/tui.py.
 */
export function renderThemesTable(themesList, activeKey, maxWidth = 84) {
  const activeSpec = themesList.find((t) => t.key === activeKey) || themesList[0];
  const boxWidth = Math.min(Math.max(68, maxWidth), 108);
  const innerWidth = boxWidth - 4;
  const bodyLines = [];

  themesList.forEach((spec, i) => {
    const isActive = spec.key === activeKey;
    const num = String(i + 1).padStart(2);
    const marker = isActive ? C.green("● ") : "  ";
    const keyPad = spec.key.padEnd(18);
    const namePad = spec.name.padEnd(17);
    const swatchColors = [
      spec.bgCanvas,
      spec.bgSurface,
      spec.primary,
      spec.secondary,
      spec.subAccent,
      spec.ok,
      spec.warn,
      spec.err,
    ];
    const swatches = swatchColors.map((hex) => fbgHex(hex)("██")).join(" ");
    const swatchPlain = swatchColors.map(() => "██").join(" ");
    const prefixPlain = `${num} ${isActive ? "● " : "  "}${keyPad} ${namePad} ${swatchPlain}`;
    const descAvail = innerWidth - prefixPlain.length - 2;

    if (descAvail >= 16) {
      const desc = truncatePlain(spec.description, descAvail);
      const ansi = `${C.muted(num)} ${marker}${isActive ? C.coral(keyPad) : C.warmWhite(keyPad)} ${isActive ? C.cyan(namePad) : C.muted(namePad)} ${swatches}  ${C.faint(desc)}`;
      const plain = `${prefixPlain}  ${desc}`;
      bodyLines.push({ ansi, plain });
    } else {
      // Keep swatches on a dedicated line that ALWAYS fits innerWidth so buildRichBox never strips ANSI
      const ansi = `${C.muted(num)} ${marker}${isActive ? C.coral(keyPad) : C.warmWhite(keyPad)} ${isActive ? C.cyan(namePad) : C.muted(namePad)} ${swatches}`;
      bodyLines.push({ ansi, plain: prefixPlain });
      const desc = truncatePlain(spec.description, Math.max(12, innerWidth - 6));
      bodyLines.push({
        ansi: `      ${C.faint(desc)}`,
        plain: `      ${desc}`,
        style: C.faint,
      });
    }
  });
  bodyLines.push({ ansi: "", plain: "" });
  bodyLines.push({
    ansi: `${C.cyan("▸")} ${C.muted("Use")} ${C.coral("/theme <key|number>")} ${C.muted("(e.g. /theme catppuccin-mocha or /theme 2)")}`,
    plain: "▸ Use /theme <key|number> (e.g. /theme catppuccin-mocha or /theme 2)",
  });

  return buildRichBox({
    titleText: C.bold(C.cyan(`Themes · Active: ${activeSpec?.name || activeKey}`)),
    borderColor: C.panel,
    width: boxWidth,
    bodyLines,
  });
}
