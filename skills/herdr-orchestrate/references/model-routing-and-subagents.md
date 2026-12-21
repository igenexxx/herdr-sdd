# Model Routing, Autonomous Flags & Intra-Unit Parallelism

Reference companion to [../SKILL.md](../SKILL.md).

## 1. Autonomous Launch Flags (Fallback Reference)

Always prefer live-probed `<unit.launchFlags>` and `<unit.autoApproveFlags>` emitted by `orch-guard.py hydrate` / `resolve-models` (and OS sandbox flags emitted by `orch-guard.py init-worktree`; see [safety-hooks-and-worktrees.md](safety-hooks-and-worktrees.md)). Use the fallback table below only when a CLI cannot be probed:

| `--kind` | Autonomous Flags after `--` | Notes / Guardrails |
|---|---|---|
| `claude` | `--dangerously-skip-permissions` | Add `--chrome` for live Browser gate; `--settings '{"env":{"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS":"1"},"teammateMode":"in-process"}'` for `claude:agent-team`; `--effort ultracode` (if installed). OS sandbox enabled via `.claude/settings.local.json` (`"sandbox": {"enabled": true}`). |
| `agy` | `--dangerously-skip-permissions --settings "$(printf '{"trustedWorkspaces":["%s"]}' "$(cd "<dir>" && pwd -P)")"` | Always resolve `<dir>` via `cd "<dir>" && pwd -P` so macOS/symlinked worktrees pass `agy`'s exact realpath folder-trust check without blocking `agent_not_ready` or mutating global settings. Append `--sandbox` when OS sandbox is enabled. |
| `codex` | `--dangerously-bypass-approvals-and-sandbox` (or `--yolo`); prefer `--sandbox workspace-write` when OS sandbox is active | Live-probed from `codex --help`; do not bypass sandbox unless `--no-sandbox` was explicitly logged. |
| `copilot` | `--allow-all --no-ask-user` (fallback `--allow-all`) | Uses `.github/hooks/herdr-sdd-guard.json` (`PreToolUse` exit-2 blocking). |
| `gemini` | `--approval-mode=yolo` | `post-hoc-only` safety tier; verify strictly via Refinery `verify-branch`. |
| `opencode` | `--auto` | Models discovered via `opencode models` (fallback `opencode run --help`). |
| `cursor` | `--force --trust` | Probe checks `cursor-agent` first and rejects IDE `cursor` binaries advertising `--merge`/`--list-extensions`. |
| `kiro` | `--trust-all-tools` | `post-hoc-only` safety tier. |
| `amp` | `--dangerously-allow-all` | `post-hoc-only` safety tier. |

## 2. Dynamic Model & Subagent Routing (`config/model-routing.json`)

Model selection is externalized in `config/model-routing.json` (fail-closed on missing/invalid schema; override via `HERDR_ORCH_MODEL_CONFIG` or `--model-config`). Never hardcode volatile model IDs in scripts, briefs, or specs.

Four cognitive tiers (`modelTier`) map SDLC roles to capability/cost and escalate along `fast -> balanced -> paired -> frontier`:

| Tier | Default Roles | Intended Work |
|---|---|---|
| `frontier` | `arch`, `sec`, `rev`, `spike`, `sre` | System design, adversarial security & diff review, deep root-cause spikes |
| `paired` | `dev-back`, `dev-front`, `dev-infra`, `dev-agent`, `perf` | Scoped implementation + unit/integration tests |
| `balanced` | `dev`, `design`, `qa`, `docs` | Default fallback tier, QA verification, documentation & fold |
| `fast` | `scout`, `browser` | Lightweight exploration and scripted browser verification |

### Live Introspection & Resolution CLI

`orch-guard.py hydrate` probes live CLI capabilities (`<kind> --help` for `modelFlag`, `effortFlag` + supported enum levels, `fallbackFlag`, `autoApproveFlags`, plus `<kind> models` or inline `--model` aliases/enums), caches them in `.orchestrator/harness-capabilities.json` (TTL-refreshed), and classifies newly released models by regex + semantic version tuple while filtering `embedding`/`lyria`/`tts`/`whisper` and deprioritizing `-free`/`lmstudio/` tiers. It supports **any** Herdr `--kind`.

```bash
# Inspect all installed harnesses and refresh TTL cache (e.g. after CLI upgrades)
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" probe-harness \
  --all-installed --cache .orchestrator/harness-capabilities.json --refresh

# Re-resolve, escalate, or reroute around a quota-blocked model or exhausted provider kind
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" resolve-models \
  --state .orchestrator/state.json --unit "<unit-id>" \
  [--kind agy|claude|opencode] [--escalate] \
  [--blocked-model "<id>"] [--blocked-kind "<kind>"] [--refresh-harnesses]
```

