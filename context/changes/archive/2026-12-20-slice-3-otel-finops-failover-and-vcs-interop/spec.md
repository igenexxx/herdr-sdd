---
id: changes/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/spec
title: "Slice 3 Delta Specification — OTel FinOps, Multi-Provider Failover & VCS/SDD Expansion"
kind: change
status: archived
owns:
  - slice-3-spec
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
code_refs:
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-hud/src/herdr_hud/config.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-hud/src/herdr_hud/state.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/config/defaults.json
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/model_router.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/safety_hooks.py
  - skills/herdr-orchestrate/scripts/pre_tool_guard.py
  - skills/herdr-orchestrate/scripts/shell_guard.py
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/repo-context/scripts/validate-context.mjs
  - skills/repo-context/scripts/lib/scanner.mjs
  - skills/repo-context/scripts/lib/rules-changes.mjs
  - skills/repo-context/scripts/lib/rules-plan.mjs
  - skills/repo-context/scripts/lib/config-loader.mjs
  - skills/repo-context/schemas/change-plan.schema.json
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - skills/interactive-architecture-guide/scripts/lib/rules.mjs
  - plugin/herdr_sdd_plugin.py
  - plugin/doctor.py
  - plugin/harness_audit.py
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# Slice 3 Delta Specification

[<- Slice 3 README](README.md) | [Gates](gates.md) | [Executable Plan](plan.json) | [Report](report.md)

## Problem Statement & Runtime Flow
Long-running multi-agent orchestrations currently lack real token/USD visibility, pause entire marathons for 30 minutes when one provider hits HTTP `429`, hardcode Git worktree commands instead of supporting Jujutsu (`jj`) workspaces, and validate only OpenSpec alongside manual staleness audits. Slice 3 connects four cohesive runtime loops without adding runtime dependencies:
1. **FinOps Loop (`u01`):** Lead optionally launches `herdr-hud otlp --session-dir <dir> --plan <plan.json>` (e.g., in utility pane `cmd:otlp`) and passes `build_otlp_env(endpoint, unit_id)` to spawned workers; the collector writes `<session_dir>/finops.json` (single-writer, lock-free read by `sdd.py`/`runner.py`/`watchdog.py`) and PII-redacted `<session_dir>/otel-traces.jsonl`, triggering `⚠ BUDGET` when `budgetUsd` is breached.
2. **Failover Loop (`u01` + `u02`):** When `watchdog.py` sees a worker `429` and an unblocked entry exists in `fallbackKinds[]`, it persists `quota_failover` and retries waking Lead until acknowledged; Lead runs `orch-guard.py resolve-models --blocked-kind <kind>`, which records cumulative `blockedKinds[]` and reroutes queued units to a healthy alternate harness.
3. **Pluggable VCS Loop (`u02`):** `orch-guard.py init-worktree`, `verify-branch`, and `vcs-rollback` delegate workspace creation, diff/conflict inspection, rebase checks, and rollback to `GitVcsAdapter` or `JjVcsAdapter` while `pre_tool_guard.py`/`shell_guard.py`/`safety_hooks.py` enforce Safety 2.0 on both `.git` and `.jj` repositories.
4. **Context Interop & Drift Loop (`u03` + `u04`):** `validate-context.mjs` enforces single-backend SSOT across OpenSpec, Spec Kit, Kiro, and Beads (`CTX-015`), warns on high-churn `code_refs` drift (`CTX-017`, exempting active change `touches_canonical`), and `u04` closes the four [Slice 2 `u07`](../2026-12-20-slice-2-herdr-native-plugin-and-safety/report.md) follow-ups plus `doctor` `jj`/OTLP readiness.

