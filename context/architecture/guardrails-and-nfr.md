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
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/src/herdr_hud/sidebar.py
  - skills/repo-context/scripts/lib/rules-structural.mjs
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
updated_at: "2026-12-20"
verified_commit: "2988bf0"
---

# Production Guardrails & FinOps NFRs

[<- Context Index](../index.md)

> Mandatory security, privacy, reliability, and FinOps invariants for `herdr-sdd`.

## 1. AuthN / AuthZ & Tenant Isolation
- **Execution & Scope Boundary:** Every `write` worker runs strictly inside its assigned isolated worktree (`ownedPaths`) and may never modify `immutablePaths`, sibling worktrees, or the main checkout base branch. `readonly` roles (`arch`, `qa`, `sec`, `rev`) never modify tracked files or commit.
- **Pre-Execution Authorization (Slice 2):** Worktree-generated `PreToolUse` hooks + OS sandboxes (`Seatbelt` on macOS, `bubblewrap` on Linux/WSL, `workspace-write` on Codex) enforce scope boundaries *before* tool execution, even when autonomous approval flags are enabled.
- **Human-Only Actions (Fail-Closed):** `git push`, PR/MR creation or merge, production/unchartered deploys, destructive teardown of non-owned resources, credential creation, and IAM/security weakening require explicit human authorization.
- **Herdr Caller Verification:** All `herdr-hud` and orchestration commands verify `HERDR_ENV=1` and valid caller IDs (`HERDR_WORKSPACE_ID`, `HERDR_PANE_ID`) and never mutate unowned panes/tabs.

## 2. Data Residency & PII / Compliance
- **Local-First Residency (GDPR / PII):** All orchestration state, HUD snapshots, OTLP collector metrics, and architecture guides stay 100% local on the developer machine or explicitly configured private SSH host (`herdr --machine`). Zero third-party analytics, beacons, or external CDN loads (`GDE-003`).
- **No Machine-Local Path Leakage:** Repository docs and `plan.json` must never contain user-specific local paths (`CTX-005`).
- **PII & Prompt Redaction:** OTLP collector (Slice 3) records token/cost/timing/tool-name telemetry only and disables raw prompt/response body logging by default.

## 3. Secrets & Blast Radius
- **Zero Secret Storage in `.orchestrator/` or `context/`:** Never persist API keys, OAuth tokens, `.env` contents, or SSH private keys in briefs, reports, `state.json`, or `events.jsonl`.
- **Blast Radius Containment:** `PreToolUse` hooks block reads/exfiltration of credential paths (`$HOME/.ssh`, `$HOME/.aws`, `.env*`, cloud credentials) and network exfiltration commands from autonomous workers; secret scanning runs before every Refinery squash-merge.
- **KMS / External Credentials:** Any cloud deployment gate requires explicit charter scope and `.orchestrator/locks/deploy-<env>` serialization without copying long-lived keys into worktrees.

## 4. Edge Security (CSP / WAF / SSRF & Parser Hardening)
- **No `node:vm` Code Execution:** `interactive-architecture-guide` validator must never execute untrusted/generated JS via `node:vm` (Slice 1 replaces `vm.runInNewContext` with strict JSON parsing of `<script type="application/json" id="guide-data">`).
- **Local Loopback Binding & SSRF Safety:** Local OTLP collector and MCP HTTP endpoints must bind strictly to `127.0.0.1` (never `0.0.0.0`), reject non-loopback `Host`/`Origin` headers, and enforce strict payload size limits (`<= 2 MB`).
- **Generated HTML/SVG Hygiene:** Single-file guides forbid remote `<script>`/`<link>`/CDN URLs, forbid unsafe `innerHTML` injection of unescaped paths, and enforce offline/CSP compatibility.

## 5. State, Concurrency, Partitioning & Retry / Idempotency
- **Idempotency & Atomic Writes:** All JSON config/state writes use `tempfile` + `os.replace` (`_write_json_atomic`). `herdr-hud start`, `setup-sidebar` (with backup + `herdr config check` rollback), `orch-guard.py hydrate`, and `install.sh` must be idempotent.
- **Concurrency Safety (Slice 2):** Protect `.orchestrator/events.jsonl` and materialized `state.json` with advisory `fcntl.flock` locks so concurrent Lead, CLI, and Watchdog updates never cause lost writes.
- **Safe Watchdog Wakeups & Retry / DLQ Semantics:** Watchdog never prompts a `working`, `blocked`, or background-active (`bg_shells > 0` or `subagent_count > 0`) Lead, enforces `wake_cooldown_sec` (`180s`), and applies a `<= 3` attempt circuit breaker moving chronically failing units to `blocked` (dead-letter state) while independent DAG branches continue.
- **Socket & Subprocess Resilience:** Direct Unix socket client (`herdr.sock`) must reconnect with exponential backoff and fall back cleanly to `SubprocessHerdrClient` on protocol mismatch; custom HUD renderers run with a hard `1.5s` timeout.

## 6. Cost Model & FinOps Budgets
- **Zero-LLM Control Plane Baseline:** `herdr-hud` rendering (1 Hz), `herdr-hud watch`, `validate-context.mjs`, `validate-guide.mjs`, and `orch-guard.py` incur `$0.00` LLM token cost.
- **Tiered Model Cost Control:** `model-routing.json` routes `scout`/`browser` to `fast`, `dev`/`qa`/`docs` to `balanced`/`paired`, and reserves `frontier` strictly for `arch`/`sec`/`rev`/`spike` or retry escalation (`attempts >= 1`).
- **FinOps Budget Circuit Breakers (Slice 3):** Local OTLP collector tracks cumulative USD spend and cache-hit ratio per unit and per slice; exceeding configured `budgetUsd` pauses new wave launches and surfaces `⚠ BUDGET` in HUD for human approval.
