---
id: changes/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/spec
title: "Slice 4 Delta Specification: MCP Platform, MCP Apps & Visual 2.0"
kind: change
status: archived
owns:
  - slice-4-spec
touches_canonical:
  - index
  - overview/vision
  - overview/glossary
  - plan/roadmap
  - architecture/stack-decision
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - discussion/open-questions
code_refs:
  - context/architecture/architecture.md
  - context/architecture/data-contracts.md
  - context/architecture/guardrails-and-nfr.md
  - context/architecture/conventions.md
  - skills/interactive-architecture-guide/scripts/lib/parser.mjs
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/repo-context/scripts/lib/rules-plan.mjs
  - plugin/doctor.py
  - plugin/harness_audit.py
  - install.sh
  - .github/workflows/ci.yml
  - tests/test_skill_frontmatter.py
updated_at: "2026-12-20"
verified_commit: "1ab5429"
---

# Slice 4 Delta Specification

[<- Slice 4 README](README.md) | [Acceptance Gates](gates.md) | [Executable Plan](plan.json)

> All production Python (`3.10+` stdlib) and Node.js (`20+` ESM) modules MUST preserve **zero external runtime dependencies**, keep every non-test source file `<= 350` LOC (`<= 249` lines under `skills/repo-context/scripts/**`), pass `ruff check --isolated --target-version py310`, and maintain `"1.0.0"` throughout Wave 1 until Wave 2 (`u05`) performs the atomic `"2.0.0"` release bump across all 13 version sources.

## ADDED — Unit `u01`: Thin Local MCP Server (`mcp_server/` — `herdr-sdd-mcp`)

### 1.1 Entrypoint & Dual Local Transports (`mcp_server/__init__.py`, `mcp_server/herdr-sdd-mcp`, `mcp_server/herdr_sdd_mcp.py`, `<= 350` LOC each)
- `mcp_server/__init__.py` defines `__version__ = "1.0.0"` (bumped atomically to `"2.0.0"` by `u05`; package named `mcp_server/` to avoid shadowing PyPI `mcp`).
- `mcp_server/herdr-sdd-mcp` is an executable LF Python launcher (`#!/usr/bin/env python3`, matching `plugin/herdr-sdd-doctor`, ruff `py310`-clean) that resolves `Path(__file__).resolve().parent.parent`, prepends it to `sys.path`, and calls `mcp_server.herdr_sdd_mcp.main()`. `mcp_server/herdr_sdd_mcp.py` also prepends `REPO_ROOT` to `sys.path` when invoked directly as `python3 mcp_server/herdr_sdd_mcp.py`.
- CLI supports `--transport {stdio,http}` (default `stdio`), `--host` (default `127.0.0.1`; MUST reject any host other than `127.0.0.1` with `ValueError` / exit `2`), `--port` (default `0` for ephemeral), `--repo` (default `.`), `--session-dir` (optional HUD session dir), `--version`, and `--help`.
- **Stdio transport:** reads bounded single-line JSON-RPC 2.0 frames (`<= 2_097_152` bytes via `readline(MAX_BYTES + 1)`, draining overflow lines and emitting JSON-RPC `-32600` Invalid Request without stream desync), writes flushed single-line JSON-RPC responses to `stdout` (logs strictly to `stderr`).
- **Loopback Streamable HTTP transport (`127.0.0.1` only):** stdlib `ThreadingHTTPServer` (`daemon_threads=True`, `request_queue_size=16`, handler `timeout=5.0`, bounded `threading.Semaphore(16)` returning `503` on saturation) serving `/mcp`:
  - **Host/Origin/CSRF/DoS guards:** exact single-header ASCII `Host` (`^(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?\Z`, port `1..65535`, `403` on missing/duplicate/mismatch); `Origin` is **optional when absent** (non-browser clients like `curl`/`urllib`) and **strictly validated when present** (`^https?://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?\Z`, `403` on `null`, duplicate, or `localhost.evil.com`), with zero permissive CORS headers; `POST /mcp` requires `Content-Type` media type `application/json` (case-insensitive, parameters allowed; `415` otherwise — blocking cross-port browser simple-request CSRF); rejects any `Transfer-Encoding` (`400`); requires single numeric `Content-Length` `0 <= n <= 2_097_152` (`411`/`413`); rejects `NaN`/`Infinity`/deep recursion/malformed JSON (`400`).
  - **Session tracking:** `initialize` generates `secrets.token_hex(16)` `Mcp-Session-Id` (capped at `MAX_SESSIONS = 64` with oldest eviction) and returns `Mcp-Session-Id` + `MCP-Protocol-Version` headers. Subsequent non-`initialize` `POST /mcp` requests require a valid active `Mcp-Session-Id` (`400` if missing, `404` if unknown/deleted); `DELETE /mcp` terminates an active session (`200`) or returns `404` if missing/unknown. Notifications (no `id`) return `202` empty body; unsupported paths/methods return `404`/`405`.

