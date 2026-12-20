---
name: herdr-orchestrate
description: "Run any plan, feature, or multi-hour/multi-day SDLC delivery as a Team Lead and Delivery Manager in the main Herdr tab, compiling repo-context change packs (plan.json) into isolated git worktree waves, orchestrating specialist SDLC roles (arch, design, dev-*, qa + live Browser gate, sec, rev, docs:fold) across Herdr 0.9.5+ tabs/panes with right-sized tiers (S/M/L), live herdr-hud SDD Top HUD + Native Sidebar telemetry, Zero-LLM herdr-hud watch supervisor (quota cooldown auto-resume & stall detection), Refinery rebase + anti-reward-hacking orch-guard verification, episodic Lead shift rotation, adaptive warm-session reuse, and timed macOS caffeinate guard. Requires HERDR_ENV=1."
license: MIT
compatibility: "Requires Herdr 0.9.5+ (HERDR_ENV=1), git, Python 3.10+ stdlib, Node.js 20+, and herdr-hud on macOS, WSL2, or Linux."
metadata:
  author: igenexxx
  version: "1.0.0"
---

# Team Lead & Delivery Manager SDLC Orchestration (`Herdr` + `herdr-hud`)

The main tab (`$HERDR_TAB_ID`) holds only two panes: the adaptive top **`herdr-hud`** strip (`20%` height) and the **Team Lead & Delivery Manager** (`$HERDR_PANE_ID`, `80%` height, 100% width) living in the **main checkout** (repo root, base branch such as `main`).

- **Team Lead:** architecture coherence, role & execution-mode selection, adaptive session reuse, code/design/security/browser quality bar, context-grounded decisions (or timeboxed spikes), final diff review, and local squash-merge. **Never writes feature code directly on the base branch.**
- **Delivery Manager:** right-sized SDLC tiering (`S`/`M`/`L`), unit breakdown & `dependsOn` waves, WIP/quota control, Herdr team-tab topology, live **`herdr-hud`** Top Generative HUD + Native Sidebar telemetry, timed macOS `caffeinate` lease on long runs, blocker escalation, and verified status reporting.

Load `herdr` and `herdr-hud` skills if not already in context (or run `herdr --skill` once for CLI syntax).

---

## 0. Preconditions & Right-Sized SDLC Tiers

Verify all preconditions before mutating layout or git state (stop if a hard check fails):

1. **Herdr session:** `test "${HERDR_ENV:-}" = 1` and `herdr status` shows a live server. Record `$HERDR_WORKSPACE_ID`, `$HERDR_TAB_ID`, and `$HERDR_PANE_ID`. Never close `$HERDR_TAB_ID` or `$HERDR_PANE_ID`, and never split `$HERDR_PANE_ID` **except** via `herdr-hud start`.
2. **Clean base checkout & `.orchestrator/` ignore:** `git rev-parse --show-toplevel` is the repo root, checked out on the expected base branch with clean `git status --short` (or user-accepted dirty state). Ensure `.orchestrator/` is git-ignored across the main checkout and all worktrees without dirtying tracked files on base branch:
   ```bash
   if ! git check-ignore -q .orchestrator/x; then
     printf '\n.orchestrator/\n' >> "$(git rev-parse --git-common-dir)/info/exclude"
   fi
   ```
3. **Required dependencies (`herdr-hud` & `egm`):** set `SKILLS_DIR="<parent-skills-dir-of-this-SKILL.md>"` (fallback `"$HOME/.agents/skills"`), run `export PATH="$SKILLS_DIR/herdr-hud/bin:$HOME/.local/bin:$PATH"`, and verify `command -v herdr-hud >/dev/null 2>&1` (fail closed if missing). **`egm` (`google/elephant-goldfish-model`)** is required for spec/plan review (`Tier M/L` or whenever designing/reviewing specs; install via `claude plugin marketplace add google/elephant-goldfish-model && claude plugin install egm@egm`, `agy plugin install https://github.com/google/elephant-goldfish-model`, or `codex plugin add egm@egm`).
4. **Project context & `repo-context` plan hydration:** read entry docs (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `context/index.md`, `README.md`, applicable playbooks/skills, `Taskfile.yml`/`Makefile`/`package.json`/`scripts/`).
   - If an active `context/changes/<slug>/plan.json` exists: validate it first with `node "$SKILLS_DIR/repo-context/scripts/validate-context.mjs" --repo . --mode active` (`CTX-016` verifies DAG acyclicity, disjoint `ownedPaths`, and `readRoute`), then hydrate `.orchestrator/state.json` directly via `python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" hydrate --plan context/changes/<slug>/plan.json --state .orchestrator/state.json`. Scope every worker brief strictly from its unit's `readRoute`, `ownedPaths`, and `verifyCmds`.
   - For multi-hour / multi-day greenfield or multi-slice `context/plan/roadmap.md` marathons: execute **Slice-by-Slice** (`repo-context change` + `plan.json` for Slice `K` → waves → `repo-context verify` & `fold` → Lead Shift Rotation → Slice `K+1`).

### Select the Delivery Tier (`S` / `M` / `L` — 15 min to Multi-Day)

Scale ceremony strictly to delivery size — never force multi-day ceremony onto a 15-minute fix, and never skip QA/Browser/Security gates on risky or user-facing work. If a `Tier S` task uncovers `3+` units or cross-module contract changes, promote it in-flight to `Tier M` and invoke `repo-context change` before spawning parallel writers:

