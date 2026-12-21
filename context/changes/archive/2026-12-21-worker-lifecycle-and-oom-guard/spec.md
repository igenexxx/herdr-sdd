---
id: "changes/2026-12-21-worker-lifecycle-and-oom-guard/spec"
title: "Spec: Worker Lifecycle Control, Slot Pool & OOM Guard"
kind: change
status: completed
code_refs:
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/src/herdr_hud/config.py
  - skills/herdr-hud/config/defaults.json
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/repo-context/schemas/change-plan.schema.json
  - skills/repo-context/scripts/lib/rules-plan.mjs
  - skills/repo-context/config/validator-rules.json
  - plugin/doctor.py
updated_at: "2026-12-21"
---

# Technical Spec: Worker Lifecycle Control, Slot Pool & OOM Guard

[<- Change Overview](README.md)

## 1. Requirement & Contract Deltas

### ADDED

#### 1.1 `orch-guard.py` Capacity Admission Control (`skills/herdr-orchestrate/scripts/capacity_guard.py`, `<= 280` LOC)
- **Config Defaults (`skills/herdr-orchestrate/config/model-routing.json`):** Add optional `"capacityDefaults"` section (validated fail-closed in `model_router.py` or `capacity_guard.py` when present; sensible fallback if absent for backward compatibility):
  ```json
  "capacityDefaults": {
    "maxLiveWorkers": 3,
    "maxGlobalAgents": 6,
    "minAvailableMemMb": 1200,
    "reapMergedAfterSec": 60,
    "slotWeightDefault": 1
  }
  ```
- **Pure-Stdlib OS Memory Probe (`probe_memory_mb()`):**
  - On Linux/WSL: parse `/proc/meminfo` fields (`MemAvailable`, `MemTotal`, `SwapFree`, `SwapTotal`) converting KiB -> MiB integers; never raise on unreadable/malformed lines.
  - On macOS: invoke `vm_stat` + `sysctl -n hw.memsize` (`timeout=1.0`, `shell=False`) and compute `(pages_free + pages_inactive + pages_purgeable) * page_size / 1048576`.
  - When unavailable or unsupported OS: return `{"availableMb": None, "totalMb": None, "swapFreeMb": None, "swapTotalMb": None, "source": "unavailable"}` (never invent synthetic memory figures).
- **Live Agent Census (`probe_live_agents()`):**
  - Invoke `herdr agent list` (injectable runner for deterministic tests, `timeout=4.0`, `shell=False`).
  - Partition agents into `globalLiveAgents` (all live agents across all Herdr workspaces), `workspaceLiveWorkers` (live agents inside the target workspace excluding `leadPaneId`, `hudPaneId`, `watchdogPaneId`, `otlpPaneId`), and `reapableMergedPanes[]` (live non-lead `idle`/`done` panes whose matching unit in `state.json` has status in `{"merged", "done", "failed", "skipped"}`).
  - When `herdr` is unavailable or returns invalid JSON, fail closed with code `"AGENT_PROBE_FAILED"` unless caller passes `--offline` (test/diagnostic opt-in only).
- **CLI Subcommand `orch-guard.py check-capacity`:**
  - Flags: `--state`, `--plan`, `--workspace`, `--lead-pane`, `--max-workers`, `--max-global`, `--min-mem-mb`, `--weight` (default `1`, `1..4`), `--allow-unknown-mem`, `--offline`.
  - Limit precedence: CLI flag -> `state.json` -> `plan.json` -> `model-routing.json` `capacityDefaults`.
  - Rejects with exit code `2` and structured JSON (`{"ok": false, "code": ..., "reason": ..., "metrics": {...}, "reapableMergedPanes": [...]}`) when:
    - `workspaceLiveWorkers + weight > maxLiveWorkers` -> `"WORKER_LIMIT_EXCEEDED"`
    - `globalLiveAgents + weight > maxGlobalAgents` -> `"GLOBAL_AGENT_LIMIT_EXCEEDED"`
    - `availableMb is not None and availableMb < minAvailableMemMb` -> `"LOW_MEMORY"`
    - `availableMb is None and not allow_unknown_mem` -> `"MEMORY_PROBE_UNAVAILABLE"` (fail-closed default for `check-capacity`; `init-worktree` prints a warning when probe source is `"unavailable"` unless `--strict-mem` is set).
  - Returns exit code `0` with `{"ok": true, "code": "OK", "metrics": {...}, "reapableMergedPanes": [...]}` when admission passes.
