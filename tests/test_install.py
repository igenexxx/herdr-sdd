"""Tests for cross-platform install.sh (macOS, WSL, Linux)."""

from __future__ import annotations

import ast
import os
import re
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
            target = bin_dir / tool
            if not target.exists():
                os.symlink(src, target)
    if include_herdr:
        stub = bin_dir / "herdr"
        stub.write_text('#!/usr/bin/env bash\n[ "${1:-}" = "--skill" ] && printf -- "---\\nname: herdr\\n---\\n"\n', encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return bin_dir


def _install_logging_herdr(
    bin_dir: Path,
    log_path: Path,
    *,
    server_running: bool = True,
    fail_first_link_marker: Path | None = None,
    integration_status_output: str = "claude: outdated (v0.8.0)\ncodex: current (v0.9.5)\n",
) -> Path:
    marker_block = ""
    if fail_first_link_marker is not None:
        marker_block = (
            f'    if [ ! -f "{fail_first_link_marker}" ]; then\n'
            f'      printf "1\\n" > "{fail_first_link_marker}"\n'
            '      printf "already linked\\n" >&2\n'
            "      exit 1\n"
            "    fi\n"
        )
    server_status_cmd = (
        'printf "status: running\\nprivate_protocol: 22\\n"; exit 0'
        if server_running
        else "exit 1"
    )
    escaped_integration = integration_status_output.replace("\n", "\\n")
    script = (
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$*" >> "{log_path}"\n'
        'case "${1:-}" in\n'
        '  --skill) printf -- "---\\nname: herdr\\n---\\n"; exit 0 ;;\n'
        '  --version) printf "herdr 0.9.5\\n"; exit 0 ;;\n'
        '  status)\n'
        '    if [ "${2:-}" = "server" ]; then\n'
        f"      {server_status_cmd}\n"
        '    fi\n'
        f'    printf \'{{"server":{{"running":{str(server_running).lower()},"protocol":22}}}}\\n\'; exit 0 ;;\n'
        '  config) exit 0 ;;\n'
        '  server) exit 0 ;;\n'
        '  integration)\n'
        '    if [ "${2:-}" = "status" ]; then\n'
        f'      printf %b "{escaped_integration}"\n'
        "      exit 0\n"
        "    fi\n"
        "    exit 0 ;;\n"
        '  plugin)\n'
        '    if [ "${2:-}" = "link" ]; then\n'
        f"{marker_block}"
        "      exit 0\n"
        "    fi\n"
        '    if [ "${2:-}" = "list" ]; then printf \'{"plugins":[]}\\n\'; exit 0; fi\n'
        "    exit 0 ;;\n"
        "esac\n"
        "exit 0\n"
    )
    stub = bin_dir / "herdr"
    stub.write_text(script, encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return stub


def _make_stub_exe(bin_dir: Path, name: str, body: str = "#!/usr/bin/env bash\nexit 0\n") -> Path:
    path = bin_dir / name
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _run_installer(args: Sequence[str], env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(INSTALL_SH), *args],
        env=dict(env),
        capture_output=True,
        text=True,
        check=False,
    )


class InstallScriptTests(unittest.TestCase):
    def test_harness_skill_map_uses_home_relative_suffixes(self) -> None:
        text = INSTALL_SH.read_text(encoding="utf-8")
        match = re.search(r"HARNESS_SKILL_MAP=\((.*?)\n\)", text, re.DOTALL)
        self.assertIsNotNone(match, "HARNESS_SKILL_MAP declaration not found in install.sh")
        body = match.group(1) if match else ""
        self.assertNotIn("$HOME", body, "HARNESS_SKILL_MAP entries must be $HOME-relative suffixes")
        entries = re.findall(r'"([^"]+)"', body)
        self.assertEqual(len(entries), 9)
        for entry in entries:
            root_rel, skills_rel = entry.split(":", 1)
            self.assertFalse(root_rel.startswith("/"), f"Expected relative root, got {root_rel}")
            self.assertFalse(skills_rel.startswith("/"), f"Expected relative skills dir, got {skills_rel}")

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
        self.assertEqual((home / ".local" / "bin" / "herdr-hud").is_symlink(), present)
        self.assertEqual((home / ".local" / "bin" / "herdr-sdd-doctor").is_symlink(), present)
        self.assertEqual((home / ".local" / "bin" / "herdr-sdd-mcp").is_symlink(), present)
        if present:
            self.assertEqual(
                (home / ".local" / "bin" / "herdr-sdd-doctor").resolve(),
                (REPO_ROOT / "plugin" / "herdr-sdd-doctor").resolve(),
            )
            self.assertEqual(
                (home / ".local" / "bin" / "herdr-sdd-mcp").resolve(),
                (REPO_ROOT / "mcp_server" / "herdr-sdd-mcp").resolve(),
            )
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

            res_un = _run_installer(["--uninstall"], env)
            self.assertEqual(res_un.returncode, 0, res_un.stderr + res_un.stdout)
            self.assertFalse(marker.exists(), "Windows herdr.exe must never be executed on --uninstall")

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
            self.assertFalse((home / ".local" / "bin" / "herdr-sdd-doctor").exists())
            self.assertFalse((home / ".local" / "bin" / "herdr-sdd-mcp").exists())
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

    def test_doctor_bin_crlf_strip_chmod_and_real_file_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            fake_repo = tmp / "fake-repo"
            hud_bin = fake_repo / "skills" / "herdr-hud" / "bin" / "herdr-hud"
            hud_bin.parent.mkdir(parents=True)
            hud_bin.write_bytes(b"#!/usr/bin/env bash\r\necho hud\r\n")
            hud_bin.chmod(0o644)
            for skill in SKILLS:
                (fake_repo / "skills" / skill).mkdir(parents=True, exist_ok=True)
            doctor_bin = fake_repo / "plugin" / "herdr-sdd-doctor"
            doctor_bin.parent.mkdir(parents=True)
            doctor_bin.write_bytes(b"#!/usr/bin/env python3\r\nprint('ok')\r\n")
            doctor_bin.chmod(0o644)

            home = tmp / "home"
            home.mkdir()
            env = {
                "HOME": str(home),
                "PATH": str(_make_clean_bin(tmp)),
                "SHELL": "/bin/bash",
                "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(fake_repo), "--no-sidebar", "--no-plugin", "--no-modify-path"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

            # Both executables must be stripped of CRLF and marked executable.
            for exe in (hud_bin, doctor_bin):
                self.assertNotIn(b"\r", exe.read_bytes(), f"CRLF not stripped from {exe}")
                self.assertTrue(os.access(exe, os.X_OK), f"Executable bit not set on {exe}")

            doc_link = home / ".local" / "bin" / "herdr-sdd-doctor"
            self.assertTrue(doc_link.is_symlink())
            self.assertEqual(doc_link.resolve(), doctor_bin.resolve())

            # Replace symlink with a real file: --uninstall must NOT delete user-owned non-symlinks.
            doc_link.unlink()
            doc_link.write_text("custom-wrapper", encoding="utf-8")
            res_un = _run_installer(["--uninstall"], env)
            self.assertEqual(res_un.returncode, 0, res_un.stderr + res_un.stdout)
            self.assertTrue(doc_link.is_file() and not doc_link.is_symlink())
            self.assertEqual(doc_link.read_text(encoding="utf-8"), "custom-wrapper")

    def test_mcp_bin_crlf_strip_chmod_symlink_and_real_file_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            fake_repo = tmp / "fake-repo"
            hud_bin = fake_repo / "skills" / "herdr-hud" / "bin" / "herdr-hud"
            hud_bin.parent.mkdir(parents=True)
            hud_bin.write_bytes(b"#!/usr/bin/env bash\necho hud\n")
            hud_bin.chmod(0o755)
            for skill in SKILLS:
                (fake_repo / "skills" / skill).mkdir(parents=True, exist_ok=True)
            mcp_bin = fake_repo / "mcp_server" / "herdr-sdd-mcp"
            mcp_bin.parent.mkdir(parents=True)
            mcp_bin.write_bytes(b"#!/usr/bin/env python3\r\nprint('mcp')\r\n")
            mcp_bin.chmod(0o644)

            home = tmp / "home"
            home.mkdir()
            env = {
                "HOME": str(home),
                "PATH": str(_make_clean_bin(tmp)),
                "SHELL": "/bin/bash",
                "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(fake_repo), "--no-sidebar", "--no-plugin", "--no-modify-path"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("herdr-sdd-mcp --version", res.stdout)

            # CRLF stripped and executable bit set on mcp_server/herdr-sdd-mcp.
            self.assertNotIn(b"\r", mcp_bin.read_bytes())
            self.assertTrue(os.access(mcp_bin, os.X_OK))

            mcp_link = home / ".local" / "bin" / "herdr-sdd-mcp"
            self.assertTrue(mcp_link.is_symlink())
            self.assertEqual(mcp_link.resolve(), mcp_bin.resolve())

            # --uninstall removes managed symlink cleanly.
            res_un1 = _run_installer(["--uninstall"], env)
            self.assertEqual(res_un1.returncode, 0, res_un1.stderr + res_un1.stdout)
            self.assertFalse(mcp_link.exists() or mcp_link.is_symlink())

            # Reinstall, replace symlink with a real file: --uninstall must preserve it.
            res2 = _run_installer(["--repo-dir", str(fake_repo), "--no-sidebar", "--no-plugin", "--no-modify-path"], env)
            self.assertEqual(res2.returncode, 0, res2.stderr + res2.stdout)
            mcp_link.unlink()
            mcp_link.write_text("custom-mcp-wrapper", encoding="utf-8")
            res_un2 = _run_installer(["--uninstall"], env)
            self.assertEqual(res_un2.returncode, 0, res_un2.stderr + res_un2.stdout)
            self.assertTrue(mcp_link.is_file() and not mcp_link.is_symlink())
            self.assertEqual(mcp_link.read_text(encoding="utf-8"), "custom-mcp-wrapper")

    def test_no_plugin_and_no_sidebar_decoupled_with_doctor_integration_upgrades(self) -> None:
        # Case 1: --no-sidebar MUST skip sidebar + doctor upgrades, yet STILL link native plugin.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home, xdg = tmp / "home", tmp / "xdg"
            home.mkdir()
            bin_dir = _make_clean_bin(tmp)
            herdr_log = tmp / "herdr.log"
            _install_logging_herdr(bin_dir, herdr_log, server_running=True)
            _make_stub_exe(bin_dir, "claude")
            env = {
                "HOME": str(home), "XDG_CONFIG_HOME": str(xdg),
                "PATH": str(bin_dir), "SHELL": "/bin/bash", "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-sidebar", "--no-modify-path"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            calls = herdr_log.read_text(encoding="utf-8").splitlines()
            self.assertIn(f"plugin link {REPO_ROOT.resolve()}", calls)
            self.assertFalse((xdg / "herdr" / "config.toml").exists(), "--no-sidebar must skip setup-sidebar")
            self.assertFalse(any(c.startswith("integration install") for c in calls))

        # Case 2: --no-plugin MUST skip plugin linking, yet STILL run setup-sidebar + doctor.py --fix-integrations.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home, xdg = tmp / "home", tmp / "xdg"
            home.mkdir()
            bin_dir = _make_clean_bin(tmp)
            herdr_log = tmp / "herdr.log"
            _install_logging_herdr(
                bin_dir, herdr_log, server_running=True,
                integration_status_output="claude: outdated (v0.8.0)\ncodex: current (v0.9.5)\n",
            )
            _make_stub_exe(bin_dir, "claude")
            _make_stub_exe(bin_dir, "codex")
            env = {
                "HOME": str(home), "XDG_CONFIG_HOME": str(xdg),
                "PATH": str(bin_dir), "SHELL": "/bin/bash", "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-plugin", "--no-modify-path"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            calls = herdr_log.read_text(encoding="utf-8").splitlines()
            self.assertTrue((xdg / "herdr" / "config.toml").is_file(), "--no-plugin must NOT skip setup-sidebar")
            self.assertIn("server reload-config", calls)
            self.assertIn("integration install claude", calls, "doctor.py --fix-integrations must upgrade outdated claude")
            self.assertNotIn("integration install codex", calls, "current codex integration must not be reinstalled")
            self.assertFalse(any(c.startswith("plugin link") for c in calls), "--no-plugin must skip plugin link")

        # Case 3: Default (neither flag) MUST run BOTH setup-sidebar/doctor upgrades AND plugin link.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home, xdg = tmp / "home", tmp / "xdg"
            home.mkdir()
            bin_dir = _make_clean_bin(tmp)
            herdr_log = tmp / "herdr.log"
            _install_logging_herdr(bin_dir, herdr_log, server_running=True)
            _make_stub_exe(bin_dir, "claude")
            env = {
                "HOME": str(home), "XDG_CONFIG_HOME": str(xdg),
                "PATH": str(bin_dir), "SHELL": "/bin/bash", "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-modify-path"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            calls = herdr_log.read_text(encoding="utf-8").splitlines()
            self.assertTrue((xdg / "herdr" / "config.toml").is_file())
            self.assertIn("integration install claude", calls)
            self.assertIn(f"plugin link {REPO_ROOT.resolve()}", calls)

    def test_plugin_link_idempotent_recovery_server_down_and_uninstall_unlink(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home = tmp / "home"
            home.mkdir()
            bin_dir = _make_clean_bin(tmp)
            herdr_log = tmp / "herdr.log"

            # Subcase A: server stopped -> warns cleanly and skips plugin link.
            _install_logging_herdr(bin_dir, herdr_log, server_running=False)
            env = {"HOME": str(home), "PATH": str(bin_dir), "SHELL": "/bin/bash", "HERDR_SDD_PLATFORM": "linux"}
            res_down = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-sidebar", "--no-modify-path"], env)
            self.assertEqual(res_down.returncode, 0, res_down.stderr + res_down.stdout)
            self.assertIn("Herdr server not running; skipping herdr plugin link", res_down.stderr)
            self.assertFalse(any(c.startswith("plugin link") for c in herdr_log.read_text(encoding="utf-8").splitlines()))

            # Subcase B: server running, first plugin link fails ("already linked") -> unlinks & re-links cleanly.
            herdr_log.write_text("", encoding="utf-8")
            _install_logging_herdr(
                bin_dir, herdr_log, server_running=True, fail_first_link_marker=tmp / "link_failed_once",
            )
            res_relink = _run_installer(["--repo-dir", str(REPO_ROOT), "--no-sidebar", "--no-modify-path"], env)
            self.assertEqual(res_relink.returncode, 0, res_relink.stderr + res_relink.stdout)
            calls = herdr_log.read_text(encoding="utf-8").splitlines()
            expected_link = f"plugin link {REPO_ROOT.resolve()}"
            self.assertEqual(calls.count(expected_link), 2)
            self.assertIn("plugin unlink herdr-sdd", calls)

            # Subcase C: --uninstall --no-plugin skips plugin unlink; plain --uninstall invokes plugin unlink.
            herdr_log.write_text("", encoding="utf-8")
            res_un_no_pl = _run_installer(["--uninstall", "--no-plugin"], env)
            self.assertEqual(res_un_no_pl.returncode, 0, res_un_no_pl.stderr + res_un_no_pl.stdout)
            self.assertEqual(herdr_log.read_text(encoding="utf-8").strip(), "")

            res_un = _run_installer(["--uninstall"], env)
            self.assertEqual(res_un.returncode, 0, res_un.stderr + res_un.stdout)
            self.assertIn("plugin unlink herdr-sdd", herdr_log.read_text(encoding="utf-8").splitlines())

    def test_dry_run_makes_no_filesystem_changes(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            home, xdg = tmp / "home", tmp / "xdg"
            (home / ".cursor").mkdir(parents=True)
            bin_dir = _make_clean_bin(tmp)
            herdr_log = tmp / "herdr.log"
            _install_logging_herdr(bin_dir, herdr_log, server_running=True)
            env = {
                "HOME": str(home),
                "XDG_CONFIG_HOME": str(xdg),
                "PATH": str(bin_dir),
                "SHELL": "/bin/bash",
                "HERDR_SDD_PLATFORM": "linux",
            }
            res = _run_installer(["--repo-dir", str(REPO_ROOT), "--dry-run"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("[dry-run]", res.stdout)
            self.assertIn("plugin link", res.stdout)
            self.assertIn("doctor.py --fix-integrations", res.stdout)
            self.assertFalse((home / ".local" / "bin" / "herdr-hud").exists())
            self.assertFalse((home / ".local" / "bin" / "herdr-sdd-doctor").exists())
            self.assertFalse((home / ".local" / "bin" / "herdr-sdd-mcp").exists())
            self.assertFalse((home / ".agents" / "skills").exists())
            self.assertFalse((home / ".cursor" / "skills").exists())
            self.assertFalse((home / ".bashrc").exists())
            self.assertFalse((xdg / "herdr" / "config.toml").exists())
            # Only read-only `status server` may be called during --dry-run (no mutating herdr commands).
            logged = herdr_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(logged, ["status server"])

            # --uninstall --dry-run must print [dry-run] plugin unlink without executing it.
            herdr_log.write_text("", encoding="utf-8")
            res_un_dry = _run_installer(["--uninstall", "--dry-run"], env)
            self.assertEqual(res_un_dry.returncode, 0, res_un_dry.stderr + res_un_dry.stdout)
            self.assertIn("[dry-run]", res_un_dry.stdout)
            self.assertIn("plugin unlink herdr-sdd", res_un_dry.stdout)
            self.assertEqual(herdr_log.read_text(encoding="utf-8").strip(), "")

    def test_help_flag_works_under_minimal_base_tools_and_lists_flags(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            env = {"HOME": str(tmp), "PATH": str(_make_clean_bin(tmp)), "HERDR_SDD_PLATFORM": "linux"}
            res = _run_installer(["--help"], env)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("--no-plugin", res.stdout)
            self.assertIn("--no-sidebar", res.stdout)
            self.assertIn("--uninstall", res.stdout)
            self.assertIn("herdr-sdd-mcp", res.stdout)

    def test_ci_enforces_py310_target_and_logging_herdr_stub_output(self) -> None:
        # Regression: test_install.py must stay Python 3.10 syntax-compatible and CI must enforce py310.
        ast.parse(Path(__file__).read_text(encoding="utf-8"), filename=__file__, feature_version=(3, 10))
        ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("ruff check --isolated --target-version py310", ci_text)

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            log_path = tmp / "herdr.log"
            stub = _install_logging_herdr(
                tmp,
                log_path,
                server_running=True,
                integration_status_output="claude: outdated (v0.8.0)\ncodex: current (v0.9.5)\n",
            )
            status_res = subprocess.run([str(stub), "status", "server"], capture_output=True, text=True, check=False)
            self.assertEqual(status_res.returncode, 0)
            self.assertEqual(status_res.stdout, "status: running\nprivate_protocol: 22\n")

            int_res = subprocess.run([str(stub), "integration", "status"], capture_output=True, text=True, check=False)
            self.assertEqual(int_res.returncode, 0)
            self.assertEqual(int_res.stdout, "claude: outdated (v0.8.0)\ncodex: current (v0.9.5)\n")

            stub_down = _install_logging_herdr(tmp, log_path, server_running=False)
            down_res = subprocess.run([str(stub_down), "status", "server"], capture_output=True, text=True, check=False)
            self.assertEqual(down_res.returncode, 1)


if __name__ == "__main__":
    unittest.main()
