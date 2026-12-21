---
name: herdr-orchestrate
description: "Run any plan, feature, or multi-hour/multi-day SDLC delivery as a Team Lead and Delivery Manager in the main Herdr tab, compiling repo-context change packs (plan.json) into isolated git worktree waves, orchestrating specialist SDLC roles (arch, design, dev-*, qa + live Browser gate, sec, rev, docs:fold) across Herdr 0.9.5+ tabs/panes with right-sized tiers (S/M/L), live herdr-hud SDD Top HUD + Native Sidebar telemetry, Zero-LLM herdr-hud watch supervisor, Safety 2.0 PreToolUse hooks + OS sandboxing, Refinery rebase + anti-reward-hacking orch-guard verification, episodic Lead shift rotation, adaptive warm-session reuse, and timed macOS caffeinate guard. Requires HERDR_ENV=1."
license: MIT
compatibility: "Requires Herdr 0.9.5+ (HERDR_ENV=1), git, Python 3.10+ stdlib, Node.js 20+, and herdr-hud on macOS, WSL2, or Linux."
metadata:
  author: igenexxx
  version: "2.0.0"
---

# Team Lead & Delivery Manager SDLC Orchestration (`Herdr` + `herdr-hud`)

The main tab (`$HERDR_TAB_ID`) holds **only two panes**: the adaptive top **`herdr-hud`** strip (`20%` height) and the **Team Lead & Delivery Manager** (`$HERDR_PANE_ID`, `80%` height, 100% width) in the **main checkout** (repo root on `<base-branch>`, e.g. `main`).

- **Team Lead:** architecture coherence, role/mode selection, warm reuse, quality/security/browser bar, context-grounded decisions or spikes, diff review, and local squash-merge. **Never writes feature code directly on `<base-branch>`.**
- **Delivery Manager:** right-sized tiers (`S`/`M`/`L`), `dependsOn` waves, WIP/quota control, Herdr tab topology, live `herdr-hud` HUD + Sidebar, macOS `caffeinate` lease, blocker escalation, and verified status reporting.

Load `herdr` and `herdr-hud` skills if not already in context (or run `herdr --skill` once).

### Deep Reference Guides
- **[Safety 2.0 Hooks, OS Sandboxing, Pluggable VCS (`git`/`jj`), Remote Workers & Worktrees](references/safety-hooks-and-worktrees.md)** — `init-worktree --vcs-mode`, `vcs-rollback` (isolated vs `--global-op`), `VcsAdapter` (`git`/`jj`), remote `herdr --machine` (`probe-machines`, `remote-plan --dry-run`), `record-event`, `rebuild-state`, `PreToolUse` hooks + `.jj` guards, `bwrap`/`sandbox-exec`, `verify-branch` codes.
- **[Model Routing, Cross-Provider `429` Failover & Subagents](references/model-routing-and-subagents.md)** — 4-tier routing (`config/model-routing.json`), `probe-harness`/`resolve-models --blocked-kind`, `fallbackKinds`/`blockedKinds[]`/`unit.failover`, autonomous flags, `subagentPolicy`, `executionMode` table.
- **[Phase Playbooks, OTLP FinOps, MCP Platform, Browser Gate, Warm Reuse & Brief Template](references/phase-playbooks.md)** — autonomous `repo-context`, `render.py`/`full_render.py`, `herdr-hud otlp` + `budget_override_usd`, `herdr-sdd-mcp` (Tasks, §7 Elicitation, MCP Apps), `quota_failover`, cross-tab `spec:egm`, Browser Gate (§4.3), warm reuse + `caffeinate`, Brief template.

---

## 0. Preconditions & Right-Sized SDLC Tiers

Verify before mutating layout or git state (stop if a hard check fails):