## Goals, Non-Goals & Hard Limits
- **Goals:** (`u01`) local `127.0.0.1` OTLP/HTTP JSON collector + `finops.json` + `budgetUsd` breaker + watchdog failover; (`u02`) cross-provider `429` failover + pluggable `git`/`jj` `VcsAdapter` + Safety 2.0 `jj` guards; (`u03`) Spec Kit/Kiro/Beads `CTX-015` + `CTX-017` git drift + Slice 3 `plan.json` schema; (`u04`) Slice 2 `u07` `m-01`/`m-02`/`N-01`/`N-02` + `doctor` `jj`/OTLP prereqs; (`u05`) 12-source `"1.0.0"` parity ([conventions.md](../../../architecture/conventions.md)), CI `G3-loc`, and docs sync.
- **Non-Goals:** Slice 4 MCP server/MCP Apps/`ELK.js`/`herdr --machine`; speculative `sandboxProfile`; non-loopback `0.0.0.0` listeners; raw prompt/completion persistence; third-party `pip`/`npm` deps.
- **Hard Limits:** Every non-test source file `<= 350` LOC; every non-test `skills/repo-context/scripts/**/*.mjs` file `<= 249` lines (`split('\n').length <= 250`) with zero `switch (`, `else if`, or `let <var> = false|true`; `skills/repo-context/SKILL.md <= 219` lines; every `skills/*/SKILL.md < 24,000` bytes; Python `3.10+` (`ruff --target-version py310` clean); `allowLintSuppressions: false`.

## Unit Ownership & File Operations

| Unit | Mode | Created Files | Modified Files |
|---|---|---|---|
| `u01` | `write` | `skills/herdr-hud/src/herdr_hud/{otlp_collector.py,finops_view.py}`, `skills/herdr-hud/tests/test_otlp_collector.py` | `skills/herdr-hud/src/herdr_hud/{cli.py,config.py,sdd.py,watchdog.py}`, `skills/herdr-hud/config/defaults.json`, `skills/herdr-hud/tests/{test_watchdog_and_sdd.py,test_cli_help.py}` |
| `u02` | `write` | `skills/herdr-orchestrate/scripts/{failover_router.py,vcs_adapter.py}`, `skills/herdr-orchestrate/tests/{test_failover_router.py,test_vcs_adapter.py}` | `skills/herdr-orchestrate/scripts/{orch-guard.py,model_router.py,branch_guard.py,safety_hooks.py,pre_tool_guard.py,shell_guard.py}`, `skills/herdr-orchestrate/config/model-routing.json`, `skills/herdr-orchestrate/tests/{test_orch_guard.py,test_pre_tool_guard.py,test_safety_hooks.py}` |
| `u03` | `write` | `skills/repo-context/scripts/lib/rules-drift.mjs` | `skills/repo-context/scripts/{validate-context.mjs,validate-context.test.mjs}`, `skills/repo-context/scripts/lib/{scanner.mjs,rules-changes.mjs,rules-plan.mjs,config-loader.mjs}`, `skills/repo-context/config/validator-rules.json`, `skills/repo-context/schemas/{change-plan.schema.json,frontmatter.schema.json,validator-config.schema.json}`, `skills/repo-context/{package.json,SKILL.md,README.md}`, `skills/repo-context/references/openspec-interop.md` |
| `u04` | `write` | (none) | `skills/interactive-architecture-guide/scripts/lib/{parser.mjs,rules.mjs}`, `skills/interactive-architecture-guide/scripts/validate-guide.test.mjs`, `skills/interactive-architecture-guide/package.json`, `plugin/{herdr_sdd_plugin.py,doctor.py,harness_audit.py}`, `tests/test_plugin_and_doctor.py` |
| `u05` | `write` | (none) | `skills/herdr-orchestrate/{SKILL.md,README.md}`, `skills/herdr-orchestrate/references/{model-routing-and-subagents.md,safety-hooks-and-worktrees.md,phase-playbooks.md}`, `skills/herdr-hud/{SKILL.md,README.md}`, `tests/test_skill_frontmatter.py`, `.github/workflows/ci.yml`, `README.md`, `docs/herdr-sdd-guide.md` |
| `u06`/`u07` | `readonly` | (none — reports under `.orchestrator/`, evidence under `.evidence/`) | (none) |
| `u08` | `write` | `context/changes/archive/2026-12-20-slice-3-.../report.md` | `AGENTS.md`, `context/**` (`allowImmutableEdits: true`) |

## ADDED — Unit `u01`: Local OTLP/HTTP JSON FinOps Collector, Budget Breaker & Watchdog Failover (`skills/herdr-hud/**`)

