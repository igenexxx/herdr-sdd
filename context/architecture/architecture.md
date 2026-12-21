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
  - mcp_config.json
  - mcp_server/herdr_sdd_mcp.py
  - mcp_server/http_transport.py
  - mcp_server/protocol.py
  - mcp_server/tasks.py
  - mcp_server/tools.py
  - mcp_server/elicitation.py
  - mcp_server/ui_apps.py
  - plugin/herdr_sdd_plugin.py
  - plugin/doctor.py
  - plugin/harness_audit.py
  - plugin/resource_audit.py
  - plugin/toml_subset.py
  - skills/herdr-hud/src/herdr_hud/lifecycle.py
  - skills/herdr-hud/src/herdr_hud/runner.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/src/herdr_hud/watchdog_filters.py
  - skills/herdr-hud/src/herdr_hud/resource_guard.py
  - skills/herdr-hud/src/herdr_hud/resource_view.py
  - skills/herdr-hud/src/herdr_hud/herdr_client.py
  - skills/herdr-hud/src/herdr_hud/socket_client.py
  - skills/herdr-hud/src/herdr_hud/event_stream.py
  - skills/herdr-hud/src/herdr_hud/otlp_collector.py
  - skills/herdr-hud/src/herdr_hud/otlp_accumulator.py
  - skills/herdr-hud/src/herdr_hud/finops_view.py
  - skills/herdr-hud/src/herdr_hud/telemetry.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/capacity_guard.py
  - skills/herdr-orchestrate/scripts/capacity_probes.py
  - skills/herdr-orchestrate/scripts/capacity_slots.py
  - skills/herdr-orchestrate/scripts/session_hibernate.py
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/herdr-orchestrate/scripts/failover_router.py
  - skills/herdr-orchestrate/scripts/remote_machine.py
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
  - skills/interactive-architecture-guide/scripts/layout-guide.mjs
  - skills/interactive-architecture-guide/scripts/lib/model-parsers.mjs
  - skills/interactive-architecture-guide/scripts/lib/layout-engine.mjs
  - skills/interactive-architecture-guide/scripts/lib/elk-adapter.mjs
  - skills/interactive-architecture-guide/scripts/lib/path-extractor.mjs
updated_at: "2026-12-21"
verified_commit: "a6604ce"
---

# System Architecture & Component Topology

[<- Context Index](../index.md)

## 1. Current Verified Topology (v2.0.0 — All 4 Slices Shipped)

```text
+-----------------------------------------------------------------------------+
| Native Herdr Plugin (herdr-plugin.toml + plugin/) & MCP Platform (mcp_server)|
|   herdr_sdd_plugin.py (5 actions, 2 panes, 2 link_handlers, _safe_id)       |
|   doctor.py + harness_audit.py + resource_audit.py (24 harnesses, RAM/swap) |
|   herdr-sdd-mcp (stdio + 127.0.0.1 HTTP, Tasks, §7 Elicitation, 2 MCP Apps) |
+--------------------------------------+--------------------------------------+
                                       | invokes HUD, orch-guard, validators & UI
                                       v
+-----------------------------------------------------------------------------+
| Layer 1: Intent & Spec Compiler (skills/repo-context/, Node 20+ ESM)        |
|   validate-context.mjs -> scanner + frontmatter + glob-overlap + rules-drift|
|   CTX-001..CTX-017 -> AGENTS.md, context/**, unit.machine/remoteCwd, interop|
+--------------------------------------+--------------------------------------+
                                       | plan.json (DAG + budgetUsd + vcsMode + machine)
                                       v
+-----------------------------------------------------------------------------+
| Layer 2: SDLC Orchestrator (skills/herdr-orchestrate/, Python 3.10+)        |
|   orch-guard.py + branch_guard.py + event_log.py (flock .state.lock)        |
|   capacity_guard.py + capacity_probes.py + capacity_slots.py (WIP/RAM/slots)|
|   session_hibernate.py (session-ID hibernate/resume-plan, REAPABLE guard)   |
|   failover_router.py (429 fallbackKinds) + vcs_adapter.py (git & jj)        |
|   remote_machine.py (herdr --machine allowlist, probe-machines, remote-plan)|
|   pre_tool_guard.py + shell_guard.py + safety_hooks.py (.git/.jj Safety 2.0)|
|   harness_probe.py + model_router.py (@tier:*) + references/ (<24KB SKILL)  |
|   Lead in $HERDR_PANE_ID (80% bottom) orchestrates worker tabs + worktrees  |
+--------------------------------------+--------------------------------------+
                                       | .orchestrator/events.jsonl + state.json
                                       v
+-----------------------------------------------------------------------------+
| Layer 3: Live HUD, FinOps & Watchdog (skills/herdr-hud/, Python 3.10+)      |
|   cli.py (--transport, otlp, otlp-env) -> socket_client + event_stream      |
|   otlp_collector + otlp_accumulator + telemetry -> finops.json + otlp.json  |
|   lifecycle.py -> sidebar.py | runner.py -> pulse + canvas + sdd + res_view |
|   watchdog.py + watchdog_filters.py + resource_guard.py (6-pred OOM reaper) |
+--------------------------------------+--------------------------------------+
                                       | post-delivery codebase verification
                                       v
+-----------------------------------------------------------------------------+
| Layer 4: Visual 2.0 Walkthrough (skills/interactive-architecture-guide/)    |
|   layout-guide.mjs -> model-parsers (D2/LikeC4/JSON) + layout-engine/elk    |
|   validate-guide.mjs -> parser.mjs (O(N) #guide-data, isExternalUri, N-03)  |
|   + path-extractor.mjs + rules.mjs (GDE-001..GDE-006, zero node:vm)         |
+-----------------------------------------------------------------------------+
```

