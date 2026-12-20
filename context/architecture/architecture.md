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
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/herdr-orchestrate/scripts/pre_tool_guard.py
  - skills/herdr-orchestrate/scripts/shell_guard.py
  - skills/herdr-orchestrate/scripts/safety_hooks.py
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/herdr-orchestrate/scripts/model_router.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/repo-context/scripts/lib/glob-overlap.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.mjs
  - skills/interactive-architecture-guide/scripts/lib/path-extractor.mjs
updated_at: "2026-12-20"
verified_commit: "4592c4b"
---

# System Architecture & Component Topology

[<- Context Index](../index.md)

## 1. Current Verified Topology (v1.0.0 — Slice 2 Native Plugin, Socket & Safety 2.0)

```text
+-----------------------------------------------------------------------------+
| Native Herdr Plugin (herdr-plugin.toml + plugin/, Python 3.10+)             |
|   herdr_sdd_plugin.py (5 actions, 2 panes, 2 link_handlers)                 |
|   doctor.py + harness_audit.py + toml_subset.py + herdr-sdd-doctor          |
+--------------------------------------+--------------------------------------+
                                       | invokes HUD, orch-guard & diagnostics
                                       v
+-----------------------------------------------------------------------------+
| Layer 1: Intent & Spec Compiler (skills/repo-context/, Node 20+ ESM)        |
|   validate-context.mjs -> scanner + frontmatter + glob-overlap (NFA)        |
|   CTX-001..CTX-016 -> AGENTS.md, context/**, changes/<slug>/{README,spec..} |
+--------------------------------------+--------------------------------------+
                                       | plan.json (DAG + ownedPaths + gates)
                                       v
+-----------------------------------------------------------------------------+
| Layer 2: SDLC Orchestrator (skills/herdr-orchestrate/, Python 3.10+)        |
|   orch-guard.py + branch_guard.py + event_log.py (flock .state.lock)        |
|   pre_tool_guard.py + shell_guard.py + safety_hooks.py (PreToolUse+sandbox) |
|   harness_probe.py + model_router.py (@tier:*) + references/ (<24KB SKILL)  |
|   Lead in $HERDR_PANE_ID (80% bottom) orchestrates worker tabs + worktrees  |
+--------------------------------------+--------------------------------------+
                                       | .orchestrator/events.jsonl + state.json
                                       v
+-----------------------------------------------------------------------------+
| Layer 3: Live HUD & Watchdog (skills/herdr-hud/, Python 3.10+)              |
|   cli.py (--transport) -> socket_client.py (AF_UNIX NDJSON) + event_stream  |
|   lifecycle.py -> sidebar.py | runner.py -> pulse.py + canvas.py + sdd.py   |
|   watchdog.py + watchdog_filters.py (3-state diff filter, fail-closed wake) |
+--------------------------------------+--------------------------------------+
                                       | post-delivery codebase verification
                                       v
+-----------------------------------------------------------------------------+
| Layer 4: Visual Walkthrough (skills/interactive-architecture-guide/, Node)  |
|   validate-guide.mjs -> parser.mjs (linear #guide-data, isInsideDir)        |
|   + path-extractor.mjs + rules.mjs (GDE-001..GDE-006, zero node:vm)         |
+-----------------------------------------------------------------------------+
```

## 2. Herdr `0.9.5+` Protocol 22 Surface (Implemented vs Target)

