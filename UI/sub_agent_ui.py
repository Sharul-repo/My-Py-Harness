import re
from rich.console import Console, Group
from rich.theme import Theme
from rich.text import Text
from rich.panel import Panel
from rich.table import Table
from rich.syntax import Syntax
from typing import Any
from pathlib import Path
from UI.themes import (
    DEFAULT_THEME,
    apply_theme_to_console,
    get_active_theme_key,
    resolve_theme,
)
from utils.paths import display_path_rel_to_cwd
from utils.text import truncate_text
from config.config import Config
from rich import box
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
#  SUB-AGENT THEME (managed via UI/themes.py)
# ═══════════════════════════════════════════════════════════════

SUB_AGENT_THEME = resolve_theme(DEFAULT_THEME).to_rich_theme(sub_agent=True)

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

_ACTIVE_THEME_SPEC = resolve_theme(get_active_theme_key()) or resolve_theme(DEFAULT_THEME)
SYNTAX_THEME = _ACTIVE_THEME_SPEC.syntax_theme

_console: Console | None = None


def sync_theme(theme_key: str) -> None:
    """Sync the sub-agent console and syntax theme with the active app theme."""
    global SUB_AGENT_THEME, SYNTAX_THEME, _ACTIVE_THEME_SPEC
    spec = resolve_theme(theme_key)
    if spec is None:
        return
    _ACTIVE_THEME_SPEC = spec
    SUB_AGENT_THEME = spec.to_rich_theme(sub_agent=True)
    SYNTAX_THEME = spec.syntax_theme
    if _console is not None:
        apply_theme_to_console(_console, spec.key, sub_agent=True)


def get_console() -> Console:
    global _console
    if _console is None:
        _console = Console(highlight=False)
        apply_theme_to_console(_console, get_active_theme_key(), sub_agent=True)
    return _console


class SubAgentUI:
    def __init__(self, config: Config, console: Console | None) -> None:
        self.config: Config = config
        self.console = console or get_console()
        self._assistant_stream_open = False
        self._tool_args_by_call_id: dict[str, dict[str, Any]] = {}
        self.cwd = Path.cwd()
        self._max_block_tokens = 250
        self._tool_start_time: dict[str, float] = {}

    def _make_syntax(self, code: str, lexer: str, **kwargs: Any) -> Syntax:
        return Syntax(
            code,
            lexer,
            theme=_ACTIVE_THEME_SPEC.syntax_theme,
            background_color=_ACTIVE_THEME_SPEC.bg_surface,
            **kwargs,
        )

    def print_welcome(self, title: str | None, lines: list[str] | None) -> None:
        body = "\n".join(lines or "")
        self.console.print()
        self.console.print(
            Panel(
                Text(body, style="code"),
                title=Text(f" {title or 'Sub-Agent'} ", style="title"),
                title_align="left",
                border_style="border",
                style="panel_bg",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )
        self.console.print()

    def Custom_text(self, title: str | None, lines: list[str] | None) -> None:
        body = "\n".join(lines or "")
        self.console.print(
            Panel(
                Text(body, style="code"),
                title=Text(f" {title or 'Sub-Agent'} ", style="title"),
                title_align="left",
                border_style="border",
                style="panel_bg",
                box=box.ROUNDED,
                padding=(1, 2),
            )
        )

    def begin_assistant(self) -> None:
        self.console.print()
        header = Text.assemble(
            ("● ", "accent"),
            ("Sub-Agent", "assistant_label"),
        )
        self.console.print(header)
        self._assistant_stream_open = True

    def stream_assistant_delta(self, content: str, High_lighting: bool = False) -> None:
        self.console.print(content, end="", markup=False, highlight=High_lighting)

    def end_assistant(self) -> None:
        if self._assistant_stream_open:
            self.console.print()
        self._assistant_stream_open = False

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

    def tool_call_start(
        self,
        call_id: str,
        name: str,
        tool_kind: str | None,
        arguments: dict[str, Any],
    ) -> None:
        self._tool_args_by_call_id[call_id] = arguments
        self._tool_start_time[call_id] = time.time()

        icon = TOOL_ICONS.get(name, "▸")

        title = Text.assemble(
            (f" {icon} ", "default"),
            (name, "tool"),
            ("  ", "muted"),
            (f"[{call_id[:8]}] ", "faint"),
        )

        display_args = dict(arguments)
        for key in ("path", "cwd"):
            val = display_args.get(key)
            if isinstance(val, str) and self.cwd:
                display_args[key] = str(display_path_rel_to_cwd(val, self.cwd))

        if display_args:
            content = self._render_args_table(name, display_args)
        else:
            content = Text("(no arguments)", style="muted_italic")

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
        }.get(suffix, "text")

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
        elapsed = ""
        if call_id in self._tool_start_time:
            dt = time.time() - self._tool_start_time[call_id]
            elapsed = f" {dt:.1f}s"
            del self._tool_start_time[call_id]

        icon = TOOL_ICONS.get(name, "▸")
        status_style = "status_ok" if success else "status_fail"
        border_style = "status_ok" if success else "status_fail"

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

        if truncated:
            blocks.append(Text("⚠ output truncated", style="warning"))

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