### 1.2 Protocol Engine, Durable MCP Tasks & Elicitation (`mcp_server/protocol.py`, `mcp_server/tasks.py`, `<= 350` LOC each)
- Negotiates MCP protocol versions (`"2025-11-25"`, `"2025-06-18"`, `"2026-07-28"`; echoes client version if supported, otherwise responds with server default `"2025-11-25"` per MCP spec).
- Advertises capabilities: `tools: { listChanged: false }`, `resources: { subscribe: false, listChanged: false }`, `tasks: { list: {}, cancel: {}, requests: { tools: { call: {} } } }`, `extensions: { "io.modelcontextprotocol/ui": { "mimeTypes": ["text/html;profile=mcp-app"] }, "io.modelcontextprotocol/tasks": {} }`.
- Handles `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/read`, `tasks/get`, `tasks/result`, `tasks/list`, `tasks/cancel`, and `tasks/update`.
- **Durable MCP Tasks (`mcp_server/tasks.py`):** thread-safe `TaskManager` (`threading.Lock`, `MAX_TASKS = 256` with oldest terminal eviction, bounded executor, `pollInterval: 250` ms, status `working | input_required | completed | failed | cancelled`):
  - `tasks/get` returns task status/metadata plus inline `result` (or `error` / `elicitation` payload when `input_required`) per 2026 `io.modelcontextprotocol/tasks` consolidation; `tasks/result` waits up to bounded timeout and returns `CallToolResult` (`2025-11-25` compatibility); `tasks/list` returns tracked tasks; `tasks/cancel` cancels non-terminal tasks; `tasks/update` accepts client elicitation response (both `{action, content}` and `{elicitationResponse: {action, content}}` / `{response: {action, content}}`), validates strictly against `requestedSchema` (rejecting `bool` for numbers and non-finite `NaN`/`Infinity`), and transitions to `completed` (or `cancelled` on decline/cancel).

### 1.3 Thin Tool Facade & Modular MCP Apps UI (`mcp_server/tools.py`, `mcp_server/ui_apps.py`, `mcp_server/ui_hud.py`, `mcp_server/ui_guide.py`, `<= 350` LOC each)
- **Zero-duplication tools (`mcp_server/tools.py`):** every file path argument resolves via `realpath` containment inside `--repo` (rejecting `..`, symlinks escaping repo, NUL bytes, leading `-`, `> 5 MiB` files); subprocesses use explicit `argv` arrays (`shell=False`, bounded timeouts):
  1. `sdd_validate_context`: wraps `skills/repo-context/scripts/validate-context.mjs` (`mode`, `strict`, `noGitDrift`).
  2. `sdd_validate_guide`: wraps `skills/interactive-architecture-guide/scripts/validate-guide.mjs` (`entry`, `mode`, `lang`, `strict`).
  3. `sdd_doctor`: wraps `plugin/doctor.py --json`.
  4. `sdd_verify_branch`: wraps `skills/herdr-orchestrate/scripts/orch-guard.py verify-branch` (`base`, `unit`, optional `worktree`, `plan`, `vcsMode`). Validates IDs via `_safe_id`; when `worktree` is outside `--repo`, allows it ONLY if its `git rev-parse --git-common-dir` matches `--repo`'s common `.git` dir (supporting sibling linked worktrees while blocking arbitrary filesystem probing).
  5. `sdd_hud_dashboard`: reads `.orchestrator/state.json`, active `plan.json`, and optional `<session_dir>/finops.json` (read-only); declares `_meta: { "ui": { "resourceUri": "ui://herdr-sdd/hud-dashboard" } }`.
  6. `sdd_architecture_guide`: safely extracts `<script type="application/json" id="guide-data">` from a repo-contained HTML file via static regex + `JSON.parse()` (zero code execution); declares `_meta: { "ui": { "resourceUri": "ui://herdr-sdd/architecture-guide" } }`.
  7. `sdd_request_approval`: §7 **MCP Elicitation** (`actionKind`: `git_push | budget_override_usd | global_op_rollback | deploy_prod`, `summary`, optional `proposedBudgetUsd`). Builds `elicitation/create` `mode: "form"` payload (`message` + flat primitive `requestedSchema`: `approved: boolean`, `rationale: string`, optional `budgetLimitUsd: number`). Never blocks `stdin` synchronously unless client negotiated `capabilities.elicitation` AND an interactive elicitation callback is present; otherwise returns a durable `input_required` task resumable via `tasks/update`.
