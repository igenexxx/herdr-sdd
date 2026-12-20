---
id: architecture/architecture
title: "System Architecture & Component Topology"
kind: canonical
status: active
owns:
  - runtime-architecture
  - component-map
  - herdr-integration
code_refs:
  - herdr-plugin.toml
  - plugin/herdr_sdd_plugin.py
  - plugin/doctor.py
  - plugin/harness_audit.py
  - plugin/toml_subset.py
  - skills/herdr-hud/src/herdr_hud/lifecycle.py
  - skills/herdr-hud/src/herdr_hud/runner.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/src/herdr_hud/watchdog_filters.py
  - skills/herdr-hud/src/herdr_hud/herdr_client.py
  - skills/herdr-hud/src/herdr_hud/socket_client.py
  - skills/herdr-hud/src/herdr_hud/event_stream.py
  - skills/herdr-hud/src/herdr_hud/otlp_collector.py
  - skills/herdr-hud/src/herdr_hud/otlp_accumulator.py
  - skills/herdr-hud/src/herdr_hud/finops_view.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/herdr-orchestrate/scripts/failover_router.py
  - skills/herdr-orchestrate/scripts/vcs_adapter.py
  - skills/herdr-orchestrate/scripts/pre_tool_guard.py
  - skills/herdr-orchestrate/scripts/shell_guard.py
  - skills/herdr-orchestrate/scripts/safety_hooks.py
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/herdr-orchestrate/scripts/model_router.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/repo-context/scripts/lib/glob-overlap.mjs
  - skills/repo-context/scripts/lib/rules-changes.mjs
  - skills/repo-context/scripts/lib/rules-drift.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.mjs
  - skills/interactive-architecture-guide/scripts/lib/path-extractor.mjs
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# System Architecture & Component Topology

[<- Context Index](../index.md)

## 1. Current Verified Topology (v1.0.0 — Slice 3 OTel FinOps, Failover & VCS/SDD Expansion)

```text
+-----------------------------------------------------------------------------+
| Native Herdr Plugin (herdr-plugin.toml + plugin/, Python 3.10+)             |
|   herdr_sdd_plugin.py (5 actions, 2 panes, 2 link_handlers, _safe_id)       |
|   doctor.py + harness_audit.py (24 harnesses, jj & OTLP prereqs)            |
+--------------------------------------+--------------------------------------+
                                       | invokes HUD, orch-guard & diagnostics
                                       v
+-----------------------------------------------------------------------------+
| Layer 1: Intent & Spec Compiler (skills/repo-context/, Node 20+ ESM)        |
|   validate-context.mjs -> scanner + frontmatter + glob-overlap + rules-drift|
|   CTX-001..CTX-017 -> AGENTS.md, context/**, OpenSpec/SpecKit/Kiro/Beads    |
+--------------------------------------+--------------------------------------+
                                       | plan.json (DAG + budgetUsd + vcsMode)
                                       v
+-----------------------------------------------------------------------------+
| Layer 2: SDLC Orchestrator (skills/herdr-orchestrate/, Python 3.10+)        |
|   orch-guard.py + branch_guard.py + event_log.py (flock .state.lock)        |
|   failover_router.py (429 fallbackKinds) + vcs_adapter.py (git & jj)        |
|   pre_tool_guard.py + shell_guard.py + safety_hooks.py (.git/.jj Safety 2.0)|
|   harness_probe.py + model_router.py (@tier:*) + references/ (<24KB SKILL)  |
|   Lead in $HERDR_PANE_ID (80% bottom) orchestrates worker tabs + worktrees  |
+--------------------------------------+--------------------------------------+
                                       | .orchestrator/events.jsonl + state.json
                                       v
+-----------------------------------------------------------------------------+
| Layer 3: Live HUD, FinOps & Watchdog (skills/herdr-hud/, Python 3.10+)      |
|   cli.py (--transport, otlp) -> socket_client.py (AF_UNIX) + event_stream   |
|   otlp_collector.py + otlp_accumulator.py -> finops.json + otel-traces.jsonl|
|   lifecycle.py -> sidebar.py | runner.py -> pulse + canvas + sdd + finops   |
|   watchdog.py + watchdog_filters.py (3-state diff, budget & 429 failover)   |
+--------------------------------------+--------------------------------------+
                                       | post-delivery codebase verification
                                       v
+-----------------------------------------------------------------------------+
| Layer 4: Visual Walkthrough (skills/interactive-architecture-guide/, Node)  |
|   validate-guide.mjs -> parser.mjs (O(N) cursor #guide-data, isExternalUri) |
|   + path-extractor.mjs + rules.mjs (GDE-001..GDE-006, zero node:vm)         |
+-----------------------------------------------------------------------------+
```

## 2. Herdr `0.9.5+` Protocol 22 Surface (Implemented vs Target)

