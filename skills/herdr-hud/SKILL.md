---
name: herdr-hud
description: "Adaptive Top Horizontal Generative HUD, Native Sidebar telemetry, local 127.0.0.1 OTLP FinOps collector, and Zero-LLM watchdog CLI for Herdr. Covers starting, designing custom render.py/full_render.py views, updating HUD state/worker badges, running herdr-hud otlp and herdr-hud watch, and stopping. Does NOT orchestrate agents or worker tabs — use herdr-orchestrate for spawning and managing agents. Requires HERDR_ENV=1."
license: MIT
compatibility: "Requires Herdr 0.9.5+ (HERDR_ENV=1) and Python 3.10+ stdlib on macOS, WSL2, or Linux."
metadata:
  author: igenexxx
  version: "2.0.0"
---

# Herdr HUD (Generative Top Bar + Native Sidebar)

Run a lightweight, task-tailored live dashboard above your chat pane while keeping 100% of terminal width and syncing progress directly to Herdr's native left sidebar.

## 1. Verify Herdr Environment

```bash
test "${HERDR_ENV:-}" = 1
```

If this check fails, tell the user you are not running inside Herdr and stop. If `herdr-hud` is not yet on `PATH` (e.g. native plugin install), run `export PATH="<HERDR_HUD_SKILL_DIR>/bin:$HOME/.local/bin:$PATH"` where `<HERDR_HUD_SKILL_DIR>` is the directory containing this `SKILL.md` (e.g. `~/.agents/skills/herdr-hud`).

## 2. Start the Adaptive HUD

```bash
herdr-hud start --goal "<short task title>"
# For SDD / orchestrator workflows, opt in to the built-in SDD dashboard canvas:
herdr-hud start --goal "<short task title>" --sdd --plan context/changes/<slug>/plan.json
```

What `herdr-hud start` returns (JSON) and does automatically:
- **Tall pane (`height >= 28`, default):** splits a `20%` horizontal strip at the **top** (`split down + swap`) while keeping your chat pane focused below at 100% width, and starts the flicker-free 1 Hz `hud-runner`.
- **Short pane (`height < 28` or `--sidebar-only`):** skips splitting and runs in native Herdr sidebar mode (`$goal`, `$progress`, `$task`).
- **Idempotent:** reuses an existing live HUD pane in the current workspace/pane if already running.
- Read `session_dir`, `mode`, `canvas_rows`, and `renderer_path` from the JSON response. Never write HUD files inside the user's git repository; always write inside `session_dir`.
- **Pre-work rule:** whenever `mode == "top-hud"`, proceed immediately to **§3** and write a task-tailored `<session_dir>/render.py` **before** starting main edits or spawning background workers (unless an exception in §3 applies).

## 3. Build a Task-Specific Generative Canvas (Layer 2 — Default Before Work)

Layer 1 (Row 1) is owned by `herdr-hud` itself: it always renders the live Pulse Bar (`goal`, elapsed time, live worker badges with spinners/blocked alerts from `herdr api snapshot`).

