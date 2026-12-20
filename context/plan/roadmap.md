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
verified_commit: "4592c4b"
---

# Herdr SDD Stack — Four-Slice Strategic Roadmap

[<- Context Index](../index.md)

> Execute strictly **Slice-by-Slice**: materialize Slice `K` into `context/changes/<YYYY-MM-DD>-slice-<K>-<slug>/` with `plan.json` (`CTX-016` = 0 errors), review via `egm`, execute via `herdr-orchestrate`, verify & fold, rotate Lead shift, then advance to Slice `K+1`.

## 1. Slice Overview

| Slice | Priority | Theme | Target Scope & Deliverables | Status |
|---|---|---|---|---|
| **Slice 1** | **P0** | Stabilization, Bugfixes, CI & Dogfooding | Fix live probe/watchdog/validator bugs, remove `node:vm`, sync HUD model badges, refine `rules/AGENTS.md`, add `agentskills.io` metadata, add GitHub Actions CI matrix, dogfood `repo-context` | **Completed (Archived)** ([README](../changes/archive/2026-12-20-slice-1-stabilization-and-ci/README.md)) |
| **Slice 2** | **P1** | Herdr Native Plugin, Socket Subscriptions & Safety 2.0 | `herdr-plugin.toml` native plugin, direct `herdr.sock` Protocol 22 event client, `herdr worktree create --trust-repository`, `PreToolUse` hooks + `shell_guard` + OS sandboxing, `events.jsonl` + `flock`, `herdr-sdd-doctor` & 24-harness integrations, `< 24 KB` `SKILL.md` split | **Completed (Archived)** ([README](../changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/README.md)) |
| **Slice 3** | **P2** | OTel FinOps, Multi-Provider Resilience & VCS/SDD Expansion | Local zero-dep `127.0.0.1` OTLP/HTTP JSON collector (`$` cost, cache-hit, budget breaker), cross-provider `429` failover (`agy <-> claude <-> codex`), Jujutsu (`jj`) `VcsAdapter`, Spec Kit / Kiro / Beads interop + `git log` drift checks | Planned |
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

### Slice 3 (P2): OTel FinOps, Multi-Provider Resilience & VCS/SDD Expansion
- **Prerequisites:** Complete Stage 0 Spike `T4` (OTLP/HTTP JSON capture).
- **Key Deliverables:**
  1. **Zero-Dep Local OTLP/HTTP JSON Collector (`herdr-hud`):** Ephemeral `127.0.0.1` HTTP server receiving `/v1/metrics` and `/v1/traces`, computing real input/output/cache-read tokens, cache-hit ratio, and USD burn per unit/slice; budget circuit breaker (`budgetUsd` in `plan.json`) pausing new waves on cap breach; JSONL run trace export.
  2. **Cross-Provider `429` Quota Failover:** When a model/provider hits rate limit, `watchdog` + `model_router` consult `fallbackKinds[]` to reroute queued units to an alternate healthy harness/tier instead of blocking the entire marathon for 30 minutes.
  3. **Pluggable `VcsAdapter` (`git` + Jujutsu `jj`):** Abstract worktree creation, rebase/reparent, diff inspection, and rollback behind `VcsAdapter`, adding first-class `jj workspace` + `jj op log` rollback when `.jj/` or `"vcsMode": "jj"` is enabled.
  4. **Expanded `repo-context` Interop & Semantic Drift:** Add clean interop (`CTX-015`) for GitHub Spec Kit (`.specify/`), Kiro (`.kiro/specs/`), and Beads (`.beads/`); add `CTX-017` git-aware staleness warning when files in `code_refs` changed significantly after `verified_commit`.
  5. **Slice 2 Review Follow-Ups (`u07` non-blocking items):**
     - `m-01`: Broaden `EXTERNAL_URL_RE` in `skills/interactive-architecture-guide/scripts/lib/rules.mjs` to `/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i` so `data:`/`file:`/`javascript:` URI schemes are also rejected.
     - `m-02`: Replace `html.matchAll(SCRIPT_TAG_RE)` in `skills/interactive-architecture-guide/scripts/lib/parser.mjs` `extractScriptBlocks` with a sequential `SCRIPT_OPEN_RE`/`SCRIPT_CLOSE_RE` cursor loop to eliminate `O(K * N)` rescanning on repeated `<script>x` without `</script>`.
     - `N-01`: Filter leading-`-` `paneId`/`tabId` in `plugin/herdr_sdd_plugin.py` `_find_blocked_in_state`.
     - `N-02`: Bump internal Node skill `package.json` `"version"` fields (`0.1.0`/`0.2.0` -> `"1.0.0"`) for complete version unity.
- **Acceptance Gate G3:** Live OTLP test records real token/cost counters into HUD and triggers `⚠ BUDGET` circuit breaker; `jj` integration test creates parallel workspaces, runs `verify-branch`, and executes `jj op restore` rollback cleanly; Spec Kit interop tests pass `validate-context.mjs --strict`.

### Slice 4 (P3): MCP Platform, MCP Apps & Visual 2.0
- **Prerequisites:** Complete Stage 0 Spike `T5` (compile-time `ELK.js` layout).
- **Key Deliverables:**
  1. **Thin Local MCP Server (`herdr-sdd-mcp`):** Expose `orch-guard`, `validate-context`, `herdr-hud`, and `validate-guide` over stdio and loopback Streamable HTTP with **MCP Tasks** (durable unit/build handles), **MCP Elicitation** (structured §7 human approval prompts), and **MCP Apps (`io.modelcontextprotocol/ui`)** rendering live HUD & architecture guides inline inside compatible IDE/chat hosts.
  2. **Compile-Time Architecture Layout (`ELK.js` / LikeC4 / D2):** Optional build-time generator converting typed C4/D2 models into collision-free orthogonal SVG coordinates while preserving zero-server single-file `guide/index.html` output.
  3. **Remote Workers (`herdr --machine`) & `agentskills.io` Registry Release:** Support offloading heavy build/test units to saved SSH Herdr machines and publish validated `v2.0.0` packages across Herdr Plugin Marketplace, Claude/Codex/Antigravity plugins, and `npx skills`.
- **Acceptance Gate G4:** MCP compliance suite passes tool/Task/Elicitation/MCP App rendering checks; generated ELK-laid-out single-file guide passes `validate-guide.mjs --strict` offline on `file://`; remote `--machine` dry-run/integration test passes.
