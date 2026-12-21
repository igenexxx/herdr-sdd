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
  - mcp_config.json
  - mcp_server/herdr_sdd_mcp.py
  - plugin/doctor.py
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/interactive-architecture-guide/scripts/validate-guide.mjs
  - skills/interactive-architecture-guide/scripts/layout-guide.mjs
updated_at: "2026-12-21"
verified_commit: "fff6eb3"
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
| **Slice 4** | **P3** | MCP Platform, MCP Apps & Visual 2.0 | Thin local MCP server (`mcp_server/` — Tasks, §7 Elicitation, offline MCP Apps), Visual 2.0 compile-time D2/LikeC4/JSON + `ELK.js` LCA layout, `herdr --machine` remote planner & HUD `@<machine>` badges, atomic `v2.0.0` release across 13 sources | **Completed (Archived)** ([README](../changes/archive/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/README.md)) |
| **Post-v2.0.0** | **Tier M** | Worker Lifecycle Control, Slot Pool & OOM Guard | Deterministic capacity admission (`check-capacity`, `init-worktree` gate), reusable slot pool (`claim-slot`/`release-slot`), `herdr-hud watch` 6-predicate OOM/zombie auto-reaper & secret-safe RSS probe, `CTX-016` capacity/profile schema, `doctor` `.resources` diagnostics, Spike `T6` | **Completed (Archived)** ([README](../changes/archive/2026-12-21-worker-lifecycle-and-oom-guard/README.md)) |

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

### Slice 4 (P3): MCP Platform, MCP Apps & Visual 2.0 — Completed (`v2.0.0`)
- **Archived Change Pack:** [2026-12-20-slice-4-mcp-platform-apps-and-visual-2](../changes/archive/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/README.md) ([Completion Report](../changes/archive/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/report.md))
- **Key Deliverables:**
  1. **Thin Local MCP Server (`mcp_server/` — `herdr-sdd-mcp`):** Zero-dep Python `3.10+` stdio (`2 MiB` bounded framing) + loopback `127.0.0.1` Streamable HTTP server (`Host`/`Origin` `403`, `Content-Type` `415`, `Mcp-Session-Id` `MAX_SESSIONS=64`, `TaskManager` `MAX_TASKS=256`, §7 `sdd_request_approval` Elicitation, 7 thin SDD tool wrappers with `git worktree list --porcelain` containment, and 2 offline CSP-hardened MCP Apps `ui://herdr-sdd/hud-dashboard` & `ui://herdr-sdd/architecture-guide`).
  2. **Visual 2.0 Compile-Time Architecture Layout (`interactive-architecture-guide`):** D2/LikeC4/JSON parsers (`model-parsers.mjs`), zero-dep collision-free layered orthogonal engine (`layout-engine.mjs` with `ROOT_CONTAINER_ID = '$root'`), optional compile-time `ELK.js` adapter (`elk-adapter.mjs` with recursive container & true LCA edge translation), offline single-file compiler (`layout-guide.mjs` passing `validate-guide.mjs --strict`), and Slice 3 Nit `N-03` fix (`parser.mjs`).
  3. **Remote Workers (`herdr --machine`) & Doctor Diagnostics:** `remote_machine.py` (strict 6-subcommand allowlist, fail-closed label/`remoteCwd`, `probe-machines`, `remote-plan --dry-run`), `herdr-hud` sanitized `@<machine>` badges & non-stale remote handling, `repo-context` `unit.machine` & `unit.remoteCwd` (`CTX-016`), and `plugin/doctor.py` optional `prereqs.mcp` & `machines` checks.
  4. **Atomic `v2.0.0` Release & Cross-Harness Parity:** All 13 version sources at `"2.0.0"`, `mcp_config.json` (`${PLUGIN_ROOT}`) + inline `mcpServers` in `.claude-plugin/plugin.json` (`${CLAUDE_PLUGIN_ROOT}`), `install.sh` (`herdr-sdd-mcp`), CI `G4-loc` + `mcp_server` ruff/smokes, and synced `SKILL.md`/`references/`/`README.md`/`docs/herdr-sdd-guide.md`.
- **Acceptance Gate G4 (Passed — Strategic Roadmap Complete):** `271/271` automated tests, `bash -n`/`shellcheck`/`ruff --target-version py310` 0 errors, `G4-loc` (`LOC_OK`), `doctor.py --json` (`ok: true`, `prereqs.mcp.available=True`), `agy plugin validate . --json` (`mcpServers: 1`, `skills: 4`, 0 MCP warnings), all 4 live `G4` gates passed (`G4-mcp`, `G4-visual`, `G4-remote`, `G4-release`), and `0` deferred defects.