- **Admission Gate inside `init-worktree`:**
  - Invoked from `orch-guard.py` `_cmd_init_worktree` (leaving `safety_hooks.py` at `348` LOC untouched).
  - Runs `check_capacity` whenever provisioning a **new** workspace/slot (skipped when `--retarget` / reusing an already-existing live slot ID in `state.json["slots"]`).
  - Explicit `--skip-capacity-check` bypasses the gate only after appending a timestamped `CAPACITY_OVERRIDE` line to `.orchestrator/decisions.md` and emitting a `"capacity.override"` event in `events.jsonl`.

#### 1.2 Fixed Reusable Slot Pool & Terminal Cleanup Hint (`capacity_guard.py` + `orch-guard.py`)
- **`state.json["slots"]` Contract (Optional, Managed Under `flock` via `locked_state_update`):**
  ```json
  "slots": {
    "slot-dev-1": {
      "slotId": "slot-dev-1",
      "paneId": "wA:p2",
      "tabId": "wA:t2",
      "worktree": "../repo-wt/slot-dev-1",
      "role": "dev-back",
      "kind": "agy",
      "unitId": "u01",
      "status": "busy",
      "lastUnits": ["u01"],
      "lastModes": {"u01": "write"},
      "lastReleasedAt": null
    }
  }
  ```
- **CLI Subcommand `orch-guard.py claim-slot`:**
  - Flags: `--state`, `--plan`, `--unit` (required), `--role` (required), `--kind` (required), `--mode` (`write|readonly`, default `write`), `--max-slots` (optional override for `maxLiveWorkers`), `--skip-capacity-check`, `--workspace`, `--lead-pane`.
  - First searches existing `"free"` slots with matching `kind` and live `idle`/`done` pane (verified via `probe_live_agents` when available), enforcing **role independence**: if `unit` is a `rev`/`sec`/`qa` gate whose target `write` unit appears in `slot["lastModes"]` as `"write"`, that slot is ineligible.
  - If a compatible free slot exists, atomically claims it (`status: "busy"`, `unitId: unit`, `role: role`), emits `"slot.claimed"`, and returns `{"ok": true, "reused": true, "slot": {...}}`.
  - If no compatible free slot exists and `count(busy + free_live) < maxSlots` and `check_capacity` passes, allocates next ID (`slot-dev-N` / `slot-gate-N`), emits `"slot.claimed"`, and returns `{"ok": true, "reused": false, "slot": {...}}`.
  - Otherwise returns exit code `2` with `{"ok": false, "code": "SLOTS_EXHAUSTED" | "WORKER_LIMIT_EXCEEDED" | "GLOBAL_AGENT_LIMIT_EXCEEDED" | "LOW_MEMORY", "queued": true, "reapableMergedPanes": [...]}`.
- **CLI Subcommand `orch-guard.py release-slot`:**
  - Flags: `--state`, `--unit` (or `--slot`), `--action` (`park|close`, default `park`).
  - Under `flock`, sets slot `status: "free"`, `unitId: null`, `lastReleasedAt: <ISO-UTC>` (for `park`) or removes the slot entry (for `close`), emits `"slot.released"`, and returns `{"ok": true, "action": action, "paneId": ..., "tabId": ..., "worktree": ...}`.
- **Terminal Cleanup Hint in `record-event`:**
  - When `record-event` sets `unitPatch.status` in `{"merged", "done", "failed", "skipped"}` and the materialized unit has `paneId` or `tabId`, include `"cleanupHint": {"action": "close_or_retarget", "unitId": uid, "paneId": ..., "tabId": ..., "worktree": ...}` in stdout JSON (additive field only; all existing keys unchanged).

#### 1.3 `herdr-hud` Watchdog Memory/Zombie Monitor & Safe Auto-Reaper (`skills/herdr-hud/src/herdr_hud/resource_guard.py`, `<= 280` LOC)
- **Config Section `"resources"` (`skills/herdr-hud/config/defaults.json`, validated fail-closed in `config.py`):**
  - `max_live_workers`: `3` (int, `1..32`)
  - `max_global_agents`: `6` (int, `1..64`)
  - `min_available_mem_mb`: `1200` (int, `128..65536`)
  - `auto_reap_merged`: `true` (bool)
  - `reap_merged_after_sec`: `60` (int, `10..3600`)
  - `ps_probe_timeout_sec`: `1.0` (float, `0.2..5.0`)
