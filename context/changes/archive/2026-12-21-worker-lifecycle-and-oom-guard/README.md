---
id: "changes/2026-12-21-worker-lifecycle-and-oom-guard/README"
title: "Change: Worker Lifecycle Control, Slot Pool & OOM Guard"
kind: change
status: completed
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - discussion/open-questions
invariants_preserved:
  - "Zero external pip/npm runtime dependencies (Python 3.10+ stdlib, Node 20+ ESM)"
  - "Every non-test source file <= 350 LOC (skills/repo-context/scripts/** <= 249 LOC)"
  - "Every skills/*/SKILL.md strictly < 24,000 bytes"
  - "Never close Lead, HUD, watchdog, or OTLP panes; never kill -9 or rm -rf active worktrees; never touch unowned panes/tabs"
  - "Backward compatibility for existing plan.json v1.0 files omitting capacity/slot fields"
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
verified_commit: "fff6eb3"
---

# Change: Worker Lifecycle Control, Slot Pool & OOM Guard

[<- Context Index](../../../index.md) · [Spec](spec.md) · [Gates](gates.md) · [Report](report.md) · [Executable Plan](plan.json)

## 1. Goal & Scope

Eliminate zombie harness accumulation and OOM crashes during multi-wave `herdr-orchestrate` runs by turning WIP limits, memory admission checks, reusable worker slots, and merged-worker reaping from prose guidelines into deterministic code gates.

**Observed production motivation (2026-12-21 incident on a 7.8 GiB WSL host):**
- One multi-wave workspace accumulated `11` live `agy` instances (`9` already-`merged` units left idle across 4 completed wave tabs).
- Each `agy` instance spawned `12–21` child MCP server processes (`gopls`, Node `MainThread`, `npm exec` wrappers), so each idle worker consumed `~240–330 MB` RSS plus swap; the `9` merged zombies held `~2.19 GiB` RSS (total system swap `5.0 / 8.0 GiB`, `14` `agy` trees = `4.48 GiB` RSS).
- Because WIP cap `3` existed only in `SKILL.md` prose and `herdr-hud watch` monitored only `429`/billing/stall/USD budget, nothing blocked new worker spawns or reaped settled waves.

**Four cohesive layers delivered in this change:**
1. **Admission Control (`orch-guard.py check-capacity` + `init-worktree` gate, Unit `u01`):** Fail-closed enforcement of `maxLiveWorkers`, `maxGlobalAgents`, and `minAvailableMemMb` (via pure-stdlib `/proc/meminfo` / `vm_stat` + `herdr agent list`) before creating new worker worktrees/slots.
2. **Fixed Reusable Slot Pool & Cleanup Hints (`orch-guard.py claim-slot` / `release-slot`, Unit `u01`):** Bounded `slots{}` registry under existing `flock` enforcing role independence (writers never claim their own review/QA/security gate slots) and emitting `cleanupHint` on terminal `record-event` transitions.
3. **Watchdog Memory/Zombie Monitor & Safe Auto-Reaper (`herdr-hud watch`, Unit `u02`):** Pure-stdlib `MemAvailable`/swap + secret-safe process-tree RSS probe (`ps -eo pid,ppid,rss,comm`, **never** reading raw `args`) plus 6-predicate safe auto-reaping of idle `merged`/`done`/`failed`/`skipped` worker panes via `herdr.close_pane()` and low-memory Lead alerting.
4. **Schema, Doctor Diagnostics & Lean MCP Profile Spike (`u03` + Spike `T6`):** Optional `plan.json` capacity/profile fields validated by `CTX-016`, read-only `resources` diagnostics in `plugin/doctor.py`, and Stage 0 Spike `T6` documenting safe per-harness lean MCP worker profiles (`--settings` / `--strict-mcp-config`) with advisory fallback if a harness lacks non-persistent MCP suppression.

## 2. Decisions (Do Not Reopen Mid-Build)

