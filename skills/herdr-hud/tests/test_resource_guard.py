"""Adversarial tests for resource_guard, ResourcesConfig validation, watchdog OOM/WIP alerts, and 6-predicate auto-reaper."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from herdr_hud.ansi import strip_ansi
from herdr_hud.cli import main as cli_main
from herdr_hud.config import HudConfigurationError, default_config_path, load_config
from herdr_hud.herdr_client import HerdrCommandError, PaneRect
from herdr_hud.resource_guard import (
    _index_slot_panes,
    attach_reap_history,
    evaluate_resources,
    find_reapable_panes,
    probe_memory_mb,
    probe_process_rss_summary,
    reap_merged_panes,
    render_resource_badge,
)
from herdr_hud.resource_view import (
    compute_live_resource_summary,
    count_hibernated_sessions,
    render_live_resource_badges,
)
from herdr_hud.watchdog import MarathonWatchdog


def _empty_rss() -> list[dict[str, Any]]:
    return []


class _StubResourceHerdr:
    def __init__(self) -> None:
        self.workspaces: list[dict[str, Any]] = [{"workspace_id": "w9"}]
        self.agents: list[dict[str, Any]] = []
        self.closed_panes: list[str] = []
        self.fail_close_panes: set[str] = set()
        self.prompts: list[tuple[str, str]] = []
        self.pane_detections: dict[str, str] = {}

    def snapshot(self) -> Mapping[str, Any]:
        live_agents = [a for a in self.agents if a.get("pane_id") not in self.closed_panes]
        return {
            "workspaces": list(self.workspaces),
            "panes": [{"pane_id": a["pane_id"], "workspace_id": a.get("workspace_id", "w9"), "revision": 1} for a in live_agents],
            "agents": live_agents,
        }

    def pane_rect(self, pane_id: str) -> PaneRect:
        return PaneRect(120, 40)

    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]:
        return {}

    def pane_read_visible(self, pane_id: str) -> str:
        return ""

    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str:
        return ""

    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str:
        return self.pane_detections.get(pane_id, "")

    def agent_prompt(self, target: str, message: str) -> None:
        self.prompts.append((target, message))

    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str:
        return "w9:p99"

    def swap_panes(self, source_pane: str, target_pane: str) -> None:
        pass

    def rename_pane(self, pane_id: str, label: str) -> None:
        pass

    def run_in_pane(self, pane_id: str, command: str) -> None:
        pass

    def close_pane(self, pane_id: str) -> None:
        if pane_id in self.fail_close_panes:
            raise HerdrCommandError(["pane", "close", pane_id], 1, "simulated close failure")
        self.closed_panes.append(pane_id)

    def close_tab(self, tab_id: str) -> None:
        pass

    def report_workspace_metadata(self, workspace_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = ()) -> None:
        pass

    def report_pane_metadata(
        self, pane_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None, clear_state_labels: bool = False,
    ) -> None:
        pass


class ResourcesConfigValidationTest(unittest.TestCase):
    def test_defaults_loaded_and_all_fields_fail_closed(self) -> None:
        cfg = load_config()
        self.assertEqual(cfg.resources.max_live_workers, 3)
        self.assertEqual(cfg.resources.max_global_agents, 6)
        self.assertEqual(cfg.resources.min_available_mem_mb, 1200)
        self.assertTrue(cfg.resources.auto_reap_merged)
        self.assertEqual(cfg.resources.reap_merged_after_sec, 60)
        self.assertEqual(cfg.resources.ps_probe_timeout_sec, 1.0)

        base_raw = json.loads(default_config_path().read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            # Missing entire resources section fails closed
            missing_sec = json.loads(json.dumps(base_raw))
            del missing_sec["resources"]
            p = Path(tmp) / "missing.json"
            p.write_text(json.dumps(missing_sec), encoding="utf-8")
            with self.assertRaises(HudConfigurationError) as ctx:
                load_config(p)
            self.assertEqual(ctx.exception.code, "CONFIG_MISSING_SECTION")

            bad_cases = (
                ("max_live_workers", 0, "CONFIG_OUT_OF_RANGE"),
                ("max_live_workers", 33, "CONFIG_OUT_OF_RANGE"),
                ("max_live_workers", True, "CONFIG_INVALID_TYPE"),
                ("max_live_workers", 2.5, "CONFIG_INVALID_TYPE"),
                ("max_global_agents", 0, "CONFIG_OUT_OF_RANGE"),
                ("max_global_agents", 65, "CONFIG_OUT_OF_RANGE"),
                ("max_global_agents", "6", "CONFIG_INVALID_TYPE"),
                ("min_available_mem_mb", 127, "CONFIG_OUT_OF_RANGE"),
                ("min_available_mem_mb", 65537, "CONFIG_OUT_OF_RANGE"),
                ("min_available_mem_mb", False, "CONFIG_INVALID_TYPE"),
                ("auto_reap_merged", 1, "CONFIG_INVALID_TYPE"),
                ("auto_reap_merged", "true", "CONFIG_INVALID_TYPE"),
                ("reap_merged_after_sec", 9, "CONFIG_OUT_OF_RANGE"),
                ("reap_merged_after_sec", 3601, "CONFIG_OUT_OF_RANGE"),
                ("reap_merged_after_sec", True, "CONFIG_INVALID_TYPE"),
                ("ps_probe_timeout_sec", 0.19, "CONFIG_OUT_OF_RANGE"),
                ("ps_probe_timeout_sec", 5.1, "CONFIG_OUT_OF_RANGE"),
                ("ps_probe_timeout_sec", True, "CONFIG_INVALID_TYPE"),
                ("ps_probe_timeout_sec", "1.0", "CONFIG_INVALID_TYPE"),
            )
            for key, bad_val, expected_code in bad_cases:
                with self.subTest(key=key, bad_val=bad_val):
                    mutated = json.loads(json.dumps(base_raw))
                    mutated["resources"][key] = bad_val
                    cfg_path = Path(tmp) / f"bad_{key}_{type(bad_val).__name__}.json"
                    cfg_path.write_text(json.dumps(mutated), encoding="utf-8")
                    with self.assertRaises(HudConfigurationError) as err_ctx:
                        load_config(cfg_path)
                    self.assertEqual(err_ctx.exception.code, expected_code)


class MemoryAndRssProbeTest(unittest.TestCase):
    def test_linux_proc_meminfo_parsing_and_malformed_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meminfo = Path(tmp) / "meminfo"
            meminfo.write_text(
                "MemTotal:       16384000 kB\n"
                "MemFree:         2048000 kB\n"
                "MemAvailable:    4096500 kB\n"
                "MalformedLineWithoutColon\n"
                "BrokenNum:      notanint kB\n"
                "SwapTotal:       8192000 kB\n"
                "SwapFree:        6144000 kB\n",
                encoding="utf-8",
            )
            res = probe_memory_mb(proc_meminfo=meminfo, platform="linux")
            self.assertEqual(res, {
                "available_mb": 4000,
                "total_mb": 16000,
                "swap_free_mb": 6000,
                "swap_total_mb": 8000,
                "source": "proc_meminfo",
            })

            # Missing MemAvailable -> fail soft to unavailable
            meminfo.write_text("MemTotal: 8192000 kB\n", encoding="utf-8")
            res_missing = probe_memory_mb(proc_meminfo=meminfo, platform="linux")
            self.assertEqual(res_missing["source"], "unavailable")
            self.assertIsNone(res_missing["available_mb"])

            # Nonexistent file -> fail soft to unavailable
            res_no_file = probe_memory_mb(proc_meminfo=Path(tmp) / "nope", platform="linux")
            self.assertEqual(res_no_file["source"], "unavailable")
            self.assertIsNone(res_no_file["available_mb"])

    def test_macos_vm_stat_and_unsupported_os_fallback(self) -> None:
        vm_out = (
            "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages free:                               10240.\n"
            "Pages active:                             50000.\n"
            "Pages inactive:                           20480.\n"
            "Pages speculative:                         1000.\n"
            "Pages purgeable:                           2048.\n"
        )
        seen_cmds: list[tuple[list[str], bool]] = []

        def _fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
            seen_cmds.append((list(cmd), bool(kw.get("shell", False))))
            if cmd[0] == "vm_stat":
                return subprocess.CompletedProcess(cmd, 0, stdout=vm_out, stderr="")
            if cmd[0] == "sysctl":
                return subprocess.CompletedProcess(cmd, 0, stdout="17179869184\n", stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="err")

        with mock.patch("herdr_hud.resource_guard.subprocess.run", side_effect=_fake_run):
            res = probe_memory_mb(timeout_sec=0.8, platform="darwin")
        # (10240 + 20480 + 2048) * 16384 // 1048576 = 512 MiB
        self.assertEqual(res["available_mb"], 512)
        self.assertEqual(res["total_mb"], 16384)
        self.assertEqual(res["source"], "vm_stat")
        self.assertEqual(seen_cmds, [(["vm_stat"], False), (["sysctl", "-n", "hw.memsize"], False)])

        # Timeout on vm_stat -> fail soft to unavailable
        with mock.patch("herdr_hud.resource_guard.subprocess.run", side_effect=subprocess.TimeoutExpired(["vm_stat"], 0.5)):
            self.assertEqual(probe_memory_mb(platform="darwin")["source"], "unavailable")

        # Unsupported platform -> unavailable
        self.assertEqual(probe_memory_mb(platform="win32")["source"], "unavailable")

    def test_ps_rss_summary_uses_strict_secret_safe_argv_and_aggregates_top_5(self) -> None:
        ps_stdout = (
            "  PID  PPID    RSS COMM\n"
            "  101     1 524288 node\n"
            "  102   101 262144 node\n"
            "  103     1 307200 /usr/bin/python3\n"
            "  104     1 204800 claude\n"
            "  105     1 102400 agy\n"
            "  106     1  51200 git\n"
            "  107     1  10240 bash\n"
            "  bad  line   here ignored\n"
        )
        captured: dict[str, Any] = {}

        def _fake_ps(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
            captured["cmd"] = list(cmd)
            captured["shell"] = kw.get("shell", False)
            captured["timeout"] = kw.get("timeout")
            return subprocess.CompletedProcess(cmd, 0, stdout=ps_stdout, stderr="")

        with mock.patch("herdr_hud.resource_guard.subprocess.run", side_effect=_fake_ps):
            summary = probe_process_rss_summary(timeout_sec=1.5)

        # Strict secret-safe argv: NEVER args, cmd, command, aux
        self.assertEqual(captured["cmd"], ["ps", "-eo", "pid,ppid,rss,comm"])
        self.assertFalse(captured["shell"])
        self.assertEqual(captured["timeout"], 1.5)
        joined = " ".join(captured["cmd"]).lower()
        for forbidden in ("args", "cmd", "command", "aux", "-ef"):
            self.assertNotIn(forbidden, joined)

        self.assertEqual(len(summary), 5)
        self.assertEqual(summary[0], {"comm": "node", "count": 2, "rss_mb": 768.0})
        self.assertEqual(summary[1], {"comm": "python3", "count": 1, "rss_mb": 300.0})
        self.assertEqual(summary[2], {"comm": "claude", "count": 1, "rss_mb": 200.0})
        self.assertEqual(summary[3], {"comm": "agy", "count": 1, "rss_mb": 100.0})
        self.assertEqual(summary[4], {"comm": "git", "count": 1, "rss_mb": 50.0})

        # Failure / timeout returns [] cleanly
        with mock.patch("herdr_hud.resource_guard.subprocess.run", side_effect=OSError("no ps")):
            self.assertEqual(probe_process_rss_summary(), [])


class SixPredicateReaperAndWatchdogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()

    def test_all_six_safety_predicates_matrix(self) -> None:
        # Build a hostile snapshot containing every protected / ineligible category + 1 eligible merged idle pane
        snapshot = {
            "workspaces": [{"workspace_id": "w9"}],
            "agents": [
                {"pane_id": "w9:lead", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:hud", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:wd", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:otlp", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:working", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:blocked", "workspace_id": "w9", "agent_status": "blocked"},
                {"pane_id": "w9:unmapped", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:running-u", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:reused-u", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:busy-slot", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:free-slot", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:reap-ok", "workspace_id": "w9", "agent_status": "done"},
            ],
        }
        orch_state = {
            "watchdogPaneId": "w9:wd",
            "otlpPaneId": "w9:otlp",
            "units": [
                # Even if infrastructure panes somehow appeared in units as merged, predicate 1 protects them
                {"id": "u-lead", "status": "merged", "paneId": "w9:lead"},
                {"id": "u-hud", "status": "merged", "paneId": "w9:hud"},
                {"id": "u-wd", "status": "merged", "paneId": "w9:wd"},
                {"id": "u-otlp", "status": "merged", "paneId": "w9:otlp"},
                # Predicate 2: active agent statuses
                {"id": "u-work", "status": "merged", "paneId": "w9:working"},
                {"id": "u-blk", "status": "merged", "paneId": "w9:blocked"},
                # Predicate 3: non-terminal unit & reused pane with mixed merged+running units
                {"id": "u-run", "status": "running", "paneId": "w9:running-u"},
                {"id": "u-old", "status": "merged", "paneId": "w9:reused-u"},
                {"id": "u-new", "status": "running", "paneId": "w9:reused-u"},
                # Predicate 4: busy slot & free slot
                {"id": "u-busy", "status": "merged", "paneId": "w9:busy-slot"},
                {"id": "u-free", "status": "merged", "paneId": "w9:free-slot"},
                # Eligible!
                {"id": "u-ok", "status": "merged", "paneId": "w9:reap-ok"},
            ],
            "slots": {
                "slot-1": {"slotId": "slot-1", "paneId": "w9:busy-slot", "status": "busy"},
                "slot-2": {"slotId": "slot-2", "paneId": "w9:free-slot", "status": "free"},
            },
        }

        # Under healthy memory (3000 MB >= 1200 MB): ONLY w9:reap-ok is eligible (free slot stays warm!)
        healthy_cands = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w9:lead", hud_pane_id="w9:hud",
            available_mb=3000, min_available_mem_mb=1200,
        )
        self.assertEqual([c["pane_id"] for c in healthy_cands], ["w9:reap-ok"])
        self.assertEqual(healthy_cands[0]["reason"], "merged_idle")

        # Under emergency low memory (800 MB < 1200 MB): w9:free-slot ALSO becomes eligible, busy-slot stays protected!
        low_mem_cands = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w9:lead", hud_pane_id="w9:hud",
            available_mb=800, min_available_mem_mb=1200,
        )
        self.assertEqual([c["pane_id"] for c in low_mem_cands], ["w9:free-slot", "w9:reap-ok"])
        self.assertEqual(low_mem_cands[0]["reason"], "low_memory_free_slot")

    def test_grace_period_reset_on_status_flip_no_reap_flag_error_isolation_and_history_cap(self) -> None:
        herdr = _StubResourceHerdr()
        herdr.agents = [
            {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "idle"},
            {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "idle"},
            {"pane_id": "w9:p3", "workspace_id": "w9", "agent_status": "idle"},
        ]
        orch_state = {
            "units": [
                {"id": "u02", "status": "merged", "paneId": "w9:p2"},
                {"id": "u03", "status": "failed", "paneId": "w9:p3"},
            ],
        }
        eligible: dict[str, float] = {}

        # Tick 0 (t=1000): starts timers, nothing reaped yet
        closed, hist, cnt = reap_merged_panes(
            herdr, herdr.snapshot(), orch_state, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1000.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
        )
        self.assertEqual(closed, [])
        self.assertEqual(eligible, {"w9:p2": 1000.0, "w9:p3": 1000.0})

        # Tick 1 (t=1040): w9:p2 flips to working -> its timer MUST reset immediately!
        herdr.agents[1]["agent_status"] = "working"
        closed, hist, cnt = reap_merged_panes(
            herdr, herdr.snapshot(), orch_state, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1040.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
        )
        self.assertEqual(closed, [])
        self.assertNotIn("w9:p2", eligible)
        self.assertEqual(eligible["w9:p3"], 1000.0)

        # Tick 2 (t=1050): w9:p2 returns to idle -> starts fresh timer at 1050.0
        herdr.agents[1]["agent_status"] = "idle"
        reap_merged_panes(
            herdr, herdr.snapshot(), orch_state, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1050.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
        )
        self.assertEqual(eligible["w9:p2"], 1050.0)

        # Predicate 6: auto_reap_merged=False at t=1070 -> NEVER closes even though w9:p3 exceeded 60s
        closed, hist, cnt = reap_merged_panes(
            herdr, herdr.snapshot(), orch_state, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1070.0, auto_reap_merged=False, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
        )
        self.assertEqual(closed, [])
        self.assertEqual(herdr.closed_panes, [])

        # Enable reaping at t=1070: w9:p3 is past 60s (1070-1000=70), w9:p2 only 20s -> only w9:p3 closes!
        # Also seed 20 prior entries to verify bounded history cap (max 20) while count increments to 21.
        prior_20 = [{"pane_id": f"w9:old{i}", "unit_id": f"old{i}", "reason": "merged_idle", "reaped_at": float(i)} for i in range(20)]
        closed, hist, cnt = reap_merged_panes(
            herdr, herdr.snapshot(), orch_state, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1070.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
            prev_reaped=prior_20, prev_reaped_count=20,
        )
        self.assertEqual(closed, ["w9:p3"])
        self.assertEqual(herdr.closed_panes, ["w9:p3"])
        self.assertEqual(len(hist), 20)
        self.assertEqual(hist[-1]["pane_id"], "w9:p3")
        self.assertEqual(cnt, 21)

        # HerdrCommandError on close_pane is caught cleanly without raising
        herdr.fail_close_panes.add("w9:p2")
        closed_err, hist_err, cnt_err = reap_merged_panes(
            herdr, herdr.snapshot(), orch_state, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1120.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
            prev_reaped=hist, prev_reaped_count=cnt,
        )
        self.assertEqual(closed_err, [])
        self.assertEqual(len(hist_err), 20)
        self.assertEqual(cnt_err, 21)
        self.assertIn("w9:p2", eligible)

    def _setup_env(self, root: Path, units: list[dict[str, Any]], *, extra_orch: dict[str, Any] | None = None) -> Path:
        sdir = root / "session"
        sdir.mkdir(exist_ok=True)
        orch = root / ".orchestrator"
        orch.mkdir(exist_ok=True)
        (sdir / "session.json").write_text(
            json.dumps({"workspace_id": "w9", "lead_pane_id": "w9:p1", "hud_pane_id": "w9:hud", "project_dir": str(root)}),
            encoding="utf-8",
        )
        state = {"units": units, **(extra_orch or {})}
        (orch / "state.json").write_text(json.dumps(state), encoding="utf-8")
        return sdir

    def test_watchdog_low_memory_and_worker_limit_alerts_wake_lead_with_cooldown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = self._setup_env(root, [{"id": "u01", "status": "running", "paneId": "w9:p2"}])
            herdr = _StubResourceHerdr()
            herdr.agents = [
                {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "working"},
            ]
            mem_box = [{"available_mb": 750, "total_mb": 8192, "swap_free_mb": 500, "swap_total_mb": 4096, "source": "stub"}]
            now = [1000.0]
            dog = MarathonWatchdog(
                cfg=self.cfg, herdr=herdr, session_dir=sdir, clock=lambda: now[0],
                git_fingerprint_fn=lambda _: "fp",
                mem_probe_fn=lambda: mem_box[0],
                rss_probe_fn=lambda: [{"comm": "node", "count": 3, "rss_mb": 900.0}],
            )

            # Tick 1: low_memory -> wakes idle Lead & persists payload + top_comms
            r1 = dog.step()
            self.assertEqual(r1, {"done": False, "action": "low_memory"})
            self.assertEqual(len(herdr.prompts), 1)
            self.assertIn("750MB", herdr.prompts[0][1])
            wd1 = json.loads((sdir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd1["status"], "low_memory")
            self.assertEqual(wd1["available_mb"], 750)
            self.assertEqual(wd1["top_comms"], [{"comm": "node", "count": 3, "rss_mb": 900.0}])
            self.assertTrue(wd1["woke"])

            # Tick 2 inside wake_cooldown_sec -> does NOT double-wake Lead
            now[0] += 30.0
            r2 = dog.step()
            self.assertEqual(r2, {"done": False, "action": "low_memory"})
            self.assertEqual(len(herdr.prompts), 1)

            # Memory recovers, but 4 live workers > max_live_workers (3) -> worker_limit_exceeded!
            mem_box[0] = {"available_mb": 4000, "total_mb": 8192, "swap_free_mb": 4000, "swap_total_mb": 4096, "source": "stub"}
            herdr.agents.extend([
                {"pane_id": "w9:p3", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p4", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p5", "workspace_id": "w9", "agent_status": "working"},
            ])
            now[0] += self.cfg.watchdog.wake_cooldown_sec + 5.0
            r3 = dog.step()
            self.assertEqual(r3, {"done": False, "action": "worker_limit_exceeded"})
            self.assertEqual(len(herdr.prompts), 2)
            self.assertIn("4/3", herdr.prompts[1][1])
            wd3 = json.loads((sdir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd3["status"], "worker_limit_exceeded")
            self.assertEqual(wd3["live_workers"], 4)
            self.assertEqual(wd3["max_live_workers"], 3)

    def test_watchdog_reaping_clears_wip_pressure_and_persists_reaped_panes_across_ticks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = self._setup_env(root, [
                {"id": "u01", "status": "running", "paneId": "w9:p2"},
                {"id": "u02", "status": "running", "paneId": "w9:p3"},
                {"id": "u03", "status": "running", "paneId": "w9:p4"},
                {"id": "u04", "status": "merged", "paneId": "w9:p5"},
            ])
            herdr = _StubResourceHerdr()
            herdr.agents = [
                {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p3", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p4", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p5", "workspace_id": "w9", "agent_status": "idle"},
            ]
            now = [2000.0]
            dog = MarathonWatchdog(
                cfg=self.cfg, herdr=herdr, session_dir=sdir, clock=lambda: now[0],
                git_fingerprint_fn=lambda _: "fp",
                reap_after_override=30,
                mem_probe_fn=lambda: {"available_mb": 4096, "swap_free_mb": 4096, "source": "stub"},
                rss_probe_fn=_empty_rss,
            )

            # Tick 1 (t=2000): w9:p5 starts grace timer, 4 live workers > 3 -> worker_limit_exceeded
            self.assertEqual(dog.step()["action"], "worker_limit_exceeded")
            self.assertEqual(herdr.closed_panes, [])

            # Tick 2 (t=2035): w9:p5 exceeds 30s grace period -> reaped BEFORE evaluation -> back to 3/3 -> watching!
            now[0] += 35.0
            self.assertEqual(dog.step()["action"], "watching")
            self.assertEqual(herdr.closed_panes, ["w9:p5"])
            wd2 = json.loads((sdir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd2["status"], "watching")
            self.assertEqual(wd2["reaped_count"], 1)
            self.assertEqual(wd2["reaped_panes"][0]["pane_id"], "w9:p5")

            # Tick 3 (t=2050): reaped_panes & reaped_count preserved on subsequent healthy watching tick
            now[0] += 15.0
            self.assertEqual(dog.step()["action"], "watching")
            wd3 = json.loads((sdir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd3["reaped_count"], 1)
            self.assertEqual(len(wd3["reaped_panes"]), 1)

    def test_evaluate_resources_counts_global_vs_workspace_and_respects_plan_overrides(self) -> None:
        snap = {
            "workspaces": [{"workspace_id": "w9"}, {"workspace_id": "w-other"}],
            "agents": [
                {"pane_id": "w9:lead", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:hud", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:w1", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w-other:a1", "workspace_id": "w-other", "agent_status": "working"},
                {"pane_id": "w-other:a2", "workspace_id": "w-other", "agent_status": "working"},
                {"pane_id": "w-other:a3", "workspace_id": "w-other", "agent_status": "working"},
                {"pane_id": "w-other:a4", "workspace_id": "w-other", "agent_status": "working"},
            ],
        }
        status, payload = evaluate_resources(
            snap, {}, workspace_id="w9", lead_pane_id="w9:lead", hud_pane_id="w9:hud",
            cfg=self.cfg.resources, plan={"maxLiveWorkers": 2, "maxGlobalAgents": 6},
            mem_info={"available_mb": 4096, "swap_free_mb": 2048, "source": "stub"},
            rss_probe_fn=lambda: [{"comm": "agy", "count": 7, "rss_mb": 1400.0}],
        )
        # Only 1 workspace worker (w9:w1), but 7 global agents > 6 -> worker_limit_exceeded
        self.assertEqual(status, "worker_limit_exceeded")
        self.assertEqual(payload["live_workers"], 1)
        self.assertEqual(payload["max_live_workers"], 2)
        self.assertEqual(payload["global_agents"], 7)
        self.assertEqual(payload["max_global_agents"], 6)

    def test_render_resource_badge_variants(self) -> None:
        mem_badge = render_resource_badge({"watchdog": {"status": "low_memory", "available_mb": 512}})
        self.assertEqual(strip_ansi(mem_badge), "⚠ MEM 512M")
        self.assertIn("\x1b[", mem_badge)

        wip_warn = render_resource_badge({"watchdog": {"status": "worker_limit_exceeded", "live_workers": 4, "max_live_workers": 3}})
        self.assertEqual(strip_ansi(wip_warn), "⚠ WIP 4/3")
        wip_crit = render_resource_badge({"watchdog": {"status": "worker_limit_exceeded", "live_workers": 5, "max_live_workers": 3}})
        self.assertEqual(strip_ansi(wip_crit), "⚠ WIP 5/3")
        wip_global = render_resource_badge({
            "watchdog": {"status": "worker_limit_exceeded", "live_workers": 1, "max_live_workers": 3, "global_agents": 7, "max_global_agents": 6},
        })
        self.assertEqual(strip_ansi(wip_global), "⚠ WIP 7/6")

        reap_badge = render_resource_badge({"watchdog": {"status": "watching", "reaped_count": 3}})
        self.assertEqual(strip_ansi(reap_badge), "♻ 3 reaped")
        # Fallback to len(reaped_panes) when reaped_count absent
        reap_fallback = render_resource_badge({"watchdog": {"status": "watching", "reaped_panes": [{"pane_id": "w9:p2"}]}})
        self.assertEqual(strip_ansi(reap_fallback), "♻ 1 reaped")
        # Hidden when 0 reaped or non-healthy unrelated status
        self.assertEqual(render_resource_badge({"watchdog": {"status": "watching", "reaped_count": 0}}), "")
        self.assertEqual(render_resource_badge({"watchdog": {"status": "billing_blocked", "reaped_count": 2}}), "")
        self.assertEqual(render_resource_badge({}), "")

    def test_cli_watch_rejects_out_of_range_reap_merged_after_sec(self) -> None:
        for bad_val in ("9", "0", "-5", "3601"):
            with self.subTest(bad_val=bad_val):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = cli_main(["watch", "--once", "--reap-merged-after-sec", bad_val])
                self.assertEqual(rc, 1)
                payload = json.loads(out.getvalue())
                self.assertFalse(payload["ok"])
                self.assertIn("10 and 3600", payload["error"])

    def test_cli_watch_wires_no_reap_and_reap_after_and_emergency_free_slot_eviction(self) -> None:
        # Verify CLI watch forwards --no-reap and --reap-merged-after-sec into MarathonWatchdog
        captured: dict[str, Any] = {}

        class _FakeDog:
            def __init__(self, **kw: Any) -> None:
                captured.update(kw)

            def run_forever(self, *, once: bool = False) -> int:
                captured["once"] = once
                return 0

        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch("herdr_hud.cli.read_caller_context", return_value=mock.Mock(workspace_id="w9", pane_id="w9:p1")),
            mock.patch("herdr_hud.cli.create_herdr_client", return_value=_StubResourceHerdr()),
            mock.patch("herdr_hud.cli.MarathonWatchdog", side_effect=_FakeDog),
        ):
            rc = cli_main(["watch", "--once", "--session-dir", tmp, "--no-reap", "--reap-merged-after-sec", "45"])
        self.assertEqual(rc, 0)
        self.assertIs(captured["auto_reap_override"], False)
        self.assertEqual(captured["reap_after_override"], 45)
        self.assertTrue(captured["once"])

        # End-to-end MarathonWatchdog emergency low-memory eviction of idle free slot (busy slot stays safe!)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = self._setup_env(
                root,
                [
                    {"id": "u01", "status": "running", "paneId": "w9:p2"},
                    {"id": "u02", "status": "merged", "paneId": "w9:p3"},
                    {"id": "u03", "status": "merged", "paneId": "w9:p4"},
                ],
                extra_orch={
                    "slots": {
                        "slot-dev-1": {"slotId": "slot-dev-1", "paneId": "w9:p3", "status": "busy"},
                        "slot-dev-2": {"slotId": "slot-dev-2", "paneId": "w9:p4", "status": "free"},
                    },
                },
            )
            herdr = _StubResourceHerdr()
            herdr.agents = [
                {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p3", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p4", "workspace_id": "w9", "agent_status": "idle"},
            ]
            now = [3000.0]
            dog = MarathonWatchdog(
                cfg=self.cfg, herdr=herdr, session_dir=sdir, clock=lambda: now[0],
                git_fingerprint_fn=lambda _: "fp", reap_after_override=20,
                mem_probe_fn=lambda: {"available_mb": 600, "swap_free_mb": 200, "source": "stub"},
                rss_probe_fn=_empty_rss,
            )
            self.assertEqual(dog.step()["action"], "low_memory")
            self.assertEqual(herdr.closed_panes, [])

            now[0] += 25.0
            self.assertEqual(dog.step()["action"], "low_memory")
            # Only the idle free slot (w9:p4) is evicted under low_memory; busy slot (w9:p3) stays untouched!
            self.assertEqual(herdr.closed_panes, ["w9:p4"])
            wd = json.loads((sdir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd["reaped_panes"][0]["reason"], "low_memory_free_slot")

    def test_unbound_slot_protects_via_unit_refs_busy_precedence_and_corrupt_slots_fail_closed(self) -> None:
        snapshot = {
            "workspaces": [{"workspace_id": "w9"}],
            "agents": [
                {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p-retarget", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p-unitid", "workspace_id": "w9", "agent_status": "done"},
                {"pane_id": "w9:p-free", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p-conflict", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p-plain", "workspace_id": "w9", "agent_status": "done"},
            ],
        }
        units = [
            # Retarget window: u-prev merged on w9:p-retarget, u-next claimed slot with paneId=None before running
            {"id": "u-prev", "status": "merged", "paneId": "w9:p-retarget"},
            {"id": "u-next", "status": "pending"},
            {"id": "u-bound", "status": "merged", "paneId": "w9:p-unitid"},
            {"id": "u-parked", "status": "merged", "paneId": "w9:p-free"},
            {"id": "u-conf", "status": "merged", "paneId": "w9:p-conflict"},
            {"id": "u-plain", "status": "merged", "paneId": "w9:p-plain"},
        ]
        orch_state = {
            "units": units,
            "slots": {
                "slot-retarget": {"slotId": "slot-retarget", "paneId": None, "status": "busy", "unitId": "u-next", "lastUnits": ["u-prev"]},
                "slot-unitid": {"slotId": "slot-unitid", "paneId": None, "status": "busy", "unitId": "u-bound"},
                "slot-free": {"slotId": "slot-free", "paneId": None, "status": "free", "unitId": None, "lastUnits": ["u-parked"]},
                # Free listed BEFORE busy on same pane via lastUnits -> busy MUST win!
                "slot-conf-free": {"slotId": "slot-conf-free", "paneId": None, "status": "free", "lastUnits": ["u-conf"]},
                "slot-conf-busy": {"slotId": "slot-conf-busy", "paneId": "w9:p-conflict", "status": "busy"},
            },
        }
        # Healthy RAM: all unbound busy/free/conflict slots protected; only w9:p-plain is reapable
        healthy = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            available_mb=3000, min_available_mem_mb=1200, workspace_id="w9",
        )
        self.assertEqual([c["pane_id"] for c in healthy], ["w9:p-plain"])

        # Low RAM: unbound free slot (w9:p-free) becomes eligible, but busy retarget/unitid/conflict slots STAY protected!
        low_mem = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            available_mb=600, min_available_mem_mb=1200, workspace_id="w9",
        )
        self.assertEqual([c["pane_id"] for c in low_mem], ["w9:p-free", "w9:p-plain"])
        self.assertEqual(low_mem[0]["reason"], "low_memory_free_slot")

        # Corrupt slots metadata MUST fail closed (return [])
        for bad_slots in ("bad", 123, True, ["not-a-mapping"], {"s1": "not-a-mapping"}, {"s1": {"status": "free", "lastUnits": "bad"}}):
            with self.subTest(bad_slots=bad_slots):
                bad_orch = {"units": units, "slots": bad_slots}
                self.assertEqual(
                    find_reapable_panes(
                        snapshot, bad_orch, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
                        available_mb=600, min_available_mem_mb=1200, workspace_id="w9",
                    ),
                    [],
                )

        # Explicit slots=None is valid empty (not corrupt)
        none_slots = find_reapable_panes(
            snapshot, {"units": [{"id": "u-plain", "status": "merged", "paneId": "w9:p-plain"}], "slots": None},
            lead_pane_id="w9:p1", hud_pane_id="w9:hud", available_mb=3000, min_available_mem_mb=1200, workspace_id="w9",
        )
        self.assertEqual([c["pane_id"] for c in none_slots], ["w9:p-plain"])

    def test_duplicate_agent_entries_require_all_entries_reapable_and_in_workspace(self) -> None:
        orch_state = {
            "units": [
                {"id": "u01", "status": "merged", "paneId": "w1:p2"},
                {"id": "u02", "status": "merged", "paneId": "w1:p3"},
                {"id": "u03", "status": "merged", "paneId": "w1:p4"},
                {"id": "u04", "status": "merged", "paneId": "w1:p5"},
            ],
        }
        snapshot = {
            "workspaces": [{"workspace_id": "w1"}, {"workspace_id": "w2"}],
            "agents": [
                # Duplicate pane with [done, working] -> MUST NOT reap!
                {"pane_id": "w1:p2", "workspace_id": "w1", "agent_status": "done"},
                {"pane_id": "w1:p2", "workspace_id": "w1", "agent_status": "working"},
                # Reversed order [working, done] -> MUST NOT reap!
                {"pane_id": "w1:p3", "workspace_id": "w1", "agent_status": "working"},
                {"pane_id": "w1:p3", "workspace_id": "w1", "agent_status": "done"},
                # Duplicate pane spanning unrelated workspace -> MUST NOT reap when watching w1!
                {"pane_id": "w1:p4", "workspace_id": "w1", "agent_status": "done"},
                {"pane_id": "w1:p4", "workspace_id": "w2", "agent_status": "idle"},
                # Duplicate pane where ALL entries are idle/done inside w1 -> reapable once
                {"pane_id": "w1:p5", "workspace_id": "w1", "agent_status": "done"},
                {"pane_id": "w1:p5", "workspace_id": "w1", "agent_status": "idle"},
            ],
        }
        cands = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w1:lead", hud_pane_id="w1:hud",
            available_mb=4000, min_available_mem_mb=1200, workspace_id="w1",
        )
        self.assertEqual([c["pane_id"] for c in cands], ["w1:p5"])

    def test_workspace_containment_blocks_unrelated_workspace_panes_and_allows_linked_worktrees(self) -> None:
        snapshot = {
            "workspaces": [
                {"workspace_id": "w1", "worktree": {"repo_root": "/repo/main"}},
                {"workspace_id": "w1-wt", "worktree": {"repo_root": "/repo/main"}},
                {"workspace_id": "w2", "worktree": {"repo_root": "/repo/other"}},
            ],
            "agents": [
                {"pane_id": "w1:lead", "workspace_id": "w1", "agent_status": "idle"},
                {"pane_id": "w1-wt:p2", "workspace_id": "w1-wt", "agent_status": "idle"},
                {"pane_id": "w2:p9", "workspace_id": "w2", "agent_status": "done"},
            ],
        }
        orch_state = {
            "units": [
                {"id": "u-linked", "status": "merged", "paneId": "w1-wt:p2"},
                {"id": "u-foreign", "status": "merged", "paneId": "w2:p9"},
            ],
        }
        cands = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w1:lead", hud_pane_id="w1:hud",
            available_mb=4000, min_available_mem_mb=1200, workspace_id="w1",
        )
        self.assertEqual([c["pane_id"] for c in cands], ["w1-wt:p2"])

        # evaluate_resources also scopes reapable_count to workspace_id
        _st, payload = evaluate_resources(
            snapshot, orch_state, workspace_id="w1", lead_pane_id="w1:lead", hud_pane_id="w1:hud",
            cfg=self.cfg.resources, mem_info={"available_mb": 4096, "swap_free_mb": 2048, "source": "stub"},
            rss_probe_fn=_empty_rss,
        )
        self.assertEqual(payload["reapable_count"], 1)

        # End-to-end reap_merged_panes never closes unrelated w2:p9 even past grace period
        herdr = _StubResourceHerdr()
        herdr.workspaces = snapshot["workspaces"]
        herdr.agents = list(snapshot["agents"])
        eligible: dict[str, float] = {}
        eligible_units: dict[str, str] = {}
        reap_merged_panes(
            herdr, snapshot, orch_state, eligible, lead_pane_id="w1:lead", hud_pane_id="w1:hud",
            now=1000.0, auto_reap_merged=True, reap_merged_after_sec=30, available_mb=4000, min_available_mem_mb=1200,
            workspace_id="w1", eligible_units=eligible_units,
        )
        closed, _hist, _cnt = reap_merged_panes(
            herdr, snapshot, orch_state, eligible, lead_pane_id="w1:lead", hud_pane_id="w1:hud",
            now=1100.0, auto_reap_merged=True, reap_merged_after_sec=30, available_mb=4000, min_available_mem_mb=1200,
            workspace_id="w1", eligible_units=eligible_units,
        )
        self.assertEqual(closed, ["w1-wt:p2"])
        self.assertNotIn("w2:p9", herdr.closed_panes)

    def test_unit_mapping_flip_resets_grace_timer_preventing_zero_second_reap(self) -> None:
        herdr = _StubResourceHerdr()
        herdr.agents = [
            {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "working"},
            {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "idle"},
        ]
        eligible: dict[str, float] = {}
        eligible_units: dict[str, str] = {}

        # Tick 0 (t=1000): w9:p2 mapped to u01 (merged) -> grace timer starts at 1000
        orch_u01 = {"units": [{"id": "u01", "status": "merged", "paneId": "w9:p2"}]}
        closed, _h, _c = reap_merged_panes(
            herdr, herdr.snapshot(), orch_u01, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1000.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
            workspace_id="w9", eligible_units=eligible_units,
        )
        self.assertEqual(closed, [])
        self.assertEqual(eligible["w9:p2"], 1000.0)
        self.assertEqual(eligible_units["w9:p2"], "u01")

        # Tick 1 (t=1070, >60s since u01): pane reused and finishes u02 -> signature flips u01 -> u01,u02 -> timer MUST reset!
        orch_u02 = {
            "units": [
                {"id": "u01", "status": "merged", "paneId": "w9:p2"},
                {"id": "u02", "status": "merged", "paneId": "w9:p2"},
            ],
        }
        closed, _h, _c = reap_merged_panes(
            herdr, herdr.snapshot(), orch_u02, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1070.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
            workspace_id="w9", eligible_units=eligible_units,
        )
        self.assertEqual(closed, [])
        self.assertEqual(herdr.closed_panes, [])
        self.assertEqual(eligible["w9:p2"], 1070.0)
        self.assertEqual(eligible_units["w9:p2"], "u01,u02")

        # Tick 2 (t=1120, 50s since flip): still within 60s grace window
        closed, _h, _c = reap_merged_panes(
            herdr, herdr.snapshot(), orch_u02, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1120.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
            workspace_id="w9", eligible_units=eligible_units,
        )
        self.assertEqual(closed, [])

        # Tick 3 (t=1135, 65s since flip): now safely reaped!
        closed, hist, cnt = reap_merged_panes(
            herdr, herdr.snapshot(), orch_u02, eligible, lead_pane_id="w9:p1", hud_pane_id="w9:hud",
            now=1135.0, auto_reap_merged=True, reap_merged_after_sec=60, available_mb=4000, min_available_mem_mb=1200,
            workspace_id="w9", eligible_units=eligible_units,
        )
        self.assertEqual(closed, ["w9:p2"])
        self.assertEqual(cnt, 1)
        self.assertEqual(hist[-1]["unit_id"], "u02")
        self.assertNotIn("w9:p2", eligible_units)

        # End-to-end MarathonWatchdog exercises ResourceMonitor.eligible_units reset on unit flip (u01 -> u02)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = self._setup_env(root, [
                {"id": "u00", "status": "running", "paneId": "w9:p3"},
                {"id": "u01", "status": "merged", "paneId": "w9:p2"},
            ])
            wd_herdr = _StubResourceHerdr()
            wd_herdr.agents = [
                {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p3", "workspace_id": "w9", "agent_status": "working"},
            ]
            now = [4000.0]
            dog = MarathonWatchdog(
                cfg=self.cfg, herdr=wd_herdr, session_dir=sdir, clock=lambda: now[0],
                git_fingerprint_fn=lambda _: "fp", reap_after_override=30,
                mem_probe_fn=lambda: {"available_mb": 4096, "swap_free_mb": 4096, "source": "stub"},
                rss_probe_fn=_empty_rss,
            )
            dog.step()
            self.assertEqual(wd_herdr.closed_panes, [])
            # Pane flips to u02 (merged) after 40s (>30s): timer resets -> 0s reap blocked!
            (root / ".orchestrator" / "state.json").write_text(
                json.dumps({
                    "units": [
                        {"id": "u00", "status": "running", "paneId": "w9:p3"},
                        {"id": "u02", "status": "merged", "paneId": "w9:p2"},
                    ],
                }),
                encoding="utf-8",
            )
            now[0] += 40.0
            dog.step()
            self.assertEqual(wd_herdr.closed_panes, [])
            # After another 35s on u02 -> reaped cleanly
            now[0] += 35.0
            dog.step()
            self.assertEqual(wd_herdr.closed_panes, ["w9:p2"])

    def test_early_return_watchdog_paths_preserve_persisted_reap_history(self) -> None:
        seeded_panes = [
            {"pane_id": "w9:old1", "unit_id": "u01", "reason": "merged_idle", "reaped_at": 100.0},
            {"pane_id": "w9:old2", "unit_id": "u02", "reason": "merged_idle", "reaped_at": 200.0},
        ]
        # Direct helper check: preserves prior history without polluting when empty
        self.assertEqual(attach_reap_history({"status": "watching"}, {}), {"status": "watching"})
        merged = attach_reap_history(
            {"status": "completed"}, {"status": "watching", "reaped_panes": seeded_panes, "reaped_count": 2},
        )
        self.assertEqual(merged["reaped_count"], 2)
        self.assertEqual(merged["reaped_panes"], seeded_panes)

        # Fresh MarathonWatchdog instances hitting early returns BEFORE ResourceMonitor.step() runs
        scenarios = (
            ("completed", [{"id": "u01", "status": "merged", "paneId": "w9:p2"}], "completed"),
            ("snapshot_error", [{"id": "u01", "status": "running", "paneId": "w9:p2"}], "snapshot_error"),
            ("budget_exceeded", [{"id": "u01", "status": "running", "paneId": "w9:p2"}], "budget_exceeded"),
            ("billing_blocked", [{"id": "u01", "status": "running", "paneId": "w9:p2"}], "billing_blocked"),
            ("quota_cooldown", [{"id": "u01", "status": "running", "paneId": "w9:p2"}], "quota_cooldown"),
            ("quota_failover", [{"id": "u01", "status": "running", "paneId": "w9:p2", "kind": "agy"}], "quota_failover"),
        )
        for name, units, expected_action in scenarios:
            with self.subTest(early_return=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                sdir = self._setup_env(root, units)
                (sdir / "state.json").write_text(
                    json.dumps({"watchdog": {"status": "watching", "reaped_panes": seeded_panes, "reaped_count": 2}}),
                    encoding="utf-8",
                )
                herdr = _StubResourceHerdr()
                herdr.agents = [
                    {"pane_id": "w9:p1", "workspace_id": "w9", "agent_status": "idle"},
                    {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "working", "agent": "agy"},
                ]
                if name == "snapshot_error":
                    herdr.snapshot = mock.Mock(side_effect=HerdrCommandError(["snapshot"], 1, "boom"))  # type: ignore[method-assign]
                elif name == "budget_exceeded":
                    change_dir = root / "context" / "changes" / "2026-12-21-b"
                    change_dir.mkdir(parents=True)
                    (change_dir / "plan.json").write_text(
                        json.dumps({"changeSlug": "2026-12-21-b", "budgetUsd": 5.0, "units": [{"id": "u01"}]}),
                        encoding="utf-8",
                    )
                    (sdir / "finops.json").write_text(json.dumps({"total_usd": 9.0}), encoding="utf-8")
                elif name == "billing_blocked":
                    herdr.pane_read_recent = mock.Mock(return_value="Error: credit balance exhausted")  # type: ignore[method-assign]
                elif name == "quota_cooldown":
                    herdr.pane_read_recent = mock.Mock(return_value="Error: HTTP 429 rate limit reached")  # type: ignore[method-assign]
                elif name == "quota_failover":
                    change_dir = root / "context" / "changes" / "2026-12-21-f"
                    change_dir.mkdir(parents=True)
                    (change_dir / "plan.json").write_text(
                        json.dumps({"changeSlug": "2026-12-21-f", "fallbackKinds": ["claude"], "units": [{"id": "u01"}]}),
                        encoding="utf-8",
                    )
                    herdr.pane_read_recent = mock.Mock(side_effect=lambda p, _n=30: "Error: HTTP 429 rate limit reached" if p == "w9:p2" else "")  # type: ignore[method-assign]

                dog = MarathonWatchdog(
                    cfg=self.cfg, herdr=herdr, session_dir=sdir, clock=lambda: 5000.0,
                    git_fingerprint_fn=lambda _: "fp",
                    mem_probe_fn=lambda: {"available_mb": 4096, "swap_free_mb": 4096, "source": "stub"},
                    rss_probe_fn=_empty_rss,
                )
                res = dog.step()
                self.assertEqual(res["action"], expected_action)
                saved_wd = json.loads((sdir / "state.json").read_text(encoding="utf-8"))["watchdog"]
                self.assertEqual(saved_wd["reaped_count"], 2)
                self.assertEqual(saved_wd["reaped_panes"], seeded_panes)

    def test_protected_pane_parity_includes_nested_hud_pane_and_env_herdr_pane_id(self) -> None:
        snapshot = {
            "workspaces": [{"workspace_id": "w9"}],
            "agents": [
                {"pane_id": "w9:nested-hud", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:env-self", "workspace_id": "w9", "agent_status": "done"},
                {"pane_id": "w9:ok", "workspace_id": "w9", "agent_status": "idle"},
            ],
        }
        orch_state = {
            "hud": {"hudPaneId": "  w9:nested-hud  "},
            "units": [
                {"id": "u-hud", "status": "merged", "paneId": "w9:nested-hud"},
                {"id": "u-self", "status": "merged", "paneId": "w9:env-self"},
                {"id": "u-ok", "status": "merged", "paneId": "w9:ok"},
            ],
        }
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "  w9:env-self  "}):
            cands = find_reapable_panes(
                snapshot, orch_state, lead_pane_id="w9:lead", hud_pane_id="",
                available_mb=4000, min_available_mem_mb=1200, workspace_id="w9",
            )
        self.assertEqual([c["pane_id"] for c in cands], ["w9:ok"])

        # Non-mapping hud value does not crash
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": ""}):
            cands_bad_hud = find_reapable_panes(
                snapshot, {"hud": "corrupt", "units": [{"id": "u-ok", "status": "merged", "paneId": "w9:ok"}]},
                lead_pane_id="w9:lead", hud_pane_id="", available_mb=4000, min_available_mem_mb=1200, workspace_id="w9",
            )
        self.assertEqual([c["pane_id"] for c in cands_bad_hud], ["w9:ok"])

    def test_hibernated_slot_excluded_from_reaping_never_crashes_and_never_blocks_other_panes(self) -> None:
        snapshot = {
            "workspaces": [{"workspace_id": "w9"}],
            "agents": [
                {"pane_id": "w9:lead", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p-hib-direct", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p-reused-free", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:p-other-merged", "workspace_id": "w9", "agent_status": "done"},
            ],
        }
        orch_state = {
            "units": [
                {"id": "u-hib-closed", "status": "merged", "paneId": "w9:p-reused-free"},
                {"id": "u-hib-direct", "status": "merged", "paneId": "w9:p-hib-direct"},
                {"id": "u-free", "status": "merged", "paneId": "w9:p-reused-free"},
                {"id": "u-other", "status": "merged", "paneId": "w9:p-other-merged"},
            ],
            "slots": {
                # Closed hibernated slot (paneId=None, tabId=None) whose old unit shared w9:p-reused-free
                "slot-hib-closed": {
                    "slotId": "slot-hib-closed", "paneId": None, "tabId": None,
                    "status": "hibernated", "lastUnits": ["u-hib-closed"],
                },
                # Adversarial hibernated slot still carrying a direct paneId
                "slot-hib-direct": {
                    "slotId": "slot-hib-direct", "paneId": "w9:p-hib-direct", "tabId": None,
                    "status": "hibernated", "lastUnits": ["u-hib-direct"],
                },
                # Active free slot reusing w9:p-reused-free: hibernated slot must NOT block its low-mem reaping
                "slot-free-reused": {
                    "slotId": "slot-free-reused", "paneId": "w9:p-reused-free", "status": "free", "lastUnits": ["u-free"],
                },
            },
        }
        indexed = _index_slot_panes(orch_state)
        self.assertIsNotNone(indexed)
        assert indexed is not None
        self.assertEqual(indexed.get("w9:p-hib-direct"), "hibernated")
        self.assertEqual(indexed.get("w9:p-reused-free"), "free")

        # Healthy memory: only unslotted merged pane is reapable (hibernated & free slots excluded)
        healthy = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w9:lead", hud_pane_id="w9:hud",
            available_mb=4000, min_available_mem_mb=1200, workspace_id="w9",
        )
        self.assertEqual([c["pane_id"] for c in healthy], ["w9:p-other-merged"])

        # Low memory: free slot on w9:p-reused-free IS reapable (not blocked by hibernated slot!), while w9:p-hib-direct stays excluded
        low_mem = find_reapable_panes(
            snapshot, orch_state, lead_pane_id="w9:lead", hud_pane_id="w9:hud",
            available_mb=600, min_available_mem_mb=1200, workspace_id="w9",
        )
        self.assertEqual([c["pane_id"] for c in low_mem], ["w9:p-reused-free", "w9:p-other-merged"])

    def test_live_resource_summary_and_badges_zero_subprocess_overrides_global_and_precedence(self) -> None:
        snapshot = {
            "workspaces": [
                {"workspace_id": "w9", "worktree": {"repo_root": "/repo/main"}},
                {"workspace_id": "w9-wt", "worktree": {"repo_root": "/repo/main"}},
                {"workspace_id": "w-ext", "worktree": {"repo_root": "/repo/other"}},
            ],
            "agents": [
                {"pane_id": "w9:lead", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:hud", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:wd", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:otlp", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9:w1", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9:w2", "workspace_id": "w9", "agent_status": "working"},
                {"pane_id": "w9-wt:w3", "workspace_id": "w9-wt", "agent_status": "working"},
                {"pane_id": "w9:w4", "workspace_id": "w9", "agent_status": "idle"},
                {"pane_id": "w9-wt:w5", "workspace_id": "w9-wt", "agent_status": "done"},
            ],
        }
        orch_state = {
            "hud": {"hudPaneId": "w9:hud"},
            "watchdogPaneId": "w9:wd",
            "otlpPaneId": "w9:otlp",
            "units": [
                {"id": "u01", "status": "running", "paneId": "w9:w1"},
                {"id": "u02", "status": "running", "paneId": "w9:w2"},
                {"id": "u03", "status": "running", "paneId": "w9-wt:w3"},
                {"id": "u04", "status": "merged", "paneId": "w9:w4"},
                {"id": "u05", "status": "done", "paneId": "w9-wt:w5"},
            ],
            "slots": {
                "slot-hib-1": {"slotId": "slot-hib-1", "paneId": None, "status": "hibernated", "lastUnits": ["u-h1"]},
                "slot-hib-2": {"slotId": "slot-hib-2", "paneId": None, "status": "hibernated", "lastUnits": ["u-h2"]},
            },
            "hibernatedSessions": {"u-h1": {"sessionId": "sess-1"}, "u-h2": {"sessionId": "sess-2"}},
        }
        with (
            mock.patch.dict(os.environ, {"HERDR_PANE_ID": ""}),
            mock.patch("subprocess.run", side_effect=AssertionError("subprocess.run forbidden in live HUD path")) as no_sub,
        ):
            summary = compute_live_resource_summary(
                snapshot, orch_state, workspace_id="w9", lead_pane_id="w9:lead", hud_pane_id="",
            )
            self.assertEqual(summary, {
                "live_workers": 5, "max_live_workers": 3, "global_agents": 9, "max_global_agents": 6,
                "reapable_count": 2, "hibernated_count": 2, "wip_exceeded": True,
            })
            badges = render_live_resource_badges({}, summary)
            plain = [strip_ansi(b) for b in badges]
            self.assertEqual(plain, ["⚠ WIP 5/3·2 idle", "💤 2 hib"])
            # 5 >= 3 + 2 -> bold red; hibernated -> dim gray
            self.assertIn("\x1b[1m", badges[0])
            self.assertIn("203m", badges[0])
            self.assertIn("\x1b[2m", badges[1])

            # Plan / orch_state overrides for maxLiveWorkers and maxGlobalAgents (invalid/bool ignored)
            summary_ov = compute_live_resource_summary(
                snapshot, {**orch_state, "maxLiveWorkers": True},
                plan={"maxLiveWorkers": 5, "maxGlobalAgents": 10},
                workspace_id="w9", lead_pane_id="w9:lead",
            )
            self.assertEqual(summary_ov["max_live_workers"], 5)
            self.assertEqual(summary_ov["max_global_agents"], 10)
            self.assertFalse(summary_ov["wip_exceeded"])

            # Global agent overflow while workspace workers <= max_live_workers -> ⚠ WIP 7/6
            global_snap = {
                "workspaces": [{"workspace_id": "w9"}, {"workspace_id": "w-ext"}],
                "agents": [
                    {"pane_id": "w9:lead", "workspace_id": "w9", "agent_status": "idle"},
                    {"pane_id": "w9:w1", "workspace_id": "w9", "agent_status": "working"},
                    *[
                        {"pane_id": f"w-ext:a{i}", "workspace_id": "w-ext", "agent_status": "working"}
                        for i in range(5)
                    ],
                ],
            }
            global_summary = compute_live_resource_summary(
                global_snap, {}, workspace_id="w9", lead_pane_id="w9:lead",
            )
            self.assertEqual(global_summary["live_workers"], 1)
            self.assertEqual(global_summary["global_agents"], 7)
            self.assertTrue(global_summary["wip_exceeded"])
            global_badges = render_live_resource_badges({}, global_summary)
            self.assertEqual([strip_ansi(b) for b in global_badges], ["⚠ WIP 7/6"])
            self.assertIn("221m", global_badges[0])

            # Watchdog alert precedence: low_memory / worker_limit_exceeded win cleanly without duplicate ⚠ WIP
            mem_badges = render_live_resource_badges({"watchdog": {"status": "low_memory", "available_mb": 512}}, summary)
            self.assertEqual([strip_ansi(b) for b in mem_badges], ["⚠ MEM 512M", "💤 2 hib"])
            wd_wip_badges = render_live_resource_badges(
                {"watchdog": {"status": "worker_limit_exceeded", "live_workers": 4, "max_live_workers": 3}}, summary,
            )
            self.assertEqual([strip_ansi(b) for b in wd_wip_badges], ["⚠ WIP 4/3", "💤 2 hib"])

            # Healthy watching with reaped_count keeps ♻ N reaped + 💤 N hib; WIP overflow overrides ♻ N reaped
            healthy_badges = render_live_resource_badges(
                {"watchdog": {"status": "watching", "reaped_count": 3}}, summary_ov,
            )
            self.assertEqual([strip_ansi(b) for b in healthy_badges], ["♻ 3 reaped", "💤 2 hib"])
            override_badges = render_live_resource_badges(
                {"watchdog": {"status": "watching", "reaped_count": 3}}, summary,
            )
            self.assertEqual([strip_ansi(b) for b in override_badges], ["⚠ WIP 5/3·2 idle", "💤 2 hib"])

            # Fallback hibernated_count from slots when hibernatedSessions absent
            self.assertEqual(count_hibernated_sessions({"slots": orch_state["slots"]}), 2)
            self.assertEqual(count_hibernated_sessions({"hibernatedSessions": {}, "slots": orch_state["slots"]}), 0)
            no_sub.assert_not_called()


if __name__ == "__main__":
    unittest.main()
