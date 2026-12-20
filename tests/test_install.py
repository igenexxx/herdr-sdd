"""Tests for cross-platform install.sh (macOS, WSL, Linux)."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path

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

    def test_nine_harness_install_uninstall_and_real_dir_preservation(self) -> None:
        new_harnesses: tuple[tuple[str, str], ...] = (
            (".cursor", ".cursor/skills"),
            (".config/opencode", ".config/opencode/skills"),
            (".hermes", ".hermes/skills"),
            (".kiro", ".kiro/skills"),
            (".pi", ".pi/agent/skills"),
        )
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home = tmp / "home"
            for detect_rel, _ in new_harnesses:
                (home / detect_rel).mkdir(parents=True)

            # Pre-seed an unrelated custom skill directory inside one new harness root.
            unrelated_marker = home / ".pi" / "agent" / "skills" / "custom-skill" / "keep.txt"
            unrelated_marker.parent.mkdir(parents=True)
            unrelated_marker.write_text("keep", encoding="utf-8")

            env = {
                "HOME": str(home),
                "PATH": str(_make_clean_bin(tmp, include_herdr=True)),
                "SHELL": "/bin/bash",
                "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-sidebar", "--no-modify-path"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

            # All 5 newly added harnesses must receive symlinks for all 4 skills + herdr.
            for _, skills_rel in new_harnesses:
                skills_dir = home / skills_rel
                for skill in SKILLS:
                    link = skills_dir / skill
                    self.assertTrue(link.is_symlink(), f"Missing symlink {link}")
                    self.assertEqual(link.resolve(), (REPO_ROOT / "skills" / skill).resolve())
                self.assertTrue((skills_dir / "herdr").is_symlink(), f"Missing herdr link in {skills_dir}")

            # Absent harnesses (e.g., .codex, .copilot) must NOT have skill directories created.
            self.assertFalse((home / ".codex" / "skills").exists())
            self.assertFalse((home / ".copilot" / "skills").exists())

            # Replace one managed symlink with a real directory to prove --uninstall never deletes real dirs.
            real_dir_skill = home / ".cursor" / "skills" / "herdr-hud"
            real_dir_skill.unlink()
            real_dir_skill.mkdir()
            real_marker = real_dir_skill / "user-owned.txt"
            real_marker.write_text("do-not-delete", encoding="utf-8")

            res_un = _run_installer(["--uninstall"], env)
            self.assertEqual(res_un.returncode, 0, res_un.stderr + res_un.stdout)

            self.assertFalse((home / ".local" / "bin" / "herdr-hud").exists())
            for skill in SKILLS:
                self.assertFalse((home / ".agents" / "skills" / skill).exists())
            for _, skills_rel in new_harnesses:
                skills_dir = home / skills_rel
                for skill in SKILLS:
                    entry = skills_dir / skill
                    if entry == real_dir_skill:
                        continue
                    self.assertFalse(entry.exists() or entry.is_symlink(), f"Stale symlink left: {entry}")

            self.assertTrue(real_dir_skill.is_dir() and not real_dir_skill.is_symlink())
            self.assertEqual(real_marker.read_text(encoding="utf-8"), "do-not-delete")
            self.assertEqual(unrelated_marker.read_text(encoding="utf-8"), "keep")

    def test_dry_run_makes_no_filesystem_changes(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home = tmp / "home"
            (home / ".cursor").mkdir(parents=True)
            env = {
                "HOME": str(home),
                "PATH": str(_make_clean_bin(tmp)),
                "SHELL": "/bin/bash",
                "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-sidebar", "--dry-run"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("[dry-run]", res.stdout)
            self.assertFalse((home / ".local" / "bin" / "herdr-hud").exists())
            self.assertFalse((home / ".agents" / "skills").exists())
            self.assertFalse((home / ".cursor" / "skills").exists())
            self.assertFalse((home / ".bashrc").exists())


if __name__ == "__main__":
    unittest.main()
