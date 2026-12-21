# Safety 2.0 Hooks, OS Sandboxing, Pluggable VCS (`git`/`jj`) & Worktree Guardrails

Reference companion to [../SKILL.md](../SKILL.md).

## 1. Isolated Workspace Initialization (`orch-guard.py init-worktree`)

Always provision `write` (and guarded `readonly`) worker workspaces through `orch-guard.py init-worktree` rather than raw `git worktree add` or `jj workspace add`, so Safety 2.0 `PreToolUse` hooks, OS sandbox flags, VCS excludes, and audit events are wired atomically:

```bash
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" init-worktree \
  --plan context/changes/<slug>/plan.json \
  --unit "<unit-id>" \
  --worktree "<worktree-path>" \
  --branch "<branch-name>" \
  [--base "<base-branch>"] \
  [--kind agy|claude|copilot|codex|...] \
  [--vcs-mode auto|git|jj] \
  [--use-herdr-worktree] \
  [--no-sandbox] \
  [--retarget] \
  [--skip-capacity-check] \
  [--force-override] \
  [--strict-mem] \
  [--offline] \
  [--decisions .orchestrator/decisions.md] \
  [--state .orchestrator/state.json]
```

### Behavior & Contract
- **VCS auto-detection (`scripts/vcs_adapter.py`):** `vcsMode` (`auto|git|jj`, set via `plan.json` or overridden with `--vcs-mode`) delegates workspace creation, diff/conflict checks, rebase verification, and rollback to `GitVcsAdapter` or `JjVcsAdapter`. In `auto` mode, `detect_vcs_mode()` selects `jj` when a `.jj/` directory is present in the repository ancestry and `git` otherwise.
- **Ref/name validation:** validates `--branch` via `git check-ref-format --branch` (Git) or strict `^[A-Za-z0-9._/-]{1,128}$` without leading `-`/`..` (`jj`) before invoking any VCS binary (never `shell=True`).
- **Defaults:** `--base` defaults to `plan.baseBranch` (or `main`); `--kind` defaults to `unit.kind` -> `plan.defaultKind` -> `agy`; `--vcs-mode` defaults to `auto` (honoring `plan.vcsMode`).
- **Workspace creation:**
  - **Git (`git`):** when `--use-herdr-worktree` is passed and `HERDR_ENV=1`, invokes `herdr worktree create --branch <br> --base <base> --path <wt> --no-focus --trust-repository` and falls back automatically to `git worktree add -b <br> <wt> <base>` with a warning on failure. Existing worktrees (`<wt>/.git` present) are reused in place.
  - **Jujutsu (`jj`):** runs `jj -R <repo> workspace add <wt> --name <br> -r <base>` (reusing existing `<wt>/.jj` workspaces in place).
- **Flock-safe excludes (`.git` & `.jj`):**
  - On Git (and colocated `jj`+`git` repos): acquires `<git-common-dir>/info/.exclude.lock` (`fcntl.flock`) and atomically appends `EXCLUDE_ENTRIES` (`.agents/hooks.json`, `.claude/settings.local.json`, `.github/hooks/herdr-sdd-guard.json`, `.orchestrator/`, `.evidence/`) to `<git-common-dir>/info/exclude`.
  - On `jj` repos (`safety_hooks.py` `ensure_jj_excludes`): resolves `<wt>/.jj/repo` pointer files to `<primary_repo>`, acquires `<primary_repo>/.jj/repo/.config.lock`, and merges `EXCLUDE_ENTRIES` into `<primary_repo>/.jj/repo/config.toml` `[snapshot] auto-track` exclusions so `jj` never auto-snapshots untracked hook configs containing machine-local paths.
