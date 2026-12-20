---
id: changes/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/readme
title: "Slice 3: OTel FinOps, Multi-Provider Failover & VCS/SDD Expansion"
kind: change
status: archived
owns:
  - slice-3-overview
touches_canonical:
  - index
  - overview/vision
  - overview/glossary
  - plan/roadmap
  - architecture/stack-decision
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - discussion/open-questions
invariants_preserved:
  - zero-external-runtime-dependencies
  - max-350-loc-non-test-files
  - max-250-loc-repo-context-scripts
  - loopback-only-127-0-0-1-telemetry-and-pii-redaction
  - fail-closed-security-boundaries
  - human-only-git-push-and-pr-actions
code_refs:
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-hud/src/herdr_hud/config.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-orchestrate/scripts/model_router.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/safety_hooks.py
  - skills/herdr-orchestrate/scripts/pre_tool_guard.py
  - skills/herdr-orchestrate/scripts/shell_guard.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/repo-context/scripts/lib/rules-changes.mjs
  - skills/repo-context/scripts/lib/rules-plan.mjs
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - skills/interactive-architecture-guide/scripts/lib/rules.mjs
  - plugin/herdr_sdd_plugin.py
  - plugin/doctor.py
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# Slice 3: OTel FinOps, Multi-Provider Failover & VCS/SDD Expansion

[<- Context Index](../../../index.md) | [Spec](spec.md) | [Gates](gates.md) | [Executable Plan](plan.json) | [Report](report.md)

## 1. Objective
Deliver **Slice 3 (P2)** of [roadmap.md](../../../plan/roadmap.md) across five write units:
- **`u01` (`herdr-hud`):** Zero-dep local `127.0.0.1` OTLP/HTTP JSON FinOps collector (`finops.json`, PII-redacted JSONL traces), `budgetUsd` circuit breaker, HUD FinOps/failover badges, and watchdog `429` failover wakeup.
- **`u02` (`herdr-orchestrate`):** Cross-provider `429` quota failover (`fallbackKinds[]`, persisted `blockedKinds[]`), pluggable `VcsAdapter` (`git` + Jujutsu `jj` workspaces & workspace-isolated rollback + `--global-op` `jj op restore`), and Safety 2.0 `.jj` / `jj` command guards.
- **`u03` (`repo-context`):** Multi-backend `CTX-015` interop (OpenSpec, Spec Kit, Kiro, Beads), `CTX-017` git-aware semantic drift detection (with active-change `touches_canonical` exemption), and Slice 3 `plan.json` schema fields.
- **`u04` (`interactive-architecture-guide` + `plugin/`):** Resolve all 4 [Slice 2 `u07` report](../2026-12-20-slice-2-herdr-native-plugin-and-safety/report.md) follow-ups (`m-01`, `m-02`, `N-01`, `N-02`) plus `doctor` `jj`/OTLP readiness checks.
- **`u05` (infra & docs):** 12-source `"1.0.0"` version parity, CI `G3-loc` & CLI smoke checks, and synced EN/RU skills & documentation.

## 2. Stage 0 Spike & Pre-Flight Review
- **Spike `T4`:** Validated a stdlib `127.0.0.1` OTLP/HTTP JSON server prototype against documented Claude Code `/v1/metrics` and OTel GenAI `/v1/traces` fixtures (`Host`/`Origin` `403`, `> 2 MiB` `413`); recorded in [open-questions.md](../../../discussion/open-questions.md).
- **Cross-Tab EGM Review:** Completed 8-lens audit (`.orchestrator/egm/slice-3-spec-review.md`: `9` Blockers, `9` Majors, `5` Nits); all findings resolved in `spec.md`, `gates.md`, `plan.json`, and refreshed pre-Wave-1 canonical `verified_commit` anchors prior to Wave 1.

## 3. Execution Waves
- **Wave 1 (Parallel `write`, disjoint `ownedPaths`):** `u01`, `u02`, `u03`, `u04`.
- **Wave 2 (`write`):** `u05` (12-source parity, CI, skills & docs sync).
- **Wave 3 (Parallel `readonly`):** `u06` (`qa` automated matrix + live Gate `G3`), `u07` (`rev` adversarial security, SSRF, VCS injection, and LOC review).
- **Wave 4 (`write`, `allowImmutableEdits: true`):** `u08` (`docs:fold` canonical consolidation + archiving).

## 4. Out of Scope & Do Not Touch
- Slice 4 thin MCP server (`herdr-sdd-mcp`), MCP Tasks/Elicitation/MCP Apps, compile-time `ELK.js` layout, and `herdr --machine` remote workers.
- Speculative `sandboxProfile` schema field (dropped per YAGNI).
- External `pip`/`npm` runtime dependencies, non-loopback HTTP bindings (`0.0.0.0`), raw prompt/completion persistence, or unapproved `git push`.

## 5. Fold-In Checklist
- [x] All Wave 1–3 units merged/passed with 0 Blockers and 0 Majors.
- [x] Canonical docs in `touches_canonical` updated with Slice 3 facts and `verified_commit`.
- [x] `AGENTS.md` (`<= 60` LOC) updated with Slice 3 verification commands.
- [x] Change pack archived to `context/changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/` with `status: archived`.
- [x] `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict` passes with 0 errors and 0 warnings.