- **Pure-Stdlib Memory & Secret-Safe Process-Tree RSS Probe:**
  - Reads `/proc/meminfo` (Linux/WSL) or `vm_stat` + `sysctl -n hw.memsize` (macOS) for `available_mb`, `total_mb`, `swap_free_mb`, `swap_total_mb`.
  - Optional process summary runs strictly `["ps", "-eo", "pid,ppid,rss,comm"]` (`timeout=ps_probe_timeout_sec`, `shell=False`) — **never** `args`/`cmd`, ensuring zero leakage of MCP API keys or tokens into snapshots, state, or alerts. Aggregates per-comm counts/RSS for diagnostics (`top_comms[]`, max 5 entries).
- **6-Predicate Safe Zombie Reaper (`find_reapable_panes()` & `reap_merged_panes()`):**
  A pane is eligible for automated `herdr.close_pane(pane_id)` **if and only if ALL 6 predicates hold**:
  1. `pane_id` is NOT in `{lead_pane_id, hud_pane_id, orch_state["watchdogPaneId"], orch_state["otlpPaneId"]}`.
  2. Live Herdr snapshot reports `agent_status` in `{"idle", "done"}` (never `"working"` or `"blocked"`).
  3. `pane_id` maps to a unit in `orch_state["units"]` whose `status` is in `{"merged", "done", "skipped", "failed"}` (never unmapped user panes or `running`/`briefed`/`review`/`pending` units).
  4. `pane_id` is NOT bound to a slot with `status == "busy"` in `orch_state["slots"]` (and is NOT a `free` warm slot unless `available_mb < min_available_mem_mb` triggers emergency eviction of idle free slots).
  5. Pane has been observed continuously eligible for `>= reap_merged_after_sec` (tracked in memory per `pane_id`, reset immediately if status changes back to active or pane disappears).
  6. `auto_reap_merged` is `True` (not disabled via `--no-reap`).
  - Calls `herdr.close_pane(pane_id)` (never `kill -9`, never removes worktrees on disk, catches `HerdrCommandError` cleanly per pane), records up to `20` recent reaped entries in `hud_state["watchdog"]["reaped_panes"]`, and logs a concise summary count (`reaped_count`).
- **Low-Memory & WIP-Overflow Alerts (`MarathonWatchdog.step()`):**
  - Runs safe reaping first before evaluating alerts so settled zombies clear pressure automatically.
  - If `available_mb is not None and available_mb < min_available_mem_mb`: persist `watchdog.status = "low_memory"` (`available_mb`, `live_workers`, `global_agents`, `reapable_count`) and wake idle Lead once per `wake_cooldown_sec`.
  - Else if `live_workers > max_live_workers` or `global_agents > max_global_agents`: persist `watchdog.status = "worker_limit_exceeded"` (`live_workers`, `max_live_workers`, `global_agents`, `max_global_agents`, `reapable_count`) and wake idle Lead once per `wake_cooldown_sec`.
  - **CLI Flags (`cli.py` `watch`):** add `--no-reap` (`action="store_true"`) and `--reap-merged-after-sec` (`type=int`, validated `10..3600`).
  - **HUD Badge (`resource_guard.render_resource_badge()`):** invoked from `sdd.py` header without enlarging `finops_view.py`:
    - `low_memory`: `⚠ MEM <avail>M` (bold red)
    - `worker_limit_exceeded`: `⚠ WIP <live>/<max>` (bold yellow/red)
    - when `reaped_count > 0` (and healthy): `♻ <N> reaped` (gray)

#### 1.4 `plan.json` Capacity Schema (`CTX-016`) & `doctor.py` Resource Diagnostics
- **`skills/repo-context/schemas/change-plan.schema.json` + `skills/repo-context/scripts/lib/rules-plan.mjs` (`<= 249` LOC) + `validator-rules.json`:**
  - Add `"validWorkerMcpProfiles": ["full", "minimal"]` to `validator-rules.json`.
  - Optional root fields in `plan.json`:
    - `maxLiveWorkers`: integer `1..32`
    - `maxGlobalAgents`: integer `1..64`
    - `minAvailableMemMb`: integer `128..65536`
    - `reapMergedAfterSec`: integer `10..3600`
    - `workerMcpProfile`: `"full" | "minimal"`
  - Optional unit fields in `plan.json`:
    - `workerMcpProfile`: `"full" | "minimal"`
    - `slotWeight`: integer `1..4`
  - Reject booleans, floats, strings, zero/negative values, and out-of-range integers in `CTX-016`.
- **`plugin/resource_audit.py` (`<= 120` LOC) wired into `plugin/doctor.py`:**
  - Add optional `"resources"` object to `doctor.py --json` output: `memAvailableMb`, `memTotalMb`, `swapUsedMb`, `swapTotalMb`, `source`, `recommendedMaxWorkers` (`max(1, min(4, availableMb // 1200))` when available, else `None`), preserving `ok: true` contract even if memory probe is unavailable.

