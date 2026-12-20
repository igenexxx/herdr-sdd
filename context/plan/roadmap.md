---
id: plan/roadmap
title: "Herdr SDD Stack — 2026/2027 Evolution Roadmap"
kind: canonical
status: active
owns:
  - delivery-roadmap
  - acceptance-gates
code_refs:
  - README.md
  - install.sh
  - herdr-plugin.toml
  - plugin/doctor.py
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.mjs
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# Herdr SDD Stack — Four-Slice Strategic Roadmap

[<- Context Index](../index.md)

> Execute strictly **Slice-by-Slice**: materialize Slice `K` into `context/changes/<YYYY-MM-DD>-slice-<K>-<slug>/` with `plan.json` (`CTX-016` = 0 errors), review via `egm`, execute via `herdr-orchestrate`, verify & fold, rotate Lead shift, then advance to Slice `K+1`.

## 1. Slice Overview

| Slice | Priority | Theme | Target Scope & Deliverables | Status |
|---|---|---|---|---|
| **Slice 1** | **P0** | Stabilization, Bugfixes, CI & Dogfooding | Fix live probe/watchdog/validator bugs, remove `node:vm`, sync HUD model badges, refine `rules/AGENTS.md`, add `agentskills.io` metadata, add GitHub Actions CI matrix, dogfood `repo-context` | **Completed (Archived)** ([README](../changes/archive/2026-12-20-slice-1-stabilization-and-ci/README.md)) |
| **Slice 2** | **P1** | Herdr Native Plugin, Socket Subscriptions & Safety 2.0 | `herdr-plugin.toml` native plugin, direct `herdr.sock` Protocol 22 event client, `herdr worktree create --trust-repository`, `PreToolUse` hooks + `shell_guard` + OS sandboxing, `events.jsonl` + `flock`, `herdr-sdd-doctor` & 24-harness integrations, `< 24 KB` `SKILL.md` split | **Completed (Archived)** ([README](../changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/README.md)) |
| **Slice 3** | **P2** | OTel FinOps, Multi-Provider Resilience & VCS/SDD Expansion | Local zero-dep `127.0.0.1` OTLP/HTTP JSON collector (`$` cost, cache-hit, budget breaker), cross-provider `429` failover (`agy <-> claude <-> codex`), Jujutsu (`jj`) `VcsAdapter`, Spec Kit / Kiro / Beads interop + `CTX-017` git drift | **Completed (Archived)** ([README](../changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/README.md)) |
| **Slice 4** | **P3** | MCP Platform, MCP Apps & Visual 2.0 | Thin local MCP server (MCP Tasks, Elicitation, MCP Apps for HUD & Architecture Guides), compile-time LikeC4/D2 + `ELK.js` SVG layout, `herdr --machine` remote workers, `agentskills.io` registry release | Planned |

---

## 2. Detailed Slice Breakdown & Acceptance Gates

### Slice 1 (P0): Stabilization, Bugfixes, CI & Dogfooding — Completed
- **Archived Change Pack:** [2026-12-20-slice-1-stabilization-and-ci](../changes/archive/2026-12-20-slice-1-stabilization-and-ci/README.md) ([Completion Report](../changes/archive/2026-12-20-slice-1-stabilization-and-ci/report.md))
- **Key Deliverables:**
  1. `herdr-hud`: audit `cli.py` help strings (keeping `70%%`), sync `__version__` to `"1.0.0"`, add `--help` smoke tests across all subcommands; display `[role·<short-model>]` / `[role·<modelTier>]` badges in `sdd.py`; make `lead_is_wakeable` fail-closed on `bg_shells`/`subagent_count`; add `max_quota_cooldown_sec: 21600`, `billing_blocked`, and relative duration parsing in `watchdog.py`.
  2. `herdr-orchestrate`: fix `harness_probe.py` false `-m` (`--merge`) match on `cursor` IDE binary (`binaryCandidates: ["cursor-agent", "cursor"]`), fix `opencode` and `copilot` (`["--allow-all", "--no-ask-user"]` precedence); replace hardcoded model strings in `model-routing.json` `subagentPolicy` with `@tier:<tier>` tokens; preserve `allowImmutableEdits` in `_PLAN_UNIT_KEYS`; extract `branch_guard.py` and harden `TEST_SKIP_INJECTED` / `LINT_SUPPRESSION_INJECTED` / `TEST_DELETED` checks.
  3. `repo-context`: replace prefix-only `globsOverlap` with exact `{**, **/, *, ?}` glob intersection (fixing `src/*.ts` vs `src/*.css` and `src/*/auth/**` vs `src/*/billing/**`, while catching `src/**/auth/**` vs `src/**/billing/**`); add `allowLintSuppressions`/`allowTestDeletions` to `change-plan.schema.json`; expand `codeDirectoryNames` (`skills`, `internal`, `pkg`, `services`, `apps`, `plugins`, `api`, `web`); harden `frontmatter.mjs` YAML parsing (hyphenated keys, quoted commas).
  4. `interactive-architecture-guide`: eliminate `node:vm` in `parser.mjs` via safe `<script type="application/json" id="guide-data">` data island (fail-closed `GDE-005` when missing); generalize `extractRepoPaths` across arbitrary repository directories; generalize `cdkCode` -> `iacOrConfigCode` (accepting legacy `cdkCode`); refresh `html-in-canvas` rationale for cross-browser/offline portability.
  5. Packaging, Rules & CI: refine `rules/AGENTS.md` to exempt pure read-only research, Q&A, trivial single-file edits, and standalone `/egm:*`; add `agentskills.io` `license`/`compatibility`/`metadata` frontmatter + `tests/test_skill_frontmatter.py`; add shared 9-harness `<detect_dir>:<skills_dir>` table to `install.sh` (deferring `herdr integration status` audit to Slice 2 `doctor`); add `.github/workflows/ci.yml` (`ubuntu-latest` + `macos-latest` matrix).
