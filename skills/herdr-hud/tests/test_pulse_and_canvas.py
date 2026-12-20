"""Tests for Layer 1 Pulse Bar and Layer 2 Generative Canvas."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from herdr_hud.ansi import (
    auto_progress_bar,
    format_progress_bar,
    strip_ansi,
    visible_width,
)
from herdr_hud.canvas import (
    CanvasContext,
    discover_renderer,
    is_full_frame_renderer,
    render_canvas,
)
from herdr_hud.config import load_config
from herdr_hud.herdr_insights import extract_workspace_tabs, parse_pane_detection
from herdr_hud.pulse import (
    StatusClockTracker,
    WorkerBadgeData,
    build_utility_workers,
    extract_workspace_workers,
    parse_bg_shell_count,
    render_pulse_bar,
    select_utility_candidates,
)
from herdr_hud.runner import HudRunner
from herdr_hud.telemetry import format_pulse_usage_label, summarize_finops_usage


class PulseBarTest(unittest.TestCase):
    def test_extracts_and_sorts_workers_blocked_first(self) -> None:
        tracker = StatusClockTracker()
        snap = {
            "tabs": [
                {"tab_id": "w9:t1", "workspace_id": "w9", "label": "main"},
                {"tab_id": "w9:t2", "workspace_id": "w9", "label": "api"},
                {"tab_id": "w9:t3", "workspace_id": "w9", "label": "tests"},
            ],
            "agents": [
                {"pane_id": "w9:p1", "tab_id": "w9:t1", "workspace_id": "w9", "agent": "agy", "agent_status": "working"},
                {"pane_id": "w9:p2", "tab_id": "w9:t2", "workspace_id": "w9", "agent": "claude", "agent_status": "working", "name": "api"},
                {"pane_id": "w9:p3", "tab_id": "w9:t3", "workspace_id": "w9", "agent": "codex", "agent_status": "blocked", "name": "tests"},
                {"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1", "agent": "claude", "agent_status": "working"},
            ],
        }
        workers = extract_workspace_workers(
            snap,
            workspace_id="w9",
            lead_pane_id="w9:p1",
            hud_pane_id="w9:p9",
            state={"workers": {"w9:p2": {"task": "auth routes"}}},
            tracker=tracker,
            now=100.0,
        )
        self.assertEqual([w.pane_id for w in workers], ["w9:p3", "w9:p2", "w9:p1"])
        self.assertEqual(workers[1].task, "auth routes")
        self.assertTrue(workers[2].is_lead)

        # Advance clock with unchanged status vs changed status
        workers2 = extract_workspace_workers(
            snap,
            workspace_id="w9",
            lead_pane_id="w9:p1",
            hud_pane_id="w9:p9",
            state={},
            tracker=tracker,
            now=142.0,
        )
        self.assertEqual(workers2[0].elapsed_sec, 42)

        pulse = render_pulse_bar(
            cols=100,
            tick=3,
            elapsed_sec=75,
            goal="Auth Refactor",
            workers=workers2,
        )
        self.assertEqual(visible_width(pulse), 100)
        plain = strip_ansi(pulse)
        self.assertIn("Auth Refactor", plain)
        self.assertIn("BLOCKED", plain)
        self.assertIn("1 working", plain)
        self.assertIn("1 blocked", plain)

    def test_prefers_pane_label_and_discovers_linked_worktree_and_tracked_workers(self) -> None:
        tracker = StatusClockTracker()
        snap = {
            "workspaces": [
                {"workspace_id": "w9", "worktree": {"repo_root": "/tmp/demo-repo", "repo_key": "demo"}},
                {"workspace_id": "w10", "worktree": {"repo_root": "/tmp/demo-repo", "repo_key": "demo", "is_linked_worktree": True}},
                {"workspace_id": "w2", "worktree": {"repo_root": "/tmp/other-repo", "repo_key": "other"}},
            ],
            "tabs": [
                {"tab_id": "w9:t2", "workspace_id": "w9", "label": "feat-auth"},
                {"tab_id": "w10:t1", "workspace_id": "w10", "label": "wt-qa"},
                {"tab_id": "w2:t1", "workspace_id": "w2", "label": "ext"},
            ],
            "panes": [
                {"pane_id": "w9:p2", "workspace_id": "w9", "label": "dev-back:u03"},
                {"pane_id": "w10:p1", "workspace_id": "w10", "label": "qa:u02"},
                {"pane_id": "w2:p4", "workspace_id": "w2", "label": "sec:u02"},
            ],
            "agents": [
                {"pane_id": "w9:p2", "tab_id": "w9:t2", "workspace_id": "w9", "agent": "agy", "agent_status": "working", "name": "s1-dev-back"},
                {"pane_id": "w10:p1", "tab_id": "w10:t1", "workspace_id": "w10", "agent": "claude", "agent_status": "done", "name": "s2-qa"},
                {"pane_id": "w2:p4", "tab_id": "w2:t1", "workspace_id": "w2", "agent": "claude", "agent_status": "working", "name": "s3-sec"},
                {"pane_id": "w2:p9", "tab_id": "w2:t1", "workspace_id": "w2", "agent": "claude", "agent_status": "working", "name": "unrelated"},
            ],
        }
        workers = extract_workspace_workers(
            snap,
            workspace_id="w9",
            lead_pane_id="w9:p1",
            hud_pane_id="w9:p9",
            state={"workers": {"w2:p4": {"task": "audit auth"}}},
            tracker=tracker,
            now=200.0,
        )
        by_pane = {w.pane_id: w for w in workers}
        self.assertEqual(set(by_pane.keys()), {"w9:p2", "w10:p1", "w2:p4"})
        self.assertEqual(by_pane["w9:p2"].label, "dev-back:u03")
        self.assertEqual(by_pane["w10:p1"].label, "qa:u02")
        self.assertEqual(by_pane["w2:p4"].label, "sec:u02")

    def test_parse_bg_shell_count(self) -> None:
        self.assertEqual(parse_bg_shell_count("✻ Baked for 35s · done 5:07 PM · 1 shell still running\n❯"), 1)
        self.assertEqual(parse_bg_shell_count("  ⏵⏵ bypass permissions on · 3 shells · ← 2 agents · ↓ to manage"), 3)
        self.assertEqual(parse_bg_shell_count("✻ Done · no background tasks\n❯"), 0)

    def test_untracked_idle_tab_does_not_hide_lead_or_active_deploy_pane(self) -> None:
        tracker = StatusClockTracker()
        snap = {
            "tabs": [
                {"tab_id": "w1:t1", "workspace_id": "w1", "label": "1"},
                {"tab_id": "w1:t2", "workspace_id": "w1", "label": "spike:cache-probe"},
                {"tab_id": "w1:t3", "workspace_id": "w1", "label": "release-ops"},
            ],
            "panes": [
                {"pane_id": "w1:p2", "tab_id": "w1:t2", "workspace_id": "w1", "label": "cmd:seed-db"},
                {"pane_id": "w1:p3", "tab_id": "w1:t3", "workspace_id": "w1", "label": "deploy:staging-api"},
                {"pane_id": "w1:p4", "tab_id": "w1:t3", "workspace_id": "w1", "label": "cmd:idle-shell"},
            ],
            "agents": [
                {"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1", "agent": "claude", "agent_status": "idle"},
                {"pane_id": "w1:p2", "tab_id": "w1:t2", "workspace_id": "w1", "agent": "claude", "agent_status": "idle"},
            ],
        }
        agents = extract_workspace_workers(
            snap, workspace_id="w1", lead_pane_id="w1:p1", hud_pane_id="w1:p9",
            state={}, tracker=tracker, now=100.0,
        )
        candidates = select_utility_candidates(
            snap, workspace_id="w1", hud_pane_id="w1:p9",
            agent_pane_ids=frozenset(w.pane_id for w in agents),
            tracked_panes=frozenset(), tracked_tabs=frozenset(),
            label_prefixes=("deploy:", "cmd:"), max_panes=4,
        )
        # w1:p2 is an agent so excluded from utility candidates; w1:p3 (deploy:) comes first
        self.assertEqual([c["pane_id"] for c in candidates], ["w1:p3", "w1:p4"])
        utils = build_utility_workers(
            snap, candidates, frozenset({"w1:p3"}),
            workspace_id="w1", state={}, tracker=tracker, now=100.0,
        )
        pulse = strip_ansi(render_pulse_bar(
            cols=132, tick=1, elapsed_sec=3600, goal="Release v2",
            workers=[*utils, *agents], lead_bg_shells=1,
        ))
        self.assertIn("deploy:staging-api", pulse)
        self.assertIn("1 cmd", pulse)
        self.assertIn("bg:1", pulse)
        self.assertNotIn("cmd:seed-db", pulse)
        self.assertNotIn("idle-shell", pulse)
        self.assertNotIn("1 idle", pulse)

    def test_frozen_execution_clock_transitions_and_badge_formatting(self) -> None:
        tracker = StatusClockTracker()
        # First-seen inactive never ticks
        self.assertEqual(tracker.elapsed_for("p_done", "done", 100.0), 0)
        self.assertEqual(tracker.elapsed_for("p_done", "done", 5100.0), 0)
        self.assertEqual(tracker.elapsed_for("p_idle", "idle", 100.0), 0)
        self.assertEqual(tracker.elapsed_for("p_idle", "idle", 5100.0), 0)

        # working -> running continuity -> done freezes -> done->idle preserves -> 2nd turn resets
        self.assertEqual(tracker.elapsed_for("p1", "working", 100.0), 0)
        self.assertEqual(tracker.elapsed_for("p1", "working", 145.0), 45)
        self.assertEqual(tracker.elapsed_for("p1", "running", 195.0), 95)
        self.assertEqual(tracker.elapsed_for("p1", "done", 220.0), 120)
        self.assertEqual(tracker.elapsed_for("p1", "done", 9999.0), 120)
        self.assertEqual(tracker.elapsed_for("p1", "idle", 15000.0), 120)
        self.assertEqual(tracker.elapsed_for("p1", "working", 16000.0), 0)
        self.assertEqual(tracker.elapsed_for("p1", "working", 16017.0), 17)

        # blocked resets clock on entry and exit
        self.assertEqual(tracker.elapsed_for("p1", "blocked", 16030.0), 0)
        self.assertEqual(tracker.elapsed_for("p1", "blocked", 16050.0), 20)
        self.assertEqual(tracker.elapsed_for("p1", "working", 16060.0), 0)

        workers = [
            WorkerBadgeData("p_done", "t1", "dev:u01", "claude", "done", 0, "", False, is_tracked=True),
            WorkerBadgeData("p_fin", "t2", "dev:u02", "claude", "done", 95, "", False, is_tracked=True),
        ]
        usage = summarize_finops_usage(
            {
                "total_tokens": 154_200,
                "total_usd": 0.42,
                "by_slice": {"s1": {"total_tokens": 42_000, "cost_usd": 0.12, "units": ["u01"]}},
            },
            active_slice="s1",
            otlp_endpoint="http://127.0.0.1:4318",
        )
        lbl = format_pulse_usage_label(usage)
        self.assertEqual(lbl, "slice 42.0k · Σ 154.2k tok · $0.42")
        pulse = strip_ansi(render_pulse_bar(cols=160, tick=0, elapsed_sec=120, goal="Demo", workers=workers, tokens_text=lbl))
        self.assertIn("[dev:u01 ✓]", pulse)
        self.assertNotIn("[dev:u01 ✓ 0s]", pulse)
        self.assertIn("[dev:u02 ✓ 1m35s]", pulse)
        self.assertIn("slice 42.0k · Σ 154.2k tok · $0.42", pulse)

        idle_lbl = format_pulse_usage_label(summarize_finops_usage(None, otlp_endpoint="http://127.0.0.1:4318"))
        self.assertEqual(idle_lbl, "OTLP 0 tok")
        pulse_idle = strip_ansi(render_pulse_bar(cols=120, tick=0, elapsed_sec=10, goal="Demo", workers=[], tokens_text=idle_lbl))
        self.assertIn("OTLP 0 tok", pulse_idle)
        self.assertNotIn("OTLP 0 tok tok", pulse_idle)


class CanvasRendererTest(unittest.TestCase):
    def _make_ctx(
        self,
        session_dir: Path,
        project_dir: str = "",
        *,
        sdd_enabled: bool = False,
        plan_path: str = "",
    ) -> CanvasContext:
        snap_path = session_dir / "snapshot.json"
        payload = {"elapsed_sec": 12, "state": {"goal": "Demo"}, "workers": []}
        snap_path.write_text(json.dumps(payload), encoding="utf-8")
        return CanvasContext(
            session_dir=session_dir,
            snapshot_path=snap_path,
            cols=80,
            rows=6,
            total_rows=7,
            workspace_id="w9",
            tab_id="w9:t1",
            lead_pane_id="w9:p1",
            state={"phase": "Testing", "progress": "3/5"},
            workers=[],
            payload=payload,
            timeout_sec=1.5,
            max_error_preview_chars=100,
            project_dir=project_dir,
            sdd_enabled=sdd_enabled,
            plan_path=plan_path,
        )

    def test_runs_custom_python_renderer_with_env_and_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp)
            script = session_dir / "render.py"
            script.write_text(
                "import json, os, sys\n"
                "data = json.load(sys.stdin)\n"
                "print(f'cols={os.environ[\"HUD_COLS\"]} rows={os.environ[\"HUD_ROWS\"]} proj={os.environ.get(\"HUD_PROJECT_DIR\")} goal={data[\"state\"][\"goal\"]}')\n",
                encoding="utf-8",
            )
            spec_and_path = discover_renderer(session_dir)
            self.assertIsNotNone(spec_and_path)
            self.assertEqual(spec_and_path[0].filename, "render.py")
            lines = render_canvas(self._make_ctx(session_dir, project_dir="/tmp/my-repo"))
            self.assertEqual(lines, ["cols=80 rows=6 proj=/tmp/my-repo goal=Demo"])

    def test_custom_python_renderer_can_import_herdr_hud_helpers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp)
            script = session_dir / "render.py"
            script.write_text(
                "import os\n"
                "from herdr_hud.ansi import strip_ansi, style\n"
                "from herdr_hud.sdd import render_sdd_dashboard\n"
                "assert callable(render_sdd_dashboard)\n"
                "print(strip_ansi(style('ok', fg='green')), bool(os.environ.get('HUD_SRC_DIR')))\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"PYTHONPATH": ""}, clear=False):
                lines = render_canvas(self._make_ctx(session_dir))
            self.assertEqual(lines, ["ok True"])

    def test_fallback_renders_orchestrator_units_only_when_sdd_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orch_dir = root / ".orchestrator"
            orch_dir.mkdir()
            (orch_dir / "state.json").write_text(
                json.dumps({
                    "units": [
                        {"id": "u01", "role": "dev-back", "status": "merged", "currentStage": "merged", "title": "Auth API"},
                        {"id": "u02", "role": "qa", "status": "running", "currentStage": "qa", "title": "Browser flow"},
                    ]
                }),
                encoding="utf-8",
            )
            # Default sdd_enabled=False must NOT render SDD units
            lines_off = render_canvas(self._make_ctx(root, project_dir=str(root), sdd_enabled=False))
            plain_off = "\n".join(strip_ansi(line) for line in lines_off)
            self.assertNotIn("u01", plain_off)
            self.assertNotIn("Browser flow", plain_off)

            # Opt-in sdd_enabled=True renders SDD units
            lines_on = render_canvas(self._make_ctx(root, project_dir=str(root), sdd_enabled=True))
            plain_on = "\n".join(strip_ansi(line) for line in lines_on)
            self.assertIn("u01", plain_on)
            self.assertIn("dev-back", plain_on)
            self.assertIn("u02", plain_on)
            self.assertIn("Browser flow", plain_on)

    def test_handles_crashing_renderer_without_raising(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session_dir = Path(tmp)
            (session_dir / "render.py").write_text("import sys; sys.stderr.write('boom!\\n'); sys.exit(2)\n", encoding="utf-8")
            lines = render_canvas(self._make_ctx(session_dir))
            plain = "\n".join(strip_ansi(line) for line in lines)
            self.assertIn("Canvas renderer error (render.py)", plain)
            self.assertIn("boom!", plain)

    def test_fallback_renders_phase_and_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lines = render_canvas(self._make_ctx(Path(tmp)))
            plain = "\n".join(strip_ansi(line) for line in lines)
            self.assertIn("Testing", plain)
            self.assertIn("3/5", plain)
            self.assertIn("60%", plain)

    def test_parse_pane_detection_tabs_and_lively_fallback(self) -> None:
        claude_text = (
            "✻ Waiting for 2 background agents to finish\n"
            "  ⏵⏵ bypass permissions on · ← 2 agents · ↓ to manage\n"
            "  ⏺ main\n"
            "  ◯ general-purpose  Type-checking front with tsc          6m 56s · ↓ 154.2k tokens\n"
            "  ◯ general-purpose  Running mypy and pytest checks        6m 43s · ↓ 154.8k tokens\n"
        )
        det = parse_pane_detection(claude_text)
        self.assertEqual(det["subagent_count"], 2)
        self.assertEqual(len(det["subagents"]), 2)
        self.assertEqual(det["subagents"][0]["elapsed"], "6m56s")
        self.assertEqual(det["subagents"][0]["tokens"], "154.2k")
        self.assertEqual(det["tokens_text"], "309.0k")

        agy_det = parse_pane_detection("? for shortcuts      auto · Orchestrator · Gemini 4 Carbon · high\n")
        self.assertEqual(agy_det["model_text"], "Orchestrator · Gemini 4 Carbon · high")

        tabs = extract_workspace_tabs(
            {"tabs": [
                {"tab_id": "w9:t2", "workspace_id": "w9", "number": 2, "label": "oauth", "agent_status": "working", "focused": False},
                {"tab_id": "w9:t1", "workspace_id": "w9", "number": 1, "label": "main", "agent_status": "idle", "focused": True},
            ]},
            frozenset({"w9"}),
        )
        self.assertEqual([t["label"] for t in tabs], ["main", "oauth"])

        pulse = strip_ansi(render_pulse_bar(
            cols=140, tick=0, elapsed_sec=95, goal="Demo", workers=[], lead_subagents=2, tokens_text="309.0k",
        ))
        self.assertIn("sub:2", pulse)
        self.assertIn("309.0k tok", pulse)
        self.assertIn("█", strip_ansi(format_progress_bar(3, 5, width=10)))
        self.assertIn("60%", strip_ansi(auto_progress_bar("3/5")))

        with tempfile.TemporaryDirectory() as tmp:
            ctx = self._make_ctx(Path(tmp))
            rich_payload = {**dict(ctx.payload), "tick": 1, "tabs": tabs, "detection": det}
            rich_ctx = CanvasContext(**{**ctx.__dict__, "payload": rich_payload})
            plain = "\n".join(strip_ansi(line) for line in render_canvas(rich_ctx))
            self.assertIn("Tabs:", plain)
            self.assertIn("oauth", plain)
            self.assertIn("Type-checking front with tsc", plain)
            self.assertIn("309.0k tok", plain)

    def test_full_render_takes_over_entire_pane_without_pulse_bar(self) -> None:
        class _StubHerdr:
            def snapshot(self) -> dict[str, object]:
                return {"workspaces": [], "tabs": [], "panes": [], "agents": []}
            def pane_process_info(self, _pid: str) -> dict[str, object]:
                return {}
            def pane_read_detection(self, _pid: str, lines: int = 15) -> str:
                return ""
            def report_workspace_metadata(self, _ws: str, **_kw: object) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            self.assertFalse(is_full_frame_renderer(sdir))
            (sdir / "session.json").write_text(json.dumps({"workspace_id": "", "lead_pane_id": "", "hud_pane_id": "", "started_at": 0.0}), encoding="utf-8")
            (sdir / "state.json").write_text(json.dumps({"goal": "SHOULD_NOT_SHOW"}), encoding="utf-8")
            (sdir / "full_render.py").write_text(
                "import os\nfor i in range(int(os.environ['HUD_ROWS'])):\n    print(f'ROW{i}:tot={os.environ[\"HUD_TOTAL_ROWS\"]}')\n",
                encoding="utf-8",
            )
            self.assertTrue(is_full_frame_renderer(sdir))
            runner = HudRunner(cfg=load_config(), herdr=_StubHerdr(), session_dir=sdir, clock=lambda: 10.0, size_fn=lambda: (40, 4))
            frame = strip_ansi(runner.render_once(0))
            self.assertIn("ROW0:tot=4", frame)
            self.assertIn("ROW3:tot=4", frame)
            self.assertNotIn("SHOULD_NOT_SHOW", frame)

    def test_lead_numeric_tab_label_and_runner_keyboard_interactivity(self) -> None:
        tracker = StatusClockTracker()
        snap = {
            "tabs": [{"tab_id": "w1:t1", "workspace_id": "w1", "label": "1"}],
            "panes": [{"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1"}],
            "agents": [{"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1", "agent": "claude", "agent_status": "working"}],
        }
        workers = extract_workspace_workers(snap, workspace_id="w1", lead_pane_id="w1:p1", hud_pane_id="", state={}, tracker=tracker, now=1.0)
        self.assertEqual(workers[0].label, "lead:claude")

        class _StubHerdr:
            def snapshot(self) -> dict[str, object]:
                return snap
            def pane_process_info(self, _pid: str) -> dict[str, object]:
                return {}
            def pane_read_detection(self, _pid: str, lines: int = 15) -> str:
                return ""
            def report_workspace_metadata(self, _ws: str, **_kw: object) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            (sdir / "session.json").write_text(json.dumps({"workspace_id": "w1", "lead_pane_id": "w1:p1", "hud_pane_id": "", "started_at": 0.0}), encoding="utf-8")
            (sdir / "state.json").write_text(json.dumps({"goal": "Demo"}), encoding="utf-8")
            (sdir / "render.py").write_text("import json, os, sys\nd=json.load(sys.stdin)\nprint(f'v={os.environ[\"HUD_VIEW\"]} h={os.environ[\"HUD_HIDE_DONE\"]} s={os.environ[\"HUD_SCROLL\"]} ui={d[\"ui\"]}')\n", encoding="utf-8")
            runner = HudRunner(cfg=load_config(), herdr=_StubHerdr(), session_dir=sdir, clock=lambda: 10.0, size_fn=lambda: (80, 4))
            runner._apply_key("2")
            runner._apply_key("\t")
            runner._apply_key("h")
            runner._apply_key("j")
            runner._apply_key("j")
            runner._apply_key("k")
            out = strip_ansi(runner.render_once(0))
            self.assertIn("v=3 h=1 s=1", out)


if __name__ == "__main__":
    unittest.main()
