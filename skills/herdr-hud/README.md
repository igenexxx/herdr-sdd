# herdr-hud

Adaptive **Top Horizontal Generative HUD** (Variant A) + **Native Herdr Sidebar Telemetry** (Variant B) for [Herdr](https://herdr.dev) (`0.9.5+`).

## Why

- **Zero horizontal width loss:** puts a `20%` (`6–10` row) live status strip *above* your chat pane via `herdr pane split --direction down` + `herdr pane swap`, leaving 100% of terminal columns for diffs, tables, and chat below.
- **Two-layer reliability + creative freedom:**
  - **Layer 1 (Row 1 — Pulse Bar):** rendered natively by `herdr-hud` from live `herdr api snapshot` (goal, elapsed time, worker badges with spinners & `BLOCKED` alerts across the current workspace, linked worktrees, and `--worker` tracked panes, preferring dynamic `herdr pane rename` labels). Always accurate even if no custom renderer exists or if a script errors.
  - **Layer 2 / Full-Pane Generative Canvas:** by default, the coding agent writes a tiny task-specific `render.py` (keeping Row 1 Pulse Bar) or `full_render.py` (taking over 100% of the top pane `HUD_TOTAL_ROWS × HUD_COLS` — also `.mjs`/`.js`/`.sh`/`board.*`) into the session temp directory (`$TMPDIR/herdr-hud/...`, keeping git repos clean) **before** starting main edits or spawning workers, with full freedom over layout and widgets (multi-column Bento panels, Kanban lanes, DAGs, sparklines, heatmaps, tables). `HUD_PROJECT_DIR` points at the repo root and `HUD_SRC_DIR` is prepended to `PYTHONPATH` (optional helpers: `pad_ansi`, `columns`, `sparkline`, `format_progress_bar`, `style`, `render_sdd_dashboard`). Runs at `1 Hz` locally for **$0 LLM tokens**, with strict ANSI/Unicode viewport clipping, built-in fallback (used only for trivial tasks or when custom telemetry adds nothing, plus opt-in `--sdd`), and zero flicker (alternate screen + DEC synchronized output).
- **Interactive keyboard controls (when the top HUD pane is focused):** `1`–`4` / `Tab` / `←` `→` switch views, `h` toggles completed (`done`) items, `j` / `k` (or `↑` `↓`) scroll lists, `r` refreshes immediately, and `q` closes the HUD pane.
- **Native Herdr Sidebar fallback & mirror:** automatically pushes `$goal`, `$progress`, and per-worker `$task` + `working` state labels via `herdr workspace report-metadata` and `herdr pane report-metadata`. On short screens (`< 28` rows), skips splitting and runs purely in the native sidebar.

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

# 4. Drop any custom live renderer into the printed session_dir/render.py
#    (hot-reloaded every 1s automatically!)

# 5. Clean up when done (closes HUD pane + clears sidebar tokens)
herdr-hud stop
```

## Architecture

| Module | Responsibility |
|---|---|
| [config/defaults.json](config/defaults.json) | Externalized defaults (ratio, min rows, intervals, timeouts, sidebar token names/colors) |
| [src/herdr_hud/ansi.py](src/herdr_hud/ansi.py) | ANSI-aware + East-Asian/Unicode display-width clipping & viewport fitting |
| [src/herdr_hud/herdr_client.py](src/herdr_hud/herdr_client.py) | DI-friendly Herdr CLI/API port & subprocess adapter |
| [src/herdr_hud/pulse.py](src/herdr_hud/pulse.py) | Layer 1 live Pulse Bar & per-pane state duration tracker |
| [src/herdr_hud/canvas.py](src/herdr_hud/canvas.py) | Layer 2 renderer strategy registry (`.py`, `.mjs`, `.js`, `.sh`, `board.ansi`, `board.txt`, fallback) |
| [src/herdr_hud/sdd.py](src/herdr_hud/sdd.py) | Zero-LLM SDD dashboard renderer (`context/changes/*/plan.json` + `.orchestrator/state.json` + worktree diffs) |
| [src/herdr_hud/watchdog.py](src/herdr_hud/watchdog.py) | Zero-LLM Marathon Watchdog (`herdr-hud watch`: quota `429` cooldown auto-resume, stall & orphan-idle wakeups) |
| [src/herdr_hud/runner.py](src/herdr_hud/runner.py) | Flicker-free alt-screen TUI loop (`SIGWINCH`, DEC sync output, `q`/`r` keys) |
| [src/herdr_hud/sidebar.py](src/herdr_hud/sidebar.py) | Native Herdr sidebar metadata pusher & safe `config.toml` setup with `herdr config check` |
| [src/herdr_hud/lifecycle.py](src/herdr_hud/lifecycle.py) | Adaptive A+B `start` / `update` / `status` / `stop` orchestration |
| [SKILL.md](SKILL.md) | Concise agent skill for Antigravity, Claude Code, Codex, etc. |

## Tests

```bash
python3 -m unittest discover -s tests -v
```
