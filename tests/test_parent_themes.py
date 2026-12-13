r"""Comprehensive tests for parent terminal UI theme parity with the web version.

Run from parent or Agentic-coding:
  uv run python tests/test_parent_themes.py
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PARENT_DIR = Path(__file__).resolve().parent.parent
if str(PARENT_DIR) not in sys.path:
    sys.path.insert(0, str(PARENT_DIR))

from rich.console import Console
from config.config import Config, ModelConfig
from UI import themes as ui_themes
from UI import tui as ui_tui
from UI import sub_agent_ui as ui_sub
import main as cli_main


class FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def _extract_js_themes() -> dict:
    web_dir = PARENT_DIR / ("web-ui" if (PARENT_DIR / "web-ui").is_dir() else "Agentic-coding")
    js_path = web_dir / "frontend" / "js" / "themes.js"
    text = js_path.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(
        r'"([a-z-]+)":\s*\{(.*?)\n\s*\},', text, flags=re.DOTALL
    ):
        key, body = m.group(1), m.group(2)
        fields = dict(re.findall(r'(\w+):\s*"([^"]+)"', body))
        if fields:
            out[key] = fields
    return out


class ParentThemeTests(unittest.TestCase):
    def test_web_theme_parity(self):
        js_themes = _extract_js_themes()
        self.assertEqual(ui_themes.DEFAULT_THEME, "minimal-black")
        self.assertIn("minimal-black", ui_themes.THEMES)
        self.assertTrue(set(js_themes.keys()).issubset(set(ui_themes.THEMES.keys())))
        for key, js_spec in js_themes.items():
            py_spec = ui_themes.THEMES[key]
            self.assertEqual(py_spec.bg_canvas, js_spec["bgCanvas"], key)
            self.assertEqual(py_spec.bg_surface, js_spec["bgSurface"], key)
            self.assertEqual(py_spec.primary, js_spec["primary"], key)
            self.assertEqual(py_spec.secondary, js_spec["secondary"], key)
            self.assertEqual(py_spec.fg, js_spec["fg"], key)
            self.assertEqual(len(py_spec.palette_preview), 8, key)
            self.assertEqual(py_spec.palette_preview[0], js_spec["bgCanvas"])
            self.assertEqual(py_spec.palette_preview[1], js_spec["bgSurface"])

    def test_resolve_and_preference_roundtrip(self):
        self.assertEqual(ui_themes.resolve_theme("1").key, "minimal-black")
        self.assertEqual(ui_themes.resolve_theme("black").key, "minimal-black")
        self.assertEqual(ui_themes.resolve_theme("default").key, "minimal-black")
        self.assertEqual(ui_themes.resolve_theme("3").key, "catppuccin-mocha")
        self.assertEqual(ui_themes.resolve_theme("Retro Phosphor").key, "retro-phosphor")
        self.assertEqual(ui_themes.resolve_theme("nord").key, "nord-frost")
        self.assertEqual(ui_themes.resolve_theme("tokyo_night").key, "tokyo-night")
        self.assertIsNone(ui_themes.resolve_theme("nonexistent"))

        with tempfile.TemporaryDirectory() as td:
            pref = Path(td) / "theme.txt"
            self.assertEqual(ui_themes.get_preferred_theme_key(pref), "minimal-black")
            ui_themes.save_theme_preference("catppuccin-mocha", path=pref)
            self.assertEqual(ui_themes.load_theme_preference(pref), "catppuccin-mocha")
            self.assertEqual(ui_themes.get_preferred_theme_key(pref), "catppuccin-mocha")

    def test_console_stack_bounded_and_osc_background(self):
        buf = io.StringIO()
        con = Console(file=buf, force_terminal=True, color_system="truecolor", width=110)
        for spec in list(ui_themes.THEMES.values()) * 3:
            ui_themes.apply_theme_to_console(con, spec.key, sub_agent=False)
            self.assertLessEqual(len(con._theme_stack._entries), 2)

        spec = ui_themes.THEMES["catppuccin-mocha"]
        tty = FakeTTY()
        sent = ui_themes.apply_terminal_background(spec, stream=tty)
        self.assertTrue(sent)
        self.assertIn("\x1b]11;#211815\x07", tty.getvalue())
        self.assertIn("\x1b]10;#f2e5dc\x07", tty.getvalue())

        non_tty = io.StringIO()
        self.assertFalse(ui_themes.apply_terminal_background(spec, stream=non_tty))
        self.assertEqual(non_tty.getvalue(), "")

    def test_tui_renders_swatches_panels_and_syntax_backgrounds(self):
        cfg = Config(model=ModelConfig(name="test/model"), cwd=PARENT_DIR)
        buf = io.StringIO()
        con = Console(file=buf, force_terminal=True, color_system="truecolor", width=120)
        ui_themes.apply_theme_to_console(con, "tokyo-night", sub_agent=False)
        tui = ui_tui.TUI(config=cfg, console=con)

        with tempfile.TemporaryDirectory() as td:
            pref = Path(td) / "theme.txt"
            tui.set_theme("catppuccin-mocha", pref_path=pref)
            buf.seek(0)
            buf.truncate(0)

            tui.show_themes()
            themes_ansi = buf.getvalue()
            # Rich emits 48;2;r;g;b truecolor background on swatches (33,24,21 = #211815; 203,166,247 = #cba6f7)
            self.assertIn("Catppuccin Mocha", themes_ansi)
            self.assertIn("48;2;43;32;28", themes_ansi)   # #2b201c bg_surface swatch & panel_bg
            self.assertIn("48;2;203;166;247", themes_ansi)  # #cba6f7 primary swatch
            self.assertIn("/themes", themes_ansi)

            buf.seek(0)
            buf.truncate(0)
            tui.print_welcome("MY-PY Harness", ["line1"])
            tui.tool_call_start("c1", "read_file", "READ", {"path": "main.py", "offset": 1, "limit": 5})
            tui.tool_call_complete(
                "c1",
                "read_file",
                "READ",
                True,
                "Showing lines 1-2 of 10\n\n     1|def hi():\n     2|    return 42",
                None,
                {"path": "main.py", "total_lines": 10, "shown_start": 1, "shown_end": 2},
                None,
                True,
                None,
            )
            tui.tool_call_complete(
                "c2",
                "shell",
                "SHELL",
                True,
                "ok_shell",
                None,
                {},
                None,
                False,
                0,
            )
            tui.show_help()
            rendered = buf.getvalue()
            self.assertIn("● running", rendered)
            self.assertIn("✓ done", rendered)
            self.assertIn("⚠ output truncated", rendered)
            self.assertIn("48;2;43;32;28", rendered)  # Catppuccin surface background across panels & Syntax

            # Switch live to retro-phosphor and verify surface background changes to #0e2815 (14,40,21)
            tui.set_theme("retro-phosphor", pref_path=pref)
            buf.seek(0)
            buf.truncate(0)
            tui.show_help()
            retro_rendered = buf.getvalue()
            self.assertIn("48;2;14;40;21", retro_rendered)
            self.assertIn("38;2;57;255;122", retro_rendered)  # #39ff7a primary

    def test_subagent_ui_syncs_surface_background(self):
        cfg = Config(model=ModelConfig(name="test/model"), cwd=PARENT_DIR)
        buf = io.StringIO()
        con = Console(file=buf, force_terminal=True, color_system="truecolor", width=110)
        ui_themes.apply_theme_to_console(con, "gruvbox-amber", sub_agent=True)
        ui_sub.sync_theme("gruvbox-amber")
        sub = ui_sub.SubAgentUI(config=cfg, console=con)
        sub.print_welcome("Sub", ["Testing theme"])
        sub.tool_call_complete("s1", "shell", "SHELL", True, "sub_ok", None, {}, None, False, 0)
        out = buf.getvalue()
        # gruvbox-amber bg_surface = #2c241b (44,36,27)
        self.assertIn("48;2;44;36;27", out)

    def test_cli_theme_and_themes_commands(self):
        cfg = Config(model=ModelConfig(name="test/model"), cwd=PARENT_DIR)
        buf = io.StringIO()
        con = Console(file=buf, force_terminal=True, color_system="truecolor", width=120)
        ui_themes.apply_theme_to_console(con, "tokyo-night", sub_agent=False)
        cli = cli_main.CLI(cfg)
        cli.tui = ui_tui.TUI(config=cfg, console=con)

        with tempfile.TemporaryDirectory() as td:
            pref = Path(td) / "theme.txt"
            with patch.object(ui_themes, "THEME_PREF_FILE", pref):
                with patch.object(cli_main, "console", con):
                    keep_going = asyncio.run(cli._handle_command("/themes"))
                    self.assertTrue(keep_going)
                    self.assertIn("Themes · Active:", buf.getvalue())

                    buf.seek(0)
                    buf.truncate(0)
                    keep_going = asyncio.run(cli._handle_command("/theme 7"))
                    self.assertTrue(keep_going)
                    self.assertEqual(cli.tui.theme_spec.key, "retro-phosphor")
                    self.assertEqual(pref.read_text(encoding="utf-8").strip(), "retro-phosphor")

                    keep_going = asyncio.run(cli._handle_command("/theme black"))
                    self.assertTrue(keep_going)
                    self.assertEqual(cli.tui.theme_spec.key, "minimal-black")
                    self.assertEqual(pref.read_text(encoding="utf-8").strip(), "minimal-black")

    def test_loading_bar_uses_active_theme_colors(self):
        buf = io.StringIO()
        con = Console(file=buf, force_terminal=True, color_system="truecolor")
        bar = ui_tui._LoadingBar(con)
        ui_themes.set_active_theme_key("catppuccin-mocha")
        out = io.StringIO()

        def stop_soon(_secs):
            bar.stop()

        with patch.object(ui_tui, "sys") as mock_sys:
            mock_sys.stdout = out
            with patch.object(ui_tui.time, "sleep", side_effect=stop_soon):
                bar.start("thinking")

        written = out.getvalue()
        self.assertIn("\x1b[38;2;203;166;247m", written)  # #cba6f7 primary spinner
        self.assertIn("\x1b[38;2;250;179;135m", written)  # #fab387 secondary bar

    def test_minimal_black_sky_blue_and_read_file_truncation(self):
        cfg = Config(model=ModelConfig(name="test/model"), cwd=PARENT_DIR)
        buf = io.StringIO()
        con = Console(file=buf, force_terminal=True, color_system="truecolor", width=120)
        ui_themes.apply_theme_to_console(con, "minimal-black", sub_agent=False)
        tui = ui_tui.TUI(config=cfg, console=con)
        tui.set_theme("minimal-black", persist=False)

        tui.print_welcome("MY-PY Harness", [])
        welcome_out = buf.getvalue()
        # Sky blue #38bdf8 -> 56;189;248 on banner text & #000000 black background
        self.assertIn("38;2;56;189;248", welcome_out)
        self.assertIn("48;2;0;0;0", welcome_out)

        buf.seek(0)
        buf.truncate(0)
        tui.begin_assistant()
        tui.end_assistant()
        assistant_hdr = buf.getvalue()
        self.assertIn("Assistant", assistant_hdr)
        self.assertIn("38;2;56;189;248", assistant_hdr)

        # Large read_file output (>250 tokens) must truncate with "... [truncated N total lines]"
        buf.seek(0)
        buf.truncate(0)
        long_lines = "\n".join(f"{i:6}|val_{i} = 'line payload number {i}'" for i in range(1, 121))
        raw_out = f"Showing lines 1-120 of 120\n\n{long_lines}"
        tui.tool_call_complete(
            "rf1",
            "read_file",
            "READ",
            True,
            raw_out,
            None,
            {"path": "big_file.py", "total_lines": 120, "shown_start": 1, "shown_end": 120},
            None,
            False,
            None,
        )
        rf_out = buf.getvalue()
        plain = re.sub(r"\x1b\[[0-9;]*m", "", rf_out)
        self.assertIn("[truncated 120 total lines]", plain)
        self.assertNotIn("line payload number 120", plain)

        # SubAgentUI read_file truncation too
        buf.seek(0)
        buf.truncate(0)
        ui_sub.sync_theme("minimal-black")
        sub = ui_sub.SubAgentUI(config=cfg, console=con)
        sub.tool_call_complete(
            "rf2",
            "read_file",
            "READ",
            True,
            raw_out,
            None,
            {"path": "big_file.py", "total_lines": 120, "shown_start": 1, "shown_end": 120},
            None,
            False,
            None,
        )
        sub_plain = re.sub(r"\x1b\[[0-9;]*m", "", buf.getvalue())
        self.assertIn("[truncated 120 total lines]", sub_plain)
        self.assertNotIn("line payload number 120", sub_plain)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ParentThemeTests)
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    sys.exit(0 if res.wasSuccessful() else 1)
