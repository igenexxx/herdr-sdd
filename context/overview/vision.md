---
id: overview/vision
title: "Herdr SDD Stack — Product Vision & Scope"
kind: canonical
status: active
owns:
  - product-vision
  - core-principles
  - out-of-scope
code_refs:
  - README.md
  - docs/herdr-sdd-guide.md
  - plugin.json
  - mcp_config.json
updated_at: "2026-12-20"
verified_commit: "1ab5429"
---

# Product Vision & Scope

[<- Context Index](../index.md)

## 1. Problem Statement

Running autonomous AI coding agents for 30 minutes to 48 hours routinely breaks down along five failure modes:
1. **Context Drift & Bloat:** Monolithic prompts and `context2/` copies rot rapidly; agents code against stale assumptions.
2. **Merge & Scope Chaos:** Concurrent agents editing overlapping files create rebase storms and silent regressions.
3. **Reward Hacking & Weak Safety:** Running with `--dangerously-skip-permissions` lets agents skip tests, edit spec oracles, or escape worktree boundaries without pre-execution enforcement.
4. **Blind Execution & Quota Fragility:** Screen-scraped status bars break across harness updates; polling forks waste CPU; rate-limit (`429`) windows stall unattended runs.
5. **Harness Lock-In:** Teams mix Claude Code, Antigravity (`agy`), Codex CLI, Copilot CLI, OpenCode, and Cursor, yet orchestration scripts hardcode flags and model IDs per vendor.

## 2. Four-Layer Architecture Philosophy

`herdr-sdd` treats **Agent = Model + Harness** by separating concerns across four composable layers:
1. **Intent & Spec Compiler (`repo-context`):** Living SSOT (`AGENTS.md` + `context/`), Delta Spec change packs, executable `plan.json` DAGs, multi-backend interop (`CTX-015`), git-aware semantic drift (`CTX-017`), and deterministic validation (`CTX-001`..`CTX-017`).
2. **Delivery & Verification Orchestrator (`herdr-orchestrate` + `orch-guard.py`):** Right-sized delivery tiers (`S`/`M`/`L`), real Herdr tabs/worktrees (plus allowlisted `herdr --machine` remote planning), live harness capability probing, pre-execution safety hooks + OS sandboxes, serialized Refinery rebase & anti-cheat verification, and episodic Lead shift rotation.
3. **Zero-LLM Observability, Survival & Local MCP Platform (`herdr-hud` + Native Herdr Plugin + `herdr-sdd-mcp`):** Direct Herdr Protocol 22 socket subscriptions, 1 Hz top generative canvas + native sidebar tokens, local OTLP GenAI FinOps telemetry, Zero-LLM watchdog (`429` reroute/cooldown, stall/thrash circuit breaker), and a thin local MCP server (durable Tasks, §7 Elicitation, offline MCP Apps).
4. **Code-Verified Visual Documentation (`interactive-architecture-guide`):** Visual 2.0 compile-time D2/LikeC4/JSON + optional `ELK.js` orthogonal layout producing portable zero-server animated SVG guides (plus inline MCP Apps embedding) verified deterministically against actual repository file paths (`GDE-001`..`GDE-006`).

## 3. Core Principles

- **Zero Ceremonial Tax:** Scale seamlessly from a 10-minute `Tier S` fix (or standalone `herdr-hud` / read-only investigation) to a multi-day `Tier L` slice-by-slice marathon.
- **Zero External Runtime Dependencies:** Core Python and Node runtimes must run cleanly on stock `python3 >= 3.10` and `node >= 20` without `pip install` or `npm install`.
- **Deterministic Enforcement Over Prompt Hope:** Enforce scope, immutables, DAG disjointness, anti-skip, and sandbox rules via code (`validate-context`, `orch-guard`, `PreToolUse` hooks, OS sandboxes) rather than prose reminders alone.
- **Herdr-Native First:** Build on Herdr's native socket protocol, plugin manifest (`herdr-plugin.toml`), worktree manager, and sidebar tokens rather than treating Herdr as a passive terminal wrapper.
- **Local-First Privacy & Human Control:** Never auto-push to remote, never exfiltrate prompts/code to third-party SaaS telemetry, and reserve production deploys, secrets, and scope mutations strictly for human sign-off.

## 4. Target User Scenarios

| Scenario | Primary Entry Point | Outcome |
|---|---|---|
| Daily single-pane refactor / benchmark | `herdr-hud` solo or native Herdr plugin popup | Live custom `render.py` metrics at `$0` LLM tokens |
| Multi-unit feature (`30m–2h`, `Tier M`) | `repo-context change` -> `herdr-orchestrate` | Parallel worktree waves, live QA/Browser/Sec/Rev gates, local squash-merge, folded `context/` |
| Greenfield / overnight marathon (`Tier L`) | `repo-context init` (`roadmap.md`) -> Slice-by-Slice `herdr-orchestrate` + `herdr-hud watch` | Survives `429` quotas, stalls, and Lead compaction cliffs while keeping `main` green |
| Architecture onboarding & review | `interactive-architecture-guide` (HTML + MCP App) | Clickable animated architecture guide verified against real repo paths |

## 5. Explicit Out of Scope

- Replacing Git or building a hosted cloud CI/CD platform or SaaS dashboard.
- Supporting native Windows PowerShell/CMD execution outside WSL2 (native Linux inside WSL2 is the supported Windows path).
- Auto-pushing branches, opening/merging remote PRs, or executing unchartered cloud spend without explicit human approval.
- Bundling heavy frontend build chains (`webpack`/`vite`/Electron) into the core CLI skills.
