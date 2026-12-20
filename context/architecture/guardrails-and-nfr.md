---
id: architecture/guardrails-and-nfr
title: "Production Guardrails & FinOps NFRs"
kind: canonical
status: active
owns:
  - security-guardrails
  - data-residency
  - reliability-nfr
  - cost-model
code_refs:
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/herdr-orchestrate/scripts/pre_tool_guard.py
  - skills/herdr-orchestrate/scripts/shell_guard.py
  - skills/herdr-orchestrate/scripts/safety_hooks.py
  - skills/herdr-orchestrate/scripts/vcs_adapter.py
  - skills/herdr-hud/src/herdr_hud/socket_client.py
  - skills/herdr-hud/src/herdr_hud/otlp_collector.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/src/herdr_hud/sidebar.py
  - skills/repo-context/scripts/lib/rules-structural.mjs
  - skills/repo-context/scripts/lib/rules-drift.mjs
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - skills/interactive-architecture-guide/scripts/lib/rules.mjs
  - plugin/herdr_sdd_plugin.py
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# Production Guardrails & FinOps NFRs

[<- Context Index](../index.md)

> Mandatory security, privacy, reliability, and FinOps invariants for `herdr-sdd`.

## 1. AuthN / AuthZ & Tenant Isolation
- **Execution & Scope Boundary:** Every `write` worker runs strictly inside its assigned isolated worktree (`ownedPaths`) and may never modify `immutablePaths`, sibling worktrees, or the main checkout base branch. `readonly` roles (`arch`, `qa`, `sec`, `rev`) never modify tracked files or commit.
- **Pre-Execution Authorization (Implemented — Slices 2–3):** `safety_hooks.py` writes `0o700` unit policies outside the worktree (resolving `.jj/repo` pointers on Jujutsu workspaces), installs dialect-specific `PreToolUse` hooks (`agy` exit `0` + JSON deny; `claude`/`copilot` exit `2` + stderr), excludes generated hook files in `.git/info/exclude` and TOML-safely in `.jj/repo/config.toml`, and probes OS sandboxes functionally (`bwrap` on Linux/WSL, `/usr/bin/sandbox-exec` on macOS, `workspace-write` on Codex). `pre_tool_guard.py` + `shell_guard.py` block out-of-scope edits, `immutablePaths`, `.git`/`.jj/**` control-plane tampering, symlink escapes, secret reads, shell bypasses (`(...)`, `$()`/backticks/`<()`, `sh`/`bash -c`/`eval`/`env -S`, `{}`/`!`/wrappers), and dangerous `jj` commands (`jj git push`, `jj op restore|undo|abandon|revert`, `jj --config-toml`/`--config` aliases/`--config-file`, `jj workspace add|forget|rename`). `branch_guard.py` + `vcs_adapter.py` enforce the second deterministic gate (`PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, `SYMLINK_ESCAPE`), and `JjVcsAdapter.rollback` isolates workspace rollback via guarded revset (`immutable() | bookmarks() | remote_bookmarks() | (working_copies() ~ @)`) while refusing `--global-op` if sibling active units exist.
- **Human-Only Actions (Fail-Closed):** `git push`, `jj git push`, PR/MR creation or merge, production/unchartered deploys, destructive teardown of non-owned resources, credential creation, and IAM/security weakening require explicit human authorization.
- **Herdr Caller & Plugin ID Verification:** All `herdr-hud` and orchestration commands verify `HERDR_ENV=1` and valid caller IDs (`HERDR_WORKSPACE_ID`, `HERDR_PANE_ID`), never mutate unowned panes/tabs, and `plugin/herdr_sdd_plugin.py` validates `pane_id`/`tab_id`/`base`/`unit_id` with `_safe_id` (rejecting leading `-`, `..`, and control characters).

## 2. Data Residency & PII / Compliance
- **Local-First Residency (GDPR / PII):** All orchestration state, HUD snapshots, OTLP collector metrics, and architecture guides stay 100% local on the developer machine or explicitly configured private SSH host (`herdr --machine`). Zero third-party analytics, beacons, or external CDN loads (`GDE-003`).
- **No Machine-Local Path Leakage:** Repository docs and `plan.json` must never contain user-specific local paths (`CTX-005`).
- **PII & Prompt Redaction (Implemented — Slice 3):** `otlp_collector.py` / `otlp_accumulator.py` persist only allowlisted token/cost/timing/model/span metadata into `0o600` rotating `otel-traces.jsonl` (`10 MiB`) and `finops.json`, stripping `gen_ai.prompt`, `gen_ai.completion`, `gen_ai.input.messages`, `gen_ai.output.messages`, and `event.body`.

## 3. Secrets & Blast Radius
- **Zero Secret Storage in `.orchestrator/` or `context/`:** Never persist API keys, OAuth tokens, `.env` contents, or SSH private keys in briefs, reports, `state.json`, or `events.jsonl`.
- **Blast Radius Containment:** `PreToolUse` hooks block reads/exfiltration of credential paths (`$HOME/.ssh`, `$HOME/.aws`, `.env*`, cloud credentials) and network exfiltration commands from autonomous workers; secret scanning runs before every Refinery squash-merge.
- **KMS / External Credentials:** Any cloud deployment gate requires explicit charter scope and `.orchestrator/locks/deploy-<env>` serialization without copying long-lived keys into worktrees.

## 4. Edge Security (CSP / WAF / SSRF & Parser Hardening)
- **No `node:vm` Code Execution & Containment (Enforced by `GDE-003`–`GDE-006`):** `interactive-architecture-guide` never executes JS via `node:vm`; `parser.mjs` uses an `O(N)` fresh-regex cursor loop (`extractScriptBlocks`) that rejects raw `</script`, raw `<!--`, and unclosed `<script>` tags, fails closed under `GDE-005` when missing, and enforces macOS-safe `isInsideDir()` containment on multi-file scenarios, local scripts, and `GDE-006` repo paths. Shared `isExternalUri()` in `parser.mjs`/`rules.mjs` rejects non-HTTP schemes (`data:`, `file:`, `javascript:`), HTML-entity obfuscation, and `//`/`\\` URLs; `single-file-starter.html` guards SVG coordinates with `num()`, `&#39;` escaping, and `getTotalLength()` finiteness checks.
- **Local Loopback Binding, SSRF & Slowloris Safety (Implemented — Slice 3):** `OtlpCollectorServer` binds strictly to `127.0.0.1` (raising `ValueError` on any other host), enforces exact single-header `Host`/`Origin` regex (`403` on `localhost.evil.com` or `Origin: null`), rejects `Transfer-Encoding` (`400`/`501`), requires numeric `Content-Length <= 2 MiB` (`411`/`413`), rejects `NaN`/`Infinity` (`400`), and bounds concurrency (`daemon_threads=True`, `5s` timeout, `16`-handler semaphore). Slice 4 MCP HTTP endpoints must inherit these identical loopback guards.
- **Safe `CTX-017` Git Diff Execution (Implemented — Slice 3):** `rules-drift.mjs` enforces `realpathSync` containment and leading-`-` path filtering, invokes `git` with `--literal-pathspecs`, `--no-ext-diff`, `GIT_OPTIONAL_LOCKS=0`, `GIT_TERMINAL_PROMPT=0`, a `5s` timeout, and `4 MiB` `maxBuffer`.
- **Generated HTML/SVG Hygiene:** Single-file guides forbid remote `<script>`/`<link>`/CDN URLs, forbid unsafe `innerHTML` injection of unescaped paths, and enforce offline/CSP compatibility.

## 5. State, Concurrency, Partitioning & Retry / Idempotency
- **Idempotency & Atomic Writes:** All JSON config/state writes use `tempfile` + `os.replace` (`_write_json_atomic`). `herdr-hud start`, `setup-sidebar` (with backup + `herdr config check` rollback), `orch-guard.py hydrate`, and `install.sh` must be idempotent.
- **Concurrency Safety (Implemented — Slices 2–3):** `event_log.py` protects `.orchestrator/events.jsonl` and materialized `state.json` with advisory `fcntl.flock` on `.orchestrator/.state.lock` (`0o700` dir); `OtlpCollectorServer` isolates FinOps writes into single-writer `<session_dir>/finops.json` under an in-process `threading.Lock` so HUD/Watchdog writes to `state.json` never race.
- **Safe Watchdog Wakeups & Retry / DLQ Semantics:** `lead_is_wakeable` fails closed on `pane_read_detection` errors and never prompts a `working`, `blocked`, or background-active (`bg_shells > 0` or `subagent_count > 0`) Lead; `watchdog_filters.py` applies a 3-state diff filter (`OUTSIDE`/`HEADER`/`HUNK`) before quota matching and handles `jj`/unreadable VCS fingerprints safely; billing exhaustion enters non-wakeable `billing_blocked`; worker `429` hits with unblocked `fallbackKinds[]` persist `quota_failover` (retrying wakeup if Lead is busy, sanitizing labels in `build_failover_prompt`); recoverable cooldowns clamp to `[30, max_quota_cooldown_sec]`; `wake_cooldown_sec` (`180s`) throttles prompts; and a `<= 3` attempt circuit breaker moves chronically failing units to `blocked` while independent DAG branches continue.
- **Socket & Subprocess Resilience (Implemented — Slice 2):** `SocketHerdrClient` verifies `st_uid == os.getuid()`, enforces request timeouts and an `8 MiB` response frame cap on `herdr.sock`, and `AdaptiveHerdrClient` reconnects with exponential backoff (`1..30s`) while falling back cleanly to `SubprocessHerdrClient` on `HerdrTransportError`; custom HUD renderers run with a hard `1.5s` timeout.

## 6. Cost Model & FinOps Budgets
- **Zero-LLM Control Plane Baseline:** `herdr-hud` rendering (1 Hz), `herdr-hud watch`, `herdr-hud otlp`, `validate-context.mjs`, `validate-guide.mjs`, and `orch-guard.py` incur `$0.00` LLM token cost.
- **Tiered Model Cost Control:** `model-routing.json` routes `scout`/`browser` to `fast`, `dev`/`qa`/`docs` to `balanced`/`paired`, and reserves `frontier` strictly for `arch`/`sec`/`rev`/`spike` or retry escalation (`attempts >= 1`).
- **FinOps Budget Circuit Breakers (Implemented — Slice 3):** `OtlpCollectorServer` + `finops_view.py` track cumulative USD spend (including cross-provider failover `genai_cost_usd` accumulation) and cache-hit ratio per unit and per slice; exceeding `budgetUsd` pauses new wave launches (`watchdog.status = "budget_exceeded"`) and surfaces `⚠ BUDGET` in HUD until human approval sets `budget_override_usd`.
