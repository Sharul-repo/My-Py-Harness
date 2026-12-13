/**
 * Port of parent UI/themes.py — 6 cohesive terminal + UI themes.
 * Default theme: "tokyo-night".
 */

export const DEFAULT_THEME = "tokyo-night";
const THEME_STORAGE_KEY = "agentic.theme";

export const THEMES = {
  "tokyo-night": {
    key: "tokyo-night",
    name: "Tokyo Night",
    description: "Electric blue & cyan over deep indigo slate",
    primary: "#7aa2f7",
    primaryBorder: "#414868",
    secondary: "#7dcfff",
    subAccent: "#bb9af7",
    ok: "#9ece6a",
    warn: "#e0af68",
    err: "#f7768e",
    fg: "#c0caf5",
    muted: "#848cb5",
    faint: "#51597d",
    bgCanvas: "#11162a",
    bgSurface: "#171d36",
    bgElevated: "#1e2646",
    bgHover: "#28335c",
    glowRgb: "122, 162, 247",
    accentRgb: "125, 207, 255",
  },
  "catppuccin-mocha": {
    key: "catppuccin-mocha",
    name: "Catppuccin Mocha",
    description: "Warm mauve & peach over rich coffee espresso",
    primary: "#cba6f7",
    primaryBorder: "#6b5349",
    secondary: "#fab387",
    subAccent: "#f5c2e7",
    ok: "#a6e3a1",
    warn: "#f9e2af",
    err: "#f38ba8",
    fg: "#f2e5dc",
    muted: "#b89f92",
    faint: "#786258",
    bgCanvas: "#211815",
    bgSurface: "#2b201c",
    bgElevated: "#372924",
    bgHover: "#46352e",
    glowRgb: "250, 179, 135",
    accentRgb: "203, 166, 247",
  },
  "nord-frost": {
    key: "nord-frost",
    name: "Nord Frost",
    description: "Arctic cyan & ice blue over fjord slate",
    primary: "#88c0d0",
    primaryBorder: "#4c566a",
    secondary: "#81a1c1",
    subAccent: "#b48ead",
    ok: "#a3be8c",
    warn: "#ebcb8b",
    err: "#bf616a",
    fg: "#eceff4",
    muted: "#8fa1b9",
    faint: "#59667d",
    bgCanvas: "#1d2430",
    bgSurface: "#242c3b",
    bgElevated: "#2d3749",
    bgHover: "#39465c",
    glowRgb: "136, 192, 208",
    accentRgb: "129, 161, 193",
  },
  "gruvbox-amber": {
    key: "gruvbox-amber",
    name: "Gruvbox Amber",
    description: "Warm retro amber & cream over roasted umber",
    primary: "#fabd2f",
    primaryBorder: "#6e5d4b",
    secondary: "#fe8019",
    subAccent: "#8ec07c",
    ok: "#b8bb26",
    warn: "#fabd2f",
    err: "#fb4934",
    fg: "#ebdbb2",
    muted: "#b8a68e",
    faint: "#736555",
    bgCanvas: "#221c15",
    bgSurface: "#2c241b",
    bgElevated: "#382e23",
    bgHover: "#473b2d",
    glowRgb: "250, 189, 47",
    accentRgb: "254, 128, 25",
  },
  "obsidian-emerald": {
    key: "obsidian-emerald",
    name: "Obsidian Emerald",
    description: "Crisp emerald & sky over deep forest obsidian",
    primary: "#3fb950",
    primaryBorder: "#2d5242",
    secondary: "#58a6ff",
    subAccent: "#d29922",
    ok: "#3fb950",
    warn: "#d29922",
    err: "#f85149",
    fg: "#e6edf3",
    muted: "#87a398",
    faint: "#4d6b5f",
    bgCanvas: "#0c1713",
    bgSurface: "#11211b",
    bgElevated: "#182d25",
    bgHover: "#203b30",
    glowRgb: "63, 185, 80",
    accentRgb: "88, 166, 255",
  },
  "retro-phosphor": {
    key: "retro-phosphor",
    name: "Retro Phosphor",
    description: "Classic CRT neon phosphor green & bright lime monitor",
    primary: "#39ff7a",
    primaryBorder: "#2b7a45",
    secondary: "#d9ff66",
    subAccent: "#66ffd9",
    ok: "#39ff7a",
    warn: "#f1fa8c",
    err: "#ff5c5c",
    fg: "#dcffe4",
    muted: "#80c492",
    faint: "#427852",
    bgCanvas: "#081c0d",
    bgSurface: "#0e2815",
    bgElevated: "#15361e",
    bgHover: "#1e4a2a",
    glowRgb: "57, 255, 122",
    accentRgb: "217, 255, 102",
  },
};

export function listThemes() {
  return Object.values(THEMES);
}

