# herdr-orchestrate

Team Lead & Delivery Manager SDLC orchestration skill for [Herdr `0.9.5+`](https://herdr.dev), natively integrated with [`repo-context`](../repo-context/README.md) (`plan.json` + `CTX-016` + `fold`) and [`herdr-hud`](../herdr-hud/README.md) (Top Horizontal Generative HUD + Native Sidebar + Zero-LLM `herdr-hud watch` supervisor).

> Full end-to-end usage handbook (in Russian): [`docs/herdr-sdd-guide.md`](../../docs/herdr-sdd-guide.md)

## Required Dependencies
- **[Herdr `0.9.5+`](https://herdr.dev)** (`HERDR_ENV=1`)
- **[`herdr-hud`](../herdr-hud/README.md)** (CLI on `PATH` for the Top HUD + Native Sidebar + `herdr-hud watch`)
- **[`egm` (Elephant-Goldfish Model)](https://github.com/google/elephant-goldfish-model)** (required for `Tier M/L` spec/plan critique; driven autonomously across Herdr tabs via `herdr agent send-keys` / `herdr agent prompt`)

## Key Capabilities

- **Right-Sized SDLC Tiers (`S` / `M` / `L` — 15 min to Multi-Day):** Zero-ceremony fast path on `~5–25m` `Tier S` fixes (no charter pause, `egm`, or `plan.json` overhead), while scaling smoothly to multi-day `Tier L` Slice-by-Slice marathons with charters, waves, QA + live Browser verification, Security, Code Review, and `repo-context fold`.
- **Autonomous `repo-context` Invocation & Hydration:** Compiles `context/changes/<slug>/plan.json` into `.orchestrator/state.json` via `scripts/orch-guard.py hydrate`, and autonomously calls `repo-context` (`init`, `bootstrap`, `explore`, `change`, mid-flight `docs:context` enrichment, and `fold`) in a dedicated Herdr tab whenever context is missing or needs to be supplemented.
- **Dynamic Model, Flag & Subagent Introspection (`config/model-routing.json` + `scripts/harness_probe.py` + `scripts/model_router.py`):** Probes live `<kind> --help` flags (`--model`/`-m`, `--effort`/`--thinking` + supported enum levels, `--fallback-model`, `autoApproveFlags`) and live models (`<kind> models` subcommand or inline `--model` aliases/enums) for **any** Herdr-supported `--kind` (caching in `.orchestrator/harness-capabilities.json`). Classifies newly released unseen models into 4 tiers (`fast`, `balanced`, `paired`, `frontier`) with semantic version ranking, auto-escalates on retry, reroutes around quota-blocked models (`--blocked-model`), and injects `subagentPolicy` into contractor briefs (and `[role·model]` / `[role·tier]` badges into `herdr-hud`).
- **Refinery & Anti-Reward-Hacking Guard (`scripts/orch-guard.py verify-branch`):** Mechanically blocks squash-merge if a branch is not rebased onto `<base-branch>` (`REBASE_REQUIRED`), touched immutable spec/gate/guardrail files (`IMMUTABLE_MODIFIED`), edited files outside `ownedPaths` (`OUT_OF_SCOPE_EDIT`), or injected skipped tests (`TEST_SKIP_INJECTED`).
- **Multi-Hour / Multi-Day Marathon Resilience:**
  - Live `herdr-hud` top strip (by default, the Lead writes a freeform task-tailored `<session_dir>/render.py` or full-pane `full_render.py` before spawning Wave 1 workers — any layout/widgets, with optional `herdr_hud` helpers preloaded on `PYTHONPATH`, falling back to built-in `--sdd` alone only for trivial fixes or when custom metrics add no signal) + `herdr-hud watch` Zero-LLM supervisor (quota `429` cooldown auto-resume, stall/thrash detection, safe idle-Lead wakeup).
  - Circuit breaker (max 3 attempts → backtrack to last green commit + `negativeConstraints` → isolate blocked leaf without halting independent DAG branches).
  - Episodic Lead shift rotation (`scripts/orch-guard.py handoff` → `.orchestrator/handoff.md`) to avoid the Compaction Cliff on 8–48h runs.
  - Adaptive warm-session reuse (`REUSE_WARM`, `COMPACT_AND_REUSE`, `START_FRESH`) with in-place worktree branch retargeting and timed macOS `caffeinate` leases.

## Package Layout

```text
herdr-orchestrate/
├── SKILL.md                  # Agent orchestration runbook (<= 350 lines)
├── README.md                 # Human reference & CLI usage
├── config/
│   └── model-routing.json    # Declarative CLI probe, classification & subagent policy schema (v2)
├── scripts/
│   ├── harness_probe.py      # Live --help & models introspection + TTL cache + version ranking
│   ├── model_router.py       # Fail-closed model resolver, effort clamping & escalation logic
│   └── orch-guard.py         # Deterministic CLI: hydrate, probe-harness, resolve-models, verify-branch, handoff
└── tests/
    └── test_orch_guard.py    # Unit test suite (python3 unittest)
```

## Runtime State Layout (`.orchestrator/`, Git-Ignored)

All delivery state lives outside git history (automatically added to `<git-common-dir>/info/exclude` if not already in `.gitignore`, so the base branch stays clean):

```text
.orchestrator/
├── charter.md                # Tier, goal, units, gates, limits, no-push rule
├── state.json                # Live registry: hud, watchdogPaneId, sleepGuard, tabs, panes, sessions, units
├── harness-capabilities.json # TTL-cached live --help flags & discovered models per harness
├── handoff.md                # Compact <= 60-line Lead shift handoff
├── decisions.md              # Context/spike decisions and needs-owner-review log
├── briefs/<unit>-<role>.md   # Scoped worker hand-off briefs
├── reports/<unit>-<role>.md  # Collected worker & gate reports
└── locks/                    # deploy-<env> and foreground browser mutexes
```

## `orch-guard.py` CLI Reference

```bash
# 1. Inspect live flags & discovered models across all installed Herdr harnesses
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py probe-harness \
  --all-installed --cache .orchestrator/harness-capabilities.json --refresh

# 2. Hydrate (or idempotently resume) .orchestrator/state.json from plan.json
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py hydrate \
  --plan context/changes/<slug>/plan.json \
  --state .orchestrator/state.json [--kind agy|claude|opencode] [--refresh-harnesses]

# 3. Re-resolve, escalate, or reroute models around quota-blocked IDs
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py resolve-models \
  --state .orchestrator/state.json \
  --unit u01 [--kind agy|claude|opencode] [--escalate] [--blocked-model "<model-id>"] [--refresh-harnesses]

# 4. Run Refinery + Anti-Reward-Hacking gate before local squash-merge
#    (add --allow-immutable only for authorized docs:context / docs:fold units scoped to context/**)
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py verify-branch \
  --base main \
  --worktree ../<repo>-wt/u01 \
  --plan context/changes/<slug>/plan.json \
  --unit u01 [--allow-immutable]

# 5. Increment leadShift and emit compact shift handoff markdown
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py handoff \
  --state .orchestrator/state.json \
  --out .orchestrator/handoff.md \
  --note "Wave 1 complete"
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```
