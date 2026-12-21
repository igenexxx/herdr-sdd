"""Adversarial unit and CLI tests for capacity_guard.py, capacity_probes.py, and orch-guard capacity wiring."""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
ORCH_GUARD_SCRIPT = SCRIPTS_DIR / "orch-guard.py"


def _load_modules() -> tuple[Any, Any, Any]:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import capacity_guard as cg
    import capacity_probes as cp
    import event_log as el

    return cg, cp, el


capacity_guard, capacity_probes, event_log = _load_modules()


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")


def _write_fake_herdr(bin_dir: Path, payload: Any, rc: int = 0) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    shim = bin_dir / "herdr"
    body = (
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"PAYLOAD = {json.dumps(payload)!r}\n"
        f"RC = {rc!r}\n"
        "if sys.argv[1:] == ['agent', 'list']:\n"
        "    print(PAYLOAD)\n"
        "    raise SystemExit(RC)\n"
        "print('unexpected herdr cmd', sys.argv[1:], file=sys.stderr)\n"
        "raise SystemExit(99)\n"
    )
    shim.write_text(body, encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return shim


def _init_git_repo_with_plan(repo: Path, *, extra_plan: dict[str, Any] | None = None) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    plan_dir = repo / "context" / "changes" / "2026-12-21-cap"
    plan_dir.mkdir(parents=True)
    (plan_dir / "spec.md").write_text("# Spec\n", encoding="utf-8")
    plan = {
        "schemaVersion": "1.0",
        "changeSlug": "2026-12-21-cap",
        "tier": "M",
        "baseBranch": "main",
        "defaultKind": "agy",
        "immutablePaths": ["context/changes/2026-12-21-cap/spec.md"],
        "units": [
            {
                "id": "u01",
                "title": "Back",
                "role": "dev-back",
                "mode": "write",
                "dependsOn": [],
                "ownedPaths": ["src/**"],
                "readRoute": ["context/changes/2026-12-21-cap/spec.md"],
                "verifyCmds": ["true"],
            },
            {
                "id": "u02",
                "title": "QA",
                "role": "qa",
                "mode": "readonly",
                "dependsOn": ["u01"],
                "readRoute": ["context/changes/2026-12-21-cap/spec.md"],
            },
        ],
        **(extra_plan or {}),
    }
    plan_path = plan_dir / "plan.json"
    plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return plan_path


class MemoryAndAgentProbeTest(unittest.TestCase):
    def test_probe_memory_mb_linux_valid_zero_malformed_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid = root / "meminfo_ok"
            valid.write_text(
                "MemTotal:        8388608 kB\n"
                "MemFree:          524288 kB\n"
                "MemAvailable:    2097152 kB\n"
                "SwapTotal:       2097152 kB\n"
                "SwapFree:        1048576 kB\n"
                "MalformedLineWithoutColon\n",
                encoding="utf-8",
            )
            res = capacity_guard.probe_memory_mb(platform_name="linux", meminfo_path=valid)
            self.assertEqual(res, {
                "availableMb": 2048, "totalMb": 8192, "swapFreeMb": 1024, "swapTotalMb": 2048, "source": "proc_meminfo",
            })

            # Boundary: MemAvailable: 0 kB must yield integer 0, never None/unavailable
            zero = root / "meminfo_zero"
            zero.write_text("MemTotal: 4096 kB\nMemAvailable: 0 kB\n", encoding="utf-8")
            res_zero = capacity_guard.probe_memory_mb(platform_name="linux", meminfo_path=zero)
            self.assertEqual(res_zero["availableMb"], 0)
            self.assertEqual(res_zero["source"], "proc_meminfo")
            self.assertIsNone(res_zero["swapFreeMb"])

            # Malformed / missing MemAvailable -> fail-soft unavailable
            bad = root / "meminfo_bad"
            bad.write_text("MemTotal: 8388608 kB\nMemAvailable: notanumber kB\n", encoding="utf-8")
            self.assertEqual(capacity_guard.probe_memory_mb(platform_name="linux", meminfo_path=bad)["source"], "unavailable")

            # Missing file -> fail-soft unavailable
            missing = capacity_guard.probe_memory_mb(platform_name="linux", meminfo_path=root / "does_not_exist")
            self.assertEqual(missing, {
                "availableMb": None, "totalMb": None, "swapFreeMb": None, "swapTotalMb": None, "source": "unavailable",
            })

    def test_probe_memory_mb_darwin_and_unsupported_platform(self) -> None:
        vm_out = (
            "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages free:                               10240.\n"
            "Pages active:                             50000.\n"
            "Pages inactive:                           20480.\n"
            "Pages purgeable:                          10240.\n"
        )

        def mac_ok(cmd: list[str], _t: float) -> tuple[int, str, str]:
            if cmd == ["vm_stat"]:
                return (0, vm_out, "")
            if cmd == ["sysctl", "-n", "hw.memsize"]:
                return (0, "17179869184\n", "")
            return (1, "", "unexpected")

        res = capacity_guard.probe_memory_mb(platform_name="darwin", runner=mac_ok)
        # (10240 + 20480 + 10240) * 16384 // 1048576 = 640 MiB
        self.assertEqual(res["availableMb"], 640)
        self.assertEqual(res["totalMb"], 16384)
        self.assertEqual(res["source"], "vm_stat")

        # Missing sysctl still returns vm_stat availableMb with totalMb=None
        res_no_sysctl = capacity_guard.probe_memory_mb(
            platform_name="darwin",
            runner=lambda cmd, _t: (0, vm_out, "") if cmd == ["vm_stat"] else (1, "", "denied"),
        )
        self.assertEqual(res_no_sysctl["availableMb"], 640)
        self.assertIsNone(res_no_sysctl["totalMb"])

        # Malformed vm_stat or failure -> unavailable
        self.assertEqual(
            capacity_guard.probe_memory_mb(platform_name="darwin", runner=lambda _c, _t: (0, "garbage", ""))["source"],
            "unavailable",
        )
        self.assertEqual(
            capacity_guard.probe_memory_mb(platform_name="darwin", runner=lambda _c, _t: (1, "", "err"))["source"],
            "unavailable",
        )
        # Unsupported OS -> unavailable
        self.assertEqual(capacity_guard.probe_memory_mb(platform_name="win32")["source"], "unavailable")

    def test_probe_live_agents_partitions_workspaces_exclusions_reapable_and_fail_closed(self) -> None:
        state = {
            "workspaceId": "wA",
            "leadPaneId": "wA:p1",
            "hud": {"hudPaneId": "wA:p0"},
            "watchdogPaneId": "wA:p9",
            "otlpPaneId": "wA:p8",
            "units": [
                {"id": "u01", "status": "merged", "paneId": "wA:p2", "tabId": "wA:t2"},
                {"id": "u02", "status": "running", "paneId": "wA:p3", "tabId": "wA:t2"},
                {"id": "u03", "status": "done", "paneId": "wA:p4", "tabId": "wA:t3"},
                {"id": "u04", "status": "failed", "paneId": "wA:p5", "tabId": "wA:t3"},
            ],
            "slots": {
                "slot-dev-1": {"slotId": "slot-dev-1", "paneId": "wA:p4", "status": "busy", "unitId": "u03"},
            },
        }
        payload = {
            "id": "cli:agent:list",
            "result": {
                "agents": [
                    {"pane_id": "wA:p1", "workspace_id": "wA", "agent": "agy", "agent_status": "idle"},
                    {"pane_id": "wA:p0", "workspace_id": "wA", "agent": "hud", "agent_status": "idle"},
                    {"pane_id": "wA:p9", "workspace_id": "wA", "agent": "watch", "agent_status": "idle"},
                    {"pane_id": "wA:p2", "workspace_id": "wA", "tab_id": "wA:t2", "agent": "agy", "agent_status": "idle"},
                    {"pane_id": "wA:p3", "workspace_id": "wA", "tab_id": "wA:t2", "agent": "agy", "agent_status": "working"},
                    {"pane_id": "wA:p4", "workspace_id": "wA", "tab_id": "wA:t3", "agent": "agy", "agent_status": "done"},
                    {"pane_id": "wA:p5", "workspace_id": "wA", "tab_id": "wA:t3", "agent": "agy", "agent_status": "working"},
                    {"pane_id": "wB:p1", "workspace_id": "wB", "agent": "claude", "agent_status": "working"},
                    {"pane_id": "wA:p7", "workspace_id": "wA", "agent": "agy", "agent_status": "exited"},
                ],
            },
        }
        res = capacity_guard.probe_live_agents(
            state=state,
            runner=lambda _cmd, _t: (0, json.dumps(payload), ""),
        )
        self.assertTrue(res["ok"])
        # 8 live agents (exited ignored); wA non-excluded workers = p2, p3, p4, p5 = 4
        self.assertEqual(res["globalLiveAgents"], 8)
        self.assertEqual(res["workspaceLiveWorkers"], 4)
        # Only p2 is idle + merged + not busy slot (p3 running, p4 busy slot, p5 working)
        self.assertEqual([r["paneId"] for r in res["reapableMergedPanes"]], ["wA:p2"])
        self.assertEqual(res["reapableMergedPanes"][0]["unitId"], "u01")

        # Fail-closed cases: server error envelope, invalid JSON, non-zero rc
        for bad_label, bad_fn in (
            ("error_envelope", lambda _c, _t: (0, json.dumps({"error": {"code": "server_not_running"}}), "")),
            ("invalid_json", lambda _c, _t: (0, "{not-json", "")),
            ("nonzero_rc", lambda _c, _t: (1, "", "failed")),
            ("bad_shape", lambda _c, _t: (0, json.dumps({"unexpected": 1}), "")),
        ):
            with self.subTest(case=bad_label):
                fail = capacity_guard.probe_live_agents(state=state, runner=bad_fn)
                self.assertFalse(fail["ok"])
                self.assertEqual(fail["code"], "AGENT_PROBE_FAILED")


class CapacityCheckAndSlotPoolTest(unittest.TestCase):
    def _mem_file(self, root: Path, avail_mb: int, total_mb: int = 8192) -> Path:
        p = root / f"mem_{avail_mb}"
        p.write_text(f"MemTotal: {total_mb * 1024} kB\nMemAvailable: {avail_mb * 1024} kB\n", encoding="utf-8")
        return p

    def test_check_capacity_precedence_weights_limits_memory_and_minimal_mcp_advisory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mem_ok = self._mem_file(root, 2400)
            mem_low = self._mem_file(root, 900)
            agents_2w_5g = [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "working"},
                {"pane_id": "wA:p3", "workspace_id": "wA", "agent_status": "working"},
                {"pane_id": "wB:p1", "workspace_id": "wB", "agent_status": "working"},
                {"pane_id": "wB:p2", "workspace_id": "wB", "agent_status": "working"},
            ]
            runner = lambda _c, _t: (0, json.dumps(agents_2w_5g), "")
            plan = {
                "maxLiveWorkers": 4,
                "maxGlobalAgents": 6,
                "minAvailableMemMb": 1000,
                "workerMcpProfile": "minimal",
                "units": [{"id": "u01", "slotWeight": 2}],
            }
            state = {"leadPaneId": "wA:p1", "workspaceId": "wA", "maxLiveWorkers": 3}

            # 1) State maxLiveWorkers=3 overrides plan=4; unit slotWeight=2 -> 2 + 2 = 4 > 3 -> WORKER_LIMIT_EXCEEDED
            r_w = capacity_guard.check_capacity(
                state=state, plan=plan, unit_id="u01",
                agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(r_w["ok"])
            self.assertEqual(r_w["code"], "WORKER_LIMIT_EXCEEDED")
            self.assertTrue(any("workerMcpProfile='minimal'" in w for w in r_w["warnings"]))

            # 2) CLI --max-workers 5 beats state=3, weight=2 -> global 5 + 2 = 7 > 6 -> GLOBAL_AGENT_LIMIT_EXCEEDED
            r_g = capacity_guard.check_capacity(
                state=state, plan=plan, unit_id="u01", max_workers=5,
                agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(r_g["ok"])
            self.assertEqual(r_g["code"], "GLOBAL_AGENT_LIMIT_EXCEEDED")

            # 3) LOW_MEMORY when availableMb (900) < minAvailableMemMb (1000)
            r_m = capacity_guard.check_capacity(
                state=state, plan=plan, max_workers=5, max_global=10, weight=1,
                agent_runner=runner, platform_name="linux", meminfo_path=mem_low,
            )
            self.assertFalse(r_m["ok"])
            self.assertEqual(r_m["code"], "LOW_MEMORY")

            # 4) MEMORY_PROBE_UNAVAILABLE fails closed unless allow_unknown_mem=True
            r_unavail = capacity_guard.check_capacity(
                state=state, plan=plan, max_workers=5, max_global=10, weight=1,
                agent_runner=runner, platform_name="win32",
            )
            self.assertFalse(r_unavail["ok"])
            self.assertEqual(r_unavail["code"], "MEMORY_PROBE_UNAVAILABLE")

            r_allow = capacity_guard.check_capacity(
                state=state, plan=plan, max_workers=5, max_global=10, weight=1, allow_unknown_mem=True,
                agent_runner=runner, platform_name="win32",
            )
            self.assertTrue(r_allow["ok"])
            self.assertEqual(r_allow["code"], "OK")
            self.assertTrue(any("unavailable" in w.lower() for w in r_allow["warnings"]))

            # 5) Invalid config capacityDefaults & invalid weight fail closed
            bad_cfg = root / "bad-routing.json"
            bad_cfg.write_text(json.dumps({"capacityDefaults": "not-an-object"}), encoding="utf-8")
            with self.assertRaises(TypeError):
                capacity_guard.check_capacity(state=state, config_path=bad_cfg, offline=True)
            bad_cfg.write_text(json.dumps({"capacityDefaults": {"maxLiveWorkers": True}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                capacity_guard.check_capacity(state=state, config_path=bad_cfg, offline=True)
            for bad_w in (0, 5, True, "2"):
                with self.subTest(bad_weight=bad_w), self.assertRaises(ValueError):
                    capacity_guard.check_capacity(state=state, weight=bad_w, offline=True)  # type: ignore[arg-type]

    def test_claim_and_release_slot_reuse_role_independence_and_exhaustion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            mem_ok = self._mem_file(root, 2500)
            mem_low = self._mem_file(root, 500)
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA",
                    "leadPaneId": "wA:p1",
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "status": "pending"},
                        {"id": "u02", "role": "dev-back", "mode": "write", "status": "pending"},
                        {"id": "u04", "role": "qa", "mode": "readonly", "dependsOn": ["u01"], "status": "pending"},
                    ],
                },
                event_type="state.hydrate",
            )
            live_agents = [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
            ]
            runner = lambda _c, _t: (0, json.dumps(live_agents), "")

            # 1) Claim slot-dev-1 for u01 (write)
            c1 = capacity_guard.claim_slot(
                state_path, unit_id="u01", role="dev-back", kind="agy", mode="write",
                max_slots=2, agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertTrue(c1["ok"])
            self.assertFalse(c1["reused"])
            self.assertEqual(c1["slot"]["slotId"], "slot-dev-1")

            # Attach paneId & tabId to slot-dev-1 (simulating spawned pane) and park it
            event_log.locked_state_update(
                state_path,
                lambda st: {**st, "slots": {**st["slots"], "slot-dev-1": {**st["slots"]["slot-dev-1"], "paneId": "wA:p2", "tabId": "wA:t2", "worktree": "/wt/slot-dev-1"}}},
                event_type="slot.bind",
            )
            rel1 = capacity_guard.release_slot(state_path, unit_id="u01", action="park")
            self.assertTrue(rel1["ok"])
            self.assertEqual(rel1["action"], "park")
            self.assertEqual(rel1["paneId"], "wA:p2")
            self.assertEqual(rel1["tabId"], "wA:t2")
            self.assertEqual(rel1["worktree"], "/wt/slot-dev-1")

            # Add live idle pane wA:p2 to live_agents
            live_agents.append({"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "idle"})

            # 2) ROLE INDEPENDENCE: rev for u01 CANNOT reuse slot-dev-1 (lastModes["u01"] == "write")!
            #    With max_slots=1 it must fail with SLOTS_EXHAUSTED (and NOT append slot.claimed)
            events_before = len(event_log.read_events(state_path.parent / "events.jsonl"))
            denied_rev = capacity_guard.claim_slot(
                state_path, unit_id="u01", role="rev", kind="agy", mode="readonly",
                max_slots=1, agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(denied_rev["ok"])
            self.assertEqual(denied_rev["code"], "SLOTS_EXHAUSTED")
            self.assertTrue(denied_rev["queued"])
            self.assertEqual(len(event_log.read_events(state_path.parent / "events.jsonl")), events_before)

            # 3) ROLE INDEPENDENCE via dependsOn: qa unit u04 (dependsOn: ["u01"]) ALSO cannot reuse slot-dev-1!
            #    With max_slots=2 it allocates a fresh slot-gate-1 instead of reusing slot-dev-1!
            c_gate = capacity_guard.claim_slot(
                state_path, unit_id="u04", role="qa", kind="agy", mode="readonly",
                max_slots=2, agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertTrue(c_gate["ok"])
            self.assertFalse(c_gate["reused"])
            self.assertEqual(c_gate["slot"]["slotId"], "slot-gate-1")

            # 4) Different kind cannot reuse slot-dev-1 -> with max_slots=2 (1 free_live + 1 busy = 2) -> SLOTS_EXHAUSTED
            c_claude = capacity_guard.claim_slot(
                state_path, unit_id="u02", role="dev-back", kind="claude", mode="write",
                max_slots=2, agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(c_claude["ok"])
            self.assertEqual(c_claude["code"], "SLOTS_EXHAUSTED")

            # 5) Compatible write unit u02 with kind=agy REUSES slot-dev-1 even when active_count == max_slots (2)!
            c_reuse = capacity_guard.claim_slot(
                state_path, unit_id="u02", role="dev-back", kind="agy", mode="write",
                max_slots=2, agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertTrue(c_reuse["ok"])
            self.assertTrue(c_reuse["reused"])
            self.assertEqual(c_reuse["slot"]["slotId"], "slot-dev-1")
            self.assertEqual(c_reuse["slot"]["lastUnits"], ["u01", "u02"])
            self.assertEqual(c_reuse["slot"]["lastModes"], {"u01": "write", "u02": "write"})

            # 6) release-slot --action close removes slot-gate-1; next new slot fails on LOW_MEMORY
            rel_close = capacity_guard.release_slot(state_path, slot_id="slot-gate-1", action="close")
            self.assertTrue(rel_close["ok"])
            self.assertEqual(rel_close["action"], "close")
            st_after = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertNotIn("slot-gate-1", st_after["slots"])

            c_oom = capacity_guard.claim_slot(
                state_path, unit_id="u04", role="qa", kind="agy", mode="readonly",
                max_slots=2, agent_runner=runner, platform_name="linux", meminfo_path=mem_low,
            )
            self.assertFalse(c_oom["ok"])
            self.assertEqual(c_oom["code"], "LOW_MEMORY")
            self.assertTrue(c_oom["queued"])


class CliIntegrationTest(unittest.TestCase):
    def test_cli_help_smoke_for_capacity_subcommands_and_init_worktree_flags(self) -> None:
        for subcmd in ("check-capacity", "claim-slot", "release-slot"):
            with self.subTest(subcmd=subcmd):
                proc = subprocess.run(
                    [sys.executable, str(ORCH_GUARD_SCRIPT), subcmd, "--help"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("usage:", proc.stdout.lower())

        iw_help = subprocess.run(
            [sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree", "--help"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(iw_help.returncode, 0, iw_help.stderr)
        for flag in ("--retarget", "--skip-capacity-check", "--strict-mem", "--offline"):
            self.assertIn(flag, iw_help.stdout)

    def test_cli_claim_release_check_capacity_and_record_event_cleanup_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "minAvailableMemMb": 128,
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "status": "running", "paneId": "w1:p2", "tabId": "w1:t2", "worktree": "/wt/u01"},
                        {"id": "u02", "role": "dev-back", "mode": "write", "status": "pending"},
                    ],
                },
                event_type="state.hydrate",
            )

            # 1) check-capacity --offline with 1 simulated running worker and --max-workers 1 -> exit 2 WORKER_LIMIT_EXCEEDED
            cc_over = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "check-capacity",
                    "--state", str(state_path), "--max-workers", "1", "--min-mem-mb", "128",
                    "--allow-unknown-mem", "--offline",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(cc_over.returncode, 2, cc_over.stdout + cc_over.stderr)
            self.assertEqual(json.loads(cc_over.stdout)["code"], "WORKER_LIMIT_EXCEEDED")

            # 2) record-event non-terminal status -> NO cleanupHint; terminal status -> cleanupHint included!
            rec_run = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "record-event",
                    "--state", str(state_path), "--type", "unit.status", "--unit", "u02",
                    "--unit-patch", json.dumps({"status": "running"}),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(rec_run.returncode, 0, rec_run.stderr)
            self.assertNotIn("cleanupHint", json.loads(rec_run.stdout))

            rec_merged = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "record-event",
                    "--state", str(state_path), "--type", "unit.merged", "--unit", "u01",
                    "--unit-patch", json.dumps({"status": "merged"}),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(rec_merged.returncode, 0, rec_merged.stderr)
            merged_out = json.loads(rec_merged.stdout)
            self.assertEqual(merged_out["cleanupHint"], {
                "action": "hibernate_or_close", "unitId": "u01", "paneId": "w1:p2", "tabId": "w1:t2", "worktree": "/wt/u01",
            })

            # Terminal status without paneId/tabId -> NO cleanupHint
            rec_no_pane = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "record-event",
                    "--state", str(state_path), "--type", "unit.done", "--unit", "u02",
                    "--unit-patch", json.dumps({"status": "done"}),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(rec_no_pane.returncode, 0, rec_no_pane.stderr)
            self.assertNotIn("cleanupHint", json.loads(rec_no_pane.stdout))

            # 3) CLI claim-slot -> overflow -> release-slot park -> reuse -> release-slot close
            c1 = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state_path), "--unit", "u01", "--role", "dev-back", "--kind", "agy",
                    "--max-slots", "1", "--allow-unknown-mem", "--offline",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(c1.returncode, 0, c1.stdout + c1.stderr)
            self.assertEqual(json.loads(c1.stdout)["slot"]["slotId"], "slot-dev-1")

            c_over = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state_path), "--unit", "u02", "--role", "dev-back", "--kind", "agy",
                    "--max-slots", "1", "--allow-unknown-mem", "--offline",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(c_over.returncode, 2)
            self.assertEqual(json.loads(c_over.stdout)["code"], "SLOTS_EXHAUSTED")

            r_park = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "release-slot",
                    "--state", str(state_path), "--unit", "u01", "--action", "park",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_park.returncode, 0, r_park.stdout + r_park.stderr)

            c_reuse = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state_path), "--unit", "u02", "--role", "dev-back", "--kind", "agy",
                    "--max-slots", "1", "--allow-unknown-mem", "--offline",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(c_reuse.returncode, 0, c_reuse.stdout + c_reuse.stderr)
            self.assertTrue(json.loads(c_reuse.stdout)["reused"])

            r_close = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "release-slot",
                    "--state", str(state_path), "--slot", "slot-dev-1", "--action", "close",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_close.returncode, 0, r_close.stdout + r_close.stderr)
            self.assertEqual(json.loads(r_close.stdout)["action"], "close")

    def test_init_worktree_fail_closed_override_audit_retarget_and_strict_mem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            plan_path = _init_git_repo_with_plan(repo, extra_plan={"maxLiveWorkers": 1, "minAvailableMemMb": 128})
            state_path = repo / ".orchestrator" / "state.json"
            decisions_path = repo / ".orchestrator" / "decisions.md"
            bin_dir = root / "bin"
            # Fake herdr reports 1 live worker (wA:p2) + lead (wA:p1) -> at maxLiveWorkers=1!
            _write_fake_herdr(bin_dir, [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "working"},
            ])
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "HERDR_WORKSPACE_ID": "wA",
                "HERDR_PANE_ID": "wA:p1",
            }
            wt1 = root / "wt-u01"

            # 1) init-worktree fails closed with exit 2 (WORKER_LIMIT_EXCEEDED) and does NOT create worktree
            denied = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u01", "--worktree", str(wt1),
                    "--branch", "feat/u01", "--no-sandbox", "--state", str(state_path),
                    "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(denied.returncode, 2, denied.stdout + denied.stderr)
            self.assertEqual(json.loads(denied.stdout)["code"], "WORKER_LIMIT_EXCEEDED")
            self.assertFalse(wt1.exists())

            # 2) --skip-capacity-check succeeds, logs CAPACITY_OVERRIDE to decisions.md + capacity.override in events.jsonl
            allowed = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u01", "--worktree", str(wt1),
                    "--branch", "feat/u01", "--no-sandbox", "--skip-capacity-check",
                    "--state", str(state_path), "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)
            self.assertTrue(wt1.is_dir())
            self.assertIn("CAPACITY_OVERRIDE", decisions_path.read_text(encoding="utf-8"))
            ev_types = [e["type"] for e in event_log.read_events(state_path.parent / "events.jsonl")]
            self.assertIn("capacity.override", ev_types)

            # 3) Retargeting existing worktree skips capacity gate without needing --skip-capacity-check!
            retarget = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u01", "--worktree", str(wt1),
                    "--branch", "feat/u01", "--no-sandbox", "--retarget",
                    "--state", str(state_path), "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(retarget.returncode, 0, retarget.stdout + retarget.stderr)

            # 4) Unavailable memory on init-worktree: warns by default, fails closed with --strict-mem
            wt2 = root / "wt-u02"
            ns_warn = argparse.Namespace(
                plan=str(plan_path), unit="u02", worktree=str(wt2), branch="feat/u02",
                state=str(state_path), decisions=str(decisions_path),
                retarget=False, skip_capacity_check=False, strict_mem=False, offline=True,
            )
            ns_strict = argparse.Namespace(**{**vars(ns_warn), "strict_mem": True})
            unavail = {"availableMb": None, "totalMb": None, "swapFreeMb": None, "swapTotalMb": None, "source": "unavailable"}
            with mock.patch.object(capacity_probes, "probe_memory_mb", return_value=unavail):
                res_warn = capacity_guard.enforce_init_worktree_capacity(ns_warn)
                self.assertTrue(res_warn["ok"])
                self.assertTrue(any("unavailable" in w.lower() for w in res_warn["warnings"]))
                res_strict = capacity_guard.enforce_init_worktree_capacity(ns_strict)
                self.assertFalse(res_strict["ok"])
                self.assertEqual(res_strict["code"], "MEMORY_PROBE_UNAVAILABLE")

    def test_hydrate_persists_plan_capacity_and_unit_slot_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            plan_path = _init_git_repo_with_plan(
                repo,
                extra_plan={
                    "maxLiveWorkers": 2,
                    "maxGlobalAgents": 5,
                    "minAvailableMemMb": 1500,
                    "reapMergedAfterSec": 45,
                    "workerMcpProfile": "minimal",
                },
            )
            plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
            plan_data["units"][0]["slotWeight"] = 2
            plan_data["units"][0]["workerMcpProfile"] = "minimal"
            plan_path.write_text(json.dumps(plan_data), encoding="utf-8")
            state_path = repo / ".orchestrator" / "state.json"

            proc = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "hydrate", "--plan", str(plan_path), "--state", str(state_path)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st["maxLiveWorkers"], 2)
            self.assertEqual(st["maxGlobalAgents"], 5)
            self.assertEqual(st["minAvailableMemMb"], 1500)
            self.assertEqual(st["reapMergedAfterSec"], 45)
            self.assertEqual(st["workerMcpProfile"], "minimal")
            self.assertEqual(st["units"][0]["slotWeight"], 2)
            self.assertEqual(st["units"][0]["workerMcpProfile"], "minimal")


