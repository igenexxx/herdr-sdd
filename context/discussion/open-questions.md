---
id: discussion/open-questions
title: "Open Questions & Stage 0 Technical Spikes"
kind: canonical
status: active
owns:
  - owner-defaults
  - stage0-spikes
code_refs:
  - rules/AGENTS.md
  - mcp_server/herdr_sdd_mcp.py
  - skills/interactive-architecture-guide/scripts/layout-guide.mjs
  - skills/herdr-hud/src/herdr_hud/herdr_client.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/capacity_guard.py
updated_at: "2026-12-21"
verified_commit: "a6604ce"
---

# Open Questions & Stage 0 Technical Spikes

[<- Context Index](../index.md)

> Every product question MUST declare a `Default` so execution never stalls.
> Every Stage 0 spike MUST declare `If it fails` so fallbacks are pre-approved.

## 1. Product / Owner Questions (With Defaults)

| # | Question | Default |
|---|---|---|
| Q1 | Should Slice 2 target **only** a native Herdr Core/TUI Plugin (`herdr-plugin.toml`) without maintaining client-specific desktop JS widgets? | **Yes — native `herdr-plugin.toml` only** (works across TUI, SSH `--remote`, WSL, Linux, macOS via `herdr plugin install`, and inside desktop clients); rich graphical DAG/architecture UI is delivered via cross-client MCP Apps in Slice 4. |
| Q2 | What should `rules/AGENTS.md` trigger on when `HERDR_ENV=1`? | Default to `herdr-orchestrate` for mutating features, multi-file bugfixes, refactors, migrations, and multi-step deliveries; explicitly exempt pure read-only research, Q&A, and single-pane codebase audits unless the user requests parallel tabs. |
| Q3 | Should OS-level sandboxing (`Seatbelt`/`bubblewrap`/`workspace-write`) + `PreToolUse` hooks be enabled by default in Slice 2 for autonomous workers? | **Yes — enabled by default** when supported by the target harness/OS, with explicit opt-out `--no-sandbox` logged to `decisions.md` and automatic fallback warning when kernel namespaces are unavailable. |
| Q4 | How should Jujutsu (`jj`) support be exposed in Slice 3? | Opt-in via `plan.json` (`"vcsMode": "jj"`) or auto-detected when `.jj/` exists in repo root, keeping `git worktree` as the universal default. |
| Q5 | Which runtime should host the Slice 4 thin local MCP server (`herdr-sdd-mcp`)? | Python `3.10+` stdlib stdio + loopback Streamable HTTP facade (co-located with `herdr-hud` and `orch-guard.py`, delegating Node validators via subprocess) to avoid adding npm packages. |

## 2. Technical Spikes (Stage 0 Verification)

| # | Check | Why It Matters | If it fails |
|---|---|---|---|
| T1 | Verify Herdr `0.9.5` Unix socket (`herdr.sock`) Protocol 22 wire framing (newline-delimited vs length-prefixed JSON) and live `EventsSubscribeParams` (`PaneAgentStatusChangedEvent`, `PaneOutputMatchedEvent`). | Slice 2 eliminates 1 Hz subprocess forks by switching `HerdrPort` to persistent socket subscriptions. | Keep `SubprocessHerdrClient` as primary and use a single background `herdr agent wait` / `herdr pane wait-output` multiplexer until Herdr publishes a stable socket framing spec. |
| T2 | Verify `herdr plugin link .` with a minimal `herdr-plugin.toml` declaring `actions`, `events`, `panes` (`popup`/`split`), and `link_handlers` on Linux/WSL and macOS. | Ensures exact TOML field names match Herdr `0.9.5` loader without warnings in `herdr plugin list`. | Inspect `herdr plugin log` / `herdr api schema --json` and restrict v1 manifest strictly to validated `actions` and `panes` fields while documenting unsupported keys. |
| T3 | Verify `PreToolUse` hook payload schema & exit-code blocking behavior across installed harnesses (`claude`, `agy`, `copilot`, `codex`) when combined with autonomous approval flags. | Slice 2 relies on pre-execution hooks to block out-of-scope edits, `immutablePaths`, and `git push` before execution. | Ship full `PreToolUse` enforcement for verified harnesses first, and mark unsupported kinds as `post-hoc-only` with mandatory Refinery `verify-branch` + OS sandbox. |
| T4 | Verify OTLP/HTTP JSON payloads emitted by `CLAUDE_CODE_ENABLE_TELEMETRY=1`, Codex CLI, and Antigravity hooks against a stdlib `127.0.0.1` HTTP server. | Slice 3 FinOps HUD depends on accurate token, cache-read, and cost extraction with zero external deps. | Support JSON metrics/logs per verified provider and retain `herdr_insights.py` ANSI parsing as automatic `estimated` fallback for non-OTel harnesses. |
| T5 | Verify zero-runtime-overhead compile-time `ELK.js` layout generation producing clean orthogonal SVG coordinates consumable by `interactive-architecture-guide` single-file HTML. | Slice 4 aims to eliminate manual LLM coordinate guessing on 15+ node architecture graphs. | Keep optional external generator script (`scripts/layout-elk.mjs`) strictly opt-in while retaining the tiered grid layout spec as default. |
| T6 | Verify non-persistent per-session MCP server suppression flags on installed harnesses (`agy --settings`, etc.) so non-browser workers skip unnecessary global MCP servers. | Reduces per-worker RAM footprint (`12–21` MCP child processes per `agy` tree) without mutating global user config. | Do NOT emit unverified flags in `capacity_guard.py`; emit an advisory warning when `workerMcpProfile == "minimal"` and rely on Layers 1–3 (`maxLiveWorkers`, `maxGlobalAgents`, `minAvailableMemMb`, reusable slot pool, 6-predicate auto-reaper). |