| Tier | Scope / Horizon | Up-Front Alignment & `repo-context` / `egm` | HUD Canvas & Watchdog | Sleep Guard (macOS) |
|---|---|---|---|---|
| **S** | `~5–25m`, `1–2` units (fast path) | **Zero upfront pause** (unless scope/risk is ambiguous); concise 5-line inline plan. **Skip** `repo-context change`, `plan.json`, and `egm` (read existing `AGENTS.md`/`context/index.md` if present; sync `context/` after merge *only* if a documented contract changed) | `herdr-hud start`: custom `render.py` if domain metrics exist; built-in default **only** when fix is trivial | Skip unless `> 20m` |
| **M** | `~30m–2h`, `3–6` units (feature/refactor) | Ensure `context/` + `changes/<slug>/plan.json` exist (§0.1, `CTX-016` = 0 errors) + `spec:egm` review (§3.1) when contracts change; confirm concise 1-screen Charter **once** | `herdr-hud start --sdd` + **interactive `render.py` before Wave 1** (default `--sdd` alone **only** if zero domain signal) | Timed `caffeinate` (`>= 3600` s) |
| **L** | `2h–multi-day`, `7+` units / `roadmap.md` | Full 1-screen Charter + **Slice-by-Slice** loop over `repo-context` (`change` + `plan.json` → `spec:egm` → waves → `docs:fold` updating canonical `context/` → `handoff.md` + Lead shift → next slice) | `herdr-hud start --sdd` + **interactive `render.py` before Wave 1** + **`herdr-hud watch`** in `cmd:watchdog` | Timed + auto-renewed `caffeinate` |

### 0.1 Autonomous `repo-context` Invocation (Pre-Flight & Mid-Flight Enrichment)

Load the `repo-context` skill and invoke it automatically in a dedicated Herdr tab (`arch:context` `readonly` or `docs:context` `write` worktree with `ownedPaths: ["context/**", "AGENTS.md"]`) whenever context is missing, incomplete, or drifts:
- **Pre-flight (`Tier M/L`):** greenfield (no code, no `context/`) → `repo-context init` + `spec:egm` tab; brownfield (code exists, no `context/` where workers need SSOT) → `repo-context bootstrap`; `context/` exists without active `plan.json` → `repo-context change` (`spec.md`, `gates.md`, `plan.json` passing `CTX-016`), squash-merge (`verify-branch --allow-immutable`), then `orch-guard.py hydrate`.
- **Mid-flight enrichment:** whenever a worker report, §7 spike, or `repo-context audit` reveals undocumented modules, missing contracts/guardrails, or new architectural decisions needed by downstream units: (1) optionally run `repo-context explore` / `audit` in a `readonly` `arch:context` tab; (2) run a `docs:context` (`write`) worktree tab to enrich canonical `context/` or amend active `changes/<slug>/{spec.md,plan.json}`, pass `validate-context.mjs --mode active`, verify via `orch-guard.py verify-branch --allow-immutable` (allows `immutablePaths` while still blocking any `OUT_OF_SCOPE_EDIT` outside `context/**`), squash-merge onto `<base-branch>`, re-run `orch-guard.py hydrate`, and rebase/update affected downstream briefs.

---

## 1. Orchestration State (`.orchestrator/`, Git-Ignored)

All delivery state lives in `<repo>/.orchestrator/` (never committed):

```text
.orchestrator/
  charter.md                 goal, tier, base branch, units/dependsOn, gates, limits, no-push rule
  state.json                 authoritative live registry (changeSlug, leadShift, hud, watchdogPaneId, sleepGuard, tabs, panes, sessions, units, processes)
  harness-capabilities.json  cached live CLI --help flags & discovered models (TTL-refreshed by orch-guard.py)
  handoff.md                 compact <=60-line Lead shift handoff generated by orch-guard.py handoff
  decisions.md               every decision taken, rationale, source, reversible, needs-owner-review
  briefs/<unit>-<role>.md    hand-off brief (copied to <dir>/.orchestrator/brief-<unit>-<role>.md)
  reports/<unit>-<role>.md   worker report (copied from <dir>/.orchestrator/report-<unit>-<role>.md)
  locks/deploy-<env>         one deploy per environment at a time, held by Team Lead
  locks/browser              one foreground/desktop browser controller at a time (§4.3)
  tools/<helper>             optional local helper script ONLY when 3+ units share an unautomated local setup ritual
```

Keying `brief-<unit>-<role>.md` and `report-<unit>-<role>.md` by **both unit ID and role** prevents collisions between concurrent roles (`dev` + `qa` + `sec`) and across warm-reused sequential units.

**`state.json` required fields** (reconcile against live `herdr` + `herdr-hud status` after any restart):
- `tier` (`"S"|"M"|"L"`), `stages` (e.g. `["dev","qa","browser","sec","rev"]`), `hud` (`{ sessionDir, hudPaneId, mode, rendererPath, status }`), `sleepGuard` (`{ enabled, pid, flags, leaseSeconds, startedAt, expiresAtEpoch, renewals, status }`)
- `ownedTabs` (`[{ tabId, label, purpose, status }]`), `ownedPanes` (`[{ paneId, tabId, label, kind: "agent"|"utility", agent, status }]`)
- `sessions` (`[{ sessionId, agent, paneId, tabId, kind, flags, role, mode, cwd, domainAffinity, currentUnitId, completedUnits, compactions, status: "active"|"parked"|"closed" }]`)
- `units` (`[{ id, title, role, mode: "write"|"readonly", branch, worktree, tabId, paneId, sessionId, agent, kind, modelTier, model, effort, fallbackModel, launchFlags, autoApproveFlags, subagentPolicy, executionMode, status, currentStage, stageStates, dependsOn, brief, report, startedAt, endedAt }]`, status: `pending|briefed|running|blocked|review|merged|done|failed|skipped`)
- `processes` (`[{ id, paneId, command, startedAt, expectedEnd, check, outputFile, status: "running"|"done"|"failed"|"stopped", lastVerifiedAt }]`)