| Herdr Capability | Implemented (`v1.0.0`, Slices 1–2) | Target Evolution (Slices 3–4) |
|---|---|---|
| **Socket API (`herdr.sock`, Protocol 22)** | `SocketHerdrClient` (per-RPC `AF_UNIX` NDJSON, `st_uid` + 8 MiB cap) + `AdaptiveHerdrClient` backoff/fallback + `HerdrEventStream` (`events.subscribe`) behind `HerdrPort` | Per-pane OTLP telemetry correlation & event-driven cross-provider `429` failover |
| **Plugin System (`herdr plugin`)** | Native `herdr-plugin.toml` (Zero-Churn Option A: 5 actions, 2 panes, 2 link handlers, 0 warnings) + `plugin/herdr_sdd_plugin.py` | MCP App inline HUD & architecture guide views (Slice 4) |
| **Worktree Management (`herdr worktree`)** | `orch-guard.py init-worktree` invoking `herdr worktree create --branch --base --path --no-focus --trust-repository` (with `git worktree add` fallback) + `safety_hooks.py` | Pluggable `VcsAdapter` adding Jujutsu (`jj workspace` + `jj op log` rollback) in Slice 3 |
| **Agent Integrations (`herdr integration`)** | `plugin/doctor.py` + `harness_audit.py` audit all 24 harnesses, 18 integrations, 9 skill roots, and 4 safety tiers; `install.sh` upgrades outdated integrations via `--fix-integrations` | Continuous drift reporting in Slice 3 FinOps/doctor dashboards |
| **Layout & Agent View (`layout.apply`, `agent.view.set`)** | Declarative plugin `[[panes]]` (`popup`/`split`) + `herdr plugin pane open` / `herdr agent focus` + `pane split`/`swap` | Optional `agent.view.set` filtering for active SDD units |
| **Remote Machines (`herdr --machine`)** | Local-only execution | Optional remote worker placement in Slice 4 for heavy Linux builds from macOS/laptop Lead |

## 3. Runtime Event & Telemetry Flows

1. **Event-Driven HUD & Watchdog (Implemented — Slice 2):**
   `SocketHerdrClient` executes unary Protocol 22 RPCs over `herdr.sock` with zero CLI forks while `HerdrEventStream` subscribes to `events.subscribe` (`pane.updated`, `pane.agent_detected`, `pane.exited`, `tab.*`, `workspace.updated`) to wake `HudRunner` and `MarathonWatchdog` immediately; `watchdog_filters.py` applies a 3-state diff filter before quota matching, and `AdaptiveHerdrClient` falls back to `SubprocessHerdrClient` with exponential backoff (`1..30s`) on transport failure.
2. **Pre-Execution Safety 2.0 Enforcement (Implemented — Slice 2):**
   `orch-guard.py init-worktree` writes `0o700` unit policies outside the worktree, installs dialect-specific `PreToolUse` hooks (`agy`, `claude`, `copilot`) routed to `pre_tool_guard.py` + `shell_guard.py`, probes `bwrap`/`sandbox-exec` functionally, and records `worktree.init`; Refinery `branch_guard.py` enforces the second deterministic gate (`PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, `SYMLINK_ESCAPE`).
3. **Concurrency-Safe Orchestration State (Implemented — Slice 2):**
   `event_log.py` guards `.orchestrator/events.jsonl` and atomic `state.json` materialization (`tempfile` + `os.replace`) with advisory `fcntl.flock` on `.orchestrator/.state.lock` across `hydrate`, `resolve-models`, `handoff`, `record-event`, and `rebuild-state`.
4. **Zero-Dep OTLP FinOps Loop (Target — Slice 3):**
   `herdr-hud` binds an ephemeral `127.0.0.1` HTTP JSON receiver -> injects `OTEL_EXPORTER_OTLP_ENDPOINT` into worker panes -> aggregates per-unit input/output/cache tokens and estimated USD cost -> renders live FinOps badges in HUD and triggers budget circuit breakers when unit/slice caps are exceeded.

## 4. Component Boundaries & Dependency Direction

- `skills/repo-context` has **zero** runtime dependency on Herdr or Python.
- `skills/interactive-architecture-guide` has **zero** runtime dependency on Herdr or Python.
- `skills/herdr-hud` depends on `HerdrPort` (abstract protocol) and optionally reads `.orchestrator/state.json` + `plan.json` (read-only when `--sdd` is enabled; `watchdog` writes only HUD state / appends watchdog events).
- `skills/herdr-orchestrate` consumes validated `plan.json`, invokes `herdr-hud` CLI, and enforces git/VCS + routing invariants via `orch-guard.py`.
- Rich graphical views (interactive DAG / architecture walkthrough) are delivered exclusively via zero-server HTML/SVG (`interactive-architecture-guide`) and standard MCP Apps (`io.modelcontextprotocol/ui`) in Slice 4 rather than client-specific desktop mods.
