---
id: "changes/2026-12-21-worker-lifecycle-and-oom-guard/report"
title: "Completion Report: Worker Lifecycle Control, Slot Pool & OOM Guard"
kind: change
status: completed
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - discussion/open-questions
updated_at: "2026-12-21"
verified_commit: "fff6eb3"
---

# Completion Report: Worker Lifecycle Control, Slot Pool & OOM Guard

[<- Change Overview](README.md) · [Spec](spec.md) · [Gates](gates.md) · [Executable Plan](plan.json)

- **Status:** `completed` (folded into canonical `context/` and archived)
- **Verified Commit:** `fff6eb3` (`097d594..fff6eb3` on `main`, sole author, not pushed)
- **QA Verdict (`u04`):** `PASS` (`323/323` automated tests, lint/LOC/`EXE` clean, all 4 live `G5` gates passed)
- **Review Verdict (`u05`):** `PASS` after 3 frontier review rounds (`0` new findings, `0` regressions)

## 1. Delivered Commits

| Unit | Commit | Scope Summary |
|---|---|---|
| Stage 0 | `097d594` | Tier M change pack (`README.md`, `spec.md`, `gates.md`, `plan.json`) for worker lifecycle control, reusable slot pool & OOM guard |
| `u01` | `e65a981` | `skills/herdr-orchestrate/**` — `capacity_guard.py` (`298` LOC), `capacity_probes.py` (`281` LOC), `capacity_slots.py` (`274` LOC), `orch-guard.py` (`348` LOC), `model-routing.json` `capacityDefaults`, `SKILL.md` (`22,160` B) + `references/`. Tests: `78/78` OK |
| `u02` | `fb49b49` | `skills/herdr-hud/**` — `resource_guard.py` (`333` LOC), `watchdog.py` (`348` LOC), `sdd.py` (`344` LOC), `cli.py` (`321` LOC), `config.py` (`302` LOC), `defaults.json` `"resources"`, `SKILL.md` (`20,464` B) + `README.md`. Tests: `97/97` OK |
| `u03` | `fff6eb3` | `skills/repo-context/**` + `plugin/**` + `tests/test_plugin_and_doctor.py` — `rules-plan.mjs` (`230` LOC `<= 249`), `config-loader.mjs` (`118` LOC), `validator-rules.json` (`validWorkerMcpProfiles`), `change-plan.schema.json`, `validator-config.schema.json`, `plugin/resource_audit.py` (`116` LOC), `plugin/doctor.py` (`347` LOC). Tests: `55/55` `validate-context`, `17/17` `plugin`/`doctor` (`51/51` root `tests`), `42/42` `interactive-architecture-guide` |

## 2. Verification & Gate Evidence

- **Automated Suites (`323/323` passed, 0 failures, 0 skips):** `bash -n install.sh`, `shellcheck install.sh`, `ruff check --isolated --target-version py310` (0 errors), `G4-loc` & `EXE001`/`EXE002` clean, root `tests/` (`51/51`), `herdr-hud/tests/` (`97/97`), `herdr-orchestrate/tests/` (`78/78`), `repo-context` (`55/55`), and `interactive-architecture-guide` (`42/42`).
- **Live Gates (`G5` passed, 4/4):** raw evidence stored under `.evidence/2026-12-21-worker-lifecycle-and-oom-guard/` (secret-checked clean):
  - `g5-capacity.txt`: `check-capacity` overflow (`WORKER_LIMIT_EXCEEDED` / `SLOTS_EXHAUSTED`), `claim-slot` / `release-slot`, transitive role-independence enforcement, fail-closed `RETARGET_NOT_FOUND`, and `--skip-capacity-check` `CAPACITY_OVERRIDE` audit logging.
  - `g5-reaper.txt`: `herdr-hud watch --once` 6-predicate auto-reaper closing only expired idle `merged` workers while preserving Lead/HUD/working/unmapped/busy panes, workspace containment, duplicate-`pid` guard, unit-flip grace reset, and zero `args` leakage.
  - `g5-doctor.txt`: `plugin/doctor.py --json` (`ok: true`, live `memAvailableMb: 1320`, `recommendedMaxWorkers: 1` on 7.8 GiB host, standardized `"proc_meminfo"` source tag) plus `check-capacity --help` and `herdr-hud watch --help` (`--no-reap`, `--reap-merged-after-sec`).
  - `g5-spike-t6.txt`: Stage 0 Spike `T6` confirmed `agy --settings` accepts `settings.json` keys only (`colorScheme`, `model`, `permissions`, `statusLine`, `trustedWorkspaces`), while `mcpServers` lives outside `settings.json` in global `mcp_config.json` with no non-persistent per-session MCP disable key. Triggered pre-approved fallback: `capacity_guard.py` emits an advisory warning when `workerMcpProfile == "minimal"` and relies on hard Layers 1–3.

## 3. Frontier Review Closure (`u05`)

- **Round 1:** Caught `B-01` (unbound `slots[*].paneId`), `M-01` (unaudited `--retarget` / `--skip-capacity-check`), `M-02` (role-independence fail-open + `slotWeight`/in-flight over-admission), `M-03` (reaper workspace containment, duplicate `pid` guard, unit-mapping-flip grace reset), plus `m-01`–`m-03` and `N-01`–`N-02`.
- **Round 2:** Verified `8/9` fixed (`u02` + `u03` `PASS`) and caught residual `M-01` (`--skip-capacity-check` forcing `eff_offline=True` on reuse + `audited_unit_slot` missing worktree match).
- **Round 3:** Verified rework -> **`PASS`** (`0` new findings, `0` regressions). Note `N-03` resolved during `u06` fold by registering all 5 new source modules in canonical `code_refs`.

## 4. Folded Canonical Docs

- Folded into: `AGENTS.md`, `context/index.md`, `context/architecture/architecture.md`, `context/architecture/data-contracts.md`, `context/architecture/guardrails-and-nfr.md`, `context/architecture/conventions.md`, `context/discussion/open-questions.md`, `context/plan/roadmap.md`, `context/architecture/stack-decision.md`, and `context/overview/glossary.md` (all refreshed to `verified_commit: "fff6eb3"` and `updated_at: "2026-12-21"`).
