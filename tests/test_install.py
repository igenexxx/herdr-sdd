"""Tests for cross-platform install.sh (macOS, WSL, Linux)."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "install.sh"
SKILLS = ("herdr-hud", "herdr-orchestrate", "repo-context", "interactive-architecture-guide")
BASE_TOOLS = (
    "bash", "python3", "node", "git", "uname", "grep",
    "tr", "mktemp", "mv", "rm", "ln", "mkdir", "chmod", "dirname", "find",
)


def _make_clean_bin(tmp: Path, include_herdr: bool = False) -> Path:
    bin_dir = tmp / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for tool in BASE_TOOLS:
        src = shutil.which(tool)
        if src:
            os.symlink(src, bin_dir / tool)
    if include_herdr:
        stub = bin_dir / "herdr"
        stub.write_text('#!/usr/bin/env bash\n[ "${1:-}" = "--skill" ] && printf -- "---\\nname: herdr\\n---\\n"\n', encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return bin_dir


def _run_installer(args: Sequence[str], env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(INSTALL_SH), *args],
        env=dict(env),
        capture_output=True,
        text=True,
        check=False,
    )


class InstallScriptTests(unittest.TestCase):
    def test_macos_install_idempotent_path_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home = tmp / "home"
            (home / ".claude").mkdir(parents=True)
            (home / ".gemini").mkdir(parents=True)
            env = {
                "HOME": str(home),
                "PATH": str(_make_clean_bin(tmp, include_herdr=True)),
                "SHELL": "/bin/zsh",
                "HERDR_SDD_PLATFORM": "macos",
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-sidebar"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self._assert_links(home, present=True)
            self.assertTrue((home / ".agents" / "skills" / "herdr" / "SKILL.md").is_file())
            self.assertEqual((home / ".zshrc").read_text(encoding="utf-8").count("# >>> herdr-sdd >>>"), 1)

            res2 = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-sidebar"], env)
            self.assertEqual(res2.returncode, 0, res2.stderr + res2.stdout)
            self.assertEqual((home / ".zshrc").read_text(encoding="utf-8").count("# >>> herdr-sdd >>>"), 1)

            res3 = _run_installer(["--uninstall"], env)
            self.assertEqual(res3.returncode, 0, res3.stderr + res3.stdout)
            self._assert_links(home, present=False)

    def _assert_links(self, home: Path, *, present: bool) -> None:
        cli = home / ".local" / "bin" / "herdr-hud"
        self.assertEqual(cli.is_symlink(), present)
        for skill in SKILLS:
            agent_link = home / ".agents" / "skills" / skill
            self.assertEqual(agent_link.is_symlink(), present)
            self.assertEqual((home / ".claude" / "skills" / skill).is_symlink(), present)
            self.assertEqual((home / ".gemini" / "config" / "skills" / skill).is_symlink(), present)

    def test_wsl_warns_on_windows_herdr_exe_and_uses_bashrc(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home = tmp / "home"
            home.mkdir(parents=True)
            win_tools = tmp / "mnt" / "c" / "Tools"
            win_tools.mkdir(parents=True)
            marker = tmp / "exe_ran"
            herdr_exe = win_tools / "herdr.exe"
            herdr_exe.write_text(f"#!/usr/bin/env bash\ntouch {marker}\n", encoding="utf-8")
            herdr_exe.chmod(herdr_exe.stat().st_mode | stat.S_IXUSR)

            env = {
                "HOME": str(home),
                "PATH": f"{_make_clean_bin(tmp)}:{win_tools}",
                "SHELL": "/bin/bash",
                "HERDR_SDD_PLATFORM": "wsl",
                "HERDR_SDD_WIN_MOUNT_PREFIX": str(tmp / "mnt"),
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT)], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertFalse(marker.exists(), "Windows herdr.exe must never be executed from WSL")
            self.assertIn("Only Windows Herdr found", res.stderr)
            self.assertIn("herdr.exe", res.stderr)
            self.assertIn("# >>> herdr-sdd >>>", (home / ".bashrc").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