- **Structured JSON output:** returns `unitId`, `kind`, `vcsMode`, `branch`, `baseBranch`, `worktree`, `worktreeMethod`, `gitCommonDir`, `jjRepoDir`, `policyPath`, `hookPath`, `hookSupport`, `safetyTier`, `sandbox` (`enabled`, `available`, `backend`, `noSandbox`, `flags`, `gitCommonDir`, `jjRepoDir`, `linkedWorktree`, `writableExtraPaths`, `note`), and `warnings`. Also appends a `worktree.init` event to `events.jsonl` and patches the matching unit in `state.json`.
- **Capacity admission gate & `REAPABLE_PANES_PRESENT` override guard:** before provisioning a new workspace/slot, `_cmd_init_worktree` runs `check_capacity` (skipped automatically when reusing an existing worktree/slot or `--retarget`). If the host memory probe returns `"unavailable"`, `init-worktree` emits a warning unless `--strict-mem` is set. Passing `--skip-capacity-check` fails closed (exit `2`, code `REAPABLE_PANES_PRESENT`) whenever settled terminal worker panes remain open in live Herdr; hibernate/close those panes first or pass `--force-override` alongside `--skip-capacity-check` to log `CAPACITY_OVERRIDE` (`forceOverride: true`, `reapableCount: N`) to `.orchestrator/decisions.md` and `capacity.override` in `events.jsonl`.

### Pluggable `VcsAdapter` & Workspace Rollback (`orch-guard.py vcs-rollback`)

| Operation | `GitVcsAdapter` | `JjVcsAdapter` |
|---|---|---|
| `create_workspace` | `git -C <repo> worktree add -b <name> <wt> <base>` | `jj -R <repo> workspace add <wt> --name <name> -r <base>` |
| `remove_workspace` | `git -C <repo> worktree remove --force <wt>` | `jj -R <repo> workspace forget <name>` + safe directory removal |
| `is_rebased` / `rebase` | `git merge-base --is-ancestor` / `git rebase <base>` | `jj log -r '"<base>" ~ ::@'` / `jj rebase -s 'roots("<base>"..@)' -d '"<base>"'` |
| `changed_files` / `dirty_files` | `git diff --no-renames --name-only` / `git status --porcelain` | `jj diff --summary` (both old/new on `R`/`C`, excluding hooks) / `conflict()` + `jj resolve --list` |
| `unified_diff` | `git diff --no-renames -U0 <base>...HEAD -- <files>` | `jj diff --git --context 0 -r '"<base>"..@'` + `jj file show` deletion synthesis on pure renames |
| `snapshot_op` | `git rev-parse HEAD` | `@-` commit ID + `jj op log --limit 1` global `opId` |

Roll back a failed or stalled workspace cleanly through `orch-guard.py vcs-rollback` (exit `0` on success with `{"ok": true, "vcsMode", "worktree", "target", "globalOp"}`, exit `2` on error):

```bash
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" vcs-rollback \
  --worktree "<worktree-path>" \
  --target "<commit-ref-or-op-id>" \
  [--vcs-mode auto|git|jj] \
  [--global-op] \
  [--state .orchestrator/state.json]
```

- **Workspace-isolated default (safe with concurrent waves):** on `git`, verifies `<target>^{commit}` and runs `git reset --hard <target>` (`--global-op` is rejected on `git`). On `jj`, creates a fresh working copy at `<target>` (`jj new "<target>"`) and abandons only `<worktree>`-local descendants (`"<target>"..@`), leaving sibling workspaces untouched.
- **Explicit `--global-op` (`jj` only):** validates hex `op_id` (`^[0-9a-f]{4,128}$`), inspects `--state` (or `<primary_repo>/.orchestrator/state.json`) and **refuses** if any sibling active unit (`running`/`briefed`/`review`/`active`/`in_progress`) exists, then executes `jj op restore <op_id>`.

## 2. Pre-Execution `PreToolUse` Dialect Hooks (`pre_tool_guard.py`)

`safety_hooks.py` walks ancestors for `.jj` or `.git`, resolves linked `<wt>/.git` or `<wt>/.jj/repo` pointers to `<primary_repo>`, and stores each unit's policy **outside** the writable `worktreeRoot` at `<primary_repo>/.orchestrator/policies/unit-policy-<unitId>.json` (`0o700` dir, `0o600` file) so autonomous workers cannot edit or delete their own policy.