## 3. Measured Spike Results

| # | Check | Measured Result | Decision Taken |
|---|---|---|---|
| T1 | Herdr `0.9.5` Protocol 22 socket framing (`herdr.sock`) | Verified live against `$HERDR_SOCKET_PATH`: NDJSON (`\n`) over `AF_UNIX` `SOCK_STREAM` with `{"id","method","params"}`. Unary RPCs (`ping`, `session.snapshot`, `pane.process_info`, `pane.read` with `format:"text"`) follow 1-request/1-response then server close. Streaming `events.subscribe` returns `{"result":{"type":"subscription_started"}}` and stays open pushing NDJSON events (`pane.updated`, `pane.agent_detected`, `pane.agent_status_changed` requiring `pane_id`, `pane.output_matched` requiring `pane_id`+`source`+`match`). | Build `SocketHerdrClient` using short-lived per-RPC `AF_UNIX` sockets (zero subprocess forks) + persistent `HerdrEventStream` subscription reader with exponential reconnect and automatic fallback to `SubprocessHerdrClient`. |
| T2 | Herdr `0.9.5` native plugin link (`herdr-plugin.toml`) | Verified live `herdr plugin link`, `plugin list`, `plugin action list`, `plugin action invoke <plugin_id>.<action_id>`, `plugin log`, `plugin unlink` with **0 warnings**. Exact TOML keys: top-level `id`, `name`, `version`, `description`, `min_herdr_version`, `platforms`; `[[actions]]` uses `id` (not `action_id`); `[[events]]` requires dot-notation (`pane.agent_status_changed`, `pane.exited`, `workspace.created`); `[[panes]]` supports `popup`/`split`/`overlay` with `%` or integer sizes; `[[startup]]` and `[[link_handlers]]` validated. Runtime `PWD` is `$HERDR_PLUGIN_ROOT` and workspace CWD arrives via `HERDR_PLUGIN_CONTEXT_JSON` (`focused_pane_cwd`, `workspace_cwd`). | Ship native `herdr-plugin.toml` at repo root with Python entrypoint `plugin/herdr_sdd_plugin.py` + `plugin/doctor.py` resolving workspace CWD from `HERDR_PLUGIN_CONTEXT_JSON`. |
| T3 | Harness `PreToolUse` hook parity, OS sandbox & native worktrees | Verified `bwrap` operational on Linux; `agy --help` confirms `--sandbox` + `--settings`; `herdr worktree create --branch --base --path --no-focus --trust-repository` confirmed; Herdr `0.9.5` exposes 24 `--kind` values and 18 `herdr integration` targets. Critical dialect split verified from Antigravity hook contract: `agy` workspace `.agents/hooks.json` `PreToolUse` receives camelCase `toolCall` and **fails open on non-zero exit** — blocking requires exit `0` + `{"decision":"deny","reason":"..."}` on stdout; `claude` (`.claude/settings.local.json`) and `copilot` (`.github/hooks/*.json`) block via exit code `2` + stderr; other kinds fall back to OS sandbox + mandatory Refinery `verify-branch` (`post-hoc-only`). Also observed `agy plugin validate . --strict` warning that `skills/herdr-orchestrate/SKILL.md` is 39.8 KB (> 24 KB truncation threshold). | Implement dialect-aware `pre_tool_guard.py` (`--dialect agy|claude|copilot|auto`) + `safety_hooks.py` (excluding untracked generated hook configs via git `info/exclude`) + OS sandbox flags; split `skills/herdr-orchestrate/SKILL.md` into `references/` under 24 KB in Slice 2. |
| T4 | OTLP/HTTP JSON payload capture (`127.0.0.1` stdlib collector) | **Resolved & Shipped (Slice 3):** Validated stdlib `ThreadingHTTPServer` on `127.0.0.1:0` against Claude Code `/v1/metrics` (`claude_code.token.usage`, `claude_code.cost.usage`, `gen_ai.client.token.usage`) and OTel GenAI `/v1/traces` (`gen_ai.usage.*`) fixtures; live Gate `G3-otlp` verified `200` on valid loopback POSTs, `403` on `localhost.evil.com`, `400` on `Transfer-Encoding: chunked` & `NaN`, `413` on `> 2 MiB`, zero PII leakage, `⚠ BUDGET` HUD badge, and `budget_override_usd` unpause. | Shipped in Slice 3 (`otlp_collector.py`, `otlp_accumulator.py`, `finops_view.py`, `herdr-hud otlp`) with single-writer `finops.json`, `0o600` rotating `otel-traces.jsonl`, and `estimated` ANSI fallback for non-OTel harnesses. |
| T5 | Compile-time `ELK.js` SVG layout check | **Resolved & Shipped (Slice 4):** Verified live with `elkjs/lib/elk.bundled.js` loaded dynamically via `pathToFileURL` (`89.9 ms` on a 2-group, 5-node, 5-edge orthogonal graph; `952x208`), confirming ELK attaches edges to the lowest common ancestor (LCA) container frame while cross-group edges use root coordinates. Live Gate `G4-visual` confirmed 0 overlaps, `0.00px` max intra-group LCA edge error, and `validate-guide.mjs --strict` (`errors=0, warnings=0`) on both `--engine builtin` and `--engine elk`; `G4-remote` & `G4-release` confirmed `herdr --machine` allowlist planning and `agy plugin validate` (`mcpServers: 1`, `skills: 4`, 0 MCP warnings). | Shipped in Slice 4 (`v2.0.0`): `layout-guide.mjs` (`builtin` zero-dep default + optional `elk-adapter.mjs` with recursive container & true LCA edge translation and `ROOT_CONTAINER_ID = '$root'`), `remote_machine.py` (`probe-machines`/`remote-plan`), and `mcp_server/` registered via `mcp_config.json` + inline `mcpServers` in `.claude-plugin/plugin.json`. |
| T6 | Non-persistent per-session MCP suppression (`agy --settings`) | **Resolved — Pre-Approved Fallback Triggered (2026-12-21, `.evidence/2026-12-21-worker-lifecycle-and-oom-guard/g5-spike-t6.txt`):** `agy --settings` accepts session-only `settings.json` keys (`colorScheme`, `model`, `permissions`, `statusLine`, `trustedWorkspaces`), whereas `mcpServers` lives outside `settings.json` in global `mcp_config.json` with no non-persistent per-session MCP disable key (`agy mcp enable/disable` mutates global config). | `capacity_guard.py` does NOT emit unverified flags; it emits an advisory warning when `workerMcpProfile == "minimal"` and enforces Layers 1–3 (`maxLiveWorkers`, `maxGlobalAgents`, `minAvailableMemMb`, reusable slot pool, 6-predicate auto-reaper). |

## 4. Deferred Follow-Ups (Tracked Outside Active Slices)
- **Adaptive Idle HUD Refresh Tick:** Reduce `1 Hz` polling to event-driven sleep when zero workers are active in a workspace.
- **MCP `sdd_hud_dashboard` Per-Call `repo` Override:** Allow specifying a target `repo` path per tool invocation on `herdr-sdd-mcp`.
