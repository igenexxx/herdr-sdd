"""Tests for ANSI-aware clipping, wide Unicode width, and config validation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from herdr_hud.ansi import clip_ansi_line, columns, fit_lines_to_viewport, kv_row, pad_ansi, render_view_tabs, sparkline, strip_ansi, style, visible_width
from herdr_hud.config import HudConfigurationError, load_config


class AnsiUtilsTest(unittest.TestCase):
    def test_clip_preserves_ansi_and_respects_max_cols(self) -> None:
        colored = style("Hello wonderful terminal world", fg="cyan", bold=True)
        clipped = clip_ansi_line(colored, 12)
        self.assertLessEqual(visible_width(clipped), 12)
        self.assertTrue(strip_ansi(clipped).endswith("…"))
        self.assertTrue(clipped.endswith("\x1b[0m"))

    def test_clip_handles_wide_unicode_chars(self) -> None:
        line = "漢字テスト1234"
        clipped = clip_ansi_line(line, 7)
        self.assertLessEqual(visible_width(clipped), 7)
        self.assertEqual(strip_ansi(clipped), "漢字テ…")

    def test_fit_lines_to_viewport_exact_rows_and_cols(self) -> None:
        fitted = fit_lines_to_viewport(["abcdef", "123"], rows=4, cols=4)
        self.assertEqual(len(fitted), 4)
        self.assertEqual(strip_ansi(fitted[0]), "abc…")
        self.assertEqual(strip_ansi(fitted[1]), "123")
        self.assertEqual(fitted[2], "")
        self.assertEqual(fitted[3], "")

    def test_pad_ansi_columns_and_sparkline(self) -> None:
        tok = style("ok", fg="green")
        self.assertEqual(visible_width(pad_ansi(tok, 6, align="left")), 6)
        self.assertEqual(strip_ansi(pad_ansi(tok, 6, align="right")), "    ok")
        self.assertEqual(strip_ansi(pad_ansi(tok, 6, align="center")), "  ok  ")
        grid = columns([[style("A", fg="cyan"), "B"], ["X"]], [3, 2], gap="|")
        self.assertEqual([strip_ansi(r) for r in grid], ["A  |X ", "B  |  "])
        self.assertEqual(sparkline([0, 5, 10]), "▁▅█")
        self.assertEqual(sparkline([3, 3]), "▄▄")
        self.assertEqual(sparkline([]), "")

        row = kv_row("Diff", style("+12 -3", fg="green"), width=18)
        self.assertEqual(visible_width(row), 18)
        self.assertEqual(strip_ansi(row), "Diff        +12 -3")
        bar = strip_ansi(render_view_tabs(("Overview", "Agents"), active_view=2, hide_done=True))
        self.assertIn("[2:Agents]", bar)
        self.assertIn("[done:hidden]", bar)


class ConfigLoaderTest(unittest.TestCase):
    def test_loads_default_config(self) -> None:
        cfg = load_config()
        self.assertAlmostEqual(cfg.hud.split_ratio, 0.20)
        self.assertEqual(cfg.hud.min_split_rows, 28)
        self.assertEqual(cfg.sidebar.workspace_goal_token, "goal")

    def test_fails_closed_on_missing_file(self) -> None:
        with self.assertRaises(HudConfigurationError) as ctx:
            load_config(Path("/nonexistent/herdr_hud_defaults.json"))
        self.assertEqual(ctx.exception.code, "CONFIG_FILE_NOT_FOUND")

    def test_fails_closed_on_invalid_range(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"hud": {"split_ratio": 0.99}}), encoding="utf-8")
            with self.assertRaises(HudConfigurationError):
                load_config(bad)


if __name__ == "__main__":
    unittest.main()