1. **Herdr session:** `test "${HERDR_ENV:-}" = 1` and `herdr status` shows a live server. Record `$HERDR_WORKSPACE_ID`, `$HERDR_TAB_ID`, `$HERDR_PANE_ID`. Never close `$HERDR_TAB_ID`/`$HERDR_PANE_ID`, and never split `$HERDR_PANE_ID` **except** via `herdr-hud start`.
2. **Clean base checkout:** repo root on expected `<base-branch>` with clean `git status --short` (or user-accepted state). Keep `.orchestrator/` and `.evidence/` excluded via `<git-common-dir>/info/exclude` (handled atomically by `orch-guard.py init-worktree`).
3. **Dependencies (`herdr-hud` & `egm`):** set `SKILLS_DIR="<parent-skills-dir>"` (fallback `"$HOME/.agents/skills"`), `export PATH="$SKILLS_DIR/herdr-hud/bin:$HOME/.local/bin:$PATH"`, and verify `command -v herdr-hud >/dev/null 2>&1` (run `herdr-sdd-doctor` to check all 24 harnesses and OS sandbox readiness). **`egm`** (`google/elephant-goldfish-model`) is required for `Tier M/L` spec reviews.
4. **Context & plan hydration:** read `AGENTS.md`, `context/index.md`, `README.md`, and active playbooks.
   - If active `context/changes/<slug>/plan.json` exists: validate with `node "$SKILLS_DIR/repo-context/scripts/validate-context.mjs" --repo . --mode active` (`CTX-016`), then hydrate via `python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" hydrate --plan context/changes/<slug>/plan.json --state .orchestrator/state.json`. Scope briefs strictly from `readRoute`, `ownedPaths`, and `verifyCmds`.
   - For multi-slice `context/plan/roadmap.md` runs: execute **Slice-by-Slice** (`change` -> waves -> `verify` & `fold` -> Lead Shift Rotation -> next slice).
   - **Autonomous `repo-context`:** when context is missing (`init`/`bootstrap`/`change`) or drifts mid-flight (`explore`/`audit`/`docs:context`), run `repo-context` in a dedicated Herdr tab (`arch:context` `readonly` or `docs:context` `write` scoped to `["context/**", "AGENTS.md"]`; see [phase-playbooks.md](references/phase-playbooks.md)).

### Delivery Tiers (`S` / `M` / `L`)

Promote `Tier S` to `Tier M` in-flight (invoking `repo-context change`) if scope grows to `3+` units or crosses module contracts:

| Tier | Scope | Up-Front Alignment & `repo-context` / `egm` | HUD & Watchdog | Sleep Guard (macOS) |
|---|---|---|---|---|
| **S** | `~5–25m`, `1–2` units | **Zero upfront pause** (unless ambiguous); 5-line plan. Skip `change`/`plan.json`/`egm` | `herdr-hud start`: custom `render.py` if domain metrics exist; default only for trivial fixes | Skip unless `> 20m` |
| **M** | `~30m–2h`, `3–6` units | `context/` + `plan.json` (`CTX-016` = 0) + `spec:egm` on contract changes; 1-screen Charter **once** | `herdr-hud start --sdd` + **interactive `render.py` before Wave 1** | Timed `caffeinate` (`>= 3600` s) |
| **L** | `2h–multi-day`, `7+` units | Full Charter + **Slice-by-Slice** (`change` -> `spec:egm` -> waves -> `docs:fold` -> `handoff.md` shift) | `herdr-hud start --sdd` + **interactive `render.py` before Wave 1** + **`herdr-hud watch`** (`cmd:watchdog`) | Timed + auto-renewed `caffeinate` |

---

## 1. Orchestration State (`.orchestrator/`, Git-Ignored, `0o700`)

All delivery state lives in `<repo>/.orchestrator/` (mode `0o700`, never committed):
- `charter.md`, `decisions.md`, `handoff.md` (`<= 60` lines via `orch-guard.py handoff`), `harness-capabilities.json`
- `events.jsonl` + `.state.lock` (`fcntl.flock`) + materialized `state.json` (mutate via `orch-guard.py record-event`; recover via `orch-guard.py rebuild-state`)
- `policies/unit-policy-<unitId>.json` (`0o700`/`0o600`, stored **outside** writable worker worktrees)
- `briefs/<unit>-<role>.md` & `reports/<unit>-<role>.md` (keyed by **both** unit ID and role)
- `locks/deploy-<env>` (1 deploy/env) & `locks/browser` (1 foreground browser controller)

Required `state.json` fields (reconcile against live `herdr` + `herdr-hud status` after any restart): `tier`, `stages`, `lastEventSeq`, `hud` (`sessionDir`, `hudPaneId`, `mode`, `rendererPath`, `status`), `watchdogPaneId`, `sleepGuard`, `ownedTabs`, `ownedPanes`, `sessions`, `units` (`pending|briefed|running|blocked|review|merged|done|failed|skipped`), `processes`.

---

## 2. Live Mission Control via `herdr-hud`

Launch `herdr-hud` immediately after charter confirmation (or Tier S start), before spawning workers:

