---
id: "changes/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/report"
title: "Completion Report: Slice 3 — OTel FinOps, Multi-Provider Failover & VCS/SDD Expansion"
kind: change
status: archived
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
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# Completion Report: Slice 3 — OTel FinOps, Multi-Provider Failover & VCS/SDD Expansion

[<- Change Overview](README.md) · [Spec](spec.md) · [Gates](gates.md) · [Plan](plan.json)

- **Status:** `archived` (folded into canonical `context/` and archived)
- **Verified Commit:** `dc560c1` (`712eba5..dc560c1`, 8 commits across `c9bd076`, `u01`–`u05`, `u01-fix`, and `u02-fix`)
- **QA Verdict (`u06`):** `PASS` (`227/227` automated tests + all 4 live Gate `G3` checks)
- **Review Verdict (`u07`):** `PASS` after `u01-fix` & `u02-fix` (`0` Blocker, `0` Major remaining; `1` non-blocking Nit `N-03` tracked for Slice 4)

## 1. Delivered Commits

| Unit | Commit | Scope Summary |
|---|---|---|
| Stage 0 | `c9bd076` | Slice 3 change pack, Spike `T4` verification (`127.0.0.1:0` OTLP/HTTP JSON), and pre-Wave-1 `verified_commit` refresh |
| `u04` | `9cd1019` | `interactive-architecture-guide` `m-01` `isExternalUri` (non-HTTP schemes, HTML entities, `\\evil.com`) & `m-02` `O(N)` cursor-loop `extractScriptBlocks` + `"1.0.0"` bump (`27/27` guide tests); `plugin/herdr_sdd_plugin.py` `_safe_id` (`N-01`); `plugin/{harness_audit,doctor}.py` optional `jj` & `otlp` prereqs |
| `u03` | `00b2beb` | `repo-context` multi-backend `CTX-015` (OpenSpec, Spec Kit, Kiro, Beads), `CTX-017` git-aware semantic drift (`--no-git-drift`, active `touches_canonical` exemption, binary `--numstat`), Slice 3 `plan.json` schema (`budgetUsd`, `fallbackKinds`, `vcsMode`), `"1.0.0"` bump (`47/47` repo-context tests) |
| `u01` | `ad51158` | `herdr-hud` local loopback `127.0.0.1` OTLP/HTTP JSON FinOps collector (`otlp_collector.py`, `otlp_accumulator.py`, `finops_view.py`), `finops.json` single-writer isolation, PII-redacted `0o600` rotating `otel-traces.jsonl`, budget circuit breaker (`budgetUsd`/`budget_override_usd`), and watchdog `quota_failover` busy-Lead retry |
| `u02` | `daef2d4` | `herdr-orchestrate` cross-provider `429` failover (`failover_router.py`, cumulative `blockedKinds[]`, unlocked `unit.failover`), pluggable `VcsAdapter` (`GitVcsAdapter` & `JjVcsAdapter`, `vcs-rollback` workspace-isolated default & guarded `--global-op`), Safety 2.0 `.jj/**` control-plane & `jj` shell guards + `.jj/repo/config.toml` excludes |
| `u05` | `1393f60` | 12-source `"1.0.0"` version parity (`tests/test_skill_frontmatter.py`), CI `G3-loc` (`<= 249` lines for `repo-context/scripts/`, `<= 350` elsewhere) + `otlp`/`vcs-rollback` CLI smoke checks, synced `SKILL.md` (`< 24 KB`), `references/*.md`, `README.md`, and Russian `docs/herdr-sdd-guide.md` (`33/33` root tests) |
| `u01-fix` | `07c216d` | `u07` review fixes: `m-01` (`jj` & unreadable VCS watchdog fingerprint), `m-03` (cross-provider failover `genai_cost_usd` accumulation), `N-02` (`sanitize_label` in `build_failover_prompt`) (`69/69` HUD tests) |
| `u02-fix` | `dc560c1` | `u07` review fixes: `M-01` (`jj --config-toml`/`--config` aliases/`--config-file`/`op revert` shell guard hardening), `M-02` (guarded `JjVcsAdapter.rollback` revset protecting `immutable() | bookmarks() | remote_bookmarks() | (working_copies() ~ @)`), `m-02` (dotted & triple-quoted TOML safety in `ensure_jj_excludes`), `m-04` (`hydrate` `defaultFallbackKinds` propagation), `N-01` (`resolve_jj_repo_dir` check & `--` in `_show_del`) (`51/51` orch tests) |

