---
id: architecture/data-contracts
title: "Data Contracts, Schemas & Wire Formats"
kind: canonical
status: active
owns:
  - data-contracts
  - json-schemas
  - wire-formats
code_refs:
  - herdr-plugin.toml
  - skills/repo-context/schemas/change-plan.schema.json
  - skills/repo-context/schemas/frontmatter.schema.json
  - skills/repo-context/schemas/validator-config.schema.json
  - skills/repo-context/config/validator-rules.json
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/herdr-orchestrate/scripts/failover_router.py
  - skills/herdr-orchestrate/scripts/vcs_adapter.py
  - skills/herdr-hud/config/defaults.json
  - skills/herdr-hud/src/herdr_hud/socket_client.py
  - skills/herdr-hud/src/herdr_hud/otlp_collector.py
  - skills/herdr-hud/src/herdr_hud/finops_view.py
  - skills/interactive-architecture-guide/config/validator-rules.json
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# Data Contracts, Schemas & Wire Formats

[<- Context Index](../index.md)

## 1. `context/changes/<slug>/plan.json` (Schema v1.0)

Authoritative schema: [change-plan.schema.json](../../skills/repo-context/schemas/change-plan.schema.json) (validated by `CTX-016`).

- **Root keys:** `schemaVersion` (`"1.0"`), `changeSlug` (must equal folder name), `tier` (`"S"|"M"|"L"`), `baseBranch`, `immutablePaths[]`, optional `globalVerifyCmds[]`, `allowTestSkips` (bool), `allowLintSuppressions` (bool), `allowTestDeletions` (bool), `defaultKind`, optional `budgetUsd` (`> 0`), optional `fallbackKinds[]`, optional `vcsMode` (`"auto"|"git"|"jj"`), `units[]`.
- **Unit keys:** `id` (`^[a-z][a-z0-9_-]{0,31}$`), `title`, `role`, `mode` (`"write"|"readonly"`), `dependsOn[]`, `readRoute[]` (all paths must exist), `ownedPaths[]` (required & mutually disjoint for concurrent `write` units), `verifyCmds[]` (required for `write`), optional `requiredGates[]`, `browserGate`, `kind`, `modelTier`, `model`, `effort`, `subagentPolicy`, `allowImmutableEdits`, `budgetUsd` (`> 0`), `fallbackKinds[]`.

## 2. `.orchestrator/` Runtime State Contracts (Git-Ignored)

- **`.orchestrator/state.json`:** hydrated by `orch-guard.py hydrate` and updated atomically via `event_log.py`. Required keys: `leadShift`, `changeSlug`, `planPath`, `tier`, `baseBranch`, `defaultKind`, `vcsMode`, `budgetUsd`, `fallbackKinds[]`, `blockedKinds[]`, `immutablePaths`, `globalVerifyCmds`, `ownedTabs[]`, `ownedPanes[]`, `sessions[]`, `processes[]`, `units[]` (preserving `allowImmutableEdits`, `budgetUsd`, `fallbackKinds`, `failoverFromKind`, `failoverExhausted`, `attempts`, `negativeConstraints`, routing flags, and pin booleans), plus `lastEventSeq`.
- **`.orchestrator/harness-capabilities.json` (Schema v2.0):** TTL-cached (`cacheTtlSeconds: 3600`) output of `harness_probe.py` keyed by Herdr `--kind`, storing `binary`, `usable`, `modelFlag`, `effortFlag`, `fallbackFlag`, `autoTierFlag`, `settingsFlag`, `supportedEfforts[]`, `autoApproveFlags[]`, `modelsSubcommand`, `discoveredModels[]`, `classifiedTiers{}`, `warnings[]`.
- **`.orchestrator/events.jsonl` (Implemented — Slices 2–3):** append-only NDJSON event log (`ts`, `seq`, `actor`, `type`, `unitId`, `payload`) synchronized via advisory `fcntl.flock` on `.orchestrator/.state.lock` (`0o700` dir). `materialize_state()` uses a lossless 2-primitive reducer (`payload.snapshot` full replacement + `payload.statePatch`/`payload.unitPatch` deep merge) and tracks `lastEventSeq`; managed via `orch-guard.py record-event` and `rebuild-state`. Cross-provider failover emits `unit.failover` via internal unlocked append inside `resolve-models --blocked-kind <kind>`.
- **`.orchestrator/policies/unit-policy-<unitId>.json` (`0o700` dir):** out-of-worktree `PreToolUse` policy consumed by `pre_tool_guard.py --policy <path> --dialect {agy,claude,copilot}` (resolved to `<primary_repo>/.orchestrator/policies/` on `.jj` workspaces).

