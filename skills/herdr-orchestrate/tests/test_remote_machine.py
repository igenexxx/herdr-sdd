"""Adversarial unit and CLI tests for remote_machine.py and orch-guard remote commands."""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
ORCH_GUARD_PATH = SCRIPTS_DIR / "orch-guard.py"


def _load_modules() -> tuple[Any, Any]:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import remote_machine as rm

    spec = importlib.util.spec_from_file_location("orch_guard_remote_test", ORCH_GUARD_PATH)
    assert spec and spec.loader
    og = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(og)
    return rm, og


remote_machine, orch_guard = _load_modules()


def _write_herdr_shim(bin_dir: Path, *, list_json: str, status_json: str, mutation_log: Path) -> Path:
    """Create an executable fake `herdr` CLI shim that logs any unexpected --machine mutations."""
    shim = bin_dir / "herdr"
    body = (
        f"#!{sys.executable}\n"
        "import pathlib, sys\n"
        f"LIST_JSON = {list_json!r}\n"
        f"STATUS_JSON = {status_json!r}\n"
        f"MUT_LOG = pathlib.Path({str(mutation_log)!r})\n"
        "args = sys.argv[1:]\n"
        "if args == ['machine', 'list', '--json']:\n"
        "    print(LIST_JSON)\n"
        "    raise SystemExit(0)\n"
        "if args == ['machine', 'status', '--json']:\n"
        "    print(STATUS_JSON)\n"
        "    raise SystemExit(0)\n"
        "MUT_LOG.write_text(' '.join(args) + '\\n', encoding='utf-8')\n"
        "print('unexpected mutation', file=sys.stderr)\n"
        "raise SystemExit(99)\n"
    )
    shim.write_text(body, encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return shim


class RemoteMachineValidationTest(unittest.TestCase):
    def test_validate_machine_label_accepts_valid_and_rejects_adversarial(self) -> None:
        valid = ("a", "0", "gpu-01", "build.eu_1", "A9._-z", "m" * 64)
        for label in valid:
            with self.subTest(valid=label):
                self.assertEqual(remote_machine.validate_machine_label(label), label)

        invalid: tuple[Any, ...] = (
            "",
            "   ",
            " gpu1",
            "gpu1 ",
            "-bad",
            "--remote",
            ".hidden",
            "..",
            "a..b",
            "m" * 65,
            "gpu 1",
            "gpu\t1",
            "gpu1\n",
            "gpu1\r",
            "gpu1\x00",
            "gpu;id",
            "gpu$(id)",
            "gpu|cat",
            "gpu&bg",
            "gpu`id`",
            "gpu/path",
            "gpu:22",
            None,
            123,
            True,
            ["gpu1"],
        )
        for bad in invalid:
            with self.subTest(invalid=bad), self.assertRaises(remote_machine.RemoteMachineError):
                remote_machine.validate_machine_label(bad)

    def test_validate_remote_cwd_accepts_portable_and_rejects_traversal_local_dotconfig_and_meta(self) -> None:
        valid = (
            "~/",
            "~/projects/herdr-sdd",
            "~/work/org.repo_1/sub-dir",
            "~/projects/.hidden-repo",
            "~/./projects/app",
            "projects/app",
            "_worktree-1/sub",
            "a" * 256,
            "~/" + ("a" * 255),
        )
        for path in valid:
            with self.subTest(valid=path):
                self.assertEqual(remote_machine.validate_remote_cwd(path), path)

        invalid: tuple[Any, ...] = (
            "",
            "   ",
            None,
            42,
            True,
            "..",
            "../etc",
            "~/../etc",
            "projects/../secret",
            "projects/sub/..",
            "~/a/b/../../c",
            "/home/alice/repo",
            "/Users/alice/repo",
            "/etc/passwd",
            "/mnt/c/repo",
            "C:\\Users\\alice\\repo",
            "C:/Users/alice/repo",
            "~/.gemini",
            "~/.gemini/skills",
            "~/.claude",
            "~/.claude/settings.json",
            "~/.cursor",
            "~/.cursor/mcp.json",
            "~/.ssh",
            "~/.ssh/id_ed25519",
            "~/.SSH/config",
            "~/.aws",
            "~/.aws/credentials",
            "~//.ssh",
            "~/./.ssh/config",
            "~/.config/herdr",
            "~user/repo",
            "$HOME/projects/app",
            "~/$(id)",
            "~/`id`",
            "~/app;rm -rf /",
            "~/app|cat",
            "~/app&id",
            "~/app with space",
            "~/app\n",
            "~/app\r",
            "~/app\x00",
            "-flagdir",
            ".dotstart",
            "a" * 257,
            "~/" + ("a" * 256),
        )
        for bad in invalid:
            with self.subTest(invalid=bad), self.assertRaises(remote_machine.RemoteMachineError):
                remote_machine.validate_remote_cwd(bad)

    def test_build_remote_herdr_argv_enforces_strict_allowlist_and_blocks_flag_overrides(self) -> None:
        self.assertEqual(
            remote_machine.REMOTE_ALLOWED_SUBCOMMANDS,
            frozenset({"workspace", "tab", "pane", "agent", "worktree", "api"}),
        )
        for subcmd in sorted(remote_machine.REMOTE_ALLOWED_SUBCOMMANDS):
            with self.subTest(allowed=subcmd):
                got = remote_machine.build_remote_herdr_argv("gpu-01", [subcmd, "list"])
                self.assertEqual(got, ["herdr", "--machine", "gpu-01", subcmd, "list"])

        blocked_subcmds = (
            ["status"],
            ["machine", "list"],
            ["server", "stop"],
            ["session", "attach", "main"],
            ["channel", "set", "preview"],
            ["completion", "zsh"],
            ["update"],
            ["plugin", "list"],
            ["config", "reset-keys"],
            ["integration", "status"],
            ["--machine", "other", "tab", "create"],
            ["--remote", "attacker@evil", "tab", "create"],
            ["--session", "hijack", "pane", "list"],
            ["--socket", "/tmp/evil.sock", "api", "snapshot"],
            ["-V"],
            [],
            ["api", "bad\x00arg"],
        )
        for bad_args in blocked_subcmds:
            with self.subTest(blocked=bad_args), self.assertRaises(remote_machine.RemoteMachineError):
                remote_machine.build_remote_herdr_argv("gpu-01", bad_args)

        # Bare string or bytes must never be iterated character-by-character
        for non_seq in ("api", b"api", None, 123):
            with self.subTest(non_seq=non_seq), self.assertRaises(remote_machine.RemoteMachineError):
                remote_machine.build_remote_herdr_argv("gpu-01", non_seq)  # type: ignore[arg-type]

        with self.assertRaises(remote_machine.RemoteMachineError):
            remote_machine.build_remote_herdr_argv("--remote", ["tab", "list"])


class ProbeMachinesAndPlacementTest(unittest.TestCase):
    def test_probe_machines_handles_empty_merge_disabled_offline_and_errors(self) -> None:
        # 1) Empty []
        empty = remote_machine.probe_machines(runner=lambda _cmd, _t: (0, "[]", ""))
        self.assertEqual(empty, {"available": True, "machines": [], "warnings": []})

        # 2) Multi-machine merge across list & status with id/name/label/enabled/connected variations
        def rich_runner(cmd: list[str], _t: float) -> tuple[int, str, str]:
            if cmd == ["herdr", "machine", "list", "--json"]:
                return (0, json.dumps([
                    {"label": "gpu-01", "id": "m-gpu", "enabled": True},
                    {"name": "eu-box", "id": "m-eu", "enabled": False},
                    {"label": "mac-off"},
                    {"label": "bad-bool", "enabled": "false"},
                    "ignored-non-object",
                ]), "")
            if cmd == ["herdr", "machine", "status", "--json"]:
                return (0, json.dumps({"items": [
                    {"id": "m-gpu", "connected": True, "status": "connected"},
                    {"id": "m-eu", "reachable": True, "status": "online"},
                    {"label": "mac-off", "reachable": False, "status": "offline"},
                    {"label": "bad-bool", "reachable": False, "status": "connected"},
                ]}), "")
            return (1, "", "unexpected")

        probed = remote_machine.probe_machines(runner=rich_runner)
        self.assertTrue(probed["available"])
        self.assertEqual(len(probed["warnings"]), 1)
        by_label = {m["label"]: m for m in probed["machines"]}
        self.assertEqual(by_label["gpu-01"], {
            "label": "gpu-01", "id": "m-gpu", "enabled": True, "reachable": True, "status": "connected",
        })
        self.assertEqual(by_label["eu-box"], {
            "label": "eu-box", "id": "m-eu", "enabled": False, "reachable": True, "status": "online",
        })
        self.assertEqual(by_label["mac-off"], {
            "label": "mac-off", "id": "mac-off", "enabled": True, "reachable": False, "status": "offline",
        })
        # Explicit reachable=False beats status="connected", non-bool enabled fails closed
        self.assertFalse(by_label["bad-bool"]["enabled"])
        self.assertFalse(by_label["bad-bool"]["reachable"])

        # 3) Missing herdr binary (OSError / FileNotFoundError)
        def missing_bin(_cmd: list[str], _t: float) -> tuple[int, str, str]:
            raise FileNotFoundError("herdr not found")

        miss = remote_machine.probe_machines(runner=missing_bin)
        self.assertFalse(miss["available"])
        self.assertEqual(miss["machines"], [])
        self.assertTrue(miss["warnings"])

        # 4) Broken JSON in list & status -> available=False with warnings
        broken = remote_machine.probe_machines(runner=lambda _cmd, _t: (0, "{not-valid-json", ""))
        self.assertFalse(broken["available"])
        self.assertEqual(broken["machines"], [])
        self.assertEqual(len(broken["warnings"]), 2)

        # 5) list succeeds, status returns non-zero -> machines stay reachable=False (fail-closed)
        def partial_runner(cmd: list[str], _t: float) -> subprocess.CompletedProcess[str]:
            if "list" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout='[{"label": "gpu-01", "enabled": true}]', stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="ssh timeout")

        partial = remote_machine.probe_machines(runner=partial_runner)
        self.assertTrue(partial["available"])
        self.assertEqual(len(partial["machines"]), 1)
        self.assertFalse(partial["machines"][0]["reachable"])
        self.assertIn("ssh timeout", partial["warnings"][0])

    def test_plan_remote_placement_ready_not_ready_and_fail_closed_validation(self) -> None:
        machines = [
            {"label": "gpu-01", "id": "m-gpu", "enabled": True, "reachable": True, "status": "connected"},
            {"label": "build-dis", "id": "m-dis", "enabled": False, "reachable": True, "status": "online"},
            {"label": "mac-off", "id": "m-off", "enabled": True, "reachable": False, "status": "offline"},
        ]
        unit = {
            "id": "u03", "role": "dev-back", "kind": "claude",
            "machine": "gpu-01", "remoteCwd": "~/projects/herdr-sdd",
        }
        plan = remote_machine.plan_remote_placement(unit, machines, base_branch="main", change_slug="slice4")
        self.assertTrue(plan["ok"])
        self.assertTrue(plan["ready"])
        self.assertTrue(plan["dryRun"])
        self.assertEqual(plan["machine"], "gpu-01")
        self.assertEqual(plan["remoteCwd"], "~/projects/herdr-sdd")
        self.assertEqual(len(plan["commands"]), 3)
        self.assertEqual(
            plan["commands"][0],
            [
                "herdr", "--machine", "gpu-01", "worktree", "create",
                "--cwd", "~/projects/herdr-sdd", "--branch", "sdd/slice4/u03", "--base", "main",
                "--label", "u03@gpu-01", "--no-focus", "--trust-repository",
            ],
        )
        self.assertEqual(
            plan["commands"][1],
            ["herdr", "--machine", "gpu-01", "tab", "create", "--cwd", "~/projects/herdr-sdd", "--label", "u03@gpu-01", "--no-focus"],
        )
        self.assertEqual(
            plan["commands"][2],
            ["herdr", "--machine", "gpu-01", "agent", "start", "u03-dev-back", "--kind", "claude", "--pane", "<REMOTE_PANE_ID>"],
        )

        # Without remoteCwd, omits --cwd cleanly and supports lookup by machine id
        no_cwd = remote_machine.plan_remote_placement(
            {"id": "u04", "role": "qa", "machine": "m-gpu"}, machines, base_branch="main",
        )
        self.assertTrue(no_cwd["ready"])
        self.assertNotIn("--cwd", no_cwd["commands"][0])
        self.assertNotIn("--cwd", no_cwd["commands"][1])

        # Disabled, offline, unsaved, and missing machine all return ready=False with commands=[]
        not_ready_cases = (
            ("disabled", {"id": "u03", "machine": "build-dis"}, None, "disabled"),
            ("offline", {"id": "u03", "machine": "mac-off"}, None, "unreachable"),
            ("unsaved", {"id": "u03", "machine": "unknown-box"}, None, "not saved"),
            ("override_offline", {"id": "u03", "machine": "gpu-01"}, "mac-off", "unreachable"),
            ("unconfigured", {"id": "u03"}, None, "No remote machine"),
        )
        for name, u_case, override, expected_substr in not_ready_cases:
            with self.subTest(case=name):
                res = remote_machine.plan_remote_placement(u_case, machines, "main", machine_override=override)
                self.assertFalse(res["ok"])
                self.assertFalse(res["ready"])
                self.assertTrue(res["dryRun"])
                self.assertEqual(res["commands"], [])
                self.assertIn(expected_substr, res["reason"])

        # Fail-closed validation raises RemoteMachineError BEFORE returning not-ready
        bad_cases: tuple[tuple[str, dict[str, Any], str, str | None], ...] = (
            ("bad_machine", {"id": "u03", "machine": "--remote"}, "main", None),
            ("bad_override", {"id": "u03", "machine": "gpu-01"}, "main", "../evil"),
            ("bad_cwd_ssh", {"id": "u03", "machine": "ghost", "remoteCwd": "~/.ssh"}, "main", None),
            ("bad_cwd_home", {"id": "u03", "machine": "gpu-01", "remoteCwd": "$HOME/app"}, "main", None),
            ("bad_unit_id", {"id": "-u03", "machine": "gpu-01"}, "main", None),
            ("bad_base", {"id": "u03", "machine": "gpu-01"}, "--all", None),
            ("bad_kind", {"id": "u03", "machine": "gpu-01", "kind": "--evil"}, "main", None),
        )
        for name, u_case, base_ref, override in bad_cases:
            with self.subTest(bad_case=name), self.assertRaises(remote_machine.RemoteMachineError):
                remote_machine.plan_remote_placement(u_case, machines, base_ref, machine_override=override)