**You have full creative & layout freedom** inside `session_dir` (never inside the user's git repo):
- **`render.py`** (or `.mjs`/`.js`/`.sh`/`board.ansi`/`board.txt`): keeps Row 1's automatic Pulse Bar and gives you `HUD_ROWS × HUD_COLS` (`total_rows - 1`) for **any** view below it.
- **`full_render.py`** (or `full_render.mjs`/`.js`/`.sh`/`full_board.ansi`/`full_board.txt`): takes over **100% of the top pane (`HUD_TOTAL_ROWS × HUD_COLS`, including Row 1)** when you want your own header, box-drawn cards (`╭─╮│╰─╯`), or full multi-panel layout with zero fixed chrome. (Pass `--ratio 0.22..0.32` to `herdr-hud start` when a richer dashboard benefits from extra height.)
- You are **not** locked into a single-column row list, a fixed widget set, or `render_sdd_dashboard` — invent whatever view, multi-column split, Bento cards, Kanban lanes, ASCII/Unicode DAG flow, module heatmap, sparklines, tables, gauges, or animated tickers (`tick`) best fit *this* task and its live data.
- **Hot-reloaded every second (`1 Hz`) at $0 LLM tokens.** Even while you are blocked on `herdr agent wait` or thinking, the script keeps measuring real ground truth!
- **Default policy (create before launching work/workers):** When `mode == "top-hud"`, always design and write `<session_dir>/render.py` (or `full_render.py`) right after `herdr-hud start`, before starting edits or spawning background workers. Smoke-check it once (`PYTHONPATH="<HERDR_HUD_SKILL_DIR>/src" HUD_PROJECT_DIR="$PWD" HUD_COLS=120 HUD_ROWS=6 python3 "$session_dir/render.py" < "$session_dir/snapshot.json" >/dev/null`) so it renders cleanly on the first tick.
- **When to use the built-in default fallback instead (exception only):** Skip `render.py` and rely on `herdr-hud update --phase ... --progress ... --state-json '{"steps":[...]}'` (or `--sdd` alone) **only** when:
  1. `mode == "sidebar-only"` (short terminal `< 28` rows — Layer 2 is not shown),
  2. the task is very simple/quick (`<= 3–4` straightforward steps), or
  3. there is genuinely no live disk/git/test/log/port signal worth measuring beyond generic step/unit labels (never invent fake filler metrics).

### Contract for `<session_dir>/render.py`
- Env vars provided: `HUD_COLS`, `HUD_ROWS`, `HUD_TOTAL_ROWS`, `HUD_SESSION_DIR`, `HUD_SNAPSHOT_PATH`, `HUD_PROJECT_DIR`, `HUD_WORKSPACE_ID`, `HUD_LEAD_PANE_ID`, `HUD_SRC_DIR` (also prepended to `PYTHONPATH`), `HUD_VIEW` (`1..4`), `HUD_HIDE_DONE` (`1`/`0`), `HUD_SCROLL` (`0..N`). **Optional** ANSI-safe building blocks (use freely or write raw ANSI/Unicode — never a mandatory template): `style`, `strip_ansi`, `pad_ansi`, `columns`, `kv_row`, `sparkline`, `format_progress_bar`, `auto_progress_bar`, `render_view_tabs` from `herdr_hud.ansi`, `SPINNER_FRAMES` / `format_duration` from `herdr_hud.pulse`, `render_sdd_dashboard` from `herdr_hud.sdd`, and `load_finops` / `evaluate_budget` / `render_finops_badge` / `format_machine_badge` / `build_otlp_env` from `herdr_hud.finops_view`.
- Layer 1 automatically discovers workers across the current workspace, linked Git worktree workspaces, and panes registered via `--worker` (always pass a real `pane_id` like `w1:p2`, not a string alias), preferring dynamic `herdr pane rename` labels over static startup names. It also surfaces currently executing utility panes (`deploy:*`, `cmd:*`) as `<N> cmd` and the lead agent's active background shells (e.g. Claude Code's `1 shell still running`) as `bg:<N>`, without letting unrelated idle tabs hide the lead's status.
- Built-in SDD fallback (`herdr_hud.sdd.render_sdd_dashboard`) is **opt-in**: pass `--sdd` (and optionally `--plan <path>`) to `herdr-hud start` to render change progress, gate pills, worktree diff stats, sanitized remote `@<machine>` unit badges (units with `unit.machine` skip local-pane `stale` flips and local `git diff`), FinOps badges (`💰 $X.XX/$Y.YY · N% cache`, `⚠ BUDGET`), and watchdog status (`↻ FAILOVER <from>→<to>`, `⏸ QUOTA`, `⚠ STALL`) when no custom `render.*` script exists. Non-SDD sessions never leak stale `.orchestrator/state.json` or unrelated `plan.json` units.
- **MCP App mirror (`herdr-sdd-mcp`):** MCP hosts supporting `io.modelcontextprotocol/ui` can also render the live dashboard inside chat via tool `sdd_hud_dashboard` and resource `ui://herdr-sdd/hud-dashboard` (`text/html;profile=mcp-app`, offline CSP).
- For multi-hour / overnight orchestrations, launch `herdr-hud watch --session-dir "$SESSION_DIR"` in a labelled utility pane (`cmd:watchdog`) for Zero-LLM FinOps budget circuit breaking, worker `429` `quota_failover` busy-Lead retry, quota cooldown auto-resume, stall detection, and safe idle-Lead wakeups.
- `HUD_SNAPSHOT_PATH` (also piped on `stdin`) contains JSON:
  - `elapsed_sec`, `tick`, `viewport` (`cols`, `canvas_rows`)
  - `state` (your `state.json`: `goal`, `progress`, `phase`, `steps`, `workers`, custom keys)
  - `tabs` (workspace & linked-worktree tabs: `tab_id`, `number`, `label`, `pane_count`, `agent_status`, `focused`)
  - `workers` (live list: `pane_id`, `tab_id`, `label`, `agent_kind`, `status`, `elapsed_sec`, `task`, `is_lead`)
  - `detection` (live Herdr pane-detection summary: `subagent_count`, `subagents` `[{type, task, elapsed, tokens, owner?}]`, `tokens_text`, `model_text`, `bg_shells`)
  - `ui` (live keyboard state when user focuses the HUD pane: `view` `1..4` via `1-4`/`Tab`/`←`/`→`, `hide_done` `bool` via `h`, `scroll` `int` via `j`/`k`/`↑`/`↓`)
  - `herdr_snapshot` (full raw `herdr api snapshot`)
