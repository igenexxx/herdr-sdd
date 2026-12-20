---
id: "changes/2026-12-20-slice-1-stabilization-and-ci/readme"
title: "Change: Slice 1 — Stabilization, Bugfixes, Hardened Validators & CI"
kind: change
status: completed
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - plan/roadmap
invariants_preserved:
  - "Zero external pip/npm runtime dependencies across all 4 core skills"
  - "Every non-test source file remains <= 350 lines"
  - "Backward compatibility for existing plan.json v1.0, herdr-hud CLI flags, and single/multi-file guides"
  - "Cross-platform macOS, WSL2, and native Linux parity"
code_refs:
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/repo-context/scripts/lib/rules-plan.mjs
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - skills/interactive-architecture-guide/scripts/lib/rules.mjs
  - rules/AGENTS.md
  - install.sh
updated_at: "2026-12-20"
verified_commit: "22a8e71"
---

# Change: Slice 1 — Stabilization, Bugfixes, Hardened Validators & CI

[<- Context Index](../../../index.md) · [Spec](spec.md) · [Gates](gates.md) · [Plan](plan.json) · [Report](report.md)

## 1. Goal & Scope

Eliminate all P0 defects, security gaps, documentation drift, and CI blind spots identified during the December 2026 repository audit so `herdr-sdd` has a rock-solid, self-dogfooded baseline before building the native Herdr Plugin and Protocol 22 socket transport in Slice 2.

## 2. Decisions (Do Not Reopen Mid-Build)

| # | Decision | Rationale |
|---|---|---|
| D1 | Replace `node:vm` in `validate-guide.mjs` with `<script type="application/json" id="guide-data">` data island and fail closed under `GDE-005` when missing | Eliminates non-sandboxed JS execution with zero legacy guides in the repo and prevents parser/injection ambiguity. |
| D2 | Replace hardcoded `gemini-4-*` strings in `model-routing.json` `subagentPolicy` with `@tier:<tier>` tokens resolved dynamically from `classifiedTiers` | Prevents silent staleness across model releases and stays functional offline. |
| D3 | Require `bg_shells == 0` and `subagent_count == 0` (fail-closed) in `watchdog.py` `lead_is_wakeable` and separate `billing_blocked` from `quota_cooldown` | Prevents interrupting `agy`/`grok` Leads running background subagents and avoids futile 30m retry loops on exhausted credits. |
| D4 | Extract `branch_guard.py` from `orch-guard.py` (`346/350` LOC) and scope `rules/AGENTS.md` to mutating/multi-step work | Preserves `<= 350` LOC guardrails while retaining full anti-cheat coverage and eliminating ceremony on read-only prompts. |

## 3. Out of Scope & Do Not Touch

- Direct `herdr.sock` Unix socket subscription client (deferred to Slice 2 after Spike `T1`).
- Native `herdr-plugin.toml` manifest and Protocol 22 socket transport (deferred to Slice 2).
- Local OTLP collector, Jujutsu (`jj`), and MCP server / MCP Apps (deferred to Slices 3–4).

## 4. Fold-In Checklist (Mandatory on Completion)

1. Run read-only `verify` comparing `git diff` against every `ADDED` / `MODIFIED` / `REMOVED` requirement in `spec.md` and every task/gate in `gates.md`.
2. Fold deltas into all canonical documents listed in `touches_canonical`, updating `updated_at`, `verified_commit`, and `code_refs`.
3. Store raw gate outputs in `.evidence/2026-12-20-slice-1-stabilization-and-ci/`, write `report.md`, set `status: completed`, and archive folder to `context/changes/archive/2026-12-20-slice-1-stabilization-and-ci/`.
4. Run `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict` (0 errors, 0 warnings).