```bash
hud_json=$(herdr-hud start --goal "<short delivery title>" --sdd)
# Optional: --plan context/changes/<slug>/plan.json  --transport auto|socket|subprocess
```

- On `>= 28` rows, splits a `20%` top strip keeping `$HERDR_PANE_ID` below at 100% width; on `< 28` rows, uses native Herdr sidebar mode (`$goal`, `$progress`, `$task`).
- Save `session_dir`, `hud_pane_id`, `mode`, and `renderer_path` under `state.json` `hud`. **Never close `hud.hudPaneId` until §8 wrap-up.**
- **Custom HUD First:** when `mode == "top-hud"`, write and smoke-check a fast (`< 200 ms`, `1 Hz`, `$0` tokens) interactive `<session_dir>/render.py` (or `full_render.py`) **before Wave 1** — skip only for `sidebar-only`, tiny 1-unit fixes, or zero-signal tasks (rules in [phase-playbooks.md](references/phase-playbooks.md)).
- **Embedded OTLP FinOps Collector:** `herdr-hud start` auto-starts the loopback `127.0.0.1` OTLP collector by default (exposing `otlp_endpoint` in JSON output and `<session_dir>/otlp.json`; `--no-otlp` disables; standalone `herdr-hud otlp` is only needed in `sidebar-only` mode). Unpause `⚠ BUDGET` after human approval via `herdr-hud update --state-json '{"budget_override_usd": N}'` (see [phase-playbooks.md](references/phase-playbooks.md)).
- **Watchdog (`Tier L` / `> 2h`):** run `herdr-hud watch --session-dir "$session_dir"` in `cmd:watchdog` (`watchdogPaneId` excluded from orphan cleanup until §8) for `budget_exceeded` pauses, worker `429` `quota_failover` wakeups, cooldown resume, and stall detection.
- **Sync:** call `herdr-hud update --phase "<p>" --progress "<n/m>" --worker "<pane_id>=<role>:<unit> <mandate>" --track-tab "<tab_id>"` on every state change (`--clear-worker` on close; `--phase "⚠ APPROVAL: ..."` on human gates; self-heal via `herdr-hud start` if `hud_pane_live == false`).

---

## 3. SDLC Roles, Isolation & Herdr Topology

| Role | Slug | Mode | Deliverables & Gate |
|---|---|---|---|
| **Architect** | `arch` | `readonly`/`write` | ADRs, contracts, trade-off specs, spikes |
| **Designer** | `design` | `readonly`/`write` | UX flows, screen designs, tokens, a11y/states |
| **Developers** | `dev-back`, `dev-front`, `dev-infra`, `dev-agent`, `dev` | `write` | Scoped code + adversarial tests (+ initial Browser check if UI) |
| **QA** | `qa` | `readonly`/`write` | Edge/regression tests + **mandatory live Browser Gate (§4.3)** if UI |
| **Security** | `sec` | `readonly` | Authz/IAM/isolation, input validation, secrets/PII, diff audit |
| **Reviewer** | `rev` | `readonly` | Independent diff review vs. rules, SOLID/DRY, coverage |
| **Docs/Other** | `docs`, `perf`, `sre`, `spike` | `readonly`/`write` | Canonical `context/` updates & `fold`, runbooks, perf spikes |

### Mandatory Isolation & Layout Rules
- **Real Herdr Tabs over Built-In Subagents (MANDATORY):** Every `write` unit, parallel workstream, `egm` spec review, and `qa`/`sec`/`rev` gate **MUST** run in a real Herdr tab/pane (`herdr tab create` / `herdr pane split` + `herdr agent start`). Never substitute built-in subagents (`Agent` / `invoke_subagent`) for Herdr tabs; reserve them strictly for quick (`< 60s`) read-only lookups within one pane.
- **`write` vs `readonly`:** Each `write` unit gets an isolated worktree (`<repo>/../<repo-name>-wt/<slot-or-slug>`) and branch; never run concurrent writers on overlapping `ownedPaths`. `readonly` units never modify tracked files or commit, writing only `.orchestrator/report-<unit>-<role>.md`.
- **Tab topology & labelling:** Keep `$HERDR_TAB_ID` strictly to `hud.hudPaneId` + `$HERDR_PANE_ID`. Create team tabs (`--no-focus`, max 6 panes/tab; check `herdr pane layout` before splitting). Rename panes immediately (`<role>:<unit>`) and run long commands/servers in labelled utility panes (`cmd:<what>`, `deploy:<env>`).
- **Cross-tab `spec:egm`:** Run `egm` in its own pane (`spec:egm`), prompt `/egm:egm-review <spec>` at index 0, wait via `herdr agent wait`, and answer TUI modals (`herdr agent send-keys`) and chat prompts (`herdr agent prompt`) with `context/` and `file:line` citations (see [phase-playbooks.md](references/phase-playbooks.md)).

