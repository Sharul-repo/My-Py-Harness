from UI.themes import (
    DEFAULT_THEME,
    ThemeSpec,
    ansi_fg,
    apply_terminal_background,
    apply_theme_to_console,
    get_active_theme_key,
    get_active_theme_spec,
    get_preferred_theme_key,
    list_themes,
    resolve_theme,
    save_theme_preference,
    set_active_theme_key,
)
from utils.paths import display_path_rel_to_cwd
from tools.base import ToolConfirmation, ConfirmationResult
from rich.console import Console, Group
from utils.text import truncate_text
from rich.markdown import Markdown
from config.config import Config
from rich.syntax import Syntax
from rich.prompt import Prompt
from rich.theme import Theme
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich import box
from pathlib import Path
from typing import Any
import re
import sys
import time

# Force UTF-8 output on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ═══════════════════════════════════════════════════════════════
#  DEFAULT AGENT THEME (managed via UI/themes.py)
# ═══════════════════════════════════════════════════════════════

AGENT_THEME = resolve_theme(DEFAULT_THEME).to_rich_theme(sub_agent=False)

# ═══════════════════════════════════════════════════════════════
#  TOOL ICONS (retro ASCII + minimal emoji)
# ═══════════════════════════════════════════════════════════════

TOOL_ICONS = {
    "read_file": "▸",
    "write_file": "▸",
    "edit_file": "▸",
    "shell": "▶",
    "list_dir": "▸",
    "grep": "▸",
    "glob": "▸",
    "web_search": "▸",
    "web_fetch": "▸",
    "todos": "▸",
    "memory": "▸",
    "datetime": "▸",
    "Sandbox_execute_code": "▸",
}

TOOL_KIND_ICONS = {
    "READ": "R",
    "WRITE": "W",
    "SHELL": "S",
    "NETWORK": "N",
    "MEMORY": "M",
    "MCP": "C",
}

STATUS_ICONS = {
    "running": "►",
    "done": "■",
    "failed": "■",
    "pending": "○",
}

# ═══════════════════════════════════════════════════════════════
#  RETRO ASCII BANNER
# ═══════════════════════════════════════════════════════════════

BANNER_ART = r"""
        ███╗   ███╗ ██╗   ██╗        ██████╗  ██╗   ██╗
        ████╗ ████║ ╚██╗ ██╔╝        ██╔══██╗ ╚██╗ ██╔╝
        ██╔████╔██║  ╚████╔╝  █████╗ ██████╔╝  ╚████╔╝
        ██║╚██╔╝██║   ╚██╔╝   ╚════╝ ██╔═══╝    ╚██╔╝
        ██║ ╚═╝ ██║    ██║           ██║         ██║
        ╚═╝     ╚═╝    ╚═╝           ╚═╝         ╚═╝

██╗  ██╗  █████╗  ██████╗  ███╗   ██╗ ███████╗ ███████╗ ███████╗
██║  ██║ ██╔══██╗ ██╔══██╗ ████╗  ██║ ██╔════╝ ██╔════╝ ██╔════╝
███████║ ███████║ ██████╔╝ ██╔██╗ ██║ █████╗   ███████╗ ███████╗
██╔══██║ ██╔══██║ ██╔══██╗ ██║╚██╗██║ ██╔══╝   ╚════██║ ╚════██║
██║  ██║ ██║  ██║ ██║  ██║ ██║ ╚████║ ███████╗ ███████║ ███████║
╚═╝  ╚═╝ ╚═╝  ╚═╝ ╚═╝  ╚═╝ ╚═╝  ╚═══╝ ╚══════╝ ╚══════╝ ╚══════╝
"""

SYNTAX_THEME = resolve_theme(DEFAULT_THEME).syntax_theme

# ═══════════════════════════════════════════════════════════════
#  BOX STYLES
# ═══════════════════════════════════════════════════════════════

RETRO_BOX = box.ROUNDED
RETRO_BOX_SOFT = box.SIMPLE

# ═══════════════════════════════════════════════════════════════
#  LOADING BAR CONFIG
# ═══════════════════════════════════════════════════════════════

