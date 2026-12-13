import { C, renderThemesTable } from "./ansi.js";
import { listThemes, resolveTheme } from "./themes.js";

export const COMMANDS = [
  { name: "/help", args: "", desc: "Show commands and shortcuts" },
  { name: "/theme", args: "[key|number]", desc: "List or switch TUI color theme" },
  { name: "/new", args: "[fake]", desc: "Create and switch to a new session" },
  { name: "/clear", args: "", desc: "Clear context and loop detector" },
  { name: "/stats", args: "", desc: "Show session turn, message & token stats" },
  { name: "/mcp", args: "", desc: "Show connected MCP servers" },
  { name: "/tools", args: "[filter]", desc: "List available tools" },
  { name: "/save", args: "", desc: "Save active session to disk" },
  { name: "/sessions", args: "", desc: "List active and saved sessions" },
  { name: "/resume", args: "<session_id>", desc: "Resume a saved session" },
  { name: "/checkpoint", args: "", desc: "Create a checkpoint snapshot" },
  { name: "/restore", args: "<checkpoint_id>", desc: "Restore from a checkpoint" },
  { name: "/model", args: "[name]", desc: "Show or switch active model" },
  {
    name: "/approval",
    args: "[on-request|on-failure|auto|never|yolo]",
    desc: "Show or switch approval policy",
  },
  {
    name: "/reasoning",
    args: "[low|medium|high]",
    desc: "Show or switch reasoning effort",
  },
  { name: "/config", args: "", desc: "Show current session configuration" },
];

export function parseSlashCommand(input) {
  const trimmed = (input || "").trim();
  if (!trimmed.startsWith("/")) return null;
  const parts = trimmed.split(/\s+/);
  const cmd = parts[0].toLowerCase();
  const args = parts.slice(1);
  const rawArgs = trimmed.slice(parts[0].length).trim();
  return { cmd, args, rawArgs };
}

export function getCommandSuggestions(input) {
  const trimmed = (input || "").trimStart();
  if (!trimmed.startsWith("/")) return [];
  const token = trimmed.split(/\s+/)[0].toLowerCase();
  if (trimmed.includes(" ")) {
    const exact = COMMANDS.find((c) => c.name === token);
    return exact ? [exact] : [];
  }
  return COMMANDS.filter((c) => c.name.startsWith(token));
}

export function completeSlashCommand(input) {
  const trimmed = (input || "").trimStart();
  if (!trimmed.startsWith("/") || trimmed.includes(" ")) return input;
  const matches = getCommandSuggestions(trimmed);
  if (matches.length === 1) {
    return matches[0].args ? `${matches[0].name} ` : matches[0].name;
  }
  if (matches.length > 1) {
    // Longest common prefix
    let prefix = matches[0].name;
    for (const m of matches.slice(1)) {
      while (!m.name.startsWith(prefix)) {
        prefix = prefix.slice(0, -1);
      }
    }
    return prefix;
  }
  return input;
}

/**
 * Execute a parsed slash command and print formatted ANSI output.
 */
