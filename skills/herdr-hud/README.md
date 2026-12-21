# herdr-hud

Adaptive **Top Horizontal Generative HUD** (Variant A) + **Native Herdr Sidebar Telemetry** (Variant B) for [Herdr](https://herdr.dev) (`0.9.5+`).

## Why

- **Zero horizontal width loss:** puts a `20%` (`6–10` row) live status strip *above* your chat pane via `herdr pane split --direction down` + `herdr pane swap`, leaving 100% of terminal columns for diffs, tables, and chat below.
- **Two-layer reliability + creative freedom:**
  - **Layer 1 (Row 1 — Pulse Bar):** rendered natively by `herdr-hud` from live `herdr api snapshot` (goal, elapsed time, worker badges with spinners & `BLOCKED` alerts across the current workspace, linked worktrees, and `--worker` tracked panes, preferring dynamic `herdr pane rename` labels). Always accurate even if no custom renderer exists or if a script errors.
  - **Layer 2 / Full-Pane Generative Canvas:** by default, the coding agent writes a tiny task-specific `render.py` (keeping Row 1 Pulse Bar) or `full_render.py` (taking over 100% of the top pane `HUD_TOTAL_ROWS × HUD_COLS` — also `.mjs`/`.js`/`.sh`/`board.*`) into the session temp directory (`$TMPDIR/herdr-hud/...`, keeping git repos clean) **before** starting main edits or spawning workers, with full freedom over layout and widgets (multi-column Bento panels, Kanban lanes, DAGs, sparklines, heatmaps, tables). `HUD_PROJECT_DIR` points at the repo root and `HUD_SRC_DIR` is prepended to `PYTHONPATH` (optional helpers: `pad_ansi`, `columns`, `sparkline`, `format_progress_bar`, `style`, `render_sdd_dashboard`). Runs at `1 Hz` locally for **$0 LLM tokens**, with strict ANSI/Unicode viewport clipping, built-in fallback (used only for trivial tasks or when custom telemetry adds nothing, plus opt-in `--sdd`), and zero flicker (alternate screen + DEC synchronized output).
- **Interactive keyboard controls (when the top HUD pane is focused):** `1`–`4` / `Tab` / `←` `→` switch views, `h` toggles completed (`done`) items, `j` / `k` (or `↑` `↓`) scroll lists, `r` refreshes immediately, and `q` closes the HUD pane.
- **Native Herdr Sidebar fallback & mirror:** automatically pushes `$goal`, `$progress`, and per-worker `$task` + `working` state labels via `herdr workspace report-metadata` and `herdr pane report-metadata`. On short screens (`< 28` rows), skips splitting and runs purely in the native sidebar.
- **Unified embedded OTLP FinOps collector & Budget Breaker (`herdr-hud start` / `otlp-env` / `otlp`):** `herdr-hud start` automatically launches an embedded `127.0.0.1`-only OTLP/HTTP JSON collector (`<session_dir>/otlp.json`, disable with `--no-otlp`) so Layer 1 Pulse Bar and SDD dashboards display aggregated unit, slice (`by_slice`), and session tokens/USD (`Σ <tok> · $<usd>`) instead of screen-scraped fragments. Export unified harness env vars (Claude Code, Gemini CLI, Codex/OTEL) via `herdr-hud otlp-env --unit <uid> [--slice <slug>] --format shell|json`. Completed worker badges, SDD unit durations (`durationSec`), and completed sessions (`ended_at`) freeze automatically on completion.
- **Remote machine unit badges & MCP App mirror:** SDD unit rows render sanitized `@<machine>` badges (`format_machine_badge`, `<= 20` chars) for `herdr --machine` workers and skip local-pane `stale` flips and local `git diff` probes when `unit.machine` is set. Hosts supporting MCP Apps can also view the live SDD dashboard via `herdr-sdd-mcp` (`sdd_hud_dashboard` -> `ui://herdr-sdd/hud-dashboard`).

## Quick Start

```bash
# 1. One-time: add $goal / $progress / $task tokens to ~/.config/herdr/config.toml
#    (unused tokens auto-hide whenever no HUD session is running)
herdr-hud setup-sidebar

# 2. Inside any Herdr pane: start the adaptive HUD
herdr-hud start --goal "Migrate auth module"

# 3. Update progress & register background workers
herdr-hud update \
  --progress "██████░░░░ 60% (12/20)" \
  --phase "Updating tests" \
  --worker "w9:p2=fix jwt tests"

# 4. Export unified OTLP env into any worker pane (embedded collector auto-starts with `herdr-hud start`):
herdr-hud otlp-env --unit u01 --slice 2026-12-20-demo --format shell
# Or run a standalone collector & raise budget at runtime if breached:
herdr-hud otlp --port 0 --session-dir "$SESSION_DIR" --plan context/changes/<slug>/plan.json
# To unpause after ⚠ BUDGET without editing immutable plan.json:
herdr-hud update --state-json '{"budget_override_usd": 25.0}'

# 5. Run Zero-LLM Marathon Watchdog (optional: tune/disable settled-worker auto-reaper):
herdr-hud watch --session-dir "$SESSION_DIR" [--no-reap] [--reap-merged-after-sec 60]

# 6. Drop any custom live renderer into the printed session_dir/render.py
#    (hot-reloaded every 1s automatically!)

# 7. Clean up when done (closes HUD pane + clears sidebar tokens)
herdr-hud stop
```

## Architecture

| Module | Responsibility |
|---|---|
| [config/defaults.json](config/defaults.json) | Externalized defaults (ratio, min rows, intervals, timeouts, sidebar tokens, watchdog patterns, `finops` bind/limits/pricing table, `resources` memory/WIP/reaper caps) |
| [src/herdr_hud/ansi.py](src/herdr_hud/ansi.py) | ANSI-aware + East-Asian/Unicode display-width clipping & viewport fitting |
| [src/herdr_hud/herdr_client.py](src/herdr_hud/herdr_client.py) | DI-friendly Herdr CLI/API port & subprocess adapter |
| [src/herdr_hud/socket_client.py](src/herdr_hud/socket_client.py) | Direct Protocol 22 `herdr.sock` `AF_UNIX` client + `AdaptiveHerdrClient` backoff fallback |
| [src/herdr_hud/event_stream.py](src/herdr_hud/event_stream.py) | Non-blocking Protocol 22 `events.subscribe` stream for zero-poll wakeups |
| [src/herdr_hud/pulse.py](src/herdr_hud/pulse.py) | Layer 1 live Pulse Bar & per-pane state duration tracker |
| [src/herdr_hud/canvas.py](src/herdr_hud/canvas.py) | Layer 2 renderer strategy registry (`.py`, `.mjs`, `.js`, `.sh`, `board.ansi`, `board.txt`, fallback) |
| [src/herdr_hud/otlp_collector.py](src/herdr_hud/otlp_collector.py) | Hardened `127.0.0.1`-only stdlib OTLP/HTTP JSON server (`/v1/metrics`, `/v1/traces`) with `Host`/`Origin`/size/depth/`NaN` guards and `otlp.json` lifecycle |
| [src/herdr_hud/otlp_accumulator.py](src/herdr_hud/otlp_accumulator.py) | Thread-safe single-writer `finops.json` aggregator (`total_tokens`, `by_unit`, `by_slice`), multi-harness ingestion, and `0o600` PII-redacted rotating `otel-traces.jsonl` |
| [src/herdr_hud/telemetry.py](src/herdr_hud/telemetry.py) | Loopback OTLP metadata (`otlp.json`), `ExecutionClockTracker` frozen-on-done clocks, `compute_unit_duration_sec`, `summarize_finops_usage`, and shell env formatting |
| [src/herdr_hud/finops_view.py](src/herdr_hud/finops_view.py) | `build_otlp_env`, `evaluate_budget` (`budget_override_usd`), `$X.XX/$Y.YY` / `⚠ BUDGET` / `↻ FAILOVER` header badges, `format_machine_badge`, failover selector |
| [src/herdr_hud/sdd.py](src/herdr_hud/sdd.py) | Zero-LLM SDD dashboard renderer (`plan.json` + `.orchestrator/state.json` + `finops.json` + resource badges `⚠ MEM`/`⚠ WIP`/`♻ reaped` + worktree diffs + remote `@<machine>` non-stale handling) |
| [src/herdr_hud/resource_guard.py](src/herdr_hud/resource_guard.py) | Pure-stdlib OS memory probe, secret-safe `ps -eo pid,ppid,rss,comm` RSS summary, 6-predicate merged-worker auto-reaper, WIP/OOM evaluator, and HUD badge renderer |
| [src/herdr_hud/watchdog.py](src/herdr_hud/watchdog.py) | Zero-LLM Marathon Watchdog (`herdr-hud watch`: budget circuit breaker, worker `429` `quota_failover` busy-Lead retry, quota cooldown, OOM/WIP alerts & safe reaper, stall & orphan-idle wakeups) |
| [src/herdr_hud/watchdog_filters.py](src/herdr_hud/watchdog_filters.py) | 3-state diff filter (`OUTSIDE`/`HEADER`/`HUNK`) & cooldown duration parser |
| [src/herdr_hud/runner.py](src/herdr_hud/runner.py) | Flicker-free alt-screen TUI loop (`SIGWINCH`, DEC sync output, `1-4`/`Tab`/`h`/`j`/`k`/`q`/`r` keys) |
| [src/herdr_hud/sidebar.py](src/herdr_hud/sidebar.py) | Native Herdr sidebar metadata pusher & safe `config.toml` setup with `herdr config check` |
| [src/herdr_hud/lifecycle.py](src/herdr_hud/lifecycle.py) | Adaptive A+B `start` / `update` / `status` / `stop` orchestration |
| [SKILL.md](SKILL.md) | Concise agent skill for Antigravity, Claude Code, Codex, etc. |

## Tests

```bash
python3 -m unittest discover -s tests -v
```