### 1.1 `otlp_collector.py` (~300 LOC) & `finops_view.py` (~180 LOC)
- **Loopback Server & Edge Hardening ([guardrails-and-nfr.md](../../../architecture/guardrails-and-nfr.md) §4):**
  - `OtlpCollectorServer` uses stdlib `http.server.ThreadingHTTPServer` bound to `127.0.0.1` (`port=0` default; any bind host other than `"127.0.0.1"` raises `ValueError`). Configure `daemon_threads = True`, `request_queue_size = 16`, `RequestHandler.timeout = 5.0`, and a bounded semaphore (`max 16` concurrent handlers).
  - Request validation: reject non-`POST` (`405`), paths other than `/v1/metrics` and `/v1/traces` (`404`), any `Transfer-Encoding` header (`400`/`501`), missing/duplicate/invalid `Host` (must be single header matching `^(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?$`, `403`), or present `Origin` not matching single-header `^http://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?$` (absent `Origin` allowed; `Origin: null` or `http://localhost.evil.com` -> `403`).
  - Body validation: require single `Content-Length` matching `^[0-9]+$` (`411` if absent/invalid), reject `> cfg.finops.max_payload_bytes` (`2_097_152`, `413`), parse with `json.loads(..., parse_constant=...)` rejecting `NaN`/`Infinity` and catching `(json.JSONDecodeError, UnicodeDecodeError, RecursionError)` (`400`), require JSON object root (`400`), and respond `200` with `{"partialSuccess":{}}`.
