"""Adversarial unit tests for herdr-plugin.toml, plugin/herdr_sdd_plugin.py, and plugin/doctor.py."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from plugin import doctor, harness_audit, herdr_sdd_plugin, resource_audit, toml_subset

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = REPO_ROOT / "herdr-plugin.toml"
DOCTOR_SHIM_PATH = REPO_ROOT / "plugin" / "herdr-sdd-doctor"

EXPECTED_24_HARNESSES: tuple[str, ...] = (
    "pi", "claude", "codex", "gemini", "cursor", "devin", "agy", "cline",
    "omp", "mastracode", "opencode", "copilot", "kimi", "kiro", "droid",
    "amp", "grok", "hermes", "kilo", "qodercli", "qwen", "letta", "maki", "muse",
)
EXPECTED_NA_INTEGRATIONS: frozenset[str] = frozenset({"gemini", "cline", "kiro", "amp", "maki", "muse"})
EXPECTED_9_SKILL_ROOTS: dict[str, str] = {
    "claude": ".claude/skills",
    "agy": ".gemini/config/skills",
    "codex": ".codex/skills",
    "copilot": ".copilot/skills",
    "cursor": ".cursor/skills",
    "opencode": ".config/opencode/skills",
    "hermes": ".hermes/skills",
    "kiro": ".kiro/skills",
    "pi": ".pi/agent/skills",
}


class ManifestAndTomlParserTests(unittest.TestCase):
    """Validate herdr-plugin.toml with both load_toml_file and Python 3.10 parse_toml_subset."""

    def test_manifest_matches_both_parsers_and_zero_churn_contract(self) -> None:
        raw_text = MANIFEST_PATH.read_text(encoding="utf-8")
        via_loader = doctor.load_toml_file(MANIFEST_PATH)
        via_subset = doctor.parse_toml_subset(raw_text)
        self.assertEqual(via_loader, via_subset)

        for label, data in (("load_toml_file", via_loader), ("parse_toml_subset", via_subset)):
            with self.subTest(parser=label):
                self.assertEqual(data["id"], "herdr-sdd")
                self.assertEqual(data["name"], "Herdr SDD Stack")
                self.assertEqual(data["version"], "2.0.0")
                self.assertEqual(data["min_herdr_version"], "0.9.5")
                self.assertEqual(data["platforms"], ["linux", "macos"])
                self.assertTrue(isinstance(data.get("description"), str) and data["description"].strip())
                self.assertNotIn("events", data)
                self.assertNotIn("startup", data)

                actions = {a["id"]: a for a in data["actions"]}
                self.assertEqual(
                    set(actions),
                    {"sdd:dashboard", "sdd:verify-branch", "sdd:jump-blocked", "sdd:doctor", "sdd:open-artifact"},
                )
                valid_contexts = {"global", "workspace", "tab", "pane", "selection"}
                for aid, act in actions.items():
                    self.assertTrue(act["title"], aid)
                    self.assertTrue(act["description"], aid)
                    self.assertTrue(act["contexts"] and set(act["contexts"]).issubset(valid_contexts), aid)
                    self.assertIsInstance(act["command"], list)
                    self.assertEqual(act["command"][0], "python3")

                panes = {p["id"]: p for p in data["panes"]}
                self.assertEqual(set(panes), {"sdd-dashboard", "sdd-doctor"})
                self.assertEqual(panes["sdd-dashboard"]["placement"], "popup")
                self.assertEqual(panes["sdd-dashboard"]["width"], "88%")
                self.assertEqual(panes["sdd-dashboard"]["height"], "78%")
                self.assertEqual(panes["sdd-doctor"]["placement"], "split")

                handlers = {h["id"]: h for h in data["link_handlers"]}
                self.assertEqual(set(handlers), {"sdd-report", "sdd-change-pack"})
                self.assertEqual(handlers["sdd-report"]["pattern"], r"\.orchestrator/report-[A-Za-z0-9_.-]+\.md")
                self.assertEqual(handlers["sdd-report"]["action"], "sdd:open-artifact")
                self.assertTrue(handlers["sdd-report"]["title"])
                self.assertEqual(handlers["sdd-change-pack"]["pattern"], r"context/changes/[A-Za-z0-9_./-]+")
                self.assertEqual(handlers["sdd-change-pack"]["action"], "sdd:open-artifact")
                self.assertTrue(handlers["sdd-change-pack"]["title"])

                self.assertIsNotNone(re.fullmatch(handlers["sdd-report"]["pattern"], ".orchestrator/report-u04-dev-infra.md"))
                self.assertIsNone(re.fullmatch(handlers["sdd-report"]["pattern"], ".orchestrator/../.env"))
                self.assertIsNotNone(re.fullmatch(handlers["sdd-change-pack"]["pattern"], "context/changes/2026-12-20-slice-2/spec.md"))

    def test_parse_toml_subset_edge_cases_and_malformed_inputs(self) -> None:
        sample = (
            "\ufeff# leading BOM + comment\r\n"
            'title = "Hello # not a comment \\"quoted\\"" # trailing\r\n'
            "regex = '[a-z]+#literal\\d+'\r\n"
            "enabled = true\r\n"
            "retries = -3\r\n"
            "items = [\r\n"
            '  "alpha, beta", # comma inside quotes\r\n'
            "  'gamma[0]',\r\n"
            "]\r\n"
            "[meta]\r\n"
            "flag = false\r\n"
            "[[entries]]\r\n"
            'id = "e1"\r\n'
            "[[entries]]\r\n"
            'id = "e2"\r\n'
        )
        parsed = toml_subset.parse_toml_subset(sample)
        self.assertEqual(parsed["title"], 'Hello # not a comment "quoted"')
        self.assertEqual(parsed["regex"], r"[a-z]+#literal\d+")
        self.assertIs(parsed["enabled"], True)
        self.assertEqual(parsed["retries"], -3)
        self.assertEqual(parsed["items"], ["alpha, beta", "gamma[0]"])
        self.assertEqual(parsed["meta"], {"flag": False})
        self.assertEqual(parsed["entries"], [{"id": "e1"}, {"id": "e2"}])

        malformed_cases = (
            ("unclosed_double", 'x = "abc\n'),
            ("unclosed_literal", "x = 'abc\n"),
            ("inner_single_quote", "x = 'a' 'b'\n"),
            ("unclosed_array", 'x = ["a", "b"\n'),
            ("missing_equals", "just_a_token\n"),
            ("bad_table_header", "[bad header]\n"),
            ("bad_array_header", "[[bad.header]]\n"),
            ("bad_key", 'bad key = "v"\n'),
            ("unsupported_value", "x = 3.14.15\n"),
            ("table_list_conflict", 'a = "scalar"\n[[a]]\nk = "v"\n'),
        )
        for label, payload in malformed_cases:
            with self.subTest(case=label), self.assertRaises(ValueError):
                toml_subset.parse_toml_subset(payload)

    def test_doctor_shim_is_executable_lf_and_symlink_safe(self) -> None:
        self.assertTrue(DOCTOR_SHIM_PATH.is_file())
        self.assertTrue(os.access(DOCTOR_SHIM_PATH, os.X_OK))
        self.assertNotIn(b"\r", DOCTOR_SHIM_PATH.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "herdr-sdd-doctor"
            link.symlink_to(DOCTOR_SHIM_PATH)
            proc = subprocess.run([str(link), "--help"], capture_output=True, text=True, timeout=5, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("--fix-integrations", proc.stdout)


class PluginEntrypointTests(unittest.TestCase):
    """Test herdr_sdd_plugin.py subcommands, context resolution, and open-artifact containment."""

    def _make_deps(
        self,
        ws: Path,
        *,
        env_extra: dict[str, str] | None = None,
        run_cmd: Any = None,
    ) -> tuple[herdr_sdd_plugin.PluginDeps, io.StringIO, io.StringIO, list[list[str]]]:
        calls: list[list[str]] = []

        def default_runner(cmd: Sequence[str], _cwd: str | None, _timeout: float) -> tuple[int, str, str]:
            calls.append(list(cmd))
            if run_cmd is not None:
                return run_cmd(list(cmd))
            return (0, "", "")

        out_buf, err_buf = io.StringIO(), io.StringIO()
        env = {"HERDR_PLUGIN_ROOT": str(REPO_ROOT), "HERDR_BIN_PATH": "/mock/herdr", **(env_extra or {})}
        deps = herdr_sdd_plugin.PluginDeps(env=env, cwd=str(ws), run_cmd=default_runner, stdout=out_buf, stderr=err_buf)
        return (deps, out_buf, err_buf, calls)

    def test_context_cwd_resolution_precedence_and_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            deps_focused, _, _, _ = self._make_deps(
                base,
                env_extra={"HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"focused_pane_cwd": str(base / "p"), "workspace_cwd": str(base / "w")})},
            )
            ws, root, hbin, _ = herdr_sdd_plugin.resolve_runtime_paths(deps_focused)
            self.assertEqual(ws, base / "p")
            self.assertEqual(root, REPO_ROOT.resolve())
            self.assertEqual(hbin, "/mock/herdr")

            deps_ws, _, _, _ = self._make_deps(
                base, env_extra={"HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"workspace_cwd": str(base / "w")})},
            )
            self.assertEqual(herdr_sdd_plugin.resolve_runtime_paths(deps_ws)[0], base / "w")

            deps_bad, _, _, _ = self._make_deps(base, env_extra={"HERDR_PLUGIN_CONTEXT_JSON": "{broken-json"})
            self.assertEqual(herdr_sdd_plugin.resolve_runtime_paths(deps_bad)[0], base)

    def test_dashboard_opens_popup_and_falls_back_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            deps, _, _, calls = self._make_deps(ws)
            rc = herdr_sdd_plugin.main(["dashboard"], deps=deps)
            self.assertEqual(rc, 0)
            self.assertEqual(
                calls[0],
                ["/mock/herdr", "plugin", "pane", "open", "--plugin", "herdr-sdd", "--entrypoint", "sdd-dashboard", "--focus", "--cwd", str(ws)],
            )

            deps_no, out_no, _, calls_no = self._make_deps(ws)
            rc_no = herdr_sdd_plugin.main(["dashboard", "--no-herdr"], deps=deps_no)
            self.assertEqual(rc_no, 0)
            self.assertEqual(calls_no, [])
            self.assertIn("No active SDD change pack", out_no.getvalue())

            (ws / ".orchestrator").mkdir()
            (ws / ".orchestrator" / "state.json").write_text(
                json.dumps({"changeSlug": "demo-slice", "tier": "M", "units": [{"id": "u01", "title": "Build", "role": "dev", "status": "running"}]}),
                encoding="utf-8",
            )
            deps_fail, out_fail, _, _ = self._make_deps(ws, run_cmd=lambda _c: (1, "", "server offline"))
            rc_fail = herdr_sdd_plugin.main(["dashboard"], deps=deps_fail)
            self.assertEqual(rc_fail, 0)
            self.assertIn("demo-slice", out_fail.getvalue())
            self.assertIn("u01", out_fail.getvalue())

    def test_verify_branch_resolves_state_and_matches_unit_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".orchestrator").mkdir()
            (ws / ".orchestrator" / "state.json").write_text(
                json.dumps({
                    "baseBranch": "develop",
                    "planPath": "context/changes/demo/plan.json",
                    "units": [{"id": "u04", "worktree": str(ws), "allowImmutableEdits": True}],
                }),
                encoding="utf-8",
            )
            deps, out_buf, _, calls = self._make_deps(ws, run_cmd=lambda _c: (0, '{"ok": true}\n', ""))
            rc = herdr_sdd_plugin.main(["verify-branch"], deps=deps)
            self.assertEqual(rc, 0)
            self.assertIn('"ok": true', out_buf.getvalue())
            cmd = calls[0]
            self.assertEqual(cmd[0], sys.executable)
            self.assertTrue(cmd[1].endswith("orch-guard.py"))
            self.assertIn("verify-branch", cmd)
            self.assertEqual(cmd[cmd.index("--base") + 1], "develop")
            self.assertEqual(cmd[cmd.index("--unit") + 1], "u04")
            self.assertIn("--allow-immutable", cmd)

    def test_jump_blocked_state_tab_fallback_snapshot_and_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".orchestrator").mkdir()
            (ws / ".orchestrator" / "state.json").write_text(
                json.dumps({
                    "units": [
                        {"id": "u01", "status": "running", "paneId": "w1:p1"},
                        {"id": "u02", "status": "failed", "paneId": "w1:p2", "tabId": "w1:t2"},
                    ]
                }),
                encoding="utf-8",
            )
            deps, out_buf, _, calls = self._make_deps(ws)
            self.assertEqual(herdr_sdd_plugin.main(["jump-blocked"], deps=deps), 0)
            self.assertEqual(calls[0], ["/mock/herdr", "agent", "focus", "w1:p2"])
            self.assertIn("w1:p2", out_buf.getvalue())

            # When agent focus fails, falls back to tab focus.
            def fail_agent_ok_tab(cmd: list[str]) -> tuple[int, str, str]:
                if cmd[1:3] == ["agent", "focus"]:
                    return (1, "", "agent not found")
                return (0, "", "")

            deps_tab, _, _, calls_tab = self._make_deps(ws, run_cmd=fail_agent_ok_tab)
            self.assertEqual(herdr_sdd_plugin.main(["jump-blocked", "--json"], deps=deps_tab), 0)
            self.assertEqual(calls_tab, [["/mock/herdr", "agent", "focus", "w1:p2"], ["/mock/herdr", "tab", "focus", "w1:t2"]])

            # When state has no blocked unit, falls back to live `herdr api snapshot` preferring workspace_id.
            (ws / ".orchestrator" / "state.json").write_text(json.dumps({"units": [{"id": "u01", "status": "done"}]}), encoding="utf-8")
            snap_json = json.dumps({
                "result": {
                    "snapshot": {
                        "agents": [
                            {"agent": "codex", "agent_status": "blocked", "pane_id": "w9:p9", "workspace_id": "w9"},
                            {"agent": "agy", "agent_status": "blocked", "pane_id": "w2:p5", "workspace_id": "w2"},
                        ]
                    }
                }
            })

            def snap_runner(cmd: list[str]) -> tuple[int, str, str]:
                return (0, snap_json, "") if cmd[1:3] == ["api", "snapshot"] else (0, "", "")

            deps_snap, out_snap, _, calls_snap = self._make_deps(
                ws, env_extra={"HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"workspace_id": "w2"})}, run_cmd=snap_runner,
            )
            self.assertEqual(herdr_sdd_plugin.main(["jump-blocked", "--json"], deps=deps_snap), 0)
            self.assertEqual(calls_snap[1], ["/mock/herdr", "agent", "focus", "w2:p5"])
            self.assertEqual(json.loads(out_snap.getvalue())["paneId"], "w2:p5")

            # No blocked units anywhere returns exit 1.
            deps_none, _, err_none, _ = self._make_deps(ws, run_cmd=lambda _c: (0, '{"result":{"snapshot":{"agents":[]}}}', ""))
            self.assertEqual(herdr_sdd_plugin.main(["jump-blocked"], deps=deps_none), 1)
            self.assertIn("No blocked", err_none.getvalue())

    def test_safe_id_hardens_jump_blocked_fallback_and_verify_branch_flag_injection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".orchestrator").mkdir()

            # 1. Invalid paneId starting with '-' falls back independently to valid tabId in state.json.
            (ws / ".orchestrator" / "state.json").write_text(
                json.dumps({"units": [{"id": "u02", "status": "blocked", "paneId": "--evil-flag", "tabId": "w1:t2"}]}),
                encoding="utf-8",
            )
            deps_fb, out_fb, _, calls_fb = self._make_deps(ws)
            self.assertEqual(herdr_sdd_plugin.main(["jump-blocked", "--json"], deps=deps_fb), 0)
            self.assertEqual(calls_fb, [["/mock/herdr", "tab", "focus", "w1:t2"]])
            payload_fb = json.loads(out_fb.getvalue())
            self.assertIsNone(payload_fb["paneId"])
            self.assertEqual(payload_fb["tabId"], "w1:t2")

            # 2. Invalid pane_id in snapshot also falls back independently to valid tab_id; control/.. rejected.
            (ws / ".orchestrator" / "state.json").write_text(
                json.dumps({"units": [{"id": "u01", "status": "blocked", "paneId": "bad\nid", "tabId": "a..b"}]}),
                encoding="utf-8",
            )
            snap_json = json.dumps({
                "result": {
                    "snapshot": {
                        "agents": [
                            {"agent": "agy", "agent_status": "blocked", "pane_id": "-p1", "tab_id": "w3:t9", "workspace_id": "w3"},
                        ]
                    }
                }
            })
            deps_snap, out_snap, _, calls_snap = self._make_deps(
                ws, run_cmd=lambda c: (0, snap_json, "") if c[1:3] == ["api", "snapshot"] else (0, "", ""),
            )
            self.assertEqual(herdr_sdd_plugin.main(["jump-blocked", "--json"], deps=deps_snap), 0)
            self.assertEqual(calls_snap[1], ["/mock/herdr", "tab", "focus", "w3:t9"])
            self.assertIsNone(json.loads(out_snap.getvalue())["paneId"])

            # 3. verify-branch rejects flag injection in baseBranch and unit_id without invoking orch-guard.
            for bad_state, argv in (
                ({"baseBranch": "--allow-immutable"}, ["verify-branch"]),
                ({"baseBranch": "main..HEAD"}, ["verify-branch"]),
                ({"baseBranch": "main", "units": [{"id": "--bad-unit", "worktree": str(ws)}]}, ["verify-branch"]),
                ({"baseBranch": "main"}, ["verify-branch", "--base", "main\n--evil"]),
                ({"baseBranch": "main"}, ["verify-branch", "--unit=-u01"]),
            ):
                with self.subTest(bad_state=bad_state, argv=argv):
                    (ws / ".orchestrator" / "state.json").write_text(json.dumps(bad_state), encoding="utf-8")
                    deps_v, _, err_v, calls_v = self._make_deps(ws)
                    self.assertEqual(herdr_sdd_plugin.main(argv, deps=deps_v), 2)
                    self.assertEqual(calls_v, [])
                    self.assertIn("ERROR:", err_v.getvalue())

    def test_doctor_and_pane_doctor_subcommands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            deps, out_buf, _, calls = self._make_deps(ws, run_cmd=lambda _c: (0, '{"ok": true}\n', ""))
            self.assertEqual(herdr_sdd_plugin.main(["doctor", "--json", "--fix-integrations"], deps=deps), 0)
            self.assertEqual(calls[0][2:], ["--json", "--fix-integrations"])
            self.assertIn('"ok": true', out_buf.getvalue())

            deps_p, _, _, calls_p = self._make_deps(ws)
            self.assertEqual(herdr_sdd_plugin.main(["pane-doctor"], deps=deps_p), 0)
            self.assertEqual(
                calls_p[0],
                ["/mock/herdr", "plugin", "pane", "open", "--plugin", "herdr-sdd", "--entrypoint", "sdd-doctor", "--focus", "--cwd", str(ws)],
            )

            deps_fb, _, _, calls_fb = self._make_deps(ws, run_cmd=lambda _c: (0, "fallback\n", ""))
            self.assertEqual(herdr_sdd_plugin.main(["pane-doctor", "--no-herdr", "--json"], deps=deps_fb), 0)
            self.assertTrue(calls_fb[0][1].endswith("doctor.py"))
            self.assertIn("--json", calls_fb[0])

    def test_open_artifact_allows_valid_truncates_400_and_blocks_adversarial_paths(self) -> None:
        with tempfile.TemporaryDirectory() as outer_tmp:
            outer = Path(outer_tmp)
            ws = outer / "ws"
            ws.mkdir()
            outside = outer / "outside.txt"
            outside.write_text("TOP SECRET OUTSIDE\n", encoding="utf-8")

            report = ws / ".orchestrator" / "report-u04-dev-infra.md"
            report.parent.mkdir(parents=True)
            report.write_text("\n".join(f"line-{i}" for i in range(1, 451)) + "\n", encoding="utf-8")
            (ws / ".env.example").write_text("API_URL=http://localhost\n", encoding="utf-8")

            # Valid file via clicked_url in context JSON -> bounded at 400 lines.
            deps_ok, out_ok, _, _ = self._make_deps(
                ws, env_extra={"HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"clicked_url": ".orchestrator/report-u04-dev-infra.md"})},
            )
            self.assertEqual(herdr_sdd_plugin.main(["open-artifact"], deps=deps_ok), 0)
            rendered = out_ok.getvalue()
            self.assertIn("line-1", rendered)
            self.assertIn("line-400", rendered)
            self.assertNotIn("line-401", rendered)
            self.assertIn("truncated at 400 lines", rendered)

            # .env.example is explicitly allowed.
            deps_ex, out_ex, _, _ = self._make_deps(ws)
            self.assertEqual(herdr_sdd_plugin.main(["open-artifact", ".env.example"], deps=deps_ex), 0)
            self.assertIn("API_URL=http://localhost", out_ex.getvalue())

            # Create adversarial targets inside workspace.
            escape_link = ws / "escape.md"
            escape_link.symlink_to(outside)
            secret_files = (
                ".env", ".env.local", ".env.production", ".ssh/id_rsa", ".aws/credentials",
                ".gnupg/secring.gpg", ".kube/config", ".config/gh/hosts.yml", ".config/gcloud/creds.db",
                ".docker/config.json", "certs/priv.pem", "certs/tls.key", "certs/cert.p12",
                ".netrc", ".npmrc", ".pypirc", "credentials.json", "secrets.yaml",
                "-dash-file.md", "+plus-file.md",
            )
            for rel in secret_files:
                fp = ws / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text("SENSITIVE\n", encoding="utf-8")
            (ws / "link-to-env.md").symlink_to(ws / ".env")
            (ws / "link-to-dash.md").symlink_to(ws / "-dash-file.md")

            blocked_targets = (
                "",
                "   ",
                "foo\x00bar",
                "https://example.com/a.md",
                "file:///etc/passwd",
                "../outside.txt",
                str(outside),
                "escape.md",
                "link-to-env.md",
                "link-to-dash.md",
                ".orchestrator",
                "missing.md",
                *secret_files,
            )
            for bad in blocked_targets:
                with self.subTest(blocked_target=bad):
                    deps_b, out_b, err_b, _ = self._make_deps(ws)
                    self.assertEqual(herdr_sdd_plugin.main(["open-artifact", "--", bad], deps=deps_b), 1)
                    self.assertEqual(out_b.getvalue(), "")
                    self.assertIn("ERROR:", err_b.getvalue())
                    # Also verify rejection when delivered via HERDR_PLUGIN_CONTEXT_JSON.clicked_url.
                    deps_c, out_c, err_c, _ = self._make_deps(
                        ws, env_extra={"HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"clicked_url": bad})},
                    )
                    self.assertEqual(herdr_sdd_plugin.main(["open-artifact"], deps=deps_c), 1)
                    self.assertEqual(out_c.getvalue(), "")
                    self.assertIn("ERROR:", err_c.getvalue())

    def test_all_cli_help_subcommands_exit_zero(self) -> None:
        for script, subcmds in (
            (REPO_ROOT / "plugin" / "doctor.py", ((),)),
            (
                REPO_ROOT / "plugin" / "herdr_sdd_plugin.py",
                ((), ("dashboard",), ("pane-dashboard",), ("verify-branch",), ("jump-blocked",), ("doctor",), ("pane-doctor",), ("open-artifact",)),
            ),
        ):
            for sub in subcmds:
                with self.subTest(script=script.name, sub=sub):
                    proc = subprocess.run([sys.executable, str(script), *sub, "--help"], capture_output=True, text=True, timeout=5, check=False)
                    self.assertEqual(proc.returncode, 0, proc.stderr)


class DoctorDiagnosticsTests(unittest.TestCase):
    """Test 24 harnesses, 4-tier safety, outdated upgrades, cursor IDE rejection, sandbox, and WSL hazards."""

    def _build_env_and_runner(
        self,
        tmp: Path,
        *,
        platform_name: str = "linux",
        native_bins: set[str] | None = None,
        win_bins: set[str] | None = None,
        bwrap_ok: bool = True,
        macos_seatbelt: bool = True,
        herdr_ver: str = "herdr 0.9.5",
        herdr_proto: int = 22,
        plugin_warnings: list[str] | None = None,
        plugin_linked: bool = True,
        integration_lines: str = "",
        cursor_is_ide: bool = False,
        repo_root: Path | None = None,
        machine_list_json: str = "[]",
        machine_status_json: str = "[]",
        machine_rc: int = 0,
    ) -> tuple[doctor.DoctorDeps, list[list[str]]]:
        bin_dir = tmp / "native_bin"
        bin_dir.mkdir(exist_ok=True)
        home = tmp / "home"
        home.mkdir(exist_ok=True)
        for name in (native_bins if native_bins is not None else {"python3", "node", "git", "herdr", "herdr-hud", "bwrap"}):
            exe = bin_dir / name
            exe.write_text("#!/bin/sh\n", encoding="utf-8")
            exe.chmod(0o755)

        path_parts = [str(bin_dir)]
        if win_bins:
            win_dir = tmp / "mnt" / "c" / "bin"
            win_dir.mkdir(parents=True, exist_ok=True)
            for wname in win_bins:
                (win_dir / wname).write_text("win", encoding="utf-8")
            path_parts.append(str(win_dir))

        env = {
            "PATH": os.pathsep.join(path_parts),
            "HERDR_SDD_WIN_MOUNT_PREFIX": str(tmp / "mnt"),
        }
        calls: list[list[str]] = []
        upgraded: set[str] = set()

        def fake_run(cmd: Sequence[str], _timeout: float) -> tuple[int, str, str]:
            c = list(cmd)
            calls.append(c)
            exe = Path(c[0]).name
            if exe == "python3":
                return (0, "Python 3.12.3\n", "")
            if exe == "node":
                return (0, "v22.4.0\n", "")
            if exe == "git":
                return (0, "git version 2.45.0\n", "")
            if exe == "jj":
                return (0, "jj 0.28.0\n", "")
            if exe == "bwrap":
                return (0, "", "") if bwrap_ok else (1, "", "bwrap: setting up uid map: Permission denied")
            if exe == "cursor" and c[1:] == ["--help"]:
                return (0, "Cursor IDE\n  --merge\n  --list-extensions\n", "") if cursor_is_ide else (0, "Cursor CLI\n  --model <m>\n", "")
            if exe == "herdr":
                if c[1:] == ["--version"]:
                    return (0, f"{herdr_ver}\n", "")
                if c[1:] == ["status", "--json"]:
                    return (0, json.dumps({"client": {"protocol": herdr_proto}, "server": {"running": True, "protocol": herdr_proto}}), "")
                if c[1:] == ["plugin", "list", "--json"]:
                    plugins = [{"plugin_id": "herdr-sdd", "enabled": True, "version": "2.0.0", "warnings": plugin_warnings or []}] if plugin_linked else []
                    return (0, json.dumps({"result": {"plugins": plugins}}), "")
                if c[1:] == ["integration", "status"]:
                    out_lines: list[str] = []
                    for ln in integration_lines.splitlines():
                        tok = ln.split(":", 1)[0].split()[0] if ":" in ln else ""
                        if tok in upgraded:
                            out_lines.append(f"{tok}: current (v4) (/mock/{tok})")
                        else:
                            out_lines.append(ln)
                    return (0, "\n".join(out_lines) + "\n", "")
                if len(c) == 4 and c[1:3] == ["integration", "install"]:
                    upgraded.add(c[3])
                    return (0, f"installed {c[3]}\n", "")
                if c[1:] == ["machine", "list", "--json"]:
                    return (machine_rc, machine_list_json, "" if machine_rc == 0 else "machine list failed")
                if c[1:] == ["machine", "status", "--json"]:
                    return (machine_rc, machine_status_json, "" if machine_rc == 0 else "machine status failed")
            return (0, "", "")

        def fake_is_exec(p: Path) -> bool:
            if str(p) == "/usr/bin/sandbox-exec":
                return macos_seatbelt
            return p.is_file() and os.access(p, os.X_OK)

        deps = doctor.DoctorDeps(
            run_cmd=fake_run, env=env, home=home, repo_root=repo_root or REPO_ROOT,
            platform_name=platform_name, is_executable=fake_is_exec,
        )
        return (deps, calls)

    def test_24_harnesses_18_integrations_9_skill_roots_and_4_tier_safety(self) -> None:
        int_status = (
            "pi: not installed (/h/.pi/ext.ts)\n"
            "omp: not installed (/h/.omp/ext.ts)\n"
            "claude: current (v11) (/h/.claude/hook.sh)\n"
            "codex: not installed (/h/.codex/hook.sh)\n"
            "copilot: current (v4) (/h/.copilot/hook.sh)\n"
            "devin: not installed (/h/.config/devin/hook.sh)\n"
            "droid: not installed (/h/.factory/hook.sh)\n"
            "kimi: not installed (/h/.kimi/hook.sh)\n"
            "opencode: current (v4) (/h/.config/opencode/p.js)\n"
            "kilo: not installed (/h/.config/kilo/p.js)\n"
            "hermes: not installed (/h/.hermes/p.py)\n"
            "qodercli: not installed (/h/.qoder/hook.sh)\n"
            "qwen: not installed (/h/.qwen/hook.sh)\n"
            "cursor: not installed (/h/.cursor/hook.sh)\n"
            "mastracode: not installed (/h/.mastracode/hook.sh)\n"
            "antigravity-cli: current (v4) (/h/.gemini/config/hooks/hook.sh)\n"
            "grok: not installed (/h/.grok/hook.sh)\n"
            "letta (experimental): not installed (/h/.letta/hook.sh)"
        )
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            deps, _ = self._build_env_and_runner(
                tmp,
                native_bins={"python3", "node", "git", "herdr", "herdr-hud", "bwrap", "agy", "claude", "codex", "copilot", "cursor-agent"},
                bwrap_ok=True,
                integration_lines=int_status,
            )
            # Populate agy skill root with all 4 skills and egm plugin.
            for sk in ("herdr-hud", "herdr-orchestrate", "repo-context", "interactive-architecture-guide"):
                (deps.home / ".gemini" / "config" / "skills" / sk).mkdir(parents=True)
            (deps.home / ".gemini" / "config" / "plugins" / "egm").mkdir(parents=True)

            rep = doctor.run_doctor(deps)
            self.assertEqual(set(rep.keys()), {"ok", "platform", "prereqs", "resources", "machines", "sandbox", "plugin", "harnesses", "integrations", "warnings"})
            self.assertTrue(rep["ok"])
            self.assertEqual(tuple(rep["harnesses"].keys()), EXPECTED_24_HARNESSES)
            self.assertEqual(len(rep["harnesses"]), 24)
            self.assertEqual(rep["integrations"]["totalTargets"], 18)
            self.assertEqual(len(rep["integrations"]["targets"]), 18)
            self.assertEqual(rep["integrations"]["targets"]["letta"]["status"], "not installed")
            self.assertEqual(rep["harnesses"]["agy"]["integrationTarget"], "antigravity-cli")
            self.assertEqual(rep["harnesses"]["agy"]["integrationStatus"], "current")
            self.assertTrue(rep["harnesses"]["agy"]["skillsLinked"])
            self.assertFalse(rep["harnesses"]["claude"]["skillsLinked"])
            self.assertTrue(rep["harnesses"]["cursor"]["installed"])
            self.assertEqual(rep["harnesses"]["cursor"]["binary"], "cursor-agent")

            # Verify exact 9 skill roots and 6 n/a integrations.
            skill_mapped = {k: h["skillRoot"] for k, h in rep["harnesses"].items() if h["skillRoot"] is not None}
            self.assertEqual(set(skill_mapped.keys()), set(EXPECTED_9_SKILL_ROOTS.keys()))
            for k, rel in EXPECTED_9_SKILL_ROOTS.items():
                self.assertEqual(skill_mapped[k], str(deps.home / rel))
            na_kinds = {k for k, h in rep["harnesses"].items() if h["integrationStatus"] == "n/a"}
            self.assertEqual(na_kinds, EXPECTED_NA_INTEGRATIONS)

            # Verify frozen 4-tier safety with sandbox ON.
            self.assertEqual(rep["harnesses"]["agy"]["safetyTier"], "hook+sandbox")
            self.assertEqual(rep["harnesses"]["claude"]["safetyTier"], "hook+sandbox")
            self.assertEqual(rep["harnesses"]["copilot"]["safetyTier"], "hook-only")
            self.assertEqual(rep["harnesses"]["codex"]["safetyTier"], "sandbox-only")
            for other in set(EXPECTED_24_HARNESSES) - {"agy", "claude", "copilot", "codex"}:
                self.assertEqual(rep["harnesses"][other]["safetyTier"], "post-hoc-only", other)

            # Verify degradation when live bwrap userns probe fails (AppArmor).
            deps_no_sb, _ = self._build_env_and_runner(tmp, bwrap_ok=False, integration_lines=int_status)
            rep_no_sb = doctor.run_doctor(deps_no_sb)
            self.assertFalse(rep_no_sb["sandbox"]["available"])
            self.assertEqual(rep_no_sb["harnesses"]["agy"]["safetyTier"], "hook-only")
            self.assertEqual(rep_no_sb["harnesses"]["claude"]["safetyTier"], "hook-only")
            self.assertEqual(rep_no_sb["harnesses"]["copilot"]["safetyTier"], "hook-only")
            self.assertEqual(rep_no_sb["harnesses"]["codex"]["safetyTier"], "post-hoc-only")
            self.assertTrue(any("userns probe failed" in w for w in rep_no_sb["warnings"]))

    def test_fix_integrations_upgrades_outdated_only_for_installed_binaries(self) -> None:
        int_status = (
            "antigravity-cli: outdated (v2 < v4) (/h/.gemini/hook.sh)\n"
            "claude: outdated (v2 < v11) (/h/.claude/hook.sh)\n"
            "codex: outdated (v2 < v4) (/h/.codex/hook.sh)\n"
            "copilot: not installed (/h/.copilot/hook.sh)\n"
            "opencode: current (v4) (/h/.config/opencode/p.js)"
        )
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            # Only agy, claude, copilot, opencode are natively installed; codex is NOT installed.
            deps, calls = self._build_env_and_runner(
                tmp,
                native_bins={"python3", "node", "git", "herdr", "herdr-hud", "bwrap", "agy", "claude", "copilot", "opencode"},
                integration_lines=int_status,
            )
            rep = doctor.run_doctor(deps, fix_integrations=True, install_missing=False)
            install_cmds = [c for c in calls if len(c) == 4 and c[1:3] == ["integration", "install"]]
            installed_targets = {c[3] for c in install_cmds}
            self.assertEqual(installed_targets, {"antigravity-cli", "claude"})
            self.assertEqual(rep["harnesses"]["agy"]["integrationStatus"], "current")
            self.assertEqual(rep["harnesses"]["claude"]["integrationStatus"], "current")
            self.assertEqual(rep["harnesses"]["copilot"]["integrationStatus"], "not installed")
            self.assertEqual(rep["harnesses"]["codex"]["integrationStatus"], "outdated")

            # With --install-missing, copilot is also installed while uninstalled codex stays untouched.
            deps2, calls2 = self._build_env_and_runner(
                tmp,
                native_bins={"python3", "node", "git", "herdr", "herdr-hud", "bwrap", "agy", "claude", "copilot", "opencode"},
                integration_lines=int_status,
            )
            rep2 = doctor.run_doctor(deps2, fix_integrations=True, install_missing=True)
            targets2 = {c[3] for c in calls2 if len(c) == 4 and c[1:3] == ["integration", "install"]}
            self.assertEqual(targets2, {"antigravity-cli", "claude", "copilot"})
            self.assertEqual(rep2["harnesses"]["copilot"]["integrationStatus"], "current")

    def test_cursor_ide_rejection_wsl_mnt_hazard_macos_seatbelt_and_plugin_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            # 1. Cursor IDE (--merge) rejected.
            case1 = tmp / "case_ide"
            case1.mkdir()
            deps_ide, _ = self._build_env_and_runner(
                case1, native_bins={"python3", "node", "git", "herdr", "bwrap", "cursor"}, cursor_is_ide=True,
            )
            rep_ide = doctor.run_doctor(deps_ide)
            self.assertFalse(rep_ide["harnesses"]["cursor"]["installed"])
            self.assertTrue(rep_ide["harnesses"]["cursor"]["ideRejected"])
            self.assertTrue(any("rejected IDE binary" in w for w in rep_ide["warnings"]))

            # 2. WSL /mnt/c hazard ignores Windows binaries & flags repo on /mnt/c.
            case2 = tmp / "case_wsl"
            case2.mkdir()
            wsl_repo = case2 / "mnt" / "c" / "repo"
            wsl_repo.mkdir(parents=True)
            (wsl_repo / "herdr-plugin.toml").write_text(MANIFEST_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            deps_wsl, _ = self._build_env_and_runner(
                case2,
                platform_name="wsl",
                native_bins={"python3", "node", "git", "bwrap"},
                win_bins={"herdr.exe", "cursor", "claude.exe"},
                repo_root=wsl_repo,
            )
            rep_wsl = doctor.run_doctor(deps_wsl)
            self.assertFalse(rep_wsl["prereqs"]["herdr"]["ok"])
            self.assertIsNotNone(rep_wsl["prereqs"]["herdr"]["wslWindowsPath"])
            self.assertFalse(rep_wsl["harnesses"]["claude"]["installed"])
            self.assertIsNotNone(rep_wsl["harnesses"]["claude"]["wslWindowsPath"])
            self.assertTrue(any("WSL hazard: repository" in w for w in rep_wsl["warnings"]))
            self.assertTrue(any("only Windows herdr" in w for w in rep_wsl["warnings"]))

            # 3. macOS Seatbelt sandbox probe + plugin warnings fail ok.
            case3 = tmp / "case_mac"
            case3.mkdir()
            deps_mac, _ = self._build_env_and_runner(
                case3, platform_name="macos", macos_seatbelt=True, plugin_warnings=["unknown event foo"],
            )
            rep_mac = doctor.run_doctor(deps_mac)
            self.assertEqual(rep_mac["sandbox"]["backend"], "seatbelt")
            self.assertTrue(rep_mac["sandbox"]["available"])
            self.assertFalse(rep_mac["plugin"]["ok"])
            self.assertFalse(rep_mac["ok"])
            self.assertTrue(any("unknown event foo" in w for w in rep_mac["warnings"]))

            # 4. Outdated herdr protocol (< 22) fails prereq ok.
            case4 = tmp / "case_old"
            case4.mkdir()
            deps_old, _ = self._build_env_and_runner(case4, herdr_proto=21)
            rep_old = doctor.run_doctor(deps_old)
            self.assertFalse(rep_old["prereqs"]["herdr"]["ok"])
            self.assertFalse(rep_old["ok"])

    def test_doctor_optional_jj_and_otlp_prereqs_json_and_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            # 1. jj absent, otlp loopback available -> report ok stays True.
            deps_no_jj, _ = self._build_env_and_runner(tmp / "no_jj" if (tmp / "no_jj").mkdir() or True else tmp)
            rep_no_jj = doctor.run_doctor(deps_no_jj)
            self.assertTrue(rep_no_jj["ok"])
            self.assertEqual(
                rep_no_jj["prereqs"]["jj"],
                {"ok": True, "optional": True, "available": False, "path": None, "version": None, "colocatedRepo": False},
            )
            self.assertEqual(rep_no_jj["prereqs"]["otlp"]["bindHost"], "127.0.0.1")
            self.assertTrue(rep_no_jj["prereqs"]["otlp"]["available"])
            self.assertTrue(rep_no_jj["prereqs"]["otlp"]["ok"])
            txt_no_jj = doctor.format_doctor_text(rep_no_jj)
            self.assertIn("✓ jj: optional (not installed)", txt_no_jj)
            self.assertIn("✓ otlp: 127.0.0.1", txt_no_jj)

            # 2. jj present in colocated .jj + .git repo -> version + colocatedRepo True.
            coloc_dir = tmp / "coloc"
            coloc_dir.mkdir()
            coloc_repo = coloc_dir / "repo"
            (coloc_repo / ".jj").mkdir(parents=True)
            (coloc_repo / ".git").mkdir()
            (coloc_repo / "herdr-plugin.toml").write_text(MANIFEST_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            deps_jj, _ = self._build_env_and_runner(
                coloc_dir,
                native_bins={"python3", "node", "git", "herdr", "herdr-hud", "bwrap", "jj"},
                repo_root=coloc_repo,
            )
            rep_jj = doctor.run_doctor(deps_jj)
            self.assertTrue(rep_jj["ok"])
            self.assertTrue(rep_jj["prereqs"]["jj"]["ok"])
            self.assertTrue(rep_jj["prereqs"]["jj"]["optional"])
            self.assertTrue(rep_jj["prereqs"]["jj"]["available"])
            self.assertEqual(rep_jj["prereqs"]["jj"]["version"], "0.28.0")
            self.assertTrue(rep_jj["prereqs"]["jj"]["colocatedRepo"])
            txt_jj = doctor.format_doctor_text(rep_jj)
            self.assertIn("✓ jj: optional (0.28.0, colocated)", txt_jj)

            # 3. OTLP bind failure reports ok=False + warning + formatted bind-failed line.
            otlp_warnings: list[str] = []
            opt = harness_audit.audit_optional_prereqs(
                env=deps_no_jj.env,
                platform_name="linux",
                is_executable=deps_no_jj.is_executable,
                run_cmd=deps_no_jj.run_cmd,
                repo_root=REPO_ROOT,
                warnings=otlp_warnings,
                probe_bind=lambda _host: False,
            )
            self.assertEqual(opt["otlp"], {"ok": False, "available": False, "bindHost": "127.0.0.1"})
            self.assertTrue(any("127.0.0.1:0" in w for w in otlp_warnings))
            self.assertEqual(harness_audit.format_prereq_line("otlp", opt["otlp"]), "  ✗ otlp: 127.0.0.1 (bind failed)")

    def test_doctor_mcp_prereq_and_remote_machines_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            # 1. Missing mcp_server/ and empty machines [] -> optional ok=True, available=False, report ok=True.
            case1 = tmp / "no_mcp"
            repo1 = case1 / "repo"
            repo1.mkdir(parents=True)
            (repo1 / "herdr-plugin.toml").write_text(MANIFEST_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            deps1, _ = self._build_env_and_runner(case1, repo_root=repo1)
            rep1 = doctor.run_doctor(deps1)
            self.assertTrue(rep1["ok"])
            self.assertEqual(
                rep1["prereqs"]["mcp"],
                {
                    "ok": True,
                    "optional": True,
                    "available": False,
                    "entrypoint": "mcp_server/herdr_sdd_mcp.py",
                    "launcherPresent": False,
                    "bindHost": "127.0.0.1",
                },
            )
            self.assertEqual(rep1["machines"], {"savedCount": 0, "reachableCount": 0, "items": []})
            txt1 = doctor.format_doctor_text(rep1)
            self.assertIn("✓ mcp: optional (not available)", txt1)
            self.assertIn("Machines: 0/0 reachable", txt1)

            # 2. Present mcp_server/ + mixed reachable/disabled/offline machines -> accurate counts & formatting.
            case2 = tmp / "with_mcp"
            repo2 = case2 / "repo"
            (repo2 / "mcp_server").mkdir(parents=True)
            (repo2 / "mcp_server" / "herdr_sdd_mcp.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            (repo2 / "mcp_server" / "herdr-sdd-mcp").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            (repo2 / "herdr-plugin.toml").write_text(MANIFEST_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            list_json = json.dumps([
                {"label": "build-linux-1", "enabled": True},
                {"name": "disabled-box", "enabled": False},
                {"id": "offline-box", "enabled": True},
                {"label": "gpu-2", "enabled": True},
            ])
            status_json = json.dumps({
                "result": {
                    "machines": [
                        {"label": "build-linux-1", "reachable": True},
                        {"name": "disabled-box", "reachable": True},
                        {"id": "offline-box", "status": "offline"},
                        {"label": "gpu-2", "status": "online"},
                    ]
                }
            })
            deps2, _ = self._build_env_and_runner(
                case2, repo_root=repo2, machine_list_json=list_json, machine_status_json=status_json,
            )
            rep2 = doctor.run_doctor(deps2)
            self.assertTrue(rep2["ok"])
            self.assertTrue(rep2["prereqs"]["mcp"]["ok"])
            self.assertTrue(rep2["prereqs"]["mcp"]["optional"])
            self.assertTrue(rep2["prereqs"]["mcp"]["available"])
            self.assertTrue(rep2["prereqs"]["mcp"]["launcherPresent"])
            self.assertEqual(rep2["machines"]["savedCount"], 4)
            self.assertEqual(rep2["machines"]["reachableCount"], 2)
            by_lbl = {item["label"]: item for item in rep2["machines"]["items"]}
            self.assertTrue(by_lbl["build-linux-1"]["reachable"])
            self.assertFalse(by_lbl["disabled-box"]["enabled"])
            self.assertFalse(by_lbl["offline-box"]["reachable"])
            self.assertTrue(by_lbl["gpu-2"]["reachable"])
            txt2 = doctor.format_doctor_text(rep2)
            self.assertIn("✓ mcp: optional (127.0.0.1)", txt2)
            self.assertIn("Machines: 2/4 reachable", txt2)

            # 3. Bind failure marks mcp available=False while preserving ok=True, optional=True.
            mcp_fail, mach_off = harness_audit.audit_mcp_and_machines(
                repo2, herdr_available=False, run_cmd=deps2.run_cmd, bind_probe=lambda _h: False,
            )
            self.assertEqual(mcp_fail["ok"], True)
            self.assertEqual(mcp_fail["optional"], True)
            self.assertEqual(mcp_fail["available"], False)
            self.assertEqual(mach_off, {"savedCount": 0, "reachableCount": 0, "items": []})

            # 4. Malformed JSON and non-zero exit fall back gracefully to empty machines summary.
            for label, rc, payload in (("malformed_json", 0, "{not-json"), ("nonzero_rc", 1, "[]")):
                with self.subTest(case=label):
                    case_bad = tmp / f"bad_{label}"
                    case_bad.mkdir()
                    deps_bad, _ = self._build_env_and_runner(
                        case_bad, repo_root=repo1, machine_list_json=payload, machine_status_json=payload, machine_rc=rc,
                    )
                    rep_bad = doctor.run_doctor(deps_bad)
                    self.assertTrue(rep_bad["ok"])
                    self.assertEqual(rep_bad["machines"], {"savedCount": 0, "reachableCount": 0, "items": []})

    def test_resource_audit_linux_macos_unavailable_and_doctor_json_resources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            # 1. Linux /proc/meminfo parsing + swapUsedMb + recommendedMaxWorkers clamping (1..4)
            cases = (
                # (avail_kb, total_kb, swap_total_kb, swap_free_kb, exp_avail, exp_total, exp_swap_used, exp_swap_total, exp_rec)
                (512_000, 4_194_304, 2_097_152, 1_048_576, 500, 4096, 1024, 2048, 1),
                (1_228_800, 8_388_608, 4_194_304, 4_194_304, 1200, 8192, 0, 4096, 1),
                (2_621_440, 8_388_608, 4_194_304, 3_145_728, 2560, 8192, 1024, 4096, 2),
                (3_891_200, 16_777_216, 4_194_304, 2_097_152, 3800, 16384, 2048, 4096, 3),
                (16_384_000, 33_554_432, 8_388_608, 8_388_608, 16000, 32768, 0, 8192, 4),
            )
            for idx, (av_kb, tot_kb, st_kb, sf_kb, e_av, e_tot, e_su, e_st, e_rec) in enumerate(cases):
                with self.subTest(linux_case=idx):
                    mf = tmp / f"meminfo_{idx}"
                    mf.write_text(
                        f"MemTotal:       {tot_kb} kB\n"
                        f"MemAvailable:   {av_kb} kB\n"
                        "GarbageLineNoColon\n"
                        "BadVal:         NaN kB\n"
                        f"SwapTotal:      {st_kb} kB\n"
                        f"SwapFree:       {sf_kb} kB\n",
                        encoding="utf-8",
                    )
                    res = resource_audit.probe_system_resources(platform_name="wsl", proc_meminfo=mf)
                    self.assertEqual(
                        res,
                        {
                            "memAvailableMb": e_av,
                            "memTotalMb": e_tot,
                            "swapUsedMb": e_su,
                            "swapTotalMb": e_st,
                            "source": "proc_meminfo",
                            "recommendedMaxWorkers": e_rec,
                        },
                    )

            # 2. Missing MemAvailable or missing file -> fail-soft unavailable
            bad_mf = tmp / "meminfo_missing_avail"
            bad_mf.write_text("MemTotal: 8388608 kB\n", encoding="utf-8")
            for p_bad in (bad_mf, tmp / "nonexistent_meminfo"):
                res_bad = resource_audit.probe_system_resources(platform_name="linux", proc_meminfo=p_bad)
                self.assertEqual(res_bad["source"], "unavailable")
                self.assertIsNone(res_bad["memAvailableMb"])
                self.assertIsNone(res_bad["recommendedMaxWorkers"])

            # 3. macOS vm_stat + sysctl -n hw.memsize
            vm_out = (
                "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                "Pages free:                              81920.\n"
                "Pages inactive:                          81920.\n"
                "Pages purgeable:                         32768.\n"
            )
            mac_cmds: list[list[str]] = []

            def mac_runner(cmd: Sequence[str], _timeout: float) -> tuple[int, str, str]:
                mac_cmds.append(list(cmd))
                if cmd[0] == "vm_stat":
                    return (0, vm_out, "")
                if cmd[0] == "sysctl":
                    return (0, "34359738368\n", "")
                return (1, "", "err")

            res_mac = resource_audit.probe_system_resources(platform_name="macos", run_cmd=mac_runner)
            # (81920 + 81920 + 32768) * 16384 // 1048576 = 3072 MB -> 3072 // 1200 = 2
            self.assertEqual(
                res_mac,
                {
                    "memAvailableMb": 3072,
                    "memTotalMb": 32768,
                    "swapUsedMb": None,
                    "swapTotalMb": None,
                    "source": "vm_stat",
                    "recommendedMaxWorkers": 2,
                },
            )
            self.assertEqual(mac_cmds, [["vm_stat"], ["sysctl", "-n", "hw.memsize"]])

            # macOS vm_stat failure & unsupported OS fail soft to unavailable
            res_mac_fail = resource_audit.probe_system_resources(
                platform_name="macos", run_cmd=lambda _c, _t: (1, "", "failed"),
            )
            self.assertEqual(res_mac_fail["source"], "unavailable")
            self.assertIsNone(res_mac_fail["recommendedMaxWorkers"])
            res_win = resource_audit.probe_system_resources(platform_name="win32")
            self.assertEqual(res_win["source"], "unavailable")
            self.assertIsNone(res_win["memAvailableMb"])

            # 4. doctor.run_doctor includes .resources and preserves ok=True even when unavailable
            case_unavail = tmp / "doc_unavail"
            case_unavail.mkdir()
            deps_u, _ = self._build_env_and_runner(case_unavail, platform_name="macos", macos_seatbelt=True)
            rep_u = doctor.run_doctor(deps_u)
            self.assertTrue(rep_u["ok"])
            self.assertIn("resources", rep_u)
            self.assertEqual(rep_u["resources"]["source"], "unavailable")
            self.assertIsNone(rep_u["resources"]["memAvailableMb"])

            # 5. Live `doctor.py --json` CLI exposes `.resources` with expected schema keys
            proc = subprocess.run(
                [sys.executable, str(REPO_ROOT / "plugin" / "doctor.py"), "--json"],
                capture_output=True, text=True, timeout=15, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            live_payload = json.loads(proc.stdout)
            self.assertIn("resources", live_payload)
            for key in ("memAvailableMb", "memTotalMb", "swapUsedMb", "swapTotalMb", "source", "recommendedMaxWorkers"):
                self.assertIn(key, live_payload["resources"])


if __name__ == "__main__":
    unittest.main()