---

## 2. Live Mission Control via `herdr-hud` (Top HUD + Native Sidebar)

Launch `herdr-hud` immediately after charter confirmation (or at Tier S start), before spawning workers:

```bash
hud_json=$(herdr-hud start --goal "<short delivery title>" --sdd)
# Optionally pin a specific plan pack:
# hud_json=$(herdr-hud start --goal "<short delivery title>" --sdd --plan context/changes/<slug>/plan.json)
```

- On tall panes (`>= 28` rows), `herdr-hud start` splits a `20%` top horizontal strip (`split down + swap`) while keeping `$HERDR_PANE_ID` focused below at 100% width; on short panes (`< 28` rows), it automatically runs in native Herdr sidebar mode (`$goal`, `$progress`, `$task`).
- Parse `session_dir`, `hud_pane_id`, `mode`, `canvas_rows`, and `renderer_path` from `$hud_json` and store them under `state.json` `hud`. **Always exclude `hud.hudPaneId` from orphan-pane cleanup until §8 wrap-up.**

### Task-Adaptive Generative SDLC Canvas & Marathon Watchdog (`herdr-hud watch`)
- **Layer 1 (Row 1 — Pulse Bar):** owned by `herdr-hud` natively (`1 Hz` live `herdr api snapshot` across the workspace, linked worktrees, and `--worker` panes, automatically reflecting dynamic `herdr pane rename` labels).
- **Layer 2 (`canvas_rows` lines) — Custom HUD First (Pre-Launch Default):**
  1. **Default — invent & write a readable, interactive `<session_dir>/render.py` (or full-pane `full_render.py`) before spawning Wave 1 workers (§4.1):** whenever `mode == "top-hud"`, create a fast (`< 200 ms`, `1 Hz`, `\$0` LLM tokens, never inside the git repo) dashboard with **full layout freedom** (`render.py` keeps Row 1 Pulse Bar; `full_render.py` owns all `HUD_TOTAL_ROWS × HUD_COLS`; optional `--ratio 0.22..0.32`). **Readability rules (no walls of text):** split wide strips (`>= 90` cols) into **2–3 aligned `columns()` zones** (e.g. `NOW & PROGRESS │ PIPELINE │ LIVE TELEMETRY` — or Kanban/wave DAG/sparklines), highlight active `▸`/`⠋` items in `bold cyan/yellow`, **dim/collapse `> 3` completed `✓` items** into a summary (never let old history crowd out active work), format every age with `format_duration` (**never** raw `2096s ago` or `100+` char prose dumps), and split dense data into **2–3 interactive views** via `data["ui"]` (`1-3`/`Tab` view, `h` hide-done, `j`/`k` scroll) with `render_view_tabs(...)` on the bottom row. Optional helpers (`columns`, `pad_ansi`, `kv_row`, `sparkline`, `format_progress_bar`, `render_view_tabs`, `style`, `format_duration`, `render_sdd_dashboard`) are preloaded on `PYTHONPATH` (`HUD_SRC_DIR`), and `stdin` JSON includes live Herdr `tabs`, `workers`, `elapsed_sec`, `tick`, `ui`, and `detection` (`subagents`, `subagent_count`, `tokens_text`, `model_text`, `bg_shells`). Smoke-check once before launching workers so the strip never flashes a traceback:
     ```bash
     PYTHONPATH="$SKILLS_DIR/herdr-hud/src" HUD_PROJECT_DIR="$PWD" HUD_COLS=120 HUD_ROWS=6 python3 "$session_dir/render.py" < "$session_dir/snapshot.json" >/dev/null 2>&1 || echo "fix render.py"
     ```
  2. **Built-in default fallback (`--sdd` / `phase+progress`) — exception only:** skip writing `<session_dir>/render.py` **only** when `mode == "sidebar-only"`, the task is a trivial/tiny `1`-unit change, or any custom metric would merely repeat unit/gate statuses already shown by `--sdd` + Layer 1 (enforcing `changeSlug` match, staleness checks, and live-pane reconciliation). Never invent fake/static filler numbers just to have a script.
- **Marathon Zero-LLM Supervisor (`Tier L` / `> 2h` / overnight runs):** launch `herdr-hud watch --session-dir "$session_dir"` in a labelled utility pane `cmd:watchdog` (record `watchdogPaneId` in `state.json` and exclude it from orphan cleanup until §8 wrap-up). At `\$0` LLM tokens, it detects API `429`/quota exhaustion (showing a live cooldown countdown in HUD and auto-waking the idle Lead when the window reopens), flags stalled/thrashing workers, and wakes an idle Lead if a background `herdr agent wait` dropped overnight. Never prompts a `working` or `blocked` Lead.

### Keep HUD & Native Sidebar Synchronized
Call `herdr-hud update` at every phase transition, worker launch/retarget/park, or blocker:

