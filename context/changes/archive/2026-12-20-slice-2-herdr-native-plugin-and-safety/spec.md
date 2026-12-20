---
id: changes/2026-12-20-slice-2-herdr-native-plugin-and-safety/spec
title: "Slice 2 Delta Specification — Native Plugin, Socket Transport & Safety 2.0"
kind: change
status: archived
owns:
  - slice-2-spec
touches_canonical:
  - index
  - plan/roadmap
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - discussion/open-questions
code_refs:
  - skills/herdr-hud/src/herdr_hud/herdr_client.py
  - skills/herdr-hud/src/herdr_hud/cli.py
  - skills/herdr-hud/src/herdr_hud/config.py
  - skills/herdr-hud/src/herdr_hud/runner.py
  - skills/herdr-hud/src/herdr_hud/watchdog.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/branch_guard.py
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - skills/interactive-architecture-guide/scripts/lib/rules.mjs
  - skills/interactive-architecture-guide/templates/single-file-starter.html
  - install.sh
  - tests/test_skill_frontmatter.py
  - .github/workflows/ci.yml
updated_at: "2026-12-20"
verified_commit: "4592c4b"
---

# Slice 2 Delta Specification

[<- Slice 2 README](README.md) | [Gates](gates.md) | [Executable Plan](plan.json)

## Goals & Non-Goals

| Category | Commitment |
|---|---|
| **Goals** | Zero-fork Protocol 22 `herdr.sock` transport with automatic fallback (`u01`); flock-safe `events.jsonl`, dialect-accurate `PreToolUse` hooks + OS sandbox, native `herdr worktree create`, hardened `branch_guard` (`u02`); ReDoS/containment/SVG security fixes (`u03`); zero-warning native `herdr-plugin.toml` + 24-harness `doctor` (`u04`); `< 24 KB` `SKILL.md` split, `install.sh` plugin/doctor integration, CI + 10-source parity (`u05`). |
| **Non-Goals** | Slice 3 OTel FinOps / `jj` VCS / 429 failover; Slice 4 MCP server / MCP Apps / `ELK.js`; desktop JS widgets (Q1); external `pip`/`npm` runtime deps; Python `< 3.10` or Node `< 20`. |
| **Hard Limits** | Every non-test source file `<= 350` LOC (`repo-context/scripts/** <= 250` LOC); `allowLintSuppressions: false` (no `# noqa` / `eslint-disable`); Python `3.10` CI compatibility (no bare `import tomllib`); `.orchestrator/` and `.orchestrator/policies/` created with `0o700`. |

## Unit Ownership & File Operations

| Unit | Mode | Created Files | Modified Files |
|---|---|---|---|
| `u01` | `write` | `skills/herdr-hud/src/herdr_hud/{socket_client.py,event_stream.py,watchdog_filters.py}`, `skills/herdr-hud/tests/test_socket_client.py` | `skills/herdr-hud/src/herdr_hud/{cli.py,runner.py,watchdog.py,sdd.py}`, `skills/herdr-hud/tests/test_watchdog_and_sdd.py` |
| `u02` | `write` | `skills/herdr-orchestrate/scripts/{event_log.py,pre_tool_guard.py,safety_hooks.py}`, `skills/herdr-orchestrate/tests/{test_event_log.py,test_pre_tool_guard.py,test_safety_hooks.py}` | `skills/herdr-orchestrate/scripts/{orch-guard.py,branch_guard.py}`, `skills/herdr-orchestrate/tests/test_orch_guard.py` |
| `u03` | `write` | (none) | `skills/interactive-architecture-guide/scripts/lib/{parser.mjs,rules.mjs}`, `templates/single-file-starter.html`, `scripts/validate-guide.test.mjs`, `skills/{interactive-architecture-guide,repo-context}/package.json` |
| `u04` | `write` | `herdr-plugin.toml`, `plugin/{herdr_sdd_plugin.py,doctor.py,herdr-sdd-doctor}`, `tests/test_plugin_and_doctor.py` | (none) |
| `u05` | `write` | `skills/herdr-orchestrate/references/{model-routing-and-subagents.md,safety-hooks-and-worktrees.md,phase-playbooks.md}` | `skills/herdr-orchestrate/{SKILL.md,README.md}`, `install.sh`, `tests/{test_install.py,test_skill_frontmatter.py}`, `.github/workflows/ci.yml`, `.gitattributes`, `README.md`, `docs/herdr-sdd-guide.md` |

