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
- **Safety 2.0 Pre-Execution Hooks, OS Sandboxing & Pluggable VCS (`git`/`jj`) (`scripts/safety_hooks.py`, `scripts/pre_tool_guard.py`, `scripts/shell_guard.py`, `scripts/vcs_adapter.py`):** `orch-guard.py init-worktree [--vcs-mode auto|git|jj]` creates isolated Git worktrees (native `herdr worktree create --no-focus --trust-repository` when `--use-herdr-worktree` is set, with automatic `git worktree add` fallback) or Jujutsu (`jj`) workspaces (`jj workspace add`), stores tamper-resistant unit policies outside `worktreeRoot` (`<primary-repo>/.orchestrator/policies/`, `0o700`), installs dialect-accurate fail-closed `PreToolUse` hooks (`agy` `.agents/hooks.json`, `claude` `.claude/settings.local.json`, `copilot` `.github/hooks/herdr-sdd-guard.json`) with tracked-file conflict detection, `.jj/**` & `jj` destructive shell blocks, flock-safe `<git-common-dir>/info/exclude` + `<primary>/.jj/repo/config.toml` `[snapshot] auto-track` excludes, probes live OS sandboxing (`bwrap` userns probe on Linux/WSL; `/usr/bin/sandbox-exec` on macOS), logs explicit `--no-sandbox` opt-outs to `decisions.md` + `events.jsonl`, and supports workspace-isolated rollback via `orch-guard.py vcs-rollback` (plus guarded `--global-op` for `jj op restore`).
- **Flock-Protected `events.jsonl` & Lossless State Materialization (`scripts/event_log.py`):** Serializes all `.orchestrator/state.json` updates under advisory `fcntl.flock` (`.state.lock`), appends NDJSON records to `events.jsonl`, and supports `orch-guard.py record-event` and crash-resilient `orch-guard.py rebuild-state`.
- **Dynamic Model, Flag, Subagent & Cross-Provider `429` Failover Routing (`config/model-routing.json`, `scripts/harness_probe.py`, `scripts/model_router.py`, `scripts/failover_router.py`):** Probes live `<kind> --help` flags and live models for **any** Herdr-supported `--kind` (caching in `.orchestrator/harness-capabilities.json`), classifies unseen models into 4 tiers (`fast`, `balanced`, `paired`, `frontier`), auto-escalates on retry, reroutes around quota-blocked models (`--blocked-model`) or exhausted provider kinds (`--blocked-kind` walking `fallbackKinds` with cumulative persisted `blockedKinds[]`, foreign pin clearing, `failoverFromKind`/`failoverExhausted`, and `unit.failover` events), and injects `subagentPolicy` into contractor briefs.
- **Hardened Refinery & Anti-Reward-Hacking Guard (`scripts/branch_guard.py` via `orch-guard.py verify-branch [--vcs-mode auto|git|jj]`):** Mechanically blocks squash-merge across both Git and `jj` workspaces on `REBASE_REQUIRED`, `IMMUTABLE_MODIFIED`, `OUT_OF_SCOPE_EDIT`, `TEST_SKIP_INJECTED`, `LINT_SUPPRESSION_INJECTED`, `TEST_DELETED`, `PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, and `SYMLINK_ESCAPE`.
- **Remote SSH Workers (`herdr --machine` via `scripts/remote_machine.py`):** Hydrates optional `unit.machine` and `unit.remoteCwd` from `plan.json` into `state.json`, discovers saved/reachable SSH hosts via `orch-guard.py probe-machines [--json]`, and generates allowlisted dry-run `herdr --machine <label> ...` argv plans via `orch-guard.py remote-plan --plan ... --unit ... [--machine <label>] [--dry-run] [--json]` (strict `REMOTE_ALLOWED_SUBCOMMANDS`, leading-dash rejection, portable `remoteCwd` validation, and sanitized `@<machine>` HUD badges with non-stale remote handling).
- **Thin Local MCP Server & Apps Integration (`herdr-sdd-mcp`):** Exposes `sdd_verify_branch`, `sdd_hud_dashboard` (`ui://herdr-sdd/hud-dashboard`), `sdd_doctor`, and §7 MCP Elicitation (`sdd_request_approval` -> `input_required` durable task resumable via `tasks/update`) over stdio and `127.0.0.1` Streamable HTTP.
- **Multi-Hour / Multi-Day Marathon Resilience:** Live `herdr-hud` top strip (Custom HUD First `render.py`/`full_render.py`, Protocol 22 socket transport, optional `herdr-hud otlp` FinOps collector & `budgetUsd` breaker) + `herdr-hud watch` Zero-LLM supervisor (`budget_exceeded`, worker `429` `quota_failover` busy-Lead retry), 3-attempt Circuit Breaker with `vcs-rollback`, episodic Lead shift rotation (`orch-guard.py handoff`), adaptive warm-session reuse, and timed macOS `caffeinate` leases.

## Package Layout