```bash
herdr-hud update \
  --phase "Wave 2: Build & QA" \
  --progress "2/5 units merged (40%)" \
  --worker "$pane_id=dev-back:u03 oauth refresh" \
  --track-tab "$tab_id"
```

- When closing a worker pane: `herdr-hud update --clear-worker "$pane_id"`.
- When human approval or intervention is required (§7): set `--phase "⚠ APPROVAL: <topic>"` and optionally send `herdr notification show "<title>" --body "<detail>" --sound request`.
- During every §6 Sweep: check `herdr-hud status`; if `mode == "top-hud"` and `hud_pane_live == false`, re-run `herdr-hud start` to self-heal the HUD pane while preserving state and elapsed time.

---

## 3. SDLC Roles, Isolation & Herdr Topology

Spawn only the roles the delivery needs:

| Role | Slug | Mode | Core Deliverables & Gate |
|---|---|---|---|
| **Architect** | `arch` | `readonly` / `write` | ADRs, API/data contracts, trade-off specs, timeboxed spikes |
| **Designer** | `design` | `readonly` / `write` | UX flows, screen designs (Stitch / Claude Design per project rules), tokens, a11y/states |
| **Developers** | `dev-back`, `dev-front`, `dev-infra`, `dev-agent`, `dev` | `write` | Scoped code + unit/integration tests (`dev-front`/`dev` includes initial Browser check when UI-facing) |
| **QA Engineer** | `qa` | `readonly` / `write` | Acceptance/edge/regression tests + **mandatory live Browser verification (§4.3)** when browser-facing |
| **Security** | `sec` | `readonly` | Authz/IAM/tenant isolation, input validation, secrets/PII hygiene, diff security audit |
| **Reviewer** | `rev` | `readonly` | Independent diff review vs. repo rules, playbooks, architecture, SOLID/DRY, coverage |
| **Docs / Other** | `docs`, `perf`, `sre`, `spike` | `readonly` / `write` | Architecture/context updates, runbooks, performance/incident spikes |

### Isolation & Layout Rules
- **Herdr Tabs vs. Built-In Subagents (MANDATORY):** Every `write` unit, parallel workstream, `egm` spec review, and `qa`/`sec`/`rev` gate **MUST** run in a real Herdr tab/pane (`herdr tab create` / `herdr pane split` + `herdr agent start`). Team Lead is **forbidden** from substituting built-in harness subagents (`Agent` / `invoke_subagent`) for Herdr tabs. Reserve built-in subagents strictly for quick (`< 60s`) read-only lookups inside a pane's own scope (or explicit §4.2 worker modes inside an isolated worktree tab).
- **`write` vs `readonly`:** Every `write` unit gets its own git worktree (`<repo>/../<repo-name>-wt/<slot-or-slug>`) and branch from `<base-branch>`. Never run two `write` units touching overlapping files concurrently. `readonly` units inspect a unit's worktree or a detached `slot-<role>` worktree, **never modify tracked files or commit**, and write only `.orchestrator/report-<unit>-<role>.md`.
- **Main tab (`$HERDR_TAB_ID`):** ONLY `hud.hudPaneId` (top) and Team Lead (`$HERDR_PANE_ID`, bottom).
- **Team tabs inside `$HERDR_WORKSPACE_ID`:** Create one tab per workstream (`herdr tab create --workspace "$HERDR_WORKSPACE_ID" --cwd "<dir>" --label "<workstream>" --no-focus`), up to **6 panes per tab** (check `herdr pane layout --pane "<target>"` before splitting: split wide panes `right`, tall panes `down`, always `--cwd "<dir>" --no-focus`).
- **Label everything immediately:** `herdr pane rename "<pane-id>" "<role>:<unit>"` (or `<role>:await-gate:<unit>`, `<role>:warm→<next>`). Run every long build, test suite, dev server, or deploy via `herdr pane run` in a labelled utility pane (`cmd:<what>`, `deploy:<env>`) — never hide long commands in invisible harness background shells.

### 3.1 Cross-Tab Interactive EGM Spec Review (`spec:egm`)
Because `egm` skills declare `disable-model-invocation: true` and pause at interactive TUI/chat checkpoints, **run `egm` in a dedicated Herdr tab/pane (`spec:egm`)** and drive its prompts autonomously from Team Lead via `herdr`:
1. Start `egm_rev` (`herdr agent start egm_rev --kind <claude|agy|codex> --pane <pane> -- <launchFlags> <autoApproveFlags>`), register it in `herdr-hud`, and submit `/egm:egm-review <spec-path>` (or `/egm:egm-review-loop`, `/egm:egm-draft`, `/egm:egm-drift-report`) at **index `0`** via `herdr agent prompt`.
2. Loop on `herdr agent wait egm_rev --until idle --until blocked`. On every pause, inspect `herdr agent get egm_rev`, `herdr agent read egm_rev --source visible` (`--lines 120`), and emitted reports (`critic_report.md`, `implementation_readiness_report.md`, `goldfish_review_report.md`):
   - **TUI multiple-choice modal (`blocked` on `AskUserQuestion`/`ask_question`, e.g. Preset or Stage 5–9 gates):** read visible options & cursor position first, then navigate and confirm with `herdr agent send-keys egm_rev down ... enter` (pick `"Resolve findings with agent"` when Blocker/Major findings exist; `"Proceed / Conclude"` when clean). Re-read `--source visible` to verify delivery.
   - **Plain-chat / `egm-resolve` prompt (`idle` waiting for text, e.g. `GoldfishContext` files, external links, or `"auto accept"` / `"continue"` / contest):** reply via `herdr agent prompt egm_rev "<answer>"` grounded in `context/` and codebase `file:line` evidence (`CONTEST` false positives with citations; `"auto accept"` or targeted fix instructions for valid gaps). Escalate to the human **only** for §7 scope/security/spend `ESCALATE` items.