- **Acceptance Gate G1:** All 5 test suites + `--help` smoke tests + live `orch-guard.py probe-harness --all-installed` (0 false `cursor -m` matches) + `validate-context.mjs --repo . --mode active --strict` pass with 0 errors and 0 warnings.

### Slice 2 (P1): Herdr Native Plugin, Socket Subscriptions & Safety 2.0 — Completed
- **Archived Change Pack:** [2026-12-20-slice-2-herdr-native-plugin-and-safety](../changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/README.md) ([Completion Report](../changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/report.md))
- **Key Deliverables:**
  1. **Native Herdr Plugin & 24-Harness Doctor (`herdr-plugin.toml`, `plugin/`):** Zero-Churn Option A manifest (5 actions, 2 panes, 2 link handlers, 0 warnings under `herdr plugin link .`), `herdr_sdd_plugin.py`, `doctor.py`, `harness_audit.py`, `toml_subset.py` (Python `3.10` fallback), and `herdr-sdd-doctor` auditing 24 harnesses, 18 integrations, 9 skill roots, and 4 safety tiers.
  2. **Direct Protocol 22 Unix Socket Transport (`herdr-hud`):** `socket_client.py` (`SocketHerdrClient`, `st_uid` + 8 MiB cap, `AdaptiveHerdrClient` exponential backoff/fallback), `event_stream.py` (`HerdrEventStream`), `watchdog_filters.py` (3-state diff filter), `--transport` flag, and `sdd.py` `^G\d+-` gate pill strip.
  3. **Pre-Execution Safety 2.0 & Event Log (`herdr-orchestrate`):** `event_log.py` (`fcntl.flock` `.state.lock` + 2-primitive lossless materializer), `pre_tool_guard.py` (`agy`/`claude`/`copilot` dialects) + `shell_guard.py` (closing subshell/`$()`/interpreter/wrapper bypasses), `safety_hooks.py` (0o700 policies + functional `bwrap`/`sandbox-exec` + `init-worktree`), and hardened `branch_guard.py` (`PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, `SYMLINK_ESCAPE`, hunk-aware `+++`/`---`).
  4. **Guide Hardening & Infra Parity:** `interactive-architecture-guide` linear `<script(?=[/\s>])` parser, raw `<!--` rejection, macOS-safe `isInsideDir`, `//` URL/root containment, SVG `num()`/`&#39;`/`getTotalLength()` guards, Node `>=20.0.0` `engines`; `skills/herdr-orchestrate/SKILL.md` split under `24 KB` + 3 `references/`; `install.sh` (`298` LOC, `$HOME`-relative map, `--no-plugin`, `herdr-sdd-doctor` symlink); 10-source `"1.0.0"` parity; CI `ruff --target-version py310` & `G2-loc`.
- **Acceptance Gate G2 (Passed):** `175/175` automated tests, `ruff --target-version py310` & `shellcheck` 0 errors, `LOC_OK`, and all 5 live `G2` gates passed (`G2-socket` 60 socket calls / 0 CLI forks in 119ms, `G2-plugin` 0 warnings, `G2-hooks` 36/36 + 48 bypass vectors, `G2-doctor` 24 harnesses / 18 integrations / live `bwrap`, `G2-agy-skill` 0 size warnings).

### Slice 3 (P2): OTel FinOps, Multi-Provider Resilience & VCS/SDD Expansion — Completed
- **Archived Change Pack:** [2026-12-20-slice-3-otel-finops-failover-and-vcs-interop](../changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/README.md) ([Completion Report](../changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/report.md))
- **Key Deliverables:**
  1. **Zero-Dep Local OTLP/HTTP JSON Collector (`herdr-hud`):** `otlp_collector.py`, `otlp_accumulator.py`, and `finops_view.py` bound strictly to `127.0.0.1` (`/v1/metrics`, `/v1/traces`), writing single-writer `finops.json` and PII-redacted `0o600` rotating `otel-traces.jsonl`; `budgetUsd`/`budget_override_usd` circuit breaker (`⚠ BUDGET`); and watchdog `quota_failover` busy-Lead retry + `jj`/unreadable-VCS fingerprint handling.
  2. **Cross-Provider `429` Quota Failover (`herdr-orchestrate`):** `failover_router.py` with cumulative `blockedKinds[]`, `defaultFallbackKinds` propagation on `hydrate`, unlocked `unit.failover` event logging, and foreign `modelPinned` clearing.
  3. **Pluggable `VcsAdapter` (`git` + Jujutsu `jj`) & Safety 2.0 `jj` Guards:** `vcs_adapter.py` (`GitVcsAdapter`, `JjVcsAdapter`), workspace-isolated default `vcs-rollback` (guarded revset protecting `immutable() | bookmarks() | remote_bookmarks() | (working_copies() ~ @)`) + explicit `--global-op` `jj op restore`, `.jj/**` & `jj` shell guards (`--config-toml`/aliases/`--config-file`/`op revert`), and TOML-safe `.jj/repo/config.toml` excludes.
  4. **Expanded `repo-context` Interop & Semantic Drift:** `CTX-015` across OpenSpec, Spec Kit (`.specify/`), Kiro (`.kiro/specs/`), and Beads (`.beads/`), `CTX-017` git-aware semantic drift (`rules-drift.mjs`, `--no-git-drift`, active `touches_canonical` exemption, binary `--numstat`), and Slice 3 `plan.json` schema (`budgetUsd`, `fallbackKinds`, `vcsMode`).
  5. **Slice 2 Follow-Ups, Doctor & 12-Source Parity:** Closed all 4 Slice 2 `u07` items (`m-01` `isExternalUri`, `m-02` `O(N)` cursor `extractScriptBlocks`, `N-01` `_safe_id`, `N-02` `"1.0.0"` Node `package.json` bump); added `doctor` optional `jj`/OTLP checks; enforced 12-source `"1.0.0"` parity, CI `G3-loc`, and `otlp`/`vcs-rollback` smoke checks.
- **Acceptance Gate G3 (Passed):** `227/227` automated tests, `bash -n`/`shellcheck`/`ruff --target-version py310` 0 errors, `G3-loc` (`LOC_OK`), `doctor.py --json` (`ok: true`, `24` harnesses, `jj.ok=true`, `otlp.ok=true`), and all 4 live `G3` gates passed (`G3-otlp`, `G3-failover`, `G3-vcs-jj`, `G3-interop`).

### Slice 4 (P3): MCP Platform, MCP Apps & Visual 2.0
- **Prerequisites:** Complete Stage 0 Spike `T5` (compile-time `ELK.js` layout).
- **Key Deliverables:**
  1. **Thin Local MCP Server (`herdr-sdd-mcp`):** Expose `orch-guard`, `validate-context`, `herdr-hud`, and `validate-guide` over stdio and loopback Streamable HTTP with **MCP Tasks** (durable unit/build handles), **MCP Elicitation** (structured §7 human approval prompts), and **MCP Apps (`io.modelcontextprotocol/ui`)** rendering live HUD & architecture guides inline inside compatible IDE/chat hosts.
  2. **Compile-Time Architecture Layout (`ELK.js` / LikeC4 / D2):** Optional build-time generator converting typed C4/D2 models into collision-free orthogonal SVG coordinates while preserving zero-server single-file `guide/index.html` output.
  3. **Remote Workers (`herdr --machine`) & `agentskills.io` Registry Release:** Support offloading heavy build/test units to saved SSH Herdr machines and publish validated `v2.0.0` packages across Herdr Plugin Marketplace, Claude/Codex/Antigravity plugins, and `npx skills`.
  4. **Slice 3 Review Follow-Up (`u07` non-blocking Nit):** `N-03`: record an invalid local script error in `skills/interactive-architecture-guide/scripts/lib/parser.mjs` (`readLocalModuleSources`) for `<script src="?query">` / `<script src="#hash">` instead of silently skipping when `cleanSrc` is empty.
- **Acceptance Gate G4:** MCP compliance suite passes tool/Task/Elicitation/MCP App rendering checks; generated ELK-laid-out single-file guide passes `validate-guide.mjs --strict` offline on `file://`; remote `--machine` dry-run/integration test passes.
