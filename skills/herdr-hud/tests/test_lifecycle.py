"""Tests for adaptive A+B lifecycle orchestration using a fake HerdrPort."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from herdr_hud.config import load_config
from herdr_hud.herdr_client import PaneRect
from herdr_hud.lifecycle import CallerContext, HudLifecycleService


class FakeHerdrPort:
    def __init__(self, caller_height: int, session_dir: Path | None = None) -> None:
        self.caller_height = caller_height
        self.session_dir = session_dir
        self.calls: list[tuple[str, Any]] = []
        self.live_panes: set[str] = {"w9:p1"}

    def snapshot(self) -> Mapping[str, Any]:
        return {
            "panes": [{"pane_id": pid} for pid in sorted(self.live_panes)],
            "agents": [{"pane_id": "w9:p1", "workspace_id": "w9", "agent": "agy", "agent_status": "working"}],
            "tabs": [{"tab_id": "w9:t1", "workspace_id": "w9", "label": "main"}],
        }

    def pane_rect(self, pane_id: str) -> PaneRect:
        if pane_id == "w9:p2":
            return PaneRect(width=134, height=8)
        return PaneRect(width=134, height=self.caller_height)

    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]:
        return {"shell_pid": 1001, "foreground_process_group_id": 1001}

    def pane_read_visible(self, pane_id: str) -> str:
        return "❯ "

    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str:
        return ""

    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str:
        return ""

    def agent_prompt(self, target: str, message: str) -> None:
        self.calls.append(("agent_prompt", (target, message)))

    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str:
        self.calls.append(("split", (pane_id, direction, ratio)))
        self.live_panes.add("w9:p2")
        return "w9:p2"

    def swap_panes(self, source_pane: str, target_pane: str) -> None:
        self.calls.append(("swap", (source_pane, target_pane)))

    def rename_pane(self, pane_id: str, label: str) -> None:
        self.calls.append(("rename", (pane_id, label)))

    def run_in_pane(self, pane_id: str, command: str) -> None:
        self.calls.append(("run", (pane_id, command)))
        if self.session_dir is not None:
            snap_path = self.session_dir / "snapshot.json"
            prev_mtime = snap_path.stat().st_mtime if snap_path.is_file() else None
            snap_path.write_text("{}", encoding="utf-8")
            if prev_mtime is not None:
                os.utime(snap_path, (prev_mtime + 1.0, prev_mtime + 1.0))

    def close_pane(self, pane_id: str) -> None:
        self.calls.append(("close_pane", pane_id))
        self.live_panes.discard(pane_id)

    def close_tab(self, tab_id: str) -> None:
        self.calls.append(("close_tab", tab_id))

    def report_workspace_metadata(
        self,
        workspace_id: str,
        *,
        tokens: Mapping[str, str] | None = None,
        clear_tokens: Sequence[str] = (),
    ) -> None:
        self.calls.append(("ws_meta", (workspace_id, dict(tokens or {}), list(clear_tokens))))

    def report_pane_metadata(
        self,
        pane_id: str,
        *,
        tokens: Mapping[str, str] | None = None,
        clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None,
        clear_state_labels: bool = False,
    ) -> None:
        self.calls.append(("pane_meta", (pane_id, dict(tokens or {}), list(clear_tokens), dict(state_labels or {}), clear_state_labels)))


class LifecycleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()
        self.caller = CallerContext(workspace_id="w9", tab_id="w9:t1", pane_id="w9:p1", cwd="/tmp/proj")

    def test_tall_pane_spawns_top_hud_and_swaps_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeHerdrPort(caller_height=43, session_dir=Path(tmp))
            service = HudLifecycleService(
                cfg=self.cfg,
                herdr=fake,
                executable_path=Path("/usr/local/bin/herdr-hud"),
                sleep_fn=lambda _s: None,
            )
            res = service.start(caller=self.caller, goal="Migrate API", explicit_session_dir=tmp)
            self.assertEqual(res["mode"], "top-hud")
            self.assertEqual(res["hud_pane_id"], "w9:p2")
            self.assertEqual(res["canvas_rows"], 7)
            self.assertFalse(res["reused"])

            op_names = [c[0] for c in fake.calls]
            self.assertEqual(op_names[:4], ["split", "swap", "rename", "run"])
            self.assertIn("ws_meta", op_names)

            # Second start reuses existing HUD pane instead of splitting again
            res2 = service.start(caller=self.caller, goal="Migrate API v2", explicit_session_dir=tmp)
            self.assertTrue(res2["reused"])
            self.assertEqual([c[0] for c in fake.calls].count("split"), 1)

            # Update pushes worker metadata and tracks tab
            service.update(
                caller=self.caller,
                progress="50%",
                worker_updates=["w9:p5=fixing tests"],
                track_tabs=["w9:t2"],
                explicit_session_dir=tmp,
            )
            pane_metas = [c[1] for c in fake.calls if c[0] == "pane_meta"]
            self.assertTrue(any(pm[0] == "w9:p5" and pm[1] == {"task": "fixing tests"} for pm in pane_metas))

            # Stop closes HUD pane, tracked tab, and clears metadata
            stop_res = service.stop(caller=self.caller, close_workers=True, explicit_session_dir=tmp)
            self.assertEqual(stop_res["closed_hud_pane"], "w9:p2")
            self.assertEqual(stop_res["closed_worker_tabs"], ["w9:t2"])
            self.assertNotIn("w9:p2", fake.live_panes)

    def test_short_pane_falls_back_to_sidebar_only(self) -> None:
        fake = FakeHerdrPort(caller_height=22)
        service = HudLifecycleService(cfg=self.cfg, herdr=fake, executable_path=Path("/usr/local/bin/herdr-hud"))
        with tempfile.TemporaryDirectory() as tmp:
            res = service.start(caller=self.caller, goal="Compact task", explicit_session_dir=tmp)
            self.assertEqual(res["mode"], "sidebar-only")
            self.assertIsNone(res["hud_pane_id"])
            self.assertFalse(res["sdd_enabled"])
            self.assertEqual(res["plan_path"], "")
            self.assertEqual([c[0] for c in fake.calls], ["ws_meta"])

    def test_start_persists_and_preserves_sdd_and_plan_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = FakeHerdrPort(caller_height=43, session_dir=Path(tmp))
            service = HudLifecycleService(
                cfg=self.cfg,
                herdr=fake,
                executable_path=Path("/usr/local/bin/herdr-hud"),
                sleep_fn=lambda _s: None,
            )
            res = service.start(
                caller=self.caller,
                goal="SDD Delivery",
                sdd=True,
                plan_path="context/changes/demo/plan.json",
                explicit_session_dir=tmp,
            )
            self.assertTrue(res["sdd_enabled"])
            self.assertEqual(res["plan_path"], "context/changes/demo/plan.json")
            saved = json.loads((Path(tmp) / "session.json").read_text(encoding="utf-8"))
            self.assertTrue(saved["sdd_enabled"])
            self.assertEqual(saved["plan_path"], "context/changes/demo/plan.json")

            # Reusing live session without flags preserves sdd_enabled and plan_path
            reused = service.start(caller=self.caller, goal="SDD Delivery v2", explicit_session_dir=tmp)
            self.assertTrue(reused["reused"])
            self.assertTrue(reused["sdd_enabled"])
            self.assertEqual(reused["plan_path"], "context/changes/demo/plan.json")

    def test_start_otlp_flags_status_endpoint_and_auto_ended_at(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            fake = FakeHerdrPort(caller_height=43, session_dir=sdir)
            now = [1000.0]

            def _sleep(sec: float) -> None:
                now[0] += sec

            service = HudLifecycleService(
                cfg=self.cfg,
                herdr=fake,
                executable_path=Path("/usr/local/bin/herdr-hud"),
                clock=lambda: now[0],
                sleep_fn=_sleep,
            )
            res_no = service.start(caller=self.caller, goal="No OTLP", no_otlp=True, explicit_session_dir=tmp)
            self.assertFalse(res_no["otlp_enabled"])
            self.assertIsNone(res_no["otlp_endpoint"])
            run_cmds = [c[1][1] for c in fake.calls if c[0] == "run"]
            self.assertTrue(any("--no-otlp" in cmd for cmd in run_cmds))

            # Simulate live otlp.json written by a running collector (current PID)
            (sdir / "otlp.json").write_text(
                json.dumps({"endpoint": "http://127.0.0.1:43199", "pid": os.getpid(), "started_at": 1000.0}),
                encoding="utf-8",
            )
            st = service.status(caller=self.caller, explicit_session_dir=tmp)
            self.assertEqual(st["otlp_endpoint"], "http://127.0.0.1:43199")

            # Auto-stamp ended_at when status transitions to completed, and preserve existing ended_at
            now[0] = 1234.0
            upd1 = service.update(caller=self.caller, state_patch={"status": "completed"}, explicit_session_dir=tmp)
            self.assertEqual(upd1["state"]["ended_at"], 1234.0)
            now[0] = 5678.0
            upd2 = service.update(caller=self.caller, state_patch={"status": "done"}, explicit_session_dir=tmp)
            self.assertEqual(upd2["state"]["ended_at"], 1234.0)

            # Re-activating a completed session pops stale ended_at so the timer unfreezes cleanly
            upd3 = service.update(caller=self.caller, state_patch={"status": "running"}, explicit_session_dir=tmp)
            self.assertNotIn("ended_at", upd3["state"])

            # stop -> start clears stale ended_at and terminal status so new session does not freeze at 0s
            now[0] = 6000.0
            service.update(caller=self.caller, state_patch={"status": "completed"}, explicit_session_dir=tmp)
            service.stop(caller=self.caller, explicit_session_dir=tmp)
            now[0] = 7000.0
            res_fresh = service.start(caller=self.caller, goal="Fresh Session", explicit_session_dir=tmp)
            self.assertFalse(res_fresh["reused"])
            fresh_state = json.loads((sdir / "state.json").read_text(encoding="utf-8"))
            self.assertNotIn("ended_at", fresh_state)
            self.assertNotIn("status", fresh_state)


if __name__ == "__main__":
    unittest.main()