---

## 4. Worker Execution, Safety 2.0, Routing, Browser Gate & Reuse

### 4.1 Worktree Init, Safety 2.0 Hooks/Sandbox & Launch Verification

Provision every worker worktree through `orch-guard.py init-worktree` so `PreToolUse` hooks (`agy`/`claude`/`copilot`), external unit policies, flock-safe excludes, and functional OS sandbox probes (`bwrap`/`sandbox-exec`) are active before agent start:

```bash
# 1. Create workspace (git / jj / native herdr worktree) + Safety 2.0 hooks & sandbox
init_json=$(python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" init-worktree \
  --plan context/changes/<slug>/plan.json --unit "<unit>" \
  --worktree "<worktree>" --branch "<branch>" [--kind "<kind>"] [--vcs-mode auto|git|jj] [--use-herdr-worktree] [--no-sandbox])

# 2. Label pane, export unified OTLP telemetry env, launch agent, register in HUD
herdr pane rename "<pane-id>" "<role>:<unit>"
otlp_cmd=$(herdr-hud otlp-env --unit "<unit>" --slice "<slug>" --session-dir "$session_dir" --format shell 2>/dev/null || true)
[ -n "$otlp_cmd" ] && herdr pane run "<pane-id>" "$otlp_cmd"
herdr agent start "<agent>" --kind "<kind>" --pane "<pane-id>" -- <unit.launchFlags> <unit.autoApproveFlags> <sandbox.flags>
herdr-hud update --worker "<pane-id>=<role>:<unit> [<model>] <short mandate>" --track-tab "<tab-id>"

# 3. Hand off brief & 1-line prompt (optional mode prefix MUST be at index 0)
mkdir -p "<dir>/.orchestrator"
cp ".orchestrator/briefs/<unit>-<role>.md" "<dir>/.orchestrator/brief-<unit>-<role>.md"
herdr agent prompt "<agent>" "<optional-mode-prefix>Read .orchestrator/brief-<unit>-<role>.md and execute your role. Write the requested report and reply with one line: REPORT .orchestrator/report-<unit>-<role>.md" --wait --timeout 120000
```

- **Read-back verification:** Never record `"running"` (via `orch-guard.py record-event`) until `herdr agent list` / `herdr agent read "<agent>" --lines 40` confirms active execution.
- **Safety 2.0 & capacity admission:** Dialect rules (`agy`/`claude`/`copilot`), OS sandbox flags, `check-capacity`, `claim-slot`/`release-slot` (`park|close|hibernate`), `hibernate-slot`/`resume-plan`, `--retarget`, `--skip-capacity-check` (`REAPABLE_PANES_PRESENT` fail-closed unless `--force-override` + `CAPACITY_OVERRIDE` audit), and Spike `T6` `workerMcpProfile: "minimal"` advisory are in [safety-hooks-and-worktrees.md](references/safety-hooks-and-worktrees.md).
- **Remote workers (`herdr --machine`):** Units declaring `machine` / `remoteCwd` in `plan.json` are hydrated into `state.json`, rendered with `@<machine>` badges in `herdr-hud` (skipping local `stale` flips), and planned via `orch-guard.py probe-machines` + `remote-plan --dry-run` (strict allowlisted remote subcommands; see [safety-hooks-and-worktrees.md](references/safety-hooks-and-worktrees.md)).

