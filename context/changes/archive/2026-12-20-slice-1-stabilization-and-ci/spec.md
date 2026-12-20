---
id: "changes/2026-12-20-slice-1-stabilization-and-ci/spec"
title: "Spec: Slice 1 — Stabilization, Bugfixes, Hardened Validators & CI"
kind: change
status: completed
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - plan/roadmap
code_refs:
  - skills/herdr-hud/src/herdr_hud/__init__.py
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-hud/src/herdr_hud/config.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/config/defaults.json
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/herdr-orchestrate/scripts/model_router.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/repo-context/config/validator-rules.json
  - skills/repo-context/schemas/change-plan.schema.json
  - skills/repo-context/scripts/lib/rules-plan.mjs
  - skills/repo-context/scripts/lib/frontmatter.mjs
  - skills/interactive-architecture-guide/config/validator-rules.json
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - skills/interactive-architecture-guide/scripts/lib/rules.mjs
  - skills/interactive-architecture-guide/templates/single-file-starter.html
  - skills/interactive-architecture-guide/references/architecture-and-animation-spec.md
  - skills/herdr-hud/SKILL.md
  - skills/herdr-orchestrate/SKILL.md
  - skills/repo-context/SKILL.md
  - skills/interactive-architecture-guide/SKILL.md
  - rules/AGENTS.md
  - install.sh
  - docs/herdr-sdd-guide.md
updated_at: "2026-12-20"
verified_commit: "22a8e71"
---

# Technical Spec: Slice 1 — Stabilization, Bugfixes, Hardened Validators & CI

[<- Change Overview](README.md) · [Gates](gates.md) · [Plan](plan.json)

> **System Context:** Grounded in [architecture.md](../../../architecture/architecture.md), [data-contracts.md](../../../architecture/data-contracts.md), [guardrails-and-nfr.md](../../../architecture/guardrails-and-nfr.md), and [conventions.md](../../../architecture/conventions.md). All non-test files MUST stay `<= 350` LOC (`<= 250` LOC for `skills/repo-context/scripts/**`, `<= 220` LOC for `skills/repo-context/SKILL.md`, banning `switch(`, `else if`, and `let <var> = false|true` in `skills/repo-context/scripts/**`).

## 1. Requirement & Contract Deltas

### ADDED
- **CLI `--help` Smoke Tests (`u01`, `u02`):** Automated tests MUST invoke `--help` on the root parser and all 7 `herdr-hud` subcommands (`start`, `update`, `status`, `stop`, `run`, `setup-sidebar`, `watch`) plus all 5 `orch-guard.py` subcommands (`hydrate`, `resolve-models`, `probe-harness`, `verify-branch`, `handoff`) and assert exit code `0`.
- **Extracted Branch Guard Module (`u02`):** `skills/herdr-orchestrate/scripts/branch_guard.py` MUST hold `verify_branch`, glob matching, and anti-reward-hacking helpers so `orch-guard.py` stays well below `350` LOC (also importing `_write_json_atomic` from `harness_probe.py`), while `orch-guard.py` re-exports `verify_branch`, `matches_any_glob`, and `SKIP_TOKENS` for existing test callers.
- **Safe JSON Data Island (`u04`):** `skills/interactive-architecture-guide/templates/single-file-starter.html` MUST store graph data (`nodes`, `edges`, `scenarios`) inside `<script type="application/json" id="guide-data">`, and `skills/interactive-architecture-guide/scripts/lib/parser.mjs` MUST parse `#guide-data` via `JSON.parse()` while rejecting raw `</script` sequences inside JSON strings.
- **Skill Frontmatter & Manifest Version Validator (`u05`):** `tests/test_skill_frontmatter.py` MUST validate all 4 `skills/*/SKILL.md` files against `agentskills.io` limits (`name <= 64` lowercase-hyphen matching directory, `description <= 1024` supporting `>-` folded scalars, `license`, `compatibility <= 500`, `metadata` string key-values with `author: "igenexxx"` and `version: "1.0.0"`) and verify version `"1.0.0"` parity across `plugin.json`, `.claude-plugin/{plugin,marketplace}.json`, `.codex-plugin/plugin.json`, and `skills/herdr-hud/src/herdr_hud/__init__.py`.
- **GitHub Actions CI Matrix (`u05`):** `.github/workflows/ci.yml` MUST run on `ubuntu-latest` and `macos-latest` across Python (`3.10`, `3.13`) and Node.js (`20`, `22`), executing `bash -n install.sh`, `shellcheck install.sh`, `ruff check skills/herdr-hud skills/herdr-orchestrate tests`, all 5 test suites (`tests`, `skills/herdr-hud/tests`, `skills/herdr-orchestrate/tests`, `validate-context.test.mjs`, `validate-guide.test.mjs`), CLI `--help` smoke tests, and `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict`.