### Dialect Contracts (Explicit `--dialect`, Always Fail-Closed)

`pre_tool_guard.py --policy <policy.json> --dialect {agy,claude,copilot}` requires an explicit dialect (no ambiguous `auto` mode). Any missing/corrupt policy, invalid stdin JSON, or unhandled exception fails closed:

| Harness `--kind` | Generated Hook Config | Allowed Output / Exit | Blocked / Error Output / Exit |
|---|---|---|---|
| `agy` | `.agents/hooks.json` (`herdr-sdd-guard.PreToolUse`) | stdout `{}`, exit `0` | stdout `{"decision":"deny","reason":"BLOCKED [<code>]: <reason>"}`, exit `0` (`agy` fails open on non-zero exit!) |
| `claude` | `.claude/settings.local.json` (`hooks.PreToolUse` + optional `sandbox.enabled`) | empty stdout, exit `0` | stderr `BLOCKED [<code>]: <reason>`, exit `2` |
| `copilot` | `.github/hooks/herdr-sdd-guard.json` (`hooks.preToolUse`) | empty stdout, exit `0` | stderr `BLOCKED [<code>]: <reason>`, exit `2` |
| Other 21 kinds | none (`hookSupport: "post-hoc-only"`) | n/a | Enforced via OS sandbox (where supported) + mandatory Refinery `verify-branch` |

- **Tracked-hook protection:** before writing a hook config, `safety_hooks.py` checks `git ls-files --error-unmatch -- <rel_hook>` (or `jj -R <wt> file list -- <rel_hook>` in `jj` mode). If the target file is already tracked, installation is skipped (`hookSupport: "conflict-tracked-hook"`) with a warning rather than dirtying a tracked file. Untracked existing files are merged cleanly, updating only the `herdr-sdd-guard` entry.

