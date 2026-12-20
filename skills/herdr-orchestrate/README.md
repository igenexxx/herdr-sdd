# herdr-orchestrate

Team Lead & Delivery Manager SDLC orchestration skill for [Herdr `0.9.5+`](https://herdr.dev), natively integrated with [`repo-context`](../repo-context/README.md) (`plan.json` + `CTX-016` + `fold`) and [`herdr-hud`](../herdr-hud/README.md) (Top Horizontal Generative HUD + Native Sidebar + Zero-LLM `herdr-hud watch` supervisor over Protocol 22 Unix sockets).

> Full end-to-end usage handbook (in Russian): [`docs/herdr-sdd-guide.md`](../../docs/herdr-sdd-guide.md)

## Required Dependencies
- **[Herdr `0.9.5+`](https://herdr.dev)** (`HERDR_ENV=1`)
- **[`herdr-hud`](../herdr-hud/README.md)** (CLI on `PATH` for the Top HUD + Native Sidebar + `herdr-hud watch`)
- **[`egm` (Elephant-Goldfish Model)](https://github.com/google/elephant-goldfish-model)** (required for `Tier M/L` spec/plan critique; driven autonomously across Herdr tabs via `herdr agent send-keys` / `herdr agent prompt`)

## Key Capabilities

- **Right-Sized SDLC Tiers (`S` / `M` / `L` — 15 min to Multi-Day):** Zero-ceremony fast path on `~5–25m` `Tier S` fixes (no charter pause, `egm`, or `plan.json` overhead), while scaling smoothly to multi-day `Tier L` Slice-by-Slice marathons with charters, waves, QA + live Browser verification, Security, Code Review, and `repo-context fold`.
- **Autonomous `repo-context` Invocation & Hydration:** Compiles `context/changes/<slug>/plan.json` into `.orchestrator/state.json` via `scripts/orch-guard.py hydrate`, and autonomously calls `repo-context` (`init`, `bootstrap`, `explore`, `change`, mid-flight `docs:context` enrichment, and `fold`) in a dedicated Herdr tab whenever context is missing or needs to be supplemented.
- **Safety 2.0 Pre-Execution Hooks, OS Sandboxing & Native Worktrees (`scripts/safety_hooks.py`, `scripts/pre_tool_guard.py`):** `orch-guard.py init-worktree` creates isolated worktrees (using native `herdr worktree create --no-focus --trust-repository` when `--use-herdr-worktree` is set, with automatic `git worktree add` fallback), stores tamper-resistant unit policies outside `worktreeRoot` (`<git-common-dir-parent>/.orchestrator/policies/`, `0o700`), installs dialect-accurate fail-closed `PreToolUse` hooks (`agy` `.agents/hooks.json`, `claude` `.claude/settings.local.json`, `copilot` `.github/hooks/herdr-sdd-guard.json`) with tracked-file conflict detection and flock-safe `<git-common-dir>/info/exclude`, probes live OS sandboxing (`bwrap` userns probe on Linux/WSL; `/usr/bin/sandbox-exec` on macOS), and logs explicit `--no-sandbox` opt-outs to `decisions.md` + `events.jsonl`.
- **Flock-Protected `events.jsonl` & Lossless State Materialization (`scripts/event_log.py`):** Serializes all `.orchestrator/state.json` updates under advisory `fcntl.flock` (`.state.lock`), appends NDJSON records to `events.jsonl`, and supports `orch-guard.py record-event` and crash-resilient `orch-guard.py rebuild-state`.
- **Dynamic Model, Flag & Subagent Introspection (`config/model-routing.json`, `scripts/harness_probe.py`, `scripts/model_router.py`):** Probes live `<kind> --help` flags and live models for **any** Herdr-supported `--kind` (caching in `.orchestrator/harness-capabilities.json`), classifies unseen models into 4 tiers (`fast`, `balanced`, `paired`, `frontier`), auto-escalates on retry, reroutes around quota-blocked models (`--blocked-model`), and injects `subagentPolicy` into contractor briefs.
- **Hardened Refinery & Anti-Reward-Hacking Guard (`scripts/branch_guard.py` via `orch-guard.py verify-branch`):** Mechanically blocks squash-merge on `REBASE_REQUIRED`, `IMMUTABLE_MODIFIED`, `OUT_OF_SCOPE_EDIT`, `TEST_SKIP_INJECTED`, `LINT_SUPPRESSION_INJECTED`, `TEST_DELETED`, `PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, and `SYMLINK_ESCAPE`.
- **Multi-Hour / Multi-Day Marathon Resilience:** Live `herdr-hud` top strip (Custom HUD First `render.py`/`full_render.py` + Protocol 22 socket transport) + `herdr-hud watch` Zero-LLM supervisor, 3-attempt Circuit Breaker, episodic Lead shift rotation (`orch-guard.py handoff`), adaptive warm-session reuse, and timed macOS `caffeinate` leases.

## Package Layout

```text
herdr-orchestrate/
├── SKILL.md                             # Compact agent orchestration runbook (< 24 KB)
├── README.md                            # Human reference & CLI usage
├── references/
│   ├── model-routing-and-subagents.md   # 4-tier routing, autonomous flags, executionMode table
│   ├── safety-hooks-and-worktrees.md    # init-worktree, PreToolUse hooks, OS sandbox, events.jsonl, verify-branch
│   └── phase-playbooks.md               # repo-context, custom HUD, spec:egm, Browser Gate, warm reuse, brief template
├── config/
│   └── model-routing.json               # Declarative CLI probe, classification & subagent policy schema (v2)
├── scripts/
│   ├── branch_guard.py                  # Hardened Refinery & anti-reward-hacking git diff/worktree verifier
│   ├── event_log.py                     # Flock-synchronized append-only events.jsonl & lossless state materializer
│   ├── harness_probe.py                 # Live --help & models introspection + TTL cache + version ranking
│   ├── model_router.py                  # Fail-closed model resolver, effort clamping & escalation logic
│   ├── orch-guard.py                    # Unified CLI: hydrate, probe-harness, resolve-models, init-worktree, record-event, rebuild-state, verify-branch, handoff
│   ├── pre_tool_guard.py                # Fail-closed PreToolUse hook guard (--dialect agy|claude|copilot)
│   └── safety_hooks.py                  # Policy writer, dialect hook installer, OS sandbox probe & worktree initializer
└── tests/
    ├── test_event_log.py                # Flock concurrency, crash-tail & lossless replay tests
    ├── test_orch_guard.py               # Routing, hydration, handoff & hardened branch_guard tests
    ├── test_pre_tool_guard.py           # Adversarial PreToolUse tests across agy, claude, and copilot dialects
    └── test_safety_hooks.py             # Worktree init, tracked-hook conflict, bwrap/seatbelt probe & --no-sandbox tests
```

## Runtime State Layout (`.orchestrator/`, Git-Ignored, `0o700`)

All delivery state lives outside git history (automatically added to `<git-common-dir>/info/exclude` under flock):

```text
.orchestrator/
├── charter.md                  # Tier, goal, units, gates, limits, no-push rule
├── events.jsonl                # Flock-serialized append-only NDJSON event log
├── .state.lock                 # Advisory flock file (never unlinked)
├── state.json                  # Materialized live registry (hud, watchdogPaneId, sleepGuard, tabs, panes, sessions, units)
├── policies/                   # Tamper-resistant unit-policy-<unitId>.json (0o700/0o600, outside worker worktrees)
├── harness-capabilities.json   # TTL-cached live --help flags & discovered models per harness
├── handoff.md                  # Compact <= 60-line Lead shift handoff
├── decisions.md                # Context/spike decisions, --no-sandbox opt-outs & needs-owner-review log
├── briefs/<unit>-<role>.md     # Scoped worker hand-off briefs
├── reports/<unit>-<role>.md    # Collected worker & gate reports
└── locks/                      # deploy-<env> and foreground browser mutexes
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

# 3. Provision isolated worktree + Safety 2.0 PreToolUse hooks + OS sandbox probe
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py init-worktree \
  --plan context/changes/<slug>/plan.json --unit u01 \
  --worktree ../<repo>-wt/u01 --branch slice/u01 [--use-herdr-worktree] [--no-sandbox]

# 4. Append flock-safe event & patch state.json (or rebuild state.json from events.jsonl)
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py record-event \
  --state .orchestrator/state.json --type unit.status --actor lead --unit u01 \
  --unit-patch '{"status":"running","paneId":"w1:p3"}'
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py rebuild-state \
  --state .orchestrator/state.json

# 5. Re-resolve, escalate, or reroute models around quota-blocked IDs
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py resolve-models \
  --state .orchestrator/state.json \
  --unit u01 [--kind agy|claude|opencode] [--escalate] [--blocked-model "<model-id>"] [--refresh-harnesses]

# 6. Run Refinery + Anti-Reward-Hacking gate before local squash-merge
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py verify-branch \
  --base main --worktree ../<repo>-wt/u01 \
  --plan context/changes/<slug>/plan.json --unit u01 [--allow-immutable]

# 7. Increment leadShift and emit compact shift handoff markdown
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py handoff \
  --state .orchestrator/state.json --out .orchestrator/handoff.md --note "Wave 1 complete"
```

## Tests

```bash
python3 -m unittest discover -s skills/herdr-orchestrate/tests -v
```