- **Single-Writer Persistence & Telemetry Math (`FinOpsAccumulator`):**
  - Guard all in-memory accumulation, JSONL trace appends, and atomic `finops.json` writes under an in-process `threading.Lock`. Write summary to dedicated `<session_dir>/finops.json` (session dir `0o700`, `otel-traces.jsonl` `0o600`, rotating `otel-traces.jsonl` at `10 MiB`) via `herdr_hud.state.write_json_atomic` so collector writes never race with `watchdog.py` or `herdr-hud update` writes to `<session_dir>/state.json`.
  - Coerce both ProtoJSON numeric strings (`"15420"`) and JSON `int`/`float` (excluding `bool`); ignore/reject negative or non-finite values. Sanitize strings (`unit_id` stripped of ANSI/control chars matching `^[A-Za-z0-9_-]{1,64}$`, max 256 distinct units; `model`/`span_name` stripped and capped at 128 chars).
  - **Double-Count Prevention:** Track `metrics` and `traces` counters separately per `unit_id`; once a unit receives any `/v1/metrics` datapoint, metrics totals are authoritative for that unit (traces still write to `otel-traces.jsonl` and provide fallback totals only for trace-only units).
  - **`/v1/metrics`:** Parse `claude_code.token.usage` (`token.type`: `input`, `output`, `cacheRead`/`cache`, `cacheCreation`), `claude_code.cost.usage` (`asDouble`), and `gen_ai.client.token.usage` (`gen_ai.token.type`, `gen_ai.request.model`, histogram `sum` or sum `asInt`/`asDouble`). For Cumulative temporality (`2` / `AGGREGATION_TEMPORALITY_CUMULATIVE`), track high-water marks keyed by `(metric, unit_id, model, token_type, start_time_nano)` (capped at `2048` entries; on counter drop emit `curr` and set `high_water = curr`).
  - **`/v1/traces`:** Parse `gen_ai.request.model`, `gen_ai.usage.input_tokens` (inclusive total), `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_creation.input_tokens`, and optional `claude_code.cost.usage`/`gen_ai.usage.cost`. When pricing a trace span without explicit USD cost, bill uncached input as `max(0, span_input - cache_read - cache_creation)` so cached tokens are not double-billed. Match `pricing_per_mtok` case-insensitively by longest matching substring (default fallback).
  - **PII Redaction:** Persist only allowlisted fields (`ts`, `endpoint`, `unit_id`, `model`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens`, `cost_usd`, `span_name`, `duration_ms`, `status_code`); never store `gen_ai.prompt`, `gen_ai.completion`, `gen_ai.input.messages`, `gen_ai.output.messages`, or `event.body`.
- **Budget Circuit Breaker, Badges & Env Helper (`finops_view.py`):**
  - Move `_render_watchdog_badge` out of `sdd.py` (`348/350` LOC) into `finops_view.py` (reducing `sdd.py` below 335 LOC) and add `↻ FAILOVER <from>→<to>` plus `⚠ BUDGET` rendering (both plan-level `⚠ BUDGET $X.XX/$Y.YY` and unit-only `⚠ BUDGET <uid> $X.XX/$Y.YY`).
  - `evaluate_budget(finops, plan, hud_state)` checks effective root cap (`hud_state.get("budget_override_usd") or plan.get("budgetUsd")`) and per-unit `budgetUsd`, returning `{budget_usd, budget_exceeded, breached_units[]}` (allowing runtime human unpause via `herdr-hud update --state-json '{"budget_override_usd": N}'` without editing immutable `plan.json`).
  - `build_otlp_env(endpoint, unit_id)` returns `{"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp", "OTEL_TRACES_EXPORTER": "otlp", "OTEL_LOGS_EXPORTER": "none", "OTEL_METRIC_EXPORT_INTERVAL": "5000", "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json", "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint, "OTEL_RESOURCE_ATTRIBUTES": f"herdr.unit_id={unit_id}"}`.

### 1.2 Config, CLI, SDD & Watchdog Integration (`<= 350` LOC per file)
- Add `finops` section to `skills/herdr-hud/config/defaults.json` and `FinOpsConfig` in `config.py`: `bind_host: "127.0.0.1"`, `max_payload_bytes: 2097152`, `finops_filename: "finops.json"`, `trace_filename: "otel-traces.jsonl"`, `max_trace_bytes: 10485760`, `pricing_per_mtok: {"opus": {input: 15.0, output: 75.0, cache_read: 1.5, cache_creation: 18.75}, "sonnet": {input: 3.0, output: 15.0, cache_read: 0.3, cache_creation: 3.75}, "haiku": {input: 0.8, output: 4.0, cache_read: 0.08, cache_creation: 1.0}, "gpt-5": {input: 2.5, output: 10.0, cache_read: 0.25, cache_creation: 2.5}, "gemini": {input: 1.25, output: 5.0, cache_read: 0.125, cache_creation: 1.25}, "default": {input: 3.0, output: 15.0, cache_read: 0.3, cache_creation: 3.75}}`.
- Add `herdr-hud otlp [--port 0] [--session-dir <dir>] [--plan <path>] [--budget-usd <float>] [--trace-file <path>] [--no-traces]` in `cli.py` (skipping `create_herdr_client` and `read_caller_context()` whenever `--session-dir` is passed so CI/tests run outside `HERDR_ENV=1`; printing single-line startup JSON with `flush=True`). Add `"otlp"` to `EXPECTED_SUBCOMMANDS` in `test_cli_help.py`.
- In `watchdog.py` (`<= 340` LOC): resolve `plan` via `sdd._resolve_plan` and load `<session_dir>/finops.json`.
  - Evaluate `budget_exceeded` **before** `_handle_active_cooldown`: on first breach, emit one alert wakeup to idle Lead (when wakeable) and persist `watchdog.status = "budget_exceeded"` (non-wakeable pause thereafter until human sets `budget_override_usd`).
  - On worker quota `429` hit (`hit_pane != lead_pane_id`), check unblocked `fallbackKinds[]` (excluding `orch_state["blockedKinds"]`); if available, persist `{"status": "quota_failover", "target": hit_pane, "failed_kind": failed_kind, "fallback_kind": fb_kind, "woke": woke, "updated_at": now}` and retry `_maybe_wake_lead` inside `_handle_active_cooldown` on subsequent ticks while `not wd.get("woke")`. When `hit_pane == lead_pane_id` or fallbacks are exhausted, enter `quota_cooldown`.

## ADDED — Unit `u02`: Cross-Provider `429` Failover, Pluggable `VcsAdapter` (`git`/`jj`) & Safety 2.0 `jj` Guards (`skills/herdr-orchestrate/{scripts,config,tests}/**`)

### 2.1 Cross-Provider `429` Quota Failover (`failover_router.py` ~220 LOC)
- Add `"defaultFallbackKinds": []` to `skills/herdr-orchestrate/config/model-routing.json` (optional backward-compatible fallback `[]`).
- Hydrate root `budgetUsd`, `fallbackKinds`, `vcsMode`, `blockedKinds` (default `[]`) and unit `budgetUsd`, `fallbackKinds` in `orch-guard.py hydrate`.
- In `failover_router.py`, probe the union of primary kinds + all unit/plan/config `fallbackKinds`. When `primary_kind in blocked_kinds`, `caps.usable is False`, or no unblocked model exists on `primary_kind`, walk candidate `fallbackKinds` (`unit` > `plan` > `config`, excluding `primary_kind` & `blocked_kinds`), pick first healthy usable kind with an unblocked model, clear `kindPinned`/`modelPinned`/`model`, set `failoverFromKind = primary_kind`, `kind = chosen_kind`, `failoverExhausted = False`, and recompute routing flags. If none viable, set `failoverExhausted = True`.
- Add repeatable `--blocked-kind <kind>` to `orch-guard.py resolve-models` and `hydrate`; merge into persisted `state["blockedKinds"]`; emit `unit.failover` via internal unlocked event-log append (avoiding `flock` self-deadlock, emitting only when a unit switches kind); include `failoverFromKind` and `failoverExhausted` in `resolve-models` JSON output.

### 2.2 Pluggable `VcsAdapter` (`vcs_adapter.py` ~330 LOC) & Safety 2.0 `jj` Integration
- Refactor existing git command/diff/dirty helpers from `branch_guard.py` (`320/350` LOC) and workspace/root detection helpers from `safety_hooks.py` (`320/350` LOC) into `vcs_adapter.py` so every script stays `<= 340` LOC.
- `detect_vcs_mode(repo_root, explicit_mode="auto")`: honors explicit `"git"`/`"jj"`; `"auto"` picks `"jj"` when `(repo_root / ".jj").is_dir()` else `"git"` ([Owner Q4](../../../discussion/open-questions.md)); invalid mode raises `ValueError`. Validate `name`/`base_ref` (`^[A-Za-z0-9._/-]{1,128}$`, no leading `-` or `..`) and `op_id` (`^[0-9a-f]{4,128}$`). Never use `shell=True`.

| Operation | `GitVcsAdapter` | `JjVcsAdapter` |
|---|---|---|
| `create_workspace(repo, wt, name, base)` | `git -C <repo> worktree add -b <name> <wt> <base>` | `jj -R <repo> workspace add <wt> --name <name> -r <base>` |
| `remove_workspace(repo, wt, name)` | `git -C <repo> worktree remove --force <wt>` | `jj -R <repo> workspace forget <name>` + safe removal of `<wt>` directory |
| `is_rebased(wt, base)` | `git -C <wt> merge-base --is-ancestor <base> HEAD` | `jj -R <wt> log --no-graph -r '"{base}" ~ ::@' -T commit_id` (empty = ancestor) |
| `rebase(wt, base)` | `git -C <wt> rebase <base>` | `jj -R <wt> rebase -s 'roots("{base}"..@)' -d '"{base}"'` |
| `changed_files(wt, base)` | `git -C <wt> diff --no-renames --name-only <base>...HEAD` | `jj -R <wt> diff --summary -r '"{base}"..@'` (emitting both old & new paths on `R`/`C` lines; filtering excluded hook/orchestrator entries) |
| `dirty_files(wt)` | `git -C <wt> status --porcelain --untracked-files=all` | `jj -R <wt> log --no-graph -r '("{base}"..@) & conflict()' -T commit_id` + `jj -R <wt> resolve --list` (treating `"No conflicts"` exit error as `[]`) |
| `unified_diff(wt, base, files)` | `git -C <wt> diff --no-renames -U0 <base>...HEAD -- <files>` | `jj -R <wt> diff --git --context 0 -r '"{base}"..@' -- <files>` (plus `jj file show` deletion diff synthesis when a test file is pure-renamed) |
| `snapshot_op(wt)` | `git -C <wt> rev-parse HEAD` | Per-workspace base commit (`jj -R <wt> log --no-graph -r @- -T commit_id`) + global `op_id` (`jj -R <wt> op log --limit 1 --no-graph -T id`) |
| `rollback(wt, target, *, global_op=False)` | Verify `git rev-parse --verify --quiet <target>^{commit}` -> `git -C <wt> reset --hard <target>` | Default workspace-isolated: `jj -R <wt> new "<target_commit>"` + abandon `<wt>`-local descendants. With `global_op=True` (refused if sibling active units exist): `jj -R <wt> op restore <op_id>` |

- **`safety_hooks.py` `jj` Workspace Support:** Walk ancestors for `.jj` or `.git` in `_find_repo_root`; resolve `<wt>/.jj/repo` pointer files to `<primary_repo>` so `unit-policy-<uid>.json` lands in `<primary_repo>/.orchestrator/policies/`; populate `sandbox.writableExtraPaths` with `<primary_repo>/.jj/repo` (plus `<primary_repo>/.git` if colocated); and write `EXCLUDE_ENTRIES` into colocated `.git/info/exclude` AND `<primary_repo>/.jj/repo/config.toml` `snapshot.auto-track` exclusion so `jj` never auto-snapshots hook files containing machine-local paths.
- **Safety 2.0 `.jj` Protection (`pre_tool_guard.py`, `shell_guard.py`):** Add `".jj"` and `".jj/**"` to `CONTROL_PLANE_GLOBS` and `".jj"` to `_is_external_cp`. In `shell_guard.py`, inspect `jj` commands (skipping value flags `-R`/`--repository`/`--at-op`/`--at-operation`/`--config`/`--config-file`/`--color`, stripping `-m`/`--message` on `jj commit`/`describe`), blocking `jj git push`, `jj op restore|undo|abandon`, `jj operation restore|undo|abandon`, `jj undo`, `jj abandon`, `jj restore`, and `jj workspace add|forget|rename`.
- **`orch-guard.py` CLI:** Add `--vcs-mode {auto,git,jj}` to `init-worktree` and `verify-branch`; add `vcs-rollback --worktree <wt> --target <ref-or-op> [--vcs-mode auto|git|jj] [--global-op] [--state <path>]` returning `{"ok": true, "vcsMode": ..., "worktree": ..., "target": ..., "globalOp": ...}` (exit `0` ok / `2` error). Add `["vcs-rollback", "--help"]` to `test_orch_guard.py`.

## ADDED — Unit `u03`: `repo-context` Interop (`CTX-015`), `CTX-017` Git Drift & Slice 3 `plan.json` Schema (`skills/repo-context/**`)

- **Schema & Config (`change-plan.schema.json`, `frontmatter.schema.json`, `validator-config.schema.json`, `validator-rules.json`, `config-loader.mjs`, `rules-plan.mjs`):**
  - Add optional `plan.json` fields: root `budgetUsd` (finite number `> 0`), `fallbackKinds` (non-empty `string[]`), `vcsMode` (`"auto"|"git"|"jj"`, validated against `validVcsModes`), and unit `budgetUsd`, `fallbackKinds`. (Omit speculative `sandboxProfile`.)
  - Retain required `openspecDir` in `validator-rules.json` & `config-loader.mjs`; expand `validChangeBackends` to `["repo-context", "openspec", "spec-kit", "kiro", "beads"]`; add `externalChangeBackends` table (`openspec` -> `openspec/changes`, `spec-kit` -> `.specify` + `.specify/specs` & top-level `specs`, `kiro` -> `.kiro/specs`, `beads` -> `.beads` + `.beads/issues.jsonl` open issues & `.beads/issues`); add `drift: { minChangedCodeRefsForWarn: 1, maxDiffLinesBeforeWarn: 50 }` and `severities["CTX-017"] = "warn"`.
- **Expanded `CTX-015` (`scanner.mjs`, `rules-changes.mjs` — each `<= 249` lines, zero `switch`/`else if`/`let = bool`):**
  - Populate `snapshot.externalBackends` via pure functional scanning while preserving `snapshot.hasOpenspecDir` and `snapshot.activeOpenspecChangeDirs`. Ignore `archive`, dotfiles, and `README.md`; for `beads`, inspect `.beads/issues.jsonl` for non-closed issues (not merely file existence).
  - Five `CTX-015` rules across all 4 external backends: (1) error on dual active trackers (`context/changes/` + external active items) or `>= 2` concurrent active external backends; (2) error when declared external backend conflicts with active `context/changes/`; (3) warn when an external backend dir exists undeclared in `context/index.md`; (4) warn when declared external backend dir is missing; (5) warn when `AGENTS.md` omits reference to the declared external backend dir.
- **New `CTX-017` Git-Aware Drift (`lib/rules-drift.mjs` `<= 200` lines, `validate-context.mjs` `<= 249` lines):**
  - Collects the union of `touches_canonical` IDs across active change packs (`context/changes/*/{README,spec}.md` with `status === "active"`) and **exempts** those canonical docs from `CTX-017` while the change is in-flight (preventing pre-fold strict deadlock).
  - For remaining active `canonical` docs with valid hex `verified_commit` and non-empty `code_refs[]`, memoizes `git cat-file -e <sha>^{commit}` and runs `execFileSync('git', ['-C', repoRoot, '--literal-pathspecs', 'diff', '--no-ext-diff', '--numstat', `${sha}..HEAD`, '--', ...safeRefs], { timeout: 5000, maxBuffer: 4 * 1024 * 1024, env: { ...process.env, GIT_OPTIONAL_LOCKS: '0', GIT_TERMINAL_PROMPT: '0' } })` (after `fs.realpathSync` containment & leading-`-` filter). Parses binary `-` columns as `0` while counting the file; skips silently on non-git/shallow repos or `options.noGitDrift === true`. Emits `CTX-017` warning when `changedFiles.length >= drift.minChangedCodeRefsForWarn` and `totalChurn >= drift.maxDiffLinesBeforeWarn`.
  - Add `--no-git-drift` flag to `validate-context.mjs` threaded through both `validateRepo` and `validateWorkspace`.
- Bump `skills/repo-context/package.json` `"version": "1.0.0"` (`N-02` part 1) and update `skills/repo-context/{SKILL.md,README.md,references/openspec-interop.md}` (`SKILL.md <= 219` lines).

## MODIFIED — Unit `u04`: Slice 2 `u07` Follow-Ups (`m-01`, `m-02`, `N-01`, `N-02`) & `doctor` `jj`/OTLP Checks

- **`parser.mjs` & `rules.mjs` (`m-01`, `m-02`, `<= 350` LOC each):**
  - Export shared `isExternalUri(raw)` from `parser.mjs` stripping ASCII control/whitespace, decoding numeric/named HTML character refs (`&#...;`, `&#x...;`, `&colon;`, `&sol;`, `&bsol;`, `&Tab;`, `&NewLine;`), and matching `/^(?:[a-z][a-z0-9+.-]*:|[\\/]{2})/i`; use in both `parser.mjs` (`readLocalModuleSources`, also flagging non-existent local `<script src>` in `localScriptErrors`) and `rules.mjs` (`GDE-003`/`GDE-004`).
  - In `extractScriptBlocks`, instantiate fresh local `openRe = new RegExp(SCRIPT_OPEN_RE.source, 'gi')` and `closeRe = /<\/script(?=[/\t\n\f >])((?:[^>"']|"[^"]*"|'[^']*')*)>/gi` (never mutating shared `SCRIPT_OPEN_RE.lastIndex`), advance `openRe.lastIndex = closeRe.lastIndex` after each closed tag, and emit an unclosed `<script>` error surfaced by `GDE-005` when `closeRe.exec` returns `null`.
  - Bump `skills/interactive-architecture-guide/package.json` `"version": "1.0.0"` (`N-02` part 2).
- **`plugin/herdr_sdd_plugin.py` (`N-01`, `<= 350` LOC):** Add compact `_safe_id` (`^[A-Za-z0-9_%][A-Za-z0-9_%:./-]{0,127}$`, rejecting leading `-`, `..`, control chars) applied independently to `pane_id`/`tab_id` in `_find_blocked_in_state` & `_find_blocked_in_snapshot` AND to `base`/`unit_id` in `_cmd_verify_branch`.
- **`plugin/harness_audit.py` & `plugin/doctor.py` (`<= 350` LOC each):** Implement `audit_optional_prereqs` (`jj` binary/version/colocated `.jj/` with `"ok": True` optional flag; `otlp` ephemeral `127.0.0.1:0` bind test with `"ok": available, "available": available, "bindHost": "127.0.0.1"`) and `format_prereq_line` in `plugin/harness_audit.py` (`224/350` LOC), keeping `doctor.py <= 345` LOC and top-level `report["ok"]` gated on `("python3", "node", "git", "herdr")`.

## MODIFIED — Unit `u05`: 12-Source Parity, CI Smoke Checks & Docs Sync
- Expand `tests/test_skill_frontmatter.py` version parity from 10 to **12 sources** (`skills/{repo-context,interactive-architecture-guide}/package.json` == `"1.0.0"`).
- Update `.github/workflows/ci.yml`: rename `(G2-loc)` -> `(G3-loc)`, add `herdr-hud otlp --help` and `orch-guard.py vcs-rollback --help` smoke checks.
- Sync `skills/herdr-hud/{SKILL.md,README.md}`, `skills/herdr-orchestrate/{SKILL.md,README.md,references/*.md}` (`SKILL.md < 24,000` bytes), `README.md`, and Russian `docs/herdr-sdd-guide.md`.

## REMOVED
- None (`openspecDir` in `validator-rules.json` is retained for backward compatibility; speculative `sandboxProfile` was never shipped and is omitted).

## Alternatives Considered

| Decision | Selected Approach | Rejected Alternative | Rationale |
|---|---|---|---|
| OTLP wire & state isolation (`u01`) | Stdlib `127.0.0.1` HTTP JSON server writing dedicated `<session_dir>/finops.json` | gRPC OTLP or shared unlocked writes to `<session_dir>/state.json` | Preserves zero deps and eliminates cross-process lost-update races with `watchdog.py`. |
| Cross-provider `429` failover (`u01`/`u02`) | Persist `quota_failover` + cumulative `blockedKinds[]`, retry busy-Lead wakeup | One-shot wakeup + ephemeral `--blocked-kind` | Prevents dropped wakeups when Lead is busy and stops `agy <-> copilot` failover ping-pong. |
| Jujutsu `jj` rollback (`u02`) | Workspace-isolated `jj new` + local abandon by default; explicit `--global-op` for `jj op restore` | Unconditional `jj op restore` on per-unit rollback | Prevents rewinding shared `.jj/repo/op_store` across concurrent Wave 1 sibling workspaces. |
| `CTX-017` pre-fold deadlock (`u03`) | Exempt canonical docs declared in active `touches_canonical` until fold | Disable `CTX-017` by default or remove `--strict` | Keeps `CTX-017` active on stale docs without breaking Wave 1/Wave 3 before Wave 4 `u08`. |

## Risks, Constraints & Mitigations

| Risk / Constraint | Impact | Mitigation |
|---|---|---|
| Tight `<= 350` LOC headroom on `sdd.py`, `herdr_sdd_plugin.py`, `doctor.py`, `watchdog.py`, `branch_guard.py`, `safety_hooks.py` | Feature additions breach `G3-loc` | Extract `_render_watchdog_badge` -> `finops_view.py`, optional prereqs -> `harness_audit.py`, and git/diff/worktree helpers -> `vcs_adapter.py`. |
| Localhost SSRF / DNS rebinding / Slowloris against OTLP HTTP server | Malicious browser page poisons spend or leaks server threads | Exact `Host`/`Origin` regex (`403`), reject `Transfer-Encoding`, `0..2 MiB` `Content-Length`, `daemon_threads=True`, `5s` timeout, `NaN` rejection, PII allowlist. |
| `jj` secondary workspace has no `.git` and auto-commits untracked files | `safety_hooks.py` crashes or leaks machine-local hook paths into `@` | Walk `.jj`/`.git` roots, resolve `.jj/repo` pointer, exclude hooks in `.jj/repo/config.toml` + `.git/info/exclude`, add `.jj` & `jj` commands to `pre_tool_guard.py`/`shell_guard.py`. |
