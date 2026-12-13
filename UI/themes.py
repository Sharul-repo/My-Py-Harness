from dataclasses import dataclass
from pathlib import Path
import sys
from typing import TextIO
from rich.console import Console
from rich.theme import Theme


@dataclass(frozen=True)
class ThemeSpec:
    """Definition of a uniform TUI color theme."""

    key: str
    name: str
    description: str
    syntax_theme: str
    bg_canvas: str
    bg_surface: str
    primary: str
    secondary: str
    fg: str
    muted: str
    palette_preview: tuple[str, ...]
    agent_styles: dict[str, str]
    sub_agent_styles: dict[str, str]

    def to_rich_theme(self, sub_agent: bool = False) -> Theme:
        styles = self.sub_agent_styles if sub_agent else self.agent_styles
        return Theme(styles)


def _build_theme_styles(
    *,
    primary: str,
    primary_border: str,
    secondary: str,
    sub_accent: str,
    ok: str,
    warn: str,
    err: str,
    network: str,
    memory: str,
    fg: str,
    muted: str,
    faint: str,
    bg_canvas: str,
    bg_surface: str,
    bg_soft: str,
    sub_agent: bool = False,
) -> dict[str, str]:
    """Build a consistent Rich Theme style map from a cohesive palette."""
    active = sub_accent if sub_agent else primary
    active_border = sub_accent if sub_agent else primary_border

    return {
        # Canvas & surface backgrounds
        "canvas_bg": f"{fg} on {bg_canvas}",
        "panel_bg": f"{fg} on {bg_surface}",
        # Semantic statuses
        "info": active,
        "warning": warn,
        "error": f"bold {err}",
        "success": ok,
        "dim": "dim",
        "dim_info": f"dim {muted}",
        "muted": muted,
        "muted_italic": f"italic {muted}",
        "faint": faint,
        # Borders & dividers
        "border": active_border,
        "border_alt": active,
        "border_soft": faint,
        "divider": active_border,
        # Highlights & chrome
        "banner": f"bold {primary}",
        "title": f"bold {secondary}",
        "highlight": f"bold {secondary}",
        "accent": f"bold {active}",
        "accent_alt": f"bold {secondary}",
        # Backward-compatible neon aliases mapped to the active palette
        "neon": f"bold {active}",
        "neon_amber": f"bold {warn}",
        "neon_green": f"bold {ok}",
        "neon_yellow": f"bold {warn}",
        "neon_red": f"bold {err}",
        "neon_blue": f"bold {network}",
        # Roles
        "user": f"bold {secondary}",
        "assistant": f"bold {fg}",
        "assistant_label": f"bold {active}",
        # Tools
        "tool": f"bold {active}",
        "tool.read": ok,
        "tool.write": warn,
        "tool.shell": err,
        "tool.network": network,
        "tool.memory": memory,
        "tool.mcp": network,
        # Code & status
        "code": fg,
        "code_bg": bg_soft,
        "status_ok": ok,
        "status_ok_bold": f"bold {ok}",
        "status_fail": err,
        "status_fail_bold": f"bold {err}",
        "status_run": warn,
        # Tags & badges
        "tag": f"bold {active} on {bg_soft}",
        "tag_end": f"{muted} on {bg_soft}",
        "tag_warn": f"bold {warn} on {bg_soft}",
        "tag_error": f"bold {err} on {bg_soft}",
    }


def _make_theme(
    *,
    key: str,
    name: str,
    description: str,
    syntax_theme: str,
    primary: str,
    primary_border: str,
    secondary: str,
    sub_accent: str,
    ok: str,
    warn: str,
    err: str,
    network: str,
    memory: str,
    fg: str,
    muted: str,
    faint: str,
    bg_canvas: str,
    bg_surface: str,
    bg_soft: str,
) -> ThemeSpec:
    common = dict(
        primary=primary,
        primary_border=primary_border,
        secondary=secondary,
        sub_accent=sub_accent,
        ok=ok,
        warn=warn,
        err=err,
        network=network,
        memory=memory,
        fg=fg,
        muted=muted,
        faint=faint,
        bg_canvas=bg_canvas,
        bg_surface=bg_surface,
        bg_soft=bg_soft,
    )
    return ThemeSpec(
        key=key,
        name=name,
        description=description,
        syntax_theme=syntax_theme,
        bg_canvas=bg_canvas,
        bg_surface=bg_surface,
        primary=primary,
        secondary=secondary,
        fg=fg,
        muted=muted,
        palette_preview=(bg_canvas, bg_surface, primary, secondary, sub_accent, ok, warn, err),
        agent_styles=_build_theme_styles(**common, sub_agent=False),
        sub_agent_styles=_build_theme_styles(**common, sub_agent=True),
    )


