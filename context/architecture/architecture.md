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
  - skills/herdr-hud/src/herdr_hud/lifecycle.py
  - skills/herdr-hud/src/herdr_hud/runner.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/src/herdr_hud/herdr_client.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/herdr-orchestrate/scripts/model_router.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/repo-context/scripts/lib/glob-overlap.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.mjs
  - skills/interactive-architecture-guide/scripts/lib/path-extractor.mjs
updated_at: "2026-12-20"
verified_commit: "22a8e71"
---

# System Architecture & Component Topology

[<- Context Index](../index.md)

## 1. Current Verified Topology (v1.0.0 — Slice 1 Hardened)

```text
+-----------------------------------------------------------------------------+
| Layer 1: Intent & Spec Compiler (skills/repo-context/, Node 20+ ESM)        |
|   validate-context.mjs -> scanner + frontmatter + glob-overlap (NFA)        |
|   CTX-001..CTX-016 -> AGENTS.md, context/**, changes/<slug>/{README,spec..} |
+--------------------------------------+--------------------------------------+
                                       | plan.json (DAG + ownedPaths + gates)
                                       v
+-----------------------------------------------------------------------------+
| Layer 2: SDLC Orchestrator (skills/herdr-orchestrate/, Python 3.10+)        |
|   orch-guard.py + branch_guard.py -> hydrate | resolve-models | probe |     |
|   verify-branch (anti-cheat) | handoff                                      |
|   harness_probe.py (live CLI --help/models) + model_router.py (@tier:*)     |
|   Lead in $HERDR_PANE_ID (80% bottom) orchestrates worker tabs + worktrees  |
+--------------------------------------+--------------------------------------+
                                       | .orchestrator/state.json + herdr CLI
                                       v
+-----------------------------------------------------------------------------+
| Layer 3: Live HUD & Watchdog (skills/herdr-hud/, Python 3.10+)              |
|   cli.py -> lifecycle.py (start/update/status/stop) -> sidebar.py (tokens)  |
|   runner.py (1 Hz alt-screen TUI) -> pulse.py (Row 1) + canvas.py (Layer 2) |
|   sdd.py (model/tier badges) + herdr_insights.py + watchdog.py (fail-closed)|
+--------------------------------------+--------------------------------------+
                                       | post-delivery codebase verification
                                       v
+-----------------------------------------------------------------------------+
| Layer 4: Visual Walkthrough (skills/interactive-architecture-guide/, Node)  |
|   validate-guide.mjs -> parser.mjs (#guide-data JSON) + path-extractor.mjs  |
|   + rules.mjs (GDE-001..GDE-006, zero node:vm)                              |
+-----------------------------------------------------------------------------+
```

## 2. Herdr `0.9.5+` Protocol 22 Surface (Current vs Target)

| Herdr Capability | Current Usage (`v1.0.0`) | Target Evolution (Slices 2–4) |
|---|---|---|
| **Socket API (`herdr.sock`, Protocol 22)** | Invoked indirectly via `SubprocessHerdrClient` spawning `herdr` CLI per call | Persistent Unix socket client behind `HerdrPort` using `EventsSubscribeParams` (`PaneAgentStatusChangedEvent`, `PaneOutputMatchedEvent`) with CLI fallback |
| **Plugin System (`herdr plugin`)** | Not yet used (installed via `install.sh` or harness plugins only) | First-class `herdr-plugin.toml` declaring `actions`, `events`, `panes` (`overlay`/`popup`/`split`), `startup`, and `link_handlers` |
| **Worktree Management (`herdr worktree`)** | Manual `git worktree add` + manual `trustedWorkspaces` settings injection | Native `herdr worktree create --branch --base --path --trust-repository` (plus optional `VcsAdapter` for Jujutsu `jj`) |
| **Agent Integrations (`herdr integration`)** | `install.sh` links skills across 9 harnesses via shared `HARNESS_SKILL_MAP` and runs idempotent `herdr integration install <kind>` | Full 24-kind discovery, version-drift detection via `herdr integration status`, and `herdr-sdd doctor` |
| **Layout & Agent View (`layout.apply`, `agent.view.set`)** | Imperative `pane split down` + `pane swap` | Declarative `layout.apply` / plugin `panes` + native `agent.view.set` filtering for active SDD units |
| **Remote Machines (`herdr --machine`)** | Local-only execution | Optional remote worker placement in Slice 4 for heavy Linux builds from macOS/laptop Lead |

## 3. Target Event & Telemetry Flows (Slices 2–3)

1. **Event-Driven HUD & Watchdog:**
   `herdr.sock` pushes `PaneAgentStatusChangedEvent` and `PaneOutputMatchedEvent` (`429`, `RESOURCE_EXHAUSTED`, `REPORT .orchestrator/...`) -> `SocketHerdrClient` wakes `HudRunner` / `MarathonWatchdog` immediately -> Watchdog checks both `agent_status` AND `bg_shells`/`subagent_count` before waking Lead, or triggers immediate cross-provider `--blocked-model` failover.
2. **Pre-Execution Safety Enforcement:**
   `orch-guard.py hydrate` materializes a worktree-local hook bundle (`PreToolUse` / `PostToolUse`) + OS sandbox config (`Seatbelt`/`bubblewrap` or `workspace-write`) -> blocks out-of-scope file mutations, `immutablePaths` edits, secret reads, and remote pushes at tool-invocation time -> `verify-branch` remains the second deterministic gate at Refinery.
3. **Zero-Dep OTLP FinOps Loop:**
   `herdr-hud` binds an ephemeral `127.0.0.1` HTTP JSON receiver -> injects `OTEL_EXPORTER_OTLP_ENDPOINT` into worker panes -> aggregates per-unit input/output/cache tokens and estimated USD cost -> renders live FinOps badges in HUD and triggers budget circuit breakers when unit/slice caps are exceeded.
4. **Concurrency-Safe Orchestration State:**
   All writers (`orch-guard.py`, Lead, `watchdog`) append typed events to `.orchestrator/events.jsonl` under `fcntl.flock` and atomically materialize `.orchestrator/state.json` via `tempfile` + `os.replace`.

## 4. Component Boundaries & Dependency Direction

- `skills/repo-context` has **zero** runtime dependency on Herdr or Python.
- `skills/interactive-architecture-guide` has **zero** runtime dependency on Herdr or Python.
- `skills/herdr-hud` depends on `HerdrPort` (abstract protocol) and optionally reads `.orchestrator/state.json` + `plan.json` (read-only when `--sdd` is enabled; `watchdog` writes only HUD state / appends watchdog events).
- `skills/herdr-orchestrate` consumes validated `plan.json`, invokes `herdr-hud` CLI, and enforces git/VCS + routing invariants via `orch-guard.py`.
- Rich graphical views (interactive DAG / architecture walkthrough) are delivered exclusively via zero-server HTML/SVG (`interactive-architecture-guide`) and standard MCP Apps (`io.modelcontextprotocol/ui`) in Slice 4 rather than client-specific desktop mods.