LOADING_ENABLED = True  # ← TOGGLE: Set to False to disable loading bar
LOADING_FRAMES = ["░░░", "▒░░", "▓░░", "▓▒░", "▓▓░", "▓▓▒", "▓▓▓", "▓▓▒", "▓▓░", "▓▒░", "▓░░", "▒░░"]
LOADING_SPINNER = ["|", "/", "-", "\\"]
LOADING_SPEED = 0.1  # seconds between frame updates
# How often (in seconds) the fun status text rotates
LOADING_MSG_ROTATE = 1.6

# Fun rotating status messages shown while the agent is thinking
LOADING_MESSAGES = [
    "thinking",
    "cooking up a response",
    "baking some pixels",
    "consulting the oracle",
    "stroking the digital cat",
    "warming up the circuits",
    "caffeinating the neurons",
    "vibing in the server room",
    "consulting ancient scrolls",
    "polishing the logic",
    "dancing with the data",
    "summoning the code spirits",
    "greasing the gears",
    "tuning the quantum bits",
    "cracking the algorithm",
    "brewing a fresh solution",
    "meditating on your prompt",
    "wiping the whiteboard",
    "flexing the compute muscles",
    "plotting the escape route",
]



_console: Console | None = None


def get_console() -> Console:
    global _console
    if _console is None:
        _console = Console(highlight=False)
        apply_theme_to_console(_console, get_active_theme_key(), sub_agent=False)
    return _console


class _LoadingBar:
    """Simple retro loading bar that renders in the terminal using raw stdout."""

    def __init__(self, console: Console):
        self.console = console
        self._active = False
        self._start_time = 0.0

    def start(self, message: str = "processing") -> None:
        if not LOADING_ENABLED:
            return
        import random
        self._active = True
        self._start_time = time.time()
        frame_idx = 0
        spinner_idx = 0
        msg_idx = random.randrange(len(LOADING_MESSAGES))
        last_msg_swap = 0.0
        while self._active:
            elapsed = time.time() - self._start_time
            # Rotate the fun status message every LOADING_MSG_ROTATE seconds
            if elapsed - last_msg_swap >= LOADING_MSG_ROTATE:
                msg_idx = random.randrange(len(LOADING_MESSAGES))
                last_msg_swap = elapsed
            bar = LOADING_FRAMES[frame_idx % len(LOADING_FRAMES)]
            spin = LOADING_SPINNER[spinner_idx % len(LOADING_SPINNER)]
            label = LOADING_MESSAGES[msg_idx]
            spec = get_active_theme_spec()
            # Write directly to stdout for reliable themed line overwrite
            line = (
                f"\r  {ansi_fg(spec.primary, spin)} "
                f"{ansi_fg(spec.secondary, bar)} "
                f"{ansi_fg(spec.fg, label)} "
                f"{ansi_fg(spec.muted, f'[{elapsed:.1f}s]')}  "
            )
            sys.stdout.write(line)
            sys.stdout.flush()
            frame_idx += 1
            spinner_idx += 1
            time.sleep(LOADING_SPEED)
        # Clear the line
        sys.stdout.write("\r" + " " * 60 + "\r")
        sys.stdout.flush()

    def stop(self) -> None:
        self._active = False