- **Modular MCP Apps (`ui_apps.py` + `ui_hud.py` + `ui_guide.py`):** serve `ui://herdr-sdd/hud-dashboard` and `ui://herdr-sdd/architecture-guide` (`mimeType: "text/html;profile=mcp-app"`, `_meta: { "ui": { "csp": { "connectDomains": [], "resourceDomains": [] } } }`, zero external URLs/CDNs, safe `textContent`/DOM rendering with zero unescaped `innerHTML`). Both apps speak the complete `postMessage` JSON-RPC bridge verifying `event.source === window.parent`: send `ui/initialize`, send `ui/notifications/initialized` right after initialize reply, handle `ui/notifications/tool-result` & `ui/notifications/host-context-changed`, and support `ui/notifications/size-changed` + `tools/call` refresh.

## ADDED — Unit `u02`: Visual 2.0 Compile-Time Architecture Layout (`skills/interactive-architecture-guide/`)

- **Close Slice 3 Nit `N-03` (`scripts/lib/parser.mjs`, `<= 350` LOC):** In `readLocalModuleSources`, trim after stripping query/hash (`const cleanSrc = s.src.trim().split(/[?#]/)[0].trim();`) and when `s.src.trim()` is non-empty (or `s.src` is whitespace-only) and `cleanSrc` is empty, push `{ src: s.src, error: 'invalid local script path' }` into `errors`.
- **Zero-Dep Model Parsers (`scripts/lib/model-parsers.mjs`, `<= 350` LOC):** Parse D2 subset (`.d2`, supporting nested containers `vpc: "VPC" { ... }`, explicit nodes, dotted qualified paths `vpc.api -> vpc.db: "SQL"`, and comments), LikeC4 subset (`.c4`/`.likec4`), and native JSON graph DSL (`.json`) into `{ title, lang, groups[], nodes[], edges[], scenarios[] }`. Fail closed on unclosed braces, duplicate/invalid IDs (`^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`), dangling edge endpoints, or oversized inputs (`> 512 KB` / `> 200` nodes).
- **Deterministic Orthogonal Layout & Optional Compile-Time `ELK.js` Adapter (`scripts/lib/layout-engine.mjs`, `<= 350` LOC):**
  - `engine: "builtin"` (zero external deps): cycle-breaking topological layering, barycenter crossing reduction, nested group bounding-box packing, collision-free node coordinates (`nodeWidth >= 156`, `nodeHeight >= 104`, `nodeGap >= 48`, `layerGap >= 96`), and rounded orthogonal SVG edge polylines — guaranteed zero overlapping node bounding boxes.
  - `engine: "elk" | "auto"`: dynamically imports `elkjs/lib/elk.bundled.js` via `pathToFileURL` ONLY when `--elk-module` / `HERDR_ELK_MODULE` or external `node_modules/elkjs` is available (never bundled into core deps or generated HTML). Uses `elk.hierarchyHandling: "INCLUDE_CHILDREN"`, recursively accumulates `(absX, absY)` down group ancestry trees for all nested groups/nodes, and translates every ELK edge section (`startPoint`, `bendPoints`, `endPoint`) by the true **Lowest Common Ancestor (LCA)** container offset of `(source, target)`. `"auto"` falls back cleanly to `"builtin"`; `"elk"` fails closed with actionable error when unavailable.
- **Single-File Guide Compiler (`scripts/layout-guide.mjs`, `<= 350` LOC):** Executable Node 20+ ESM CLI (`--input`, `--format {auto,d2,likec4,json}`, `--engine {auto,builtin,elk}`, `--elk-module`, `--direction {RIGHT,DOWN}`, `--lang` default `en`, `--out`, `--emit-json`, `--help`). Emits a self-contained single-file HTML guide (`< 220 KB`, `<html lang="<lang>">`, `<script type="application/json" id="guide-data">` with `<` escaped as `\u003c` so raw `</script` and `<!--` never appear, inline SVG `<defs>` with valid `#icon-*` fallback symbols, SVG `<text font-size>=12`, synthesized layer-grouped walkthrough scenario `<= 35` steps with non-path descriptive code labels when scenarios are omitted, Light/Dark theme, `prefers-reduced-motion`, zero external URLs) passing `validate-guide.mjs --strict` offline on `file://`.
- Add `scripts/layout-guide.test.mjs` and expand `scripts/validate-guide.test.mjs` (`N-03`, D2/LikeC4/JSON parsers, 16-node multi-group zero-overlap invariant, nested-group ELK LCA translation test, and generated single-file HTML validated by `validate-guide.mjs --strict`).

## ADDED / MODIFIED — Unit `u03`: Remote Workers (`herdr --machine`) in `herdr-orchestrate` & `herdr-hud`

- **Remote Machine Planner (`skills/herdr-orchestrate/scripts/remote_machine.py`, `<= 350` LOC):**
  - Strict machine label regex `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` (alphanumeric lead; rejects leading `-`, leading `.`, spaces, control chars, shell metacharacters).
  - Strict `remoteCwd` regex `^(?:~/|[A-Za-z0-9_])[A-Za-z0-9_./-]{0,255}$` rejecting `..` path segments, NUL/control chars, shell metacharacters (`$`, `;`, `|`, `&`, `` ` ``), and machine-local / harness-config prefixes (absolute OS user home roots, drive letters, and user dot-config dirs under `~/`).
  - `probe_machines(runner=...)`: parses `herdr machine list --json` and `herdr machine status --json` (handling `[]`, dicts with `label`/`name`/`id`, `enabled`, `status`/`reachable`/`connected`, and non-zero exits cleanly).
  - `build_remote_herdr_argv(machine, subcommand_args)`: enforces a **strict API-subcommand allowlist** (`frozenset({"workspace", "tab", "pane", "agent", "worktree", "api"})`), rejecting unknown/local-only subcommands AND any leading-`-` option in `subcommand_args[0]` (`--machine`, `--remote`, `--session`, etc.).
  - `plan_remote_placement(unit, machines, base_branch)`: verifies target machine is saved, enabled, and reachable (emitting structured `ready: false` reasons otherwise), returning exact dry-run `herdr --machine <m> ...` argv sequence without remote execution.
  - Registers `orch-guard.py probe-machines [--json]` and `orch-guard.py remote-plan --plan <path> --unit <id> [--machine <label>] [--dry-run] [--json]`.
- **`orch-guard.py` (`<= 350` LOC):** hydrates optional unit `machine` and `remoteCwd` into `state.json` and delegates remote subcommands to `remote_machine.py`; update `tests/test_orch_guard.py` CLI help smoke test to include `probe-machines` and `remote-plan`.
- **`herdr-hud` (`sdd.py` & `finops_view.py`, `<= 350` LOC each):** render sanitized `@<machine>` badge (`sanitize_label(..., max_len=20)`) on remote SDD unit rows AND skip local-pane `stale` marking when `unit.machine` is set (preventing false `stale` flips since remote pane IDs live on the remote Herdr server).
- Add `skills/herdr-orchestrate/tests/test_remote_machine.py` and expand `skills/herdr-hud/tests/test_watchdog_and_sdd.py`.

## MODIFIED — Unit `u04`: `repo-context` Remote Schema & `plugin/doctor.py` MCP/Machine Readiness

- **`skills/repo-context/` (`<= 249` lines per non-test `.mjs`, zero `switch`/`else if`/`let = bool`):**
  - Add optional unit `"machine"` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`) and `"remoteCwd"` (`^(?:~/|[A-Za-z0-9_])[A-Za-z0-9_./-]{0,255}$`, no `..` segments or machine-local prefixes) to `schemas/change-plan.schema.json` and `scripts/lib/rules-plan.mjs`; add adversarial tests in `scripts/validate-context.test.mjs`.
- **`plugin/harness_audit.py` & `plugin/doctor.py` (`<= 350` LOC each):**
  - Implement `audit_mcp_and_machines(repo_root, ...)` in `plugin/harness_audit.py`: populates `prereqs.mcp` (`{"ok": True, "optional": True, "available": bool(script_exists and bind_ok), "bindHost": "127.0.0.1", "entrypoint": "mcp_server/herdr_sdd_mcp.py"}` — optional so parallel Wave 1 & out-of-repo runs never fail-false, while accurately reflecting `available: True` once `u01` lands!) and top-level `machines` (`{"savedCount": int, "reachableCount": int, "items": [...]}` parsed from `herdr machine list/status --json`).
  - Wire into `plugin/doctor.py` (`<= 346` LOC, keeping top-level `report["ok"]` gated on core prereqs `python3`, `node`, `git`, `herdr`) and add tests in `tests/test_plugin_and_doctor.py`.

## MODIFIED — Unit `u05`: Atomic `v2.0.0` Release Bump, Cross-Harness MCP Config, `install.sh`, CI & Docs Sync

