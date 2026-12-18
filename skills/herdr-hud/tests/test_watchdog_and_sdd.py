"""Tests for SDD dashboard rendering and Zero-LLM Marathon Watchdog."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from herdr_hud.ansi import strip_ansi
from herdr_hud.config import load_config
from herdr_hud.herdr_client import PaneRect
from herdr_hud.sdd import render_sdd_dashboard
from herdr_hud.watchdog import MarathonWatchdog


class FakeWatchHerdr:
    def __init__(self) -> None:
        self.lead_status = "idle"
        self.worker_status = "working"
        self.worker_revision = 10
        self.pane_tails: dict[str, str] = {}
        self.prompts: list[tuple[str, str]] = []

    def snapshot(self) -> Mapping[str, Any]:
        return {
            "workspaces": [{"workspace_id": "w9"}],
            "panes": [
                {"pane_id": "w9:p1", "workspace_id": "w9", "revision": 5},
                {"pane_id": "w9:p2", "workspace_id": "w9", "revision": self.worker_revision},
            ],
            "agents": [
                {"pane_id": "w9:p1", "workspace_id": "w9", "agent": "agy", "agent_status": self.lead_status},
                {"pane_id": "w9:p2", "workspace_id": "w9", "agent": "claude", "agent_status": self.worker_status},
            ],
        }

    def pane_rect(self, pane_id: str) -> PaneRect:
        return PaneRect(width=120, height=40)

    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]:
        return {}

    def pane_read_visible(self, pane_id: str) -> str:
        return ""

    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str:
        return self.pane_tails.get(pane_id, "")

    def agent_prompt(self, target: str, message: str) -> None:
        self.prompts.append((target, message))

    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str:
        return "w9:p3"

    def swap_panes(self, source_pane: str, target_pane: str) -> None:
        pass

    def rename_pane(self, pane_id: str, label: str) -> None:
        pass

    def run_in_pane(self, pane_id: str, command: str) -> None:
        pass

    def close_pane(self, pane_id: str) -> None:
        pass

    def close_tab(self, tab_id: str) -> None:
        pass

    def report_workspace_metadata(self, workspace_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = ()) -> None:
        pass

    def report_pane_metadata(
        self,
        pane_id: str,
        *,
        tokens: Mapping[str, str] | None = None,
        clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None,
        clear_state_labels: bool = False,
    ) -> None:
        pass


class SddAndWatchdogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()

    def test_sdd_dashboard_merges_plan_json_and_orchestrator_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change_dir = root / "context" / "changes" / "2026-12-16-oauth"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "schemaVersion": "1.0",
                    "changeSlug": "2026-12-16-oauth",
                    "tier": "M",
                    "units": [
                        {"id": "u01", "title": "PKCE core", "role": "dev-back", "requiredGates": ["qa", "sec"]},
                        {"id": "u02", "title": "Token store", "role": "dev-back", "requiredGates": ["qa"]},
                    ],
                }),
                encoding="utf-8",
            )
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            (orch_dir / "state.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-16-oauth",
                    "leadShift": 2,
                    "units": [
                        {"id": "u01", "status": "merged", "stageStates": {"dev": "pass", "qa": "pass"}},
                        {"id": "u02", "status": "running", "stageStates": {"dev": "running", "qa": "pending"}},
                    ],
                }),
                encoding="utf-8",
            )
            lines = render_sdd_dashboard(
                str(root),
                {"watchdog": {"status": "quota_cooldown", "resume_at": 1300.0}},
                cols=120,
                max_rows=5,
                now=1000.0,
            )
            plain = "\n".join(strip_ansi(line) for line in lines)
            self.assertIn("2026-12-16-oauth", plain)
            self.assertIn("Shift #2", plain)
            self.assertIn("QUOTA 5m00s", plain)
            self.assertIn("1/2 (50%)", plain)
            self.assertIn("u02", plain)
            self.assertIn("DEV⠋", plain)

    def test_sdd_dashboard_ignores_mismatched_or_missing_change_slug(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change_dir = root / "context" / "changes" / "2026-12-17-billing"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-17-billing",
                    "tier": "S",
                    "units": [{"id": "u01", "title": "Invoice hook", "role": "dev"}],
                }),
                encoding="utf-8",
            )
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            for bad_state in (
                {"changeSlug": "2026-11-01-old", "tier": "L", "leadShift": 9, "units": [{"id": "old01", "status": "running", "title": "Leaked"}]},
                {"tier": "L", "leadShift": 9, "units": [{"id": "old02", "status": "running", "title": "NoSlugLeak"}]},
            ):
                (orch_dir / "state.json").write_text(json.dumps(bad_state), encoding="utf-8")
                lines = render_sdd_dashboard(str(root), {}, cols=120, max_rows=6, now=1000.0)
                plain = "\n".join(strip_ansi(line) for line in lines)
                self.assertIn("2026-12-17-billing", plain)
                self.assertIn("Tier S", plain)
                self.assertIn("0/1 (0%)", plain)
                self.assertIn("u01", plain)
                self.assertNotIn("old01", plain)
                self.assertNotIn("old02", plain)
                self.assertNotIn("Shift #9", plain)
                self.assertNotIn("Tier L", plain)

    def test_sdd_dashboard_marks_stale_state_and_dead_panes_as_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            state_file = orch_dir / "state.json"
            state_file.write_text(
                json.dumps({
                    "changeSlug": "2026-12-17-fix",
                    "units": [
                        {"id": "u01", "status": "running", "paneId": "w9:dead", "stageStates": {"dev": "running"}, "title": "Dead pane"},
                        {"id": "u02", "status": "running", "paneId": "w9:live", "stageStates": {"dev": "running"}, "title": "Live pane"},
                    ],
                }),
                encoding="utf-8",
            )
            now = 2_000_000_000.0
            os.utime(state_file, (now - 10, now - 10))
            # Fresh state: dead pane becomes stale, live pane stays running
            lines_live = render_sdd_dashboard(
                str(root), {}, cols=120, max_rows=6, now=now,
                live_pane_ids=frozenset({"w9:live"}), state_max_age_sec=21600,
            )
            plain_live = "\n".join(strip_ansi(line) for line in lines_live)
            self.assertIn("u02", plain_live)
            self.assertIn("DEV⠋", plain_live)
            self.assertIn("DEV◌ stale", plain_live)
            self.assertNotIn("◌ stale ", lines_live[0])

            # Stale state file (3 days old): even live pane is reconciled to stale + header badge shown
            os.utime(state_file, (now - 3 * 86400, now - 3 * 86400))
            lines_stale = render_sdd_dashboard(
                str(root), {}, cols=120, max_rows=6, now=now,
                live_pane_ids=frozenset({"w9:live"}), state_max_age_sec=21600,
            )
            plain_stale = "\n".join(strip_ansi(line) for line in lines_stale)
            self.assertIn("stale 3d", strip_ansi(lines_stale[0]))
            self.assertNotIn("DEV⠋", plain_stale)
            self.assertIn("DEV◌ stale", plain_stale)

    def test_sdd_dashboard_explicit_plan_path_overrides_alphabetical_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_alpha = root / "context" / "changes" / "001-alpha"
            p_beta = root / "context" / "changes" / "002-beta"
            p_alpha.mkdir(parents=True)
            p_beta.mkdir(parents=True)
            (p_alpha / "plan.json").write_text(
                json.dumps({"changeSlug": "001-alpha", "units": [{"id": "a01", "title": "Alpha task"}]}),
                encoding="utf-8",
            )
            beta_plan = p_beta / "plan.json"
            beta_plan.write_text(
                json.dumps({"changeSlug": "002-beta", "units": [{"id": "b01", "title": "Beta task"}]}),
                encoding="utf-8",
            )
            lines = render_sdd_dashboard(
                str(root), {}, cols=120, max_rows=5, plan_path=str(beta_plan),
            )
            plain = "\n".join(strip_ansi(line) for line in lines)
            self.assertIn("002-beta", plain)
            self.assertIn("b01", plain)
            self.assertNotIn("001-alpha", plain)
            self.assertNotIn("a01", plain)

    def test_watchdog_handles_quota_cooldown_and_resumes_idle_lead(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = root / "session"
            session_dir.mkdir()
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            (session_dir / "session.json").write_text(
                json.dumps({"workspace_id": "w9", "lead_pane_id": "w9:p1", "project_dir": str(root)}),
                encoding="utf-8",
            )
            (orch_dir / "state.json").write_text(
                json.dumps({"units": [{"id": "u01", "status": "running", "paneId": "w9:p2"}]}),
                encoding="utf-8",
            )
            fake = FakeWatchHerdr()
            fake.pane_tails["w9:p2"] = "Error: HTTP 429 Too Many Requests - rate limit reached"
            now = [1000.0]
            dog = MarathonWatchdog(cfg=self.cfg, herdr=fake, session_dir=session_dir, clock=lambda: now[0], git_fingerprint_fn=lambda _: "abc")

            r1 = dog.step()
            self.assertEqual(r1["action"], "quota_cooldown")
            self.assertEqual(len(fake.prompts), 0)

            # While still inside cooldown window -> waits without waking
            now[0] += 300.0
            self.assertEqual(dog.step()["action"], "cooldown_wait")

            # After cooldown expires, refuses to prompt while Lead is working
            now[0] += 2000.0
            fake.lead_status = "working"
            self.assertEqual(dog.step()["action"], "cooldown_await_lead")
            self.assertEqual(len(fake.prompts), 0)

            # Once Lead becomes idle -> safely prompts Lead to resume
            fake.lead_status = "idle"
            self.assertEqual(dog.step()["action"], "quota_resumed")
            self.assertEqual(len(fake.prompts), 1)
            self.assertEqual(fake.prompts[0][0], "w9:p1")

    def test_watchdog_detects_stall_and_orphan_idle_lead(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = root / "session"
            session_dir.mkdir()
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            (session_dir / "session.json").write_text(
                json.dumps({"workspace_id": "w9", "lead_pane_id": "w9:p1", "project_dir": str(root)}),
                encoding="utf-8",
            )
            (orch_dir / "state.json").write_text(
                json.dumps({"units": [{"id": "u01", "status": "running", "paneId": "w9:p2"}]}),
                encoding="utf-8",
            )
            fake = FakeWatchHerdr()
            now = [2000.0]
            dog = MarathonWatchdog(cfg=self.cfg, herdr=fake, session_dir=session_dir, clock=lambda: now[0], git_fingerprint_fn=lambda _: "same")

            self.assertEqual(dog.step()["action"], "watching")
            now[0] += self.cfg.watchdog.stall_timeout_sec + 5
            res = dog.step()
            self.assertEqual(res["action"], "stall_woke")
            self.assertEqual(len(fake.prompts), 1)
            self.assertIn("u01", fake.prompts[0][1])

            # All workers settled -> orphan idle wakes Lead after wake_cooldown_sec
            (orch_dir / "state.json").write_text(
                json.dumps({"units": [{"id": "u01", "status": "pending"}]}),
                encoding="utf-8",
            )
            fake.worker_status = "idle"
            now[0] += 10.0
            self.assertEqual(dog.step()["action"], "watching")
            now[0] += self.cfg.watchdog.wake_cooldown_sec + 5
            res_idle = dog.step()
            self.assertEqual(res_idle["action"], "orphan_idle_woke")
            self.assertEqual(len(fake.prompts), 2)


if __name__ == "__main__":
    unittest.main()