THEMES: dict[str, ThemeSpec] = {
    "minimal-black": _make_theme(
        key="minimal-black",
        name="Minimal Black",
        description="Pure black terminal canvas with crisp sky-blue & minimal accents",
        syntax_theme="ansi_dark",
        primary="#38bdf8",
        primary_border="#3f3f46",
        secondary="#7dd3fc",
        sub_accent="#a1a1aa",
        ok="#4ade80",
        warn="#fbbf24",
        err="#f87171",
        network="#38bdf8",
        memory="#d4d4d8",
        fg="#f4f4f5",
        muted="#71717a",
        faint="#3f3f46",
        bg_canvas="#000000",
        bg_surface="#000000",
        bg_soft="#18181b",
    ),
    "tokyo-night": _make_theme(
        key="tokyo-night",
        name="Tokyo Night",
        description="Electric blue & cyan over deep indigo slate",
        syntax_theme="one-dark",
        primary="#7aa2f7",
        primary_border="#414868",
        secondary="#7dcfff",
        sub_accent="#bb9af7",
        ok="#9ece6a",
        warn="#e0af68",
        err="#f7768e",
        network="#7dcfff",
        memory="#bb9af7",
        fg="#c0caf5",
        muted="#848cb5",
        faint="#51597d",
        bg_canvas="#11162a",
        bg_surface="#171d36",
        bg_soft="#1e2646",
    ),
    "catppuccin-mocha": _make_theme(
        key="catppuccin-mocha",
        name="Catppuccin Mocha",
        description="Warm mauve & peach over rich coffee espresso",
        syntax_theme="dracula",
        primary="#cba6f7",
        primary_border="#6b5349",
        secondary="#fab387",
        sub_accent="#f5c2e7",
        ok="#a6e3a1",
        warn="#f9e2af",
        err="#f38ba8",
        network="#89b4fa",
        memory="#f5c2e7",
        fg="#f2e5dc",
        muted="#b89f92",
        faint="#786258",
        bg_canvas="#211815",
        bg_surface="#2b201c",
        bg_soft="#372924",
    ),
    "nord-frost": _make_theme(
        key="nord-frost",
        name="Nord Frost",
        description="Arctic cyan & ice blue over fjord slate",
        syntax_theme="nord",
        primary="#88c0d0",
        primary_border="#4c566a",
        secondary="#81a1c1",
        sub_accent="#b48ead",
        ok="#a3be8c",
        warn="#ebcb8b",
        err="#bf616a",
        network="#8fbcbb",
        memory="#b48ead",
        fg="#eceff4",
        muted="#8fa1b9",
        faint="#59667d",
        bg_canvas="#1d2430",
        bg_surface="#242c3b",
        bg_soft="#2d3749",
    ),
    "gruvbox-amber": _make_theme(
        key="gruvbox-amber",
        name="Gruvbox Amber",
        description="Warm retro amber & cream over roasted umber",
        syntax_theme="gruvbox-dark",
        primary="#fabd2f",
        primary_border="#6e5d4b",
        secondary="#fe8019",
        sub_accent="#8ec07c",
        ok="#b8bb26",
        warn="#fabd2f",
        err="#fb4934",
        network="#83a598",
        memory="#d3869b",
        fg="#ebdbb2",
        muted="#b8a68e",
        faint="#736555",
        bg_canvas="#221c15",
        bg_surface="#2c241b",
        bg_soft="#382e23",
    ),
    "obsidian-emerald": _make_theme(
        key="obsidian-emerald",
        name="Obsidian Emerald",
        description="Crisp emerald & sky over deep forest obsidian",
        syntax_theme="github-dark",
        primary="#3fb950",
        primary_border="#2d5242",
        secondary="#58a6ff",
        sub_accent="#d29922",
        ok="#3fb950",
        warn="#d29922",
        err="#f85149",
        network="#58a6ff",
        memory="#bc8cff",
        fg="#e6edf3",
        muted="#87a398",
        faint="#4d6b5f",
        bg_canvas="#0c1713",
        bg_surface="#11211b",
        bg_soft="#182d25",
    ),
    "retro-phosphor": _make_theme(
        key="retro-phosphor",
        name="Retro Phosphor",
        description="Classic CRT neon phosphor green & bright lime monitor",
        syntax_theme="monokai",
        primary="#39ff7a",
        primary_border="#2b7a45",
        secondary="#d9ff66",
        sub_accent="#66ffd9",
        ok="#39ff7a",
        warn="#f1fa8c",
        err="#ff5c5c",
        network="#66ffd9",
        memory="#d9ff66",
        fg="#dcffe4",
        muted="#80c492",
        faint="#427852",
        bg_canvas="#081c0d",
        bg_surface="#0e2815",
        bg_soft="#15361e",
    ),
}

