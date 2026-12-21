# Phase Playbooks, Browser Gate, Warm Reuse & Brief Template

Reference companion to [../SKILL.md](../SKILL.md).

## 1. Autonomous `repo-context` Pre-Flight & Mid-Flight Enrichment

Load the `repo-context` skill and run it in a dedicated Herdr tab (`arch:context` `readonly` or `docs:context` `write` worktree with `ownedPaths: ["context/**", "AGENTS.md"]`) whenever context is missing, incomplete, or drifts:

- **Pre-flight (`Tier M/L`):**
  - Greenfield (no code, no `context/`): `repo-context init` + `spec:egm` review tab.
  - Brownfield (code exists, no `context/` where workers need SSOT): `repo-context bootstrap`.
  - `context/` exists without active `plan.json`: `repo-context change` (`spec.md`, `gates.md`, `plan.json` passing `validate-context.mjs --mode active` / `CTX-016`), verify via `orch-guard.py verify-branch --allow-immutable`, squash-merge onto `<base-branch>`, then run `orch-guard.py hydrate`.
- **Mid-flight enrichment:** When a worker report, §7 spike, or `repo-context audit` uncovers undocumented modules, missing contracts/guardrails, or new architectural decisions required by downstream units:
  1. Optionally run `repo-context explore` or `audit` in a `readonly` `arch:context` tab.
  2. Run a `docs:context` (`write`) worktree tab to update canonical `context/` or amend `context/changes/<slug>/{spec.md,plan.json}`, pass `validate-context.mjs --mode active`, verify via `orch-guard.py verify-branch --allow-immutable` (permits `immutablePaths` while still enforcing `ownedPaths`), squash-merge onto `<base-branch>`, re-run `orch-guard.py hydrate`, and rebase/update affected downstream briefs.

## 2. Task-Adaptive `herdr-hud` Canvas (`render.py` / `full_render.py`) & Transport

- **Protocol 22 Unix socket transport (`herdr.sock`):** `herdr-hud` defaults to `--transport auto` (env `HERDR_HUD_TRANSPORT={auto,socket,subprocess}`), using zero-fork direct `AF_UNIX` RPCs + `events.subscribe` streaming with automatic exponential-backoff fallback to `SubprocessHerdrClient`.
- **Layer 1 (Row 1 — Pulse Bar):** owned natively by `herdr-hud` (`1 Hz` live snapshot across the workspace, linked worktrees, and `--worker` panes, reflecting `herdr pane rename` labels).
- **Layer 2 (`canvas_rows` lines) — Custom HUD First (Pre-Launch Default):**
  - Whenever `mode == "top-hud"`, write a fast (`< 200 ms`, `1 Hz`, `$0` LLM tokens, never inside the git repo) `<session_dir>/render.py` (keeps Row 1 Pulse Bar) or `<session_dir>/full_render.py` (owns all `HUD_TOTAL_ROWS x HUD_COLS`; optional `--ratio 0.22..0.32`) **before spawning Wave 1 workers**.
  - **Readability rules (no walls of text):** split wide strips (`>= 90` cols) into 2–3 aligned `columns()` zones (e.g., `NOW & PROGRESS | PIPELINE | LIVE TELEMETRY`), highlight active `▸`/`⠋` items in bold cyan/yellow, collapse `> 3` completed `✓` items into a compact summary, format every age with `format_duration` (never raw `2096s ago` or `100+` char prose dumps), and split dense telemetry across 2–3 interactive views via `data["ui"]` (`1-4`/`Tab` view, `h` hide-done, `j`/`k` scroll) with `render_view_tabs(...)` on the bottom row.
  - Preloaded `PYTHONPATH` (`HUD_SRC_DIR`) helpers: `columns`, `pad_ansi`, `kv_row`, `sparkline`, `format_progress_bar`, `render_view_tabs`, `style`, `format_duration`, `render_sdd_dashboard`. `stdin` JSON includes live `tabs`, `workers`, `elapsed_sec`, `tick`, `ui`, and `detection` (`subagents`, `subagent_count`, `tokens_text`, `model_text`, `bg_shells`).
  - **Smoke-check once before launching workers:**
    ```bash
    PYTHONPATH="$SKILLS_DIR/herdr-hud/src" HUD_PROJECT_DIR="$PWD" HUD_COLS=120 HUD_ROWS=6 \
      python3 "$session_dir/render.py" < "$session_dir/snapshot.json" >/dev/null 2>&1 || echo "fix render.py"
    ```
  - **Built-in fallback (`--sdd` / `phase+progress`) — exception only:** skip writing `render.py` only when `mode == "sidebar-only"`, the task is a tiny 1-unit fix, or custom metrics would merely duplicate `--sdd` + Layer 1. Never invent static filler metrics.