- **Retry escalation & quota rerouting:** `attempts >= 1` auto-escalates unpinned units by 1 tier; `--blocked-model` reroutes to the next healthy candidate within the same harness; unsupported `--effort` values clamp down to the nearest advertised level.
- **Cross-provider `429` failover (`scripts/failover_router.py`):**
  - Declare ordered fallback harness kinds via per-unit `fallbackKinds` in `plan.json`, root `fallbackKinds` in `plan.json`, or `defaultFallbackKinds` in `config/model-routing.json` (precedence: `unit > plan > config`, automatically excluding the primary kind and any `blockedKinds`).
  - Pass repeatable `--blocked-kind <kind>` to `orch-guard.py resolve-models` (or `hydrate`); blocked kinds are merged cumulatively into persisted `state.json` `blockedKinds[]` so repeated failovers never ping-pong back to an already rate-limited provider.
  - `failover_router.py` probes the union of primary kinds and all declared fallback kinds. Whenever a unit's primary kind is in `blockedKinds`, `caps.usable` is `False`, or no unblocked model remains on the primary kind, it walks `fallbackKinds` in order, selects the first healthy usable harness with an unblocked model, clears foreign `kindPinned`, `modelPinned`, and `model` pins, sets `failoverFromKind = <primary_kind>`, `kind = <fallback_kind>`, and `failoverExhausted = false`, and recomputes `launchFlags` / `autoApproveFlags` for the new harness.
  - When no viable fallback exists, the unit retains `failoverExhausted = true` (signaling watchdog / Lead to fall back to `quota_cooldown`).
  - Every unit that actually switches harness kind emits a `unit.failover` event (`fromKind`, `toKind`, `reason`, `model`, `blockedKinds`) into `.orchestrator/events.jsonl` under the active state lock (avoiding `flock` self-deadlock), and `resolve-models` returns top-level `blockedKinds` plus per-unit `failoverFromKind` and `failoverExhausted`.
- **Exotic-CLI fallback:** If `probe-harness` reports `warnings` (broken shim or non-standard CLI flags), read `<kind> --help` once and pass explicit per-unit flags or update `.orchestrator/harness-capabilities.json` (never edit router source code ad hoc).
- **Plan overrides & capacity defaults:** `plan.json` may declare root `defaultKind`, `fallbackKinds`, `budgetUsd`, `vcsMode`, `maxLiveWorkers`, `maxGlobalAgents`, `minAvailableMemMb`, `reapMergedAfterSec`, `workerMcpProfile`, and optional per-unit overrides (`kind`, `modelTier`, `model`, `effort`, `subagentPolicy`, `budgetUsd`, `fallbackKinds`, `machine`, `remoteCwd`, `slotWeight`, `workerMcpProfile`), validated by `CTX-016` and falling back to `config/model-routing.json["capacityDefaults"]`.
- **Lean MCP profile advisory (Spike `T6`):** `agy` has no non-persistent per-session MCP suppression key (`agy mcp` persists globally), so `workerMcpProfile: "minimal"` does not inject unverified CLI flags; `orch-guard.py check-capacity` emits an advisory warning in `warnings[]` and relies on hard `maxLiveWorkers`/`maxGlobalAgents`/`minAvailableMemMb` gates, slot reuse, and watchdog reaping.

### Intra-Pane Subagent Policies (`subagentPolicy`)

Team Lead routes its own quick (`< 60s`) read-only subagents and injects `Model Policy: <unit.subagentPolicy>` into every contractor's brief:
- **`agy`:** governs `invoke_subagent` (`flash_lite | flash | pro`), `/swarm` (`swarmWorker` vs `swarmVerifier` — resolved dynamically via `@tier:<tier>` tokens from `classifiedTiers`), and `/run-workflow`.
- **`claude`:** governs `Agent` (`haiku | sonnet | opus`) and `ultracode:` workflows.

## 3. Intra-Unit Native Harness Parallelism (`executionMode`)

Default to `single` (plus lightweight read-only built-in subagents inside the worker's own pane). Escalate to a native multi-agent mode **only** when a single unit spans many disjoint files or checks where spawning 10+ Herdr panes would clutter layout.

Count each heavy `executionMode` as **2–3 effective WIP/quota slots** against concurrency limits (default cap: `3`):

| `executionMode` | Prompt Prefix / Launch | When to Use & Mandatory Guardrails |
|---|---|---|
| `agy:swarm` | `/swarm ` at index 0 | Broad disjoint slices needing shared board + verifier; coordinator must land all `share`/`branch` edits onto `<branch>` before reporting. |
| `agy:run-workflow` | `/run-workflow ` at index 0 | Deterministic high-fan-out Python pipeline (`10–100+` items). |
| `agy:boost` | `/boost ` at index 0 | Hard algorithmic, concurrency, or root-cause units (paid plans). |
| `agy:teamwork` | `/teamwork ` at index 0 | Multi-milestone subsystems (paid plans); drive Phase 1 scoping interactively, pin `<dir>`, approve Phase 1 artifact, wait for `Success Auditor`. |
| `agy:goal` | `/goal ` at index 0 | Self-verifying build/fix/test loop until all checks pass. |
| `claude:agent-team` | `--settings ... "teammateMode":"in-process"` | 3–5 peer teammates with disjoint file ownership; **never** use `"tmux"` or `"iterm2"` teammate modes. |
| `claude:workflow` | `ultracode: ` at index 0 | Sweeping fan-out/audit/fix loops (when installed; triggers in interactive PTY prompts). |
| `claude:batch` | `/batch ` at index 0 | Approve plan explicitly forbidding `git push`/`gh pr create`; consolidate all subagent commits locally onto `<branch>`. |

### Local vs. Cloud Review Modes

- Local `/code-review` and `/security-review` are permitted inside `rev`/`sec` panes.
- **Never** invoke cloud-transmitting or PR-mutating review modes (`/code-review ultra`, `--cloud`, `/autofix-pr`) unless explicitly authorized in `.orchestrator/charter.md`.