DEFAULT_THEME = "minimal-black"
THEME_PREF_FILE = Path(__file__).resolve().parent.parent / ".ai-agent" / "theme.txt"

_THEME_ALIASES = {
    "black": "minimal-black",
    "default": "minimal-black",
    "classic": "minimal-black",
    "classic-black": "minimal-black",
}


def load_theme_preference(path: Path | None = None) -> str | None:
    """Load and validate the saved theme key from the static preference file."""
    target = path or THEME_PREF_FILE
    try:
        if not target.is_file():
            return None
        raw = target.read_text(encoding="utf-8").strip()
        if not raw:
            return None
        spec = resolve_theme(raw)
        return spec.key if spec is not None else None
    except OSError:
        return None


def save_theme_preference(theme_key: str, path: Path | None = None) -> Path:
    """Persist the chosen theme key to the static preference file."""
    spec = resolve_theme(theme_key)
    if spec is None:
        raise ValueError(f"Unknown theme: {theme_key}")
    target = path or THEME_PREF_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"{spec.key}\n", encoding="utf-8")
    return target


def get_preferred_theme_key(path: Path | None = None) -> str:
    """Return the persisted theme key, or DEFAULT_THEME if none is saved."""
    return load_theme_preference(path) or DEFAULT_THEME


def get_active_theme_key() -> str:
    return _active_theme_key


def set_active_theme_key(key: str) -> ThemeSpec:
    global _active_theme_key
    spec = resolve_theme(key)
    if spec is None:
        raise ValueError(f"Unknown theme: {key}")
    _active_theme_key = spec.key
    return spec


def resolve_theme(query: str) -> ThemeSpec | None:
    """Resolve a theme by exact key, normalized name, 1-based index, or unique prefix."""
    cleaned = query.strip().lower()
    if not cleaned:
        return None

    themes_list = list(THEMES.values())

    # 1-based numeric index support (e.g. "/theme 1")
    if cleaned.isdigit():
        idx = int(cleaned) - 1
        if 0 <= idx < len(themes_list):
            return themes_list[idx]
        return None

    normalized = cleaned.replace("_", "-").replace(" ", "-")
    if normalized in _THEME_ALIASES:
        return THEMES[_THEME_ALIASES[normalized]]
    if normalized in THEMES:
        return THEMES[normalized]

    # Exact display name match
    for spec in themes_list:
        if spec.name.lower() == cleaned:
            return spec

    # Unique prefix match (e.g. "tokyo", "nord", "catppuccin", "gruvbox", "obsidian", "retro")
    matches = [
        spec
        for spec in themes_list
        if spec.key.startswith(normalized) or spec.name.lower().startswith(cleaned)
    ]
    if len(matches) == 1:
        return matches[0]

    return None


_active_theme_key: str = get_preferred_theme_key()


def list_themes() -> list[ThemeSpec]:
    return list(THEMES.values())


def get_active_theme_spec() -> ThemeSpec:
    return THEMES.get(_active_theme_key) or THEMES[DEFAULT_THEME]


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    clean = str(hex_color or "").lstrip("#")
    if len(clean) != 6:
        return (200, 200, 220)
    return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))


def ansi_fg(hex_color: str, text: str) -> str:
    r, g, b = hex_to_rgb(hex_color)
    return f"\x1b[38;2;{r};{g};{b}m{text}\x1b[0m"


def apply_terminal_background(
    spec: ThemeSpec,
    stream: TextIO | None = None,
    *,
    force: bool = False,
) -> bool:
    """Emit OSC 11 (background) and OSC 10 (foreground) escapes to TTY terminals."""
    target = stream if stream is not None else sys.stdout
    try:
        is_tty = bool(target and hasattr(target, "isatty") and target.isatty())
    except Exception:
        is_tty = False
    if not force and not is_tty:
        return False
    try:
        target.write(f"\x1b]11;{spec.bg_canvas}\x07\x1b]10;{spec.fg}\x07")
        target.flush()
        return True
    except Exception:
        return False


def apply_theme_to_console(
    console: Console,
    theme_key: str,
    *,
    sub_agent: bool = False,
) -> ThemeSpec:
    """Apply a theme to an existing Rich Console without growing its theme stack."""
    spec = resolve_theme(theme_key)
    if spec is None:
        raise ValueError(f"Unknown theme: {theme_key}")

    rich_theme = spec.to_rich_theme(sub_agent=sub_agent)
    # Keep stack bounded at [default, active_theme] so live switching never leaks entries
    if len(console._theme_stack._entries) > 1:
        console.pop_theme()
    console.push_theme(rich_theme, inherit=True)
    return spec