## 2. Verification & Gate Evidence

- **Automated Suites (`227/227` passed, 0 failures, 0 skips):** `bash -n install.sh`, `shellcheck install.sh`, `ruff check --isolated --target-version py310` (0 errors), `tests` (`33`), `herdr-hud/tests` (`69`), `herdr-orchestrate/tests` (`51`), `validate-context.test.mjs` (`47`, including `<= 249` LOC / zero `switch`/`else if`/`let = bool` self-test), `validate-guide.test.mjs` (`27` + starter guide `errors=0 warnings=0`), `G3-loc` (`LOC_OK`), `doctor.py --json` (`ok: true`, `24` harnesses, `jj.ok=true`, `otlp.ok=true`).
- **Live Gates (`G3` passed, 4/4):** raw evidence stored under `.evidence/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/`:
  - `g3-otlp.json`: live `127.0.0.1:0` OTLP collector (`200` on valid `/v1/metrics` & `/v1/traces`; `403` on `localhost.evil.com`; `400` on `Transfer-Encoding: chunked` and `NaN`; `413` on `> 2 MiB`; zero PII leakage; `⚠ BUDGET` HUD badge + `budget_exceeded` watchdog + `budget_override_usd` unpause).
  - `g3-failover.json`: live `orch-guard.py resolve-models --blocked-kind agy` (`failoverFromKind: "agy"`, `blockedKinds: ["agy"]`, `unit.failover` event) + busy-Lead retry and idle-Lead wakeup in `MarathonWatchdog`.
  - `g3-vcs-jj.txt`: live `VcsAdapter` + `orch-guard.py` on both real `git` repo and `.jj/` repo with stateful fake-`jj` shim (`init-worktree`, `verify-branch`, workspace-isolated `vcs-rollback`, guarded `--global-op`), plus live `pre_tool_guard.py` blocking `.jj/repo/config.toml` and `jj git push`.
  - `g3-interop.txt`: live `validate-context.mjs --strict` verifying Spec Kit, Kiro, and Beads single-declared (`exit 0`) & dual-active (`exit 1`, `CTX-015`) plus temp git repo `CTX-017` drift (`exit 1` under `--strict`, `exit 0` with `--no-git-drift`).

## 3. Folded Canonical Docs & Slice 4 Follow-Up

- Folded into: `AGENTS.md`, `context/index.md`, `context/overview/vision.md`, `context/overview/glossary.md`, `context/plan/roadmap.md`, `context/architecture/stack-decision.md`, `context/architecture/architecture.md`, `context/architecture/data-contracts.md`, `context/architecture/guardrails-and-nfr.md`, `context/architecture/conventions.md`, and `context/discussion/open-questions.md` (all 10 canonical docs refreshed to `verified_commit: "dc560c1"`).
- **Deferred Non-Blocking `u07` Nit for Slice 4:**
  1. `N-03`: `skills/interactive-architecture-guide/scripts/lib/parser.mjs` (`readLocalModuleSources`) should record an invalid local script error for `<script src="?query">` / `<script src="#hash">` instead of silently skipping when `cleanSrc` is empty.

## 4. Residual Risks

- `jj` integration was verified via a stateful fake-`jj` shim because `jj` is not installed on the verification host; teams running real `jj` binaries should verify their installed `jj` version's revset syntax via `herdr-sdd-doctor` and `orch-guard.py verify-branch`.
- Non-OTel harnesses remain on `herdr_insights.py` ANSI `source: "estimated"` fallback until those harnesses emit OTLP/HTTP JSON telemetry.
- `.github/workflows/ci.yml` macOS legs (`macos-latest`) execute on GitHub Actions upon push/PR.