class ReworkRegressionTest(unittest.TestCase):
    def _mem_file(self, root: Path, avail_mb: int, total_mb: int = 8192) -> Path:
        p = root / f"mem_{avail_mb}"
        p.write_text(f"MemTotal: {total_mb * 1024} kB\nMemAvailable: {avail_mb * 1024} kB\n", encoding="utf-8")
        return p

    def test_b01_e2e_cli_coordinate_backfill_and_busy_slot_unit_pane_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA",
                    "leadPaneId": "wA:p1",
                    "minAvailableMemMb": 128,
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "status": "pending"},
                        {"id": "u02", "role": "dev-back", "mode": "write", "status": "pending"},
                    ],
                },
                event_type="state.hydrate",
            )
            # 1) CLI claim-slot without --pane (leaves coords None initially)
            c1 = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state_path), "--unit", "u01", "--role", "dev-back", "--kind", "agy",
                    "--max-slots", "2", "--allow-unknown-mem", "--offline",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(c1.returncode, 0, c1.stdout + c1.stderr)
            self.assertIsNone(json.loads(c1.stdout)["slot"]["paneId"])

            # 2) record-event sets paneId/tabId/worktree on unit u01 (simulating spawn)
            rec = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "record-event",
                    "--state", str(state_path), "--type", "unit.spawned", "--unit", "u01",
                    "--unit-patch", json.dumps({"status": "done", "paneId": "wA:p2", "tabId": "wA:t2", "worktree": "/wt/slot-dev-1"}),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(rec.returncode, 0, rec.stderr)

            # _pane_unit_index must recognize busy slot-dev-1 via u01's paneId (NOT reapable!)
            st_mid = json.loads(state_path.read_text(encoding="utf-8"))
            probe_mid = capacity_guard.probe_live_agents(
                state=st_mid,
                runner=lambda _c, _t: (0, json.dumps([
                    {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                    {"pane_id": "wA:p2", "workspace_id": "wA", "tab_id": "wA:t2", "agent_status": "done"},
                ]), ""),
            )
            self.assertTrue(probe_mid["ok"])
            self.assertEqual(probe_mid["reapableMergedPanes"], [])

            # 3) CLI release-slot --action park backfills & returns real coords (NOT None) and persists them on slot
            rel = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "release-slot",
                    "--state", str(state_path), "--unit", "u01", "--action", "park",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(rel.returncode, 0, rel.stdout + rel.stderr)
            rel_out = json.loads(rel.stdout)
            self.assertEqual(rel_out["paneId"], "wA:p2")
            self.assertEqual(rel_out["tabId"], "wA:t2")
            self.assertEqual(rel_out["worktree"], "/wt/slot-dev-1")
            st_parked = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st_parked["slots"]["slot-dev-1"]["paneId"], "wA:p2")
            self.assertEqual(st_parked["slots"]["slot-dev-1"]["tabId"], "wA:t2")
            self.assertEqual(st_parked["slots"]["slot-dev-1"]["worktree"], "/wt/slot-dev-1")

            # 4) Explicit CLI --pane/--tab/--worktree on claim-slot preserved on newly allocated slot
            c2 = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state_path), "--unit", "u02", "--role", "qa", "--kind", "claude",
                    "--mode", "readonly", "--max-slots", "2", "--pane", "wA:p9", "--tab", "wA:t9",
                    "--worktree", "/wt/slot-gate-1", "--allow-unknown-mem", "--offline",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(c2.returncode, 0, c2.stdout + c2.stderr)
            c2_slot = json.loads(c2.stdout)["slot"]
            self.assertEqual(c2_slot["paneId"], "wA:p9")
            self.assertEqual(c2_slot["tabId"], "wA:t9")
            self.assertEqual(c2_slot["worktree"], "/wt/slot-gate-1")

            # 5) Explicit CLI --pane/--tab/--worktree on release-slot updates & returns those coords
            rel2 = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "release-slot",
                    "--state", str(state_path), "--unit", "u02", "--action", "park",
                    "--pane", "wA:p10", "--tab", "wA:t10", "--worktree", "/wt/slot-gate-1b",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(rel2.returncode, 0, rel2.stdout + rel2.stderr)
            rel2_out = json.loads(rel2.stdout)
            self.assertEqual(rel2_out["paneId"], "wA:p10")
            self.assertEqual(rel2_out["tabId"], "wA:t10")
            self.assertEqual(rel2_out["worktree"], "/wt/slot-gate-1b")

    def test_b01_live_claim_slot_fails_closed_on_probe_failure_null_pane_and_busy_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            mem_ok = self._mem_file(root, 2400)
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA",
                    "leadPaneId": "wA:p1",
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": None, "tabId": None, "worktree": None,
                            "role": "dev-back", "kind": "agy", "unitId": None, "status": "free",
                            "lastUnits": ["u00"], "lastModes": {"u00": "write"},
                        },
                        "slot-dev-2": {
                            "slotId": "slot-dev-2", "paneId": "wA:p2", "tabId": "wA:t2", "worktree": "/wt/s2",
                            "role": "dev-back", "kind": "agy", "unitId": None, "status": "free",
                            "lastUnits": ["u00b"], "lastModes": {"u00b": "write"},
                        },
                        "slot-dev-3": {
                            "slotId": "slot-dev-3", "paneId": "wA:p3", "tabId": "wA:t3", "worktree": "/wt/s3",
                            "role": "dev-back", "kind": "agy", "unitId": None, "status": "free",
                            "lastUnits": ["u00c"], "lastModes": {"u00c": "write"},
                        },
                    },
                },
                event_type="state.hydrate",
            )
            ev_before = len(event_log.read_events(state_path.parent / "events.jsonl"))

            # 1) AGENT_PROBE_FAILED must fail closed immediately (NEVER bypass via reused=True!)
            fail_probe = capacity_guard.claim_slot(
                state_path, unit_id="u01", role="dev-back", kind="agy", mode="write",
                max_slots=4, agent_runner=lambda _c, _t: (1, "", "herdr down"),
                platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(fail_probe["ok"])
            self.assertEqual(fail_probe["code"], "AGENT_PROBE_FAILED")
            self.assertTrue(fail_probe["queued"])
            self.assertEqual(len(event_log.read_events(state_path.parent / "events.jsonl")), ev_before)

            # 2) Live probe OK: slot-dev-1 has paneId=None (not reusable!), slot-dev-2 is working, slot-dev-3 is blocked.
            #    Active live weight = 2 (p2 + p3). With max_slots=2 -> SLOTS_EXHAUSTED (must NOT reuse any of them!).
            live_busy = [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "working"},
                {"pane_id": "wA:p3", "workspace_id": "wA", "agent_status": "blocked"},
            ]
            rej_busy = capacity_guard.claim_slot(
                state_path, unit_id="u01", role="dev-back", kind="agy", mode="write",
                max_slots=2, agent_runner=lambda _c, _t: (0, json.dumps(live_busy), ""),
                platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(rej_busy["ok"])
            self.assertEqual(rej_busy["code"], "SLOTS_EXHAUSTED")

            # 3) With max_slots=3, it must allocate a fresh slot-dev-4 instead of reusing paneId=None/working/blocked!
            fresh = capacity_guard.claim_slot(
                state_path, unit_id="u01", role="dev-back", kind="agy", mode="write",
                max_slots=3, pane_id="wA:p4", agent_runner=lambda _c, _t: (0, json.dumps(live_busy), ""),
                platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertTrue(fresh["ok"])
            self.assertFalse(fresh["reused"])
            self.assertEqual(fresh["slot"]["slotId"], "slot-dev-4")
            self.assertEqual(fresh["slot"]["paneId"], "wA:p4")

    def test_m01_retarget_not_found_no_bare_sid_bypass_and_claim_slot_override_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            plan_path = _init_git_repo_with_plan(repo, extra_plan={"maxLiveWorkers": 1, "minAvailableMemMb": 128})
            state_path = repo / ".orchestrator" / "state.json"
            decisions_path = repo / ".orchestrator" / "decisions.md"
            bin_dir = root / "bin"
            _write_fake_herdr(bin_dir, [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "working"},
            ])
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "HERDR_WORKSPACE_ID": "wA",
                "HERDR_PANE_ID": "wA:p1",
            }

            # 1) init-worktree --retarget on non-existent worktree/slot fails closed with RETARGET_NOT_FOUND
            bogus_wt = root / "does-not-exist"
            ret_fail = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u01", "--worktree", str(bogus_wt),
                    "--branch", "feat/u01", "--no-sandbox", "--retarget",
                    "--state", str(state_path), "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(ret_fail.returncode, 2, ret_fail.stdout + ret_fail.stderr)
            self.assertEqual(json.loads(ret_fail.stdout)["code"], "RETARGET_NOT_FOUND")
            self.assertFalse(bogus_wt.exists())

            # 2) Bare sid == wt.name (with worktree=None, paneId=None, unaudited busy slot) must NOT bypass capacity check!
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA",
                    "leadPaneId": "wA:p1",
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": None, "tabId": None, "worktree": None,
                            "role": "dev-back", "kind": "agy", "unitId": "u01", "status": "busy",
                            "lastUnits": ["u01"], "lastModes": {"u01": "write"},
                        },
                    },
                },
                event_type="state.forged",
            )
            wt_by_name = root / "slot-dev-1"
            forged_res = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u01", "--worktree", str(wt_by_name),
                    "--branch", "feat/u01", "--no-sandbox",
                    "--state", str(state_path), "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(forged_res.returncode, 2, forged_res.stdout + forged_res.stderr)
            self.assertEqual(json.loads(forged_res.stdout)["code"], "WORKER_LIMIT_EXCEEDED")

            # 3) claim-slot --skip-capacity-check logs CAPACITY_OVERRIDE + capacity.override and marks overrideAudited
            state2 = root / "s2" / "state.json"
            dec2 = root / "s2" / "decisions.md"
            ov = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state2), "--plan", str(plan_path),
                    "--unit", "u01", "--role", "dev-back", "--kind", "agy",
                    "--skip-capacity-check", "--decisions", str(dec2),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(ov.returncode, 0, ov.stdout + ov.stderr)
            ov_out = json.loads(ov.stdout)
            self.assertFalse(ov_out["reused"])
            self.assertTrue(ov_out["slot"]["overrideAudited"])
            dec_text = dec2.read_text(encoding="utf-8")
            self.assertIn("CAPACITY_OVERRIDE", dec_text)
            self.assertEqual(dec_text.count("CAPACITY_OVERRIDE"), 1)
            ov_events = [e for e in event_log.read_events(state2.parent / "events.jsonl") if e["type"] == "capacity.override"]
            self.assertEqual(len(ov_events), 1)

            # Follow-up init-worktree for u01 honors overrideAudited without double-logging CAPACITY_OVERRIDE
            wt_ok = root / "wt-audited"
            iw_ok = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u01", "--worktree", str(wt_ok),
                    "--branch", "feat/u01-audited", "--no-sandbox",
                    "--state", str(state2), "--decisions", str(dec2),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(iw_ok.returncode, 0, iw_ok.stdout + iw_ok.stderr)
            self.assertEqual(dec2.read_text(encoding="utf-8").count("CAPACITY_OVERRIDE"), 1)

    def test_m02_role_independence_corrupt_modes_transitive_deps_cycles_and_gate_suffixes(self) -> None:
        state = {
            "units": [
                {"id": "u01", "role": "dev-back", "mode": "write", "dependsOn": []},
                {"id": "u04", "role": "dev-front", "mode": "write", "dependsOn": ["u01"]},
                {"id": "u05", "role": "rev", "mode": "readonly", "dependsOn": ["u04"]},
                {"id": "u99", "role": "dev-infra", "mode": "write", "dependsOn": []},
                {"id": "uc1", "role": "dev-back", "mode": "write", "dependsOn": ["uc2"]},
                {"id": "uc2", "role": "dev-back", "mode": "write", "dependsOn": ["uc1"]},
            ],
        }
        plan = {
            "units": [
                {"id": "u04", "role": "dev-front", "mode": "write", "dependsOn": ["u01"]},
                {"id": "u06", "role": "qa", "mode": "readonly", "dependsOn": ["u05"]},
            ],
        }

        # 1) Corrupt/missing lastModes or non-list lastUnits -> fail closed (False)
        for label, bad_slot in (
            ("lastModes_none", {"slotId": "slot-gate-1", "lastUnits": ["u01"], "lastModes": None}),
            ("lastModes_list", {"slotId": "slot-gate-1", "lastUnits": ["u01"], "lastModes": ["write"]}),
            ("lastModes_missing", {"slotId": "slot-gate-1", "lastUnits": ["u01"]}),
            ("lastModes_empty", {"slotId": "slot-gate-1", "lastUnits": ["u01"], "lastModes": {}}),
            ("lastUnits_str", {"slotId": "slot-gate-1", "lastUnits": "u01", "lastModes": {"u99": "readonly"}}),
        ):
            with self.subTest(case=label):
                self.assertFalse(capacity_guard._slot_role_compatible(
                    bad_slot, unit_id="u05", role="rev", state=state, plan=plan,
                ))

        # 2) 2-hop transitive dependsOn (u01 -> u04 -> u05) AFTER slot reuse by unrelated u99 (different role!)
        reused_dev = {
            "slotId": "slot-dev-1", "role": "dev-infra",
            "lastUnits": ["u01", "u99"], "lastModes": {"u01": "write", "u99": "write"},
        }
        self.assertFalse(capacity_guard._slot_role_compatible(
            reused_dev, unit_id="u05", role="rev", state=state, plan=plan,
        ))
        # 3-hop via plan.units (u01 -> u04 -> u05 -> u06)
        self.assertFalse(capacity_guard._slot_role_compatible(
            reused_dev, unit_id="u06", role="qa", state=state, plan=plan,
        ))
        # Partial lastModes missing u01 (backfilled as write from lastUnits / slot-dev-*)
        partial_modes = {
            "slotId": "slot-dev-1", "role": "dev-infra",
            "lastUnits": ["u01", "u99"], "lastModes": {"u99": "write"},
        }
        self.assertFalse(capacity_guard._slot_role_compatible(
            partial_modes, unit_id="u05", role="rev", state=state, plan=plan,
        ))

        # 3) Per-unit gate suffixes (<uid>-rev, <uid>-qa, <uid>-sec) cannot bypass role independence
        for gid, role in (("u01-rev", "rev"), ("u01-qa", "qa"), ("u01-sec", "sec"), ("u04-rev", "rev")):
            with self.subTest(gate_unit=gid):
                self.assertFalse(capacity_guard._slot_role_compatible(
                    reused_dev, unit_id=gid, role=role, state=state, plan=plan,
                ))

        # 4) Cyclic dependsOn terminates cleanly and still enforces independence
        cyclic_slot = {"slotId": "slot-dev-2", "role": "dev-back", "lastUnits": ["uc1"], "lastModes": {"uc1": "write"}}
        self.assertFalse(capacity_guard._slot_role_compatible(
            cyclic_slot, unit_id="uc2-rev", role="rev", state=state, plan=plan,
        ))

        # 5) Pure readonly gate slot remains reusable across gates
        gate_slot = {"slotId": "slot-gate-1", "role": "qa", "lastUnits": ["u01-qa"], "lastModes": {"u01-qa": "readonly"}}
        self.assertTrue(capacity_guard._slot_role_compatible(
            gate_slot, unit_id="u01-rev", role="rev", state=state, plan=plan,
        ))

    def test_m02_sequential_slot_weight_and_unspawned_busy_slots_enforce_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            mem_ok = self._mem_file(root, 2400)
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA",
                    "leadPaneId": "wA:p1",
                    "maxLiveWorkers": 3,
                    "maxGlobalAgents": 3,
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "slotWeight": 2, "status": "pending"},
                        {"id": "u02", "role": "dev-front", "mode": "write", "slotWeight": 2, "status": "pending"},
                        {"id": "u03", "role": "qa", "mode": "readonly", "slotWeight": 1, "status": "pending"},
                    ],
                },
                event_type="state.hydrate",
            )
            # Only lead pane wA:p1 is currently live in herdr (global=1, ws=0)
            live_only_lead = [{"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"}]
            runner = lambda _c, _t: (0, json.dumps(live_only_lead), "")

            # 1) Claim u01 (slotWeight=2): ws 0+2<=3, global 1+2<=3 -> OK, persists weight=2
            c1 = capacity_guard.claim_slot(
                state_path, unit_id="u01", role="dev-back", kind="agy", mode="write",
                agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertTrue(c1["ok"])
            self.assertEqual(c1["slot"]["weight"], 2)

            # 2) Immediately claim u02 (slotWeight=2) BEFORE u01's pane spawns:
            #    active_weight(2) + 2 = 4 > maxLiveWorkers(3) -> SLOTS_EXHAUSTED!
            c2 = capacity_guard.claim_slot(
                state_path, unit_id="u02", role="dev-front", kind="agy", mode="write",
                agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(c2["ok"])
            self.assertEqual(c2["code"], "SLOTS_EXHAUSTED")

            # 3) Immediately claim u03 (weight=1) BEFORE u01 spawns:
            #    active_weight(2) + 1 = 3 <= maxLiveWorkers(3),
            #    BUT unspawned busy slot-dev-1 (weight=2) + lead(1) = global 3; 3 + 1 = 4 > maxGlobalAgents(3)!
            c3 = capacity_guard.claim_slot(
                state_path, unit_id="u03", role="qa", kind="agy", mode="readonly",
                agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(c3["ok"])
            self.assertEqual(c3["code"], "GLOBAL_AGENT_LIMIT_EXCEEDED")

            # 4) Corrupt bool/str slot weight defaults fail-closed to 1 and does not crash
            event_log.locked_state_update(
                state_path,
                lambda st: {**st, "maxGlobalAgents": 6, "slots": {**st["slots"], "slot-dev-1": {**st["slots"]["slot-dev-1"], "weight": True}}},
                event_type="slot.corrupt",
            )
            c4 = capacity_guard.claim_slot(
                state_path, unit_id="u03", role="qa", kind="agy", mode="readonly",
                agent_runner=runner, platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertTrue(c4["ok"])
            self.assertEqual(c4["slot"]["weight"], 1)

    def test_m01_n01_n02_linked_workspace_tracked_pane_and_strict_capacity_defaults(self) -> None:
        # [m-01] Linked Herdr worktree pane in workspace wWT1 (tracked via state) counts in workspaceLiveWorkers
        state = {
            "workspaceId": "wA",
            "leadPaneId": "wA:p1",
            "units": [
                {"id": "u01", "status": "running", "paneId": "wWT1:p1", "tabId": "wWT1:t1"},
                {"id": "u02", "status": "merged", "paneId": "wWT2:p1", "tabId": "wWT2:t1"},
            ],
            "ownedPanes": ["wWT3:p1"],
        }
        payload = [
            {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
            {"pane_id": "wWT1:p1", "workspace_id": "wWT1", "agent_status": "working"},
            {"pane_id": "wWT2:p1", "workspace_id": "wWT2", "agent_status": "idle"},
            {"pane_id": "wWT3:p1", "workspace_id": "wWT3", "agent_status": "working"},
            {"pane_id": "wB:p1", "workspace_id": "wB", "agent_status": "working"},
        ]
        probe = capacity_guard.probe_live_agents(state=state, runner=lambda _c, _t: (0, json.dumps(payload), ""))
        self.assertTrue(probe["ok"])
        self.assertEqual(probe["globalLiveAgents"], 5)
        # wWT1:p1, wWT2:p1, wWT3:p1 are all tracked -> 3 workspaceLiveWorkers (wB:p1 excluded, lead wA:p1 excluded)
        self.assertEqual(probe["workspaceLiveWorkers"], 3)
        self.assertEqual([r["paneId"] for r in probe["reapableMergedPanes"]], ["wWT2:p1"])

        # [N-02] load_capacity_defaults rejects null values and unknown keys with ValueError
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "routing.json"
            for bad_label, bad_defaults in (
                ("null_value", {"maxLiveWorkers": None}),
                ("unknown_key", {"maxWorkers": 2}),
                ("unknown_plus_valid", {"maxLiveWorkers": 2, "bogus": 1}),
            ):
                with self.subTest(case=bad_label):
                    cfg.write_text(json.dumps({"capacityDefaults": bad_defaults}), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        capacity_probes.load_capacity_defaults(cfg)

    def test_m01_round2_skip_capacity_check_no_false_reuse_audit_and_worktree_binding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            plan_path = _init_git_repo_with_plan(repo, extra_plan={"maxLiveWorkers": 1, "minAvailableMemMb": 128})
            plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
            plan_data["units"].append({
                "id": "u04", "title": "Extra", "role": "dev-back", "mode": "write",
                "dependsOn": [], "ownedPaths": ["src/**"],
                "readRoute": ["context/changes/2026-12-21-cap/spec.md"], "verifyCmds": ["true"],
            })
            plan_path.write_text(json.dumps(plan_data), encoding="utf-8")
            old_wt = root / "old-wt"
            brand_new_wt = root / "brand-new-wt"

            # 1) Dead pane wA:p2 while wA:p9 fills 1/1: claim-slot --skip-capacity-check must NOT reuse slot-dev-1,
            #    must allocate fresh slot-dev-2 without capacityChecked, set overrideAudited=True, and log override.
            state_dead = root / "dead" / "state.json"
            dec_dead = root / "dead" / "decisions.md"
            event_log.locked_state_update(
                state_dead,
                lambda _st: {
                    "workspaceId": "wA", "leadPaneId": "wA:p1", "maxLiveWorkers": 1,
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": "wA:p2", "tabId": "wA:t2",
                            "worktree": str(old_wt), "role": "dev-back", "kind": "agy",
                            "unitId": None, "status": "free", "capacityChecked": True,
                            "lastUnits": ["u01"], "lastModes": {"u01": "write"},
                        },
                    },
                },
                event_type="state.hydrate",
            )
            live_p9_only = [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p9", "workspace_id": "wA", "agent_status": "working"},
            ]
            c_dead = capacity_guard.claim_slot(
                state_dead, unit_id="u04", role="dev-back", kind="agy", mode="write",
                plan_path=plan_path, skip_capacity_check=True, decisions_path=dec_dead,
                agent_runner=lambda _c, _t: (0, json.dumps(live_p9_only), ""),
            )
            self.assertTrue(c_dead["ok"])
            self.assertFalse(c_dead["reused"])
            self.assertEqual(c_dead["slot"]["slotId"], "slot-dev-2")
            self.assertNotIn("capacityChecked", c_dead["slot"])
            self.assertTrue(c_dead["slot"]["overrideAudited"])
            self.assertIn("CAPACITY_OVERRIDE", dec_dead.read_text(encoding="utf-8"))
            ov_dead = [e for e in event_log.read_events(state_dead.parent / "events.jsonl") if e["type"] == "capacity.override"]
            self.assertEqual(len(ov_dead), 1)
            self.assertIs(ov_dead[0]["payload"]["reused"], False)

            # 2) Working pane wA:p2: claim-slot --skip-capacity-check must NOT reuse busy/working wA:p2
            state_work = root / "working" / "state.json"
            dec_work = root / "working" / "decisions.md"
            event_log.locked_state_update(
                state_work,
                lambda _st: {
                    "workspaceId": "wA", "leadPaneId": "wA:p1", "maxLiveWorkers": 1,
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": "wA:p2", "tabId": "wA:t2",
                            "worktree": str(old_wt), "role": "dev-back", "kind": "agy",
                            "unitId": None, "status": "free", "capacityChecked": True,
                            "lastUnits": ["u01"], "lastModes": {"u01": "write"},
                        },
                    },
                },
                event_type="state.hydrate",
            )
            live_working = [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "working"},
            ]
            c_work = capacity_guard.claim_slot(
                state_work, unit_id="u04", role="dev-back", kind="agy", mode="write",
                plan_path=plan_path, skip_capacity_check=True, decisions_path=dec_work,
                agent_runner=lambda _c, _t: (0, json.dumps(live_working), ""),
            )
            self.assertFalse(c_work["ok"])
            self.assertEqual(c_work["code"], "SLOTS_EXHAUSTED")

            # 3) Live idle pane wA:p2 reused with --skip-capacity-check MUST clear capacityChecked,
            #    set overrideAudited=True, and log CAPACITY_OVERRIDE + capacity.override(reused=True)
            live_idle = [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "idle"},
            ]
            c_reuse = capacity_guard.claim_slot(
                state_work, unit_id="u04", role="dev-back", kind="agy", mode="write",
                plan_path=plan_path, skip_capacity_check=True, decisions_path=dec_work,
                agent_runner=lambda _c, _t: (0, json.dumps(live_idle), ""),
            )
            self.assertTrue(c_reuse["ok"])
            self.assertTrue(c_reuse["reused"])
            self.assertEqual(c_reuse["slot"]["slotId"], "slot-dev-1")
            self.assertNotIn("capacityChecked", c_reuse["slot"])
            self.assertTrue(c_reuse["slot"]["overrideAudited"])
            self.assertIn("CAPACITY_OVERRIDE", dec_work.read_text(encoding="utf-8"))
            ov_reuse = [e for e in event_log.read_events(state_work.parent / "events.jsonl") if e["type"] == "capacity.override"]
            self.assertEqual(len(ov_reuse), 1)
            self.assertIs(ov_reuse[0]["payload"]["reused"], True)

            # 4) Failed live probe with --skip-capacity-check must NOT falsely reuse unverified pane wA:p2
            state_fail = root / "probe_fail" / "state.json"
            dec_fail = root / "probe_fail" / "decisions.md"
            event_log.locked_state_update(
                state_fail,
                lambda _st: {
                    "workspaceId": "wA", "leadPaneId": "wA:p1", "maxLiveWorkers": 1,
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": "wA:p2", "tabId": "wA:t2",
                            "worktree": str(old_wt), "role": "dev-back", "kind": "agy",
                            "unitId": None, "status": "free", "capacityChecked": True,
                            "lastUnits": ["u01"], "lastModes": {"u01": "write"},
                        },
                    },
                },
                event_type="state.hydrate",
            )
            c_pfail = capacity_guard.claim_slot(
                state_fail, unit_id="u04", role="dev-back", kind="agy", mode="write",
                plan_path=plan_path, skip_capacity_check=True, decisions_path=dec_fail,
                agent_runner=lambda _c, _t: (1, "", "herdr unavailable"),
            )
            self.assertTrue(c_pfail["ok"])
            self.assertFalse(c_pfail["reused"])
            self.assertEqual(c_pfail["slot"]["slotId"], "slot-dev-2")
            self.assertTrue(c_pfail["slot"]["overrideAudited"])

            # 5) init-worktree for brand-new-wt when busy slot is bound to old-wt (even with capacityChecked=True)
            #    MUST NOT bypass capacity check, and --retarget onto non-existent old-wt MUST return RETARGET_NOT_FOUND
            bin_dir = root / "bin"
            _write_fake_herdr(bin_dir, live_p9_only)
            env = {
                **os.environ,
                "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                "HERDR_WORKSPACE_ID": "wA",
                "HERDR_PANE_ID": "wA:p1",
            }
            state_wt = root / "wt_bind" / "state.json"
            dec_wt = root / "wt_bind" / "decisions.md"
            event_log.locked_state_update(
                state_wt,
                lambda _st: {
                    "workspaceId": "wA", "leadPaneId": "wA:p1", "maxLiveWorkers": 1,
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": "wA:p2", "tabId": "wA:t2",
                            "worktree": str(old_wt), "role": "dev-back", "kind": "agy",
                            "unitId": "u04", "status": "busy", "capacityChecked": True,
                            "lastUnits": ["u04"], "lastModes": {"u04": "write"},
                        },
                    },
                },
                event_type="state.hydrate",
            )
            iw_diff = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u04", "--worktree", str(brand_new_wt),
                    "--branch", "feat/u04-brand-new", "--no-sandbox",
                    "--state", str(state_wt), "--decisions", str(dec_wt),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(iw_diff.returncode, 2, iw_diff.stdout + iw_diff.stderr)
            self.assertEqual(json.loads(iw_diff.stdout)["code"], "WORKER_LIMIT_EXCEEDED")
            self.assertFalse(brand_new_wt.exists())

            iw_ret = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u04", "--worktree", str(old_wt),
                    "--branch", "feat/u04-retarget", "--no-sandbox", "--retarget",
                    "--state", str(state_wt), "--decisions", str(dec_wt),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(iw_ret.returncode, 2, iw_ret.stdout + iw_ret.stderr)
            self.assertEqual(json.loads(iw_ret.stdout)["code"], "RETARGET_NOT_FOUND")
            self.assertFalse(old_wt.exists())

    def test_slot_role_compatible_rejects_null_last_units_and_empty_dev_slots(self) -> None:
        state = {"units": [{"id": "u01", "role": "dev-back", "mode": "write", "dependsOn": []}]}
        plan = {"units": [{"id": "u02", "role": "rev", "mode": "readonly", "dependsOn": ["u01"]}]}
        for label, bad_slot in (
            ("dev_lastUnits_null", {"slotId": "slot-dev-1", "lastUnits": None, "lastModes": {"u99": "readonly"}}),
            ("gate_lastUnits_null", {"slotId": "slot-gate-1", "lastUnits": None, "lastModes": {"u99": "readonly"}}),
            ("dev_missing_history", {"slotId": "slot-dev-1"}),
            ("dev_empty_history", {"slotId": "slot-dev-1", "lastUnits": [], "lastModes": {}}),
        ):
            with self.subTest(case=label):
                self.assertFalse(capacity_guard._slot_role_compatible(
                    bad_slot, unit_id="u02", role="rev", state=state, plan=plan,
                ))

    def test_reapable_panes_present_blocks_skip_capacity_check_until_force_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            plan_path = _init_git_repo_with_plan(repo, extra_plan={"maxLiveWorkers": 1, "minAvailableMemMb": 128})
            state_path = repo / ".orchestrator" / "state.json"
            decisions_path = repo / ".orchestrator" / "decisions.md"
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA", "leadPaneId": "wA:p1", "maxLiveWorkers": 1,
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "status": "merged", "paneId": "wA:p2", "tabId": "wA:t2", "worktree": str(root / "wt-old")},
                        {"id": "u02", "role": "qa", "mode": "readonly", "dependsOn": ["u01"], "status": "pending"},
                    ],
                },
                event_type="state.hydrate",
            )
            bin_dir = root / "bin"
            live_reapable = [
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "tab_id": "wA:t2", "agent_status": "idle"},
            ]
            _write_fake_herdr(bin_dir, live_reapable)
            env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", "HERDR_WORKSPACE_ID": "wA", "HERDR_PANE_ID": "wA:p1"}

            # 1) claim-slot --skip-capacity-check without --force-override -> REAPABLE_PANES_PRESENT (exit 2)
            cs_deny = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state_path), "--plan", str(plan_path),
                    "--unit", "u02", "--role", "qa", "--kind", "agy", "--mode", "readonly",
                    "--skip-capacity-check", "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(cs_deny.returncode, 2, cs_deny.stdout + cs_deny.stderr)
            cs_deny_out = json.loads(cs_deny.stdout)
            self.assertEqual(cs_deny_out["code"], "REAPABLE_PANES_PRESENT")
            self.assertEqual([p["paneId"] for p in cs_deny_out["reapableMergedPanes"]], ["wA:p2"])
            self.assertIn("--force-override", cs_deny_out["reason"])
            self.assertFalse(decisions_path.exists())

            # 2) init-worktree --skip-capacity-check without --force-override -> REAPABLE_PANES_PRESENT (exit 2)
            wt_new = root / "wt-u02"
            iw_deny = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u02", "--worktree", str(wt_new),
                    "--branch", "feat/u02", "--no-sandbox", "--skip-capacity-check",
                    "--state", str(state_path), "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(iw_deny.returncode, 2, iw_deny.stdout + iw_deny.stderr)
            iw_deny_out = json.loads(iw_deny.stdout)
            self.assertEqual(iw_deny_out["code"], "REAPABLE_PANES_PRESENT")
            self.assertEqual([p["paneId"] for p in iw_deny_out["reapableMergedPanes"]], ["wA:p2"])
            self.assertFalse(wt_new.exists())

            # 3) init-worktree --skip-capacity-check --force-override succeeds and logs forceOverride + reapableCount
            iw_force = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "init-worktree",
                    "--plan", str(plan_path), "--unit", "u02", "--worktree", str(wt_new),
                    "--branch", "feat/u02", "--no-sandbox", "--skip-capacity-check", "--force-override",
                    "--state", str(state_path), "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(iw_force.returncode, 0, iw_force.stdout + iw_force.stderr)
            dec_text = decisions_path.read_text(encoding="utf-8")
            self.assertIn("CAPACITY_OVERRIDE", dec_text)
            self.assertIn('"forceOverride": true', dec_text)
            self.assertIn('"reapableCount": 1', dec_text)
            ov_events = [e for e in event_log.read_events(state_path.parent / "events.jsonl") if e["type"] == "capacity.override"]
            self.assertEqual(ov_events[-1]["payload"]["forceOverride"], True)
            self.assertEqual(ov_events[-1]["payload"]["reapableCount"], 1)

            # 4) claim-slot --skip-capacity-check --force-override succeeds and logs forceOverride + reapableCount
            cs_force = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "claim-slot",
                    "--state", str(state_path), "--plan", str(plan_path),
                    "--unit", "u02", "--role", "qa", "--kind", "agy", "--mode", "readonly",
                    "--skip-capacity-check", "--force-override", "--decisions", str(decisions_path),
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(cs_force.returncode, 0, cs_force.stdout + cs_force.stderr)
            ov_events2 = [e for e in event_log.read_events(state_path.parent / "events.jsonl") if e["type"] == "capacity.override"]
            self.assertEqual(len(ov_events2), 2)
            self.assertEqual(ov_events2[-1]["payload"]["forceOverride"], True)
            self.assertEqual(ov_events2[-1]["payload"]["reapableCount"], 1)

    def test_hibernated_slot_zero_weight_excluded_from_reapable_and_preserves_role_independence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            mem_ok = self._mem_file(root, 2400)
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA", "leadPaneId": "wA:p1", "maxLiveWorkers": 1,
                    "ownedPanes": ["wA:p2"],
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "status": "merged", "paneId": "wA:p2", "tabId": "wA:t2", "worktree": str(root / "wt-1")},
                        {"id": "u02", "role": "dev-front", "mode": "write", "dependsOn": ["u01"], "status": "pending"},
                        {"id": "u03", "role": "rev", "mode": "readonly", "dependsOn": ["u02"], "status": "pending"},
                    ],
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": None, "tabId": None, "worktree": str(root / "wt-1"),
                            "role": "dev-back", "kind": "agy", "unitId": "u01", "status": "hibernated", "weight": 2,
                            "sessionId": "352551f9-4463-40f5-a213-dfcd2f9e6aea",
                            "lastUnits": ["u01"], "lastModes": {"u01": "write"}, "lastReleasedAt": "2026-12-21T16:00:00Z",
                        },
                    },
                    "hibernatedSessions": {
                        "u01": {"unitId": "u01", "slotId": "slot-dev-1", "closedPaneId": "wA:p2", "sessionId": "352551f9-4463-40f5-a213-dfcd2f9e6aea"},
                    },
                },
                event_type="state.hydrate",
            )
            st = json.loads(state_path.read_text(encoding="utf-8"))
            # 1) Offline probe excludes hibernated slot/unit from reapableMergedPanes & gives 0 offline weight.
            off_probe = capacity_guard.probe_live_agents(state=st, offline=True)
            self.assertEqual(off_probe["workspaceLiveWorkers"], 0)
            self.assertEqual(off_probe["reapableMergedPanes"], [])
            # Live probe when hibernated pane wA:p2 is genuinely closed (absent/exited) reports empty reapableMergedPanes.
            closed_probe = capacity_guard.probe_live_agents(
                state=st,
                runner=lambda _c, _t: (0, json.dumps([
                    {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                    {"pane_id": "wA:p2", "workspace_id": "wA", "agent_status": "exited"},
                ]), ""),
            )
            self.assertEqual(closed_probe["reapableMergedPanes"], [])
            # [F-01] Regression: if hibernated pane wA:p2 was NEVER closed and is still alive+idle in Herdr,
            # live probe MUST keep it in reapableMergedPanes and block unforced --skip-capacity-check!
            unclosed_runner = lambda _c, _t: (0, json.dumps([
                {"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"},
                {"pane_id": "wA:p2", "workspace_id": "wA", "tab_id": "wA:t2", "agent_status": "idle"},
            ]), "")
            unclosed_probe = capacity_guard.probe_live_agents(state=st, runner=unclosed_runner)
            self.assertEqual([r["paneId"] for r in unclosed_probe["reapableMergedPanes"]], ["wA:p2"])
            unclosed_claim = capacity_guard.claim_slot(
                state_path, unit_id="u02", role="dev-front", kind="agy", mode="write",
                max_slots=1, skip_capacity_check=True, agent_runner=unclosed_runner,
                platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertFalse(unclosed_claim["ok"])
            self.assertEqual(unclosed_claim["code"], "REAPABLE_PANES_PRESENT")
            self.assertEqual([r["paneId"] for r in unclosed_claim["reapableMergedPanes"]], ["wA:p2"])
            unclosed_iw = capacity_guard.enforce_init_worktree_capacity(
                argparse.Namespace(
                    plan=str(root / "plan.json"), unit="u02", worktree=str(root / "wt-new"),
                    branch="feat/u02", state=str(state_path), decisions=str(root / "decisions.md"),
                    retarget=False, skip_capacity_check=True, force_override=False, strict_mem=False, offline=False,
                ),
                agent_runner=unclosed_runner,
            )
            self.assertFalse(unclosed_iw["ok"])
            self.assertEqual(unclosed_iw["code"], "REAPABLE_PANES_PRESENT")
            self.assertEqual([r["paneId"] for r in unclosed_iw["reapableMergedPanes"]], ["wA:p2"])

            # 2) Hibernated slot has 0 active capacity weight & is NEVER claimed as live warm pane (allocates slot-dev-2!)
            live_lead_only = [{"pane_id": "wA:p1", "workspace_id": "wA", "agent_status": "idle"}]
            c_new = capacity_guard.claim_slot(
                state_path, unit_id="u02", role="dev-front", kind="agy", mode="write",
                max_slots=1, agent_runner=lambda _c, _t: (0, json.dumps(live_lead_only), ""),
                platform_name="linux", meminfo_path=mem_ok,
            )
            self.assertTrue(c_new["ok"])
            self.assertFalse(c_new["reused"])
            self.assertEqual(c_new["slot"]["slotId"], "slot-dev-2")
            # Hibernated slot-dev-1 still has paneId=None (not resurrected by backfill_slot_coords!)
            st_after = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertIsNone(st_after["slots"]["slot-dev-1"]["paneId"])
            self.assertEqual(st_after["slots"]["slot-dev-1"]["status"], "hibernated")

            # 3) Transitive role independence preserved on hibernated slot-dev-1 (u01 -> u02 -> u03 rev)
            self.assertFalse(capacity_guard._slot_role_compatible(
                st_after["slots"]["slot-dev-1"], unit_id="u03", role="rev", state=st_after, plan={},
            ))


if __name__ == "__main__":
    unittest.main()