- **Embedded Auto-OTLP FinOps Collector & Unified Telemetry Propagation:** `herdr-hud start` auto-starts the loopback-only `127.0.0.1` OTLP collector by default (exposing `otlp_endpoint` in startup JSON and `<session_dir>/otlp.json`; pass `--no-otlp` to disable). Run standalone `herdr-hud otlp --port 0 --session-dir "$session_dir" --plan context/changes/<slug>/plan.json` in a labelled `cmd:otlp` pane only in `sidebar-only` mode (record `otlpPaneId` in `state.json` and exclude from orphan cleanup until §8 wrap-up). Before EVERY `herdr agent start`, export unified OTLP env vars into the worker pane:
  ```bash
  otlp_cmd=$(herdr-hud otlp-env --unit "<uid>" --slice "<slug>" --session-dir "$session_dir" --format shell 2>/dev/null || true)
  [ -n "$otlp_cmd" ] && herdr pane run "<pane-id>" "$otlp_cmd"
  ```
  This single interface enables OTLP across Claude Code, Gemini CLI, and standard OpenTelemetry harnesses (Codex CLI reads `[otel]` in `~/.codex/config.toml`). The collector aggregates per-unit (`by_unit`), per-slice (`by_slice`), and session totals (`total_tokens`, `total_usd`) strictly via OTLP into `<session_dir>/finops.json` (single-writer, lock-free read by `sdd.py`/`watchdog.py`, zero harness transcript JSON reads) and PII-redacted `0o600` `<session_dir>/otel-traces.jsonl`; unit timers freeze deterministically via `event_log.py` (`startedAt`/`endedAt`/`durationSec`) + `StatusClockTracker`.
- **Marathon Zero-LLM Watchdog (`Tier L` / `> 2h` / overnight):** run `herdr-hud watch --session-dir "$session_dir"` in a labelled utility pane `cmd:watchdog` (record `watchdogPaneId` in `state.json`; exclude from orphan cleanup until wrap-up).
  - **FinOps Budget Breaker (`budgetUsd` / `budget_override_usd`):** evaluates `<session_dir>/finops.json` against `plan.json` root/unit `budgetUsd` **before** cooldown handling. On first breach, wakes an idle Lead once and pauses (`watchdog.status = "budget_exceeded"`, HUD renders `⚠ BUDGET`). Pause new wave launches and ask the human for approval; once approved, unpause without editing immutable `plan.json`:
    ```bash
    herdr-hud update --state-json '{"budget_override_usd": <new_cap_usd>}'
    ```
  - **Worker `429` Cross-Provider `quota_failover`:** ignores git diff hunks via the 3-state diff filter and separates temporary `429` limits from non-wakeable `billing_blocked`. When a non-Lead worker hits `429` and an unblocked entry exists in `fallbackKinds[]`, watchdog persists `status: "quota_failover"` (`failed_kind`, `fallback_kind`, `woke`) and retries waking Lead on subsequent ticks if Lead was busy (`failover_await_lead`). Upon wakeup:
    1. Run `orch-guard.py resolve-models --state .orchestrator/state.json --blocked-kind <failed_kind>` (accumulating `blockedKinds[]`, clearing foreign model/kind pins, and emitting `unit.failover` in `events.jsonl`).
    2. Re-run `orch-guard.py init-worktree --plan <plan.json> --unit <uid> --worktree <wt> --branch <br> --kind <fallback_kind>` so the new harness's `PreToolUse` dialect hook and OS sandbox flags are installed.
    3. Close the rate-limited worker pane, re-run `herdr-hud otlp-env --unit "<uid>" --slice "<slug>" --session-dir "$session_dir" --format shell` in the replacement pane, and re-spawn affected/queued units on `<fallback_kind>`.
    If Lead hits `429` or `fallbackKinds[]` are exhausted, watchdog enters `quota_cooldown` (`⏸ QUOTA <mm:ss>`) and wakes Lead once the window clears (only when `bg_shells == 0` and `subagent_count == 0`).

