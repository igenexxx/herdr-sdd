---
id: "changes/2026-12-21-worker-lifecycle-and-oom-guard/gates"
title: "Gates: Worker Lifecycle Control, Slot Pool & OOM Guard"
kind: change
status: completed
code_refs:
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/repo-context/scripts/lib/rules-plan.mjs
  - plugin/doctor.py
updated_at: "2026-12-21"
---

# Implementation Tasks & Acceptance Gates: Worker Lifecycle Control, Slot Pool & OOM Guard

[<- Change Overview](README.md) · [Spec](spec.md) · [Executable Plan](plan.json)

## 1. Atomic Implementation Tasks
<!-- Keep gates.md immutable inside parallel worker worktrees to prevent merge conflicts and reward hacking;
     herdr-orchestrate hydrates live state from plan.json into .orchestrator/state.json and checks off tasks once during fold. -->
- [x] **T1 (`u01`):** Implement `skills/herdr-orchestrate/scripts/capacity_guard.py` (`probe_memory_mb`, `probe_live_agents`, `check_capacity`, `claim_slot`, `release_slot`) and add `capacityDefaults` to `config/model-routing.json`.
- [x] **T2 (`u01`):** Wire `check-capacity`, `claim-slot`, `release-slot`, `init-worktree` admission gate (`--skip-capacity-check` audit log), and `record-event` `cleanupHint` in `orch-guard.py`; keep `orch-guard.py <= 350` LOC and update `SKILL.md` (`< 24,000` B) + `references/`.
- [x] **T3 (`u01`):** Add adversarial unit/CLI tests in `skills/herdr-orchestrate/tests/test_capacity_guard.py` covering Linux/macOS/unavailable memory parsing, global/workspace caps, slot weights, slot reuse, role-independence denial, `--skip-capacity-check` audit logging, and `cleanupHint`.
- [x] **T4 (`u02`):** Implement `skills/herdr-hud/src/herdr_hud/resource_guard.py` (memory probe, secret-safe `ps -eo pid,ppid,rss,comm` RSS summary, 6-predicate zombie reaper, `render_resource_badge`) and add fail-closed `"resources"` section to `defaults.json` & `config.py`.
- [x] **T5 (`u02`):** Wire `resource_guard` into `watchdog.py`, add `--no-reap` / `--reap-merged-after-sec` to `cli.py`, append header badge in `sdd.py`, and update `skills/herdr-hud/SKILL.md` (`< 24,000` B) + `README.md`.
- [x] **T6 (`u02`):** Add adversarial tests in `skills/herdr-hud/tests/test_resource_guard.py` and update `test_cli_help.py` / `test_watchdog_and_sdd.py` verifying all 6 safety predicates, grace period, emergency free-slot eviction under low memory, zero `args` leakage, and HUD badges.
- [x] **T7 (`u03`):** Extend `change-plan.schema.json`, `validator-rules.json`, and `rules-plan.mjs` (`<= 249` LOC) with optional capacity/profile/slotWeight fields in `CTX-016` + add valid/invalid cases in `validate-context.test.mjs`.
- [x] **T8 (`u03`):** Add `plugin/resource_audit.py` (`<= 120` LOC), wire optional `resources` field into `plugin/doctor.py` (`<= 350` LOC), and add adversarial tests in `tests/test_plugin_and_doctor.py`.
- [x] **T9 (Stage 0 Spike `T6`):** Verify non-persistent lean MCP suppression flags on installed harnesses (`agy --settings` and any other installed CLI) before documenting exact keys; record result + `If it fails` fallback in `open-questions.md`.

## 2. Automated Verification
- [x] `bash -n install.sh` & `shellcheck install.sh`
- [x] `ruff check --isolated --target-version py310 mcp_server mcp_server/herdr-sdd-mcp plugin plugin/herdr-sdd-doctor skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests`
- [x] `G4-loc` check: every non-test `.py`/`.mjs` `<= 350` LOC (`skills/repo-context/scripts/** <= 249` LOC), every `SKILL.md < 24,000` B, `EXE001`/`EXE002` clean
- [x] `python3 -m unittest discover -s tests`
- [x] `(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests)`
- [x] `python3 -m unittest discover -s skills/herdr-orchestrate/tests`
- [x] `node --test skills/repo-context/scripts/validate-context.test.mjs`
- [x] `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict`

## 3. Live / End-to-End Gates

| Gate | Command / Procedure | Expected Result | Evidence Path (`.evidence/`) |
|---|---|---|---|
| **G5-capacity** | `python3 skills/herdr-orchestrate/scripts/orch-guard.py check-capacity --state <tmp-state> --max-workers 1 --offline` (with 1 simulated live worker) and `claim-slot` overflow + role-independence checks | Exit `2` with `WORKER_LIMIT_EXCEEDED` / `SLOTS_EXHAUSTED`, exit `0` after `release-slot`, audit log written on `--skip-capacity-check` | `.evidence/2026-12-21-worker-lifecycle-and-oom-guard/g5-capacity.txt` |
| **G5-reaper** | Run `herdr-hud watch --once` against a fake/stubbed snapshot containing Lead, HUD, `working` worker, unmapped user pane, `busy` slot, and an expired `merged` idle worker (`> reap_merged_after_sec`) | Only the expired `merged` idle worker receives `close_pane`; Lead/HUD/working/unmapped/busy panes stay untouched; zero `args` / secret strings in state or logs | `.evidence/2026-12-21-worker-lifecycle-and-oom-guard/g5-reaper.txt` |
| **G5-doctor** | `python3 plugin/doctor.py --json` + `python3 skills/herdr-orchestrate/scripts/orch-guard.py check-capacity --help` + `skills/herdr-hud/bin/herdr-hud watch --help` | `ok: true`, `.resources.memAvailableMb` populated (or `null` when unavailable), `--no-reap` & `--reap-merged-after-sec` present | `.evidence/2026-12-21-worker-lifecycle-and-oom-guard/g5-doctor.txt` |
| **G5-spike-t6** | Probe `agy --settings` / installed harness CLI help for session-scoped MCP server override without modifying global user config | Verified exact suppression JSON key recorded in `open-questions.md` `T6`, or clean advisory fallback confirmed | `.evidence/2026-12-21-worker-lifecycle-and-oom-guard/g5-spike-t6.txt` |
