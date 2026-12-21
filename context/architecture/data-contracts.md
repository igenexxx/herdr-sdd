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
  - mcp_config.json
  - .claude-plugin/plugin.json
  - mcp_server/protocol.py
  - mcp_server/http_transport.py
  - mcp_server/tasks.py
  - mcp_server/tool_schemas.py
  - mcp_server/elicitation.py
  - mcp_server/ui_apps.py
  - plugin/doctor.py
  - plugin/resource_audit.py
  - skills/repo-context/schemas/change-plan.schema.json
  - skills/repo-context/schemas/frontmatter.schema.json
  - skills/repo-context/schemas/validator-config.schema.json
  - skills/repo-context/config/validator-rules.json
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/herdr-orchestrate/scripts/capacity_guard.py
  - skills/herdr-orchestrate/scripts/capacity_probes.py
  - skills/herdr-orchestrate/scripts/capacity_slots.py
  - skills/herdr-orchestrate/scripts/session_hibernate.py
  - skills/herdr-orchestrate/scripts/event_log.py
  - skills/herdr-orchestrate/scripts/failover_router.py
  - skills/herdr-orchestrate/scripts/remote_machine.py
  - skills/herdr-orchestrate/scripts/vcs_adapter.py
  - skills/herdr-hud/config/defaults.json
  - skills/herdr-hud/src/herdr_hud/socket_client.py
  - skills/herdr-hud/src/herdr_hud/otlp_collector.py
  - skills/herdr-hud/src/herdr_hud/finops_view.py
  - skills/herdr-hud/src/herdr_hud/resource_guard.py
  - skills/herdr-hud/src/herdr_hud/resource_view.py
  - skills/interactive-architecture-guide/config/validator-rules.json
  - skills/interactive-architecture-guide/scripts/lib/model-parsers.mjs
updated_at: "2026-12-21"
verified_commit: "a6604ce"
---

# Data Contracts, Schemas & Wire Formats

[<- Context Index](../index.md)

## 1. `context/changes/<slug>/plan.json` (Schema v1.0)

Authoritative schema: [change-plan.schema.json](../../skills/repo-context/schemas/change-plan.schema.json) (validated by `CTX-016`).