## ADDED — Unit `u01`: Protocol 22 Socket Transport, Event Stream & Watchdog Diff Filter (`skills/herdr-hud/**`)

### 1.1 `socket_client.py` (~225 LOC) & `event_stream.py` (~135 LOC)
- Define `HerdrTransportError(HerdrCommandError)` for socket/connection/timeout/protocol failures; domain RPC errors (e.g., `pane_not_found`) raise `HerdrCommandError` directly without triggering fallback backoff.
- **`SocketHerdrClient`** implements `HerdrPort` over short-lived per-RPC `AF_UNIX` `SOCK_STREAM` connections (`$HERDR_SOCKET_PATH`, default `${XDG_CONFIG_HOME:-$HOME/.config}/herdr/herdr.sock`), enforcing `st_uid == os.getuid()`, monotonic request timeout (`cfg.command_timeout_sec`), and an `8 MiB` max response frame cap. Do not add `ping()` or `agent_view_*` to `HerdrPort` (preserves test stubs).
- Exact Protocol 22 unary RPC mapping (verified against `herdr api schema --json` in Spike `T1`):

| `HerdrPort` Method | Protocol 22 `method` | Exact `params` | Response Extraction |
|---|---|---|---|
| `ping()` (concrete method) | `ping` | `{}` | Verify `result.type == "pong"` and `int(result.protocol) >= 22` |
| `snapshot()` | `session.snapshot` | `{}` | `result.snapshot` (dict) |
| `pane_rect(pane_id)` | `pane.layout` | `{"pane_id": pane_id}` | Matching pane `rect` or `layout.area` -> `PaneRect` |
| `pane_process_info(pane_id)` | `pane.process_info` | `{"pane_id": pane_id}` | `result.process_info` (dict) |
| `pane_read_visible/recent/detection` | `pane.read` | `{"pane_id": pane_id, "source": "visible"\|"recent_unwrapped"\|"detection", "format": "text", "strip_ansi": True, "lines": n}` | `result.read.text` (return `""` on non-fatal read error matching `SubprocessHerdrClient`) |
| `agent_prompt(target, message)` | `agent.prompt` | `{"target": target, "text": message}` | Verify non-error response |
| `split_pane(pane_id, direction, ratio, cwd)` | `pane.split` | `{"target_pane_id": pane_id, "direction": direction, "ratio": ratio, "cwd": cwd, "focus": False}` | `result.pane.pane_id` |
| `swap_panes(src, dst)` | `pane.swap` | `{"source_pane_id": src, "target_pane_id": dst}` | Verify non-error response |
| `rename_pane(pane_id, label)` | `pane.rename` | `{"pane_id": pane_id, "label": label}` | Verify non-error response |
| `run_in_pane(pane_id, command)` | `pane.send_text` + `pane.send_keys` | `{"pane_id": pane_id, "text": command}` then `{"pane_id": pane_id, "keys": ["Enter"]}` | Two sequential RPCs (`pane.run` does not exist in Protocol 22) |
| `close_pane` / `close_tab` | `pane.close` / `tab.close` | `{"pane_id": pane_id}` / `{"tab_id": tab_id}` | Verify non-error response |
| `report_workspace_metadata` | `workspace.report_metadata` | `{"workspace_id": id, "source": cfg.metadata_source, "ttl_ms": cfg.metadata_ttl_ms, "tokens": {**tokens, **{k: None for k in clear_tokens}}}` | `tokens` dict always present |
| `report_pane_metadata` | `pane.report_metadata` | Same `tokens` dict + optional `state_labels`, `clear_state_labels` | Verify non-error response |

- **`AdaptiveHerdrClient` & `create_herdr_client(cfg: HerdrClientConfig, *, transport: str | None = None, env: Mapping[str, str] | None = None)`**:
  - Precedence: explicit `transport` > `env["HERDR_HUD_TRANSPORT"]` > `"auto"`. Valid values: `"auto"`, `"socket"`, `"subprocess"`.
  - Tracks `socket_calls`, `subprocess_calls`, `fallback_count`. In `"auto"` mode, routes through `SocketHerdrClient`; on `HerdrTransportError`, delegates to `SubprocessHerdrClient` and enters exponential backoff (`1, 2, 4, 8, 16, 30` sec cap) before retrying the socket.
