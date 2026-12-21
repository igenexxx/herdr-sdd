"""CLI --help and --version smoke tests for herdr-hud root parser and all subcommands."""

from __future__ import annotations

import argparse
import contextlib
import io
import subprocess
import sys
import unittest
from pathlib import Path

from herdr_hud import __version__
from herdr_hud.cli import _build_parser, main

EXPECTED_SUBCOMMANDS: tuple[str, ...] = (
    "start",
    "update",
    "status",
    "stop",
    "run",
    "setup-sidebar",
    "watch",
    "otlp",
    "otlp-env",
)
BIN_PATH = Path(__file__).resolve().parents[1] / "bin" / "herdr-hud"


class CliHelpSmokeTest(unittest.TestCase):
    def test_version_is_synced_and_cli_version_flag_exits_zero(self) -> None:
        self.assertEqual(__version__, "2.0.0")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("herdr-hud 2.0.0", out.getvalue())

    def test_registered_subcommands_match_expected_set(self) -> None:
        parser = _build_parser()
        subparser_actions = [
            action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
        ]
        self.assertEqual(len(subparser_actions), 1)
        self.assertEqual(set(subparser_actions[0].choices.keys()), set(EXPECTED_SUBCOMMANDS))

    def test_root_and_all_subcommands_help_exit_zero(self) -> None:
        invocations: tuple[tuple[str, ...], ...] = (
            ("--help",),
            *((cmd, "--help") for cmd in EXPECTED_SUBCOMMANDS),
        )
        for argv in invocations:
            with self.subTest(argv=argv):
                out = io.StringIO()
                err = io.StringIO()
                with (
                    contextlib.redirect_stdout(out),
                    contextlib.redirect_stderr(err),
                    self.assertRaises(SystemExit) as ctx,
                ):
                    main(argv)
                self.assertEqual(ctx.exception.code, 0, msg=err.getvalue())
                self.assertIn("usage:", out.getvalue())
                if argv[0] == "update":
                    self.assertIn("14/20 70%", out.getvalue())
                if argv[0] == "watch":
                    self.assertIn("--no-reap", out.getvalue())
                    self.assertIn("--reap-merged-after-sec", out.getvalue())

    def test_bin_entrypoint_help_and_version_subprocess(self) -> None:
        for argv, expected in (
            (["--help"], "usage: herdr-hud"),
            (["update", "--help"], "14/20 70%"),
            (["watch", "--help"], "--no-reap"),
            (["watch", "--help"], "--reap-merged-after-sec"),
            (["otlp", "--help"], "--budget-usd"),
            (["otlp-env", "--help"], "--format"),
            (["--version"], "herdr-hud 2.0.0"),
        ):
            with self.subTest(argv=argv):
                proc = subprocess.run(
                    [sys.executable, str(BIN_PATH), *argv],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
                self.assertIn(expected, proc.stdout)


if __name__ == "__main__":
    unittest.main()
