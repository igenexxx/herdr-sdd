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
  - skills/repo-context/schemas/change-plan.schema.json
  - skills/repo-context/schemas/frontmatter.schema.json
  - skills/repo-context/schemas/validator-config.schema.json
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/herdr-hud/config/defaults.json
  - skills/interactive-architecture-guide/config/validator-rules.json
updated_at: "2026-12-20"
verified_commit: "22a8e71"
---

# Data Contracts, Schemas & Wire Formats

[<- Context Index](../index.md)

## 1. `context/changes/<slug>/plan.json` (Schema v1.0)

Authoritative schema: [change-plan.schema.json](../../skills/repo-context/schemas/change-plan.schema.json) (validated by `CTX-016`).

- **Root keys:** `schemaVersion` (`"1.0"`), `changeSlug` (must equal folder name), `tier` (`"S"|"M"|"L"`), `baseBranch`, `immutablePaths[]`, optional `globalVerifyCmds[]`, `allowTestSkips` (bool), `allowLintSuppressions` (bool), `allowTestDeletions` (bool), `defaultKind`, `units[]`.
- **Unit keys:** `id` (`^[a-z][a-z0-9_-]{0,31}$`), `title`, `role`, `mode` (`"write"|"readonly"`), `dependsOn[]`, `readRoute[]` (all paths must exist), `ownedPaths[]` (required & mutually disjoint for concurrent `write` units), `verifyCmds[]` (required for `write`), optional `requiredGates[]`, `browserGate`, `kind`, `modelTier`, `model`, `effort`, `subagentPolicy`, `allowImmutableEdits`.
- **Planned extensions (Slices 2–3):** optional `budgetUsd` per unit/plan, `fallbackKinds[]` for cross-provider quota failover, `vcsMode` (`"git"|"jj"`), and `sandboxProfile` (`"strict"|"standard"|"container"`).

## 2. `.orchestrator/` Runtime State Contracts (Git-Ignored)

- **`.orchestrator/state.json`:** hydrated by `orch-guard.py hydrate`. Required keys: `leadShift`, `changeSlug`, `planPath`, `tier`, `baseBranch`, `defaultKind`, `immutablePaths`, `globalVerifyCmds`, `ownedTabs[]`, `ownedPanes[]`, `sessions[]`, `processes[]`, `units[]` (preserving `allowImmutableEdits`, `attempts`, `negativeConstraints`, routing flags, and pin booleans).
- **`.orchestrator/harness-capabilities.json` (Schema v2.0):** TTL-cached (`cacheTtlSeconds: 3600`) output of `harness_probe.py` keyed by Herdr `--kind`, storing `binary`, `usable`, `modelFlag`, `effortFlag`, `fallbackFlag`, `autoTierFlag`, `settingsFlag`, `supportedEfforts[]`, `autoApproveFlags[]`, `modelsSubcommand`, `discoveredModels[]`, `classifiedTiers{}`, `warnings[]`.
- **`.orchestrator/events.jsonl` (Target — Slice 2):** append-only NDJSON event log synchronized via `fcntl.flock` (`ts`, `seq`, `actor`, `type`, `unitId`, `payload`). `state.json` becomes an atomically materialized view rebuilt deterministically from `events.jsonl`.

## 3. `herdr-hud` Session & Snapshot Contracts

Session artifacts live strictly outside the user repository under `${TMPDIR}/herdr-hud/<workspace>_<pane>/`:
- **`session.json`:** `workspace_id`, `tab_id`, `lead_pane_id`, `hud_pane_id`, `project_dir`, `mode` (`"top-hud"|"sidebar-only"`), `sdd_enabled`, `plan_path`, `started_at`, `worker_tabs[]`.
- **`state.json`:** `goal`, `progress`, `phase`, `steps[]`, `workers{pane_id: {task, name?}}`, `watchdog{status, target?, reason?, resume_at?, stalled_unit?, pane_id?, updated_at}` (statuses include `watching`, `quota_cooldown` clamped to `[30, max_quota_cooldown_sec]` where `max_quota_cooldown_sec` defaults to `21600`, and non-wakeable `billing_blocked`), plus custom keys from `--state-json` and (Slice 3) `finops{total_usd, by_unit{}, cache_hit_ratio}`.
- **`snapshot.json` (piped to `render.*` on `stdin` at 1 Hz):** `now`, `tick`, `elapsed_sec`, `lead_bg_shells`, `detection{bg_shells, subagent_count, subagents[], tokens_text, model_text}`, `tabs[]`, `ui{view, hide_done, scroll}`, `viewport{cols, canvas_rows, total_rows}`, `session`, `state`, `workers[]`, `herdr_snapshot`.

## 4. Native Herdr Plugin Manifest (`herdr-plugin.toml`, Target — Slice 2)

Conforms to Herdr `0.9.5+` Protocol 22 `InstalledPluginInfo` schema:
- Metadata: `plugin_id = "herdr-sdd"`, `name`, `version`, `min_herdr_version = "0.9.5"`, `platforms = ["linux", "macos"]`.
- `[[actions]]`: `action_id`, `title`, `command`, `contexts` (`global|workspace|tab|pane|selection`).
- `[[events]]`: `on` (Herdr event name), `command` (invoked with `HERDR_BIN_PATH` and event context).
- `[[panes]]`: `id`, `title`, `command`, `placement` (`overlay|popup|split|tab|zoomed`), optional `width`/`height`.
- `[[startup]]`: background/sidebar init hook.
- `[[link_handlers]]`: `id`, `title`, `pattern` (e.g. `.orchestrator/report-*.md`, `context/changes/*`), `action`.

## 5. Local OTLP/HTTP JSON Contract (Target — Slice 3)

- Binds strictly to `127.0.0.1:<ephemeral-port>`, accepting standard OpenTelemetry OTLP/HTTP JSON (`POST /v1/metrics`, `POST /v1/traces`).
- Extracts `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, `gen_ai.request.model`, `claude_code.cost.usage`, and `herdr.unit_id` resource attribute.

## 6. Interactive Architecture Guide Data Contract

- **Single-file mode (`guide/index.html`):** embeds JSON graph payload inside `<script type="application/json" id="guide-data">{"nodes":[],"edges":[],"scenarios":[]}</script>` parsed strictly via `JSON.parse()` (rejecting raw `</script` sequences and failing closed under `GDE-005` when missing; zero `node:vm` execution).
- **Multi-file mode:** `guide/data/manifest.json` + `guide/data/scenarios/<id>.json` with `window.location.protocol === 'file:'` guard banner.
- **Step schema:** `stage`, `title`, `metric`, `nodes[]`, `edges[]`, `what`, `why`, `runtimeCode`, `iacOrConfigCode` (canonical; legacy `cdkCode` fallback alias accepted in `GDE-005`, `GDE-006`, and starter template), `gotcha`, `payload`.