### 4.2 Routing, Parallelism, Browser Gate & Warm Reuse
- **Dynamic model routing, `429` failover & `executionMode`:** Never hardcode model IDs. Use `orch-guard.py probe-harness` / `resolve-models` (`fast -> balanced -> paired -> frontier`; retry auto-escalation; `--blocked-model`; repeatable `--blocked-kind` with `fallbackKinds`, cumulative `blockedKinds[]`, and `unit.failover` events; `subagentPolicy`). Default `executionMode` to `single`; count heavy native modes (`/swarm`, `claude:agent-team`, etc.) as 2–3 WIP slots (cap 3). See [model-routing-and-subagents.md](references/model-routing-and-subagents.md).
- **Mandatory Live Browser Gate (§4.3):** Any UI, web route, SSR/static page, interactive doc, browser extension, or deployed web URL **must** pass real-browser verification (screenshots in `.orchestrator/screenshots/`, unique port per worktree, `.orchestrator/locks/browser`, zero unexpected `console.error`/4xx/5xx; report `BLOCKED`/`browser-unverified` if unavailable — never fake `PASS`). See [phase-playbooks.md](references/phase-playbooks.md).
- **Warm reuse & `caffeinate`:** Reuse sessions (`REUSE_WARM` -> `COMPACT_AND_REUSE` -> `START_FRESH`) only when all 4 hard gates pass (owned in `state.json`, identical kind/tier/flags, verified `idle`/`done`, strict role independence — writers never review/sign off on themselves). Retarget worktrees in place (re-running `init-worktree` to refresh policies). On macOS (`Tier M/L` or `> 20m`), keep one owned timed `caffeinate -dims -t` lease (`>= 3600` s; never `killall`/`pkill`). See [phase-playbooks.md](references/phase-playbooks.md).

---

## 5. Brief & Report Contract

