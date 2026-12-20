# Safety 2.0 Hooks, OS Sandboxing, Event Log & Worktree Guardrails

Reference companion to [../SKILL.md](../SKILL.md).

## 1. Isolated Worktree Initialization (`orch-guard.py init-worktree`)

Always provision `write` (and guarded `readonly`) worker worktrees through `orch-guard.py init-worktree` rather than raw `git worktree add`, so Safety 2.0 `PreToolUse` hooks, OS sandbox flags, git excludes, and audit events are wired atomically:

```bash
python3 "$SKILLS_DIR/herdr-orchestrate/scripts/orch-guard.py" init-worktree \
  --plan context/changes/<slug>/plan.json \
  --unit "<unit-id>" \
  --worktree "<worktree-path>" \
  --branch "<branch-name>" \
  [--base "<base-branch>"] \
  [--kind agy|claude|copilot|codex|...] \
  [--use-herdr-worktree] \
  [--no-sandbox] \
  [--decisions .orchestrator/decisions.md] \
  [--state .orchestrator/state.json]
```

### Behavior & Contract
- **Branch validation:** validates `--branch` via `git check-ref-format --branch` and rejects empty or leading-`-` names before running any git/Herdr command.
- **Defaults:** `--base` defaults to `plan.baseBranch` (or `main`); `--kind` defaults to `unit.kind` -> `plan.defaultKind` -> `agy`.
- **Worktree creation:** when `--use-herdr-worktree` is passed and `HERDR_ENV=1`, invokes `herdr worktree create --branch <br> --base <base> --path <wt> --no-focus --trust-repository` and falls back automatically to `git worktree add -b <br> <wt> <base>` with a warning if the Herdr command fails. Existing worktrees (`<wt>/.git` present) are reused in place.
- **Git excludes (flock-safe):** acquires `<git-common-dir>/info/.exclude.lock` (`fcntl.flock`) and atomically appends untracked safety entries (`.agents/hooks.json`, `.claude/settings.local.json`, `.github/hooks/herdr-sdd-guard.json`, `.orchestrator/`, `.evidence/`) to `<git-common-dir>/info/exclude` without dirtying any tracked file.
- **Structured JSON output:** returns `unitId`, `kind`, `branch`, `baseBranch`, `worktree`, `worktreeMethod`, `gitCommonDir`, `policyPath`, `hookPath`, `hookSupport`, `safetyTier`, `sandbox` (`enabled`, `available`, `backend`, `noSandbox`, `flags`, `gitCommonDir`, `linkedWorktree`, `writableExtraPaths`, `note`), and `warnings`. Also appends a `worktree.init` event to `events.jsonl` and patches the matching unit in `state.json`.

## 2. Pre-Execution `PreToolUse` Dialect Hooks (`pre_tool_guard.py`)

`safety_hooks.py` stores each unit's policy **outside** the writable `worktreeRoot` at `<git-common-dir-parent>/.orchestrator/policies/unit-policy-<unitId>.json` (`0o700` dir, `0o600` file) so autonomous workers cannot edit or delete their own policy.

### Dialect Contracts (Explicit `--dialect`, Always Fail-Closed)

`pre_tool_guard.py --policy <policy.json> --dialect {agy,claude,copilot}` requires an explicit dialect (no ambiguous `auto` mode). Any missing/corrupt policy, invalid stdin JSON, or unhandled exception fails closed:

| Harness `--kind` | Generated Hook Config | Allowed Output / Exit | Blocked / Error Output / Exit |
|---|---|---|---|
| `agy` | `.agents/hooks.json` (`herdr-sdd-guard.PreToolUse`) | stdout `{}`, exit `0` | stdout `{"decision":"deny","reason":"BLOCKED [<code>]: <reason>"}`, exit `0` (`agy` fails open on non-zero exit!) |
| `claude` | `.claude/settings.local.json` (`hooks.PreToolUse` + optional `sandbox.enabled`) | empty stdout, exit `0` | stderr `BLOCKED [<code>]: <reason>`, exit `2` |
| `copilot` | `.github/hooks/herdr-sdd-guard.json` (`hooks.preToolUse`) | empty stdout, exit `0` | stderr `BLOCKED [<code>]: <reason>`, exit `2` |
| Other 21 kinds | none (`hookSupport: "post-hoc-only"`) | n/a | Enforced via OS sandbox (where supported) + mandatory Refinery `verify-branch` |