| Herdr Capability | Implemented (`v1.0.0`, Slices 1–3) | Target Evolution (Slice 4) |
|---|---|---|
| **Socket API (`herdr.sock`, Protocol 22)** | `SocketHerdrClient` (per-RPC `AF_UNIX` NDJSON, `st_uid` + 8 MiB cap) + `AdaptiveHerdrClient` backoff/fallback + `HerdrEventStream` (`events.subscribe`) + local `127.0.0.1` OTLP FinOps collector & `429` failover wakeups | Thin local MCP server (`herdr-sdd-mcp`) exposing live HUD/orchestrator events |
| **Plugin System (`herdr plugin`)** | Native `herdr-plugin.toml` (Zero-Churn Option A: 5 actions, 2 panes, 2 link handlers, 0 warnings) + `plugin/herdr_sdd_plugin.py` (`_safe_id` input validation) | MCP App inline HUD & architecture guide views |
| **Worktree & VCS Management (`herdr worktree`)** | Pluggable `VcsAdapter` (`GitVcsAdapter` via `herdr worktree create --trust-repository` / `git worktree` + `JjVcsAdapter` via `jj workspace` & guarded `vcs-rollback`) + `.git`/`.jj` `safety_hooks.py` | Remote worktree orchestration over `herdr --machine` |
| **Agent Integrations (`herdr integration`)** | `plugin/doctor.py` + `harness_audit.py` audit 24 harnesses, 18 integrations, 9 skill roots, 4 safety tiers, plus optional `jj` & `127.0.0.1` OTLP readiness; `install.sh --fix-integrations` | Continuous MCP doctor/FinOps diagnostics |
| **Layout & Agent View (`layout.apply`, `agent.view.set`)** | Declarative plugin `[[panes]]` (`popup`/`split`) + `herdr plugin pane open` / `herdr agent focus` + `pane split`/`swap` | Optional `agent.view.set` filtering for active SDD units |
| **Remote Machines (`herdr --machine`)** | Local-only execution | Optional remote worker placement for heavy Linux builds from macOS/laptop Lead |

## 3. Runtime Event & Telemetry Flows

1. **Event-Driven HUD & Watchdog (Implemented — Slice 2):**
   `SocketHerdrClient` executes unary Protocol 22 RPCs over `herdr.sock` with zero CLI forks while `HerdrEventStream` subscribes to `events.subscribe` (`pane.updated`, `pane.agent_detected`, `pane.exited`, `tab.*`, `workspace.updated`) to wake `HudRunner` and `MarathonWatchdog` immediately; `watchdog_filters.py` applies a 3-state diff filter before quota matching, and `AdaptiveHerdrClient` falls back to `SubprocessHerdrClient` with exponential backoff (`1..30s`) on transport failure.
2. **Pre-Execution Safety 2.0 Enforcement (Implemented — Slices 2–3):**
   `orch-guard.py init-worktree` writes `0o700` unit policies outside the worktree (resolving `.jj/repo` pointers on Jujutsu workspaces), installs dialect-specific `PreToolUse` hooks (`agy`, `claude`, `copilot`) routed to `pre_tool_guard.py` + `shell_guard.py` (guarding both `.git` and `.jj` control planes and commands), excludes generated hooks in `.git/info/exclude` and `.jj/repo/config.toml`, probes `bwrap`/`sandbox-exec` functionally, and records `worktree.init`; Refinery `branch_guard.py` + `VcsAdapter` enforce the second deterministic gate (`PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, `SYMLINK_ESCAPE`).
3. **Concurrency-Safe Orchestration State & `429` Failover (Implemented — Slices 2–3):**
   `event_log.py` guards `.orchestrator/events.jsonl` and atomic `state.json` materialization (`tempfile` + `os.replace`) with advisory `fcntl.flock` on `.orchestrator/.state.lock` across `hydrate`, `resolve-models`, `handoff`, `record-event`, and `rebuild-state`. On worker `429` hits, `watchdog.py` persists `quota_failover` (retrying wakeup if Lead is busy), and `failover_router.py` persists cumulative `blockedKinds[]`, switches queued units across `fallbackKinds[]`, and emits `unit.failover`.
4. **Zero-Dep OTLP FinOps Loop (Implemented — Slice 3):**
   `herdr-hud otlp` (`otlp_collector.py` + `otlp_accumulator.py`) binds `127.0.0.1:0` -> workers receive `build_otlp_env(endpoint, unit_id)` -> collector aggregates `/v1/metrics` & `/v1/traces` into single-writer `<session_dir>/finops.json` and PII-redacted `0o600` `<session_dir>/otel-traces.jsonl` -> `finops_view.py` renders `⚠ BUDGET` / `↻ FAILOVER` badges while `watchdog.py` pauses new waves on `budgetUsd` breach (resumable via `budget_override_usd`).

## 4. Component Boundaries & Dependency Direction

- `skills/repo-context` has **zero** runtime dependency on Herdr or Python.
- `skills/interactive-architecture-guide` has **zero** runtime dependency on Herdr or Python.
- `skills/herdr-hud` depends on `HerdrPort` (abstract protocol) and optionally reads `.orchestrator/state.json` + `plan.json` (read-only when `--sdd` is enabled; `watchdog` writes only HUD state / appends watchdog events).
- `skills/herdr-orchestrate` consumes validated `plan.json`, invokes `herdr-hud` CLI, and enforces git/VCS + routing invariants via `orch-guard.py`.
- Rich graphical views (interactive DAG / architecture walkthrough) are delivered exclusively via zero-server HTML/SVG (`interactive-architecture-guide`) and standard MCP Apps (`io.modelcontextprotocol/ui`) in Slice 4 rather than client-specific desktop mods.