## 2. Herdr `0.9.5+` Protocol 22 Surface (Implemented in `v2.0.0`)

| Herdr Capability | Implemented (`v2.0.0`, Slices 1–4) | Future / Optional |
|---|---|---|
| **Socket API (`herdr.sock`, Protocol 22)** | `SocketHerdrClient` (per-RPC `AF_UNIX` NDJSON, `st_uid` + 8 MiB cap) + `AdaptiveHerdrClient` backoff/fallback + `HerdrEventStream` (`events.subscribe`) + local `127.0.0.1` OTLP FinOps collector & `429` failover wakeups + `mcp_server/` (`herdr-sdd-mcp` stdio & `127.0.0.1` Streamable HTTP) | Streaming MCP push notifications on socket events |
| **Plugin System (`herdr plugin`)** | Native `herdr-plugin.toml` (Zero-Churn Option A: 5 actions, 2 panes, 2 link handlers, 0 warnings) + `plugin/herdr_sdd_plugin.py` (`_safe_id`) + offline MCP Apps (`ui://herdr-sdd/hud-dashboard`, `ui://herdr-sdd/architecture-guide`) | Additional MCP App views |
| **Worktree & VCS Management (`herdr worktree`)** | Pluggable `VcsAdapter` (`GitVcsAdapter` via `herdr worktree create --trust-repository` / `git worktree` + `JjVcsAdapter` via `jj workspace` & guarded `vcs-rollback`) + `.git`/`.jj` `safety_hooks.py` + `remote_machine.py` (`herdr --machine <m> worktree ...`) | Live remote execution mode beyond `--dry-run` planning |
| **Agent Integrations (`herdr integration`)** | `plugin/doctor.py` + `harness_audit.py` audit 24 harnesses, 18 integrations, 9 skill roots, 4 safety tiers, optional `jj`, `127.0.0.1` OTLP, `prereqs.mcp`, & saved SSH `machines`; `install.sh --fix-integrations`; `sdd_doctor` MCP tool | Continuous background health checks |
| **Layout & Agent View (`layout.apply`, `agent.view.set`)** | Declarative plugin `[[panes]]` (`popup`/`split`) + `herdr plugin pane open` / `herdr agent focus` + `pane split`/`swap` | Optional `agent.view.set` filtering for active SDD units |
| **Remote Machines (`herdr --machine`)** | `remote_machine.py` (`probe-machines`, `remote-plan --dry-run`, strict 6-subcommand allowlist `workspace\|tab\|pane\|agent\|worktree\|api`), `plan.json` `unit.machine`/`unit.remoteCwd`, and `herdr-hud` sanitized `@<machine>` badges (non-stale remote handling) | Automated remote artifact sync |

## 3. Runtime Event & Telemetry Flows

1. **Event-Driven HUD & Watchdog (Implemented — Slice 2):**
   `SocketHerdrClient` executes unary Protocol 22 RPCs over `herdr.sock` with zero CLI forks while `HerdrEventStream` subscribes to `events.subscribe` (`pane.updated`, `pane.agent_detected`, `pane.exited`, `tab.*`, `workspace.updated`) to wake `HudRunner` and `MarathonWatchdog` immediately; `watchdog_filters.py` applies a 3-state diff filter before quota matching, and `AdaptiveHerdrClient` falls back to `SubprocessHerdrClient` with exponential backoff (`1..30s`) on transport failure.
