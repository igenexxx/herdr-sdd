"""Tests for SDD dashboard rendering and Zero-LLM Marathon Watchdog."""

from __future__ import annotations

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
from herdr_hud.config import HudConfigurationError, default_config_path, load_config
from herdr_hud.finops_view import build_failover_prompt, format_machine_badge
from herdr_hud.herdr_client import HerdrCommandError, PaneRect
from herdr_hud.resource_view import compute_live_resource_summary
from herdr_hud.runner import HudRunner
from herdr_hud.sdd import (
    _format_unit_row,
    _render_gate_pills,
    _short_model,
    render_sdd_dashboard,
)
from herdr_hud.watchdog import MarathonWatchdog, lead_is_wakeable
from herdr_hud.watchdog_filters import default_git_fingerprint, filter_non_diff_lines

_HEALTHY_MEM: Mapping[str, Any] = {
    "available_mb": 4096,
    "total_mb": 8192,
    "swap_free_mb": 4096,
    "swap_total_mb": 8192,
    "source": "stub",
}


class FakeWatchHerdr:
    def __init__(self) -> None:
        self.lead_status = "idle"
        self.worker_status = "working"
        self.worker_revision = 10
        self.pane_tails: dict[str, str] = {}
        self.pane_detections: dict[str, str] = {}
        self.detection_error: Exception | None = None
        self.detection_calls: list[tuple[str, int]] = []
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

    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str:
        self.detection_calls.append((pane_id, lines))
        if self.detection_error is not None:
            raise self.detection_error
        return self.pane_detections.get(pane_id, "")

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
            dog = MarathonWatchdog(cfg=self.cfg, herdr=fake, session_dir=session_dir, clock=lambda: now[0], git_fingerprint_fn=lambda _: "abc", mem_probe_fn=lambda: _HEALTHY_MEM)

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
            dog = MarathonWatchdog(cfg=self.cfg, herdr=fake, session_dir=session_dir, clock=lambda: now[0], git_fingerprint_fn=lambda _: "same", mem_probe_fn=lambda: _HEALTHY_MEM)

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

    def test_sdd_unit_row_renders_short_model_tier_and_role_badges(self) -> None:
        short_cases = (
            ("anthropic/claude-sonnet-4-5-20250929", "sonnet-4-5"),
            ("openrouter/google/gemini-2.5-pro-20260501", "2.5-pro"),
            ("Claude-Opus-4-20250514", "Opus-4"),
            ("claude-20250929", "claude"),
            ("openai/gpt-5.3-codex-extra-long-model-name-20261201", "gpt-5.3-codex-extr"),
            ("provider/", ""),
            ("   ", ""),
        )
        for raw, expected in short_cases:
            with self.subTest(raw=raw):
                got = _short_model(raw)
                self.assertEqual(got, expected)
                self.assertLessEqual(len(got), 18)

        row_cases = (
            (
                {"id": "u01", "role": "dev-back", "model": "anthropic/claude-sonnet-4-5-20250929", "modelTier": "paired", "title": "API"},
                "[dev-back·sonnet-4-5]",
            ),
            (
                {"id": "u02", "role": "dev-back", "model": "", "modelTier": "paired", "title": "Fallback"},
                "[dev-back·paired]",
            ),
            (
                {"id": "u03", "role": "rev", "model": None, "modelTier": "frontier", "title": "Review"},
                "[rev·frontier]",
            ),
            (
                {"id": "u04", "role": "qa", "title": "Role only"},
                "[qa]",
            ),
            (
                {"id": "u05", "role": "dev-back", "model": "provider/", "modelTier": "balanced", "title": "Empty model falls back"},
                "[dev-back·balanced]",
            ),
            (
                {"id": "u06", "role": "", "model": "openai/gpt-5.3-codex-extra-long-model-name-20261201", "title": "No role"},
                "[gpt-5.3-codex-extr]",
            ),
        )
        for unit, expected_badge in row_cases:
            with self.subTest(unit_id=unit["id"]):
                rendered = strip_ansi(_format_unit_row(unit, ""))
                self.assertIn(expected_badge, rendered)

    def test_sdd_dashboard_renders_billing_blocked_badge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            (orch_dir / "state.json").write_text(
                json.dumps({"changeSlug": "2026-12-20-demo", "units": [{"id": "u01", "role": "dev", "status": "running", "title": "Task"}]}),
                encoding="utf-8",
            )
            lines = render_sdd_dashboard(
                str(root),
                {"watchdog": {"status": "billing_blocked", "target": "w9:p2", "reason": "credit balance"}},
                cols=120,
                max_rows=5,
                now=1000.0,
            )
            self.assertIn("BILLING", strip_ansi(lines[0]))

    def test_watchdog_config_defaults_and_range_validation(self) -> None:
        self.assertEqual(self.cfg.watchdog.max_quota_cooldown_sec, 21600)
        for pat in ("resource_exhausted", "5-hour limit", "retry-after", "hit your limit", "status: 429"):
            self.assertIn(pat, self.cfg.watchdog.quota_patterns)
        self.assertEqual(
            self.cfg.watchdog.billing_patterns,
            ("credit balance", "insufficient_quota", "billing hard limit"),
        )

        base_raw = json.loads(default_config_path().read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            bad_max = json.loads(json.dumps(base_raw))
            bad_max["watchdog"]["max_quota_cooldown_sec"] = bad_max["watchdog"]["quota_cooldown_sec"] - 1
            bad_path = Path(tmp) / "bad_max.json"
            bad_path.write_text(json.dumps(bad_max), encoding="utf-8")
            with self.assertRaises(HudConfigurationError) as ctx:
                load_config(bad_path)
            self.assertEqual(ctx.exception.code, "CONFIG_OUT_OF_RANGE")

            bad_billing = json.loads(json.dumps(base_raw))
            bad_billing["watchdog"]["billing_patterns"] = []
            bad_billing_path = Path(tmp) / "bad_billing.json"
            bad_billing_path.write_text(json.dumps(bad_billing), encoding="utf-8")
            with self.assertRaises(HudConfigurationError) as ctx2:
                load_config(bad_billing_path)
            self.assertEqual(ctx2.exception.code, "CONFIG_INVALID_TYPE")

    def _setup_watchdog_env(self, root: Path, units: list[dict[str, Any]]) -> Path:
        session_dir = root / "session"
        session_dir.mkdir(exist_ok=True)
        orch_dir = root / ".orchestrator"
        orch_dir.mkdir(exist_ok=True)
        (session_dir / "session.json").write_text(
            json.dumps({"workspace_id": "w9", "lead_pane_id": "w9:p1", "project_dir": str(root)}),
            encoding="utf-8",
        )
        (orch_dir / "state.json").write_text(json.dumps({"units": units}), encoding="utf-8")
        return session_dir

    def _make_watchdog(self, fake: FakeWatchHerdr, session_dir: Path, clock_box: list[float]) -> MarathonWatchdog:
        return MarathonWatchdog(
            cfg=self.cfg,
            herdr=fake,
            session_dir=session_dir,
            clock=lambda: clock_box[0],
            git_fingerprint_fn=lambda _: "fp",
            mem_probe_fn=lambda: _HEALTHY_MEM,
        )

    def test_watchdog_blocks_wakeup_and_idle_timer_when_bg_shells_or_subagents_active(self) -> None:
        scenarios = (
            ("bg_shells", "✻ Baked for 35s · 1 shell still running\n❯"),
            ("subagents", "✻ Waiting for 2 background agents to finish\n  ◯ research  Scan codebase  1m02s"),
        )
        for label, detection_text in scenarios:
            with self.subTest(scenario=label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "pending"}])
                fake = FakeWatchHerdr()
                fake.worker_status = "idle"
                fake.pane_detections["w9:p1"] = detection_text
                now = [3000.0]
                dog = self._make_watchdog(fake, session_dir, now)

                self.assertFalse(lead_is_wakeable(fake.snapshot(), "w9:p1", fake))
                self.assertIn(("w9:p1", 25), fake.detection_calls)

                self.assertEqual(dog.step()["action"], "watching")
                self.assertIsNone(dog._lead_idle_since)
                now[0] += self.cfg.watchdog.wake_cooldown_sec + 30
                self.assertEqual(dog.step()["action"], "watching")
                self.assertIsNone(dog._lead_idle_since)
                self.assertEqual(len(fake.prompts), 0)

                # Once background work finishes, timer arms cleanly and wakes after cooldown
                fake.pane_detections["w9:p1"] = ""
                self.assertEqual(dog.step()["action"], "watching")
                self.assertEqual(dog._lead_idle_since, now[0])
                now[0] += self.cfg.watchdog.wake_cooldown_sec + 5
                self.assertEqual(dog.step()["action"], "orphan_idle_woke")
                self.assertEqual(len(fake.prompts), 1)

    def test_watchdog_blocks_stall_and_quota_resume_while_subagents_active(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "running", "paneId": "w9:p2"}])
            fake = FakeWatchHerdr()
            fake.pane_detections["w9:p1"] = "✻ Waiting for 1 background agent to finish"
            now = [3500.0]
            dog = self._make_watchdog(fake, session_dir, now)

            # Stall detected without waking Lead while subagent runs
            self.assertEqual(dog.step()["action"], "watching")
            now[0] += self.cfg.watchdog.stall_timeout_sec + 5
            self.assertEqual(dog.step()["action"], "stall_detected")
            self.assertEqual(len(fake.prompts), 0)

            # Active quota cooldown expiration also awaits Lead while subagent runs
            (session_dir / "state.json").write_text(
                json.dumps({"watchdog": {"status": "quota_cooldown", "resume_at": now[0] - 10}}),
                encoding="utf-8",
            )
            self.assertEqual(dog.step()["action"], "cooldown_await_lead")
            self.assertEqual(len(fake.prompts), 0)

    def test_watchdog_fails_closed_when_pane_read_detection_errors(self) -> None:
        errors = (
            HerdrCommandError(["pane", "read"], 1, "socket closed"),
            OSError("broken pipe"),
        )
        for err in errors:
            with self.subTest(error=type(err).__name__), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "pending"}])
                fake = FakeWatchHerdr()
                fake.worker_status = "idle"
                fake.detection_error = err
                now = [4000.0]
                dog = self._make_watchdog(fake, session_dir, now)

                self.assertFalse(lead_is_wakeable(fake.snapshot(), "w9:p1", fake))
                self.assertEqual(dog.step()["action"], "watching")
                self.assertIsNone(dog._lead_idle_since)
                now[0] += self.cfg.watchdog.wake_cooldown_sec + 30
                self.assertEqual(dog.step()["action"], "watching")
                self.assertIsNone(dog._lead_idle_since)
                self.assertEqual(len(fake.prompts), 0)

    def test_watchdog_ignores_unified_diff_lines_for_quota_and_billing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "running", "paneId": "w9:p2"}])
            fake = FakeWatchHerdr()
            fake.pane_tails["w9:p2"] = (
                "--- a/skills/herdr-hud/config/defaults.json\n"
                "+++ b/skills/herdr-hud/config/defaults.json\n"
                '+      "resource_exhausted",\n'
                '+      "status: 429",\n'
                '-      "rate limit",\n'
                '+      "credit balance",\n'
                '  +    "insufficient_quota",\n'
                '  -    "billing hard limit",\n'
                "tests passed: 30 ok"
            )
            now = [5000.0]
            dog = self._make_watchdog(fake, session_dir, now)
            res = dog.step()
            self.assertEqual(res["action"], "watching")
            saved = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["watchdog"]["status"], "watching")

    def test_watchdog_billing_hit_records_billing_blocked_without_retry_loop(self) -> None:
        billing_lines = (
            "Error: Your credit balance is too low to access the API.",
            "HTTP 429 Too Many Requests: insufficient_quota for this account",
            "Error: You have reached your billing hard limit.",
        )
        for line in billing_lines:
            with self.subTest(line=line), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "running", "paneId": "w9:p2"}])
                fake = FakeWatchHerdr()
                fake.pane_tails["w9:p2"] = line
                now = [6000.0]
                dog = self._make_watchdog(fake, session_dir, now)

                res1 = dog.step()
                self.assertEqual(res1, {"done": False, "action": "billing_blocked"})
                saved = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    saved["watchdog"],
                    {"status": "billing_blocked", "target": "w9:p2", "reason": line, "updated_at": 6000.0},
                )
                self.assertEqual(len(fake.prompts), 0)

                # Subsequent ticks after cooldown/idle never enter wakeup or retry loop
                fake.worker_status = "idle"
                now[0] += 3600.0
                res2 = dog.step()
                self.assertEqual(res2, {"done": False, "action": "billing_blocked"})
                self.assertEqual(len(fake.prompts), 0)
                saved2 = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))
                self.assertEqual(saved2["watchdog"]["status"], "billing_blocked")

    def test_watchdog_parses_and_clamps_relative_quota_durations(self) -> None:
        cases = (
            ("retry_in_h_m", "Error: RESOURCE_EXHAUSTED, retry in 2h30m", 9000),
            ("retry_after_multiline", "Error: status: 429\nRetry-After: 120", 120),
            ("retry_in_h_m_s", "5-hour limit reached; please retry in 1h 5m 10s", 3910),
            ("clamp_floor_retry_in", "Error: hit your limit, retry in 10s", 30),
            ("clamp_floor_retry_after", "Retry-After: 0", 30),
            ("clamp_ceiling_retry_in", "Error: rate limit, retry in 10h", 21600),
            ("clamp_ceiling_retry_after", "Retry-After: 99999", 21600),
            ("fallback_no_duration", "Error: status: 429 too many requests", 1800),
            ("fallback_http_date", "Retry-After: Wed, 21 Oct 2026 07:28:00 GMT", 1800),
            ("fallback_milliseconds", "Error: rate limit, retry in 500ms", 1800),
            ("fallback_non_numeric", "Error: rate limit, retry in a moment", 1800),
            ("ignore_stale_earlier_duration", "Error: rate limit, retry in 4h\nok\nError: status: 429", 1800),
        )
        for name, tail, expected_sec in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "running", "paneId": "w9:p2"}])
                fake = FakeWatchHerdr()
                fake.pane_tails["w9:p2"] = tail
                now = [7000.0]
                dog = self._make_watchdog(fake, session_dir, now)

                res = dog.step()
                self.assertEqual(res["action"], "quota_cooldown")
                saved = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["watchdog"]["resume_at"], 7000.0 + expected_sec)

    def test_filter_non_diff_lines_3_state_matrix_and_bulleted_errors(self) -> None:
        cases = (
            (
                "bulleted_quota_outside_diff",
                "- Error: HTTP 429 Too Many Requests\n  - retry-after: 90\n",
                ["- Error: HTTP 429 Too Many Requests", "- retry-after: 90"],
            ),
            (
                "counted_hunk_with_blank_context_then_bulleted_error",
                (
                    "diff --git a/cfg.json b/cfg.json\n"
                    "index 111..222 100644\n"
                    "--- a/cfg.json\n"
                    "+++ b/cfg.json\n"
                    "@@ -10,4 +10,5 @@\n"
                    " context line 1\n"
                    "\n"
                    '- "status: 429",\n'
                    '+ "credit balance",\n'
                    '+ "resource_exhausted",\n'
                    " context line 2\n"
                    "- Error: HTTP 429 Too Many Requests\n"
                ),
                ["- Error: HTTP 429 Too Many Requests"],
            ),
            (
                "counted_hunk_zero_old_count_addition_only",
                (
                    "diff --git a/new.py b/new.py\n"
                    "new file mode 100644\n"
                    "--- /dev/null\n"
                    "+++ b/new.py\n"
                    "@@ -0,0 +1,2 @@\n"
                    "+credit balance\n"
                    "+status: 429\n"
                    "- Error: HTTP 429\n"
                ),
                ["- Error: HTTP 429"],
            ),
            (
                "counted_hunk_omitted_counts_and_no_newline_marker",
                (
                    "@@ -5 +5 @@\n"
                    "-rate limit\n"
                    "\\ No newline at end of file\n"
                    "+ok\n"
                    "\\ No newline at end of file\n"
                    "- Error: insufficient_quota\n"
                ),
                ["- Error: insufficient_quota"],
            ),
            (
                "uncounted_headerless_diff_exits_on_blank_and_prompt",
                (
                    "--- a/a.json\n"
                    "+++ b/a.json\n"
                    '  + "status: 429"\n'
                    '  - "credit balance"\n'
                    "\n"
                    "- Error: HTTP 429\n"
                    "--- a/b.json\n"
                    "+++ b/b.json\n"
                    '+ "rate limit"\n'
                    "❯ pytest\n"
                    "- Error: resource_exhausted\n"
                ),
                ["- Error: HTTP 429", "❯ pytest", "- Error: resource_exhausted"],
            ),
            (
                "rename_only_and_binary_headers_do_not_swallow_following_error",
                (
                    "diff --git a/old.png b/new.png\n"
                    "similarity index 100%\n"
                    "rename from old.png\n"
                    "rename to new.png\n"
                    "- Error: HTTP 429\n"
                ),
                ["- Error: HTTP 429"],
            ),
            (
                "truncated_counted_hunk_interrupted_by_non_diff_error",
                (
                    "@@ -1,5 +1,5 @@\n"
                    '- "status: 429"\n'
                    "Error: credit balance exhausted\n"
                ),
                ["Error: credit balance exhausted"],
            ),
        )
        for name, raw, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(filter_non_diff_lines(raw), expected)

        # End-to-end watchdog verifies bulleted "- Error: HTTP 429" triggers quota_cooldown
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "running", "paneId": "w9:p2"}])
            fake = FakeWatchHerdr()
            fake.pane_tails["w9:p2"] = (
                "@@ -1,2 +1,2 @@\n"
                " keep\n"
                '- "credit balance"\n'
                '+ "ok"\n'
                "- Error: HTTP 429 Too Many Requests\n"
            )
            now = [8000.0]
            dog = self._make_watchdog(fake, session_dir, now)
            res = dog.step()
            self.assertEqual(res["action"], "quota_cooldown")

    def test_sdd_gate_pills_strip_gate_number_prefix(self) -> None:
        unit_stages = {
            "status": "running",
            "stageStates": {
                "G2-socket": "pass",
                "G2-plugin": "running",
                "G2-hooks": "fail",
                "G10-e2e": "pending",
                "qa": "pass",
            },
        }
        rendered_stages = strip_ansi(_render_gate_pills(unit_stages))
        self.assertEqual(rendered_stages, "SOC✓ PLU⠋ HOO✗ E2E○ QA✓")
        self.assertNotIn("G2-", rendered_stages)

        unit_required = {
            "status": "pending",
            "requiredGates": ["G2-socket", "G2-plugin", "G2-hooks", "G2-"],
        }
        rendered_req = strip_ansi(_render_gate_pills(unit_required))
        self.assertEqual(rendered_req, "SOC○ PLU○ HOO○ G2-○")

    def test_sdd_dashboard_renders_finops_budget_failover_and_override_badges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "session"
            sdir.mkdir()
            change_dir = root / "context" / "changes" / "2026-12-20-finops"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-20-finops",
                    "tier": "M",
                    "budgetUsd": 10.0,
                    "units": [
                        {"id": "u01", "title": "Collector", "role": "dev-back", "budgetUsd": 3.0},
                        {"id": "u02", "title": "View", "role": "dev-back"},
                    ],
                }),
                encoding="utf-8",
            )
            (sdir / "finops.json").write_text(
                json.dumps({
                    "total_usd": 12.5,
                    "cache_hit_ratio": 0.72,
                    "by_unit": {"u01": {"cost_usd": 2.0}, "u02": {"cost_usd": 10.5}},
                }),
                encoding="utf-8",
            )
            # Plan-level breach + failover badge; deduplicates duplicate ⚠ BUDGET
            lines_breach = render_sdd_dashboard(
                str(root),
                {"watchdog": {"status": "budget_exceeded", "root_exceeded": True, "total_usd": 12.5, "budget_usd": 10.0}},
                cols=160,
                max_rows=5,
                now=1000.0,
                session_dir=sdir,
            )
            header_breach = strip_ansi(lines_breach[0])
            self.assertIn("⚠ BUDGET $12.50/$10.00", header_breach)
            self.assertEqual(header_breach.count("⚠ BUDGET"), 1)

            # Runtime budget_override_usd clears ⚠ BUDGET and renders normal FinOps + ↻ FAILOVER badge
            lines_over = render_sdd_dashboard(
                str(root),
                {
                    "budget_override_usd": 25.0,
                    "watchdog": {"status": "quota_failover", "failed_kind": "agy", "fallback_kind": "copilot"},
                },
                cols=160,
                max_rows=5,
                now=1000.0,
                session_dir=sdir,
            )
            header_over = strip_ansi(lines_over[0])
            self.assertIn("$12.50/$25.00", header_over)
            self.assertIn("72% cache", header_over)
            self.assertIn("↻ FAILOVER agy→copilot", header_over)
            self.assertNotIn("⚠ BUDGET", header_over)

            # Unit-only breach renders ⚠ BUDGET <uid> $X.XX/$Y.YY
            (sdir / "finops.json").write_text(
                json.dumps({"total_usd": 4.0, "cache_hit_ratio": 0.5, "by_unit": {"u01": {"cost_usd": 3.5}}}),
                encoding="utf-8",
            )
            lines_unit = render_sdd_dashboard(str(root), {}, cols=160, max_rows=5, now=1000.0, session_dir=sdir)
            self.assertIn("⚠ BUDGET u01 $3.50/$3.00", strip_ansi(lines_unit[0]))

    def test_sdd_dashboard_renders_slice_session_tokens_unit_finops_and_frozen_durations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "session"
            sdir.mkdir()
            change_dir = root / "context" / "changes" / "2026-12-20-otlp"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-20-otlp",
                    "tier": "S",
                    "units": [
                        {"id": "u01", "title": "Done unit", "role": "dev-back"},
                        {"id": "u02", "title": "Live unit", "role": "dev-back"},
                    ],
                }),
                encoding="utf-8",
            )
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            (orch_dir / "state.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-20-otlp",
                    "units": [
                        {"id": "u01", "status": "done", "durationSec": 95},
                        {"id": "u02", "status": "running", "startedAt": 1000.0},
                    ],
                }),
                encoding="utf-8",
            )
            (sdir / "finops.json").write_text(
                json.dumps({
                    "total_usd": 1.25,
                    "total_tokens": 120_000,
                    "cache_hit_ratio": 0.5,
                    "by_unit": {
                        "u01": {"cost_usd": 0.18, "total_tokens": 42_100},
                        "u02": {"cost_usd": 0.07, "total_tokens": 7_900},
                    },
                    "by_slice": {
                        "2026-12-20-otlp": {"cost_usd": 0.25, "total_tokens": 50_000, "units": ["u01", "u02"]},
                    },
                }),
                encoding="utf-8",
            )
            lines_t1 = [strip_ansi(x) for x in render_sdd_dashboard(str(root), {}, cols=180, max_rows=5, now=1060.0, session_dir=sdir)]
            self.assertIn("slice 50.0k / Σ 120.0k tok · $1.25 · 50% cache", lines_t1[0])
            u01_t1 = next(x for x in lines_t1 if "u01" in x)
            u02_t1 = next(x for x in lines_t1 if "u02" in x)
            self.assertIn("1m35s", u01_t1)
            self.assertIn("42.1k/$0.18", u01_t1)
            self.assertIn("1m00s", u02_t1)
            self.assertIn("7.9k/$0.07", u02_t1)

            # Advance now by +10000s: done unit stays frozen at 1m35s, running unit advances!
            lines_t2 = [strip_ansi(x) for x in render_sdd_dashboard(str(root), {}, cols=180, max_rows=5, now=11060.0, session_dir=sdir)]
            u01_t2 = next(x for x in lines_t2 if "u01" in x)
            u02_t2 = next(x for x in lines_t2 if "u02" in x)
            self.assertIn("1m35s", u01_t2)
            self.assertNotIn("1m00s", u02_t2)
            self.assertIn("2h47m", u02_t2)

    def test_watchdog_budget_breaker_preempts_cooldown_wakes_once_and_unpauses_on_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change_dir = root / "context" / "changes" / "2026-12-20-cap"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-20-cap",
                    "budgetUsd": 5.0,
                    "units": [{"id": "u01", "title": "Work", "budgetUsd": 2.0}],
                }),
                encoding="utf-8",
            )
            session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "running", "paneId": "w9:p2"}])
            # Pre-existing active quota_cooldown must be preempted by budget_exceeded
            (session_dir / "state.json").write_text(
                json.dumps({"watchdog": {"status": "quota_cooldown", "resume_at": 99999.0}}),
                encoding="utf-8",
            )
            (session_dir / "finops.json").write_text(
                json.dumps({"total_usd": 6.25, "by_unit": {"u01": {"cost_usd": 6.25}}}),
                encoding="utf-8",
            )
            fake = FakeWatchHerdr()
            now = [9000.0]
            dog = self._make_watchdog(fake, session_dir, now)

            # First breach: preempts cooldown, wakes idle Lead once, persists budget_exceeded
            res1 = dog.step()
            self.assertEqual(res1, {"done": False, "action": "budget_exceeded"})
            self.assertEqual(len(fake.prompts), 1)
            self.assertIn("budget exceeded", fake.prompts[0][1].lower())
            saved = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["watchdog"]["status"], "budget_exceeded")
            self.assertTrue(saved["watchdog"]["alerted"])

            # Subsequent ticks stay paused without repeating prompts
            now[0] += 500.0
            res2 = dog.step()
            self.assertEqual(res2, {"done": False, "action": "budget_exceeded"})
            self.assertEqual(len(fake.prompts), 1)

            # Human raises budget_override_usd + unit override -> watchdog unpauses cleanly
            saved["budget_override_usd"] = 20.0
            saved["unit_budget_overrides"] = {"u01": 10.0}
            (session_dir / "state.json").write_text(json.dumps(saved), encoding="utf-8")
            now[0] += 50.0
            res3 = dog.step()
            self.assertEqual(res3, {"done": False, "action": "watching"})

    def test_watchdog_worker_429_failover_retries_busy_lead_and_keeps_lead_on_cooldown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change_dir = root / "context" / "changes" / "2026-12-20-fo"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-20-fo",
                    "defaultKind": "agy",
                    "fallbackKinds": ["copilot", "claude"],
                    "units": [{"id": "u01", "title": "Back", "kind": "agy"}],
                }),
                encoding="utf-8",
            )
            session_dir = self._setup_watchdog_env(
                root,
                [{"id": "u01", "status": "running", "paneId": "w9:p2", "kind": "agy"}],
            )
            fake = FakeWatchHerdr()
            fake.lead_status = "working"
            fake.pane_tails["w9:p2"] = "Error: HTTP 429 Too Many Requests - rate limit reached"
            now = [10000.0]
            dog = self._make_watchdog(fake, session_dir, now)

            # Tick 1: Lead is busy -> persists quota_failover with woke=False
            r1 = dog.step()
            self.assertEqual(r1, {"done": False, "action": "quota_failover"})
            self.assertEqual(len(fake.prompts), 0)
            wd1 = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd1["status"], "quota_failover")
            self.assertEqual(wd1["target"], "w9:p2")
            self.assertEqual(wd1["failed_kind"], "agy")
            self.assertEqual(wd1["fallback_kind"], "copilot")
            self.assertFalse(wd1["woke"])

            # Tick 2: Lead still busy -> awaits Lead inside _handle_active_cooldown
            now[0] += 30.0
            self.assertEqual(dog.step(), {"done": False, "action": "failover_await_lead"})
            self.assertEqual(len(fake.prompts), 0)

            # Tick 3: Lead becomes idle -> wakes Lead with failover instruction & marks woke=True
            fake.lead_status = "idle"
            now[0] += 30.0
            self.assertEqual(dog.step(), {"done": False, "action": "quota_failover"})
            self.assertEqual(len(fake.prompts), 1)
            self.assertIn("--blocked-kind agy", fake.prompts[0][1])
            self.assertIn("copilot", fake.prompts[0][1])
            wd3 = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertTrue(wd3["woke"])

            # Tick 4: Already woken -> returns to normal watching without double-waking
            now[0] += 30.0
            self.assertEqual(dog.step()["action"], "watching")
            self.assertEqual(len(fake.prompts), 1)

            # Skips blockedKinds (picks claude when copilot is blocked), then falls back to quota_cooldown when exhausted
            (root / ".orchestrator" / "state.json").write_text(
                json.dumps({
                    "blockedKinds": ["copilot"],
                    "units": [{"id": "u02", "status": "running", "paneId": "w9:p2", "kind": "agy"}],
                }),
                encoding="utf-8",
            )
            fake.pane_tails["w9:p2"] = "Error: resource_exhausted retry in 60s"
            now[0] += self.cfg.watchdog.wake_cooldown_sec + 5
            self.assertEqual(dog.step(), {"done": False, "action": "quota_failover"})
            wd_second = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd_second["fallback_kind"], "claude")
            self.assertTrue(wd_second["woke"])

            (root / ".orchestrator" / "state.json").write_text(
                json.dumps({
                    "blockedKinds": ["copilot", "claude"],
                    "units": [{"id": "u03", "status": "running", "paneId": "w9:p2", "kind": "agy"}],
                }),
                encoding="utf-8",
            )
            fake.pane_tails["w9:p2"] = "Error: status: 429 retry in 90s"
            now[0] += 30.0
            self.assertEqual(dog.step()["action"], "quota_cooldown")

        # Lead pane itself hitting 429 MUST stay on quota_cooldown even when fallbackKinds exist
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            change_dir = root / "context" / "changes" / "2026-12-20-lead429"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-20-lead429",
                    "fallbackKinds": ["copilot"],
                    "units": [{"id": "u01", "title": "Work"}],
                }),
                encoding="utf-8",
            )
            session_dir = self._setup_watchdog_env(root, [{"id": "u01", "status": "pending"}])
            fake = FakeWatchHerdr()
            fake.lead_status = "idle"
            fake.pane_tails["w9:p1"] = "Error: HTTP 429 Too Many Requests"
            now = [11000.0]
            dog = self._make_watchdog(fake, session_dir, now)
            res = dog.step()
            self.assertEqual(res["action"], "quota_cooldown")
            wd = json.loads((session_dir / "state.json").read_text(encoding="utf-8"))["watchdog"]
            self.assertEqual(wd["status"], "quota_cooldown")
            self.assertEqual(wd["target"], "w9:p1")

    def test_default_git_fingerprint_pure_jj_workspace_and_unreadable_vcs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Plain non-VCS directory (no .git, no .jj): git rev-parse HEAD returns non-zero -> ""
            plain_dir = root / "not-a-repo"
            plain_dir.mkdir()
            self.assertEqual(default_git_fingerprint(str(plain_dir)), "")
            self.assertEqual(default_git_fingerprint(""), "")
            self.assertEqual(default_git_fingerprint(str(root / "missing")), "")

            # Pure .jj workspace without .git
            jj_wt = root / "jj-only"
            checkout = jj_wt / ".jj" / "working_copy" / "checkout"
            checkout.parent.mkdir(parents=True)
            checkout.write_bytes(b"state-v1")

            seen_cmds: list[list[str]] = []

            def _fake_jj_ok(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
                seen_cmds.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="deadbeef0001\n", stderr="")

            with mock.patch("herdr_hud.watchdog_filters.subprocess.run", side_effect=_fake_jj_ok):
                fp1 = default_git_fingerprint(str(jj_wt))
            self.assertEqual(len(fp1), 12)
            self.assertEqual(
                seen_cmds[-1],
                ["jj", "-R", str(jj_wt), "--ignore-working-copy", "log", "--no-graph", "-r", "@", "-T", "commit_id"],
            )

            # Updating @ commit_id changes fingerprint
            with mock.patch(
                "herdr_hud.watchdog_filters.subprocess.run",
                return_value=subprocess.CompletedProcess(["jj"], 0, stdout="deadbeef0002\n", stderr=""),
            ):
                fp2 = default_git_fingerprint(str(jj_wt))
            self.assertNotEqual(fp1, fp2)

            # Updating .jj/working_copy/checkout size/mtime changes fingerprint even with same commit_id
            checkout.write_bytes(b"state-v2-longer")
            st = checkout.stat()
            os.utime(checkout, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
            with mock.patch(
                "herdr_hud.watchdog_filters.subprocess.run",
                return_value=subprocess.CompletedProcess(["jj"], 0, stdout="deadbeef0002\n", stderr=""),
            ):
                fp3 = default_git_fingerprint(str(jj_wt))
            self.assertNotEqual(fp2, fp3)

            # When jj CLI is missing, readable checkout metadata still fingerprints; empty .jj returns ""
            with mock.patch("herdr_hud.watchdog_filters.subprocess.run", side_effect=FileNotFoundError("jj")):
                fp_checkout_only = default_git_fingerprint(str(jj_wt))
                self.assertEqual(len(fp_checkout_only), 12)

                empty_jj = root / "empty-jj"
                (empty_jj / ".jj").mkdir(parents=True)
                self.assertEqual(default_git_fingerprint(str(empty_jj)), "")

            # Broken git worktree (rev-parse HEAD non-zero or status non-zero) returns ""
            git_wt = root / "broken-git"
            git_wt.mkdir()
            with mock.patch(
                "herdr_hud.watchdog_filters.subprocess.run",
                return_value=subprocess.CompletedProcess(["git"], 128, stdout="", stderr="fatal"),
            ):
                self.assertEqual(default_git_fingerprint(str(git_wt)), "")

    def test_watchdog_no_false_stall_on_unreadable_vcs_and_tracks_pure_jj_workspace(self) -> None:
        stall_sec = self.cfg.watchdog.stall_timeout_sec
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain_wt = root / "unreadable-vcs"
            plain_wt.mkdir()
            session_dir = self._setup_watchdog_env(
                root,
                [{"id": "u01", "status": "running", "paneId": "w9:p2", "worktree": str(plain_wt)}],
            )
            fake = FakeWatchHerdr()
            now = [12000.0]
            dog = MarathonWatchdog(
                cfg=self.cfg,
                herdr=fake,
                session_dir=session_dir,
                clock=lambda: now[0],
                git_fingerprint_fn=default_git_fingerprint,
                mem_probe_fn=lambda: _HEALTHY_MEM,
            )

            # Worker actively streams beyond stall_sec * 2 while VCS fingerprint is "" -> no false stall
            self.assertEqual(dog.step()["action"], "watching")
            for _ in range(4):
                now[0] += stall_sec * 0.75
                fake.worker_revision += 1
                self.assertEqual(dog.step()["action"], "watching")
            self.assertEqual(len(fake.prompts), 0)

            # Genuine stall (no pane revision updates for >= stall_sec) STILL wakes Lead
            now[0] += stall_sec + 5
            self.assertEqual(dog.step()["action"], "stall_woke")
            self.assertEqual(len(fake.prompts), 1)

        # Pure .jj workspace: changing checkout keeps unit alive; frozen non-empty jj fp triggers 2x stall
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jj_wt = root / "jj-wt"
            checkout = jj_wt / ".jj" / "working_copy" / "checkout"
            checkout.parent.mkdir(parents=True)
            checkout.write_bytes(b"step0")
            session_dir = self._setup_watchdog_env(
                root,
                [{"id": "u02", "status": "running", "paneId": "w9:p2", "worktree": str(jj_wt)}],
            )
            fake = FakeWatchHerdr()
            now = [13000.0]
            dog = MarathonWatchdog(
                cfg=self.cfg,
                herdr=fake,
                session_dir=session_dir,
                clock=lambda: now[0],
                git_fingerprint_fn=default_git_fingerprint,
                mem_probe_fn=lambda: _HEALTHY_MEM,
            )
            with mock.patch("herdr_hud.watchdog_filters.subprocess.run", side_effect=FileNotFoundError("jj")):
                self.assertEqual(dog.step()["action"], "watching")
                now[0] += stall_sec * 1.5
                fake.worker_revision += 1
                checkout.write_bytes(b"step1-updated")
                st = checkout.stat()
                os.utime(checkout, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
                self.assertEqual(dog.step()["action"], "watching")

                # Freeze checkout while pane keeps spinning beyond 2 * stall_sec -> detected as stall
                now[0] += stall_sec * 1.2
                fake.worker_revision += 1
                self.assertEqual(dog.step()["action"], "watching")
                now[0] += stall_sec * 1.0
                fake.worker_revision += 1
                self.assertEqual(dog.step()["action"], "stall_woke")
                self.assertEqual(len(fake.prompts), 1)

    def test_build_failover_prompt_strips_ansi_and_control_characters(self) -> None:
        prompt = build_failover_prompt(
            "\x1b[31mw9:p2\x1b[0m\r\n",
            "\x1b[1magy\x07\x00\n",
            "copilot\x1b]0;title\x07\t",
        )
        self.assertNotIn("\x1b", prompt)
        self.assertNotIn("\r", prompt)
        self.assertNotIn("\n", prompt)
        self.assertNotIn("\x07", prompt)
        self.assertNotIn("\x00", prompt)
        self.assertNotIn("\t", prompt)
        self.assertIn("Worker w9:p2 (agy)", prompt)
        self.assertIn("--blocked-kind agy to failover to copilot", prompt)

        # Length capped at 32 chars and empty/control-only inputs fall back to "?"
        long_prompt = build_failover_prompt("p" * 50, "\x00\x1b[31m\x1b[0m", "k" * 50)
        self.assertIn(f"Worker {'p' * 32} (?)", long_prompt)
        self.assertIn(f"--blocked-kind ? to failover to {'k' * 32}", long_prompt)

    def test_format_machine_badge_sanitizes_ansi_control_chars_and_truncates(self) -> None:
        cases = (
            ("gpu-01", "@gpu-01"),
            ("  eu.build_2  ", "@eu.build_2"),
            ("\x1b[31mgpu-1\x1b[0m\r\n\x07", "@gpu-1"),
            ("box\x1b]0;pwn\x07-2\x00\t", "@box-2"),
            ("m" * 30, "@" + ("m" * 20)),
            ("", ""),
            ("   \t\r\n  ", ""),
            ("\x1b[31m\x1b[0m\x00\x07", ""),
            (None, ""),
            (123, ""),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                got = format_machine_badge(raw)
                self.assertEqual(got, expected)
                self.assertNotIn("\x1b", got)
                self.assertNotIn("\r", got)
                self.assertNotIn("\n", got)

    def test_sdd_dashboard_renders_machine_badge_and_skips_local_stale_for_remote_units(self) -> None:
        row_remote = strip_ansi(_format_unit_row(
            {
                "id": "u03", "role": "dev-back", "modelTier": "paired", "status": "running",
                "machine": "\x1b[31mgpu-01\x1b[0m\r\n", "stageStates": {"dev": "running"}, "title": "Remote task",
            },
            "",
        ))
        self.assertIn("@gpu-01", row_remote)
        self.assertNotIn("\x1b", row_remote)
        self.assertNotIn("\r", row_remote)

        row_blank_machine = strip_ansi(_format_unit_row(
            {"id": "u04", "role": "qa", "status": "pending", "machine": "\x1b[31m\x1b[0m\t", "title": "Local"},
            "",
        ))
        self.assertNotIn("@", row_blank_machine)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            state_file = orch_dir / "state.json"
            state_file.write_text(
                json.dumps({
                    "changeSlug": "2026-12-20-remote",
                    "units": [
                        {
                            "id": "u01", "status": "running", "paneId": "remote:p9",
                            "machine": "gpu-01", "worktree": str(root),
                            "stageStates": {"dev": "running"}, "title": "Remote live",
                        },
                        {
                            "id": "u02", "status": "running", "paneId": "w9:dead",
                            "stageStates": {"dev": "running"}, "title": "Local dead",
                        },
                        {
                            "id": "u03", "status": "running", "paneId": "w9:dead2",
                            "machine": "\x1b[31m\x1b[0m\t",
                            "stageStates": {"dev": "running"}, "title": "Control-only machine",
                        },
                    ],
                }),
                encoding="utf-8",
            )
            now = 2_000_000_000.0
            os.utime(state_file, (now - 10, now - 10))
            with mock.patch("herdr_hud.sdd._short_worktree_diff", return_value="+99 -1") as mock_diff:
                lines_fresh = render_sdd_dashboard(
                    str(root), {}, cols=140, max_rows=6, now=now,
                    live_pane_ids=frozenset({"w9:local-only"}), state_max_age_sec=21600,
                )
            # Remote unit skips local git diff invocation
            mock_diff.assert_not_called()
            rows_by_uid = {
                strip_ansi(ln).split()[1]: strip_ansi(ln)
                for ln in lines_fresh[1:]
            }
            # Remote running unit stays running with @gpu-01 badge (not falsely flipped to stale!)
            self.assertIn("@gpu-01", rows_by_uid["u01"])
            self.assertIn("DEV⠋", rows_by_uid["u01"])
            self.assertNotIn("stale", rows_by_uid["u01"])
            # Local dead unit and control-only machine unit still flip to stale
            self.assertIn("DEV◌ stale", rows_by_uid["u02"])
            self.assertIn("DEV◌ stale", rows_by_uid["u03"])
            self.assertNotIn("@", rows_by_uid["u03"])

            # Genuinely stale state.json (3 days old) still marks remote unit stale
            os.utime(state_file, (now - 3 * 86400, now - 3 * 86400))
            lines_old = render_sdd_dashboard(
                str(root), {}, cols=140, max_rows=6, now=now,
                live_pane_ids=frozenset({"w9:local-only"}), state_max_age_sec=21600,
            )
            self.assertIn("stale 3d", strip_ansi(lines_old[0]))
            old_u01 = next(strip_ansi(ln) for ln in lines_old[1:] if "u01" in strip_ansi(ln))
            self.assertIn("DEV◌ stale", old_u01)

    def test_sdd_dashboard_renders_resource_guard_badges_in_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            (orch_dir / "state.json").write_text(
                json.dumps({"changeSlug": "2026-12-21-oom", "units": [{"id": "u01", "role": "dev", "status": "running", "title": "Task"}]}),
                encoding="utf-8",
            )
            mem_hdr = strip_ansi(render_sdd_dashboard(
                str(root), {"watchdog": {"status": "low_memory", "available_mb": 640}}, cols=140, max_rows=4, now=1000.0,
            )[0])
            self.assertIn("⚠ MEM 640M", mem_hdr)

            wip_hdr = strip_ansi(render_sdd_dashboard(
                str(root),
                {"watchdog": {"status": "worker_limit_exceeded", "live_workers": 4, "max_live_workers": 3}},
                cols=140, max_rows=4, now=1000.0,
            )[0])
            self.assertIn("⚠ WIP 4/3", wip_hdr)

            reap_hdr = strip_ansi(render_sdd_dashboard(
                str(root), {"watchdog": {"status": "watching", "reaped_count": 2}}, cols=140, max_rows=4, now=1000.0,
            )[0])
            self.assertIn("🛡 Watchdog", reap_hdr)
            self.assertIn("♻ 2 reaped", reap_hdr)

    def test_tier_m_hud_runner_and_sdd_dashboard_render_live_wip_and_hibernated_without_watchdog_or_subprocesses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / "session"
            sdir.mkdir()
            change_dir = root / "context" / "changes" / "2026-12-21-hib"
            change_dir.mkdir(parents=True)
            (change_dir / "plan.json").write_text(
                json.dumps({
                    "changeSlug": "2026-12-21-hib",
                    "tier": "M",
                    "units": [
                        {"id": "u01", "title": "Back 1", "role": "dev-back"},
                        {"id": "u02", "title": "Back 2", "role": "dev-back"},
                        {"id": "u03", "title": "Back 3", "role": "dev-back"},
                        {"id": "u04", "title": "Idle merged 1", "role": "dev-back"},
                        {"id": "u05", "title": "Idle merged 2", "role": "dev-back"},
                    ],
                }),
                encoding="utf-8",
            )
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            orch_state = {
                "changeSlug": "2026-12-21-hib",
                "tier": "M",
                "units": [
                    {"id": "u01", "status": "running", "paneId": "w9:p2"},
                    {"id": "u02", "status": "running", "paneId": "w9:p3"},
                    {"id": "u03", "status": "running", "paneId": "w9:p4"},
                    {"id": "u04", "status": "merged", "paneId": "w9:p5"},
                    {"id": "u05", "status": "merged", "paneId": "w9:p6"},
                ],
                "hibernatedSessions": {
                    "u06": {"unitId": "u06", "sessionId": "sess-06"},
                    "u07": {"unitId": "u07", "sessionId": "sess-07"},
                },
            }
            (orch_dir / "state.json").write_text(json.dumps(orch_state), encoding="utf-8")
            (sdir / "session.json").write_text(
                json.dumps({
                    "workspace_id": "w9", "tab_id": "w9:t1", "lead_pane_id": "w9:p1", "hud_pane_id": "w9:hud",
                    "project_dir": str(root), "sdd_enabled": True, "started_at": 1000.0,
                }),
                encoding="utf-8",
            )
            # Empty watchdog entry (Tier M without herdr-hud watch!)
            (sdir / "state.json").write_text(json.dumps({"goal": "Tier M Live WIP"}), encoding="utf-8")

            snap_payload = {
                "workspaces": [{"workspace_id": "w9"}],
                "tabs": [{"tab_id": "w9:t1", "workspace_id": "w9", "label": "lead"}],
                "panes": [
                    {"pane_id": pid, "workspace_id": "w9", "tab_id": "w9:t1"}
                    for pid in ("w9:p1", "w9:hud", "w9:p2", "w9:p3", "w9:p4", "w9:p5", "w9:p6")
                ],
                "agents": [
                    {"pane_id": "w9:p1", "workspace_id": "w9", "agent": "agy", "agent_status": "working"},
                    {"pane_id": "w9:p2", "workspace_id": "w9", "agent": "agy", "agent_status": "working"},
                    {"pane_id": "w9:p3", "workspace_id": "w9", "agent": "agy", "agent_status": "working"},
                    {"pane_id": "w9:p4", "workspace_id": "w9", "agent": "agy", "agent_status": "working"},
                    {"pane_id": "w9:p5", "workspace_id": "w9", "agent": "agy", "agent_status": "idle"},
                    {"pane_id": "w9:p6", "workspace_id": "w9", "agent": "agy", "agent_status": "done"},
                ],
            }

            class _TierMHerdr(FakeWatchHerdr):
                def snapshot(self) -> Mapping[str, Any]:
                    return snap_payload

            runner = HudRunner(
                cfg=self.cfg, herdr=_TierMHerdr(), session_dir=sdir,
                clock=lambda: 1005.0, size_fn=lambda: (160, 8),
            )
            with (
                mock.patch.dict(os.environ, {"HERDR_PANE_ID": ""}),
                mock.patch("subprocess.run", side_effect=AssertionError("subprocess.run must not run in 1 Hz HUD")) as no_sub,
            ):
                frame = runner.render_once(tick=1)
                plain_frame = strip_ansi(frame)
                self.assertIn("⚠ WIP 5/3·2 idle", plain_frame)
                self.assertIn("💤 2 hib", plain_frame)

                written_snap = json.loads((sdir / "snapshot.json").read_text(encoding="utf-8"))
                self.assertEqual(written_snap["live_resources"], {
                    "live_workers": 5, "max_live_workers": 3, "global_agents": 6, "max_global_agents": 6,
                    "reapable_count": 2, "hibernated_count": 2, "wip_exceeded": True,
                })

                # Direct render_sdd_dashboard() with live_resources=None still surfaces fallback 💤 2 hib from state.json
                fallback_hdr = strip_ansi(render_sdd_dashboard(str(root), {}, cols=160, max_rows=5, now=1005.0)[0])
                self.assertIn("💤 2 hib", fallback_hdr)
                self.assertNotIn("⚠ WIP", fallback_hdr)

                # Direct render_sdd_dashboard() with explicit live_resources renders both badges; watchdog takes precedence
                live_res = compute_live_resource_summary(
                    snap_payload, orch_state, workspace_id="w9", lead_pane_id="w9:p1", hud_pane_id="w9:hud",
                )
                wd_hdr = strip_ansi(render_sdd_dashboard(
                    str(root), {"watchdog": {"status": "low_memory", "available_mb": 420}},
                    cols=160, max_rows=5, now=1005.0, live_resources=live_res,
                )[0])
                self.assertIn("⚠ MEM 420M", wd_hdr)
                self.assertIn("💤 2 hib", wd_hdr)
                self.assertNotIn("⚠ WIP", wd_hdr)

                # Non-SDD session exposes live_resources from snapshot without leaking .orchestrator hibernatedSessions
                (sdir / "session.json").write_text(
                    json.dumps({
                        "workspace_id": "w9", "tab_id": "w9:t1", "lead_pane_id": "w9:p1", "hud_pane_id": "w9:hud",
                        "project_dir": str(root), "sdd_enabled": False, "started_at": 1000.0,
                    }),
                    encoding="utf-8",
                )
                runner.render_once(tick=2)
                non_sdd_snap = json.loads((sdir / "snapshot.json").read_text(encoding="utf-8"))
                self.assertEqual(non_sdd_snap["live_resources"]["hibernated_count"], 0)
                self.assertEqual(non_sdd_snap["live_resources"]["reapable_count"], 0)
                self.assertEqual(non_sdd_snap["live_resources"]["live_workers"], 5)
                no_sub.assert_not_called()


if __name__ == "__main__":
    unittest.main()
