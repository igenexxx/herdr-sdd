---
id: "changes/2026-12-21-session-hibernation-and-wip-guard/spec"
title: "Spec: Session-ID Worker Hibernation, Strict Override Guard & Tier-M Live WIP HUD"
kind: change
status: completed
code_refs:
  - skills/herdr-orchestrate/scripts/session_hibernate.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/capacity_guard.py
  - skills/herdr-orchestrate/scripts/capacity_probes.py
  - skills/herdr-orchestrate/scripts/capacity_slots.py
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/herdr-orchestrate/SKILL.md
  - skills/herdr-hud/src/herdr_hud/resource_guard.py
  - skills/herdr-hud/src/herdr_hud/resource_view.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-hud/src/herdr_hud/canvas.py
  - skills/herdr-hud/src/herdr_hud/runner.py
  - skills/herdr-hud/SKILL.md
updated_at: "2026-12-21"
---

# Technical Spec: Session-ID Worker Hibernation, Strict Override Guard & Tier-M Live WIP HUD

[<- Change Overview](README.md)

## 1. Requirement & Contract Deltas

### ADDED

#### 1.1 Harness Resume-Flag Discovery (`skills/herdr-orchestrate/config/model-routing.json` & `harness_probe.py`)
- Add `"resumeFlag": ["--conversation", "--resume"]` to `flagProbes` in `skills/herdr-orchestrate/config/model-routing.json`.
- Extend `harness_probe.py` probe output (additive field `"resumeFlag": str | None`) so `probe_harness_capabilities()` dynamically discovers `--conversation` (e.g. `agy`) or `--resume` (e.g. `claude`) from live `--help` output without hardcoding harness-specific flags in Python.
- For harnesses whose `--help` exposes neither flag (or is unusable), `"resumeFlag"` is `None` (backward-compatible with cached `harness-capabilities.json` entries missing `"resumeFlag"`).

#### 1.2 Session-ID Hibernation & Resume Planning (`skills/herdr-orchestrate/scripts/session_hibernate.py`, `<= 280` LOC)
- **Strict Session ID Validation:** Validate every `sessionId` against `^[A-Za-z0-9][A-Za-z0-9._:-]{3,127}$` (rejects empty strings, whitespace, control characters, shell metacharacters, and leading `-`).
- **Live Session Discovery (`probe_pane_session_id()`):**
  - When `--session-id` is not explicitly supplied to `hibernate-slot` (and `--offline` is not set), inspect `herdr agent list` via injectable `CapacityRunnerFn` (`timeout=4.0`, `shell=False`) and extract `agent_session.value` for the unit's `paneId` (falling back to `agentName` match within the workspace).
  - Never raise if `agent_session` is absent or `herdr` is offline; record `sessionId: null`, `resumeSupported: false`, and `fallbackReason` so Lead can still close the pane safely and fall back to a fresh session on rework.
- **`state.json["hibernatedSessions"]` Contract (Optional, Managed Under `flock`):**
  ```json
  "hibernatedSessions": {
    "u3-web": {
      "unitId": "u3-web",
      "slotId": "slot-dev-2",
      "role": "dev-front",
      "kind": "agy",
      "sessionId": "352551f9-4463-40f5-a213-dfcd2f9e6aea",
      "resumeFlag": "--conversation",
      "resumeSupported": true,
      "model": "gemini-pro-orchestrator",
      "effort": "high",
      "launchFlags": ["--model", "gemini-pro-orchestrator", "--effort", "high"],
      "autoApproveFlags": ["--dangerously-skip-permissions"],
      "sandboxFlags": [],
      "worktree": "../agent-memory-wt/slot-dev-2",
      "branch": "feat/u3-web",
      "closedPaneId": "wB:p4",
      "closedTabId": "wB:t2",
      "hibernatedAt": "2026-12-21T15:48:40Z",
      "reason": "await-gate"
    }
  }
  ```
  - Also upsert a compact summary entry `{unitId, slotId, kind, sessionId, status: "hibernated", worktree, updatedAt}` in `state.json["sessions"]` (deduplicated by `unitId`) so existing `sessions[]` consumers observe hibernated workers.
  - If a matching slot exists in `state.json["slots"]`, update it to `status: "hibernated"`, `paneId: null`, `tabId: null`, `sessionId: <id>`, `lastReleasedAt: <ISO-UTC>` (keeping `worktree`, `lastUnits`, `lastModes` intact for transitive role-independence checks and zero live capacity weight).
  - Emit `"session.hibernated"` event to `.orchestrator/events.jsonl` under `flock`.
