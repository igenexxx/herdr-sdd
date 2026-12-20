---
id: overview/glossary
title: "Herdr SDD Stack — Ubiquitous Glossary"
kind: canonical
status: active
owns:
  - domain-glossary
code_refs:
  - README.md
  - skills/herdr-orchestrate/SKILL.md
  - skills/repo-context/SKILL.md
  - skills/herdr-hud/SKILL.md
updated_at: "2026-12-20"
verified_commit: "dc560c1"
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
| **MCP Apps (`io.modelcontextprotocol/ui`)** | MCP extension allowing a local MCP server to render interactive HTML/SVG UI views (such as HUD or architecture guides) directly inside compatible IDE/chat clients. |
