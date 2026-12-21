---
id: overview/glossary
title: "Herdr SDD Stack — Ubiquitous Glossary"
kind: canonical
status: active
owns:
  - domain-glossary
code_refs:
  - README.md
  - mcp_server/herdr_sdd_mcp.py
  - skills/herdr-orchestrate/scripts/remote_machine.py
  - skills/interactive-architecture-guide/scripts/layout-guide.mjs
  - skills/herdr-orchestrate/SKILL.md
  - skills/repo-context/SKILL.md
  - skills/herdr-hud/SKILL.md
updated_at: "2026-12-21"
verified_commit: "fff6eb3"
---

# Ubiquitous Glossary

[<- Context Index](../index.md)

| Term | Definition |
|---|---|
| **Canonical Context (`context/`)** | Living repository SSOT describing current active architecture, contracts, guardrails, decisions, and roadmap. |
| **Change Pack** | Scoped delta folder `context/changes/<YYYY-MM-DD>-<slug>/{README.md,spec.md,gates.md,plan.json}` active during one feature/slice and archived to `context/changes/archive/` upon `fold`. |
| **Delta Spec** | Structured `### ADDED` / `### MODIFIED` / `### REMOVED` specification sections inside `spec.md` verified by `CTX-014` and folded into canonical docs. |
| **Executable Plan (`plan.json`)** | Machine-validated DAG (`CTX-016`) defining units, `dependsOn`, disjoint `ownedPaths`, `readRoute`, `immutablePaths`, `verifyCmds`, and routing hints. |
| **Delivery Tier (`S` / `M` / `L`)** | Ceremony & supervision level: `S` (5–25m, 1–2 units), `M` (30m–2h, 3–6 units, `plan.json` + `egm`), `L` (2h–multi-day, slice-by-slice + `watch` + Lead shifts). |
| **Team Lead** | Coordinator agent living in `$HERDR_PANE_ID` (main checkout) responsible for delegation, gates, Refinery integration, and local squash-merge. Never writes feature code on base branch. |
| **Refinery** | Serialized pre-merge gate run before every local squash-merge: rebase onto base branch, run clean `verifyCmds`, and pass `orch-guard.py verify-branch`. |
| **Anti-Reward-Hacking Guard** | Deterministic checks preventing workers from skipping/deleting tests, editing `immutablePaths`, escaping `ownedPaths`, or suppressing linters to fake a green build. |
| **PreToolUse Guard** | Harness-native lifecycle hook executing *before* a tool call to block out-of-scope edits, immutable mutations, secret access, or remote pushes in real time. |
| **Pulse Bar (Layer 1)** | Guaranteed Row 1 of `herdr-hud` showing goal, elapsed duration, live worker badges, subagent/bg-shell indicators, and status counts. |
| **Generative Canvas (Layer 2)** | Agent-authored `render.py` / `full_render.py` (or built-in `--sdd` fallback) hot-reloaded at `1 Hz` for `$0` LLM tokens outside the git repo. |
| **Zero-LLM Watchdog (`herdr-hud watch`)** | Deterministic supervisor handling quota `429` cooldown/rerouting, worker stall/thrash detection, and safe idle-Lead wakeups without consuming LLM tokens. |
| **Native Herdr Plugin (`herdr-plugin.toml`)** | First-class Herdr `0.9.5+` workflow package declaring actions, event hooks, native panes (`overlay`/`popup`/`split`/`tab`/`zoomed`), startup hooks, and link handlers. |
| **Herdr Protocol 22 Socket** | Local Unix domain socket (`herdr.sock`) exposing typed JSON RPC requests plus real-time `EventsSubscribeParams` push events (`PaneAgentStatusChangedEvent`, `PaneOutputMatchedEvent`). |
| **OTLP Local Collector** | Zero-dependency `127.0.0.1` HTTP JSON receiver (`herdr-hud otlp`) ingesting OpenTelemetry GenAI token/cost/cache metrics into `finops.json` and PII-redacted `otel-traces.jsonl` with `budgetUsd` circuit breaking. |
| **VCS Adapter** | Pluggable workspace isolation interface (`vcs_adapter.py`) supporting standard `git worktree` (default) and Jujutsu (`jj workspace` + workspace-isolated `vcs-rollback` & guarded `--global-op` `jj op restore`). |
| **Quota Failover Router** | Cross-provider `429` rerouting (`failover_router.py` + `fallbackKinds[]` + cumulative `blockedKinds[]`) that switches queued units to an alternate healthy harness without stalling the entire marathon. |
| **Semantic Drift (`CTX-017`)** | Git-aware `validate-context.mjs` check warning when `code_refs` files churn significantly after `verified_commit`, while exempting active change `touches_canonical` docs until fold. |
| **EGM (`elephant-goldfish-model`)** | Open-source fresh-context spec review plugin pairing long-context authoring ("Elephant") with zero-memory stateless reviewers ("Goldfish"). |
| **MCP Apps (`io.modelcontextprotocol/ui`)** | MCP extension implemented by `herdr-sdd-mcp` serving offline CSP-hardened `text/html;profile=mcp-app` views (`ui://herdr-sdd/hud-dashboard`, `ui://herdr-sdd/architecture-guide`) inside compatible IDE/chat clients. |
| **MCP Tasks (`io.modelcontextprotocol/tasks`)** | Durable asynchronous tool-execution handles (`tasks/get`, `tasks/result`, `tasks/list`, `tasks/cancel`, `tasks/update`) managed by `mcp_server/tasks.py` (`MAX_TASKS = 256`), including `input_required` §7 Elicitation prompts (`sdd_request_approval`). |
| **ELK.js LCA Layout (Visual 2.0)** | Compile-time D2/LikeC4/JSON -> orthogonal SVG pipeline (`layout-guide.mjs`) with zero-dep `builtin` engine and optional `ELK.js` adapter translating edge coordinates via recursive container & true Lowest Common Ancestor (LCA) offsets. |
| **Remote Worker Planner (`herdr --machine`)** | Allowlisted remote placement planner (`remote_machine.py`, `probe-machines`, `remote-plan --dry-run`) targeting saved SSH Herdr machines with `unit.machine`/`unit.remoteCwd` schema validation and HUD `@<machine>` badges. |
