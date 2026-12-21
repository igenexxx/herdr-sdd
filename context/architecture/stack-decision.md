---
id: architecture/stack-decision
title: "Stack Decision Record"
kind: canonical
status: active
owns:
  - stack-decisions
  - reversal-triggers
code_refs:
  - install.sh
  - plugin.json
  - mcp_config.json
  - mcp_server/herdr_sdd_mcp.py
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.mjs
  - skills/interactive-architecture-guide/scripts/layout-guide.mjs
updated_at: "2026-12-21"
verified_commit: "fff6eb3"
---

# Stack Decision Record

[<- Context Index](../index.md)

## 1. Summary in Five Lines

1. **Core Runtimes:** Zero-dependency Python `3.10+` stdlib (`herdr-hud`, `herdr-orchestrate`, `plugin/`, `mcp_server/`) and zero-dependency Node.js `20+` ESM (`repo-context`, `interactive-architecture-guide`).
2. **Herdr Integration:** Native Herdr Plugin (`herdr-plugin.toml`) over Protocol 22 Unix socket (`herdr.sock`) with event subscriptions (works across TUI, SSH, WSL, Linux, macOS, and inside desktop clients); rich graphical UI is delivered via standard MCP Apps rather than client-specific mods.
3. **Safety & Isolation:** Defense-in-depth combining worktree-scoped `PreToolUse` hooks, OS-level sandboxing (`Seatbelt`/`bubblewrap`/`workspace-write`), and post-hoc `orch-guard.py verify-branch`.
4. **Telemetry & State:** Append-only `events.jsonl` + `fcntl.flock` materialized `state.json`, plus local-only zero-dep OTLP/HTTP JSON collector for real GenAI token/cost tracking.
5. **Interoperability & Visuals:** `agentskills.io`-compliant skills + thin local MCP server (Tasks, Elicitation, MCP Apps) + JSON data-island zero-server SVG guides (optional compile-time ELK.js layout).

## 2. Architectural Decisions

### D1. Zero-Dependency Python 3.10+ & Node 20+ Core Runtimes

| Option | Verdict | Rationale |
|---|---|---|
| **Python 3.10+ stdlib + Node 20+ ESM (zero external deps)** | **Chosen** | Instant bootstrap via `install.sh` or `agy/claude/codex plugin install` on macOS/WSL/Linux without virtualenv/node_modules breakage. |
| Go/Rust single compiled binary for `herdr-sdd` | Deferred | Requires multi-arch release builds & checksum distribution; keep Python/Node until performance profiling proves a bottleneck after socket migration. |

### D2. Native Herdr Core/TUI Plugin (`herdr-plugin.toml`) Only (No Client-Specific GUI Widgets)

| Option | Verdict | Rationale |
|---|---|---|
| **Native Herdr Plugin (`herdr-plugin.toml`) + standard MCP Apps for rich graphical UI** | **Chosen** | Protocol 22 (`herdr` `0.9.5`) defines `plugin.*` as the sole official extension contract; works across TUI, SSH (`--remote`), WSL, Linux, macOS, and inside desktop clients via `herdr plugin install/update`, providing native `actions`, `events`, `panes` (`overlay`/`popup`/`split`/`tab`/`zoomed`), `startup`, and `link_handlers`. Rich graphical DAG/guide views belong in cross-client MCP Apps (`io.modelcontextprotocol/ui`). |
| Client-specific desktop JS widgets/mods | Rejected | Duplicates UI maintenance for a single client with no stable `herdr-core` Protocol 22 `widget` schema and excludes SSH/WSL/TUI users. |

### D3. Direct Unix Socket Protocol 22 Transport vs Subprocess Polling

| Option | Verdict | Rationale |
|---|---|---|
| **Persistent Unix socket client (`herdr.sock`) with `EventsSubscribeParams` + CLI fallback** | **Chosen** | Eliminates thousands of `herdr` process forks/hour on 1 Hz HUD & Watchdog loops and enables server-side `PaneOutputMatchedEvent` triggers. |
| Keep `SubprocessHerdrClient` only | Rejected | High CPU/fork overhead on WSL/macOS and polling latency on quota/completion detection. |

### D4. Pre-Execution `PreToolUse` Hooks + OS Sandboxes vs Bypass-Only Execution

