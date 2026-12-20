---
id: "changes/2026-12-20-slice-1-stabilization-and-ci/gates"
title: "Gates: Slice 1 — Stabilization, Bugfixes, Hardened Validators & CI"
kind: change
status: completed
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - plan/roadmap
code_refs:
  - tests/test_install.py
  - skills/herdr-hud/tests/test_watchdog_and_sdd.py
  - skills/herdr-orchestrate/tests/test_orch_guard.py
  - skills/repo-context/scripts/validate-context.test.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.test.mjs
updated_at: "2026-12-20"
verified_commit: "22a8e71"
---

# Implementation Tasks & Acceptance Gates: Slice 1

[<- Change Overview](README.md) · [Spec](spec.md) · [Plan](plan.json)

## 1. Atomic Implementation Tasks

- [x] **T1 (`u01`):** Audit `skills/herdr-hud/src/herdr_hud/cli.py` help strings (keeping `70%%`), bump `herdr_hud/__init__.py` to `"1.0.0"`, fix `ruff` `E402` in `test_watchdog_and_sdd.py`, and add `tests/test_cli_help.py` covering root + all 7 subcommands.
- [x] **T2 (`u01`):** Render `[role·<short-model>]` / `[role·<modelTier>]` badges in `skills/herdr-hud/src/herdr_hud/sdd.py` (keeping `<= 350` LOC) with unit tests.
- [x] **T3 (`u01`):** Harden `skills/herdr-hud/src/herdr_hud/watchdog.py` (`lead_is_wakeable` fail-closed `pane_read_detection` check for `bg_shells`/`subagent_count`, `max_quota_cooldown_sec: 21600`, `billing_blocked` state, relative duration parsing, diff-line ignore) + update `defaults.json`, `config.py`, and test fakes (`FakeWatchHerdr`, `FakeHerdrPort`).
- [x] **T4 (`u02`):** Fix `skills/herdr-orchestrate/scripts/harness_probe.py` (reject `cursor` IDE `-m --merge`, `binaryCandidates: ["cursor-agent", "cursor"]`, `["--allow-all", "--no-ask-user"]` precedence, `models` subcommand indentation check, `opencode models` + `opencode run --help` fallback) with adversarial fixture tests.
- [x] **T5 (`u02`):** Replace hardcoded `gemini-4-*` model literals in `skills/herdr-orchestrate/config/model-routing.json` `subagentPolicy` with dynamic `@tier:<tier>` tokens resolved in `model_router.py` (with offline fallback).
- [x] **T6 (`u02`):** Extract `skills/herdr-orchestrate/scripts/branch_guard.py`, deduplicate `_write_json_atomic`, add `"allowImmutableEdits"` to `_PLAN_UNIT_KEYS`, harden `TEST_SKIP_INJECTED` / `LINT_SUPPRESSION_INJECTED` / `TEST_DELETED` checks, fix `ruff` `E402`/`E731`, and add `--help` smoke tests for all 5 subcommands.
- [x] **T7 (`u03`):** Update `change-plan.schema.json` + `rules-plan.mjs` for `allowLintSuppressions`/`allowTestDeletions`, implement exact memoized `{**, **/, *, ?}` `globsOverlap`, expand `codeDirectoryNames` in `skills/repo-context/config/validator-rules.json`, harden `frontmatter.mjs` (hyphenated keys + quoted commas), and pass all `validate-context.test.mjs` self-guardrails (`<= 250` LOC).
- [x] **T8 (`u04`):** Remove `node:vm` from `skills/interactive-architecture-guide/scripts/lib/parser.mjs` in favor of `<script type="application/json" id="guide-data">` (excluded from executable `inlineScripts`, fail-closed `GDE-005`, normalized keys), update `single-file-starter.html` and `references/architecture-and-animation-spec.md`, generalize `extractRepoPaths` and `iacOrConfigCode` (with `cdkCode` alias) in `rules.mjs` & `validator-rules.json`, and add unit tests.
- [x] **T9 (`u05`):** Refine `rules/AGENTS.md` (mutating/multi-step default; exempt read-only research, Q&A, trivial single-file edits, standalone `/egm:*`), add `agentskills.io` frontmatter (`license`, `compatibility`, `metadata`) across all 4 `SKILL.md` files, update `interactive-architecture-guide/SKILL.md` and `docs/herdr-sdd-guide.md`, and add `tests/test_skill_frontmatter.py`.
- [x] **T10 (`u05`):** Update `install.sh` with a single shared 9-harness `<detect_dir>:<skills_dir>` table for `install_links()` and `do_uninstall()` (`BASE_TOOLS`-safe) + update `tests/test_install.py`.
- [x] **T11 (`u05`):** Add `.github/workflows/ci.yml` running `ubuntu-latest` + `macos-latest`, Python `3.10`/`3.13`, Node `20`/`22`, `shellcheck`, `ruff check`, all 5 test suites, `--help` smoke tests, and `validate-context --strict`.
- [x] **T12 (`u08`):** Run `repo-context verify` -> `fold` after `u06` (QA) and `u07` (Review) pass; archive Slice 1 and update canonical `code_refs` / `verified_commit`.

## 2. Automated Verification

- [x] `bash -n install.sh`
- [x] `python3 -m unittest discover -s tests -v`
- [x] `(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)`
- [x] `python3 -m unittest discover -s skills/herdr-orchestrate/tests -v`
- [x] `node --test skills/repo-context/scripts/validate-context.test.mjs`
- [x] `node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs`
- [x] `node skills/interactive-architecture-guide/scripts/validate-guide.mjs --entry skills/interactive-architecture-guide/templates/single-file-starter.html`
- [x] `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict`

## 3. Live / End-to-End Gates

| Gate | Command / Procedure | Expected Result | Evidence Path (`.evidence/`) |
|---|---|---|---|
| G1 | `python3 skills/herdr-orchestrate/scripts/orch-guard.py probe-harness --all-installed` | `cursor` IDE binary is `usable: false` (no `modelFlag: "-m"`); `copilot` includes `["--allow-all", "--no-ask-user"]`; `agy` resolves `@tier:*` dynamically | `.evidence/2026-12-20-slice-1-stabilization-and-ci/g1-probe.json` |
| G2 | Run `--help` across root + all subcommands of `herdr-hud` and `orch-guard.py` | Exit code `0` for every command and subcommand | `.evidence/2026-12-20-slice-1-stabilization-and-ci/g2-help.txt` |
| G3 | `node skills/interactive-architecture-guide/scripts/validate-guide.mjs --entry skills/interactive-architecture-guide/templates/single-file-starter.html` | Passes with 0 errors and 0 warnings; zero `node:vm` import in `parser.mjs` | `.evidence/2026-12-20-slice-1-stabilization-and-ci/g3-guide.txt` |
| G4 | `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict` | Exit code `0` (0 errors, 0 warnings) with `hasCode: true` detected on `herdr-sdd` | `.evidence/2026-12-20-slice-1-stabilization-and-ci/g4-context.json` |