Prompt stays 1 line; all scoped context lives in `.orchestrator/briefs/<unit>-<role>.md` (full template in [phase-playbooks.md](references/phase-playbooks.md)). Every brief **must** specify:
1. Unit ID, title, role, `write`/`readonly` mode (`branch` + `worktree` or inspected `dir`), `Model Policy: <unit.subagentPolicy>`, plan/charter ref.
2. Mandate, `PASS`/`FAIL`/`DONE` verdict format, `verifyCmds`, and Browser Gate scenarios (if applicable).
3. Strict `In`/`Out` scope (`ownedPaths`), `readRoute` docs, decisions taken, and warm-session delta.
4. Rules: `write` commits on `<branch>` only with user as sole author (no `Co-Authored-By`/agent names; never push/merge/touch `<base-branch>`); `readonly` never edits tracked files or commits; deploys require `DEPLOY <env>` -> `GO`; non-human questions take reversible default and log under Open Questions; stop only for §7 human gates.
5. Deliverable: write `.orchestrator/report-<unit>-<role>.md` (strictly relative inside the worker's own worktree, never the main checkout; `.orchestrator/reports/*.md` inside the worktree is also permitted) and reply `REPORT .orchestrator/report-<unit>-<role>.md`.

---

## 6. Watch Loop, Truthfulness Sweep, Refinery & Integration

- **Background wakeups (never poll in a loop; never inject into Lead `stdin`):** Immediately arm `herdr agent wait "<agent>" --until idle --until blocked --until done --timeout 1800000`. **Never end a turn with running workers and no armed wait.**
- **`idle` != `done`:** Verify subagents/swarms landed commits on `<branch>` and `<dir>/.orchestrator/report-<unit>-<role>.md` is complete; copy to `.orchestrator/reports/<unit>-<role>.md` and read it.
- **Mandatory Truthfulness Sweep (every wake or user turn):** Reconcile `state.json` against live `herdr tab/pane/agent list`, `herdr-hud status`, report files, locks, and `sleepGuard.pid`; self-heal `herdr-hud`; renew `caffeinate` if `< 45m` remain; re-arm waits; never report status from memory.
- **`blocked` workers:** Read the pane first (`herdr agent read`). Answer domain questions via §7; on startup trust/auth/login screens, never send blind keys — surface tab/pane/role in chat and `herdr-hud update --phase "⚠ BLOCKED: ..."`.
- **Serialized Refinery & Anti-Reward-Hacking Gate (before EVERY local squash-merge):**
  1. **Session-ID Hibernation (replaces live `await-gate` parking):** once `dev-*` finishes (or settles/merges), immediately hibernate it via `orch-guard.py hibernate-slot --unit "<uid>"` (or `release-slot --action hibernate`), close the live pane (`herdr pane close "<closePaneId>"`), and clear HUD (`herdr-hud update --clear-worker "<closePaneId>"`) to free RAM/WIP immediately. If `qa`/Browser/`sec`/`rev` requires rework, wake with `orch-guard.py resume-plan --unit "<uid>"` (replaying exact prompt-cache prefix via `resumeFlags`, or falling back cleanly to fresh).
  2. Rebase onto `<base-branch>` (`git -C "<worktree>" rebase "<base-branch>"` or `jj rebase`), execute `verifyCmds` from a clean utility/QA pane, and run:
     ```bash
     python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" verify-branch \
       --base "<base-branch>" --worktree "<worktree>" --plan "<plan.json>" --unit "<unit-id>" [--vcs-mode auto|git|jj]
     ```
     Block merge on any violation (`REBASE_REQUIRED`, `IMMUTABLE_MODIFIED`, `OUT_OF_SCOPE_EDIT`, `TEST_SKIP_INJECTED`, `LINT_SUPPRESSION_INJECTED`, `TEST_DELETED`, `PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, `SYMLINK_ESCAPE`).
  3. Inspect `git diff <base-branch>...<branch>` (or `jj diff`), confirm browser screenshots & secret hygiene, then **squash-merge locally** into `<base-branch>` as sole author. **Never push.**
- **Circuit Breaker (`<= 3` attempts) & Lead Shift Rotation:** On watchdog `STALL` or 3 gate failures, backtrack via `orch-guard.py vcs-rollback --worktree "<worktree>" --target "<green-ref>" [--vcs-mode auto|git|jj]` (workspace-isolated default; `--global-op` only for zero-sibling `jj op restore`), log `negativeConstraints`, and restart fresh; after 3 failed attempts mark `blocked` and continue independent DAG branches. After each slice, 5 merges, or `>= 50%` context, run `orch-guard.py handoff` and compact/rotate Lead.
- **Cleanup & deploy mutex:** Act on `record-event` `cleanupHint` (`hibernate_or_close`) at terminal status (`merged|done|failed|skipped`): `hibernate-slot` or `release-slot --action hibernate|park|close`, close unused panes/tabs (`--clear-worker`), remove unused worktrees, update `herdr-hud`, and serialize deploys with `.orchestrator/locks/deploy-<env>`. `--skip-capacity-check` rejects fail-closed (`REAPABLE_PANES_PRESENT`) while reapable panes remain open unless `--force-override` is explicitly audited.

---

## 7. Decisions, Spikes & Human-Only Escalations

Resolve non-human questions autonomously: (1) repo context (`spec`/charter -> ADRs -> playbooks -> `decisions.md` -> code/tests), (2) timeboxed spike (`u<nn>-spike-<slug>`, 45m default), (3) log every decision in `.orchestrator/decisions.md` (`needs-owner-review` if provisional) and propagate to briefs.

**Always reserved for the human** (batch into one chat prompt + `herdr-hud update --phase "⚠ APPROVAL: ..."`, or route via MCP Elicitation `sdd_request_approval` on `herdr-sdd-mcp`, while independent work continues):
- `git push`, opening/merging PRs/MRs, or any remote mutation;
- deploying outside the charter, production/customer deploys, or destructive teardown;
- deleting data/users/storage/resources not created by this run;
- cloud spend outside charter limits, creating credentials/keys, or touching secrets;
- weakening IAM/authz/network/security controls;
- changing PRD/plan scope or legal/licence terms.

---

## 8. Delivery Wrap-Up

When all implementation units are `merged`, `done`, `skipped`, or `failed`:
1. **Mandatory `repo-context` Verify & Fold (if `context/changes/<slug>/` is active):** run final `docs` (`write`, `ownedPaths: ["context/**", "AGENTS.md"]`, `"allowImmutableEdits": true`) executing `verify` -> `fold` -> `validate-context.mjs --repo . --mode active --strict`, pass `verify-branch --allow-immutable`, and squash-merge locally.
2. Deliver concise summary: unit outcomes (role, branch, squash commit, QA/Browser/Security/Review/Fold verdicts), failures/skips, `needs-owner-review` decisions & risks, and explicit confirmation that **nothing has been pushed**.
3. Release owned macOS `caffeinate` PID (`ps`-verified `kill "$pid"`, `sleepGuard.status = "released"`).
4. Close `watchdogPaneId` and `otlpPaneId` (if started), and verify every owned worker pane, team tab, and worktree/workspace is closed/removed (never touch `$HERDR_TAB_ID`, `$HERDR_PANE_ID`, or unowned resources unless requested).
5. Record `status = "completed"` / `hud.status = "stopped"` in `state.json` and run `herdr-hud stop`. Keep `.orchestrator/` on disk for auditability.
