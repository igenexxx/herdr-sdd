---
id: "changes/2026-12-20-slice-1-stabilization-and-ci/report"
title: "Completion Report: Slice 1 — Stabilization, Bugfixes, Hardened Validators & CI"
kind: change
status: completed
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - plan/roadmap
updated_at: "2026-12-20"
verified_commit: "22a8e71"
---

# Completion Report: Slice 1 — Stabilization, Bugfixes, Hardened Validators & CI

[<- Change Overview](README.md) · [Spec](spec.md) · [Gates](gates.md) · [Plan](plan.json)

- **Status:** `completed` (folded into canonical `context/` and archived)
- **Verified Commit:** `22a8e71` (`26ce994..22a8e71`, 5 implementation commits across `u01`–`u05`)
- **QA Verdict (`u06`):** `PASS` (`116/116` automated tests + live gates `G1`–`G4`)
- **Review Verdict (`u07`):** `PASS` (`0` Blocker, `0` Major, `5` Minor follow-ups tracked in Slice 2)

## 1. Delivered Commits

| Unit | Commit | Scope Summary |
|---|---|---|
| `u01` | `43e884f` | `herdr-hud`: CLI `--help` audit & smoke tests, `__version__ = "1.0.0"`, SDD `[role·<short-model>]` / `[role·<modelTier>]` badges, fail-closed `lead_is_wakeable` (`bg_shells`/`subagent_count`), `max_quota_cooldown_sec: 21600`, `billing_blocked` state, relative duration parsing, diff-line ignore |
| `u02` | `074cdb8` | `herdr-orchestrate`: `harness_probe.py` (`cursor-agent`/`cursor` IDE rejection, `copilot` flags, `opencode models` + `run --help`), dynamic `@tier:<tier>` tokens in `model-routing.json` + `model_router.py`, extracted `branch_guard.py`, `allowImmutableEdits` hydration, hardened `TEST_SKIP_INJECTED` / `LINT_SUPPRESSION_INJECTED` / `TEST_DELETED` |
| `u03` | `608786f` | `repo-context`: memoized exact `{**, **/, *, ?}` NFA glob intersection (`glob-overlap.mjs`), `allowLintSuppressions`/`allowTestDeletions` in `change-plan.schema.json` + `rules-plan.mjs`, expanded `codeDirectoryNames`, hardened `frontmatter.mjs` |
| `u04` | `7aeab3e` | `interactive-architecture-guide`: removed `node:vm`, added `<script type="application/json" id="guide-data">` parser with raw `</script` rejection & fail-closed `GDE-005`, extracted `path-extractor.mjs`, generalized `iacOrConfigCode` (with `cdkCode` alias), updated `GDE-003` portability rationale |
| `u05` | `22a8e71` | Infra/Packaging: `.github/workflows/ci.yml` (`ubuntu-latest` + `macos-latest`, Python `3.10`/`3.13`, Node `20`/`22`), `agentskills.io` frontmatter + `tests/test_skill_frontmatter.py`, shared 9-harness `HARNESS_SKILL_MAP` in `install.sh`, scoped `rules/AGENTS.md`, synced `docs/herdr-sdd-guide.md` |

## 2. Verification & Gate Evidence

- **Automated Suites (`116/116` passed):** `bash -n install.sh`, `shellcheck install.sh`, `ruff check`, `tests` (`10`), `herdr-hud/tests` (`43`), `herdr-orchestrate/tests` (`17`), `validate-context.test.mjs` (`31`), `validate-guide.test.mjs` (`15`).
- **Live Gates (`G1`–`G4` passed):** raw evidence stored under `.evidence/2026-12-20-slice-1-stabilization-and-ci/` (`g1-probe.json`, `g2-help.txt`, `g3-guide.txt`, `g4-context.json`).
- **Guardrails Verified:** zero external `pip`/`npm` runtime deps, zero LOC ceiling violations (`<= 350` repo-wide, `<= 250` for `repo-context/scripts/**`, `<= 220` for `repo-context/SKILL.md`, `<= 60` for `AGENTS.md`), zero secrets or machine-local paths (`CTX-005`).

## 3. Folded Canonical Docs & Slice 2 Follow-Ups

- Folded into: `architecture/architecture.md`, `architecture/data-contracts.md`, `architecture/guardrails-and-nfr.md`, `architecture/conventions.md`, `plan/roadmap.md`, `context/index.md`, and `AGENTS.md`.
- **Tracked Slice 2 Minor Hardening (`u07`):** (1) `parser.mjs` `(?=\s)` linear regex + `<!--` rejection + `entryDir` containment + `//` URL check in `rules.mjs`; (2) `single-file-starter.html` `Number(...)` SVG coordinate coercion; (3) `branch_guard.py` fail-closed `--plan`/`--unit`/`readonly` enforcement + hunk-aware `+++` diff parsing; (4) `watchdog.py` hunk-scoped diff suppression.

## 4. Residual Risks

- Five `herdr-hud` modules (`lifecycle.py`, `sdd.py`, `pulse.py`, `watchdog.py`, `runner.py`) sit at `329`–`345` LOC; Slice 2 work must extract submodules rather than appending in place.
- `billing_blocked` intentionally stays non-wakeable until terminal completion or operator HUD reset after replenishing credits.
- `.github/workflows/ci.yml` was verified locally on Linux; `macos-latest` runner execution will occur on first push/PR to GitHub.