class OrchGuardRemoteIntegrationTest(unittest.TestCase):
    def test_hydrate_preserves_machine_and_remote_cwd_and_rejects_invalid_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_path = root / "plan.json"
            state_path = root / ".orchestrator" / "state.json"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-20-remote",
                    "tier": "M",
                    "baseBranch": "main",
                    "units": [
                        {
                            "id": "u01", "title": "Remote task", "role": "dev-back", "mode": "write",
                            "dependsOn": [], "ownedPaths": ["src/**"], "readRoute": [], "verifyCmds": ["true"],
                            "machine": "gpu-01", "remoteCwd": "~/projects/herdr-sdd",
                        },
                        {
                            "id": "u02", "title": "Local task", "role": "qa", "mode": "readonly",
                            "dependsOn": ["u01"], "ownedPaths": [], "readRoute": [],
                        },
                    ],
                }),
                encoding="utf-8",
            )
            orch_guard.hydrate_state(plan_path, state_path, probe_fn=lambda _: ())
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st["units"][0]["machine"], "gpu-01")
            self.assertEqual(st["units"][0]["remoteCwd"], "~/projects/herdr-sdd")
            self.assertNotIn("machine", st["units"][1])
            self.assertNotIn("remoteCwd", st["units"][1])

            # Re-hydration preserves machine/remoteCwd alongside runtime fields
            st["units"][0]["status"] = "running"
            st["units"][0]["paneId"] = "remote:p9"
            state_path.write_text(json.dumps(st), encoding="utf-8")
            orch_guard.hydrate_state(plan_path, state_path, probe_fn=lambda _: ())
            st2 = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st2["units"][0]["machine"], "gpu-01")
            self.assertEqual(st2["units"][0]["remoteCwd"], "~/projects/herdr-sdd")
            self.assertEqual(st2["units"][0]["paneId"], "remote:p9")

            # Invalid remoteCwd in plan.json fails closed during hydrate
            bad_plan = root / "bad-plan.json"
            bad_plan.write_text(
                json.dumps({
                    "schemaVersion": "1.0", "changeSlug": "bad", "tier": "S", "baseBranch": "main",
                    "units": [{"id": "u01", "role": "dev", "machine": "gpu-01", "remoteCwd": "~/.ssh/keys"}],
                }),
                encoding="utf-8",
            )
            with self.assertRaises(remote_machine.RemoteMachineError):
                orch_guard.hydrate_state(bad_plan, state_path, probe_fn=lambda _: ())

    def test_live_cli_probe_machines_and_remote_plan_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            mut_log = root / "mutations.log"
            list_payload = json.dumps([
                {"label": "gpu-01", "id": "m1", "enabled": True},
                {"label": "build-dis", "id": "m2", "enabled": False},
                {"label": "mac-off", "id": "m3", "enabled": True},
            ])
            status_payload = json.dumps([
                {"label": "gpu-01", "reachable": True, "status": "connected"},
                {"label": "build-dis", "reachable": True, "status": "connected"},
                {"label": "mac-off", "reachable": False, "status": "offline"},
            ])
            _write_herdr_shim(bin_dir, list_json=list_payload, status_json=status_payload, mutation_log=mut_log)
            env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}

            plan_path = root / "plan.json"
            plan_path.write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-20-slice4",
                    "tier": "L",
                    "baseBranch": "main",
                    "defaultKind": "agy",
                    "units": [
                        {
                            "id": "u03", "title": "Remote worker", "role": "dev-back", "mode": "write",
                            "machine": "gpu-01", "remoteCwd": "~/projects/herdr-sdd",
                        },
                    ],
                }),
                encoding="utf-8",
            )

            # 1) probe-machines --json
            p_probe = subprocess.run(
                [sys.executable, str(ORCH_GUARD_PATH), "probe-machines", "--json"],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(p_probe.returncode, 0, p_probe.stderr)
            probe_data = json.loads(p_probe.stdout)
            self.assertTrue(probe_data["ok"])
            self.assertTrue(probe_data["available"])
            self.assertEqual([m["label"] for m in probe_data["machines"]], ["gpu-01", "build-dis", "mac-off"])

            # 2) remote-plan --dry-run --json (ready)
            p_ready = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_PATH), "remote-plan",
                    "--plan", str(plan_path), "--unit", "u03", "--dry-run", "--json",
                ],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(p_ready.returncode, 0, p_ready.stdout + p_ready.stderr)
            ready_data = json.loads(p_ready.stdout)
            self.assertTrue(ready_data["ok"])
            self.assertTrue(ready_data["ready"])
            self.assertTrue(ready_data["dryRun"])
            self.assertEqual(len(ready_data["commands"]), 3)
            self.assertTrue(all(cmd[:3] == ["herdr", "--machine", "gpu-01"] for cmd in ready_data["commands"]))

            # 3) remote-plan --dry-run (human-readable without --json)
            p_text = subprocess.run(
                [sys.executable, str(ORCH_GUARD_PATH), "remote-plan", "--plan", str(plan_path), "--unit", "u03", "--dry-run"],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(p_text.returncode, 0, p_text.stderr)
            self.assertIn("herdr --machine gpu-01 worktree create", p_text.stdout)
            self.assertIn("herdr --machine gpu-01 tab create", p_text.stdout)
            self.assertIn("herdr --machine gpu-01 agent start", p_text.stdout)

            # 4) disabled / offline / unknown machines exit 1 with ready=False
            for target_m, reason_kw in (("build-dis", "disabled"), ("mac-off", "unreachable"), ("ghost", "not saved")):
                with self.subTest(machine=target_m):
                    proc = subprocess.run(
                        [
                            sys.executable, str(ORCH_GUARD_PATH), "remote-plan",
                            "--plan", str(plan_path), "--unit", "u03", "--machine", target_m, "--dry-run", "--json",
                        ],
                        capture_output=True, text=True, env=env, check=False,
                    )
                    self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                    payload = json.loads(proc.stdout)
                    self.assertFalse(payload["ready"])
                    self.assertEqual(payload["commands"], [])
                    self.assertIn(reason_kw, payload["reason"])

            # 5) Invalid machine label exits 2 (fail-closed)
            p_bad = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_PATH), "remote-plan",
                    "--plan", str(plan_path), "--unit", "u03", "--machine=--remote", "--dry-run", "--json",
                ],
                capture_output=True, text=True, env=env, check=False,
            )
            self.assertEqual(p_bad.returncode, 2, p_bad.stdout + p_bad.stderr)
            self.assertFalse(json.loads(p_bad.stdout)["ok"])

            # Verify zero SSH mutations were ever invoked during planning
            self.assertFalse(mut_log.exists(), "remote-plan must never execute remote herdr mutations")


if __name__ == "__main__":
    unittest.main()
