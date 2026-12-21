---
id: "changes/2026-12-21-session-hibernation-and-wip-guard/gates"
title: "Gates: Session-ID Worker Hibernation, Strict Override Guard & Tier-M Live WIP HUD"
kind: change
status: completed
code_refs:
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/capacity_guard.py
  - skills/herdr-orchestrate/scripts/capacity_probes.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-hud/src/herdr_hud/runner.py
updated_at: "2026-12-21"
---

# Implementation Tasks & Acceptance Gates: Session-ID Worker Hibernation, Strict Override Guard & Tier-M Live WIP HUD

[<- Change Overview](README.md) · [Spec](spec.md) · [Executable Plan](plan.json)

## 1. Atomic Implementation Tasks
<!-- Keep gates.md immutable inside parallel worker worktrees; check off tasks once during fold. -->
- [x] **T1 (`u01`):** Add `"resumeFlag"` probe to `skills/herdr-orchestrate/config/model-routing.json` and `harness_probe.py`; keep `harness_probe.py <= 350` LOC.
- [x] **T2 (`u01`):** Implement `skills/herdr-orchestrate/scripts/session_hibernate.py` (`<= 280` LOC) with strict `sessionId` validation, `probe_pane_session_id()`, `hibernate_slot()`, `build_resume_plan()`, and `register_hibernate_subcommands(sub)`.
- [x] **T3 (`u01`):** Wire `hibernate-slot`, `resume-plan`, `release-slot --action hibernate`, `"hibernated"` slot handling, and `REAPABLE_PANES_PRESENT` + `--force-override` guard in `orch-guard.py`, `capacity_guard.py`, `capacity_probes.py`, and `capacity_slots.py` (every file `<= 350` LOC).
- [x] **T4 (`u01`):** Update `skills/herdr-orchestrate/SKILL.md` (`< 24,000` B), `references/phase-playbooks.md`, and `references/safety-hooks-and-worktrees.md` replacing post-merge live `await-gate` parking with Session-ID Hibernation.
- [x] **T5 (`u01`):** Add adversarial tests in `skills/herdr-orchestrate/tests/test_session_hibernate.py` and extend `test_capacity_guard.py` covering valid/malicious `sessionId`, live `herdr agent list` session extraction, prefix-preserving `resume-plan`, unsupported-harness `fallbackFresh`, `REAPABLE_PANES_PRESENT` vs `--force-override` audit, and transitive role independence on hibernated slots.
- [x] **T6 (`u02`):** Implement `skills/herdr-hud/src/herdr_hud/resource_view.py` (`<= 180` LOC) with zero-subprocess `compute_live_resource_summary()` and `render_live_resource_badges()` (`⚠ WIP <live>/<max>`, `·<N> idle`, `💤 <N> hib`).
- [x] **T7 (`u02`):** Wire `live_resources` into `runner.py`, `canvas.py`, `sdd.py`, and `"hibernated"` slot handling in `resource_guard.py` (every file `<= 350` LOC), and update `skills/herdr-hud/SKILL.md` (`< 24,000` B).
- [x] **T8 (`u02`):** Add adversarial tests in `skills/herdr-hud/tests/test_resource_guard.py` and `test_watchdog_and_sdd.py` verifying Tier-M `⚠ WIP 5/3·2 idle` rendering without watchdog, `💤 2 hib` rendering, watchdog badge precedence, zero subprocess calls in `render_once()`, and `"hibernated"` slot exclusion from reaping.

## 2. Automated Verification
- [x] `bash -n install.sh`
- [x] `ruff check --isolated --target-version py310 mcp_server mcp_server/herdr-sdd-mcp plugin plugin/herdr-sdd-doctor skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests`
- [x] `G4-loc` check: every non-test `.py`/`.mjs` `<= 350` LOC (`skills/repo-context/scripts/** <= 249` LOC), every `SKILL.md < 24,000` B
- [x] `python3 -m unittest discover -s tests -v`
- [x] `(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)`
- [x] `python3 -m unittest discover -s skills/herdr-orchestrate/tests -v`
- [x] `node --test skills/repo-context/scripts/validate-context.test.mjs`
- [x] `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict`

## 3. Live / End-to-End Gates

| Gate | Command / Procedure | Expected Result | Evidence Path (`.evidence/`) |
|---|---|---|---|
| **G6-hibernate** | Run `orch-guard.py hibernate-slot --help`, `orch-guard.py resume-plan --help`, plus temp-repo round-trip: `hydrate` -> `claim-slot` -> `record-event (merged)` -> verify `--skip-capacity-check` fails with `REAPABLE_PANES_PRESENT` -> `hibernate-slot --session-id <uuid>` -> `resume-plan --unit <uid>` | `REAPABLE_PANES_PRESENT` blocks unforced override; `hibernate-slot` records `hibernatedSessions[uid]` + frees slot weight; `resume-plan` returns exact `["--conversation", "<uuid>", ...]` flags; `--force-override` logs audited `CAPACITY_OVERRIDE` | `.evidence/2026-12-21-session-hibernation-and-wip-guard/g6-hibernate.txt` |
| **G6-wip-hud** | Render `render_sdd_dashboard()` / `HudRunner.render_once()` with a simulated `Tier M` snapshot (5 live workers, 2 idle merged panes, 2 hibernated sessions, **no** `watchdog` entry in `hud_state`) | Header renders `⚠ WIP 5/3·2 idle` and `💤 2 hib` with zero subprocess calls; `snapshot.json` exposes `live_resources` | `.evidence/2026-12-21-session-hibernation-and-wip-guard/g6-wip-hud.txt` |
| **G6-harness-probe** | `python3 skills/herdr-orchestrate/scripts/orch-guard.py probe-harness --kind agy` | Output includes `"resumeFlag": "--conversation"` (and `"--resume"` if `claude` is installed) | `.evidence/2026-12-21-session-hibernation-and-wip-guard/g6-harness-probe.txt` |