#### 1.5 Stage 0 Technical Spike `T6` (Lean Worker MCP Profile)
- Verify non-persistent per-session MCP suppression for installed harnesses (`agy --settings`, `claude --strict-mcp-config --mcp-config`, etc.) so non-browser workers skip unnecessary global MCP servers (`firebase`, `genkit`, `chrome-devtools`, `mcp-remote`, etc.).
- **If it fails:** `capacity_guard.py` does NOT emit unverified flags; it records an advisory warning when `workerMcpProfile == "minimal"` and relies on hard Layers 1–3 (`maxLiveWorkers`, `maxGlobalAgents`, `minAvailableMemMb`, slot pool, auto-reaper) to prevent OOM.

### MODIFIED
- **`skills/herdr-orchestrate/scripts/orch-guard.py`:** Register `check-capacity`, `claim-slot`, and `release-slot` subcommands; invoke `check_capacity` inside `_cmd_init_worktree` (supporting `--skip-capacity-check` audit override and `--retarget`); emit `cleanupHint` from `_cmd_record_event` on terminal unit statuses. Preserve all existing subcommands and JSON fields.
- **`skills/herdr-hud/src/herdr_hud/watchdog.py`:** Integrate `resource_guard` check + safe merged-worker auto-reaper into `MarathonWatchdog.step()` right after `budget_exceeded` / `billing_blocked` / `quota_cooldown` evaluation and before stall/orphan checks. Add optional `auto_reap_override` / `reap_after_override` constructor parameters for CLI flags.
- **`skills/herdr-hud/src/herdr_hud/sdd.py`:** Append `resource_guard.render_resource_badge(hud_state)` alongside existing header status badges (zero impact when absent).
- **`skills/herdr-orchestrate/SKILL.md` (`< 24,000` B), `references/safety-hooks-and-worktrees.md`, `references/model-routing-and-subagents.md`, `references/phase-playbooks.md` & `skills/herdr-hud/SKILL.md` / `README.md`:** Document admission control (`check-capacity`), fixed reusable slot pool (`claim-slot`/`release-slot`), terminal `cleanupHint`, `herdr-hud watch` auto-reaper (`--no-reap`, `--reap-merged-after-sec`), and Spike `T6` lean MCP profile guidance.

### REMOVED
- None (fully backward-compatible with all existing `plan.json` v1.0 files, `.orchestrator/state.json` records, and CLI callers).

## 2. Module-by-Module Plan
- **Orchestrator (`u01`):** new `skills/herdr-orchestrate/scripts/capacity_guard.py`, minimal wiring in `orch-guard.py`, `model-routing.json` `capacityDefaults`, docs (`SKILL.md` + `references/`), adversarial `tests/test_capacity_guard.py`.
- **HUD & Watchdog (`u02`):** new `skills/herdr-hud/src/herdr_hud/resource_guard.py`, config section `"resources"` in `defaults.json` & `config.py`, minimal wiring in `watchdog.py`, `cli.py`, `sdd.py`, docs (`SKILL.md` + `README.md`), adversarial `tests/test_resource_guard.py` + `test_cli_help.py` / `test_watchdog_and_sdd.py`.
- **Schema & Doctor (`u03`):** `skills/repo-context/schemas/change-plan.schema.json`, `validator-rules.json`, `scripts/lib/rules-plan.mjs`, `validate-context.test.mjs`, new `plugin/resource_audit.py`, minimal wiring in `plugin/doctor.py`, `tests/test_plugin_and_doctor.py`.

## 3. Security & Guardrail Impact
Verify against [guardrails-and-nfr.md](../../../architecture/guardrails-and-nfr.md):
- **Secrets / PII Hygiene:** `resource_guard.py` runs strictly `ps -eo pid,ppid,rss,comm` (never `args`/`cmd`) so MCP command-line API keys/tokens can never leak into `state.json`, `snapshot.json`, alerts, or logs.
- **Blast Radius Containment:** Watchdog reaper enforces all 6 predicates fail-closed — it never touches Lead, HUD, watchdog, OTLP, unmapped user panes, `working`/`blocked` agents, or `busy` slots, never issues `kill -9`, and never removes worktrees.
- **Auditability:** `--skip-capacity-check` logs `CAPACITY_OVERRIDE` to `decisions.md` and `capacity.override` to `events.jsonl` under `flock`.
- **Zero External Deps & Subprocess Safety:** All probes use Python stdlib + `shell=False` argv lists with short timeouts (`<= 4.0s`).