```text
herdr-orchestrate/
├── SKILL.md                             # Compact agent orchestration runbook (< 24 KB)
├── README.md                            # Human reference & CLI usage
├── references/
│   ├── model-routing-and-subagents.md   # 4-tier routing, cross-provider 429 failover, autonomous flags, executionMode
│   ├── safety-hooks-and-worktrees.md    # init-worktree, VcsAdapter (git/jj), vcs-rollback, PreToolUse/shell guards, events.jsonl, verify-branch
│   └── phase-playbooks.md               # repo-context, custom HUD, OTLP FinOps, quota_failover, spec:egm, Browser Gate, warm reuse, brief template
├── config/
│   └── model-routing.json               # Declarative CLI probe, classification, defaultFallbackKinds & subagent policy schema (v2)
├── scripts/
│   ├── branch_guard.py                  # Hardened Refinery & anti-reward-hacking git/jj diff & workspace verifier
│   ├── event_log.py                     # Flock-synchronized append-only events.jsonl & lossless state materializer
│   ├── failover_router.py               # Cross-provider 429 failover router, cumulative blockedKinds & unit.failover events
│   ├── harness_probe.py                 # Live --help & models introspection + TTL cache + version ranking
│   ├── model_router.py                  # Fail-closed model resolver, effort clamping & escalation logic
│   ├── orch-guard.py                    # Unified CLI: hydrate, probe-harness, resolve-models, init-worktree, vcs-rollback, probe-machines, remote-plan, record-event, rebuild-state, verify-branch, handoff
│   ├── pre_tool_guard.py                # Fail-closed PreToolUse hook guard (--dialect agy|claude|copilot) with .jj protection
│   ├── remote_machine.py                # Remote SSH machine discovery, strict label/remoteCwd & allowlist validation, dry-run planner
│   ├── safety_hooks.py                  # Policy writer, dialect hook installer, OS sandbox probe, git/jj excludes & workspace initializer
│   ├── shell_guard.py                   # Hardened POSIX shell parser blocking git/jj/gh/rm/pipe-to-interpreter & secret/control-plane bypasses
│   └── vcs_adapter.py                   # Pluggable GitVcsAdapter & JjVcsAdapter (workspace, diff, conflicts, rebase, rollback)
└── tests/
    ├── test_event_log.py                # Flock concurrency, crash-tail & lossless replay tests
    ├── test_failover_router.py          # Cross-provider 429 failover, cumulative blockedKinds & unit.failover event tests
    ├── test_orch_guard.py               # Routing, hydration, handoff & hardened branch_guard tests
    ├── test_pre_tool_guard.py           # Adversarial PreToolUse & shell_guard tests across agy, claude, copilot & jj commands
    ├── test_remote_machine.py           # Remote machine probe, allowlist/injection rejection & dry-run placement planner tests
    ├── test_safety_hooks.py             # Worktree init, tracked-hook conflict, jj excludes, bwrap/seatbelt probe & --no-sandbox tests
    └── test_vcs_adapter.py              # GitVcsAdapter & JjVcsAdapter workspace, rename, conflict, isolated rollback & --global-op tests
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
  --state .orchestrator/state.json [--kind agy|claude|opencode] [--blocked-kind <kind>] [--refresh-harnesses]

# 3. Provision isolated git/jj workspace + Safety 2.0 PreToolUse hooks + OS sandbox probe
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py init-worktree \
  --plan context/changes/<slug>/plan.json --unit u01 \
  --worktree ../<repo>-wt/u01 --branch slice/u01 [--vcs-mode auto|git|jj] [--use-herdr-worktree] [--no-sandbox]

# 4. Append flock-safe event & patch state.json (or rebuild state.json from events.jsonl)
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py record-event \
  --state .orchestrator/state.json --type unit.status --actor lead --unit u01 \
  --unit-patch '{"status":"running","paneId":"w1:p3"}'
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py rebuild-state \
  --state .orchestrator/state.json

# 5. Re-resolve, escalate, or failover around quota-blocked models or provider kinds
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py resolve-models \
  --state .orchestrator/state.json \
  --unit u01 [--kind agy|claude|opencode] [--escalate] \
  [--blocked-model "<model-id>"] [--blocked-kind "<kind>"] [--refresh-harnesses]

# 6. Run Refinery + Anti-Reward-Hacking gate before local squash-merge (git or jj)
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py verify-branch \
  --base main --worktree ../<repo>-wt/u01 \
  --plan context/changes/<slug>/plan.json --unit u01 [--vcs-mode auto|git|jj] [--allow-immutable]

# 7. Roll back a workspace to a green commit ref (isolated default) or jj global op ID
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py vcs-rollback \
  --worktree ../<repo>-wt/u01 --target "<commit-ref-or-op-id>" \
  [--vcs-mode auto|git|jj] [--global-op] [--state .orchestrator/state.json]

# 8. Probe saved Herdr SSH machines & generate dry-run remote placement commands
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py probe-machines --json
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py remote-plan \
  --plan context/changes/<slug>/plan.json --unit u01 [--machine build-linux-1] --dry-run --json

# 9. Increment leadShift and emit compact shift handoff markdown
python3 ~/.agents/skills/herdr-orchestrate/scripts/orch-guard.py handoff \
  --state .orchestrator/state.json --out .orchestrator/handoff.md --note "Wave 1 complete"
```

## Tests

```bash
python3 -m unittest discover -s skills/herdr-orchestrate/tests -v
```