- Make the widget **lively and informative to watch**: combine task-specific metrics with the live Herdr session signals above — progress bars (`format_progress_bar` / `auto_progress_bar`), active tabs & workers with statuses/spinners, running subagents (`detection.subagents`), elapsed time, and `detection.tokens_text` / `model_text` when reported by the harness.
- Keep execution fast (`< 200 ms`, hard timeout `1.5 s`). Print plain text or ANSI SGR colors; `hud-runner` automatically clips every line to `HUD_COLS` and fits output to `HUD_ROWS` with zero scroll/flicker.
- Design the canvas around **what actually measures progress for THIS task**:
  - *Refactor / migration:* count remaining pattern matches (`rg -c` / `git diff --shortstat`), render a live progress bar + file/module status grid (`■■■▣□□ 24/35`).
  - *Parallel workers:* show a compact table of each worker's task, live status, elapsed time, and worktree diff stat (`+142 -38`).
  - *Benchmark / test hunt:* parse a JSONL/log file and render live ASCII sparklines (`▁▂▄▆█`) + pass/fail counters.
  - *SDD + domain hybrid:* import `render_sdd_dashboard` and `style` from `herdr_hud` to show unit/gate rows and append 1–2 live task-specific telemetry rows.

### Visual Ergonomics & Readability (Anti-Wall-of-Text)
A top HUD is a **widescreen ribbon** (`110–160 cols × 6–9 rows`). Freedom of layout does **not** mean dumping monochrome prose lines:
- **Split width into 2–3 aligned columns (`columns()`) when `HUD_COLS >= 90`:** e.g. **Zone 1 (`NOW`)** active task + animated spinner + progress bar; **Zone 2 (`PIPELINE / WORK`)** compact aligned items (collapse `> 3` finished `✓` items into a dim rollup like `✓ 6 done` so active/next items pop); **Zone 3 (`TELEMETRY`)** aligned `kv_row` metrics, sparklines, git diff, tokens, and live ages.
- **Semantic color hierarchy (active pops, history recedes):** `bold cyan/yellow` for active `▸`/`⠋` work; `green ✓` + `dim gray` for completed items; `gray ○` for queued; `bold red/yellow ⚠/✗` for blockers or stale logs (`> 5m`).
- **Lightweight interactivity (`data["ui"]`):** split dense tasks into **2–3 switchable views** (`1:Overview`, `2:Agents`, `3:Checks`) instead of cramming 6 topics onto 6 lines. Honor `ui["hide_done"]` (`h`) and `ui["scroll"]` (`j`/`k`), and print `render_view_tabs(("Overview", "Agents", "Checks"), view, hide_done=hide_done)` on the last row.
- **NEVER do these:** (1) `100+` char inline prose dumps (`Units: a ✓ b ✓ c ✓ ...` / `Next: X -> Y; wrap-up`); (2) uncollapsed walls of old `✓` history hiding what runs *now*; (3) raw seconds (`2096s ago`) — always use `format_duration(sec)` (`34m56s`); (4) ragged unaligned `Key: a ✓ b ✓` lines.