- **`HerdrEventStream`** (`event_stream.py`):
  - Persistent background `AF_UNIX` reader sending `{"id": ..., "method": "events.subscribe", "params": {"subscriptions": [...]}}\n`, verifying `{"result": {"type": "subscription_started"}}`, queueing pushed NDJSON frames in `collections.deque(maxlen=256)`, and calling `sock.shutdown(SHUT_RDWR)` + `close()` on shutdown.
  - Default subscriptions use global dot-notation selectors (`pane.updated`, `pane.agent_detected`, `pane.exited`, `tab.created`, `tab.closed`, `workspace.updated`); per-pane selectors (`{"type": "pane.agent_status_changed", "pane_id": id}`, `{"type": "pane.output_matched", "pane_id": id, "source": "recent_unwrapped", "match": ...}`) are accepted via optional constructor `subscriptions` arg. Handles both global `EventEnvelope` (`event` underscore names) and per-pane `SubscriptionEventEnvelope` (`event` dot names).
  - Exposes `poll_events()`, `drain_wakeup(*, ignore_pane_id: str = "") -> bool` (ignoring events targeting `hud_pane_id`), and `close()`.

### 1.2 CLI, Runner, SDD Badge & Watchdog Diff Filter (`watchdog_filters.py` ~65 LOC)
- Add top-level `--transport {auto,socket,subprocess}` to `cli.py` (default `None`), propagating `os.environ["HERDR_HUD_TRANSPORT"]` inside `cli.py:main()` when set so `lifecycle.py` (345 LOC) requires zero edits. Wire `create_herdr_client(cfg.herdr)` in `main`, `_cmd_run`, and `_cmd_watch`.
- Wire `HerdrEventStream` into `HudRunner` (poll `drain_wakeup(ignore_pane_id=hud_pane_id)` with `0.25s` debounce floor inside `_wait_for_next_tick`'s existing `0.1s` loop; skip when injected `HerdrPort` is a test stub or `SubprocessHerdrClient`) and `MarathonWatchdog` (early-wakeup sleep loop).
- In `sdd.py`, strip optional `^G\d+-` prefix inside `_render_gate_pills` before `[:3].upper()` so gate badges remain distinct.
- **Slice 1 `u07` Minor #5 fix:** Move `_non_diff_lines` (as `filter_non_diff_lines`), `_match_quota_hit`, `_tail_from_hit`, `_parse_quota_cooldown_sec`, and `_RETRY_*_RE` (~40 LOC) from `watchdog.py` into `watchdog_filters.py` (keeping `watchdog.py <= 330` LOC). Implement a 3-state diff filter (`OUTSIDE` -> `HEADER` -> `HUNK`):
  - Enter `HEADER` on `^\s*(?:diff --git |---\s+(?:a/|/dev/null))`; stay in `HEADER` across `index |new file|deleted file|old mode|new mode|similarity |rename `.
  - Enter uncounted `HUNK` on `^\s*\+\+\+\s+(?:b/|/dev/null)` (preserves compatibility with `test_watchdog_and_sdd.py:513-533` 2-space-indented headerless diffs) or counted `HUNK(rem_old, rem_new)` on `^\s*@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@`.
  - Inside counted `HUNK`, treat empty lines as terminal-stripped blank context (`rem_old -= 1; rem_new -= 1`), suppress `^\s*-` (`rem_old -= 1`) and `^\s*\+` (`rem_new -= 1`), and return to `OUTSIDE` when both reach `0`. Inside uncounted `HUNK`, suppress `^\s*[+-]` lines and exit on blank line, shell prompt (`^\s*[$❯>#]\s`), or non-diff non-context line. Outside diffs, bulleted errors like `- Error: HTTP 429` pass through untouched.

## ADDED — Unit `u02`: Flock `events.jsonl`, Safety 2.0 Hooks/Sandbox, Worktrees & `branch_guard` Hardening (`skills/herdr-orchestrate/{scripts,config,tests}/**`)

### 2.1 `event_log.py` (~95 LOC)
- Derive lock file (`state_path.parent / ".state.lock"`, opened `"a+"` without unlinking) and event log (`state_path.parent / "events.jsonl"`) from `state_path.parent` (never hardcoded CWD); create parent directory with mode `0o700`.
- Event NDJSON record: `{"ts": "<ISO-8601 UTC>", "seq": <int>, "actor": "<str>", "type": "<str>", "unitId": "<str|null>", "payload": {...}}`. Tolerate/ignore a truncated trailing NDJSON line on crash recovery.
- Lossless 2-primitive materializer `materialize_state(events, base_state=None)`:
  1. `payload["snapshot"]`: replaces full state dict (`hydrate`, `resolve-models`, `handoff`) and records `lastEventSeq = ev["seq"]`.
  2. `payload["statePatch"]` / `payload["unitPatch"]`: deep-merges top-level keys or matching unit dict by `unitId` without losing unmodeled Lead runtime keys (`hud`, `watchdogPaneId`, `sleepGuard`, `ownedTabs`, `ownedPanes`, `paneId`, `tabId`, `worktree`).
- Expose `append_event`, `read_events`, `materialize_state`, `locked_state_update`. Wire `orch-guard.py` (`hydrate`, `resolve-models`, `handoff`) through `locked_state_update` and add subcommands:
  - `orch-guard.py record-event --state <path> [--events <path>] --type <type> [--actor lead] [--unit <id>] [--state-patch <json>] [--unit-patch <json>] [--payload <json>]` -> returns `{"ok": true, "seq": N, "statePath": ..., "eventsPath": ...}`.
  - `orch-guard.py rebuild-state --state <path> [--events <path>]` -> replays `events.jsonl` atomically into `state.json`, returns `{"ok": true, "replayed": N, "lastEventSeq": M, "statePath": ...}`.

### 2.2 Pre-Execution Safety 2.0 (`pre_tool_guard.py` ~225 LOC & `safety_hooks.py` ~230 LOC)
- **`pre_tool_guard.py`** CLI: `python3 pre_tool_guard.py --policy <policy.json> --dialect {agy,claude,copilot}` (explicit dialect required; no ambiguous `auto` mode).
  - **Fail-closed contract:** Missing/corrupt policy, invalid stdin JSON, or unhandled exception ALWAYS denies using the specified dialect (`agy`: exit `0` + stdout `{"decision":"deny","reason":"..."}`; `claude`/`copilot`: stderr `BLOCKED [<code>]: <reason>` + exit `2`). Allowed calls return `{}` + exit `0` (`agy`) or empty + exit `0` (`claude`/`copilot`).
  - **Input extraction:** Supports `agy` camelCase (`toolCall.name`, `toolCall.args` keys `Path`, `TargetFile`, `FilePath`, `DirectoryPath`, `SearchPath`, `Paths`, `CommandLine`), `claude` snake_case (`tool_name`, `tool_input` keys `file_path`, `path`, `command`), and `copilot` camelCase (`toolName`, `toolArgs`).
  - **Path containment & rules (reusing `branch_guard.matches_any_glob`):**
    1. Canonicalize target paths via `os.path.realpath` (rejecting symlink escapes outside `worktreeRoot` for write/edit tools).
    2. **Non-overridable control-plane denylist** (applies even if `allowImmutableEdits: true`): blocks writes/edits to `.git/**`, `.agents/**`, `.claude/**`, `.github/hooks/**`, `.mcp.json`, and `.orchestrator/**` EXCEPT mandatory worker deliverables `.orchestrator/report-*.md` and `.orchestrator/screenshots/**`.
    3. **Worker deliverable allowlist:** permits structured file writes to `.orchestrator/report-*.md`, `.orchestrator/screenshots/**`, and `.evidence/**` in both `write` and `readonly` modes.
    4. **Secret denylist** (all file reads/writes and shell command strings, matching `~/`, `$HOME/`, `${HOME}/`, and resolved home paths; never scanning prose inside write `Content` or `git commit -m` text): blocks `.ssh`, `.aws`, `.gnupg`, `.kube`, `.config/gh`, `.config/gcloud`, `.netrc`, `.npmrc`, `.pypirc`, `.docker/config.json`, `.env`, `.env.*` (except `.env.example`/`.env.sample`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa`, `id_ed25519`, `credentials.json`.
    5. **Unit scope guard:** In `mode == "readonly"`, blocks all structured file writes outside the deliverable allowlist. In `mode == "write"`, blocks writes outside `ownedPaths` or matching `immutablePaths` (unless `allowImmutableEdits: true`).
    6. **Shell denylist** (both `write` and `readonly`, handling intervening `git` flags like `git -C <dir>` / `git -c k=v`): blocks `git push`, `gh pr create`, `gh pr merge`, `git reset --hard`, destructive root/home `rm -rf` (`/`/`~`/`$HOME`), pipe-to-interpreter (`curl|wget ... | sh|bash|zsh|dash|python*|node|perl|ruby`), and shell commands targeting denylisted secret or control-plane paths. General shell write containment in `readonly` / `write` modes is backed by OS sandboxing + `branch_guard.py` dirty-worktree checks (Option A from EGM `B-01`).
- **`safety_hooks.py`**:
  - Stores policy files **outside** writable `worktreeRoot` under `<git-common-dir-parent>/.orchestrator/policies/unit-policy-<unitId>.json` (`0o700` directory) so workers cannot tamper with their own policy.
  - Installs dialect hook config when the target file is NOT git-tracked (`git ls-files --error-unmatch`); if tracked, skips overwriting and returns `hookSupport: "conflict-tracked-hook"` with a warning. If untracked file exists, merges only the `herdr-sdd-guard` entry:
    - `agy` -> `.agents/hooks.json`: `{"herdr-sdd-guard": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 <guard> --policy <pol> --dialect agy", "timeout": 10}]}]}}`
    - `claude` -> `.claude/settings.local.json`: `{"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 <guard> --policy <pol> --dialect claude"}]}]}, "sandbox": {"enabled": true}}` (omitting `sandbox` when disabled)
    - `copilot` -> `.github/hooks/herdr-sdd-guard.json`: `{"version": 1, "hooks": {"preToolUse": [{"type": "command", "bash": "python3 <guard> --policy <pol> --dialect copilot", "timeoutSec": 10}]}}`
    - Other kinds -> `hookSupport: "post-hoc-only"`.
  - Updates shared `<git-common-dir>/info/exclude` atomically under `fcntl.flock` (`.exclude.lock`) to ignore untracked `.agents/hooks.json`, `.claude/settings.local.json`, `.github/hooks/herdr-sdd-guard.json`, `.orchestrator/`, `.evidence/`.
  - **OS Sandbox probe:** On Linux/WSL, runs functional `bwrap --ro-bind / / --dev /dev --proc /proc /bin/true` (timeout 2s; never relies on `shutil.which` alone due to AppArmor userns restrictions); on macOS, checks `/usr/bin/sandbox-exec`. Resolves default flags: `agy` -> `["--sandbox"]`, `codex` -> `["--sandbox", "workspace-write"]`, `claude` -> `.claude/settings.local.json` `sandbox.enabled = true`. Notes `<git-common-dir>` writability requirement for linked git worktrees in returned metadata. Explicit `--no-sandbox` appends an auditable decision line to `--decisions` (default `.orchestrator/decisions.md`) and `events.jsonl`.
  - Implements `init_worktree(...)` invoked by `orch-guard.py init-worktree --plan <p> --unit <id> --worktree <wt> --branch <br> [--base <base>] [--kind <k>] [--use-herdr-worktree] [--no-sandbox] [--decisions <d>] [--state <s>]`: validates `--branch` via `git check-ref-format --branch` (rejecting leading `-`), defaults `--base` to `plan.baseBranch` and `--kind` to `unit.kind` or `plan.defaultKind`, invokes `herdr worktree create --branch <br> --base <base> --path <wt> --no-focus --trust-repository` when `--use-herdr-worktree` and `HERDR_ENV=1` (falling back to `git worktree add -b <br> <wt> <base>`), installs hooks/sandbox, records `worktree.init`, and prints structured JSON.

### 2.3 `branch_guard.py` Hardening (~328 LOC, Slice 1 `u07` Minor #4 + EGM `M-03`)
- Return structured violations (`ok: False`, CLI exit `1`) for:
  - `PLAN_NOT_FOUND` when `plan_path` is provided and does not exist (skipping `DEFAULT_IMMUTABLE_GLOBS` fallback),
  - `UNKNOWN_UNIT` when `unit_id` is not found in `plan["units"]`,
  - `DIRTY_WORKTREE` when `git status --porcelain --untracked-files=all` has modified/untracked files outside git-excluded `.orchestrator/` and `.evidence/`,
  - `READONLY_UNIT_MODIFIED` when `unit["mode"] == "readonly"` and either committed `changed` or dirty worktree files are non-empty,
  - `SYMLINK_ESCAPE` when any changed file in `worktree` is a symlink whose `os.path.realpath` escapes `worktreeRoot` or violates `ownedPaths`/`immutablePaths`.
- In `_collect_diff_entries`, reset `in_hunk = False` unconditionally on `diff --git `, parse `--- a/` / `+++ b/` only when `not in_hunk`, set `in_hunk = True` on `@@ `, and collect both `+` (`+++...`) and `-` (`---...`) lines inside hunks. Collapse duplicate slashes (`re.sub(r"/+", "/", ...)`) in `_normalize_rel_path`.

## MODIFIED — Unit `u03`: `interactive-architecture-guide` Security Hardening & Node `engines` Parity (`skills/interactive-architecture-guide/**`, `skills/repo-context/package.json`)

- **`parser.mjs` (~251 LOC, Slice 1 `u07` Minors #1–#2 + EGM `B-06`/`M-04`):**
  - Replace script/link regexes with `<script(?=[/\s>])((?:[^<>"']|"[^"]*"|'[^']*')*)>([\s\S]*?)<\/script(?=[/\s>])[^>]*>`, `<script(?=[/\s>])((?:[^<>"']|"[^"]*"|'[^']*')*)>`, and `<link(?=[/\s>])((?:[^<>"']|"[^"]*"|'[^']*')*)>` to guarantee linear `O(N)` scanning on both single and repeated unclosed tags and close HTML5 `<script/...>` differentials.
  - Reject raw `<!--` inside `#guide-data` alongside `</script`.
  - Implement macOS `/private/var`-safe `isInsideDir(baseDir, targetPath)`: canonicalize `realBase = fs.realpathSync(baseDir)`, walk up from `path.resolve(baseDir, targetPath)` to deepest existing ancestor (rejecting broken symlinks via `fs.lstatSync`), canonicalize ancestor with `fs.realpathSync`, re-append remaining segments, and verify `rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel))`.
  - Apply `isInsideDir(entryDir, ...)` in `loadMultiFileData` (scenario `entry.file`) and `readLocalModuleSources` (local `<script src>` after stripping `?`/`#` and filtering all URI schemes `/^[a-z][a-z0-9+.-]*:/i` and protocol-relative `/^\/\//`). Expose `localScriptErrors` on `snapshot`.
- **`rules.mjs` (~238 LOC):** Broaden external script/stylesheet URL checks to `/^(?:https?:)?\/\//i` in both `GDE-003` and `GDE-004`; surface `snapshot.localScriptErrors` in `GDE-003`/`GDE-004`; check `sf.error` before `!sf.exists` in `GDE-004`; enforce `isInsideDir(repoRoot, ...)` in `GDE-006`.
- **`templates/single-file-starter.html` (Slice 1 `u07` Minor #3 + EGM `M-04`):** Add `num(v)` finite-number coercion for SVG coordinates (`Array.isArray(pts)`/`Array.isArray(pt)` guarded), escape `'` as `&#39;` in `escapeHtml`, and guard `getTotalLength()` (`Number.isFinite(len) && len > 0`) inside `tick()`.
- **Node `engines` Parity (Slice 1 `u07` Nit #4):** Set `"engines": { "node": ">=20.0.0" }` in both `skills/interactive-architecture-guide/package.json` and `skills/repo-context/package.json`.

## ADDED — Unit `u04`: Native Herdr Plugin (`herdr-plugin.toml`) & 24-Harness `herdr-sdd-doctor` (`herdr-plugin.toml`, `plugin/**`, `tests/test_plugin_and_doctor.py`)

> Note: This section supersedes pre-Spike `data-contracts.md` §4 (`plugin_id` / `action_id`) until `u08` folds canonical docs.

- **`herdr-plugin.toml`** (Zero-Churn Option A from EGM `B-05` — omits `[[events]]`/`[[startup]]` to avoid global background subprocess forks on unrelated workspaces; 0 warnings under `herdr plugin link .`):
  - Top-level: `id = "herdr-sdd"`, `name = "Herdr SDD Stack"`, `version = "1.0.0"`, `description`, `min_herdr_version = "0.9.5"`, `platforms = ["linux", "macos"]`.
  - `[[actions]]` (`id`, `title`, `description`, `contexts`, `command` string array): `sdd:dashboard`, `sdd:verify-branch`, `sdd:jump-blocked`, `sdd:doctor`, `sdd:open-artifact`.
  - `[[panes]]` (`id`, `title`, `description`, `placement`, optional `width`/`height`, `command` string array): `sdd-dashboard` (`placement = "popup"`, `width = "88%"`, `height = "78%"`), `sdd-doctor` (`placement = "split"`).
  - `[[link_handlers]]`: `sdd-report` (`pattern = '\.orchestrator/report-[A-Za-z0-9_.-]+\.md'`, `action = "sdd:open-artifact"`), `sdd-change-pack` (`pattern = 'context/changes/[A-Za-z0-9_./-]+'`, `action = "sdd:open-artifact"`).
- **`plugin/herdr_sdd_plugin.py` (~200 LOC):** Resolves workspace CWD from `HERDR_PLUGIN_CONTEXT_JSON` (`focused_pane_cwd` -> `workspace_cwd` -> `os.getcwd()`), plugin root from `HERDR_PLUGIN_ROOT` (fallback `Path(__file__).resolve().parent.parent`), Herdr binary from `HERDR_BIN_PATH` (default `"herdr"`). Never uses `shell=True`. Subcommand contracts:
  - `dashboard` -> invokes `[herdr, "plugin", "pane", "open", "herdr-sdd.sdd-dashboard"]` (or falls back to `pane-dashboard` text output if `--no-herdr`/CLI).
  - `pane-dashboard` -> renders current workspace `.orchestrator/state.json` via `herdr_hud.sdd.render_sdd_dashboard` (or prints clean empty-state summary).
  - `verify-branch` -> reads workspace `.orchestrator/state.json` (`baseBranch`, `planPath`, active unit for CWD worktree) and invokes `orch-guard.py verify-branch`.
  - `jump-blocked` -> locates first `blocked`/`failed` unit `paneId` in `.orchestrator/state.json` (or `agent_status == "blocked"` in live `herdr api snapshot`) and calls `[herdr, "pane", "focus", pane_id]`.
  - `doctor` / `pane-doctor` -> invokes `plugin/doctor.py` (with `--json` when requested) / opens `herdr-sdd.sdd-doctor` split pane.
  - `open-artifact [path]` -> validates target (from arg or `HERDR_PLUGIN_CONTEXT_JSON.selection`) via `os.path.realpath` `commonpath == real_ws`, `os.path.isfile`, non-secret path, basename not starting with `-`/`+`, and displays bounded read-only content (first 400 lines) in Python.
- **`plugin/doctor.py` (~260 LOC) & executable `plugin/herdr-sdd-doctor`:**
  - Python `3.10` compatible TOML subset parser fallback alongside `try: import tomllib` (tested directly in `test_plugin_and_doctor.py`).
  - Checks runtime prereqs (`python3 >= 3.10`, `node >= 20`, `git`, `herdr >= 0.9.5` Protocol 22, `herdr-hud`, `egm` plugin, OS sandbox via functional `bwrap`/`sandbox-exec` probe, WSL `/mnt/*` hazard, `herdr plugin list` for `herdr-sdd` with `warnings == []`).
  - Checks all **24 Herdr-supported harnesses** (`pi, claude, codex, gemini, cursor, devin, agy, cline, omp, mastracode, opencode, copilot, kimi, kiro, droid, amp, grok, hermes, kilo, qodercli, qwen, letta, maki, muse`): binary detection (ignoring WSL `/mnt/*`; `cursor` checks `cursor-agent` and rejects IDE `--merge`), 9 skill-root symlinks (`agy` -> `$HOME/.gemini/config/skills`), 18 `herdr integration status` targets (`agy` -> `antigravity-cli`; 6 kinds `gemini, cline, kiro, amp, maki, muse` report `"n/a"`), and frozen 4-tier safety classification:
    - `agy`, `claude` -> `"hook+sandbox"` if OS sandbox available else `"hook-only"`,
    - `copilot` -> `"hook-only"`,
    - `codex` -> `"sandbox-only"` if OS sandbox available else `"post-hoc-only"`,
    - all other 20 kinds -> `"post-hoc-only"`.
  - JSON schema (`--json`): top-level keys `ok`, `platform`, `prereqs`, `sandbox`, `plugin`, `harnesses`, `integrations`, `warnings`.
  - `--fix-integrations` upgrades **outdated** integrations for installed native binaries only (`--install-missing` opts into installing missing integrations for installed binaries).

## MODIFIED — Unit `u05`: `SKILL.md` `< 24 KB` Split, `install.sh` Upgrade, CI, Parity & Docs

- Split `skills/herdr-orchestrate/SKILL.md` (39.8 KB) to **`< 21,000` total bytes** by extracting verbose tables/templates into `skills/herdr-orchestrate/references/{model-routing-and-subagents.md,safety-hooks-and-worktrees.md,phase-playbooks.md}`, documenting `init-worktree`, `record-event`, `rebuild-state`, and OS sandbox flags.
- Update `install.sh` (`<= 315` LOC, POSIX + `BASE_TOOLS` safe — no `awk`/`sed`/`cut`/`jq`):
  - Store `$HOME`-relative suffixes in `HARNESS_SKILL_MAP` (Slice 1 `u07` Nit #2), prepending `"$HOME/"` in both `harness_skill_dirs()` and `do_uninstall()`.
  - Extend `fix_bin_permissions()` for `plugin/herdr-sdd-doctor`; symlink `$HOME/.local/bin/herdr-sdd-doctor` (and unlink in `do_uninstall()`).
  - Add `--no-plugin` option decoupled from `--no-sidebar`: when `herdr` server is running and `--no-plugin` is unset, run `herdr plugin link "$REPO_DIR"` (and `herdr plugin unlink herdr-sdd` in `--uninstall`). Delegate outdated integration upgrades to `"$py_bin" "$REPO_DIR/plugin/doctor.py" --fix-integrations`.
- Update `tests/test_skill_frontmatter.py`: add `herdr-plugin.toml` (`"1.0.0"`, Python `3.10`-safe TOML reader) for 10-source version parity and assert `len(skill_md.read_bytes()) < 24_000` across all 4 skills.
- Update `.gitattributes` (`plugin/herdr-sdd-doctor text eol=lf`, `*.toml text eol=lf`), `tests/test_install.py`, `.github/workflows/ci.yml` (add `plugin` to `ruff`, CLI `--help` + `doctor.py --json` smoke check, and `G2-loc` check), `README.md`, `skills/herdr-orchestrate/README.md`, and Russian `docs/herdr-sdd-guide.md`.

## Alternatives Considered

| Decision | Selected Approach | Rejected Alternative | Rationale |
|---|---|---|---|
| `PreToolUse` dialect & `readonly` shell containment (`B-01`) | Explicit `--dialect {agy,claude,copilot}` + shared-dir policy + OS sandbox & `branch_guard` dirty-worktree checks | `--dialect auto` + regex shell-write blocker in `readonly` | `agy` fails open on exit 2 while `claude`/`copilot` fail open on exit 0; explicit dialect eliminates fail-open ambiguity and avoids deadlocking `u06` QA test commands. |
| `herdr-plugin.toml` `[[events]]`/`[[startup]]` (`B-05`) | Omit global `[[events]]`/`[[startup]]` in Slice 2 (ship 5 actions, 2 panes, 2 link_handlers) | Register `pane.agent_status_changed` event hook | Global `[[events]]` fork a Python subprocess on every pane event across all workspaces, contradicting Slice 2's `< 5` fork goal. |
| `events.jsonl` replay (`M-01`) | Lossless 2-primitive (`snapshot` + `statePatch`/`unitPatch`) materializer with `lastEventSeq` | Full domain-event CQRS reducer per field | Preserves unmodeled Lead runtime fields (`hud`, `sleepGuard`, `ownedTabs`) in `< 100` LOC without data loss. |

## Risks, Constraints & Mitigations

| Risk / Constraint | Impact | Mitigation |
|---|---|---|
| Ubuntu 24.04+ AppArmor disables unprivileged `bwrap` userns | `shutil.which("bwrap")` gives false positive; sandboxed worker fails at launch | Run live `bwrap --ro-bind / / --dev /dev --proc /proc /bin/true` probe in `safety_hooks.py` and `doctor.py`; degrade cleanly to `hook-only` with warning. |
| Linked git worktree `.git` points to `<git-common-dir>` outside `worktreeRoot` | Workspace-only sandbox blocks `git commit` inside worktree | Document/surface `gitCommonDir` in `init-worktree` output and `safety-hooks-and-worktrees.md`; allow `--no-sandbox` fallback logged to `decisions.md`. |
| Python `3.10` CI lacks `tomllib` | `ModuleNotFoundError` in `u04`/`u05` CI legs | Ship stdlib TOML subset fallback parser alongside `try: import tomllib` and test fallback directly on all Python versions. |
| `<= 350` LOC & `allowLintSuppressions: false` | Late refactors or `verify-branch` rejection | Split `herdr-hud` into `socket_client.py` + `event_stream.py` + `watchdog_filters.py`; place imports at top of file (no `# noqa: E402`). |