class TUI:
    def __init__(self, config: Config, console: Console | None) -> None:
        self.config: Config = config
        self.console = console or get_console()
        self._assistant_stream_open = False
        self._tool_args_by_call_id: dict[str, dict[str, Any]] = {}
        self.cwd = Path.cwd()
        self._max_block_tokens = 250
        self._tool_start_time: dict[str, float] = {}
        self._loading = _LoadingBar(self.console)
        self._loading_thread = None
        self._current_spinner = None  # Track the active spinner
        initial_theme = getattr(config, "theme", None) or get_preferred_theme_key()
        try:
            self.theme_spec: ThemeSpec = self.set_theme(initial_theme, persist=False)
        except ValueError:
            self.theme_spec = self.set_theme(DEFAULT_THEME, persist=False)

    @property
    def syntax_theme(self) -> str:
        return self.theme_spec.syntax_theme

    def _make_syntax(self, code: str, lexer: str, **kwargs: Any) -> Syntax:
        return Syntax(
            code,
            lexer,
            theme=self.theme_spec.syntax_theme,
            background_color=self.theme_spec.bg_surface,
            **kwargs,
        )

    def set_theme(
        self,
        theme_name: str,
        *,
        persist: bool = True,
        pref_path: Path | None = None,
    ) -> ThemeSpec:
        """Switch the active TUI theme immediately and optionally persist it."""
        spec = set_active_theme_key(theme_name)
        apply_theme_to_console(self.console, spec.key, sub_agent=False)
        apply_terminal_background(spec)
        self.theme_spec = spec
        if hasattr(self.config, "theme"):
            self.config.theme = spec.key
        if persist:
            save_theme_preference(spec.key, path=pref_path)
        # Keep module-level theme globals in sync
        global AGENT_THEME, SYNTAX_THEME
        AGENT_THEME = spec.to_rich_theme(sub_agent=False)
        SYNTAX_THEME = spec.syntax_theme
        # Sync SubAgentUI console if already created
        try:
            from UI import sub_agent_ui

            sub_agent_ui.sync_theme(spec.key)
        except Exception:
            pass
        return spec

    def show_themes(self) -> None:
        """Display all available themes with live color swatches."""
        themes = list_themes()
        table = Table(
            box=box.SIMPLE,
            border_style="border",
            show_edge=False,
            padding=(0, 1),
            expand=False,
        )
        table.add_column("#", style="muted", justify="right", no_wrap=True)
        table.add_column("Key", no_wrap=True)
        table.add_column("Theme", no_wrap=True)
        table.add_column("Palette", no_wrap=True)
        table.add_column("Style", no_wrap=False)

        for idx, spec in enumerate(themes, start=1):
            is_active = spec.key == self.theme_spec.key
            marker = Text("● ", style="status_ok_bold") if is_active else Text("  ", style="muted")
            key_text = Text.assemble(
                marker,
                (spec.key, "accent" if is_active else "code"),
            )
            name_text = Text(spec.name, style="highlight" if is_active else "code")
            swatches = Text()
            for idx_c, color in enumerate(spec.palette_preview):
                if idx_c > 0:
                    swatches.append(" ")
                swatches.append("██", style=f"{color} on {color}")
            desc_text = Text(spec.description, style="muted" if not is_active else "code")
            table.add_row(str(idx), key_text, name_text, swatches, desc_text)

        tips = Text.assemble(
            ("▸ ", "accent_alt"),
            ("Use ", "muted"),
            ("/theme <key|number>", "accent"),
            (" (or ", "muted"),
            ("/themes", "accent"),
            (") to switch immediately (e.g. ", "muted"),
            ("/theme catppuccin-mocha", "code"),
            (" or ", "muted"),
            ("/theme 2", "code"),
            (")", "muted"),
        )

        self.console.print()
        self.console.print(
            Panel(
                Group(table, Text(""), tips),
                title=Text(f" Themes · Active: {self.theme_spec.name} ", style="title"),
                title_align="left",
                border_style="border",
                style="panel_bg",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )

    # ───────────────────────────────────────────────────────────
    #  LOADING BAR CONTROL
    # ───────────────────────────────────────────────────────────

    def start_loading(self, message: str = "processing") -> None:
        """Start the loading bar (runs in a daemon thread)."""
        if not LOADING_ENABLED:
            return
        import threading
        self._loading_thread = threading.Thread(
            target=self._loading.start, args=(message,), daemon=True
        )
        self._loading_thread.start()

    # def stop_loading(self) -> None:
    #     """Stop the loading bar."""
    #     self._loading.stop()
    def stop_loading(self) -> None:
        """Stop the loading bar and wait for the thread to exit."""
        self._loading.stop()
        
        # Safely wait for the background thread to finish its final frame
        if self._loading_thread and self._loading_thread.is_alive():
            import threading
            if threading.current_thread() != self._loading_thread:
                self._loading_thread.join(timeout=0.2)

    @property
    def loading_enabled(self) -> bool:
        return LOADING_ENABLED

    # ───────────────────────────────────────────────────────────
    #  WELCOME
    # ───────────────────────────────────────────────────────────

    def print_welcome(self, title: str, lines: list[str]) -> None:
        self.console.print()
        banner = Text(BANNER_ART.strip("\n"), style="banner")
        self.console.print(banner)
        self.console.print()

        model_name = self.config.model_name
        approval = self.config.approval.value if hasattr(self.config.approval, 'value') else str(self.config.approval)

        info_table = Table.grid(padding=(0, 2))
        info_table.add_column(style="muted", no_wrap=True)
        info_table.add_column(style="code")

        info_table.add_row("Model", model_name)
        info_table.add_row("Approval", approval)
        info_table.add_row("Theme", f"{self.theme_spec.name} ({self.theme_spec.key})")
        info_table.add_row("CWD", str(self.cwd))

        self.console.print(
            Panel(
                Group(
                    info_table,
                    Text(""),
                    Text("Type a message or /help to get started", style="dim italic"),
                ),
                title=Text(f" {title} ", style="title"),
                title_align="left",
                border_style="border",
                style="panel_bg",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )
        self.console.print()

    # ───────────────────────────────────────────────────────────
    #  ASSISTANT STREAMING
    # ───────────────────────────────────────────────────────────

    def begin_assistant(self) -> None:
        self.stop_loading()
        self.console.print()
        header = Text.assemble(
            ("● ", "accent"),
            ("Assistant", "assistant_label"),
        )
        self.console.print(header)
        self._assistant_stream_open = True

    def stream_assistant_delta(self, content: str, High_lighting: bool = False) -> None:
        self.console.print(content, end="", markup=False, highlight=High_lighting)

    def end_assistant(self) -> None:
        if self._assistant_stream_open:
            self.console.print()
        self._assistant_stream_open = False

    # ───────────────────────────────────────────────────────────
    #  ARGS RENDERING
    # ───────────────────────────────────────────────────────────

    def _ordered_args(self, tool_name: str, args: dict[str, Any]) -> list[tuple]:
        _PREFERRED_ORDER = {
            "read_file": ["path", "offset", "limit"],
            "write_file": ["path", "create_directories", "content"],
            "edit_file": ["path", "replace_all", "old_string", "new_string"],
            "shell": ["command", "timeout", "cwd"],
            "list_dir": ["path", "include_hidden"],
            "grep": ["path", "case_insensitive", "pattern"],
            "glob": ["path", "pattern"],
            "todos": ["id", "action", "content"],
            "memory": ["action", "key", "value"],
        }

        preferred = _PREFERRED_ORDER.get(tool_name, [])
        ordered: list[tuple[str, Any]] = []
        seen = set()

        for key in preferred:
            if key in args:
                ordered.append((key, args[key]))
                seen.add(key)

        remaining_keys = set(args.keys() - seen)
        ordered.extend((key, args[key]) for key in remaining_keys)

        return ordered

    def _render_args_table(self, tool_name: str, args: dict[str, Any]) -> Table:
        table = Table.grid(padding=(0, 1))
        table.add_column(style="muted", justify="right", no_wrap=True)
        table.add_column(style="code", overflow="fold")

        try:
            for key, value in self._ordered_args(tool_name, args):
                if isinstance(value, str):
                    if key in {"content", "old_string", "new_string"}:
                        line_count = len(value.splitlines()) or 0
                        byte_count = len(value.encode("utf-8", errors="replace"))
                        value = f"<{line_count} lines | {byte_count} bytes>"

                if isinstance(value, bool):
                    value = str(value)

                table.add_row(f"{key}:", str(value))

            return table
        except Exception as e:
            # print(f"Error rendering args table {e}")
            return table

    # ───────────────────────────────────────────────────────────
    #  TOOL CALL START
    # ───────────────────────────────────────────────────────────

    def tool_call_start(
        self,
        call_id: str,
        name: str,
        tool_kind: str | None,
        arguments: dict[str, Any],
    ) -> None:
        self.stop_loading()
        self._tool_args_by_call_id[call_id] = arguments
        self._tool_start_time[call_id] = time.time()

        icon = TOOL_ICONS.get(name, "▸")
        kind_icon = TOOL_KIND_ICONS.get(tool_kind.upper() if tool_kind else "", "")

        # Build title
        title = Text.assemble(
            (f" {icon} ", "default"),
            (name, "tool"),
            ("  ", "muted"),
            (f"[{call_id[:8]}]", "faint"),
            (f" [{kind_icon}] ", "muted") if kind_icon else (" ", "default"),
        )

        # Build content
        display_args = dict(arguments)
        for key in ("path", "cwd"):
            val = display_args.get(key)
            if isinstance(val, str) and self.cwd:
                display_args[key] = str(display_path_rel_to_cwd(val, self.cwd))

        if display_args:
            content = self._render_args_table(name, display_args)
        else:
            content = Text("(no arguments)", style="muted_italic")

        # Status tag
        status_tag = Text(" ● running ", style="status_run")

        panel = Panel(
            Group(content),
            title=title,
            title_align="left",
            subtitle=status_tag,
            subtitle_align="right",
            border_style="border_alt",
            style="panel_bg",
            box=box.ROUNDED,
            padding=(0, 2),
        )
        self.console.print()
        self.console.print(panel)

    # ───────────────────────────────────────────────────────────
    #  READ FILE EXTRACTION
    # ───────────────────────────────────────────────────────────

    def _extract_read_file_code(self, text: str) -> tuple[int, str] | None:
        body = text
        header_match = re.match(r"^Showing lines (\d+)-(\d+) of (\d+)\n\n", text)

        if header_match:
            body = text[header_match.end():]

        code_lines: list[str] = []
        start_line: int | None = None

        for line in body.splitlines():
            m = re.match(r"^\s*(\d+)\|(.*)$", line)
            if not m:
                return None
            line_no = int(m.group(1))
            if start_line is None:
                start_line = line_no
            code_lines.append(m.group(2))

        if start_line is None:
            return None

        return start_line, "\n".join(code_lines)

    def _guess_language(self, path: str | None) -> str:
        if not path:
            return "text"
        suffix = Path(path).suffix.lower()
        return {
            ".py": "python",
            ".js": "javascript",
            ".jsx": "jsx",
            ".ts": "typescript",
            ".tsx": "tsx",
            ".json": "json",
            ".toml": "toml",
            ".yaml": "yaml",
            ".yml": "yaml",
            ".md": "markdown",
            ".sh": "bash",
            ".bash": "bash",
            ".zsh": "bash",
            ".rs": "rust",
            ".go": "go",
            ".java": "java",
            ".kt": "kotlin",
            ".swift": "swift",
            ".c": "c",
            ".h": "c",
            ".cpp": "cpp",
            ".hpp": "cpp",
            ".css": "css",
            ".html": "html",
            ".xml": "xml",
            ".sql": "sql",
            ".vue": "html",
            ".svelte": "html",
            ".php": "php",
            ".rb": "ruby",
            ".lua": "lua",
            ".dart": "dart",
            ".ex": "elixir",
            ".exs": "elixir",
            ".scala": "scala",
            ".groovy": "groovy",
            ".r": "r",
            ".m": "objectivec",
            ".f": "fortran",
            ".jl": "julia",
            ".zig": "zig",
            ".nim": "nim",
            ".hs": "haskell",
            ".clj": "clojure",
            ".el": "lisp",
            ".vim": "vim",
            ".dockerfile": "docker",
        }.get(suffix, "text")

    # ───────────────────────────────────────────────────────────
    #  TOOL CALL COMPLETE
    # ───────────────────────────────────────────────────────────

    def tool_call_complete(
        self,
        call_id: str,
        name: str,
        tool_kind: str | None,
        success: bool,
        output: str,
        error: str | None,
        metadata: dict[str, Any] | None,
        diff: str | None,
        truncated: bool,
        exit_code: int | None,
    ) -> None:
        # Timing
        elapsed = ""
        if call_id in self._tool_start_time:
            dt = time.time() - self._tool_start_time[call_id]
            elapsed = f" {dt:.1f}s"
            del self._tool_start_time[call_id]

        icon = TOOL_ICONS.get(name, "▸")
        status_style = "status_ok" if success else "status_fail"
        border_style = "status_ok" if success else "status_fail"

        # Title
        title = Text.assemble(
            (f" {icon} ", "default"),
            (name, "status_ok_bold" if success else "status_fail_bold"),
            ("  ", "muted"),
            (f"[{call_id[:8]}]", "faint"),
            (f"{elapsed} ", "muted"),
        )

        args = self._tool_args_by_call_id.get(call_id, {})
        primary_path = None
        blocks = []

        if isinstance(metadata, dict) and isinstance(metadata.get("path"), str):
            primary_path = metadata.get("path")

        # ── READ FILE ──
        if name == "read_file" and success:
            if primary_path:
                extracted = self._extract_read_file_code(output)
                if extracted:
                    start_line, code = extracted
                else:
                    start_line, code = 1, output

                shown_start = metadata.get("shown_start")
                shown_end = metadata.get("shown_end")
                total_lines = metadata.get("total_lines")
                pl = self._guess_language(primary_path)

                # File header
                rel_path = display_path_rel_to_cwd(primary_path, self.cwd)
                header = Text.assemble(
                    (rel_path, "accent"),
                    ("  ", "muted"),
                    (f"lines {shown_start}-{shown_end} of {total_lines}" if shown_start and shown_end and total_lines else "", "muted"),
                )
                blocks.append(header)
                trunc_suffix = (
                    f"\n... [truncated {total_lines} total lines]"
                    if total_lines is not None
                    else "\n... [truncated]"
                )
                code_display = truncate_text(
                    code,
                    self.config.model_name,
                    self._max_block_tokens,
                    suffix=trunc_suffix,
                )
                blocks.append(
                    self._make_syntax(
                        code_display,
                        pl,
                        line_numbers=True,
                        start_line=start_line,
                        word_wrap=False,
                        padding=0,
                    )
                )
            else:
                output_display = truncate_text(
                    output,
                    model=self.config.model_name,
                    max_tokens=self._max_block_tokens,
                )
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=False,
                        padding=0,
                    )
                )

        # ── WRITE / EDIT FILE ──
        elif name in {"write_file", "edit_file"} and success and diff:
            output_line = output.strip() if output.strip() else "completed"
            blocks.append(Text(output_line, style="muted"))
            diff_display = truncate_text(
                text=diff,
                model=self.config.model_name,
                max_tokens=self._max_block_tokens,
            )
            blocks.append(
                self._make_syntax(
                    diff_display,
                    "diff",
                    word_wrap=True,
                    padding=0,
                )
            )

        # ── SHELL ──
        elif name == "shell" and success:
            command = args.get("command")
            if isinstance(command, str) and command.strip():
                cmd_display = Text.assemble(
                    ("$ ", "highlight"),
                    (command.strip(), "code"),
                )
                blocks.append(cmd_display)

            if exit_code is not None:
                ec_style = "status_ok" if exit_code == 0 else "status_fail"
                blocks.append(Text(f"exit: {exit_code}", style=ec_style))

            output_display = truncate_text(
                output,
                self.config.model_name,
                self._max_block_tokens,
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── LIST DIR ──
        elif name == "list_dir" and success:
            entries = metadata.get("entries")
            path = metadata.get("path") or "unknown"
            summary = Text.assemble(
                (path, "accent"),
                ("  ", "muted"),
                (f"{entries} entries" if entries else "", "muted"),
            )
            blocks.append(summary)

            output_display = truncate_text(
                output,
                self.config.model_name,
                self._max_block_tokens,
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── GREP ──
        elif name == "grep" and success:
            matches = metadata.get("matches")
            files_searched = metadata.get("files_searched")
            summary_parts = []
            if matches is not None:
                summary_parts.append(f"{matches} matches")
            if files_searched is not None:
                summary_parts.append(f"{files_searched} files")
            blocks.append(Text(f"▸ {'  |  '.join(summary_parts)}", style="accent"))

            output_display = truncate_text(
                output, self.config.model_name, self._max_block_tokens
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── GLOB ──
        elif name == "glob" and success:
            matches = metadata.get("matches")
            if matches is not None:
                blocks.append(Text(f"▸ {matches} matches", style="accent"))

            output_display = truncate_text(
                output,
                self.config.model_name,
                self._max_block_tokens,
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── WEB SEARCH ──
        elif name == "web_search" and success:
            results = metadata.get("results")
            query = args.get("query")
            summary_parts = []
            if query:
                summary_parts.append(f'"{query}"')
            if results is not None:
                summary_parts.append(f"{results} results")
            blocks.append(Text(f"▸ {'  |  '.join(summary_parts)}", style="accent"))

            output_display = truncate_text(
                output,
                self.config.model_name,
                self._max_block_tokens,
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── WEB FETCH ──
        elif name == "web_fetch" and success:
            status_code = metadata.get("status_code")
            content_length = metadata.get("content_length")
            url = args.get("url")
            summary_parts = []
            if status_code is not None:
                summary_parts.append(f"HTTP {status_code}")
            if content_length is not None:
                summary_parts.append(f"{content_length} bytes")
            if url:
                summary_parts.append(str(url)[:60])
            blocks.append(Text(f"▸ {'  |  '.join(summary_parts)}", style="accent"))

            output_display = truncate_text(
                output,
                self.config.model_name,
                self._max_block_tokens,
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── TODOS ──
        elif name == "todos" and success:
            output_display = truncate_text(
                output,
                self.config.model_name,
                self._max_block_tokens,
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── MEMORY ──
        elif name == "memory" and success:
            action = args.get("action")
            key = args.get("key")
            found = metadata.get("found")
            summary_parts = []
            if action:
                summary_parts.append(str(action))
            if key:
                summary_parts.append(str(key))
            if found is not None:
                summary_parts.append("✓ found" if found else "✗ missing")
            blocks.append(Text(f"▸ {'  |  '.join(summary_parts)}", style="accent"))

            output_display = truncate_text(
                output,
                self.config.model_name,
                self._max_block_tokens,
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )

        # ── GENERIC / ERROR ──
        else:
            if error and not success:
                blocks.append(Text(error, style="status_fail"))

            output_display = truncate_text(
                output, self.config.model_name, self._max_block_tokens
            )
            if output_display.strip():
                blocks.append(
                    self._make_syntax(
                        output_display,
                        "text",
                        word_wrap=True,
                        padding=0,
                    )
                )
            else:
                blocks.append(Text("(no output)", style="muted_italic"))

        # Truncation note
        if truncated:
            blocks.append(Text("⚠ output truncated", style="warning"))

        # Status subtitle
        status_text = "✓ done" if success else "✗ failed"
        subtitle = Text(f" {status_text} ", style=status_style)

        panel = Panel(
            Group(*blocks),
            title=title,
            title_align="left",
            subtitle=subtitle,
            subtitle_align="right",
            border_style=border_style,
            style="panel_bg",
            box=box.ROUNDED,
            padding=(0, 2),
        )
        self.console.print()
        self.console.print(panel)

    # ───────────────────────────────────────────────────────────
    #  CONFIRMATION
    # ───────────────────────────────────────────────────────────

    # def handle_confirmation(self, confirmation: ToolConfirmation) -> ConfirmationResult:
    #     icon = TOOL_ICONS.get(confirmation.tool_name, "▸")

    #     output = [
    #         Text(f"  {icon} ", style="default"),
    #         Text(confirmation.tool_name, style="bold bright_yellow"),
    #         Text(""),
    #         Text(f"  {confirmation.description}", style="white"),
    #     ]

    #     if confirmation.command:
    #         output.append(Text(f"  $ {confirmation.command}", style="bold bright_red"))

    #     if confirmation.diff:
    #         diff_text = confirmation.diff.to_diff()
    #         output.append(
    #             Syntax(
    #                 diff_text,
    #                 "diff",
    #                 theme=SYNTAX_THEME,
    #                 word_wrap=True,
    #                 padding=0,
    #             )
    #         )

    #     self.console.print()
    #     self.console.print(
    #         Panel(
    #             Group(*output),
    #             title=Text("== APPROVAL REQUIRED ==", style="warning"),
    #             title_align="left",
    #             border_style="warning",
    #             box=box.DOUBLE,
    #             padding=(1, 2),
    #         )
    #     )
   
    #     response = Prompt.ask(
    #         "\nApprove?", choices=["y", "n", "yes", "no"], default="n",console=self.console
    #     )    
    #     if not response:
    #         response = "n"
    #     approved = response in {"y", "yes"}

    #     self.console.print()
    #     comment = self.console.input("  Add a comment (optional, press Enter to skip) > ").strip() or None

    #     return ConfirmationResult(approved=approved, comment=comment)

    def handle_confirmation(self, confirmation: ToolConfirmation) -> ConfirmationResult:
            # 1. Safely pause the custom loading thread to free up the terminal cursor
            was_loading = self._loading_thread and self._loading_thread.is_alive()
            self.stop_loading()

            # 2. Build the retro UI elements
            icon = TOOL_ICONS.get(confirmation.tool_name, "▸")

            output = [
                Text.assemble((f"{icon} ", "accent"), (confirmation.tool_name, "highlight")),
                Text(""),
                Text(confirmation.description, style="code"),
            ]

            if confirmation.command:
                output.append(Text(f"$ {confirmation.command}", style="status_fail_bold"))

            if confirmation.diff:
                diff_text = confirmation.diff.to_diff()
                output.append(
                    self._make_syntax(
                        diff_text,
                        "diff",
                        word_wrap=True,
                        padding=0,
                    )
                )

            # 3. Print the confirmation panel
            self.console.print()
            self.console.print(
                Panel(
                    Group(*output),
                    title=Text(" Approval Required ", style="warning"),
                    title_align="left",
                    border_style="warning",
                    style="panel_bg",
                    box=box.ROUNDED,
                    padding=(1, 2),
                )
            )

            # 4. Ask for approval using the app's native console
            response = Prompt.ask(
                "\nApprove?", 
                choices=["y", "n", "yes", "no"], 
                default="n", 
                console=self.console
            )    
            
            if not response:
                response = "n"
            approved = response.lower() in {"y", "yes"}

            self.console.print()
            comment = self.console.input("  Add a comment (optional, press Enter to skip) > ").strip() or None

            # 5. Resume the loading bar if the tool is proceeding
            if was_loading and approved:
                self.start_loading()

            return ConfirmationResult(approved=approved, comment=comment)

    # ───────────────────────────────────────────────────────────
    #  HELP
    # ───────────────────────────────────────────────────────────

    def show_help(self) -> None:
        def cmd(name: str) -> Text:
            return Text(name, style="accent")

        def desc(text: str) -> Text:
            return Text(text, style="code")

        table = Table(
            box=box.SIMPLE,
            border_style="border",
            show_edge=False,
            padding=(0, 1),
            expand=False,
        )
        table.add_column("Command", no_wrap=True)
        table.add_column("Description", no_wrap=False)

        table.add_section()
        table.add_row(cmd("/help"), desc("Show this help"))
        table.add_row(cmd("/exit"), desc("Exit the agent  (alias: /quit)"))
        table.add_row(cmd("/clear"), desc("Clear conversation history"))
        table.add_row(cmd("/config"), desc("Show current configuration"))

        table.add_section()
        table.add_row(cmd("/model <name>"), desc("Change the active model"))
        table.add_row(cmd("/approval <mode>"), desc("Change approval policy"))
        table.add_row(cmd("/reasoning <level>"), desc("Set reasoning effort (low/medium/high)"))
        table.add_row(cmd("/theme [name|num]"), desc("List or switch UI color theme (alias: /themes)"))

        table.add_section()
        table.add_row(cmd("/stats"), desc("Show session statistics"))
        table.add_row(cmd("/tools"), desc("List available tools"))
        table.add_row(cmd("/mcp"), desc("Show MCP server status"))
        table.add_row(cmd("/loading <on|off>"), desc("Toggle the loading bar"))

        table.add_section()
        table.add_row(cmd("/save"), desc("Save current session"))
        table.add_row(cmd("/sessions"), desc("List saved sessions"))
        table.add_row(cmd("/resume <id>"), desc("Resume a saved session"))
        table.add_row(cmd("/checkpoint [name]"), desc("Create a checkpoint"))
        table.add_row(cmd("/checkpoints"), desc("List available checkpoints"))
        table.add_row(cmd("/restore <id>"), desc("Restore a checkpoint"))

        tips = Text.assemble(
            ("▸ ", "accent_alt"),
            ("Type a message to chat • /theme switches colors • /approval auto skips confirmations", "muted"),
        )

        self.console.print(
            Panel(
                Group(
                    table,
                    Text(""),
                    tips,
                ),
                title=Text(" MY-PY Harness · Commands ", style="title"),
                title_align="left",
                border_style="border",
                style="panel_bg",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )
