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
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.mjs
updated_at: "2026-12-20"
verified_commit: "22a8e71"
---

# Herdr SDD Stack — Four-Slice Strategic Roadmap

[<- Context Index](../index.md)

> Execute strictly **Slice-by-Slice**: materialize Slice `K` into `context/changes/<YYYY-MM-DD>-slice-<K>-<slug>/` with `plan.json` (`CTX-016` = 0 errors), review via `egm`, execute via `herdr-orchestrate`, verify & fold, rotate Lead shift, then advance to Slice `K+1`.

## 1. Slice Overview

| Slice | Priority | Theme | Target Scope & Deliverables | Status |
|---|---|---|---|---|
| **Slice 1** | **P0** | Stabilization, Bugfixes, CI & Dogfooding | Fix live probe/watchdog/validator bugs, remove `node:vm`, sync HUD model badges, refine `rules/AGENTS.md`, add `agentskills.io` metadata, add GitHub Actions CI matrix, dogfood `repo-context` | **Completed (Archived)** ([README](../changes/archive/2026-12-20-slice-1-stabilization-and-ci/README.md)) |
| **Slice 2** | **P1** | Herdr Native Plugin, Socket Subscriptions & Safety 2.0 | `herdr-plugin.toml` native plugin, direct `herdr.sock` Protocol 22 event client, `herdr worktree create --trust-repository`, `PreToolUse` hooks + OS sandboxing, `events.jsonl` + `flock`, `herdr-sdd doctor` & 24-harness integrations | Planned |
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

### Slice 2 (P1): Herdr Native Plugin, Socket Subscriptions & Safety 2.0
- **Prerequisites:** Complete Stage 0 Spikes `T1` (Protocol 22 socket framing), `T2` (`herdr plugin link`), and `T3` (`PreToolUse` hook parity) from [open-questions.md](../discussion/open-questions.md).
- **Key Deliverables:**
  1. **Native Herdr Plugin (`herdr-plugin.toml`):** Declare `actions` (`sdd:dashboard`, `sdd:verify-branch`, `sdd:jump-blocked`, `sdd:doctor`), `panes` (`overlay`/`popup`/`split` HUD views), `events` hooks, `startup` sidebar sync, and `link_handlers` for `.orchestrator/report-*.md` and `context/changes/*`; verify `herdr plugin link .` + `herdr plugin list` with 0 warnings.
  2. **Direct Protocol 22 Unix Socket Transport (`SocketHerdrClient`):** Implement persistent socket client behind `HerdrPort` subscribing to `PaneAgentStatusChangedEvent` and `PaneOutputMatchedEvent` (`429`, `REPORT .orchestrator/...`) with exponential reconnect and automatic fallback to `SubprocessHerdrClient`.
  3. **Native `herdr worktree` & `agent.view.set` / `layout.apply`:** Adopt `herdr worktree create --branch --base --path --trust-repository` for write units and expose optional `agent.view.set` filtering for active SDD workers.
  4. **Pre-Execution Safety 2.0:** Generate worktree-local `PreToolUse`/`PostToolUse` hook bundles enforcing `ownedPaths`, `immutablePaths`, secret-path denylist, and `git push` blocks in real time; enable native OS sandboxing (`Seatbelt`/`bubblewrap`/`workspace-write`) by default when supported.
  5. **Concurrency-Safe Event Log:** Introduce `fcntl.flock`-guarded append-only `.orchestrator/events.jsonl` with deterministic atomic `state.json` materialization.
  6. **24-Harness `herdr-sdd doctor` & Installer Upgrade:** Detect all installed Herdr-supported harnesses, upgrade outdated integrations (`v2 < v4`), and link skill directories across `claude`, `agy`, `codex`, `copilot`, `cursor`, `opencode`, `hermes`, `kiro`, and `pi`.
  7. **Slice 1 Review Hardening Follow-Ups (5 Minor items from `u07`):**
     - `interactive-architecture-guide/scripts/lib/parser.mjs` & `rules.mjs`: replace `\s+` with `(?=\s)` linear-time regex on `<script`/`<link` tags, reject raw `<!--` in `#guide-data`, enforce `entryDir` path containment in `loadMultiFileData`/`readLocalModuleSources`, and catch protocol-relative `//` URLs in `GDE-003`.
     - `interactive-architecture-guide/templates/single-file-starter.html`: coerce SVG coordinates (`pt[0]`, `pt[1]`, `n.x`, `n.y`) via `Number(...)` before `innerHTML` interpolation.
     - `herdr-orchestrate/scripts/branch_guard.py`: fail closed on missing `--plan`, unknown `--unit`, or `readonly` unit edits, and make `+++` diff parsing hunk-aware (`@@ ` header tracking).
     - `herdr-hud/src/herdr_hud/watchdog.py`: replace per-line `+`/`-` heuristic in `_non_diff_lines` with hunk-scoped diff suppression.