### MODIFIED
- **HUD CLI Help Audit & Version Sync (`u01`):** `skills/herdr-hud/src/herdr_hud/cli.py` MUST preserve the `'14/20 70%%'` escape and audit all remaining `help=` strings; `skills/herdr-hud/src/herdr_hud/__init__.py` MUST bump `__version__` from `"0.1.0"` to `"1.0.0"`; `u01` tests MUST fix existing `ruff` `E402` warnings in `skills/herdr-hud/tests/test_watchdog_and_sdd.py`.
- **SDD Unit Model/Tier Badge (`u01`):** `skills/herdr-hud/src/herdr_hud/sdd.py` `_format_unit_row` MUST render `[role·<short-model>]` when `model` is set, `[role·<modelTier>]` when `modelTier` is set, or `[role]` otherwise. `<short-model>` MUST strip leading `<provider>/` prefixes, trailing `-YYYYMMDD` date tags, and leading `^(?:claude|gemini)-`, truncating to `<= 18` chars via a `<= 12`-line helper keeping `sdd.py <= 350` LOC.
- **Background-Safe Watchdog Wakeup & Quota Parsing (`u01`):**
  - `skills/herdr-hud/src/herdr_hud/watchdog.py` `lead_is_wakeable` MUST call `herdr.pane_read_detection(lead_pane_id, lines=25)` and `parse_pane_detection`, returning `False` (fail-closed on read error) whenever `bg_shells > 0` or `subagent_count > 0` so `_lead_idle_since` never arms while background agents/shells run. Update `FakeWatchHerdr` and `FakeHerdrPort` test doubles with `pane_read_detection`.
  - `skills/herdr-hud/config/defaults.json` and `WatchdogConfig` MUST add `max_quota_cooldown_sec: 21600` (6h), expand `quota_patterns` with `resource_exhausted`, `5-hour limit`, `retry-after`, `hit your limit`, `status: 429`, and add `billing_patterns: ["credit balance", "insufficient_quota", "billing hard limit"]`.
  - `_match_quota_hit` MUST ignore unified-diff `+`/`-` lines; billing hits MUST emit non-wakeable `status: "billing_blocked"` without a retry loop; recoverable quota hits MUST parse relative durations (`retry in [[Nh][Nm][Ns]]`, `retry-after: <N>`) clamped to `[30, max_quota_cooldown_sec]`, defaulting to `quota_cooldown_sec` (`1800`) when unparsed.