- **CLI Subcommand `orch-guard.py hibernate-slot`:**
  - Flags: `--state` (default `.orchestrator/state.json`), `--unit` (required unless `--slot` given), `--slot`, `--pane`, `--session-id`, `--reason` (default `"await-gate"`), `--model-config`, `--offline`.
  - Returns exit `0` JSON: `{"ok": true, "unitId", "slotId", "sessionId", "resumeSupported", "resumeFlag", "closePaneId", "closeTabId", "clearHudWorker": "<paneId>", "record": {...}, "warnings": [...]}`.
- **CLI Subcommand `orch-guard.py resume-plan`:**
  - Flags: `--state` (default `.orchestrator/state.json`), `--unit` (required), `--model-config`, `--refresh-harnesses`, `--clear-on-resume` (optional flag to mark session active/consumed).
  - Looks up `state.json["hibernatedSessions"][unitId]`, verifies `worktree` still exists on disk (warning if missing), resolves `resumeFlag` from the record or live `harness_probe.py`, and returns:
    - When `sessionId` is valid AND `resumeFlag` is supported AND `worktree` exists: `{"ok": true, "mode": "resume", "unitId", "kind", "worktree", "branch", "sessionId", "resumeFlag", "resumeFlags": [resumeFlag, sessionId, *launchFlags, *autoApproveFlags, *sandboxFlags], "prefixPreserved": true, "warnings": [...]}`.
    - Otherwise (missing `sessionId`, unsupported `resumeFlag`, or missing `worktree`): `{"ok": true, "mode": "fresh", "fallbackFresh": true, "reason": "...", "unitId", "kind", "worktree", "launchFlags": [...], "warnings": [...]}`.
  - Exits `2` only if `unitId` is not found in `hibernatedSessions` or `state.json` is missing/invalid.
- **Unified `release-slot --action hibernate`:**
  - Extend `release-slot --action` choices from `("park", "close")` to `("park", "close", "hibernate")`, delegating `"hibernate"` to `hibernate_slot()` with optional `--session-id` / `--reason` / `--offline`.

#### 1.3 Strict `--skip-capacity-check` Guard Against Open Reapable Panes (`capacity_probes.py` & `capacity_guard.py`)
- Before honoring `--skip-capacity-check` in `enforce_init_worktree_capacity()` and `claim_slot()`:
  - Check live `reapableMergedPanes` (using `probe_live_agents`, unless `--offline`).
  - If `reapableMergedPanes` is non-empty AND `--force-override` is **not** set: **fail closed** (exit `2`) with code `"REAPABLE_PANES_PRESENT"`, listing `reapableMergedPanes[]` and guidance `"Hibernate or close settled terminal worker panes first (orch-guard.py hibernate-slot + herdr pane close), or pass --force-override."`.
  - When `--force-override` IS explicitly passed alongside `--skip-capacity-check`, allow the override and include `"forceOverride": true` and `"reapableCount": N` in the `CAPACITY_OVERRIDE` audit line in `.orchestrator/decisions.md` and `capacity.override` event in `events.jsonl`.
- Keep `reapableMergedPanes` clean of already-hibernated slots/panes (`status == "hibernated"` has `paneId: null` and weight `0`).

#### 1.4 Watchdog-Independent Live WIP & Hibernated Badges in Top HUD (`skills/herdr-hud/src/herdr_hud/resource_view.py`, `<= 180` LOC)
- **Zero-Subprocess In-Memory Live WIP Evaluation (`compute_live_resource_summary()`):**
  - Consumes only `herdr_snapshot`, `orch_state`, `plan`, `workspace_id`, `lead_pane_id`, `hud_pane_id`, and `defaults.resources` caps (`maxLiveWorkers`, `maxGlobalAgents`). **Strictly zero subprocess calls (`ps`, `vm_stat`, `herdr`)** in the 1 Hz HUD render path.
  - Computes `live_workers`, `max_live_workers`, `global_agents`, `max_global_agents`, `reapable_count` (idle/done panes mapped to terminal units), and `hibernated_count` (`len(orch_state.get("hibernatedSessions") or {})`).
- **Unified Header Badge (`render_live_resource_badges()`):**
  - When `hud_state["watchdog"]` already reports `low_memory`, `worker_limit_exceeded`, or `reaped_count > 0`, preserve existing `render_resource_badge(hud_state)` behavior.
  - Otherwise (including **all `Tier S` / `Tier M` runs without `herdr-hud watch`**), if `live_workers > max_live_workers` or `global_agents > max_global_agents`, immediately render `⚠ WIP <live>/<max>` (bold yellow/red; append `·<reapable> idle` when `reapable_count > 0`).
  - Whenever `hibernated_count > 0`, render a compact `💤 <N> hib` (gray/dim) badge alongside the header status pills.