### Enforcement Rules Inside `pre_tool_guard.py` & `shell_guard.py`
1. **Path canonicalization:** resolves targets with `os.path.realpath`; rejects symlink escapes outside `worktreeRoot` (`WORKTREE_ESCAPE`).
2. **Non-overridable control-plane denylist:** blocks writes/edits (even if `allowImmutableEdits: true`) to `.git/**`, `.jj/**`, `.agents/**`, `.claude/**`, `.github/hooks/**`, `.mcp.json`, and `.orchestrator/**` **except** worker deliverables; shell tokens targeting `.git`, `.jj`, `.mcp.json`, or external control-plane pairs are blocked as `CONTROL_PLANE_PATH`.
3. **Worker deliverable allowlist:** permits structured file writes and shell mkdir/read targeting `.orchestrator/report-*.md`, `.orchestrator/reports/**`, `.orchestrator/screenshots/**`, and `.evidence/**` strictly inside `worktreeRoot` in both `write` and `readonly` modes (writes targeting the main checkout remain blocked as `WORKTREE_ESCAPE`).
4. **Secret denylist (reads, writes, and shell tokens):** blocks `.ssh`, `.aws`, `.gnupg`, `.kube`, `.config/gh`, `.config/gcloud`, `.docker/config.json`, `.netrc`, `.npmrc`, `.pypirc`, `.env`, `.env.*` (except `.env.example`/`.env.sample`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa`, `id_ed25519`, `credentials.json` (expanding `~/`, `$HOME/`, `${HOME}/`; ignores commit message prose in `git commit -m` and `jj commit`/`describe`/`desc -m`).
5. **Unit scope guard:** `readonly` mode blocks all structured writes outside the deliverable allowlist (`READONLY_MODE`); `write` mode blocks edits outside `ownedPaths` (`OUT_OF_SCOPE`) or matching `immutablePaths` (`IMMUTABLE_PATH` unless `allowImmutableEdits: true`).
6. **Shell denylist (all modes, `shell_guard.py`):** inspects pipelines, subshells, nested `$()`/backticks/`<()`, wrappers (`env`, `nohup`, `exec`, `time`, `timeout`, `sudo`), `sh`/`bash -c`/`eval`/`env -S`, intervening `git` flags (`-C`, `-c`, etc.), and intervening `jj` value flags (`-R`, `--repository`, `--at-op`, `--at-operation`, `--config`, `--config-file`, `--color`) to block `git push`, `git reset --hard`, `jj git push`, `jj op restore|undo|abandon`, `jj operation restore|undo|abandon`, `jj undo`, `jj abandon`, `jj restore`, `jj workspace add|forget|rename`, `gh pr create|merge`, destructive root/home `rm -rf` (`/`/`~`/`$HOME`), pipe-to-interpreter (`curl|wget ... | sh|bash|python|node|perl|ruby` or `<(curl ...)`), and shell tokens targeting denylisted secret or control-plane paths.

## 3. OS Sandboxing, 4-Tier Classification & `--no-sandbox` Audit

- **Functional OS sandbox probe:**
  - **Linux / WSL:** executes `bwrap --ro-bind / / --dev /dev --proc /proc /bin/true` (2 s timeout) instead of `shutil.which("bwrap")` alone, catching Ubuntu 24.04+ AppArmor unprivileged userns restrictions and degrading cleanly with a warning.
  - **macOS:** checks executable `/usr/bin/sandbox-exec` (`Seatbelt`).
- **Default sandbox flags injected when operational:**
  - `agy`: `["--sandbox"]` (pass alongside `unit.launchFlags` / `autoApproveFlags`)
  - `codex`: `["--sandbox", "workspace-write"]`
  - `claude`: `.claude/settings.local.json` sets `"sandbox": {"enabled": true}`
- **4-Tier Safety Classification (shared with `herdr-sdd-doctor`):**
  - `agy`, `claude` -> `hook+sandbox` (when OS sandbox operational) else `hook-only`
  - `copilot` -> `hook-only`
  - `codex` -> `sandbox-only` (when OS sandbox operational) else `post-hoc-only`
  - All other 20 Herdr kinds -> `post-hoc-only`
- **Linked Git Worktree & Secondary `jj` Workspace Sandbox Note:** A linked git worktree stores a `.git` pointer referencing `<git-common-dir>` outside `worktreeRoot`, and a secondary `jj` workspace stores a `.jj/repo` pointer referencing `<primary_repo>/.jj/repo` (plus colocated `<primary_repo>/.git`). Strict workspace-only OS sandboxes require write access to those backing repo directories; `init-worktree` surfaces them in `sandbox.writableExtraPaths` and `sandbox.note`.
- **Explicit `--no-sandbox` Opt-Out:** If a worktree or toolchain requires disabling the OS sandbox, pass `--no-sandbox` to `orch-guard.py init-worktree`. This omits sandbox flags/config and appends an auditable `SANDBOX_DISABLED` entry to `.orchestrator/decisions.md` plus a `sandbox.disabled` event to `.orchestrator/events.jsonl`.

## 4. Flock-Protected `events.jsonl` & Lossless State Materialization

All state mutations use advisory `fcntl.flock` on `<state-dir>/.state.lock` (never unlinked; `.orchestrator/` created with mode `0o700`) and append NDJSON records (`{"ts","seq","actor","type","unitId","payload"}`) to `events.jsonl` before atomically writing `state.json`.

- **2-Primitive Materializer:**
  1. `payload.snapshot` replaces the full state dict (`hydrate`, `resolve-models`, `handoff`) and sets `lastEventSeq = ev.seq`.
  2. `payload.statePatch` / `payload.unitPatch` deep-merges top-level fields or the matching unit by `unitId`, preserving Lead runtime fields (`hud`, `watchdogPaneId`, `sleepGuard`, `ownedTabs`, `ownedPanes`, `paneId`, `tabId`, `worktree`).
- **Crash recovery:** `read_events` tolerates and truncates an incomplete trailing NDJSON line on subsequent writes.
- **Terminal `cleanupHint`:** when `record-event` patches `unitPatch.status` to `merged`, `done`, `failed`, or `skipped` on a unit with a recorded `paneId` or `tabId`, stdout JSON includes `"cleanupHint": {"action": "hibernate_or_close", "unitId", "paneId", "tabId", "worktree"}` so Team Lead immediately hibernates (`hibernate-slot` + `herdr pane close`) or closes the finished worker pane.

```bash
# Record an atomic Lead or worker state/unit transition
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" record-event \
  --state .orchestrator/state.json \
  --type unit.status \
  --actor lead \
  --unit u01 \
  --unit-patch '{"status":"running","paneId":"w1:p3","tabId":"w1:t2"}'

# Rebuild state.json deterministically from events.jsonl after a crash or corruption
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" rebuild-state \
  --state .orchestrator/state.json
```

## 5. Hardened `orch-guard.py verify-branch` Violation Codes

Before every local squash-merge, run `orch-guard.py verify-branch --base <base> --worktree <wt> --plan <plan.json> --unit <uid> [--vcs-mode auto|git|jj] [--allow-immutable]`. It works identically on Git worktrees and `jj` workspaces and exits `1` on any violation:

| Code | Trigger |
|---|---|
| `REBASE_REQUIRED` | Branch `HEAD` is missing commits from `<base-branch>`. |
| `IMMUTABLE_MODIFIED` | Diff modifies a file in `immutablePaths` (override with `--allow-immutable` only for authorized `docs:context`/`docs:fold` units). |
| `OUT_OF_SCOPE_EDIT` | Diff modifies a file outside the unit's `ownedPaths`. |
| `TEST_SKIP_INJECTED` | Added skip/ignore marker in code test files (unless `plan.allowTestSkips: true`). |
| `LINT_SUPPRESSION_INJECTED` | Added lint suppression comment in non-test source files (unless `plan.allowLintSuppressions: true`). |
| `TEST_DELETED` | Net decrease in test declarations in code test files (unless `plan.allowTestDeletions: true`). |
| `PLAN_NOT_FOUND` | Explicit `--plan` file does not exist (fail-closed; no silent default fallback). |
| `UNKNOWN_UNIT` | `--unit` ID is not declared in `plan.units`. |
| `DIRTY_WORKTREE` | Uncommitted or untracked files outside git-excluded `.orchestrator/` and `.evidence/`. |
| `READONLY_UNIT_MODIFIED` | A `mode == "readonly"` unit committed changes or left a dirty worktree. |
| `SYMLINK_ESCAPE` | Changed symlink target escapes `worktreeRoot` or violates `ownedPaths`/`immutablePaths`. |

## 6. Remote SSH Workers (`herdr --machine` via `scripts/remote_machine.py`)

Units in `plan.json` may target a saved Herdr SSH machine via optional `"machine"` and portable `"remoteCwd"` fields (validated by `CTX-016` and hydrated into `.orchestrator/state.json` by `orch-guard.py hydrate`):

```bash
# Discover saved Herdr SSH machines and live reachability (`herdr machine list/status --json`)
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" probe-machines --json

# Generate an allowlisted dry-run `herdr --machine <label> ...` argv sequence without remote mutations
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" remote-plan \
  --plan context/changes/<slug>/plan.json --unit "<unit-id>" [--machine "<label>"] --dry-run --json
```

### Fail-Closed Remote Validation Contract
- **Machine label:** strict `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` without `..` (rejects leading `-`/`.`, spaces, control chars, and shell metacharacters).
- **Portable `remoteCwd`:** strict `^(?:~/|[A-Za-z0-9_])[A-Za-z0-9_./-]{0,255}$` rejecting `..` path segments, shell metacharacters, OS home/drive prefixes, and user dot-config prefixes (`~/.ssh`, `~/.aws`, `~/.claude`, `~/.gemini`, `~/.cursor`, or any `~/.<dotdir>`).
- **Strict API subcommand allowlist (`REMOTE_ALLOWED_SUBCOMMANDS`):** `build_remote_herdr_argv()` permits ONLY `{"workspace", "tab", "pane", "agent", "worktree", "api"}` and rejects unknown/local-only subcommands as well as any leading-`-` option in `subcommand_args[0]` (`--machine`, `--remote`, `--session`, etc.).
- **Placement readiness:** `plan_remote_placement()` verifies the target machine is saved, `enabled: true`, and `reachable: true`, returning structured `{"ok": false, "ready": false, "reason": ...}` otherwise.
- **HUD & Doctor integration:** `herdr-hud` renders sanitized `@<machine>` unit badges (`<= 20` chars) and skips local-pane `stale` flips and local `git diff` probes whenever `unit.machine` is set; `herdr-sdd-doctor` reports saved/reachable counts in top-level `machines` and local MCP readiness in `prereqs.mcp`.

## 7. Capacity Admission Control & Reusable Slot Pool (`capacity_guard.py`)

Prevent OOM and zombie worker accumulation with deterministic stdlib-only admission control and an `flock`-synchronized slot pool (`state.json["slots"]`):

```bash
# Check workspace/global live agent limits and host available RAM before launching a worker
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" check-capacity \
  --state .orchestrator/state.json [--plan context/changes/<slug>/plan.json] \
  [--max-workers 3] [--max-global 6] [--min-mem-mb 1200] [--weight 1] [--allow-unknown-mem] [--offline]

# Claim a compatible free slot (enforcing role independence) or allocate slot-dev-N / slot-gate-N
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" claim-slot \
  --state .orchestrator/state.json --unit "<uid>" --role "<role>" --kind "<kind>" \
  [--mode write|readonly] [--max-slots 3] [--skip-capacity-check] [--force-override]

# Hibernate, park, or close a finished slot (hibernate persists sessionId, frees slot weight, preserves role history)
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" release-slot \
  --state .orchestrator/state.json --unit "<uid>" --action hibernate|park|close [--session-id "<id>"] [--reason await-gate]

# Standalone Session-ID Hibernation & prefix-preserving resume-plan
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" hibernate-slot \
  --state .orchestrator/state.json --unit "<uid>" [--slot "<slotId>"] [--session-id "<id>"] [--reason await-gate] [--offline]
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" resume-plan \
  --state .orchestrator/state.json --unit "<uid>" [--refresh-harnesses] [--clear-on-resume]
```

- **Limit precedence:** CLI flag -> `state.json` -> `plan.json` -> `config/model-routing.json["capacityDefaults"]` (`maxLiveWorkers: 3`, `maxGlobalAgents: 6`, `minAvailableMemMb: 1200`, `reapMergedAfterSec: 60`, `slotWeightDefault: 1`).
- **Fail-closed rejection codes (exit `2`):** `WORKER_LIMIT_EXCEEDED`, `GLOBAL_AGENT_LIMIT_EXCEEDED`, `LOW_MEMORY`, `MEMORY_PROBE_UNAVAILABLE` (unless `--allow-unknown-mem`), `AGENT_PROBE_FAILED` (unless `--offline`), `SLOTS_EXHAUSTED` (`queued: true`), and `REAPABLE_PANES_PRESENT` (blocks `--skip-capacity-check` on `init-worktree` and `claim-slot` while reapable terminal panes are live unless `--force-override` is explicitly audited).
- **Hibernated slots & role independence:** `"hibernated"` slots carry `0` active capacity weight, have `paneId: null`, are excluded from `reapableMergedPanes` and live warm claiming, and preserve `worktree`/`lastUnits`/`lastModes` so `rev`/`sec`/`qa` gates still cannot reuse a `write` author's slot or upstream ancestor slot. `sessionId` (`^[A-Za-z0-9][A-Za-z0-9._:-]{3,127}$`) and `resumeFlag` (`^--[a-z][a-z0-9-]{1,31}$`) are strictly validated and emitted only as argv lists.
- **Lean MCP profile (Spike `T6` fallback):** `agy` has no non-persistent per-session MCP suppression key in `settings.json` (`agy mcp` mutates global config). `capacity_guard.py` never emits unverified CLI flags; when `workerMcpProfile == "minimal"`, it records an advisory warning in `warnings[]` and relies on hard concurrency limits, the slot pool, and the watchdog auto-reaper.