- **Harness CLI Probing & Dynamic Subagent Policy (`u02`):**
  - `skills/herdr-orchestrate/scripts/harness_probe.py` MUST require short flags like `-m` to appear in an option line whose description/metavar indicates model selection (never matching `cursor` IDE's `-m --merge <path1> <path2> <base> <result>`), support `binaryCandidates: ["cursor-agent", "cursor"]` in both `discover_installed_kinds` and `probe_harness_capabilities` (marking IDE-only `cursor` with `--merge`/`--list-extensions` as `usable: false` with a deterministic warning), and require `models` subcommand detection to match an indented command entry rather than wrapped option prose.
  - `skills/herdr-orchestrate/config/model-routing.json` MUST list `["--allow-all", "--no-ask-user"]` before `["--allow-all"]` in `autoApproveProbeOrder`, probe `opencode` via `opencode models` (stripping ANSI/header lines) and `opencode run --help` fallback when root `--help` omits `-m`/`--model` flags, and replace `gemini-4-*` literals in `harnesses.agy.subagentPolicy` with `@tier:<tier>` tokens (`frontier`: `swarmWorker: "@tier:paired"`, `swarmVerifier: "@tier:frontier"`; `paired`: `swarmWorker: "@tier:paired"`, `swarmVerifier: "@tier:frontier"`; `balanced`: `swarmWorker: "@tier:balanced"`, `swarmVerifier: "@tier:paired"`; `fast`: `swarmWorker: "@tier:fast"`, `swarmVerifier: "@tier:balanced"`).
  - `skills/herdr-orchestrate/scripts/model_router.py` MUST resolve `@tier:<tier>` tokens to the top-ranked non-blocked model in `classifiedTiers[tier]` (falling back to the symbolic `tier` name when `classifiedTiers` is empty). Fix `ruff` `E402`/`E731` in `orch-guard.py` and `test_orch_guard.py`.
- **Hydration & Branch Anti-Reward-Hacking (`u02`, `u03`):**
  - `orch-guard.py` `_PLAN_UNIT_KEYS` MUST include `"allowImmutableEdits"` so `.orchestrator/state.json` preserves immutable-edit authorization.
  - `branch_guard.py` MUST classify code test files strictly by code extensions (`.py`, `.js`, `.mjs`, `.cjs`, `.ts`, `.tsx`, `.go`, `.rs`) combined with test filename affixes (`test_*`, `*_test.*`, `*.test.*`, `*.spec.*`) or path segments (`tests`, `__tests__`, `test`, `e2e`) — never matching Markdown like `spec.md`.
  - `TEST_SKIP_INJECTED` MUST match boundary-anchored skip/focus patterns (`\b(?:it|describe|test)\.skip\(`, `\b(?:xit|xdescribe|xtest)\(`, `\b(?:it|describe|test)\.only\(`, `\btest\.fixme\(`, `\bt\.Skip(?:f|Now)?\(`, `@unittest\.skip(?:If|Unless)?\b`, `@pytest\.mark\.skip\b`, `\bpytest\.skip\(`, `#\[ignore\]`) on added lines in code test files (ignoring test-fixture string literals in `test_orch_guard.py` only when explicitly testing guard behavior, or matching anchored non-quoted statements).
  - `LINT_SUPPRESSION_INJECTED` MUST check added comment-prefixed suppressions (`(?://|#|/\*)\s*(?:eslint-disable|noqa|nolint|@ts-ignore|@ts-nocheck)`) strictly on non-test, non-doc source files (skipped when `plan.allowLintSuppressions` is `true`).
  - `TEST_DELETED` MUST count net branch-wide delta of start-of-line test declarations (`^\s*(?:async\s+)?def\s+test_`, `^\s*func\s+Test[A-Z_]`, `^\s*(?:it|test)\s*\(`) across all modified/added/deleted code test files and emit `TEST_DELETED` when net count decreases (skipped when `plan.allowTestDeletions` is `true`).
  - `skills/repo-context/schemas/change-plan.schema.json` and `skills/repo-context/scripts/lib/rules-plan.mjs` (`CTX-016`) MUST declare and validate optional boolean keys `allowLintSuppressions` and `allowTestDeletions`.
- **Exact Glob Overlap, Code Detection & Frontmatter (`u03`):**
  - `skills/repo-context/scripts/lib/rules-plan.mjs` and `branch_guard.py` MUST align `ownedPaths` glob operators strictly to `{**, **/, *, ?}` (treating `[` literally). `globsOverlap(patA, patB)` MUST implement memoized exact segment + intra-segment intersection so `src/*.ts` vs `src/*.css`, `src/*/auth/**` vs `src/*/billing/**`, and `src/**/auth/*.ts` vs `src/**/billing/*.css` return `false`, while `src/**/auth/**` vs `src/**/billing/**` (intersecting at `src/auth/billing/index.ts`), `src/**` vs `src/api/**`, and `src/*.ts` vs `src/a.ts` return `true`.
  - `skills/repo-context/config/validator-rules.json` `codeDirectoryNames` MUST include `skills`, `internal`, `pkg`, `services`, `apps`, `plugins`, `api`, `web`.
  - `skills/repo-context/scripts/lib/frontmatter.mjs` MUST support hyphenated keys (`[A-Za-z0-9_-]+`) and quoted strings containing commas inside inline arrays while preserving empty-value keys as `[]` for flat `context/` YAML.
- **Guide Parser, Path Extractor & Generic IaC Field (`u04`):**
  - `skills/interactive-architecture-guide/scripts/lib/parser.mjs` MUST exclude `<script type="application/json">` blocks from executable `inlineScripts` (preventing `new Function()` syntax errors and `GDE-003` `fetch(` false positives), extract `#guide-data` via `JSON.parse()`, fail closed under `GDE-005` with a `#guide-data` migration message when `#guide-data` is absent, and normalize keys (`nodes ?? NODES`, `edges ?? EDGES`, `scenarios ?? SCENARIOS`).
  - `skills/interactive-architecture-guide/scripts/lib/rules.mjs` `extractRepoPaths(text, repoRoot)` MUST scan whitespace/punctuation-delimited path tokens matching repo-relative paths (including dot-directories like `.github/workflows/ci.yml`, root files like `install.sh`, and non-existent top-level folders like `backend/auth.py` so `GDE-006` catches hallucinations) while ignoring URLs (`://`), MIME tokens (`application/json`, `text/html`), wildcards, and `.git`/`node_modules`/`.orchestrator`/`.evidence`.
  - `skills/interactive-architecture-guide/config/validator-rules.json`, `rules.mjs`, `single-file-starter.html`, and `references/architecture-and-animation-spec.md` MUST accept `iacOrConfigCode` as canonical (with legacy `cdkCode` fallback alias in `GDE-005`, `GDE-006`, and starter template) and update `GDE-003` `html-in-canvas` error messaging to cross-browser (Safari/Firefox) and offline `file://` portability.
- **Workflow Rule, Skill Metadata & Installer (`u05`):**
  - `rules/AGENTS.md` MUST scope default `herdr-orchestrate` activation to mutating features, multi-file bugfixes, refactors, migrations, and multi-step deliveries, explicitly exempting pure read-only research, Q&A, trivial single-file edits, and standalone `/egm:*` reviews unless parallel tabs are requested.
  - All 4 `skills/*/SKILL.md` files MUST add `license: MIT`, `compatibility`, and `metadata` (`author: "igenexxx"`, `version: "1.0.0"`), and `skills/interactive-architecture-guide/SKILL.md` MUST document `#guide-data`, `iacOrConfigCode`, and updated `GDE-003` rationale.
  - `install.sh` MUST use one shared 9-harness `<detect_dir>:<skills_dir>` table (`claude`, `gemini`, `codex`, `copilot`, `cursor`, `opencode`, `hermes`, `kiro`, `pi`) in both `install_links()` and `do_uninstall()` using POSIX builtins/`grep` only (`test_install.py` `BASE_TOOLS` compatible), while keeping idempotent `herdr integration install <kind>` (deferring `herdr integration status` version-drift inspection to Slice 2 `herdr-sdd doctor`).
  - `docs/herdr-sdd-guide.md` MUST sync updated `verify-branch` codes, `#guide-data`, and `rules/AGENTS.md` trigger behavior.

### REMOVED
- **`node:vm` Execution (`u04`):** `skills/interactive-architecture-guide/scripts/lib/parser.mjs` MUST remove `import vm from 'node:vm'` and `vm.runInNewContext()`.
- **Hardcoded `gemini-4-*` Model Literals (`u02`):** `skills/herdr-orchestrate/config/model-routing.json` MUST remove literal `gemini-4-*` strings from `harnesses.agy.subagentPolicy`.

## 2. Unit Ownership & File Operations

| Unit | Mode / Role | Owned Paths (`Create` / `Modify`) |
|---|---|---|
| **`u01`** | `write` / `dev-back` | Modify `skills/herdr-hud/src/herdr_hud/{__init__,cli,config,sdd,watchdog}.py`, `skills/herdr-hud/config/defaults.json`, `skills/herdr-hud/tests/{test_lifecycle,test_watchdog_and_sdd}.py`; Create `skills/herdr-hud/tests/test_cli_help.py` |
| **`u02`** | `write` / `dev-back` | Create `skills/herdr-orchestrate/scripts/branch_guard.py`; Modify `skills/herdr-orchestrate/scripts/{harness_probe,model_router,orch-guard}.py`, `skills/herdr-orchestrate/config/model-routing.json`, `skills/herdr-orchestrate/tests/test_orch_guard.py` |
| **`u03`** | `write` / `dev-back` | Modify `skills/repo-context/config/validator-rules.json`, `skills/repo-context/schemas/change-plan.schema.json`, `skills/repo-context/scripts/lib/{rules-plan,frontmatter}.mjs`, `skills/repo-context/scripts/validate-context.test.mjs` |
| **`u04`** | `write` / `dev-front` | Modify `skills/interactive-architecture-guide/config/validator-rules.json`, `skills/interactive-architecture-guide/scripts/lib/{parser,rules}.mjs`, `skills/interactive-architecture-guide/templates/single-file-starter.html`, `skills/interactive-architecture-guide/references/architecture-and-animation-spec.md`, `skills/interactive-architecture-guide/scripts/validate-guide.test.mjs` |
| **`u05`** | `write` / `dev-infra` | Create `.github/workflows/ci.yml`, `tests/test_skill_frontmatter.py`; Modify `rules/AGENTS.md`, `install.sh`, `tests/test_install.py`, `docs/herdr-sdd-guide.md`, `skills/{herdr-hud,herdr-orchestrate,repo-context,interactive-architecture-guide}/SKILL.md` |
| **`u06`** | `readonly` / `qa` | Inspect full repo; execute all 5 test suites, `--help` checks, live `probe-harness`, `validate-guide`, `validate-context --strict` |
| **`u07`** | `readonly` / `rev` | Independent security, `<= 350` LOC, zero-dep, and `ruff`/test-quality audit |
| **`u08`** | `write` / `docs` | Modify `AGENTS.md`, `context/**` (`allowImmutableEdits: true`; `repo-context verify` -> `fold`) |

## 3. Alternatives Considered

| Topic | Chosen Design | Rejected Alternative | Rationale |
|---|---|---|---|
| `orch-guard.py` LOC ceiling (`346/350`) | Extract `branch_guard.py` + add `allowLintSuppressions` & `allowTestDeletions` to schema | Drop lint-suppression and test-deletion checks | Retains deterministic anti-reward-hacking coverage while keeping both Python files comfortably under `350` LOC. |
| Legacy guide parsing without `node:vm` | Fail closed under `GDE-005` when `#guide-data` is missing | Ship custom JS-object-literal transpiler | Zero legacy HTML guides exist in the repo; strict JSON avoids parser complexity and injection edge cases. |
| `SKILL.md` YAML validation (`>-` folded scalars) | Dedicated `tests/test_skill_frontmatter.py` (`u05`) | Over-complicate `repo-context/frontmatter.mjs` beyond flat `context/` YAML | Respects `validate-context.test.mjs` `<= 250` LOC and functional-style guardrails. |
| Installer integration version-drift checks | Keep idempotent `herdr integration install <kind>` in Slice 1; defer `status` audit to Slice 2 `doctor` | Parse `herdr integration status` text inside `install.sh` | Avoids duplicating Slice 2 `herdr-sdd doctor` and preserves `test_install.py` `BASE_TOOLS` minimalism. |

## 4. Risks, Constraints & Mitigations

| Risk / Constraint | Mitigation |
|---|---|
| `LINT_SUPPRESSION_INJECTED` or `TEST_SKIP_INJECTED` self-flagging unit tests or docs | Scope `LINT_SUPPRESSION_INJECTED` strictly to comment-prefixed lines in non-test/non-doc source files; scope `TEST_SKIP_INJECTED`/`TEST_DELETED` strictly to code test files with anchored regexes. |
| `ruff check` in Wave 2 failing on Wave 1 files (`E402`, `E731`) | Require `u01` and `u02` to clean existing `E402`/`E731` issues in their owned files before merge. |
| `validate-context.test.mjs` failing on `<= 250` LOC or banned syntax (`switch`, `else if`, `let x = false`) | Keep `rules-plan.mjs` and `frontmatter.mjs` functional and `<= 250` LOC (extract helper module under `skills/repo-context/scripts/lib/` if needed). |
| Watchdog false-positive wakeup on `agy`/`grok` background subagents or billing-exhaustion loop | Fail-closed `pane_read_detection` check inside `lead_is_wakeable` + separate non-wakeable `billing_blocked` state. |

## 5. Security & Guardrail Impact

- **Newly Enforced Controls:** Removes `node:vm` execution surface ([guardrails-and-nfr.md](../../../architecture/guardrails-and-nfr.md) §4), preserves `allowImmutableEdits` hydration (§1), blocks background-active Lead wakeups and billing loops (§5), and adds cross-OS CI + `--help` + `agentskills.io` verification ([conventions.md](../../../architecture/conventions.md) §3–§4).
- **Preserved Invariants:** Zero external `pip`/`npm` runtime dependencies, `<= 350` LOC per non-test file (`<= 250` LOC for `repo-context/scripts/**`), and backward-compatible `cdkCode` + `plan.json` v1.0 support.