## 3. Cross-Tab Interactive EGM Spec Review (`spec:egm`)

Because `egm` skills declare `disable-model-invocation: true` and pause at interactive TUI/chat checkpoints, run `egm` in a dedicated Herdr tab/pane (`spec:egm`) and drive it from Team Lead:

1. Launch `egm_rev` (`herdr agent start egm_rev --kind <claude|agy|codex> --pane <pane> -- <launchFlags> <autoApproveFlags>`), register it in `herdr-hud`, and submit `/egm:egm-review <spec-path>` (or `/egm:egm-review-loop`, `/egm:egm-draft`, `/egm:egm-drift-report`) at **index `0`** via `herdr agent prompt`.
2. Loop on `herdr agent wait egm_rev --until idle --until blocked`. On each pause, inspect `herdr agent get egm_rev`, `herdr agent read egm_rev --source visible --lines 120`, and emitted reports (`critic_report.md`, `implementation_readiness_report.md`, `goldfish_review_report.md`):
   - **TUI multiple-choice modal (`blocked` on `AskUserQuestion`/`ask_question`, e.g. Preset or Stage 5–9 gates):** read visible options and cursor position first, then navigate/confirm via `herdr agent send-keys egm_rev down ... enter` (select `"Resolve findings with agent"` on Blocker/Major findings; `"Proceed / Conclude"` when clean). Re-read `--source visible` to confirm delivery.
   - **Plain-chat / `egm-resolve` prompt (`idle` waiting for text):** reply via `herdr agent prompt egm_rev "<answer>"` grounded in `context/` and exact `file:line` evidence (`CONTEST` false positives with citations; `"auto accept"` or targeted fix instructions for valid gaps). Escalate to the human **only** for §7 scope/security/spend `ESCALATE` items.

## 4. Mandatory Live Browser Verification Gate (§4.3)

Every delivery touching UI, web routes, SSR/static pages, interactive docs, browser extensions, auth redirects, or deployed web URLs **must** pass live verification in a real browser (dedicated `qa` unit on Tier M/L; audited `dev-front`/`dev` gate on Tier S). `tsc`, unit tests, JSDOM/HappyDOM, and `curl` never substitute.

- **Tool priority by `--kind`:**
  - `agy`: `chrome-devtools` MCP -> `/browser` native browser subagent -> `cua-driver` MCP (if installed).
  - `claude`: `--chrome` (`mcp__claude-in-chrome__*`) -> configured browser MCP (`chrome-devtools` / Playwright / `cua-driver`) -> real headless Playwright.
  - Other kinds: configured browser MCP -> real headless Playwright.
- **Guardrails:**
  - Serve each worktree preview on a **unique free port** (in a labelled `cmd:web-<slug>` pane or cleanly stopped after check).
  - Serialize foreground desktop browser control (`--chrome`, `cua-driver`) via `.orchestrator/locks/browser` (max 1 concurrent controller).
  - Verify filled/loading/empty/error states, desktop + mobile viewports, light/dark & design parity, zero unexpected `console.error`, uncaught exceptions, or 4xx/5xx/CORS failures.
  - Save screenshots to git-ignored `<dir>/.orchestrator/screenshots/<agent>-*.png` and cite tool, URL, scenarios, and paths in the report. If no browser can attach, report `BLOCKED` / `browser-unverified` truthfully — never fake `PASS`.

## 5. Adaptive Warm Session & Worktree Reuse + Sleep Guard

Reuse warm sessions across sequential waves/gates to save 20k–80k cold-start tokens when **all 4 hard gates pass**:
1. Owned in `state.json`.
2. Identical `--kind`, `modelTier`/`model`, and startup/sandbox flags.
3. Verified `idle`/`done` via `herdr agent get` + `herdr agent read`.
4. **Role independence:** a `write` author never acts as its own `rev`/`sec`/sign-off `qa`; rework routes back to the original `dev-*`, re-audit to the original `qa`/`sec`/`rev`.