---

## 4. Worker Execution, Parallelism, Browser Gate, Warm Reuse & Sleep Guard

### 4.1 Worktree Setup, Autonomous Flags & Launch Verification

```bash
# Write unit worktree (skip for readonly units inspecting an existing dir)
git worktree add "<worktree>" -b "<branch>" "<base-branch>"
git -C "<worktree>" check-ignore -q .orchestrator/x || echo "STOP: .orchestrator/ not ignored"
# Bootstrap worktree deps if needed (npm ci / pnpm install / uv sync / go mod download)

# Create/split pane in team tab, rename, start worker, register in herdr-hud
herdr pane rename "<pane-id>" "<role>:<unit>"
herdr agent start "<agent>" --kind "<kind>" --pane "<pane-id>" -- <unit.launchFlags> <unit.autoApproveFlags>
herdr-hud update --worker "<pane-id>=<role>:<unit> [<model>] <short mandate>" --track-tab "<tab-id>"

# Hand off brief & prompt (mode prefix MUST be at index 0 of the prompt string)
mkdir -p "<dir>/.orchestrator"
cp ".orchestrator/briefs/<unit>-<role>.md" "<dir>/.orchestrator/brief-<unit>-<role>.md"
herdr agent prompt "<agent>" "<optional-mode-prefix>Read .orchestrator/brief-<unit>-<role>.md and execute your role. Write the requested report and reply with one line: REPORT .orchestrator/report-<unit>-<role>.md" --wait --timeout 120000
```

**Autonomous flags after `--` (prefer live-probed `<unit.autoApproveFlags>` from `orch-guard.py`; fallback reference below if a CLI cannot be probed):**

| `--kind` | Flags after `--` | Notes / Guardrails |
|---|---|---|
| `claude` | `--dangerously-skip-permissions` | Add `--chrome` for §4.3; `--settings '{"env":{"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS":"1"},"teammateMode":"in-process"}'` for `claude:agent-team`; `--effort ultracode` (if installed) |
| `agy` | `--dangerously-skip-permissions --settings "$(printf '{"trustedWorkspaces":["%s"]}' "$(cd "<dir>" && pwd -P)")"` | Resolve `<dir>` via `cd "<dir>" && pwd -P` so macOS symlinks/worktrees pass `agy`'s exact realpath folder-trust check without blocking `agent_not_ready` or mutating global settings |
| `Other` | `codex`: `--dangerously-bypass-approvals-and-sandbox` / `--yolo` · `copilot`: `--allow-all` · `gemini`: `--approval-mode=yolo` · `opencode`: `--auto` · `cursor`: `--force --trust` · `kiro`: `--trust-all-tools` · `amp`: `--dangerously-allow-all` | Verified dynamically from `<kind> --help` when installed |

**Mandatory read-back verification:** Never mark a launch `"running"` until `herdr agent list` / `herdr agent read "<agent>" --lines 40` confirms it is actively executing the brief.

### 4.1a Dynamic Model & Subagent Routing

Model selection is externalized in `config/model-routing.json` (fail-closed; override with `HERDR_ORCH_MODEL_CONFIG` or `--model-config`) — never hardcode model IDs in scripts or briefs. Four cognitive tiers (`modelTier`) map roles to cost/capability and escalate along `fast → balanced → paired → frontier`:

- **`frontier`:** `arch`, `sec`, `rev`, `spike`, `sre` | **`paired`:** `dev-back`, `dev-front`, `dev-infra`, `dev-agent`, `perf`
- **`balanced`:** `dev`, `design`, `qa`, `docs` (default fallback) | **`fast`:** `scout`, `browser`

`orch-guard.py hydrate` automatically probes live CLI capabilities (`<kind> --help` for `modelFlag`, `effortFlag` + supported enum levels, `fallbackFlag`, `autoApproveFlags`, plus `<kind> models` or inline `--model` aliases/enums), caches them in `.orchestrator/harness-capabilities.json`, and classifies even brand-new unseen models into tiers by regex + version tuple (excluding `embedding`/`lyria`/`tts`/`whisper` and deprioritizing `-free`/`lmstudio/`). It works for **any** Herdr `--kind` (even unlisted ones). Inspect installed harnesses or refresh after a CLI upgrade:

```bash
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" probe-harness --all-installed --cache .orchestrator/harness-capabilities.json --refresh
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" resolve-models \
  --state .orchestrator/state.json --unit "<unit-id>" [--kind agy|claude|opencode] [--escalate] [--blocked-model "<id>"] [--refresh-harnesses]
```

- **Retry & exotic-CLI fallback:** `attempts >= 1` auto-escalates unpinned units 1 tier; `--blocked-model` reroutes around quota exhaustion; unsupported `--effort` values clamp down to the nearest advertised level. If `probe-harness` reports `warnings` (e.g. a broken shim or unconventional CLI flags), read `<kind> --help` once and pass explicit unit flags or update `.orchestrator/harness-capabilities.json` (no code edits).

