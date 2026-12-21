---
id: index
title: "Herdr SDD Stack — Context Index"
kind: index
status: active
change_backend: repo-context
design_backend: none
owns:
  - context-map
  - reading-order
  - conflict-precedence
code_refs:
  - README.md
  - plugin.json
  - herdr-plugin.toml
  - mcp_config.json
  - install.sh
  - rules/AGENTS.md
updated_at: "2026-12-21"
verified_commit: "a6604ce"
---

# Herdr SDD Stack — Context Index

> Canonical map of `herdr-sdd`. Start here, then follow the reading route for your task.

**Status:** `active` | **Last updated:** 2026-12-21 | **Verified commit:** `a6604ce`

## 1. What We Are Building (One Paragraph)

**Herdr SDD Stack** (`herdr-sdd` `v2.0.0`) is a cross-platform (macOS, WSL, native Linux), zero-dependency Spec-Driven Development (SDD) and multi-agent harness engineering stack built on top of [Herdr `0.9.5+`](https://herdr.dev) (Protocol 22). All four strategic roadmap slices are shipped, unifying repository context compilation, multi-backend interop (`CTX-015` OpenSpec/Spec Kit/Kiro/Beads), `CTX-017` git-aware semantic drift, and remote-aware DAG validation (`repo-context`); multi-tab worktree SDLC orchestration with Pre-Execution Safety 2.0 hooks (`.git` & `.jj`), OS sandboxing, `flock` event logging, cross-provider `429` quota failover, pluggable `git`/Jujutsu `VcsAdapter`, allowlisted `herdr --machine` remote planning, and anti-reward-hacking verification (`herdr-orchestrate`); a Zero-LLM 1 Hz live Top HUD + Native Sidebar + local `127.0.0.1` OTLP/HTTP JSON FinOps collector & budget circuit breaker + Marathon Watchdog over Protocol 22 Unix socket transport (`herdr-hud`); Visual 2.0 compile-time D2/LikeC4/JSON/`ELK.js` orthogonal layout and code-verified offline SVG architecture guides (`interactive-architecture-guide`); and a thin local MCP Platform (`mcp_server/` — `herdr-sdd-mcp`) exposing durable MCP Tasks, §7 Elicitation, and offline CSP-hardened MCP Apps alongside the native Herdr Plugin (`herdr-plugin.toml`) and 24-harness `herdr-sdd-doctor`.

## 2. Document Map

| Area | Document | Owns (SSOT) |
|---|---|---|
| Overview | [overview/vision.md](overview/vision.md) | Problem, 4-layer philosophy, user scenarios, explicit out of scope |
| Overview | [overview/glossary.md](overview/glossary.md) | Ubiquitous domain language across SDD, Herdr, HUD, and MCP layers |
| Architecture | [architecture/stack-decision.md](architecture/stack-decision.md) | Stack decisions D1..D10 and explicit reversal triggers |
| Architecture | [architecture/architecture.md](architecture/architecture.md) | Four-layer architecture, Herdr Protocol 22 surface, target evolution |
| Architecture | [architecture/data-contracts.md](architecture/data-contracts.md) | Schemas for `plan.json`, `.orchestrator/`, HUD snapshots, `herdr-plugin.toml`, OTLP, guide JSON |
| Architecture | [architecture/guardrails-and-nfr.md](architecture/guardrails-and-nfr.md) | AuthN/AuthZ isolation, PII/residency, secrets, edge/HTML security, state concurrency, FinOps |
| Architecture | [architecture/conventions.md](architecture/conventions.md) | Repo layout, `<= 350` LOC rule, `agentskills.io` frontmatter, test & CI commands |
| Discussion | [discussion/open-questions.md](discussion/open-questions.md) | Product defaults Q1..Q5 and Stage 0 technical spikes T1..T6 |
| Plan | [plan/roadmap.md](plan/roadmap.md) | Four-slice strategic roadmap (Slices 1–4, December 2026 -> 2027) |
| Archived Change | [changes/archive/2026-12-20-slice-1-stabilization-and-ci/README.md](changes/archive/2026-12-20-slice-1-stabilization-and-ci/README.md) | Completed Slice 1 (P0) stabilization, bugfixes, CI matrix, and dogfooding |
| Archived Change | [changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/README.md](changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/README.md) | Completed Slice 2 (P1) native Herdr plugin, Protocol 22 socket transport, Safety 2.0 & doctor |
| Archived Change | [changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/README.md](changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/README.md) | Completed Slice 3 (P2) local OTLP FinOps collector, `429` failover, `git`/`jj` VcsAdapter & SDD interop/drift |
| Archived Change | [changes/archive/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/README.md](changes/archive/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/README.md) | Completed Slice 4 (P3) `v2.0.0` thin local MCP server + Tasks/Elicitation/Apps, Visual 2.0 layout & `herdr --machine` |
| Archived Change | [changes/archive/2026-12-21-worker-lifecycle-and-oom-guard/README.md](changes/archive/2026-12-21-worker-lifecycle-and-oom-guard/README.md) | Completed Tier M worker lifecycle admission control, reusable slot pool, 6-predicate OOM auto-reaper & doctor resource audit |
| Archived Change | [changes/archive/2026-12-21-session-hibernation-and-wip-guard/README.md](changes/archive/2026-12-21-session-hibernation-and-wip-guard/README.md) | Completed Session-ID worker hibernation (`hibernate-slot`/`resume-plan`), `REAPABLE_PANES_PRESENT` override guard & Tier-M live WIP HUD |

## 3. Reading Routes (Progressive Disclosure)

1. **New to the repo:** `overview/vision` -> `architecture/stack-decision` -> `architecture/architecture` -> `plan/roadmap`
2. **Before writing code:** `discussion/open-questions` -> `architecture/guardrails-and-nfr` -> `architecture/data-contracts` -> `architecture/conventions`
3. **Completed Slice 1–4 records:** `changes/archive/2026-12-20-slice-1-stabilization-and-ci/report.md` -> `changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/report.md` -> `changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/report.md` -> `changes/archive/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/report.md`
4. **Operating MCP Platform, MCP Apps, Visual 2.0 & Remote Workers (`v2.0.0`):** `architecture/architecture` -> `architecture/data-contracts` -> `architecture/guardrails-and-nfr` -> `architecture/conventions`

## 4. Conflict Precedence

- Each canonical doc owns only the topics listed in its `owns` frontmatter. Link instead of duplicating.
- Precedence order on disagreement: `data-contracts.md` > `guardrails-and-nfr.md` > `architecture.md` > `stack-decision.md`.
- Active change packs in `context/changes/<slug>/spec.md` override canonical docs only while `status: active` and must fold back on completion.

## 5. Key Facts at a Glance

| Fact | Value |
|---|---|
| Primary runtime / language | Python `3.10+` stdlib (`herdr-hud`, `herdr-orchestrate`, `plugin/`, `mcp_server/`), Node.js `20+` ESM (`repo-context`, `interactive-architecture-guide`), Bash (`install.sh`) |
| Target host runtime | Herdr `0.9.5+` (Unix socket Protocol 22, native plugin v1, 24 agent kinds, 18 integrations, `--machine` remote API) |
| Supported OS / shells | macOS, WSL2 (native Linux distros on ext4), native Linux |
| Data residency / telemetry | 100% local-first; zero outbound telemetry; OTLP collector & MCP HTTP bind strictly to `127.0.0.1` |
| Current test baseline | 351 automated tests passing (`test_install`, `test_skill_frontmatter`, `test_plugin_and_doctor`, `test_mcp_server`, `herdr-hud` incl. `resource_view`, `orch-guard`/`capacity_guard`/`session_hibernate`/`remote_machine`, `validate-context`, `validate-guide`, `layout-guide`) |