- **Root keys:** `schemaVersion` (`"1.0"`), `changeSlug` (must equal folder name), `tier` (`"S"|"M"|"L"`), `baseBranch`, `immutablePaths[]`, optional `globalVerifyCmds[]`, `allowTestSkips` (bool), `allowLintSuppressions` (bool), `allowTestDeletions` (bool), `defaultKind`, optional `budgetUsd` (`> 0`), optional `fallbackKinds[]`, optional `vcsMode` (`"auto"|"git"|"jj"`), optional capacity/profile keys (`maxLiveWorkers` `1..32`, `maxGlobalAgents` `1..64`, `minAvailableMemMb` `128..65536`, `reapMergedAfterSec` `10..3600`, `workerMcpProfile` `"full"|"minimal"`), `units[]`.
- **Unit keys:** `id` (`^[a-z][a-z0-9_-]{0,31}$`), `title`, `role`, `mode` (`"write"|"readonly"`), `dependsOn[]`, `readRoute[]` (all paths must exist), `ownedPaths[]` (required & mutually disjoint for concurrent `write` units), `verifyCmds[]` (required for `write`), optional `requiredGates[]`, `browserGate`, `kind`, `modelTier`, `model`, `effort`, `subagentPolicy`, `allowImmutableEdits`, `budgetUsd` (`> 0`), `fallbackKinds[]`, optional `workerMcpProfile` (`"full"|"minimal"`), optional `slotWeight` (`1..4`), optional `machine` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`, no `..`), and optional `remoteCwd` (`^(?:~/|[A-Za-z0-9_])[A-Za-z0-9_./-]{0,255}$`, `maxLength: 257`, no `..` segments or dotdir/local-home prefixes). `validator-rules.json` defines `validWorkerMcpProfiles: ["full", "minimal"]` and `CTX-016` rejects booleans, floats, strings, and out-of-range integers.

## 2. `.orchestrator/` Runtime State Contracts (Git-Ignored)

- **`.orchestrator/state.json`:** hydrated by `orch-guard.py hydrate` and updated atomically via `event_log.py`. Required keys: `leadShift`, `changeSlug`, `planPath`, `tier`, `baseBranch`, `defaultKind`, `vcsMode`, `budgetUsd`, `fallbackKinds[]`, `blockedKinds[]`, `immutablePaths`, `globalVerifyCmds`, `ownedTabs[]`, `ownedPanes[]`, `sessions[]` (including deduplicated per-unit `{unitId, slotId, kind, sessionId, status: "hibernated"|"active", worktree, updatedAt}` summaries), `processes[]`, optional `slots{}` (reusable worker slot pool keyed by `slot-dev-*`/`slot-gate-*` storing `slotId`, `paneId`, `tabId`, `worktree`, `role`, `kind`, `unitId`, `status` `"busy"|"free"|"hibernated"`, optional `sessionId`, `lastUnits[]`, `lastModes{}`, `lastReleasedAt`; `"hibernated"` slots carry `paneId: null`, `tabId: null`, and zero live capacity weight while preserving `lastUnits`/`lastModes`), optional `hibernatedSessions{}` (keyed by `unitId`, storing `unitId`, `slotId`, `role`, `kind`, `sessionId`, `resumeFlag`, `resumeSupported`, `model`, `effort`, `launchFlags[]`, `autoApproveFlags[]`, `sandboxFlags[]`, `worktree`, `branch`, `closedPaneId`, `closedTabId`, `hibernatedAt`, `reason`, optional `fallbackReason`; managed via `orch-guard.py hibernate-slot`, `release-slot --action hibernate`, and `resume-plan [--clear-on-resume]`), `units[]` (preserving `allowImmutableEdits`, `budgetUsd`, `fallbackKinds`, `failoverFromKind`, `failoverExhausted`, `attempts`, `negativeConstraints`, routing flags, pin booleans, and deterministic lifecycle timing `startedAt`/`endedAt`/`durationSec` auto-stamped on active/terminal transitions by `event_log.py`), plus `lastEventSeq`.
- **`model-routing.json` `capacityDefaults`, Terminal `cleanupHint` & Override Guard:** `capacityDefaults` configures `maxLiveWorkers` (`3`), `maxGlobalAgents` (`6`), `minAvailableMemMb` (`1200`), `reapMergedAfterSec` (`60`), and `slotWeightDefault` (`1`). `orch-guard.py record-event` appends an additive `cleanupHint: {action: "hibernate_or_close", unitId, paneId, tabId, worktree}` to stdout JSON whenever a unit transitions to `merged`/`done`/`failed`/`skipped` with a bound pane or tab. `init-worktree` and `claim-slot` reject `--skip-capacity-check` with `REAPABLE_PANES_PRESENT` whenever live idle panes mapped to terminal units remain open unless explicit `--force-override` is passed (recording `forceOverride: true` and `reapableCount` in `.orchestrator/decisions.md` and `events.jsonl`). Memory probes across `capacity_probes.py`, `resource_guard.py`, and `plugin/resource_audit.py` standardize the `source` tag as `"proc_meminfo"` (Linux/WSL), `"vm_stat"` (macOS), or `"unavailable"`.
- **`.orchestrator/harness-capabilities.json` (Schema v2.0):** TTL-cached (`cacheTtlSeconds: 3600`) output of `harness_probe.py` keyed by Herdr `--kind`, storing `binary`, `usable`, `modelFlag`, `effortFlag`, `fallbackFlag`, `autoTierFlag`, `settingsFlag`, `resumeFlag` (`"--conversation"`/`"--resume"`/`null`, probed from `flagProbes.resumeFlag` with automatic cache backfill when missing), `supportedEfforts[]`, `autoApproveFlags[]`, `modelsSubcommand`, `discoveredModels[]`, `classifiedTiers{}`, `warnings[]`.
- **`.orchestrator/events.jsonl` (Implemented — Slices 2–3):** append-only NDJSON event log (`ts`, `seq`, `actor`, `type`, `unitId`, `payload`) synchronized via advisory `fcntl.flock` on `.orchestrator/.state.lock` (`0o700` dir). `materialize_state()` uses a lossless 2-primitive reducer (`payload.snapshot` full replacement + `payload.statePatch`/`payload.unitPatch` deep merge) and tracks `lastEventSeq`; managed via `orch-guard.py record-event` and `rebuild-state`. Cross-provider failover emits `unit.failover` via internal unlocked append inside `resolve-models --blocked-kind <kind>`.
- **`.orchestrator/policies/unit-policy-<unitId>.json` (`0o700` dir):** out-of-worktree `PreToolUse` policy consumed by `pre_tool_guard.py --policy <path> --dialect {agy,claude,copilot}` (resolved to `<primary_repo>/.orchestrator/policies/` on `.jj` workspaces).

## 3. `herdr-hud` Session & Snapshot Contracts

Session artifacts live strictly outside the user repository under `${TMPDIR}/herdr-hud/<workspace>_<pane>/`:
- **`session.json`:** `workspace_id`, `tab_id`, `lead_pane_id`, `hud_pane_id`, `project_dir`, `mode` (`"top-hud"|"sidebar-only"`), `sdd_enabled`, `plan_path`, `started_at`, `worker_tabs[]`.
- **`state.json`:** `goal`, `progress`, `phase`, `steps[]`, `workers{pane_id: {task, name?}}`, `budget_override_usd` (optional runtime human cap override), `watchdog{status, target?, reason?, resume_at?, failed_kind?, fallback_kind?, woke?, stalled_unit?, pane_id?, available_mb?, live_workers?, max_live_workers?, global_agents?, max_global_agents?, reapable_count?, reaped_panes[]?, updated_at}` (statuses include `watching`, `quota_cooldown` clamped to `[30, max_quota_cooldown_sec]` where default is `21600`, `quota_failover`, non-wakeable `billing_blocked`, non-wakeable `budget_exceeded`, `low_memory`, and `worker_limit_exceeded`), plus custom keys from `--state-json`.
- **`defaults.json` `"resources"` & HUD Badges:** validated fail-closed in `config.py` (`max_live_workers: 3`, `max_global_agents: 6`, `min_available_mem_mb: 1200`, `auto_reap_merged: true`, `reap_merged_after_sec: 60`, `ps_probe_timeout_sec: 1.0`, overridable via `herdr-hud watch --no-reap` / `--reap-merged-after-sec`). `resource_view.render_live_resource_badges()` renders watchdog alerts (`⚠ MEM <avail>M`, `⚠ WIP <live>/<max>`, `♻ <N> reaped`) with precedence, falls back on all tiers (`S`/`M`/`L`, including Tier M without `herdr-hud watch`) to in-memory `⚠ WIP <live>/<max>·<N> idle`, and appends `💤 <N> hib` whenever `hibernated_count > 0`.
- **`plugin/doctor.py --json` `.resources`:** optional top-level diagnostic object from `plugin/resource_audit.py` reporting `memAvailableMb`, `memTotalMb`, `swapUsedMb`, `swapTotalMb`, `source` (`"proc_meminfo"|"vm_stat"|"unavailable"`), and `recommendedMaxWorkers` (`max(1, min(4, availableMb // 1200))` or `null`), preserving `ok: true` when unavailable.
- **`otlp.json` (Embedded Auto-OTLP):** collector endpoint metadata (`endpoint`, `port`, `pid`, `started_at`) written by `HudRunner` when embedded OTLP auto-starts on `herdr-hud start` (default on; opt-out via `--no-otlp`) or standalone `herdr-hud otlp`.
- **`finops.json` (Single-Writer — Slice 3):** written atomically exclusively by `OtlpCollectorServer` (`FinOpsAccumulator`, strictly OTLP-sourced with zero harness transcript file reads) and read lock-free by `sdd.py`/`finops_view.py`/`watchdog.py`, storing `source`, `total_usd`, `total_tokens`, `total_input_tokens`, `total_output_tokens`, `total_cache_read_tokens`, `total_cache_creation_tokens`, `cache_hit_ratio`, `by_unit{}` (per-unit tokens & `cost_usd`), `by_slice{}` (per-slice tokens & `cost_usd`), and `updated_at`.
- **`otel-traces.jsonl` (`0o600`, rotating at `10 MiB` — Slice 3):** PII-redacted NDJSON run trace containing only allowlisted metadata (`ts`, `endpoint`, `unit_id`, `model`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens`, `cost_usd`, `span_name`, `duration_ms`, `status_code`).
- **`snapshot.json` (piped to `render.*` on `stdin` at 1 Hz):** `now`, `tick`, `elapsed_sec`, `lead_bg_shells`, `detection{bg_shells, subagent_count, subagents[], tokens_text, model_text}`, `usage_summary`, `otlp_endpoint`, `live_resources{live_workers, max_live_workers, global_agents, max_global_agents, reapable_count, hibernated_count, wip_exceeded}`, `tabs[]`, `ui{view, hide_done, scroll}`, `viewport{cols, canvas_rows, total_rows}`, `session`, `state`, `workers[]`, `herdr_snapshot`.
- **Protocol 22 Unix Socket Transport (`herdr.sock`):** selected via `--transport {auto,socket,subprocess}` or `HERDR_HUD_TRANSPORT` (default `auto`). `SocketHerdrClient` sends newline-delimited JSON `{"id","method","params"}\n` over `AF_UNIX` `SOCK_STREAM` (verifying `st_uid == os.getuid()` and `8 MiB` frame cap); `HerdrEventStream` holds a persistent `events.subscribe` stream waking `HudRunner`/`MarathonWatchdog`; `AdaptiveHerdrClient` falls back to `SubprocessHerdrClient` with `1..30s` exponential backoff on `HerdrTransportError`.

## 4. Native Herdr Plugin Manifest (`herdr-plugin.toml`, Implemented — Slice 2)

Verified Zero-Churn Option A manifest (0 warnings under Herdr `0.9.5+` `herdr plugin link .`; omits global `[[events]]`/`[[startup]]` to avoid cross-workspace subprocess forks):
- **Metadata:** `id = "herdr-sdd"`, `name = "Herdr SDD Stack"`, `version = "2.0.0"`, `description`, `min_herdr_version = "0.9.5"`, `platforms = ["linux", "macos"]`.
- **`[[actions]]`** (`id`, `title`, `description`, `contexts`, `command[]`): `sdd:dashboard`, `sdd:verify-branch`, `sdd:jump-blocked`, `sdd:doctor`, `sdd:open-artifact`.
- **`[[panes]]`** (`id`, `title`, `description`, `placement`, optional `width`/`height`, `command[]`): `sdd-dashboard` (`popup`, `88%` x `78%`) and `sdd-doctor` (`split`).
- **`[[link_handlers]]`** (`id`, `title`, `pattern`, `action`): `sdd-report` (`.orchestrator/report-*.md`) and `sdd-change-pack` (`context/changes/*`) -> `sdd:open-artifact`.
- **Runtime Context & Exact Herdr `0.9.5` CLI Invocations:** Workspace CWD resolves from `HERDR_PLUGIN_CONTEXT_JSON` (`focused_pane_cwd` -> `workspace_cwd` -> `os.getcwd()`). Plugin actions invoke `herdr plugin pane open --plugin herdr-sdd --entrypoint <id> --focus --cwd <ws>` and `herdr agent focus <pane_id>`.

## 5. Local OTLP/HTTP JSON Contract (Implemented — Slice 3)

- `herdr-hud start` (embedded default; `--no-otlp` disables) and standalone `herdr-hud otlp` (`OtlpCollectorServer`) bind strictly to `127.0.0.1:<ephemeral-port>` accepting `POST /v1/metrics` and `POST /v1/traces` (`200` `{"partialSuccess":{}}`).
- Extracts `claude_code.token.usage`, `claude_code.cost.usage`, `gemini_cli.token.usage`, `codex.turn.token_usage`, `codex.turn.v2.token_usage`, `gen_ai.client.token.usage`, `gen_ai.usage.{input,output,cache_read.input,cache_creation.input}_tokens`, `gen_ai.request.model`, and `herdr.unit_id`/`herdr.slice` resource attributes; prefers `/v1/metrics` over `/v1/traces` per unit to prevent double-counting, with unified `build_otlp_env` + `herdr-hud otlp-env` injecting worker OTLP env vars.

## 6. Interactive Architecture Guide Data Contract

- **Single-file mode (`guide/index.html`):** embeds JSON graph payload inside `<script type="application/json" id="guide-data">{"nodes":[],"edges":[],"scenarios":[]}</script>` parsed strictly via `JSON.parse()` (rejecting raw `</script` sequences, raw `<!--`, and unclosed `<script>` tags; failing closed under `GDE-005`; zero `node:vm` execution).
- **Multi-file mode:** `guide/data/manifest.json` + `guide/data/scenarios/<id>.json` with `window.location.protocol === 'file:'` guard banner.
- **Step schema:** `stage`, `title`, `metric`, `nodes[]`, `edges[]`, `what`, `why`, `runtimeCode`, `iacOrConfigCode` (canonical; legacy `cdkCode` fallback alias accepted in `GDE-005`, `GDE-006`, and starter template), `gotcha`, `payload`.
- **Visual 2.0 Layout Model Input (Implemented — Slice 4):** `layout-guide.mjs` parses `.d2` (D2 subset with nested containers & dotted paths), `.c4`/`.likec4` (LikeC4 subset), and `.json` (<= 512 KB, <= 200 nodes, IDs `^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`, rejecting empty `scenarios[].steps: []`) into `{ title, lang, groups[], nodes[], edges[], scenarios[] }`, emitting offline single-file HTML (`< 220 KB`) with `\u003c`-escaped `#guide-data` passing `validate-guide.mjs --strict`.

## 7. `repo-context` External Interop & Semantic Drift Contract (Implemented — Slice 3)

- **`change_backend` (`context/index.md`):** `"repo-context" | "openspec" | "spec-kit" | "kiro" | "beads"`. `validator-rules.json` defines `externalChangeBackends` (`openspec/changes`, `.specify` + `specs`, `.kiro/specs`, `.beads` + `.beads/issues.jsonl`) while retaining `openspecDir` for compatibility; `CTX-015` enforces single-backend SSOT across all 4 external trackers.
- **`CTX-017` Git-Aware Drift (`validator-rules.json` `drift`):** `minChangedCodeRefsForWarn: 1`, `maxDiffLinesBeforeWarn: 50`, severity `"warn"`. Exempts canonical docs listed in active change `touches_canonical`; disable explicitly via `--no-git-drift`.

## 8. Thin Local MCP Server & Cross-Harness Manifests (Implemented — Slice 4)

- **Transports & Headers (`mcp_server/herdr_sdd_mcp.py`, `http_transport.py`):** stdio (newline-delimited JSON-RPC 2.0, `<= 2 MiB` frame cap) and loopback `127.0.0.1` Streamable HTTP (`/mcp`) enforcing `Content-Type: application/json` (`415`), `Host`/`Origin` loopback (`403`), `Mcp-Session-Id` (`MAX_SESSIONS = 64`, `400`/`404`, `DELETE /mcp` termination), and `MCP-Protocol-Version`.
- **Capabilities & Extensions (`protocol.py`, `tasks.py`, `elicitation.py`, `ui_apps.py`):** negotiates `"2025-11-25" | "2025-06-18" | "2026-07-28"`; advertises `tools`, `resources`, `tasks` (`MAX_TASKS = 256`, `pollInterval: 250` ms, `tasks/{get,result,list,cancel,update}`), and `extensions: { "io.modelcontextprotocol/ui": { "mimeTypes": ["text/html;profile=mcp-app"] }, "io.modelcontextprotocol/tasks": {} }`. Exposes 7 thin SDD tools (`sdd_validate_context`, `sdd_validate_guide`, `sdd_doctor`, `sdd_verify_branch`, `sdd_hud_dashboard`, `sdd_architecture_guide`, `sdd_request_approval` §7 Elicitation) and 2 offline MCP Apps (`ui://herdr-sdd/hud-dashboard`, `ui://herdr-sdd/architecture-guide`) speaking `ui/initialize` -> `ui/notifications/initialized`.
- **Cross-Harness Registration:** root `mcp_config.json` (`${PLUGIN_ROOT}/mcp_server/herdr_sdd_mcp.py`) for Antigravity and inline `mcpServers` in `.claude-plugin/plugin.json` (`${CLAUDE_PLUGIN_ROOT}/mcp_server/herdr_sdd_mcp.py`) for Claude Code.