- **Tracked-hook protection:** before writing a hook config, `safety_hooks.py` checks `git ls-files --error-unmatch -- <rel_hook>`. If the target file is already tracked by git, installation is skipped (`hookSupport: "conflict-tracked-hook"`) with a warning rather than dirtying a tracked file. Untracked existing files are merged cleanly, updating only the `herdr-sdd-guard` entry.

### Enforcement Rules Inside `pre_tool_guard.py`
1. **Path canonicalization:** resolves targets with `os.path.realpath`; rejects symlink escapes outside `worktreeRoot` (`WORKTREE_ESCAPE`).
2. **Non-overridable control-plane denylist:** blocks writes/edits (even if `allowImmutableEdits: true`) to `.git/**`, `.agents/**`, `.claude/**`, `.github/hooks/**`, `.mcp.json`, and `.orchestrator/**` **except** worker deliverables.
3. **Worker deliverable allowlist:** permits structured file writes to `.orchestrator/report-*.md`, `.orchestrator/screenshots/**`, and `.evidence/**` in both `write` and `readonly` modes.
4. **Secret denylist (reads, writes, and shell tokens):** blocks `.ssh`, `.aws`, `.gnupg`, `.kube`, `.config/gh`, `.config/gcloud`, `.docker/config.json`, `.netrc`, `.npmrc`, `.pypirc`, `.env`, `.env.*` (except `.env.example`/`.env.sample`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa`, `id_ed25519`, `credentials.json` (expanding `~/`, `$HOME/`, `${HOME}/`; ignores commit message prose in `git commit -m`).
5. **Unit scope guard:** `readonly` mode blocks all structured writes outside the deliverable allowlist (`READONLY_MODE`); `write` mode blocks edits outside `ownedPaths` (`OUT_OF_SCOPE`) or matching `immutablePaths` (`IMMUTABLE_PATH` unless `allowImmutableEdits: true`).
6. **Shell denylist (all modes):** inspects pipelines, nested `$()`/backticks, and intervening `git` flags (`git -C <dir>`, `git -c k=v`) to block `git push`, `gh pr create`, `gh pr merge`, `git reset --hard`, destructive root/home `rm -rf` (`/`/`~`/`$HOME`), pipe-to-interpreter (`curl|wget ... | sh|bash|python|node|perl|ruby` or `<(curl ...)`), and shell tokens targeting denylisted secret or control-plane paths.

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
- **Linked Git Worktree `<git-common-dir>` Note:** A linked git worktree stores a `.git` pointer file referencing `<git-common-dir>` (typically `<main-repo>/.git`) outside `worktreeRoot`. Strict workspace-only OS sandboxes require write access to `gitCommonDir` for `git commit` / ref updates; `init-worktree` surfaces this in `sandbox.writableExtraPaths` and `sandbox.note`.
- **Explicit `--no-sandbox` Opt-Out:** If a worktree or toolchain requires disabling the OS sandbox, pass `--no-sandbox` to `orch-guard.py init-worktree`. This omits sandbox flags/config and appends an auditable `SANDBOX_DISABLED` entry to `.orchestrator/decisions.md` plus a `sandbox.disabled` event to `.orchestrator/events.jsonl`.

## 4. Flock-Protected `events.jsonl` & Lossless State Materialization

All state mutations use advisory `fcntl.flock` on `<state-dir>/.state.lock` (never unlinked; `.orchestrator/` created with mode `0o700`) and append NDJSON records (`{"ts","seq","actor","type","unitId","payload"}`) to `events.jsonl` before atomically writing `state.json`.

- **2-Primitive Materializer:**
  1. `payload.snapshot` replaces the full state dict (`hydrate`, `resolve-models`, `handoff`) and sets `lastEventSeq = ev.seq`.
  2. `payload.statePatch` / `payload.unitPatch` deep-merges top-level fields or the matching unit by `unitId`, preserving Lead runtime fields (`hud`, `watchdogPaneId`, `sleepGuard`, `ownedTabs`, `ownedPanes`, `paneId`, `tabId`, `worktree`).
- **Crash recovery:** `read_events` tolerates and truncates an incomplete trailing NDJSON line on subsequent writes.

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

Before every local squash-merge, `verify-branch` exits `1` on any violation:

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