- **Acceptance Gate G2:** `herdr-hud run` and `herdr-hud watch` run 10 minutes via `SocketHerdrClient` with `< 5` `herdr` CLI subprocess forks; `herdr plugin link .` loads cleanly with 0 warnings; adversarial `PreToolUse` test blocks out-of-scope edit and `git push` with exit code 2 before filesystem/remote mutation.

### Slice 3 (P2): OTel FinOps, Multi-Provider Resilience & VCS/SDD Expansion
- **Prerequisites:** Complete Stage 0 Spike `T4` (OTLP/HTTP JSON capture).
- **Key Deliverables:**
  1. **Zero-Dep Local OTLP/HTTP JSON Collector (`herdr-hud`):** Ephemeral `127.0.0.1` HTTP server receiving `/v1/metrics` and `/v1/traces`, computing real input/output/cache-read tokens, cache-hit ratio, and USD burn per unit/slice; budget circuit breaker (`budgetUsd` in `plan.json`) pausing new waves on cap breach; JSONL run trace export.
  2. **Cross-Provider `429` Quota Failover:** When a model/provider hits rate limit, `watchdog` + `model_router` consult `fallbackKinds[]` to reroute queued units to an alternate healthy harness/tier instead of blocking the entire marathon for 30 minutes.
  3. **Pluggable `VcsAdapter` (`git` + Jujutsu `jj`):** Abstract worktree creation, rebase/reparent, diff inspection, and rollback behind `VcsAdapter`, adding first-class `jj workspace` + `jj op log` rollback when `.jj/` or `"vcsMode": "jj"` is enabled.
  4. **Expanded `repo-context` Interop & Semantic Drift:** Add clean interop (`CTX-015`) for GitHub Spec Kit (`.specify/`), Kiro (`.kiro/specs/`), and Beads (`.beads/`); add `CTX-017` git-aware staleness warning when files in `code_refs` changed significantly after `verified_commit`.
- **Acceptance Gate G3:** Live OTLP test records real token/cost counters into HUD and triggers `⚠ BUDGET` circuit breaker; `jj` integration test creates parallel workspaces, runs `verify-branch`, and executes `jj op restore` rollback cleanly; Spec Kit interop tests pass `validate-context.mjs --strict`.

### Slice 4 (P3): MCP Platform, MCP Apps & Visual 2.0
- **Prerequisites:** Complete Stage 0 Spike `T5` (compile-time `ELK.js` layout).
- **Key Deliverables:**
  1. **Thin Local MCP Server (`herdr-sdd-mcp`):** Expose `orch-guard`, `validate-context`, `herdr-hud`, and `validate-guide` over stdio and loopback Streamable HTTP with **MCP Tasks** (durable unit/build handles), **MCP Elicitation** (structured §7 human approval prompts), and **MCP Apps (`io.modelcontextprotocol/ui`)** rendering live HUD & architecture guides inline inside compatible IDE/chat hosts.
  2. **Compile-Time Architecture Layout (`ELK.js` / LikeC4 / D2):** Optional build-time generator converting typed C4/D2 models into collision-free orthogonal SVG coordinates while preserving zero-server single-file `guide/index.html` output.
  3. **Remote Workers (`herdr --machine`) & `agentskills.io` Registry Release:** Support offloading heavy build/test units to saved SSH Herdr machines and publish validated `v2.0.0` packages across Herdr Plugin Marketplace, Claude/Codex/Antigravity plugins, and `npx skills`.
- **Acceptance Gate G4:** MCP compliance suite passes tool/Task/Elicitation/MCP App rendering checks; generated ELK-laid-out single-file guide passes `validate-guide.mjs --strict` offline on `file://`; remote `--machine` dry-run/integration test passes.
