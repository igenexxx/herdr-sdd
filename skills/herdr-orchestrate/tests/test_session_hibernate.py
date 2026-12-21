"""Adversarial unit and CLI tests for session_hibernate.py and harness resumeFlag discovery."""

from __future__ import annotations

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


def _load_modules() -> tuple[Any, Any, Any, Any, Any]:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import capacity_guard as cg
    import event_log as el
    import harness_probe as hp
    import model_router as mr
    import session_hibernate as sh

    return sh, hp, mr, el, cg


session_hibernate, harness_probe, model_router, event_log, capacity_guard = _load_modules()


def _write_fake_bin(bin_dir: Path, name: str, script_body: str) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / name
    path.write_text(f"#!{sys.executable}\n{script_body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class HarnessResumeFlagProbeTest(unittest.TestCase):
    def test_probe_discovers_resume_flag_for_agy_claude_none_and_unusable(self) -> None:
        cfg = model_router.load_routing_config()
        agy_help = "Usage: agy [options]\nOptions:\n  --model <m>        Model\n  --conversation <id> Resume\n  --resume <id>      Alias\n"
        claude_help = "Usage: claude [options]\nOptions:\n  --model <m>        Model\n  -r, --resume [id]  Resume session\n"
        plain_help = "Usage: plain [options]\nOptions:\n  --model <m>        Model\n  --yolo             Auto\n"

        agy_caps = harness_probe.probe_harness_capabilities("agy", cfg=cfg, runner_fn=lambda _c, _t: (0, agy_help, ""))
        self.assertEqual(agy_caps["resumeFlag"], "--conversation")

        claude_caps = harness_probe.probe_harness_capabilities("claude", cfg=cfg, runner_fn=lambda _c, _t: (0, claude_help, ""))
        self.assertEqual(claude_caps["resumeFlag"], "--resume")

        plain_caps = harness_probe.probe_harness_capabilities("plain", cfg=cfg, runner_fn=lambda _c, _t: (0, plain_help, ""))
        self.assertIsNone(plain_caps["resumeFlag"])

        broken_caps = harness_probe.probe_harness_capabilities("broken", cfg=cfg, runner_fn=lambda _c, _t: (127, "", "not found"))
        self.assertFalse(broken_caps["usable"])
        self.assertIsNone(broken_caps["resumeFlag"])

    def test_stale_cache_missing_resume_flag_reprobes_once_and_caches_f06(self) -> None:
        cfg = model_router.load_routing_config()
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "harness-capabilities.json"
            cache.write_text(json.dumps({
                "schemaVersion": cfg["schemaVersion"],
                "probedAtEpoch": 1000.0,
                "harnesses": {
                    "agy": {"kind": "agy", "binary": "agy", "usable": True, "modelFlag": "--model"},
                    "plain": {"kind": "plain", "binary": "plain", "usable": True, "modelFlag": "--model", "resumeFlag": None},
                },
            }), encoding="utf-8")
            calls: list[list[str]] = []

            def runner(cmd: list[str], _t: float) -> tuple[int, str, str]:
                calls.append(list(cmd))
                return (0, "Usage: agy\nOptions:\n  --model <m>\n  --conversation <id>\n", "")

            # 1) Stale cached 'agy' missing "resumeFlag" key re-probes once even within TTL and updates cache.
            loaded = harness_probe.load_or_probe_capabilities(
                ["agy", "plain"], cfg=cfg, cache_path=cache, runner_fn=runner, now=1100.0,
            )
            self.assertEqual(loaded["agy"]["resumeFlag"], "--conversation")
            self.assertIsNone(loaded["plain"]["resumeFlag"])
            self.assertEqual(calls, [["agy", "--help"]])
            persisted = json.loads(cache.read_text(encoding="utf-8"))
            self.assertEqual(persisted["harnesses"]["agy"]["resumeFlag"], "--conversation")

            # 2) Second call within TTL hits cache with zero extra probes (for both agy and plain with None).
            loaded2 = harness_probe.load_or_probe_capabilities(
                ["agy", "plain"], cfg=cfg, cache_path=cache, runner_fn=runner, now=1200.0,
            )
            self.assertEqual(loaded2["agy"]["resumeFlag"], "--conversation")
            self.assertIsNone(loaded2["plain"]["resumeFlag"])
            self.assertEqual(calls, [["agy", "--help"]])


class ValidationAndProbeSessionIdTest(unittest.TestCase):
    def test_session_id_and_resume_flag_validation_rejects_malicious_inputs(self) -> None:
        for good_sid in (
            "352551f9-4463-40f5-a213-dfcd2f9e6aea",
            "sess_01:abc.def-9",
            "A123",
            "a" * 128,
        ):
            with self.subTest(good_sid=good_sid):
                self.assertTrue(session_hibernate.is_valid_session_id(good_sid))
                self.assertEqual(session_hibernate.validate_session_id(good_sid), good_sid)

        for bad_sid in (
            "", "abc", "a" * 129, "-leading-dash", "--conversation", "has space",
            "abcd-1234\n", "abcd-1234\r\n", "abcd\x00efgh", "abcd;rm -rf /",
            "$(whoami)", "`id`", "abcd|cat", "abcd&echo", "../escape", None, 12345,
        ):
            with self.subTest(bad_sid=bad_sid):
                self.assertFalse(session_hibernate.is_valid_session_id(bad_sid))
                with self.assertRaises(ValueError):
                    session_hibernate.validate_session_id(bad_sid)

        for good_flag in ("--conversation", "--resume", "--session-id"):
            self.assertTrue(session_hibernate.is_valid_resume_flag(good_flag))
        for bad_flag in ("-r", "--", "--UPPER", "--bad flag", "--resume\n", "--a;id", "resume", None):
            with self.subTest(bad_flag=bad_flag):
                self.assertFalse(session_hibernate.is_valid_resume_flag(bad_flag))
                with self.assertRaises(ValueError):
                    session_hibernate.validate_resume_flag(bad_flag)

    def test_probe_pane_session_id_live_fallback_workspace_scope_and_fail_soft(self) -> None:
        payload = {
            "id": "cli:agent:list",
            "result": {
                "agents": [
                    {
                        "pane_id": "wA:p3", "tab_id": "wA:t2", "workspace_id": "wA",
                        "agent": "agy", "name": "dev_u01",
                        "agent_session": {"agent": "agy", "kind": "id", "source": "herdr:antigravity_cli", "value": "352551f9-4463-40f5-a213-dfcd2f9e6aea"},
                    },
                    {
                        "pane_id": "wB:p3", "tab_id": "wB:t2", "workspace_id": "wB",
                        "agent": "agy", "name": "dev_u02",
                        "agent_session": {"value": "bbbbbbbb-4463-40f5-a213-dfcd2f9e6aea"},
                    },
                    {
                        "pane_id": "wA:p4", "tab_id": "wA:t2", "workspace_id": "wA",
                        "agent": "codex", "name": "dev_no_sess",
                    },
                    {
                        "pane_id": "wA:p5", "tab_id": "wA:t2", "workspace_id": "wA",
                        "agent": "agy", "name": "dev_evil",
                        "agent_session": {"value": "--evil;rm -rf /"},
                    },
                ],
            },
        }
        runner = lambda _cmd, _t: (0, json.dumps(payload), "")

        # 1) Direct pane_id match
        r1 = session_hibernate.probe_pane_session_id(pane_id="wA:p3", runner=runner)
        self.assertEqual(r1["sessionId"], "352551f9-4463-40f5-a213-dfcd2f9e6aea")
        self.assertEqual(r1["tabId"], "wA:t2")
        self.assertEqual(r1["kind"], "agy")
        self.assertIsNone(r1["fallbackReason"])

        # 2) Fallback agentName match scoped to workspace
        r2 = session_hibernate.probe_pane_session_id(agent_name="dev_u01", workspace="wA", runner=runner)
        self.assertEqual(r2["sessionId"], "352551f9-4463-40f5-a213-dfcd2f9e6aea")
        # Wrong workspace must NOT cross-match wB's agentName
        r_cross = session_hibernate.probe_pane_session_id(agent_name="dev_u02", workspace="wA", runner=runner)
        self.assertIsNone(r_cross["sessionId"])
        self.assertIn("not found", r_cross["fallbackReason"])

        # 3) Missing agent_session -> fail soft
        r_absent = session_hibernate.probe_pane_session_id(pane_id="wA:p4", runner=runner)
        self.assertIsNone(r_absent["sessionId"])
        self.assertEqual(r_absent["fallbackReason"], "agent_session.value absent")

        # 4) Malicious agent_session.value -> rejected fail-soft
        r_evil = session_hibernate.probe_pane_session_id(pane_id="wA:p5", runner=runner)
        self.assertIsNone(r_evil["sessionId"])
        self.assertEqual(r_evil["fallbackReason"], "invalid agent_session.value")

        # 5) Offline / herdr error / bad JSON -> fail soft
        self.assertEqual(session_hibernate.probe_pane_session_id(pane_id="wA:p3", offline=True)["fallbackReason"], "offline")
        self.assertIsNone(session_hibernate.probe_pane_session_id(pane_id="wA:p3", runner=lambda _c, _t: (1, "", "down"))["sessionId"])
        self.assertIsNone(session_hibernate.probe_pane_session_id(pane_id="wA:p3", runner=lambda _c, _t: (0, "{bad", ""))["sessionId"])


class HibernateAndResumePlanTest(unittest.TestCase):
    def _seed_state(self, state_path: Path, wt_dir: Path, *, include_slot: bool = True, kind: str = "agy") -> None:
        wt_dir.mkdir(parents=True, exist_ok=True)
        slots: dict[str, Any] = {}
        if include_slot:
            slots["slot-dev-1"] = {
                "slotId": "slot-dev-1", "paneId": "wA:p3", "tabId": "wA:t2", "worktree": str(wt_dir),
                "role": "dev-back", "kind": kind, "unitId": "u01", "status": "busy", "weight": 1,
                "lastUnits": ["u00", "u01"], "lastModes": {"u00": "write", "u01": "write"}, "lastReleasedAt": None,
            }
        event_log.locked_state_update(
            state_path,
            lambda _st: {
                "workspaceId": "wA", "leadPaneId": "wA:p1", "defaultKind": kind,
                "sessions": [{"unitId": "u01", "status": "active", "sessionId": "old-session"}],
                "slots": slots,
                "units": [
                    {
                        "id": "u01", "role": "dev-back", "mode": "write", "kind": kind, "status": "merged",
                        "model": "gemini-pro-orchestrator", "effort": "high",
                        "launchFlags": ["--model", "gemini-pro-orchestrator", "--effort", "high"],
                        "autoApproveFlags": ["--dangerously-skip-permissions"],
                        "sandboxFlags": ["--sandbox"],
                        "worktree": str(wt_dir), "branch": "feat/u01",
                        "paneId": "wA:p3", "tabId": "wA:t2", "agentName": "dev_u01",
                    },
                ],
            },
            event_type="state.hydrate",
        )

    def test_hibernate_slot_persists_record_dedupes_sessions_updates_slot_and_emits_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            wt_dir = root / "wt-u01"
            self._seed_state(state_path, wt_dir)
            agy_help = "Usage: agy\nOptions:\n  --model <m>\n  --conversation <id>\n"
            live_list = [{"pane_id": "wA:p3", "tab_id": "wA:t2", "workspace_id": "wA", "agent": "agy", "agent_session": {"value": "352551f9-4463-40f5-a213-dfcd2f9e6aea"}}]

            res = session_hibernate.hibernate_slot(
                state_path, unit_id="u01", reason="await-gate",
                agent_runner=lambda _c, _t: (0, json.dumps(live_list), ""),
                probe_runner=lambda _c, _t: (0, agy_help, ""),
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["unitId"], "u01")
            self.assertEqual(res["slotId"], "slot-dev-1")
            self.assertEqual(res["sessionId"], "352551f9-4463-40f5-a213-dfcd2f9e6aea")
            self.assertTrue(res["resumeSupported"])
            self.assertEqual(res["resumeFlag"], "--conversation")
            self.assertEqual(res["closePaneId"], "wA:p3")
            self.assertEqual(res["closeTabId"], "wA:t2")
            self.assertEqual(res["clearHudWorker"], "wA:p3")
            self.assertEqual(res["warnings"], [])

            st = json.loads(state_path.read_text(encoding="utf-8"))
            rec = st["hibernatedSessions"]["u01"]
            self.assertEqual(rec["sessionId"], "352551f9-4463-40f5-a213-dfcd2f9e6aea")
            self.assertEqual(rec["launchFlags"], ["--model", "gemini-pro-orchestrator", "--effort", "high"])
            self.assertEqual(rec["autoApproveFlags"], ["--dangerously-skip-permissions"])
            self.assertEqual(rec["sandboxFlags"], ["--sandbox"])
            self.assertEqual(rec["closedPaneId"], "wA:p3")
            self.assertEqual(rec["closedTabId"], "wA:t2")
            # Compact sessions[] deduplicated by unitId
            u01_sessions = [s for s in st["sessions"] if s.get("unitId") == "u01"]
            self.assertEqual(len(u01_sessions), 1)
            self.assertEqual(u01_sessions[0]["status"], "hibernated")
            # Slot updated cleanly while preserving worktree, lastUnits, lastModes
            slot = st["slots"]["slot-dev-1"]
            self.assertEqual(slot["status"], "hibernated")
            self.assertIsNone(slot["paneId"])
            self.assertIsNone(slot["tabId"])
            self.assertEqual(slot["sessionId"], "352551f9-4463-40f5-a213-dfcd2f9e6aea")
            self.assertEqual(slot["worktree"], str(wt_dir))
            self.assertEqual(slot["lastUnits"], ["u00", "u01"])
            self.assertEqual(slot["lastModes"], {"u00": "write", "u01": "write"})
            self.assertIsNotNone(slot["lastReleasedAt"])
            # session.hibernated event emitted
            ev_types = [e["type"] for e in event_log.read_events(state_path.parent / "events.jsonl")]
            self.assertIn("session.hibernated", ev_types)

            # Build prefix-preserving resume-plan
            rp = session_hibernate.build_resume_plan(state_path, unit_id="u01")
            self.assertTrue(rp["ok"])
            self.assertEqual(rp["mode"], "resume")
            self.assertTrue(rp["prefixPreserved"])
            self.assertEqual(rp["resumeFlags"], [
                "--conversation", "352551f9-4463-40f5-a213-dfcd2f9e6aea",
                "--model", "gemini-pro-orchestrator", "--effort", "high",
                "--dangerously-skip-permissions", "--sandbox",
            ])

            # --clear-on-resume removes hibernatedSessions[u01], marks session active & slot busy, emits session.resumed
            rp_clear = session_hibernate.build_resume_plan(state_path, unit_id="u01", clear_on_resume=True)
            self.assertTrue(rp_clear["cleared"])
            st_after = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertNotIn("u01", st_after["hibernatedSessions"])
            self.assertEqual(st_after["sessions"][0]["status"], "active")
            self.assertEqual(st_after["slots"]["slot-dev-1"]["status"], "busy")
            ev_types_after = [e["type"] for e in event_log.read_events(state_path.parent / "events.jsonl")]
            self.assertIn("session.resumed", ev_types_after)

    def test_release_slot_action_hibernate_delegates_and_fallback_fresh_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            wt_dir = root / "wt-u01"
            self._seed_state(state_path, wt_dir, kind="plain")

            # 1) release-slot --action hibernate with unsupported harness (no resume flag) -> resumeSupported=False
            plain_help = "Usage: plain\nOptions:\n  --model <m>\n"
            rel = capacity_guard.release_slot(
                state_path, unit_id="u01", action="hibernate",
                session_id="aaaa1111-2222-3333-4444-555566667777",
                probe_runner=lambda _c, _t: (0, plain_help, ""),
            )
            self.assertTrue(rel["ok"])
            self.assertFalse(rel["resumeSupported"])
            self.assertIsNone(rel["resumeFlag"])

            rp_unsup = session_hibernate.build_resume_plan(
                state_path, unit_id="u01", probe_runner=lambda _c, _t: (0, plain_help, ""),
            )
            self.assertEqual(rp_unsup["mode"], "fresh")
            self.assertTrue(rp_unsup["fallbackFresh"])
            self.assertIn("resume flag", rp_unsup["reason"])
            self.assertEqual(rp_unsup["launchFlags"], [
                "--model", "gemini-pro-orchestrator", "--effort", "high",
                "--dangerously-skip-permissions", "--sandbox",
            ])

            # 2) Missing sessionId (offline hibernate) -> fallbackFresh
            rel_offline = capacity_guard.release_slot(state_path, unit_id="u01", action="hibernate", offline=True)
            self.assertIsNone(rel_offline["sessionId"])
            self.assertFalse(rel_offline["resumeSupported"])
            rp_missing = session_hibernate.build_resume_plan(
                state_path, unit_id="u01", probe_runner=lambda _c, _t: (0, "Usage: agy\n  --conversation <id>\n", ""),
            )
            self.assertEqual(rp_missing["mode"], "fresh")
            self.assertTrue(rp_missing["fallbackFresh"])
            self.assertEqual(rp_missing["reason"], "missing sessionId")

            # 3) Missing worktree on disk -> fallbackFresh with warning
            wt_dir.rmdir()
            agy_help = "Usage: agy\nOptions:\n  --conversation <id>\n"
            session_hibernate.hibernate_slot(
                state_path, unit_id="u01", session_id="aaaa1111-2222-3333-4444-555566667777",
                refresh_harnesses=True, probe_runner=lambda _c, _t: (0, agy_help, ""),
            )
            rp_nowt = session_hibernate.build_resume_plan(state_path, unit_id="u01")
            self.assertEqual(rp_nowt["mode"], "fresh")
            self.assertTrue(rp_nowt["fallbackFresh"])
            self.assertIn("worktree missing", rp_nowt["reason"])
            self.assertTrue(any("does not exist" in w for w in rp_nowt["warnings"]))

            # 4) Tampered malicious sessionId & resumeFlag in state.json -> never emitted; falls back to fresh!
            wt_dir.mkdir(parents=True, exist_ok=True)
            st = json.loads(state_path.read_text(encoding="utf-8"))
            st["hibernatedSessions"]["u01"]["sessionId"] = "--inject;whoami"
            st["hibernatedSessions"]["u01"]["resumeFlag"] = "--bad flag"
            state_path.write_text(json.dumps(st), encoding="utf-8")
            rp_tampered = session_hibernate.build_resume_plan(
                state_path, unit_id="u01", probe_runner=lambda _c, _t: (0, agy_help, ""),
            )
            self.assertEqual(rp_tampered["mode"], "fresh")
            self.assertTrue(rp_tampered["fallbackFresh"])
            self.assertNotIn("resumeFlags", rp_tampered)
            self.assertEqual(rp_tampered["reason"], "invalid sessionId")

            # 5) Missing unit in hibernatedSessions -> raises ValueError
            with self.assertRaises(ValueError):
                session_hibernate.build_resume_plan(state_path, unit_id="u999")

    def test_cli_hibernate_resume_plan_and_help_smoke(self) -> None:
        for subcmd in ("hibernate-slot", "resume-plan", "release-slot", "claim-slot", "init-worktree"):
            with self.subTest(subcmd=subcmd):
                proc = subprocess.run(
                    [sys.executable, str(ORCH_GUARD_SCRIPT), subcmd, "--help"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("usage:", proc.stdout.lower())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            wt_dir = root / "wt-u01"
            self._seed_state(state_path, wt_dir)
            bin_dir = root / "bin"
            _write_fake_bin(
                bin_dir, "agy",
                "import sys\nprint('Usage: agy\\nOptions:\\n  --model <m>\\n  --conversation <id>\\n')\n",
            )
            _write_fake_bin(
                bin_dir, "herdr",
                "import json\nprint(json.dumps({'result':{'agents':[{'pane_id':'wA:p3','tab_id':'wA:t2','workspace_id':'wA','agent':'agy','agent_session':{'value':'99998888-1111-2222-3333-444455556666'}}]}}))\n",
            )
            env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}

            # Malicious --session-id rejected with exit 2 (both leading-dash and metachar)
            for bad_val in ("--evil;id", "bad;rm"):
                bad_cli = subprocess.run(
                    [sys.executable, str(ORCH_GUARD_SCRIPT), "hibernate-slot", "--state", str(state_path), "--unit", "u01", f"--session-id={bad_val}"],
                    env=env, capture_output=True, text=True, check=False,
                )
                self.assertEqual(bad_cli.returncode, 2)
                self.assertFalse(json.loads(bad_cli.stdout)["ok"])

            # Live hibernate-slot via CLI discovers sessionId & resumeFlag
            hib_cli = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "hibernate-slot", "--state", str(state_path), "--unit", "u01"],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(hib_cli.returncode, 0, hib_cli.stdout + hib_cli.stderr)
            hib_out = json.loads(hib_cli.stdout)
            self.assertEqual(hib_out["sessionId"], "99998888-1111-2222-3333-444455556666")
            self.assertEqual(hib_out["resumeFlag"], "--conversation")
            self.assertTrue(hib_out["resumeSupported"])

            # resume-plan via CLI returns prefix-preserving argv list
            rp_cli = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "resume-plan", "--state", str(state_path), "--unit", "u01", "--clear-on-resume"],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(rp_cli.returncode, 0, rp_cli.stdout + rp_cli.stderr)
            rp_out = json.loads(rp_cli.stdout)
            self.assertEqual(rp_out["mode"], "resume")
            self.assertEqual(rp_out["resumeFlags"][:2], ["--conversation", "99998888-1111-2222-3333-444455556666"])
            self.assertTrue(rp_out["cleared"])

            # Second resume-plan after --clear-on-resume fails closed with exit 2
            rp_missing = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "resume-plan", "--state", str(state_path), "--unit", "u01"],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(rp_missing.returncode, 2)
            self.assertFalse(json.loads(rp_missing.stdout)["ok"])

            # release-slot --action hibernate via CLI works end-to-end (including unit-only without slot)
            state_noslot = root / "noslot" / "state.json"
            self._seed_state(state_noslot, wt_dir, include_slot=False)
            rel_cli = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "release-slot",
                    "--state", str(state_noslot), "--unit", "u01", "--action", "hibernate",
                    "--session-id", "11112222-3333-4444-5555-666677778888", "--reason", "merged",
                ],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(rel_cli.returncode, 0, rel_cli.stdout + rel_cli.stderr)
            rel_out = json.loads(rel_cli.stdout)
            self.assertIsNone(rel_out["slotId"])
            self.assertTrue(rel_out["resumeSupported"])
            self.assertEqual(rel_out["record"]["reason"], "merged")

    def test_f02_prevents_warm_slot_hijack_preserves_unit_id_and_guards_double_resume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            wt_dir = root / "wt-slot-1"
            wt_dir.mkdir(parents=True, exist_ok=True)
            agy_help = "Usage: agy\nOptions:\n  --model <m>\n  --conversation <id>\n"

            # (a) Busy warm-reused slot hijack prevented when u02 took over u01's slot-dev-1 & pane wA:p3
            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "workspaceId": "wA", "leadPaneId": "wA:p1", "defaultKind": "agy",
                    "slots": {
                        "slot-dev-1": {
                            "slotId": "slot-dev-1", "paneId": "wA:p3", "tabId": "wA:t2", "worktree": str(wt_dir),
                            "role": "dev-back", "kind": "agy", "unitId": "u02", "status": "busy",
                            "lastUnits": ["u01", "u02"], "lastModes": {"u01": "write", "u02": "write"},
                        },
                    },
                    "units": [
                        {"id": "u01", "role": "dev-back", "mode": "write", "kind": "agy", "status": "merged", "paneId": "wA:p3", "tabId": "wA:t2", "worktree": str(wt_dir)},
                        {"id": "u02", "role": "dev-back", "mode": "write", "kind": "agy", "status": "running", "paneId": "wA:p3", "tabId": "wA:t2", "worktree": str(wt_dir)},
                    ],
                },
                event_type="state.hydrate",
            )
            # Explicit mismatched --slot + --unit raises ValueError
            with self.assertRaises(ValueError):
                session_hibernate.hibernate_slot(state_path, unit_id="u01", slot_id="slot-dev-1", offline=True)

            # Hibernating u01 by --unit must NOT hijack busy slot-dev-1 or close/probe u02's live pane wA:p3!
            probed_live = [{"pane_id": "wA:p3", "tab_id": "wA:t2", "workspace_id": "wA", "agent": "agy", "agent_session": {"value": "u02-live-session-1234"}}]
            hib_u01 = session_hibernate.hibernate_slot(
                state_path, unit_id="u01",
                agent_runner=lambda _c, _t: (0, json.dumps(probed_live), ""),
                probe_runner=lambda _c, _t: (0, agy_help, ""),
            )
            self.assertIsNone(hib_u01["slotId"])
            self.assertIsNone(hib_u01["closePaneId"])
            self.assertIsNone(hib_u01["closeTabId"])
            self.assertIsNone(hib_u01["sessionId"])
            st_hijack = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st_hijack["slots"]["slot-dev-1"]["status"], "busy")
            self.assertEqual(st_hijack["slots"]["slot-dev-1"]["unitId"], "u02")
            self.assertEqual(st_hijack["slots"]["slot-dev-1"]["paneId"], "wA:p3")

            # (b) park -> hibernate -> resume-plan --clear-on-resume -> release-slot --unit round-trip preserves unitId
            state_rt = root / "rt" / ".orchestrator" / "state.json"
            self._seed_state(state_rt, wt_dir)
            capacity_guard.release_slot(state_rt, unit_id="u01", action="park")
            st_parked = json.loads(state_rt.read_text(encoding="utf-8"))
            self.assertIsNone(st_parked["slots"]["slot-dev-1"]["unitId"])

            hib_rt = session_hibernate.hibernate_slot(
                state_rt, unit_id="u01", session_id="352551f9-4463-40f5-a213-dfcd2f9e6aea",
                probe_runner=lambda _c, _t: (0, agy_help, ""),
            )
            self.assertEqual(hib_rt["slotId"], "slot-dev-1")
            st_hib = json.loads(state_rt.read_text(encoding="utf-8"))
            self.assertEqual(st_hib["slots"]["slot-dev-1"]["unitId"], "u01")
            self.assertEqual(st_hib["slots"]["slot-dev-1"]["status"], "hibernated")

            rp_rt = session_hibernate.build_resume_plan(state_rt, unit_id="u01", clear_on_resume=True)
            self.assertEqual(rp_rt["mode"], "resume")
            st_res = json.loads(state_rt.read_text(encoding="utf-8"))
            self.assertEqual(st_res["slots"]["slot-dev-1"]["status"], "busy")
            self.assertEqual(st_res["slots"]["slot-dev-1"]["unitId"], "u01")
            rel_done = capacity_guard.release_slot(state_rt, unit_id="u01", action="close")
            self.assertTrue(rel_done["ok"])
            self.assertEqual(rel_done["slotId"], "slot-dev-1")

            # (c) Concurrent/TOCTOU double --clear-on-resume fails closed under flock
            state_race = root / "race" / ".orchestrator" / "state.json"
            self._seed_state(state_race, wt_dir)
            session_hibernate.hibernate_slot(
                state_race, unit_id="u01", session_id="352551f9-4463-40f5-a213-dfcd2f9e6aea",
                probe_runner=lambda _c, _t: (0, agy_help, ""),
            )
            orig_locked = session_hibernate.locked_state_update
            fired = [False]

            def racing_locked_update(sp: Path, updater: Any, **kw: Any) -> Any:
                if not fired[0]:
                    fired[0] = True
                    # Simulate a winning concurrent caller clearing u01 before our flock acquires
                    orig_locked(sp, lambda s: {**s, "hibernatedSessions": {}}, event_type="session.resumed", actor="lead", unit_id="u01")
                return orig_locked(sp, updater, **kw)

            with mock.patch.object(session_hibernate, "locked_state_update", side_effect=racing_locked_update), self.assertRaises(ValueError):
                session_hibernate.build_resume_plan(state_race, unit_id="u01", clear_on_resume=True)

    def test_f03_relative_worktree_resolved_from_repo_root_outside_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            wt = root / "repo-wt" / "slot-dev-1"
            elsewhere = root / "other-cwd"
            repo.mkdir()
            wt.mkdir(parents=True)
            elsewhere.mkdir()
            state_path = repo / ".orchestrator" / "state.json"
            self._seed_state(state_path, wt)
            event_log.locked_state_update(
                state_path,
                lambda st: {
                    **st,
                    "units": [{**st["units"][0], "worktree": "../repo-wt/slot-dev-1"}],
                    "slots": {"slot-dev-1": {**st["slots"]["slot-dev-1"], "worktree": "../repo-wt/slot-dev-1"}},
                },
                event_type="state.rel_wt",
            )
            agy_help = "Usage: agy\nOptions:\n  --conversation <id>\n"
            session_hibernate.hibernate_slot(
                state_path, unit_id="u01", session_id="352551f9-4463-40f5-a213-dfcd2f9e6aea",
                probe_runner=lambda _c, _t: (0, agy_help, ""),
            )
            old_cwd = os.getcwd()
            try:
                os.chdir(elsewhere)
                rp = session_hibernate.build_resume_plan(state_path, unit_id="u01")
            finally:
                os.chdir(old_cwd)
            self.assertEqual(rp["mode"], "resume")
            self.assertTrue(rp["prefixPreserved"])
            self.assertEqual(rp["worktree"], "../repo-wt/slot-dev-1")


if __name__ == "__main__":
    unittest.main()