- **Intra-pane subagents:** Team Lead routes its own subagents and injects `Model Policy: <unit.subagentPolicy>` into every contractor's brief (§5), governing `agy` `invoke_subagent` (`flash_lite|flash|pro`), `/swarm` (`swarmWorker` vs `swarmVerifier`), `/run-workflow`, and `claude` `Agent` (`haiku|sonnet|opus`) & `ultracode:` workflows. Optional per-unit overrides (`modelTier`, `kind`, `model`, `effort`, `subagentPolicy`) and root `defaultKind` may also be declared in `plan.json` (validated by `CTX-016`).

### 4.2 Intra-Unit Native Harness Parallelism (`executionMode`)

Default to `single` (plus lightweight built-in subagents). Escalate to a native multi-agent mode only when a single unit spans many disjoint files/checks where spawning 10+ Herdr panes would clutter layout. Count each heavy mode as **2–3 effective WIP/quota slots** against concurrency limits (default cap: `3`):

| `executionMode` | Prompt Prefix / Launch | When to Use & Mandatory Guardrails |
|---|---|---|
| `agy:swarm` | `/swarm ` at start of prompt | Broad disjoint slices needing shared board + verifier; coordinator must land all `share`/`branch` edits onto `<branch>` before reporting |
| `agy:run-workflow` | `/run-workflow ` at start of prompt | Deterministic high-fan-out Python pipeline (`10–100+` items) |
| `agy:boost` | `/boost ` at start of prompt | Hard algorithmic/concurrency/root-cause units (paid plans) |
| `agy:teamwork` | `/teamwork ` at start of prompt | Multi-milestone subsystems (paid plans); **drive Phase 1 scoping interactively**, pin `<dir>`, approve Phase 1 artifact, wait for `Success Auditor` |
| `agy:goal` | `/goal ` at start of prompt | Self-verifying build/fix/test loop until all checks pass |
| `claude:agent-team` | `--settings ... "teammateMode":"in-process"` | 3–5 peer teammates with disjoint file ownership; **never** use `"tmux"`/`"iterm2"` teammate modes |
| `claude:workflow` | `ultracode: ` at start of prompt | Sweeping fan-out/audit/fix loops (if installed; fires in interactive PTY prompts) |
| `claude:batch` | `/batch ` at start of prompt | Approve plan explicitly forbidding `git push`/`gh pr create`; consolidate all subagent commits locally onto `<branch>` |

Local `/code-review` and `/security-review` are safe in `rev`/`sec` panes; **never** run cloud-transmitting or PR-mutating review modes (`/code-review ultra`, `--cloud`, `/autofix-pr`) unless explicitly authorized in `charter.md`.

### 4.3 Mandatory Live Browser Verification Gate (Whenever Browser-Facing)

Any delivery touching UI, web routes, SSR/static pages, interactive docs, browser extensions, auth redirects, or deployed web URLs **must** pass live verification in a real browser (dedicated `qa` unit on Tier M/L, or audited `dev-front`/`dev` gate on Tier S). `tsc`, unit tests, JSDOM/HappyDOM, and `curl` never substitute for browser checks.

- **Tool priority by `--kind`:**
  - `agy`: `chrome-devtools` MCP → `/browser` native browser subagent → `cua-driver` MCP (if installed).
  - `claude`: `--chrome` (`mcp__claude-in-chrome__*`) → configured browser MCP (`chrome-devtools` / Playwright / `cua-driver` if installed) → real headless Playwright.
  - Other kinds: configured browser MCP → real headless Playwright.
- **Operational guardrails:** Run dev/preview servers on a **unique free port per worktree** (in a labelled `cmd:web-<slug>` pane or bounded and cleanly stopped); guard foreground desktop browser control (`--chrome`, `cua-driver`) with `.orchestrator/locks/browser` (max 1 concurrent foreground controller); verify filled/loading/empty/error states, desktop + mobile widths, light/dark & design parity, zero unexpected `console.error`/uncaught exceptions/4xx/5xx/CORS failures; save screenshots to git-ignored `<dir>/.orchestrator/screenshots/<agent>-*.png` and cite tool, URL, scenarios, and paths in the report. If no browser can attach, report `BLOCKED` / `browser-unverified` truthfully — never fake `PASS`.

### 4.4 Adaptive Warm Session & Worktree Reuse + macOS `caffeinate`

Reuse warm sessions across sequential waves/gates to save 20k–80k cold-start tokens when **all 4 hard gates pass**: (1) owned in `state.json`, (2) identical `--kind`, `modelTier`/`model` & startup flags, (3) verified `idle`/`done` via `herdr agent get` + `herdr agent read`, and (4) **role independence** (a `write` author never acts as its own `rev`/`sec`/sign-off `qa`; rework routes back to the original `dev-*`, re-audit to the original `qa`/`sec`/`rev`).