export function resolveTheme(query) {
  if (!query) return null;
  const cleaned = String(query).trim().toLowerCase();
  if (!cleaned) return null;

  const themesList = listThemes();

  // 1-based numeric index support (e.g. "/theme 1")
  if (/^\d+$/.test(cleaned)) {
    const idx = Number(cleaned) - 1;
    return idx >= 0 && idx < themesList.length ? themesList[idx] : null;
  }

  const normalized = cleaned.replace(/[_ ]+/g, "-");
  if (THEMES[normalized]) return THEMES[normalized];

  // Exact display name match
  for (const spec of themesList) {
    if (spec.name.toLowerCase() === cleaned) return spec;
  }

  // Unique prefix match
  const matches = themesList.filter(
    (spec) =>
      spec.key.startsWith(normalized) || spec.name.toLowerCase().startsWith(cleaned)
  );
  return matches.length === 1 ? matches[0] : null;
}

export function getPreferredThemeKey(storage = typeof localStorage !== "undefined" ? localStorage : null) {
  if (!storage) return DEFAULT_THEME;
  try {
    const saved = storage.getItem(THEME_STORAGE_KEY);
    const resolved = resolveTheme(saved);
    return resolved ? resolved.key : DEFAULT_THEME;
  } catch {
    return DEFAULT_THEME;
  }
}

export function saveThemePreference(themeKey, storage = typeof localStorage !== "undefined" ? localStorage : null) {
  const spec = resolveTheme(themeKey);
  if (!spec) throw new Error(`Unknown theme: ${themeKey}`);
  if (storage) {
    try {
      storage.setItem(THEME_STORAGE_KEY, spec.key);
    } catch {
      // ignore storage errors
    }
  }
  return spec;
}

export function hexToRgb(hex) {
  const clean = String(hex || "").replace("#", "");
  if (clean.length !== 6) return [200, 200, 220];
  return [
    parseInt(clean.slice(0, 2), 16),
    parseInt(clean.slice(2, 4), 16),
    parseInt(clean.slice(4, 6), 16),
  ];
}

export function toXtermTheme(spec) {
  return {
    background: spec.bgCanvas,
    foreground: spec.fg,
    cursor: spec.primary,
    cursorAccent: spec.bgCanvas,
    selectionBackground: spec.bgHover,
    black: spec.bgElevated,
    red: spec.err,
    green: spec.ok,
    yellow: spec.warn,
    blue: spec.primary,
    magenta: spec.subAccent,
    cyan: spec.secondary,
    white: spec.fg,
    brightBlack: spec.faint,
    brightRed: spec.err,
    brightGreen: spec.ok,
    brightYellow: spec.warn,
    brightBlue: spec.primary,
    brightMagenta: spec.subAccent,
    brightCyan: spec.secondary,
    brightWhite: "#ffffff",
  };
}

export function applyThemeToDocument(spec, doc = typeof document !== "undefined" ? document : null) {
  if (!doc || !spec) return;
  const root = doc.documentElement?.style;
  if (!root) return;
  const glow = spec.glowRgb || hexToRgb(spec.primary).join(", ");
  const accent = spec.accentRgb || hexToRgb(spec.secondary).join(", ");
  const okRgb = hexToRgb(spec.ok).join(", ");
  const warnRgb = hexToRgb(spec.warn).join(", ");
  const errRgb = hexToRgb(spec.err).join(", ");
  const canvasRgb = hexToRgb(spec.bgCanvas).join(", ");

  root.setProperty("--bg-canvas", spec.bgCanvas);
  root.setProperty("--bg-surface", spec.bgSurface);
  root.setProperty("--bg-elevated", spec.bgElevated);
  root.setProperty("--bg-hover", spec.bgHover);
  root.setProperty("--bg-tabs", spec.bgElevated);
  root.setProperty("--bg-backdrop", `rgba(${canvasRgb}, 0.78)`);
  root.setProperty("--border", spec.primaryBorder);
  root.setProperty("--border-hover", spec.primary);
  root.setProperty("--text-main", spec.fg);
  root.setProperty("--text-muted", spec.muted);
  root.setProperty("--text-faint", spec.faint);
  root.setProperty("--coral", spec.primary);
  root.setProperty("--coral-bright", spec.secondary);
  root.setProperty("--coral-glow", `rgba(${glow}, 0.22)`);
  root.setProperty("--coral-soft", `rgba(${glow}, 0.12)`);
  root.setProperty("--coral-border", `rgba(${glow}, 0.45)`);
  root.setProperty("--accent-tint", `rgba(${glow}, 0.08)`);
  root.setProperty("--cyan-soft", `rgba(${accent}, 0.14)`);
  root.setProperty("--green", spec.ok);
  root.setProperty("--green-soft", `rgba(${okRgb}, 0.16)`);
  root.setProperty("--amber", spec.warn);
  root.setProperty("--amber-soft", `rgba(${warnRgb}, 0.14)`);
  root.setProperty("--red", spec.err);
  root.setProperty("--red-soft", `rgba(${errRgb}, 0.16)`);
  root.setProperty("--cyan", spec.secondary);
  root.setProperty("--scroll-thumb", spec.faint);
  root.setProperty("--scroll-thumb-hover", spec.primaryBorder);
}