- **Atomic `v2.0.0` Bump Across All 13 Version Sources:** bump `plugin.json`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, `herdr-plugin.toml`, `skills/herdr-hud/src/herdr_hud/__init__.py`, `mcp_server/__init__.py`, `skills/repo-context/package.json`, `skills/interactive-architecture-guide/package.json`, and all 4 `skills/*/SKILL.md` (`metadata.version`) from `"1.0.0"` to `"2.0.0"`. Update version assertions in `tests/test_skill_frontmatter.py` (13 sources), `tests/test_plugin_and_doctor.py`, `skills/herdr-hud/tests/test_cli_help.py`, `skills/repo-context/scripts/validate-context.test.mjs`, and `skills/interactive-architecture-guide/scripts/validate-guide.test.mjs`, and update `skills/interactive-architecture-guide/package.json` `"test"` script to run both `validate-guide.test.mjs` and `layout-guide.test.mjs`.
- **Zero-Warning Cross-Harness MCP Registration:**
  - Add root `mcp_config.json` using `${PLUGIN_ROOT}/mcp_server/herdr_sdd_mcp.py` (Antigravity `mcpServers: 1`, 0 warnings).
  - Add inline `"mcpServers": {"herdr-sdd": {"command": "python3", "args": ["${CLAUDE_PLUGIN_ROOT}/mcp_server/herdr_sdd_mcp.py"]}}` inside `.claude-plugin/plugin.json` (zero relative-path ambiguity, zero `agy` warnings).
  - Add release-readiness assertions in `tests/test_skill_frontmatter.py` validating all 13 `"2.0.0"` sources, `mcp_config.json`, `.claude-plugin/plugin.json` `mcpServers`, `LICENSE`, `assets/icon.svg`, and `< 24,000` B `SKILL.md` limits.
- **`install.sh` (`<= 350` LOC) & `tests/test_install.py`:** include `mcp_server/herdr-sdd-mcp` in the executable CRLF-strip/`chmod +x` loop, symlink `$HOME/.local/bin/herdr-sdd-mcp` (preserving real files, unlinking on `--uninstall`), and verify in `test_install.py`.
- **`.github/workflows/ci.yml`:** rename `(G3-loc)` -> `(G4-loc)` (adding `mcp_server/herdr-sdd-mcp`), add `mcp_server mcp_server/herdr-sdd-mcp` to `ruff --isolated --target-version py310`, add CLI smoke checks (`mcp_server/herdr-sdd-mcp --help`, `node skills/interactive-architecture-guide/scripts/layout-guide.mjs --help`, `orch-guard.py probe-machines --help`, `orch-guard.py remote-plan --help`), and run `node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs skills/interactive-architecture-guide/scripts/layout-guide.test.mjs`.
- **Docs & Playbooks Sync:** update all 4 `skills/*/{SKILL.md,README.md}` (keeping EVERY `SKILL.md < 24,000` B AND `skills/repo-context/SKILL.md <= 219` lines!), `skills/herdr-orchestrate/references/*.md`, `README.md` (English), and `docs/herdr-sdd-guide.md` (Russian) with all Slice 4 (`v2.0.0`) features.

## REMOVED
- None (100% backward-compatible with Slices 1–3).

## Alternatives Considered

| Decision | Selected Approach | Rejected Alternative | Rationale |
|---|---|---|---|
| MCP package & launcher (`u01`) | `mcp_server/` Python package + `mcp_server/herdr-sdd-mcp` Python launcher | `mcp/` package + POSIX shell shim | Prevents PyPI `mcp` import shadowing and keeps `ruff --target-version py310` & macOS symlink resolution clean. |
| Streamable HTTP CSRF & session safety (`u01`) | Mandatory `Content-Type: application/json` (`415`), optional-when-absent strict `Origin` (`403`), mandatory post-init `Mcp-Session-Id` (`MAX_SESSIONS=64`) | Optional `Content-Type` / mandatory `Origin` / optional `Mcp-Session-Id` | Blocks cross-port browser simple-request CSRF while keeping `curl`/SDK clients working cleanly. |
| Remote command validation (`u03`) | Strict API subcommand allowlist (`workspace`, `tab`, `pane`, `agent`, `worktree`, `api`) + `~/...` portable `remoteCwd` | Subcommand denylist + `$HOME` strings | Prevents flag/subcommand injection and non-shell `$HOME` literal failures. |
| Claude MCP manifest (`u05`) | Inline `mcpServers` in `.claude-plugin/plugin.json` + root `mcp_config.json` | Root `.mcp.json` or `./.mcp.json` relative ambiguity | Eliminates `agy plugin validate` warnings and Claude plugin-root relative path bugs. |