## 3. `herdr-hud` Session & Snapshot Contracts

Session artifacts live strictly outside the user repository under `${TMPDIR}/herdr-hud/<workspace>_<pane>/`:
- **`session.json`:** `workspace_id`, `tab_id`, `lead_pane_id`, `hud_pane_id`, `project_dir`, `mode` (`"top-hud"|"sidebar-only"`), `sdd_enabled`, `plan_path`, `started_at`, `worker_tabs[]`.
- **`state.json`:** `goal`, `progress`, `phase`, `steps[]`, `workers{pane_id: {task, name?}}`, `budget_override_usd` (optional runtime human cap override), `watchdog{status, target?, reason?, resume_at?, failed_kind?, fallback_kind?, woke?, stalled_unit?, pane_id?, updated_at}` (statuses include `watching`, `quota_cooldown` clamped to `[30, max_quota_cooldown_sec]` where default is `21600`, `quota_failover`, non-wakeable `billing_blocked`, and non-wakeable `budget_exceeded`), plus custom keys from `--state-json`.
- **`finops.json` (Single-Writer — Slice 3):** written atomically exclusively by `OtlpCollectorServer` (`FinOpsAccumulator`) and read lock-free by `sdd.py`/`finops_view.py`/`watchdog.py`, storing `source`, `total_usd`, `total_input_tokens`, `total_output_tokens`, `total_cache_read_tokens`, `total_cache_creation_tokens`, `cache_hit_ratio`, `by_unit{}` (per-unit tokens & `cost_usd`), and `updated_at`.
- **`otel-traces.jsonl` (`0o600`, rotating at `10 MiB` — Slice 3):** PII-redacted NDJSON run trace containing only allowlisted metadata (`ts`, `endpoint`, `unit_id`, `model`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens`, `cost_usd`, `span_name`, `duration_ms`, `status_code`).
- **`snapshot.json` (piped to `render.*` on `stdin` at 1 Hz):** `now`, `tick`, `elapsed_sec`, `lead_bg_shells`, `detection{bg_shells, subagent_count, subagents[], tokens_text, model_text}`, `tabs[]`, `ui{view, hide_done, scroll}`, `viewport{cols, canvas_rows, total_rows}`, `session`, `state`, `workers[]`, `herdr_snapshot`.
- **Protocol 22 Unix Socket Transport (`herdr.sock`):** selected via `--transport {auto,socket,subprocess}` or `HERDR_HUD_TRANSPORT` (default `auto`). `SocketHerdrClient` sends newline-delimited JSON `{"id","method","params"}\n` over `AF_UNIX` `SOCK_STREAM` (verifying `st_uid == os.getuid()` and `8 MiB` frame cap); `HerdrEventStream` holds a persistent `events.subscribe` stream waking `HudRunner`/`MarathonWatchdog`; `AdaptiveHerdrClient` falls back to `SubprocessHerdrClient` with `1..30s` exponential backoff on `HerdrTransportError`.

## 4. Native Herdr Plugin Manifest (`herdr-plugin.toml`, Implemented — Slice 2)

Verified Zero-Churn Option A manifest (0 warnings under Herdr `0.9.5+` `herdr plugin link .`; omits global `[[events]]`/`[[startup]]` to avoid cross-workspace subprocess forks):
- **Metadata:** `id = "herdr-sdd"`, `name = "Herdr SDD Stack"`, `version = "1.0.0"`, `description`, `min_herdr_version = "0.9.5"`, `platforms = ["linux", "macos"]`.
- **`[[actions]]`** (`id`, `title`, `description`, `contexts`, `command[]`): `sdd:dashboard`, `sdd:verify-branch`, `sdd:jump-blocked`, `sdd:doctor`, `sdd:open-artifact`.
- **`[[panes]]`** (`id`, `title`, `description`, `placement`, optional `width`/`height`, `command[]`): `sdd-dashboard` (`popup`, `88%` x `78%`) and `sdd-doctor` (`split`).
- **`[[link_handlers]]`** (`id`, `title`, `pattern`, `action`): `sdd-report` (`.orchestrator/report-*.md`) and `sdd-change-pack` (`context/changes/*`) -> `sdd:open-artifact`.
- **Runtime Context & Exact Herdr `0.9.5` CLI Invocations:** Workspace CWD resolves from `HERDR_PLUGIN_CONTEXT_JSON` (`focused_pane_cwd` -> `workspace_cwd` -> `os.getcwd()`). Plugin actions invoke `herdr plugin pane open --plugin herdr-sdd --entrypoint <id> --focus --cwd <ws>` and `herdr agent focus <pane_id>`.

## 5. Local OTLP/HTTP JSON Contract (Implemented — Slice 3)

- `herdr-hud otlp` (`OtlpCollectorServer`) binds strictly to `127.0.0.1:<ephemeral-port>` accepting `POST /v1/metrics` and `POST /v1/traces` (`200` `{"partialSuccess":{}}`).
- Extracts `claude_code.token.usage`, `claude_code.cost.usage`, `gen_ai.client.token.usage`, `gen_ai.usage.{input,output,cache_read.input,cache_creation.input}_tokens`, `gen_ai.request.model`, and `herdr.unit_id` resource attribute; prefers `/v1/metrics` over `/v1/traces` per unit to prevent double-counting, with `build_otlp_env(endpoint, unit_id)` injecting worker OTLP env vars.

## 6. Interactive Architecture Guide Data Contract

- **Single-file mode (`guide/index.html`):** embeds JSON graph payload inside `<script type="application/json" id="guide-data">{"nodes":[],"edges":[],"scenarios":[]}</script>` parsed strictly via `JSON.parse()` (rejecting raw `</script` sequences, raw `<!--`, and unclosed `<script>` tags; failing closed under `GDE-005`; zero `node:vm` execution).
- **Multi-file mode:** `guide/data/manifest.json` + `guide/data/scenarios/<id>.json` with `window.location.protocol === 'file:'` guard banner.
- **Step schema:** `stage`, `title`, `metric`, `nodes[]`, `edges[]`, `what`, `why`, `runtimeCode`, `iacOrConfigCode` (canonical; legacy `cdkCode` fallback alias accepted in `GDE-005`, `GDE-006`, and starter template), `gotcha`, `payload`.

## 7. `repo-context` External Interop & Semantic Drift Contract (Implemented — Slice 3)

- **`change_backend` (`context/index.md`):** `"repo-context" | "openspec" | "spec-kit" | "kiro" | "beads"`. `validator-rules.json` defines `externalChangeBackends` (`openspec/changes`, `.specify` + `specs`, `.kiro/specs`, `.beads` + `.beads/issues.jsonl`) while retaining `openspecDir` for compatibility; `CTX-015` enforces single-backend SSOT across all 4 external trackers.
- **`CTX-017` Git-Aware Drift (`validator-rules.json` `drift`):** `minChangedCodeRefsForWarn: 1`, `maxDiffLinesBeforeWarn: 50`, severity `"warn"`. Exempts canonical docs listed in active change `touches_canonical`; disable explicitly via `--no-git-drift`.