| Option | Verdict | Rationale |
|---|---|---|
| **Worktree-generated `PreToolUse` hooks + native OS sandbox (`Seatbelt`/`bubblewrap`/`workspace-write`) + `verify-branch`** | **Chosen** | Stops out-of-scope edits, immutable mutations, secret exfiltration, and `git push` *before* execution while preserving unattended autonomy. |
| Pure `--dangerously-skip-permissions` + post-hoc diff check | Rejected | Vulnerable to prompt injection and wastes full worker runs before catching violations at Refinery. |

### D5. Local OTLP/HTTP JSON Collector vs ANSI Screen Scraping

| Option | Verdict | Rationale |
|---|---|---|
| **Stdlib `127.0.0.1` OTLP/HTTP JSON receiver (with ANSI fallback for harnesses without OTel)** | **Chosen** | Consumes standardized OpenTelemetry GenAI metrics (`claude_code.cost.usage`, Codex OTel, Antigravity hooks) cleanly without breaking on TUI redesigns. |
| Expand regex scraping in `herdr_insights.py` | Rejected as primary | Brittle across 24 agent kinds and cannot measure cache-hit ratio or dollar budgets accurately. |

### D6. Concurrency-Safe Event Log (`events.jsonl` + `flock`) & Pluggable VCS Adapter (`git` + `jj`)

| Option | Verdict | Rationale |
|---|---|---|
| **Append-only `.orchestrator/events.jsonl` + `flock` snapshot + `VcsAdapter` (`git` default, `jj` opt-in)** | **Chosen** | Prevents Lead/Watchdog/CLI write races, enables crash replay, and unlocks Jujutsu's auto-tracking and `jj op log` rollback for teams using `jj`. |
| Unsynchronized mutable `state.json` + hardcoded `git` shell calls | Rejected | Risk of lost updates during multi-hour runs and blocks `jj` adoption. |

### D7. Safe JSON Data Island vs `node:vm` in `interactive-architecture-guide`

| Option | Verdict | Rationale |
|---|---|---|
| **`<script type="application/json" id="guide-data">` data island + static JSON parser** | **Chosen** | Eliminates `node:vm` code execution risks during validation and lets MCP Apps / external tools parse guides without evaluating JS. |
| Keep `vm.runInNewContext()` | Rejected | Node.js explicitly documents `node:vm` as non-sandboxed; fragile against arbitrary script layouts. |

### D8. Thin Local MCP Server (Tasks, Elicitation, MCP Apps) — Shipped (`v2.0.0`)

| Option | Verdict | Rationale |
|---|---|---|
| **Thin stdio/loopback Streamable-HTTP MCP facade (`mcp_server/`) wrapping existing CLI modules** | **Chosen** | Reuses `orch-guard`, `validate-context`, `validate-guide`, `doctor`, and `herdr-hud` with zero duplicated logic while unlocking IDE-native offline MCP Apps (`ui://`), durable `TaskManager` handles, and structured §7 Elicitation prompts. |
| Rewrite core tools exclusively as MCP servers | Rejected | Breaks pure shell/CI/cron usage and Herdr plugin execution. |

## 3. Reversal Triggers

| Trigger / Finding | Reversal Action |
|---|---|
| Herdr Protocol 22 socket framing changes incompatibly across minor releases | Keep `SubprocessHerdrClient` behind `HerdrPort` as automatic fallback whenever socket handshake/version negotiation fails. |
| Harness CLI lacks `PreToolUse` or OS sandbox support on a given OS/WSL kernel (e.g., disabled user namespaces for `bubblewrap`) | Degrade explicitly with a logged warning in `state.json`/`decisions.md` and enforce stricter `verify-branch` + optional DevContainer profile. |
| OTLP exporter not enabled or unavailable for a harness | Fall back seamlessly to `herdr_insights.py` detection parsing while flagging telemetry mode as `estimated` in HUD. |
| `ELK.js` adds unwanted runtime weight to single-file guides | Restrict `ELK.js` strictly to optional compile-time coordinate generation (`npx`), never bundling it into generated `guide/index.html`. |
| Python 1 Hz socket loop exhibits unacceptable latency/memory on 20+ panes | Re-evaluate compiling a small Rust/Go companion binary for `herdr-hud run/watch` while keeping `herdr-plugin.toml` CLI contract unchanged. |