2. **Pre-Execution Safety 2.0 Enforcement (Implemented — Slices 2–3):**
   `orch-guard.py init-worktree` writes `0o700` unit policies outside the worktree (resolving `.jj/repo` pointers on Jujutsu workspaces), installs dialect-specific `PreToolUse` hooks (`agy`, `claude`, `copilot`) routed to `pre_tool_guard.py` + `shell_guard.py` (guarding both `.git` and `.jj` control planes and commands), excludes generated hooks in `.git/info/exclude` and `.jj/repo/config.toml`, probes `bwrap`/`sandbox-exec` functionally, and records `worktree.init`; Refinery `branch_guard.py` + `VcsAdapter` enforce the second deterministic gate (`PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, `SYMLINK_ESCAPE`).
3. **Concurrency-Safe Orchestration State & `429` Failover (Implemented — Slices 2–3):**
   `event_log.py` guards `.orchestrator/events.jsonl` and atomic `state.json` materialization (`tempfile` + `os.replace`) with advisory `fcntl.flock` on `.orchestrator/.state.lock` across `hydrate`, `resolve-models`, `handoff`, `record-event`, and `rebuild-state`. On worker `429` hits, `watchdog.py` persists `quota_failover` (retrying wakeup if Lead is busy), and `failover_router.py` persists cumulative `blockedKinds[]`, switches queued units across `fallbackKinds[]`, and emits `unit.failover`.
4. **Zero-Dep OTLP FinOps Loop (Implemented — Slice 3+):**
   `herdr-hud start` auto-starts an embedded `127.0.0.1:0` `OtlpCollectorServer` inside `HudRunner` (`--no-otlp` opt-out; standalone `herdr-hud otlp` for `sidebar-only`), writing `<session_dir>/otlp.json` -> workers inherit unified OTLP env vars via `herdr-hud otlp-env --unit <uid> --slice <slug> --format shell` -> collector aggregates `/v1/metrics` & `/v1/traces` across Claude/Gemini/Codex/GenAI into single-writer `<session_dir>/finops.json` (`total_tokens`, `by_unit`, `by_slice`) and PII-redacted `0o600` `<session_dir>/otel-traces.jsonl` -> `telemetry.py` & `finops_view.py` render aggregated session/slice/unit tokens, frozen completed timers, and `⚠ BUDGET` / `↻ FAILOVER` badges while `watchdog.py` pauses new waves on `budgetUsd` breach (resumable via `budget_override_usd`).
5. **Thin Local MCP Platform & Visual 2.0 Pipeline (Implemented — Slice 4):**
   `mcp_server/herdr-sdd-mcp` wraps existing CLI validators/guards and read-only HUD/guide artifacts over stdio or `127.0.0.1` Streamable HTTP, managing durable async tasks (`TaskManager`), §7 human approvals (`sdd_request_approval` Elicitation), and offline `ui://` MCP Apps (`ui_hud.py`, `ui_guide.py`). `layout-guide.mjs` compiles D2/LikeC4/JSON models through `layout-engine.mjs` (`builtin`) or optional `elk-adapter.mjs` (recursive container + true LCA edge translation) into single-file offline HTML validated by `validate-guide.mjs --strict`.
6. **Worker Lifecycle Control, Session-ID Hibernation & Tier-M Live WIP HUD (Implemented — 2026-12-21):**
   `capacity_guard.py` + `capacity_probes.py` + `capacity_slots.py` enforce fail-closed memory (`proc_meminfo` / `vm_stat`) and live-agent WIP caps (`check-capacity`, gated inside `init-worktree`, rejecting `--skip-capacity-check` with `REAPABLE_PANES_PRESENT` when idle terminal panes remain open unless `--force-override` is audited), manage a bounded `flock`-synchronized reusable slot pool (`claim-slot` / `release-slot` with transitive role independence), and emit terminal `cleanupHint` (`hibernate_or_close`) payloads from `record-event`. `session_hibernate.py` persists `state.json["hibernatedSessions"]` (`hibernate-slot` / `release-slot --action hibernate`, auto-probing `agent_session.value` and harness `resumeFlag` via `harness_probe.py`) and builds prefix-preserving argv wake plans (`resume-plan`, degrading to `fallbackFresh: true` when unsupported). `herdr_hud/resource_view.py` computes zero-subprocess in-memory `live_resources` in `HudRunner.render_once()` so all tiers (`S`/`M`/`L`) render `⚠ WIP <live>/<max>·<N> idle` and `💤 <N> hib` badges in `sdd.py` even without `herdr-hud watch`; `herdr_hud/resource_guard.py` runs inside `MarathonWatchdog.step()` to monitor host RAM/swap and secret-safe process-tree RSS, auto-reap idle terminal panes via `herdr.close_pane()` under 6 safety predicates (ignoring `"hibernated"` slots), and surface `⚠ MEM` / `⚠ WIP` / `♻ N reaped` badges; `plugin/resource_audit.py` exposes host RAM/swap and `recommendedMaxWorkers` in `doctor.py --json`.

## 4. Component Boundaries & Dependency Direction

- `skills/repo-context` has **zero** runtime dependency on Herdr or Python.
- `skills/interactive-architecture-guide` has **zero** runtime dependency on Herdr or Python (`elkjs` is strictly an optional external compile-time adapter, never bundled into generated HTML).
- `skills/herdr-hud` depends on `HerdrPort` (abstract protocol) and optionally reads `.orchestrator/state.json` + `plan.json` (read-only when `--sdd` is enabled; `watchdog` writes only HUD state / appends watchdog events).
- `skills/herdr-orchestrate` consumes validated `plan.json`, invokes `herdr-hud` CLI, and enforces git/VCS + routing + remote placement invariants via `orch-guard.py`.
- `mcp_server/` is a thin facade delegating to existing CLI scripts via `argv` subprocesses (`shell=False`) and read-only JSON/HTML readers without duplicating business logic.
- Rich graphical views (interactive DAG / architecture walkthrough) are delivered exclusively via zero-server HTML/SVG (`interactive-architecture-guide`) and standard offline MCP Apps (`io.modelcontextprotocol/ui`) rather than client-specific desktop mods.