- **Snapshot Exposure:** Include `live_resources` summary in `snapshot.json` payload (so custom `render.py` / `full_render.py` scripts can also display live WIP and hibernated session counts without spawning subprocesses).

### MODIFIED
- **`skills/herdr-orchestrate/scripts/orch-guard.py`:** Register `hibernate-slot` and `resume-plan` subcommands (via `register_hibernate_subcommands(sub)` to keep `orch-guard.py <= 350` LOC) and add `--force-override` to `init-worktree`.
- **`skills/herdr-orchestrate/scripts/capacity_guard.py` & `capacity_slots.py`:** Support `"hibernated"` slot status (0 active capacity weight, never claimed as a live warm pane without resume, preserved in `lastUnits`/`lastModes` for role independence), extend `release-slot --action` with `"hibernate"`, and enforce `--force-override` when `reapableMergedPanes` is non-empty on `claim-slot --skip-capacity-check`.
- **`skills/herdr-orchestrate/scripts/capacity_probes.py`:** Enforce `REAPABLE_PANES_PRESENT` when `--skip-capacity-check` is passed without `--force-override` while reapable merged panes are live; update `terminal_cleanup_hint()` to suggest `"hibernate_or_close"` with the unit's `paneId`/`tabId`/`worktree`.
- **`skills/herdr-hud/src/herdr_hud/resource_guard.py`:** Treat slot `status == "hibernated"` as closed/non-busy (ignored by live pane reaping) and reuse shared helper logic cleanly without exceeding `350` LOC.
- **`skills/herdr-hud/src/herdr_hud/runner.py`, `canvas.py`, `sdd.py`:** Pass the in-memory `live_resources` dict from `HudRunner.render_once()` through `CanvasContext` into `render_sdd_dashboard()` so `Tier S`/`M`/`L` Top HUDs always show live `⚠ WIP` and `💤 hib` badges.
- **`skills/herdr-orchestrate/SKILL.md` (`< 24,000` B), `references/phase-playbooks.md`, `references/safety-hooks-and-worktrees.md`, `skills/herdr-hud/SKILL.md` (`< 24,000` B):**
  - Replace the `await-gate` live-pane parking rule in `herdr-orchestrate/SKILL.md` §6 with **Session-ID Hibernation** (`hibernate-slot` -> `herdr pane close` -> `--clear-worker`; wake via `resume-plan` only if rework is required).
  - Document `REAPABLE_PANES_PRESENT` / `--force-override` and Tier-M live `⚠ WIP` / `💤 hib` HUD badges.

### REMOVED
- Live-pane `await-gate` retention rule after `status: merged` in `herdr-orchestrate/SKILL.md` §6 (superseded by Session-ID Hibernation so `maxLiveWorkers` and `herdr-hud watch` auto-reaper no longer conflict with warm rework).

## 2. Module-by-Module Plan
- **Orchestrator (`u01`):** new `skills/herdr-orchestrate/scripts/session_hibernate.py`, minimal wiring in `orch-guard.py`, `capacity_guard.py`, `capacity_probes.py`, `capacity_slots.py`, `harness_probe.py`, `config/model-routing.json`, docs (`SKILL.md` + `references/`), adversarial `tests/test_session_hibernate.py` + `tests/test_capacity_guard.py`.
- **HUD (`u02`):** new `skills/herdr-hud/src/herdr_hud/resource_view.py`, minimal wiring in `runner.py`, `canvas.py`, `sdd.py`, `resource_guard.py`, docs (`skills/herdr-hud/SKILL.md`), adversarial `tests/test_resource_guard.py` + `tests/test_watchdog_and_sdd.py`.

## 3. Security & Guardrail Impact
Verify against [guardrails-and-nfr.md](../../../architecture/guardrails-and-nfr.md):
- **Injection Prevention:** `sessionId` and `resumeFlag` are strictly validated (`^[A-Za-z0-9][A-Za-z0-9._:-]{3,127}$`, `^--[a-z][a-z0-9-]{1,31}$`) and emitted only as argv lists (`shell=False`), never interpolated into shell strings.
- **Role Independence Preserved:** Hibernated slots keep `lastUnits` and `lastModes` intact in `state.json["slots"]` so gate roles (`qa`/`sec`/`rev`) still cannot reuse a dev writer's slot or worktree.
- **Zero Subprocess / Zero Secret Leakage in 1 Hz HUD:** `resource_view.py` operates strictly on in-memory `herdr_snapshot` + `orch_state` JSON (no `ps`, no `args`, no transcript file reads).
- **Auditable Overrides:** Bypassing `REAPABLE_PANES_PRESENT` requires explicit `--force-override` and writes `forceOverride=true` + `reapableCount` to both `.orchestrator/decisions.md` and `events.jsonl` under `flock`.