| # | Decision | Rationale |
|---|---|---|
| D1 | Place new logic in dedicated submodules (`capacity_guard.py`, `resource_guard.py`, `plugin/resource_audit.py`) | Keeps `event_log.py` (`348`), `safety_hooks.py` (`348`), `runner.py` (`346`), `doctor.py` (`343`), `watchdog.py` (`332`), and `orch-guard.py` (`335`) strictly `<= 350` LOC. |
| D2 | Default conservative limits for 8 GiB developer machines: `maxLiveWorkers: 3`, `maxGlobalAgents: 6`, `minAvailableMemMb: 1200`, `reapMergedAfterSec: 60` | Prevents OOM spikes when each harness spawns `12–26` MCP children; higher-RAM hosts override per `plan.json` or CLI flags. |
| D3 | Reaper calls `herdr.close_pane()` **only** (never `kill -9`, never `rm -rf` worktrees, never closes Lead/HUD/watchdog/OTLP/unmapped/working/blocked panes) | Lets the harness shut down its own MCP child tree gracefully without destroying uncommitted work or user panes. |
| D4 | Process RSS probes MUST run `ps -eo pid,ppid,rss,comm` (never `args`/`cmd`) | Prevents leaking API keys or Authorization headers passed on MCP child command lines into HUD snapshots, logs, or prompts. |
| D5 | Keep `workerMcpProfile` exact harness suppression flags gated behind Stage 0 Spike `T6` | Avoids hardcoding unverified CLI/JSON keys across 24 harnesses; fallback emits an advisory warning while Layers 1–3 enforce hard caps regardless. |
| D6 | `init-worktree` capacity check allows explicit `--skip-capacity-check` override only with audit logging to `decisions.md` and `events.jsonl` (`capacity.override`) | Mirrors Slice 2 `--no-sandbox` explicit auditable opt-out convention. |

## 3. Out of Scope & Do Not Touch
- Adaptive idle HUD refresh tick (`1 Hz` -> event-driven sleep when no workers are active) — track as a separate follow-up change.
- Adding per-call `repo` override argument to `herdr-sdd-mcp` `sdd_hud_dashboard` — separate MCP change.
- Automatic `git worktree remove` inside `herdr-hud watch` — worktree deletion remains an explicit Lead/Refinery action.
- Modifying `install.sh`, `herdr-plugin.toml`, `mcp_server/**`, or `skills/interactive-architecture-guide/**`.
- Touching live user workspaces or killing processes in unrelated workspaces.

## 4. Execution Waves (`plan.json`)

| Wave | Units | Parallelism | Focus |
|---|---|---|---|
| **Wave 1** | `u01`, `u02`, `u03` | 3 disjoint `write` tabs | `orch-guard` capacity + slot pool + docs (`u01`), `herdr-hud` watchdog reaper + memory guard (`u02`), `repo-context` `CTX-016` schema + `doctor` resource diagnostics (`u03`) |
| **Wave 2** | `u04`, `u05` | 2 `readonly` tabs | Full QA matrix + live `G5` gates (`u04`) & adversarial security/safety/LOC review (`u05`) |
| **Wave 3** | `u06` | 1 `write` tab | Fold deltas into canonical docs listed in `touches_canonical`, refresh `verified_commit`, archive with `report.md` |

## 5. Fold-In Checklist (Mandatory on Completion)
1. Run read-only `verify` (compare `git diff` and implementation against `spec.md` deltas and `gates.md` tasks/gates) before editing canonical docs.
2. Apply all `ADDED` / `MODIFIED` / `REMOVED` deltas to every document listed in `touches_canonical` so `updated_at >= 2026-12-21` and advance `verified_commit`.
3. Move raw gate logs to `.evidence/2026-12-21-worker-lifecycle-and-oom-guard/`; write concise `report.md`, set this document's `status` to `completed`, and move the folder to `context/changes/archive/2026-12-21-worker-lifecycle-and-oom-guard/`.
4. Run `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict`.