Compact starter pattern (adapt freely into Kanban, DAG, heatmap, or `full_render.py`):
```python
import json, os, sys
from herdr_hud.ansi import columns, format_progress_bar, kv_row, render_view_tabs, style
from herdr_hud.pulse import SPINNER_FRAMES, format_duration

d = json.load(sys.stdin)
cols, rows = int(os.environ["HUD_COLS"]), int(os.environ["HUD_ROWS"])
ui, det, tick = d.get("ui", {}), d.get("detection", {}), d.get("tick", 0)
view, hide_done, spin = ui.get("view", 1), ui.get("hide_done", False), SPINNER_FRAMES[tick % 10]
w1, w2 = cols // 3, cols // 3
w3 = max(16, cols - w1 - w2 - 6)
if view == 1:
    left = [style(f" {spin} ACTIVE  u03 auth-refresh", fg="cyan", bold=True), " " + format_progress_bar(2, 4, width=w1 - 10) + " 2/4", *[style(f" ↳ {s['task'][:w1-5]}", fg="blue") for s in det.get("subagents", [])[:2]]]
    mid = [style("PIPELINE", fg="gray", bold=True), *([] if hide_done else [style("✓ u01..u02 (2 done)", fg="gray", dim=True)]), style("▸ u03  auth-refresh", fg="yellow", bold=True), style("○ u04  e2e-suite", fg="gray")]
    right = [style("LIVE", fg="gray", bold=True), kv_row("Elapsed", format_duration(d.get("elapsed_sec", 0)), width=w3), kv_row("Checks", style("24/24 ✓", fg="green"), width=w3), kv_row("Tokens", det.get("tokens_text") or "—", width=w3)]
    body = columns([left, mid, right], [w1, w2, w3])[: max(1, rows - 1)]
elif view == 2:
    body = [f" {w['label']}  {w['status']}  {format_duration(w['elapsed_sec'])}" for w in d.get("workers", [])[: rows - 1]]
else:
    body = [style(" Checks & diff view (live probes from disk/git)", fg="gray")]
print("\n".join([*body, *[""] * max(0, rows - 1 - len(body)), render_view_tabs(("Overview", "Agents", "Checks"), view, hide_done=hide_done)]))
```

## 4. Local OTLP FinOps Collector, Budget Breaker & Watchdog Failover

Track real token/USD spend and enforce FinOps budgets locally at `$0` LLM tokens with zero external dependencies:

```bash
# Run loopback-only 127.0.0.1 OTLP/HTTP JSON collector (e.g. in utility pane cmd:otlp)
herdr-hud otlp [--port 0] [--session-dir <dir>] [--plan <path>] [--budget-usd <float>] [--trace-file <path>] [--no-traces]
```

