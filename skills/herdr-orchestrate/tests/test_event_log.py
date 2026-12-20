"""Adversarial unit and multi-process concurrency tests for event_log.py."""

from __future__ import annotations

import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
ORCH_GUARD_SCRIPT = SCRIPTS_DIR / "orch-guard.py"


def _load_modules() -> Any:
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import event_log as el

    return el


event_log = _load_modules()


class EventLogTest(unittest.TestCase):
    def test_private_dir_mode_and_lock_derived_from_state_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "nested" / ".orchestrator" / "state.json"
            ev_path = event_log.events_path_for(state_path)
            self.assertEqual(ev_path, state_path.parent / "events.jsonl")

            ev = event_log.append_event(
                ev_path,
                event_type="wave.start",
                actor="lead",
                unit_id="u01",
                payload={"wave": 1},
                state_path=state_path,
            )
            self.assertEqual(ev["seq"], 1)
            self.assertEqual(ev["actor"], "lead")
            self.assertEqual(ev["type"], "wave.start")
            self.assertEqual(ev["unitId"], "u01")
            self.assertTrue(ev["ts"].endswith("Z"))
            self.assertTrue((state_path.parent / ".state.lock").is_file())
            mode = stat.S_IMODE(state_path.parent.stat().st_mode)
            self.assertEqual(mode, 0o700)

    def test_truncated_trailing_line_recovery_and_interior_corruption_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_path = root / ".orchestrator" / "events.jsonl"
            ev_path.parent.mkdir(parents=True, mode=0o700)

            # Valid events followed by a crash-truncated trailing line without newline
            ev1 = {"ts": "2026-12-20T00:00:01Z", "seq": 1, "actor": "lead", "type": "a", "unitId": None, "payload": {}}
            ev2 = {"ts": "2026-12-20T00:00:02Z", "seq": 2, "actor": "lead", "type": "b", "unitId": "u01", "payload": {}}
            ev_path.write_text(
                json.dumps(ev1) + "\n" + json.dumps(ev2) + "\n" + '{"ts":"2026-12-20T00:00:03Z","seq":3,"trun',
                encoding="utf-8",
            )

            # read_events tolerates the truncated trailing line
            loaded = event_log.read_events(ev_path)
            self.assertEqual([e["seq"] for e in loaded], [1, 2])

            # Subsequent append_event truncates the corrupt tail cleanly and writes seq 3
            ev3 = event_log.append_event(ev_path, event_type="c", actor="watchdog", payload={"ok": True})
            self.assertEqual(ev3["seq"], 3)
            reloaded = event_log.read_events(ev_path)
            self.assertEqual([e["seq"] for e in reloaded], [1, 2, 3])
            self.assertEqual(reloaded[-1]["type"], "c")

            # Interior corrupt line MUST fail closed rather than silently dropping data
            bad_path = root / ".orchestrator" / "interior_bad.jsonl"
            bad_path.write_text(
                json.dumps(ev1) + "\n" + "{corrupt_interior\n" + json.dumps(ev2) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                event_log.read_events(bad_path)

            # Interior non-object JSON also raises
            non_obj_path = root / ".orchestrator" / "non_obj.jsonl"
            non_obj_path.write_text(json.dumps(ev1) + "\n" + "[1, 2, 3]\n" + json.dumps(ev2) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                event_log.read_events(non_obj_path)

    def test_materialize_state_lossless_snapshot_and_deep_patches(self) -> None:
        base_snapshot = {
            "leadShift": 1,
            "changeSlug": "2026-12-20-slice-2",
            "hud": {"sessionDir": "/tmp/hud-1", "status": "active"},
            "watchdogPaneId": "pane-wd",
            "sleepGuard": {"pid": 4242, "active": True},
            "ownedTabs": ["tab-1"],
            "ownedPanes": ["pane-1"],
            "units": [
                {"id": "u01", "role": "dev-back", "status": "pending", "paneId": "p1", "tabId": "t1", "worktree": "/wt/u01"},
                {"id": "u02", "role": "dev-back", "status": "pending", "attempts": 0},
            ],
        }
        events = [
            {"seq": 1, "type": "state.hydrate", "unitId": None, "payload": {"snapshot": base_snapshot}},
            {
                "seq": 2,
                "type": "hud.update",
                "unitId": None,
                "payload": {"statePatch": {"hud": {"status": "watching"}, "ownedTabs": ["tab-1", "tab-2"]}},
            },
            {
                "seq": 3,
                "type": "unit.start",
                "unitId": "u02",
                "payload": {"unitPatch": {"status": "running", "paneId": "p2", "tabId": "t2", "worktree": "/wt/u02"}},
            },
            {
                "seq": 4,
                "type": "unit.add",
                "unitId": "u03",
                "payload": {"unitPatch": {"role": "qa", "status": "pending"}},
            },
            {
                "seq": 5,
                "type": "audit.note",
                "unitId": None,
                "payload": {"note": "informational only"},
            },
        ]

        materialized = event_log.materialize_state(events)
        self.assertEqual(materialized["lastEventSeq"], 5)
        # Unmodeled Lead runtime keys preserved losslessly across deep merge
        self.assertEqual(materialized["hud"], {"sessionDir": "/tmp/hud-1", "status": "watching"})
        self.assertEqual(materialized["watchdogPaneId"], "pane-wd")
        self.assertEqual(materialized["sleepGuard"], {"pid": 4242, "active": True})
        self.assertEqual(materialized["ownedTabs"], ["tab-1", "tab-2"])
        self.assertEqual(materialized["ownedPanes"], ["pane-1"])

        by_id = {u["id"]: u for u in materialized["units"]}
        self.assertEqual(by_id["u01"]["paneId"], "p1")
        self.assertEqual(by_id["u01"]["worktree"], "/wt/u01")
        self.assertEqual(by_id["u02"]["status"], "running")
        self.assertEqual(by_id["u02"]["attempts"], 0)
        self.assertEqual(by_id["u02"]["paneId"], "p2")
        self.assertEqual(by_id["u03"], {"id": "u03", "role": "qa", "status": "pending"})

        # Empty events leaves base_state untouched (deep copy)
        orig = {"a": {"b": 1}}
        copied = event_log.materialize_state([], base_state=orig)
        copied["a"]["b"] = 99
        self.assertEqual(orig["a"]["b"], 1)

    def test_locked_state_update_record_event_and_rebuild_state_cli_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_path = root / ".orchestrator" / "state.json"
            events_path = root / ".orchestrator" / "events.jsonl"

            event_log.locked_state_update(
                state_path,
                lambda _st: {
                    "leadShift": 1,
                    "hud": {"sessionDir": "/tmp/h", "mode": "top-hud"},
                    "watchdogPaneId": "wd-9",
                    "units": [{"id": "u02", "status": "pending", "attempts": 0}],
                },
                event_type="state.hydrate",
            )

            proc_rec = subprocess.run(
                [
                    sys.executable, str(ORCH_GUARD_SCRIPT), "record-event",
                    "--state", str(state_path),
                    "--type", "unit.started",
                    "--actor", "lead",
                    "--unit", "u02",
                    "--state-patch", json.dumps({"hud": {"status": "running"}}),
                    "--unit-patch", json.dumps({"status": "running", "paneId": "p-22"}),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc_rec.returncode, 0, proc_rec.stderr)
            rec_out = json.loads(proc_rec.stdout)
            self.assertTrue(rec_out["ok"])
            self.assertEqual(rec_out["seq"], 2)

            before_delete = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(before_delete["lastEventSeq"], 2)
            self.assertEqual(before_delete["hud"], {"sessionDir": "/tmp/h", "mode": "top-hud", "status": "running"})
            self.assertEqual(before_delete["units"][0]["paneId"], "p-22")

            # Delete state.json and rebuild deterministically from events.jsonl
            state_path.unlink()
            proc_reb = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "rebuild-state", "--state", str(state_path), "--events", str(events_path)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc_reb.returncode, 0, proc_reb.stderr)
            reb_out = json.loads(proc_reb.stdout)
            self.assertEqual(reb_out, {"ok": True, "replayed": 2, "lastEventSeq": 2, "statePath": str(state_path)})
            rebuilt = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(rebuilt, before_delete)

            # Invalid non-object --state-patch fails closed with exit 2
            bad_rec = subprocess.run(
                [sys.executable, str(ORCH_GUARD_SCRIPT), "record-event", "--state", str(state_path), "--type", "x", "--state-patch", "[1,2]"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad_rec.returncode, 2)
            self.assertFalse(json.loads(bad_rec.stdout)["ok"])

    def test_multiprocess_flock_stress_has_zero_lost_updates_or_seq_gaps(self) -> None:
        workers, iters = 6, 15
        expected_total = workers * iters
        worker_code = (
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import event_log\n"
            "state_path = Path(sys.argv[2])\n"
            "wid = int(sys.argv[3])\n"
            "iters = int(sys.argv[4])\n"
            "for i in range(iters):\n"
            "    def bump(st, w=wid, step=i):\n"
            "        st['counter'] = int(st.get('counter', 0)) + 1\n"
            "        seen = list(st.get('seen', []))\n"
            "        seen.append(f'{w}:{step}')\n"
            "        st['seen'] = seen\n"
            "        return st\n"
            "    event_log.locked_state_update(state_path, bump, event_type='stress.tick', actor=f'w{wid}')\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / ".orchestrator" / "state.json"
            procs = [
                subprocess.Popen(
                    [sys.executable, "-c", worker_code, str(SCRIPTS_DIR), str(state_path), str(w), str(iters)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                for w in range(workers)
            ]
            for proc in procs:
                _, stderr = proc.communicate(timeout=30)
                self.assertEqual(proc.returncode, 0, stderr)

            final_state = json.loads(state_path.read_text(encoding="utf-8"))
            events = event_log.read_events(state_path.parent / "events.jsonl")
            self.assertEqual(final_state["counter"], expected_total)
            self.assertEqual(len(final_state["seen"]), expected_total)
            self.assertEqual(len(set(final_state["seen"])), expected_total)
            self.assertEqual([e["seq"] for e in events], list(range(1, expected_total + 1)))
            self.assertEqual(final_state["lastEventSeq"], expected_total)
            self.assertTrue((state_path.parent / ".state.lock").is_file())
            self.assertEqual(event_log.materialize_state(events), final_state)

    def test_unit_lifecycle_timestamps_and_frozen_duration_determinism(self) -> None:
        base_snapshot = {
            "units": [
                {"id": "u01", "status": "pending"},
                {"id": "u02", "status": "pending"},
                {"id": "u03", "status": "pending"},
                {"id": "u04", "status": "pending"},
            ]
        }
        events = [
            {"ts": "2026-12-20T10:00:00Z", "seq": 1, "type": "state.hydrate", "payload": {"snapshot": base_snapshot}},
            # u01: running -> done -> merged (merged MUST preserve done endedAt & durationSec)
            {"ts": "2026-12-20T10:01:00Z", "seq": 2, "type": "u.start", "unitId": "u01", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T10:03:05Z", "seq": 3, "type": "u.done", "unitId": "u01", "payload": {"unitPatch": {"status": "done"}}},
            {"ts": "2026-12-20T10:10:00Z", "seq": 4, "type": "u.merge", "unitId": "u01", "payload": {"unitPatch": {"status": "merged"}}},
            # u02: running -> failed -> retry running (clears endedAt/durationSec) -> done (freezes new durationSec)
            {"ts": "2026-12-20T10:00:10Z", "seq": 5, "type": "u.start", "unitId": "u02", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T10:00:55Z", "seq": 6, "type": "u.fail", "unitId": "u02", "payload": {"unitPatch": {"status": "failed"}}},
            {"ts": "2026-12-20T10:02:00Z", "seq": 7, "type": "u.retry", "unitId": "u02", "payload": {"unitPatch": {"status": "running"}}},
            # u03: skipped without prior running stamps endedAt without durationSec
            {"ts": "2026-12-20T10:02:30Z", "seq": 8, "type": "u.skip", "unitId": "u03", "payload": {"unitPatch": {"status": "skipped"}}},
            # u04: clock skew (endedAt before startedAt) clamps durationSec to 0
            {"ts": "2026-12-20T10:05:00+00:00", "seq": 9, "type": "u.start", "unitId": "u04", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T10:04:00+00:00", "seq": 10, "type": "u.done", "unitId": "u04", "payload": {"unitPatch": {"status": "done"}}},
        ]

        mid = event_log.materialize_state(events)
        by_id = {u["id"]: u for u in mid["units"]}

        # u01 froze at done (125s) and merged preserved original endedAt/durationSec
        self.assertEqual(by_id["u01"]["startedAt"], "2026-12-20T10:01:00Z")
        self.assertEqual(by_id["u01"]["endedAt"], "2026-12-20T10:03:05Z")
        self.assertEqual(by_id["u01"]["durationSec"], 125)

        # u02 retry cleared prior endedAt/durationSec and stamped fresh startedAt
        self.assertEqual(by_id["u02"]["status"], "running")
        self.assertEqual(by_id["u02"]["startedAt"], "2026-12-20T10:02:00Z")
        self.assertNotIn("endedAt", by_id["u02"])
        self.assertNotIn("durationSec", by_id["u02"])

        # Completing u02 retry freezes new durationSec (180s)
        events.append({"ts": "2026-12-20T10:05:00Z", "seq": 11, "type": "u.done", "unitId": "u02", "payload": {"unitPatch": {"status": "done"}}})
        final = event_log.materialize_state(events)
        by_id_final = {u["id"]: u for u in final["units"]}
        self.assertEqual(by_id_final["u02"]["endedAt"], "2026-12-20T10:05:00Z")
        self.assertEqual(by_id_final["u02"]["durationSec"], 180)

        # u03 skipped has endedAt, no startedAt/durationSec
        self.assertEqual(by_id_final["u03"]["endedAt"], "2026-12-20T10:02:30Z")
        self.assertNotIn("durationSec", by_id_final["u03"])

        # u04 clock skew clamped to 0
        self.assertEqual(by_id_final["u04"]["durationSec"], 0)

        # rebuild_state from events.jsonl reproduces identical timestamps & durationSec
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / ".orchestrator" / "state.json"
            ev_path = state_path.parent / "events.jsonl"
            ev_path.parent.mkdir(parents=True, mode=0o700)
            ev_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
            event_log.rebuild_state(state_path, ev_path)
            rebuilt = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(rebuilt, final)

    def test_unit_lifecycle_explicit_overrides_and_malformed_timestamps(self) -> None:
        events = [
            {
                "ts": "2026-12-20T11:00:00Z",
                "seq": 1,
                "type": "u.start",
                "unitId": "u01",
                "payload": {"unitPatch": {"status": "running", "startedAt": "2026-12-20T10:50:00Z"}},
            },
            {
                "ts": "2026-12-20T11:05:00Z",
                "seq": 2,
                "type": "u.done",
                "unitId": "u01",
                "payload": {"unitPatch": {"status": "done", "endedAt": "2026-12-20T10:55:00Z", "durationSec": 42}},
            },
            # Transitioning to merged preserves caller-supplied endedAt and durationSec
            {
                "ts": "2026-12-20T11:10:00Z",
                "seq": 3,
                "type": "u.merge",
                "unitId": "u01",
                "payload": {"unitPatch": {"status": "merged"}},
            },
            # Malformed / missing / non-string ts must never crash or inject garbage
            {"ts": "not-a-timestamp", "seq": 4, "type": "u.bad1", "unitId": "u02", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": 12345, "seq": 5, "type": "u.bad2", "unitId": "u02", "payload": {"unitPatch": {"status": "done"}}},
            {"seq": 6, "type": "u.bad3", "unitId": "u03", "payload": {"unitPatch": {"status": "running"}}},
        ]
        state = event_log.materialize_state(events)
        by_id = {u["id"]: u for u in state["units"]}
        self.assertEqual(by_id["u01"]["startedAt"], "2026-12-20T10:50:00Z")
        self.assertEqual(by_id["u01"]["endedAt"], "2026-12-20T10:55:00Z")
        self.assertEqual(by_id["u01"]["durationSec"], 42)
        self.assertNotIn("startedAt", by_id["u02"])
        self.assertNotIn("endedAt", by_id["u02"])
        self.assertNotIn("durationSec", by_id["u02"])
        self.assertEqual(by_id["u03"], {"id": "u03", "status": "running"})

    def test_indirect_unit_retry_through_briefed_pending_and_blocked(self) -> None:
        base_snapshot = {
            "units": [
                {"id": "u_brief", "status": "pending"},
                {"id": "u_pend", "status": "pending"},
                {"id": "u_block", "status": "pending"},
            ]
        }
        events = [
            {"ts": "2026-12-20T12:00:00Z", "seq": 1, "type": "state.hydrate", "payload": {"snapshot": base_snapshot}},
            # Attempt 1 fails on all three units (30s, 40s, 50s)
            {"ts": "2026-12-20T12:00:10Z", "seq": 2, "type": "u.run", "unitId": "u_brief", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T12:00:40Z", "seq": 3, "type": "u.fail", "unitId": "u_brief", "payload": {"unitPatch": {"status": "failed"}}},
            {"ts": "2026-12-20T12:01:00Z", "seq": 4, "type": "u.run", "unitId": "u_pend", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T12:01:40Z", "seq": 5, "type": "u.fail", "unitId": "u_pend", "payload": {"unitPatch": {"status": "failed"}}},
            {"ts": "2026-12-20T12:02:00Z", "seq": 6, "type": "u.run", "unitId": "u_block", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T12:02:50Z", "seq": 7, "type": "u.fail", "unitId": "u_block", "payload": {"unitPatch": {"status": "failed"}}},
            # Stage retries: failed -> briefed, failed -> pending, failed -> blocked
            {"ts": "2026-12-20T12:05:00Z", "seq": 8, "type": "u.stage", "unitId": "u_brief", "payload": {"unitPatch": {"status": "briefed"}}},
            {"ts": "2026-12-20T12:05:10Z", "seq": 9, "type": "u.stage", "unitId": "u_pend", "payload": {"unitPatch": {"status": "pending"}}},
            {"ts": "2026-12-20T12:05:20Z", "seq": 10, "type": "u.block", "unitId": "u_block", "payload": {"unitPatch": {"status": "blocked"}}},
        ]

        staged = event_log.materialize_state(events)
        by_staged = {u["id"]: u for u in staged["units"]}
        # Staged retries (briefed/pending) MUST NOT retain Attempt 1's stale endedAt/durationSec/startedAt
        for uid in ("u_brief", "u_pend"):
            self.assertNotIn("startedAt", by_staged[uid])
            self.assertNotIn("endedAt", by_staged[uid])
            self.assertNotIn("durationSec", by_staged[uid])

        # Attempt 2 runs and finishes on all three
        events.extend([
            {"ts": "2026-12-20T12:10:00Z", "seq": 11, "type": "u.run2", "unitId": "u_brief", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T12:11:15Z", "seq": 12, "type": "u.done2", "unitId": "u_brief", "payload": {"unitPatch": {"status": "done"}}},
            {"ts": "2026-12-20T12:12:00Z", "seq": 13, "type": "u.run2", "unitId": "u_pend", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T12:14:00Z", "seq": 14, "type": "u.done2", "unitId": "u_pend", "payload": {"unitPatch": {"status": "done"}}},
            {"ts": "2026-12-20T12:15:00Z", "seq": 15, "type": "u.run2", "unitId": "u_block", "payload": {"unitPatch": {"status": "running"}}},
            {"ts": "2026-12-20T12:15:25Z", "seq": 16, "type": "u.done2", "unitId": "u_block", "payload": {"unitPatch": {"status": "done"}}},
        ])

        final = event_log.materialize_state(events)
        by_final = {u["id"]: u for u in final["units"]}
        self.assertEqual(by_final["u_brief"]["startedAt"], "2026-12-20T12:10:00Z")
        self.assertEqual(by_final["u_brief"]["endedAt"], "2026-12-20T12:11:15Z")
        self.assertEqual(by_final["u_brief"]["durationSec"], 75)

        self.assertEqual(by_final["u_pend"]["startedAt"], "2026-12-20T12:12:00Z")
        self.assertEqual(by_final["u_pend"]["endedAt"], "2026-12-20T12:14:00Z")
        self.assertEqual(by_final["u_pend"]["durationSec"], 120)

        self.assertEqual(by_final["u_block"]["startedAt"], "2026-12-20T12:15:00Z")
        self.assertEqual(by_final["u_block"]["endedAt"], "2026-12-20T12:15:25Z")
        self.assertEqual(by_final["u_block"]["durationSec"], 25)

        # Deterministic rebuild_state round-trip
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / ".orchestrator" / "state.json"
            ev_path = state_path.parent / "events.jsonl"
            ev_path.parent.mkdir(parents=True, mode=0o700)
            ev_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
            event_log.rebuild_state(state_path, ev_path)
            rebuilt = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(rebuilt, final)


if __name__ == "__main__":
    unittest.main()