export async function executeSlashCommand(parsed, ctx) {
  const {
    api,
    term,
    getSessionId,
    setSessionId,
    ensureSession,
    refreshMeta,
    refreshPanels,
    recordCheckpoint,
    getThemeKey,
    setTheme,
    switchSession,
  } = ctx;

  const writeln = (line = "") => term.writeln(line);

  switch (parsed.cmd) {
    case "/help": {
      writeln("  " + C.coralBright("Available Commands"));
      for (const c of COMMANDS) {
        const label = c.args ? `${c.name} ${c.args}` : c.name;
        writeln(`    ${C.cyan(label.padEnd(36))} ${C.muted(c.desc)}`);
      }
      writeln("");
      writeln("  " + C.coralBright("Shortcuts"));
      writeln(`    ${C.warmWhite("Up / Down".padEnd(20))} ${C.muted("Browse command history")}`);
      writeln(`    ${C.warmWhite("Tab".padEnd(20))} ${C.muted("Autocomplete slash command")}`);
      writeln(`    ${C.warmWhite("Ctrl+L".padEnd(20))} ${C.muted("Clear terminal screen")}`);
      writeln(`    ${C.warmWhite("Ctrl+C".padEnd(20))} ${C.muted("Cancel input or abort active stream")}`);
      writeln(`    ${C.warmWhite("Ctrl+B".padEnd(20))} ${C.muted("Toggle sidebar")}`);
      return true;
    }

    case "/theme":
    case "/themes": {
      const themesList = listThemes();
      const currentKey = getThemeKey?.() || "tokyo-night";
      if (!parsed.rawArgs) {
        const cols = term.term?.cols || 86;
        writeln(renderThemesTable(themesList, currentKey, Math.min(Math.max(68, cols - 4), 108)));
        return true;
      }
      const spec = resolveTheme(parsed.rawArgs);
      if (!spec) {
        const validKeys = themesList.map((t) => t.key).join(", ");
        writeln(`  ${C.red("Unknown theme:")} ${parsed.rawArgs}`);
        writeln(`  ${C.muted("Available themes:")} ${C.cyan(validKeys)}`);
        return true;
      }
      setTheme?.(spec.key);
      writeln(
        `  ${C.green("✓")} Theme changed to: ${C.cyan(spec.name)} ${C.faint(`(${spec.key}) (saved preference)`)}`
      );
      return true;
    }

    case "/new": {
      const fake = parsed.args[0] === "fake";
      const res = await api.createSession(fake);
      if (switchSession) {
        await switchSession(res.session_id, { mode: fake ? "new-fake" : "new" });
      } else {
        setSessionId(res.session_id);
        writeln(
          `  ${C.green("✓")} New ${fake ? "fake " : ""}session: ${C.cyan(res.session_id)}`
        );
        await refreshMeta();
        await refreshPanels();
      }
      return true;
    }

    case "/clear": {
      const sid = await ensureSession();
      await api.clearSession(sid);
      term.term.clear?.();
      writeln(`  ${C.green("✓")} Context and loop detector cleared (${C.faint(sid.slice(0, 8))})`);
      await refreshMeta();
      return true;
    }

    case "/stats": {
      const sid = await ensureSession();
      const s = await api.getSessionStats(sid);
      const u = s.token_usage || {};
      writeln("  " + C.coralBright("Session Stats"));
      writeln(`    ${C.muted("Session ID:")}    ${C.cyan(s.session_id)}`);
      writeln(`    ${C.muted("Turns:")}         ${C.warmWhite(String(s.turn_count ?? 0))}`);
      writeln(`    ${C.muted("Messages:")}      ${C.warmWhite(String(s.message_count ?? 0))}`);
      writeln(`    ${C.muted("Tools:")}         ${C.warmWhite(String(s.tools_count ?? 0))}`);
      writeln(`    ${C.muted("MCP servers:")}   ${C.warmWhite(String(s.mcp_servers ?? 0))}`);
      writeln(
        `    ${C.muted("Tokens:")}        prompt=${u.prompt_tokens || 0} completion=${u.completion_tokens || 0} total=${C.amber(String(u.total_tokens || 0))}`
      );
      await refreshMeta();
      return true;
    }

    case "/mcp": {
      const sid = await ensureSession();
      const res = await api.getSessionMcp(sid);
      const servers = res.servers || [];
      writeln(`  ${C.coralBright("MCP Servers")} ${C.faint(`(${servers.length})`)}`);
      if (!servers.length) {
        writeln(`    ${C.muted("No MCP servers configured.")}`);
      } else {
        for (const srv of servers) {
          const ok = String(srv.status || "").toLowerCase().includes("connect");
          writeln(
            `    ${ok ? C.green("●") : C.amber("○")} ${C.warmWhite(srv.name)} ${C.faint(`(${srv.status}, ${srv.tools} tools)`)}`
          );
        }
      }
      return true;
    }

    case "/tools": {
      const sid = getSessionId() || null;
      const res = await api.listTools(sid);
      const filter = parsed.rawArgs.toLowerCase();
      const tools = (res.tools || []).filter(
        (t) =>
          !filter ||
          t.name.toLowerCase().includes(filter) ||
          (t.kind || "").toLowerCase().includes(filter)
      );
      writeln(`  ${C.coralBright("Tools")} ${C.faint(`(${tools.length})`)}`);
      for (const t of tools) {
        const desc = (t.description || "").replace(/\s+/g, " ").slice(0, 68);
        writeln(
          `    ${C.cyan(t.name.padEnd(28))} ${C.amber(`[${t.kind}]`.padEnd(10))} ${C.muted(desc)}`
        );
      }
      return true;
    }

    case "/save": {
      const sid = await ensureSession();
      await api.saveSession(sid);
      writeln(`  ${C.green("✓")} Saved session ${C.cyan(sid)}`);
      await refreshPanels();
      return true;
    }

    case "/sessions": {
      const [activeRes, savedRes] = await Promise.all([
        api.listSessions(),
        api.listSavedSessions(),
      ]);
      const active = activeRes.sessions || [];
      const saved = savedRes.sessions || [];
      writeln(`  ${C.coralBright("Active Sessions")} ${C.faint(`(${active.length})`)}`);
      for (const s of active) {
        const cur = s.session_id === getSessionId() ? C.green(" (current)") : "";
        writeln(`    ${C.cyan(s.session_id)} ${C.faint(`[${s.state}]`)}${cur}`);
      }
      writeln(`  ${C.coralBright("Saved Sessions")} ${C.faint(`(${saved.length})`)}`);
      if (!saved.length) {
        writeln(`    ${C.muted("No saved sessions on disk.")}`);
      } else {
        for (const s of saved) {
          writeln(
            `    ${C.cyan(s.session_id)} ${C.faint(`turns=${s.turn_count} updated=${s.updated_at}`)}`
          );
        }
      }
      return true;
    }

    case "/resume": {
      if (!parsed.rawArgs) {
        writeln(`  ${C.red("Usage:")} /resume <session_id>`);
        return true;
      }
      const res = await api.resumeSession(parsed.rawArgs);
      if (switchSession) {
        await switchSession(res.session_id, {
          mode: "resume",
          initialMessages: res.messages || [],
        });
      } else {
        setSessionId(res.session_id);
        writeln(`  ${C.green("✓")} Resumed session ${C.cyan(res.session_id)}`);
        await refreshMeta();
        await refreshPanels();
      }
      return true;
    }

    case "/checkpoint": {
      const sid = await ensureSession();
      const res = await api.createCheckpoint(sid);
      recordCheckpoint?.(res.checkpoint_id);
      writeln(`  ${C.green("✓")} Checkpoint created: ${C.cyan(res.checkpoint_id)}`);
      await refreshPanels();
      return true;
    }

    case "/restore": {
      if (!parsed.rawArgs) {
        writeln(`  ${C.red("Usage:")} /restore <checkpoint_id>`);
        return true;
      }
      const sid = await ensureSession();
      const res = await api.restoreCheckpoint(sid, parsed.rawArgs);
      writeln(`  ${C.green("✓")} Restored checkpoint ${C.cyan(res.checkpoint_id)}`);
      await refreshMeta();
      await refreshPanels();
      return true;
    }

    case "/model": {
      const sid = await ensureSession();
      if (!parsed.rawArgs) {
        const cfg = await api.getConfig(sid);
        writeln(`  ${C.muted("Current model:")} ${C.cyan(cfg.model)}`);
      } else {
        const res = await api.patchConfig(sid, { model: parsed.rawArgs });
        writeln(`  ${C.green("✓")} Model set to ${C.cyan(res.updated?.model || parsed.rawArgs)}`);
        await refreshMeta();
      }
      return true;
    }

    case "/approval": {
      const sid = await ensureSession();
      if (!parsed.rawArgs) {
        const cfg = await api.getConfig(sid);
        writeln(`  ${C.muted("Current approval policy:")} ${C.cyan(cfg.approval)}`);
      } else {
        const res = await api.patchConfig(sid, { approval: parsed.rawArgs });
        writeln(
          `  ${C.green("✓")} Approval policy set to ${C.cyan(res.updated?.approval || parsed.rawArgs)}`
        );
        await refreshMeta();
      }
      return true;
    }

    case "/reasoning": {
      const sid = await ensureSession();
      if (!parsed.rawArgs) {
        const cfg = await api.getConfig(sid);
        writeln(`  ${C.muted("Current reasoning effort:")} ${C.cyan(cfg.reasoning)}`);
      } else {
        const res = await api.patchConfig(sid, { reasoning: parsed.rawArgs });
        writeln(
          `  ${C.green("✓")} Reasoning effort set to ${C.cyan(res.updated?.reasoning || parsed.rawArgs)}`
        );
        await refreshMeta();
      }
      return true;
    }

    case "/config": {
      const sid = await ensureSession();
      const cfg = await api.getConfig(sid);
      const currentKey = getThemeKey?.() || "tokyo-night";
      const themeSpec = resolveTheme(currentKey);
      writeln("  " + C.coralBright("Session Configuration"));
      writeln(`    ${C.muted("Model:")}          ${C.cyan(cfg.model)}`);
      writeln(`    ${C.muted("Approval:")}       ${C.warmWhite(cfg.approval)}`);
      writeln(`    ${C.muted("Reasoning:")}      ${C.warmWhite(cfg.reasoning)}`);
      writeln(
        `    ${C.muted("Theme:")}          ${C.warmWhite(themeSpec ? `${themeSpec.name} (${themeSpec.key})` : currentKey)}`
      );
      writeln(`    ${C.muted("Temperature:")}    ${C.warmWhite(String(cfg.temperature))}`);
      writeln(`    ${C.muted("Context Window:")} ${C.warmWhite(String(cfg.context_window))}`);
      writeln(`    ${C.muted("Max Turns:")}      ${C.warmWhite(String(cfg.max_turns))}`);
      writeln(`    ${C.muted("CWD:")}            ${C.faint(cfg.cwd)}`);
      writeln(
        `    ${C.muted("MCP Servers:")}    ${C.warmWhite((cfg.mcp_servers || []).join(", ") || "(none)")}`
      );
      return true;
    }

    default:
      writeln(
        `  ${C.red("Unknown command:")} ${parsed.cmd}  ${C.faint("(try /help)")}`
      );
      return true;
  }
}