- **Loopback-only & edge-hardened (`otlp_collector.py`):** binds strictly to `127.0.0.1` (`port=0` default ephemeral port; prints single-line startup JSON with `endpoint`, `finops_file`, `trace_file` to stdout; skips `HERDR_ENV=1` when `--session-dir` is explicit). Accepts only `POST /v1/metrics` and `POST /v1/traces` (returning `200 {"partialSuccess":{}}`), rejecting non-`POST` (`405`), unknown paths (`404`), any `Transfer-Encoding` (`400`), missing/duplicate/non-loopback `Host` or `Origin` (`403`), missing/invalid `Content-Length` (`411`), payloads `> max_payload_bytes` (`2 MiB`, `413`), and `NaN`/`Infinity`/excessive nesting depth/non-object JSON (`400`).
- **Single-writer persistence & PII redaction (`otlp_accumulator.py`):** writes spend summaries atomically to `<session_dir>/finops.json` (lock-free read by `sdd.py` and `watchdog.py`, never racing with `state.json`) with metrics-over-traces double-count prevention. Appends allowlisted metadata (`ts`, `endpoint`, `unit_id`, `model`, token counts, `cost_usd`, `span_name`, `duration_ms`, `status_code`) to `0o600` `<session_dir>/otel-traces.jsonl` (auto-rotated at `10 MiB` to `.1`), redacting all prompt/completion bodies (`gen_ai.prompt`, `gen_ai.completion`, `gen_ai.input.messages`, `gen_ai.output.messages`, `event.body`).
- **Config & worker env propagation:** tune `finops` defaults (`bind_host`, `max_payload_bytes`, `finops_filename`, `trace_filename`, `max_trace_bytes`, `pricing_per_mtok`) in `config/defaults.json`. Pass `herdr_hud.finops_view.build_otlp_env(endpoint, unit_id)` to spawned workers (`CLAUDE_CODE_ENABLE_TELEMETRY=1`, `OTEL_METRICS_EXPORTER=otlp`, `OTEL_TRACES_EXPORTER=otlp`, `OTEL_LOGS_EXPORTER=none`, `OTEL_METRIC_EXPORT_INTERVAL=5000`, `OTEL_EXPORTER_OTLP_PROTOCOL=http/json`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_RESOURCE_ATTRIBUTES=herdr.unit_id=<unit_id>`).
- **HUD badges & budget override (`finops_view.py`):** SDD headers render `$X.XX/$Y.YY` with cache-hit ratio (`💰 $X.XX/$Y.YY · N% cache`), `⚠ BUDGET` (`⚠ BUDGET $X.XX/$Y.YY` or unit breach `⚠ BUDGET <uid> $X.XX/$Y.YY`), and `↻ FAILOVER <from>→<to>`. When `budgetUsd` is breached, `herdr-hud watch` evaluates the budget before active cooldowns, sends a one-shot alert to idle Lead, and pauses (`watchdog.status = "budget_exceeded"`) until the human raises the cap at runtime without editing immutable `plan.json`:
  ```bash
  herdr-hud update --state-json '{"budget_override_usd": 25.0}'
  ```
- **Watchdog worker `429` failover (`watchdog.py`):** when a non-Lead worker hits `429` and an unblocked entry exists in `fallbackKinds[]`, `watchdog.py` persists `{"status": "quota_failover", "target": "<pane>", "failed_kind": "<from>", "fallback_kind": "<to>", "woke": <bool>}` and retries waking Lead on subsequent ticks (`failover_await_lead`) if Lead was busy, falling back to `quota_cooldown` only when Lead hits `429` or fallbacks are exhausted.

## 5. Keep Native Sidebar & Semantic State in Sync

Update semantic milestones and register workers so **both** the Top HUD and Herdr's left sidebar stay informative:

```bash
herdr-hud update \
  --progress "██████░░░░ 60% (12/20)" \
  --phase "Implementing auth adapters" \
  --worker "$WORKER_PANE=u02: jwt middleware" \
  --track-tab "$WORKER_TAB"
```

- Before entering a long wait on a background shell or deploy, call `herdr-hud update --phase "..." --progress "..."` so the HUD reflects the active wait rather than the previous phase.
- Sidebar tokens (`$goal`, `$progress`, `$task`) work automatically once `~/.config/herdr/config.toml` has been initialized via `herdr-hud setup-sidebar` (unused tokens auto-hide when no HUD session is running).
- **Scope boundary:** `herdr-hud` only displays telemetry and tracks panes/tabs passed via `--worker` / `--track-tab`. For creating tabs, worktrees, and orchestrating worker agents, use the **`herdr-orchestrate`** skill.

## 6. Clean Teardown

When the task finishes, close the HUD pane and clear sidebar tokens (add `--close-workers` only if you want to close the tracked background tabs you created):

```bash
herdr-hud stop
# or:
herdr-hud stop --close-workers
```

Never close panes or tabs you did not create.