- **`REUSE_WARM`:** same subsystem/role, `< 60%` context fill (1–2 units done) -> keep prompt cache; send a **delta-aware brief** citing merged commits and requiring file re-reads.
- **`COMPACT_AND_REUSE`:** high affinity, heavy history (`~60%+` or `2–3+` units) -> send `/compact Keep repo rules, playbooks, architecture decisions, and <domain> model; drop raw diffs/logs`, verify `idle`, increment `compactions`, then hand off brief.
- **`START_FRESH`:** stack jump, heavy `/swarm`/`agent-team` residue, post-compaction drift, or flag/kind change -> close pane and start clean.
- **In-place workspace retargeting, Session-ID Hibernation & fixed reusable slot pool (never remove a live process's `cwd`):**
  - Manage bounded reusable slots (`slot-dev-N` / `slot-gate-N`) atomically in `state.json["slots"]` via `orch-guard.py claim-slot --unit <uid> --role <role> --kind <kind> --mode write|readonly` (reuses compatible live `"free"` slots while blocking self-review via `slot["lastModes"]`, or allocates within `maxSlots` + `check-capacity`) and `orch-guard.py release-slot --unit <uid> --action hibernate|park|close`.
  - **Session-ID Hibernation (preferred over live `await-gate` parking):** once a `dev-*` worker completes a turn awaiting `qa`/`sec`/`rev` gates or settles at terminal status (`merged`/`done`/`failed`/`skipped` with `cleanupHint.action == "hibernate_or_close"`), persist its resumable `sessionId` and free live RAM/WIP immediately:
    ```bash
    hib_json=$(python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" hibernate-slot --state .orchestrator/state.json --unit "<uid>" --reason await-gate)
    herdr pane close "<closePaneId>"
    herdr-hud update --clear-worker "<closePaneId>"
    ```
    `hibernate-slot` auto-discovers `agent_session.value` from `herdr agent list` (or accepts `--session-id`), records `state.json["hibernatedSessions"][uid]`, marks the slot `status: "hibernated"` (`0` capacity weight, `paneId: null`, keeping `worktree`/`lastUnits`/`lastModes` intact for transitive role independence), and emits `session.hibernated`.
  - **Waking a hibernated worker on rework:** only if gates require rework, call `orch-guard.py resume-plan --state .orchestrator/state.json --unit "<uid>" [--clear-on-resume]`. When `mode == "resume"`, launch `herdr agent start` with `resumeFlags` (`[resumeFlag, sessionId, *launchFlags, *autoApproveFlags, *sandboxFlags]`) to preserve the exact prompt-cache prefix; otherwise (`fallbackFresh: true`) start fresh with `launchFlags`.
  - `write` slot after squash-merge & clean status: on Git, `git -C "<worktree>" checkout -B "<new-branch>" "<base-branch>"`; on Jujutsu (`jj`), `jj -R "<worktree>" new "<base-branch>"` (then re-run `orch-guard.py init-worktree --retarget` to regenerate the new unit's policy & hook config without re-triggering new-slot admission).
  - `readonly` slot (`slot-<role>`): on Git, `git -C "<slot-dir>" checkout --detach "<next-branch>" && git -C "<slot-dir>" clean -fd -e .orchestrator`; on `jj`, `jj -R "<slot-dir>" new "<next-rev>"`.
  - Crash recovery: resume persisted conversation in `<worktree>` via `orch-guard.py resume-plan` (`claude --resume` / `agy --conversation`) except `claude:agent-team`.
- **macOS `caffeinate` sleep guard (`Tier M/L` or runs `> 20m`):** when `[[ "$(uname -s)" == "Darwin" ]]`, launch a timed lease sized to estimated delivery + 30m buffer (minimum `3600` s; never untimed):
  ```bash
  nohup /usr/bin/caffeinate -dims -t "<lease_sec>" </dev/null >/dev/null 2>&1 &
  caff_pid=$!; ps -p "$caff_pid" -o pid=,command=
  ```
  Record the single owned `pid` in `state.json` (`sleepGuard` & `processes`). When `< 45m` remain (or PID exited) while work continues, spawn+verify a replacement **first**, then `kill "<old_pid>"`. **Never** run `killall`/`pkill caffeinate`. On WSL, skip Linux sleep daemons (Windows host controls sleep); on native Linux, timed `systemd-inhibit --what=idle:sleep sleep "<lease_sec>"` is optional.

## 6. Worker Brief & Report Template

Keep the `herdr agent prompt` to 1 line; place all scoped context in `.orchestrator/briefs/<unit>-<role>.md` (copied to `<dir>/.orchestrator/brief-<unit>-<role>.md`):

```markdown
# <unit id>: <title>
Role: <role> | Mode: <write (branch `<branch>` in `<worktree>`) | readonly (inspect `<dir>`, NO edits/commits)>
Model Policy: <unit.subagentPolicy>
Plan: <spec / charter ref>

## Mandate & Done Gate
<deliverables, verdict format PASS/FAIL/DONE, required checks; if Browser Gate applies, URL/port, scenarios, and tool>

## Scope
In: <ownedPaths / modules / screens> | Out: <untouched areas & parallel unit ownership>

## Read First & Project Commands
<readRoute docs, ADRs, prior reports; verified repo commands>

## Decisions Already Taken & Session Delta
<from decisions.md; if warm-reused: retargeted branch + commits merged since last turn — re-read shared files>

## Rules
- Follow repo rules, playbooks, and architecture conventions; respect active PreToolUse hooks and OS sandbox.
- write: commit on `<branch>` only, user as sole author (no Co-Authored-By / agent names); never push, merge, or touch `<base-branch>`.
- readonly: never edit tracked files, commit, or run destructive commands; cite exact file:line, severity, and fix.
- Deploy: <"not allowed" | "allowed to <env>"> — before deploy reply `DEPLOY <env>` and wait for `GO`; after reply `DEPLOYED <env> <result>`.
- Non-human questions: take the reversible default, log under "Open questions", continue; stop only for §7 human gates.

## Report
Write `.orchestrator/report-<unit>-<role>.md` strictly inside `<dir>` (your own worktree, using a relative path — never write into the main checkout's `.orchestrator/reports/`) with: verdict, changed/audited files, checks run + summaries, browser summary + `.orchestrator/screenshots/` paths (if applicable), commits, findings by severity, decisions, open questions, risks. Reply one line: `REPORT .orchestrator/report-<unit>-<role>.md`.
```

## 7. Truthfulness Sweep, Circuit Breaker & Episodic Lead Shift Rotation

- **Mandatory Truthfulness Sweep (every wake or user turn):**
  1. Reconcile `state.json` against live `herdr tab list`, `herdr pane list`, `herdr agent list`, `herdr-hud status`, report files/mtimes, locks, and `sleepGuard.pid`.
  2. Self-heal `herdr-hud` (`herdr-hud start`) if `mode == "top-hud"` and `hud_pane_live == false`; never close `hud.hudPaneId` as an orphan.
  3. Renew `caffeinate` lease if `< 45m` remain; clean up orphan processes; re-arm `herdr agent wait` for every still-running worker.
  4. Never state status from memory — re-read live state in the current turn before updating the user. Keep updates concise: (a) what needs user input, (b) verified facts + how checked, (c) what runs now (tab & pane).
- **Circuit Breaker (`<= 3` attempts) & `vcs-rollback` Recovery:** On watchdog `STALL`, broken workspace state, or 3 consecutive gate failures, roll back the unit workspace to its last green commit via `orch-guard.py vcs-rollback --worktree "<worktree>" --target "<green-ref>" [--vcs-mode auto|git|jj]` (workspace-isolated by default on both `git` and `jj`; reserve `--global-op` strictly for zero-sibling-active `jj op restore <op_id>` recovery), log the dead-end under `negativeConstraints` in `state.json`/`decisions.md` and the refreshed brief, and restart a fresh worker session. After 3 failed attempts, mark the unit `blocked` and **continue all independent DAG branches**.
- **Refinery (`git` & `jj`):** Rebase onto `<base-branch>` (`git -C "<wt>" rebase "<base>"` or `jj -R "<wt>" rebase -s 'roots("<base>"..@)' -d '"<base>"'`), run `verifyCmds` from a clean pane, and pass `orch-guard.py verify-branch --base "<base>" --worktree "<wt>" --plan "<plan.json>" --unit "<uid>" [--vcs-mode auto|git|jj]` before local squash-merge.
- **Episodic Lead Shift Rotation (Anti-Compaction-Cliff):** After every completed slice, `5` merged units, or `>= 50%` Lead context fill, run:
  ```bash
  python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" handoff \
    --state .orchestrator/state.json --out .orchestrator/handoff.md
  ```
  Then `/compact Keep handoff.md, state.json, and active charter rules; drop raw worker diffs/logs` (or rotate to a fresh Lead session reading `handoff.md` + `state.json`).

## 8. Thin Local MCP Server (`herdr-sdd-mcp`), MCP Apps & Remote Worker Dispatch

### 8.1 Local MCP Server (`mcp_server/` — `herdr-sdd-mcp`)
Zero-dependency Python `3.10+` MCP server exposing canonical Herdr SDD tooling over **stdio** (default) and loopback-only **`127.0.0.1` Streamable HTTP** (`/mcp`, inheriting `Host`/`Origin` `403`, mandatory `Content-Type: application/json` `415`, `Transfer-Encoding` `400`, `<= 2 MiB` `413`, `NaN` `400`, `Mcp-Session-Id` tracking with `MAX_SESSIONS=64`, and `16`-handler concurrency cap `503`):

```bash
# Registered automatically via root mcp_config.json (Antigravity) and inline .claude-plugin/plugin.json (Claude Code)
herdr-sdd-mcp --transport stdio --repo .
herdr-sdd-mcp --transport http --host 127.0.0.1 --port 0 --repo . [--session-dir "$session_dir"]
```

- **7 Zero-Duplication Tools:** `sdd_validate_context`, `sdd_validate_guide`, `sdd_doctor`, `sdd_verify_branch` (validates sibling linked worktrees via `git rev-parse --git-common-dir`), `sdd_hud_dashboard` (`_meta.ui.resourceUri = ui://herdr-sdd/hud-dashboard`), `sdd_architecture_guide` (`_meta.ui.resourceUri = ui://herdr-sdd/architecture-guide`, static JSON extraction with zero code execution), and `sdd_request_approval` (§7 MCP Elicitation).
- **Durable MCP Tasks (`io.modelcontextprotocol/tasks`) & §7 Elicitation:** Long-running tool calls accept `params.task` (`tasks/get` inline result/error/elicitation, `tasks/result`, `tasks/list`, `tasks/cancel`, `tasks/update`). `sdd_request_approval` (`git_push | budget_override_usd | global_op_rollback | deploy_prod`) builds a flat primitive `mode: "form"` elicitation schema (`approved`, `rationale`, optional `budgetLimitUsd`), returning a non-blocking `input_required` task resumable via `tasks/update` unless an interactive elicitation callback is explicitly wired.
- **Offline MCP Apps (`io.modelcontextprotocol/ui`):** `ui://herdr-sdd/hud-dashboard` and `ui://herdr-sdd/architecture-guide` serve `text/html;profile=mcp-app` with empty `connectDomains`/`resourceDomains` CSP, zero external URLs, zero `innerHTML`, and the full `postMessage` bridge (`event.source === window.parent`, `ui/initialize` -> `ui/notifications/initialized`, `tool-result`, `host-context-changed`, `size-changed`, `tools/call`).

### 8.2 Remote Worker Dispatch (`herdr --machine`)
1. Run `orch-guard.py probe-machines --json` (or inspect `herdr-sdd-doctor --json` `.machines`) to verify saved SSH targets are enabled and reachable.
2. Run `orch-guard.py remote-plan --plan context/changes/<slug>/plan.json --unit "<uid>" [--machine "<label>"] --dry-run --json` to validate `unit.machine` / `unit.remoteCwd` and obtain the allowlisted `herdr --machine <label> worktree|tab|agent ...` command sequence.
3. Dispatch only after confirming `ready: true` and human charter scope; HUD automatically displays `@<machine>` badges without falsely marking remote panes `stale`.
