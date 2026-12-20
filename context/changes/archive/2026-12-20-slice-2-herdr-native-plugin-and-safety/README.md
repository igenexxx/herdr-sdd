---
id: changes/2026-12-20-slice-2-herdr-native-plugin-and-safety/readme
title: "Slice 2: Herdr Native Plugin, Socket Subscriptions & Safety 2.0"
kind: change
status: archived
owns:
  - slice-2-overview
touches_canonical:
  - index
  - plan/roadmap
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - discussion/open-questions
invariants_preserved:
  - zero-external-runtime-dependencies
  - max-350-loc-non-test-files
  - fail-closed-security-boundaries
  - human-only-git-push-and-pr-actions
code_refs:
  - skills/herdr-hud/src/herdr_hud/herdr_client.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - install.sh
updated_at: "2026-12-20"
verified_commit: "4592c4b"
---

# Slice 2: Herdr Native Plugin, Socket Subscriptions & Safety 2.0

[<- Context Index](../../../index.md) | [Spec](spec.md) | [Gates](gates.md) | [Executable Plan](plan.json) | [Report](report.md)

## 1. Objective
Deliver **Slice 2 (P1)** of [roadmap.md](../../../plan/roadmap.md): ship a native Herdr `0.9.5+` plugin (`herdr-plugin.toml`), replace 1 Hz `herdr` CLI subprocess forks with direct Protocol 22 Unix socket transport (`SocketHerdrClient` + `HerdrEventStream`), enforce Pre-Execution Safety 2.0 (`PreToolUse` hooks + OS sandboxing), add `fcntl.flock`-guarded `.orchestrator/events.jsonl` concurrency safety, ship `herdr-sdd-doctor` across all 24 Herdr harnesses, split `skills/herdr-orchestrate/SKILL.md` below Antigravity's 24 KB limit, and resolve all 7 follow-up items (5 Minors + 2 Nits) from [Slice 1 `u07` report](../2026-12-20-slice-1-stabilization-and-ci/report.md).

## 2. Stage 0 Spikes & Pre-Flight Review
- **Spikes `T1`–`T3`:** Completed live against Herdr `0.9.5` (Protocol 22), `bwrap`, and Antigravity CLI hook specs; recorded in [open-questions.md](../../../discussion/open-questions.md).
- **Cross-Tab EGM Review:** Completed 9-reviewer audit (`.orchestrator/egm/slice-2-spec-review.md`); all 7 Blockers, 8 Majors, and 4 Nits resolved in `spec.md`, `gates.md`, and `plan.json` prior to Wave 1.

## 3. Execution Waves
- **Wave 1 (Parallel `write`, disjoint `ownedPaths`):** `u01` (`herdr-hud` socket transport, event stream, hunk-aware diff filter), `u02` (`herdr-orchestrate` `events.jsonl`, `PreToolUse` hooks, OS sandbox, worktrees, `branch_guard` hardening), `u03` (`interactive-architecture-guide` parser/SVG hardening + Node `engines` parity), `u04` (native `herdr-plugin.toml`, `plugin/`, 24-harness `doctor`).
- **Wave 2 (`write`):** `u05` (`SKILL.md` `< 24 KB` split, `install.sh` plugin/doctor upgrade, CI, 10-source version parity, README & Russian handbook sync).
- **Wave 3 (Parallel `readonly`):** `u06` (`qa` full matrix + live Gate `G2`), `u07` (`rev` adversarial security, architecture, and LOC review).
- **Wave 4 (`write`, `allowImmutableEdits: true`):** `u08` (`docs:fold` canonical context consolidation + archiving).

## 4. Out of Scope & Do Not Touch
- Slice 3 OTel/FinOps collector, cross-provider `429` failover, and Jujutsu (`jj`) `VcsAdapter`.
- Slice 4 thin MCP server, MCP Apps, `ELK.js` layout, and `herdr --machine` remote workers.
- Client-specific `herdr-app` JS widgets (excluded per Q1 in [open-questions.md](../../../discussion/open-questions.md)).
- Any third-party `pip`/`npm` runtime dependency or unapproved `git push`.

## 5. Fold-In Checklist
- [x] All Wave 1–3 units merged/passed with 0 Blockers and 0 Majors.
- [x] Canonical docs in `touches_canonical` updated with Slice 2 facts and `verified_commit`.
- [x] `AGENTS.md` (`<= 60` LOC) updated with Slice 2 verification commands.
- [x] Change pack archived to `context/changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/` with `status: archived`.
- [x] `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict` passes with 0 errors and 0 warnings.
