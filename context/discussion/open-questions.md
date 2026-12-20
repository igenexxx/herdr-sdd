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
  - skills/herdr-hud/src/herdr_hud/herdr_client.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
updated_at: "2026-12-20"
verified_commit: "2988bf0"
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

## 3. Measured Spike Results

| # | Check | Measured Result | Decision Taken |
|---|---|---|---|
| T1 | Herdr `0.9.5` Protocol 22 schema check (`herdr api schema --json`) | Confirmed `EventsSubscribeParams`, `PaneAgentStatusChangedEvent`, `PaneOutputMatchedEvent`, `LayoutApplyParams`, `AgentViewSetParams`, and `InstalledPluginInfo` exist in Protocol 22; wire framing check pending Slice 2 Stage 0. | Proceed with Slice 2 Socket spike `T1` before coding `SocketHerdrClient`. |
| T2 | Herdr `0.9.5` plugin CLI check (`herdr plugin --help`) | Confirmed `install`, `uninstall`, `update`, `link`, `unlink`, `enable`, `disable`, `list`, `config-dir`, `action`, `log`, `pane` exist natively in `0.9.5`; manifest load test pending Slice 2 Stage 0. | Confirmed native `herdr-plugin.toml` architecture for Slice 2. |
| T3 | Harness `PreToolUse` hook parity | Pending Slice 2 Stage 0. | Pending. |
| T4 | OTLP/HTTP JSON payload capture | Pending Slice 3 Stage 0. | Pending. |
| T5 | Compile-time `ELK.js` SVG layout check | Pending Slice 4 Stage 0. | Pending. |