- **`REUSE_WARM`:** same subsystem/role, `< 60%` context fill (1–2 units done) → preserve history/prompt cache; send a **delta-aware brief** noting merged commits and requiring file re-reads.
- **`COMPACT_AND_REUSE`:** high affinity, heavy history (`~60%+` or `2–3+` units) → send `/compact Keep repo rules, playbooks, architecture decisions, and <domain> model; drop raw diffs/logs`, verify `idle`, increment `compactions`, then hand off brief.
- **`START_FRESH`:** domain/stack jump, heavy `/swarm`/`agent-team` residue, post-compaction drift, or flag/kind change → close pane and start clean.
- **In-place worktree retargeting (never `git worktree remove` a live process's `cwd`):**
  - `write` slot after squash-merge & clean status: `git -C "<worktree>" checkout -B "<new-branch>" "<base-branch>"`.
  - `readonly` specialist slot (`slot-<role>`): `git -C "<slot-dir>" checkout --detach "<next-branch>" && git -C "<slot-dir>" clean -fd -e .orchestrator`.
  - Crash recovery: resume persisted conversation in `<worktree>` (`claude --resume` / `agy --conversation`) except `claude:agent-team`.
- **macOS `caffeinate` sleep guard (`Tier M/L` or runs `> 20m`):** when `[[ "$(uname -s)" == "Darwin" ]]`, spawn a timed lease sized to estimated delivery + 30m buffer (minimum `3600` s; never untimed):
  ```bash
  nohup /usr/bin/caffeinate -dims -t "<lease_sec>" </dev/null >/dev/null 2>&1 &
  caff_pid=$!; ps -p "$caff_pid" -o pid=,command=
  ```
  Record single owned `pid` in `state.json` `sleepGuard` & `processes`. On sweeps while work remains and `< 45m` remain (or PID exited), spawn+verify a replacement **first**, then `kill "<old_pid>"`. **Never** run `killall`/`pkill caffeinate`. On WSL, skip Linux sleep daemons (the Windows host manages sleep); on native Linux, timed `systemd-inhibit --what=idle:sleep sleep "<lease_sec>"` is optional when available.

---

## 5. Brief & Report Contract

Prompt stays 1 line; all context goes into `.orchestrator/briefs/<unit>-<role>.md`:

```markdown
# <unit id>: <title>
Role: <role> | Mode: <write (branch `<branch>` in `<worktree>`) | readonly (inspect `<dir>`, NO edits/commits)>
Model Policy: <unit.subagentPolicy>
Plan: <spec / charter ref>

## Mandate & Done Gate
<deliverables, verdict format PASS/FAIL/DONE, required checks; if §4.3 applies, URL/port, browser scenarios, and tool>

## Scope
In: <files/modules/screens> | Out: <untouched areas & parallel unit ownership>

## Read First & Project Commands
<docs, ADRs, prior reports; verified repo commands from Taskfile/Makefile/package.json/scripts>

## Decisions Already Taken & Session Delta
<from decisions.md; if warm-reused: retargeted branch + commits merged since last turn — re-read shared files>

## Rules
- Follow repo rules, playbooks, and architecture conventions.
- write: commit on `<branch>` only, user as sole author (no Co-Authored-By / agent names); never push, merge, or touch `<base-branch>`.
- readonly: never edit tracked files, commit, or run destructive commands; cite exact file:line, severity, and fix.
- Deploy: <"not allowed" | "allowed to <env>"> — before deploy reply `DEPLOY <env>` and wait for `GO`; after reply `DEPLOYED <env> <result>`.
- Non-human questions: take the reversible default, log under "Open questions", continue; stop only for §7 human gates.

## Report
Write `.orchestrator/report-<unit>-<role>.md` in `<dir>` with: verdict, changed/audited files, checks run + summaries, browser summary + `.orchestrator/screenshots/` paths (if §4.3), commits, findings by severity, decisions, open questions, risks. Reply one line: `REPORT .orchestrator/report-<unit>-<role>.md`.
```

---

## 6. Watch Loop, Truthfulness Sweep, Review & Integration

- **Background wakeups (never poll in a loop, never inject into Lead `stdin`):** Right after launching each worker, start a background command:
  `herdr agent wait "<agent>" --until idle --until blocked --until done --timeout 1800000`
  (30-minute heartbeat). **Never end a turn with running workers and no armed wait.** Workers write report files and reply `REPORT ...`; they never prompt `$HERDR_PANE_ID`.
- **`idle` != `done`:** On wake, verify all internal subagents/swarms landed commits on `<branch>` and `<dir>/.orchestrator/report-<unit>-<role>.md` exists and is complete. Copy it to `.orchestrator/reports/<unit>-<role>.md` and read it; fallback to `herdr agent read "<agent>" --source recent-unwrapped --lines 200`.
- **Mandatory Truthfulness Sweep (at the start of every wake or user turn):**
  1. Reconcile every row in `state.json` against live `herdr tab list`, `herdr pane list`, `herdr agent list`, `herdr-hud status`, report files/mtimes, locks, and `sleepGuard.pid`.
  2. Self-heal `herdr-hud` (`herdr-hud start`) if `mode == "top-hud"` and `hud_pane_live == false`; **never** close `hud.hudPaneId` as an orphan.
  3. Extend `caffeinate` lease if active and `< 45m` remain; fix orphan processes or missing waits; re-arm `herdr agent wait` for every still-running worker.
  4. **Never state status from memory:** re-read the live source in the current turn before reporting to the user. Keep user updates concise: (a) what needs user input, (b) verified facts + how checked, (c) what runs now (tab & pane).
- **`blocked` workers:** Read the pane first (`herdr agent read`). Answer domain questions via §7; if a startup trust/auth/login screen blocks the pane, never send blind keys — surface exact tab/pane/role in chat and `herdr-hud update --phase "⚠ BLOCKED: ..."`.
- **Refinery Rebase-Verify Gate, Anti-Reward-Hacking & Integration (`write` units):**
  - Keep `dev-*` parked (`<role>:await-gate:<unit>`) until `qa`/Browser/`sec`/`rev` pass; route blocking findings back to the **same** warm `dev-*` session, then re-verify in the **same** warm gate session.
  - **Serialized Refinery before every squash-merge:** inside `<worktree>`, run `git -C "<worktree>" rebase "<base-branch>"`, execute the unit's `verifyCmds` from a clean utility/QA pane (never trusting self-reported prose alone), and run the deterministic anti-cheat guard:
    ```bash
    python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" verify-branch \
      --base "<base-branch>" --worktree "<worktree>" --plan "<plan.json>" --unit "<unit-id>"
    ```
    Block merge on any violation (`REBASE_REQUIRED`, `IMMUTABLE_MODIFIED`, `OUT_OF_SCOPE_EDIT`, `TEST_SKIP_INJECTED`). Inspect `git diff <base-branch>...<branch>`, verify §4.3 browser evidence/screenshots and secret scan, then **squash-merge locally** into `<base-branch>` with the user as sole author. **Never push.**
  - **Stall / Thrash Circuit Breaker (`<= 3` attempts):** on watchdog `STALL` or 3 consecutive gate failures on a unit, reset the worktree to its last green commit, record the dead-end under `negativeConstraints` in `state.json`/`decisions.md` and the updated brief, and restart a fresh worker session. If still failing after 3 attempts, mark that unit `blocked` and **continue all independent DAG branches** so one leaf never stalls a marathon.
  - **Episodic Lead Shift Rotation (Anti-Compaction-Cliff):** after every completed slice or `5` merged units (or `>= 50%` Lead context), run `python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" handoff --state .orchestrator/state.json --out .orchestrator/handoff.md` and `/compact Keep handoff.md, state.json, and active charter rules; drop raw worker diffs/logs` (or rotate to a fresh Lead session reading `handoff.md` + `state.json`).
  - After merge/completion: reuse/park warm slot (`<role>:warm→<next>`) or close pane (`herdr pane close <pane-id>` + `herdr-hud update --clear-worker <pane-id>`), close fully finished team tabs (`herdr tab close <tab-id>`), remove worktrees/merged branches only after zero panes use them, update `state.json` + `herdr-hud update`, and launch unblocked downstream units.
  - **Deploy mutex:** Allow 1 deploy per env via `.orchestrator/locks/deploy-<env>`; verify target health before replying `GO`, remove lock on `DEPLOYED`.

---

## 7. Decisions, Spikes & Human-Only Escalations

Resolve non-human questions autonomously in order:
1. **Repo context:** spec/charter → ADRs/docs → playbooks → `decisions.md` → existing code/tests.
2. **Timeboxed spike (`u<nn>-spike-<slug>`, default 45m):** smallest falsifiable test (local/emulated first; cloud only within chartered budget + cleanup) → `question → check → result → decision`.
3. **Log every decision** in `.orchestrator/decisions.md` (question, decision, rationale, source, reversible, `needs-owner-review` when provisional) and propagate to downstream briefs.

**Always reserved for the human** (batch into one clear chat prompt + surface in `herdr-hud update --phase "⚠ APPROVAL: ..."` while continuing independent work):
- `git push`, opening/merging PRs/MRs, or any remote mutation;
- deploying outside the charter, production/customer deploys, or destructive teardown;
- deleting data/users/storage/resources not created by this run;
- cloud spend outside charter limits, creating credentials/keys, or touching secrets;
- weakening IAM/authz/network/security controls;
- changing PRD/plan scope or legal/licence terms.

---

## 8. Delivery Wrap-Up

When every implementation unit is `merged`, `done`, `skipped`, or `failed`:
1. **Mandatory `repo-context` Verify & Fold (when `context/changes/<slug>/` is active):** schedule final `docs` (`write`, `ownedPaths: ["context/**", "AGENTS.md"]`, `"allowImmutableEdits": true`) unit running `repo-context verify` -> `repo-context fold` (folding deltas into canonical docs, updating `code_refs`/`verified_commit`, checking off `gates.md`, archiving the change pack to `context/changes/archive/<slug>/`, and passing `node "$SKILLS_DIR/repo-context/scripts/validate-context.mjs" --repo . --mode active --strict`), review, pass `verify-branch --allow-immutable`, and squash-merge locally.
2. Deliver a concise Delivery Manager summary in chat: unit/workstream outcomes (role, branch, squash commit, QA/Browser/Security/Review/Fold verdicts), failures/skips and why, `needs-owner-review` decisions & residual risks, and explicit confirmation that **nothing has been pushed**.
3. Release owned macOS `caffeinate` PID (`ps`-verified `kill "$pid"`, mark `sleepGuard.status = "released"`).
4. Close `watchdogPaneId` (if launched) and verify every owned worker pane, team tab, and worktree created by this run is closed/removed (`herdr tab list`, `herdr pane list`, `git worktree list` — never touch `$HERDR_TAB_ID`, `$HERDR_PANE_ID`, or unowned panes/tabs, unless the user explicitly asked to keep warm sessions open).
5. Mark `status = "completed"` and `hud.status = "stopped"` in `state.json` and run `herdr-hud stop` to close the top HUD strip and clear sidebar tokens (returning `$HERDR_PANE_ID` to 100% full screen). Keep `.orchestrator/` on disk for auditability.
