# Herdr SDD Stack (`v2.0.0`)

Spec-Driven SDLC orchestration, Zero-LLM live generative Top HUD over Protocol 22 Unix sockets, local `127.0.0.1` OTLP FinOps collector & budget circuit breaker, cross-provider `429` failover, pluggable Git / Jujutsu (`jj`) workspaces, remote SSH workers (`herdr --machine`), thin local MCP server (`herdr-sdd-mcp`) with durable MCP Tasks, §7 Elicitation & offline MCP Apps, Visual 2.0 compile-time D2/LikeC4/ELK architecture layout (`layout-guide.mjs`), native Herdr `0.9.5+` plugin + 24-harness doctor, Safety 2.0 `PreToolUse` hooks & OS sandboxing, and multi-backend repository context compiler for [Herdr `0.9.5+`](https://herdr.dev).

Works across **macOS**, **WSL** (Linux inside Windows Subsystem for Linux), and **native Linux** — compatible with **Claude Code**, **Antigravity (`agy`)**, **OpenAI Codex CLI**, **GitHub Copilot CLI**, and all **24 Herdr-supported harnesses** (`install.sh` auto-links 9 skill roots; `herdr-sdd-doctor` audits all 24 harnesses and 18 Herdr integrations).

> **Полное практическое руководство на русском:** [`docs/herdr-sdd-guide.md`](docs/herdr-sdd-guide.md)

---

## How the Stack Fits Together

```text
repo-context (Intent, Interop & Semantic Drift Compiler)
  AGENTS.md + context/ + changes/<slug>/{spec.md, gates.md, plan.json}
  └─ validate-context.mjs (CTX-001..CTX-017: OpenSpec/Spec Kit/Kiro/Beads interop, plan DAG/budget/VCS/remote machine, git drift)
         │
         ▼
herdr-orchestrate (Team Lead & Delivery Manager + Safety 2.0 + Pluggable Git/jj VCS + Remote SSH Workers)
  orch-guard.py hydrate -> init-worktree (--vcs-mode auto|git|jj, PreToolUse + .jj guards + OS sandbox)
  └─ probe-machines / remote-plan (--dry-run herdr --machine) -> resolve-models (--blocked-kind) -> vcs-rollback -> verify-branch -> fold
         │
         ▼
herdr-hud (Zero-LLM Live Visualizer, Local OTLP FinOps Collector & Watchdog @ 1 Hz / $0 tokens)
  Protocol 22 herdr.sock (--transport auto|socket|subprocess) + herdr-hud otlp (127.0.0.1 finops.json + redacted traces)
  └─ herdr-hud watch (⚠ BUDGET breaker + budget_override_usd, 429 quota_failover, @<machine> remote non-stale badges)
         │
         ▼
Thin Local MCP Server (herdr-sdd-mcp), Native Herdr Plugin (herdr-plugin.toml) & herdr-sdd-doctor
  stdio + 127.0.0.1 Streamable HTTP (/mcp): 7 tools, durable MCP Tasks, §7 Elicitation, offline MCP Apps (hud-dashboard, architecture-guide)
  └─ 5 Herdr palette actions, 2 panes, 2 link handlers + herdr-sdd-doctor (24 harnesses, bwrap/Seatbelt, jj, OTLP, MCP & machines)
         │
         ▼
interactive-architecture-guide (Visual 2.0 Compile-Time Layout & Post-Build Walkthrough)
  layout-guide.mjs (D2/LikeC4/JSON -> builtin orthogonal or optional ELK.js LCA) -> offline guide/index.html verified by validate-guide.mjs (GDE-001..GDE-006)
```

---

## Included Skills, Local MCP Server & Native Plugin

| Component | Docs | Description |
| --- | --- | --- |
| **herdr-hud** | [README](skills/herdr-hud/README.md) · [SKILL](skills/herdr-hud/SKILL.md) | Pure HUD visualizer, local FinOps collector & CLI (`bin/herdr-hud` + zero-dep Python 3.10+ runtime): Protocol 22 `herdr.sock` transport (`--transport auto\|socket\|subprocess` with subprocess fallback) + `HerdrEventStream`, adaptive Top Horizontal Generative HUD (`render.py` / `full_render.py`, interactive keys `1-4`/`Tab`/`h`/`j`/`k`), sanitized remote `@<machine>` badges (skipping local `stale` flips), loopback-only `herdr-hud otlp` FinOps collector (`finops.json`, PII-redacted `0o600` `otel-traces.jsonl`, `$X.XX/$Y.YY` & `⚠ BUDGET` / `↻ FAILOVER` header badges, `budget_override_usd`), Native Sidebar telemetry, and `herdr-hud watch` (budget breaker, worker `429` `quota_failover` busy-Lead retry, 3-state diff filter). |
| **herdr-orchestrate** | [README](skills/herdr-orchestrate/README.md) · [SKILL](skills/herdr-orchestrate/SKILL.md) | Team Lead & Delivery Manager scaling from ~15-minute `Tier S` tasks to multi-day `Tier L` marathons across real Herdr tabs/workspaces: pluggable Git / Jujutsu (`jj`) `VcsAdapter` (`--vcs-mode auto\|git\|jj`, `vcs-rollback` isolated & `--global-op`), remote SSH workers (`herdr --machine`, `unit.machine` & `unit.remoteCwd`, `probe-machines` / `remote-plan --dry-run` with strict subcommand allowlist), cross-provider `429` failover (`fallbackKinds`, `--blocked-kind`, cumulative `blockedKinds[]`, `unit.failover`), Safety 2.0 `PreToolUse` dialect hooks (`agy`/`claude`/`copilot`, `.jj/**` & `jj` shell guards) + live OS sandboxing (`bwrap`/`sandbox-exec`), flock-safe `events.jsonl`, autonomous `repo-context`, cross-tab `egm` spec reviews, hardened Refinery `verify-branch`, and episodic Lead shifts (`SKILL.md < 24 KB` with modular `references/`). |
| **repo-context** | [README](skills/repo-context/README.md) · [SKILL](skills/repo-context/SKILL.md) | Full lifecycle management of repository engineering context (`AGENTS.md` + `context/`): `init`, `bootstrap`, `explore`, `change` packs + `plan.json` (`budgetUsd`, `fallbackKinds`, `vcsMode`, remote `machine` & `remoteCwd`), `verify`, `fold`, `audit` (`CTX-001`..`CTX-017`), multi-backend SDD interop (`openspec`, `spec-kit`, `kiro`, `beads` via `CTX-015`), and git-aware semantic drift (`CTX-017` + `--no-git-drift`) (zero-dep Node.js 20+). |
| **interactive-architecture-guide** | [README](skills/interactive-architecture-guide/README.md) · [SKILL](skills/interactive-architecture-guide/SKILL.md) | Interactive animated SVG architecture guides + **Visual 2.0** compile-time layout compiler (`layout-guide.mjs`: D2 `.d2` / LikeC4 `.c4` / JSON `.json` -> zero-dep `builtin` orthogonal engine or optional external `ELK.js` with recursive LCA edge translation -> offline single-file HTML passing `validate-guide.mjs --strict`), ReDoS-hardened cursor-loop parser, entity-decoding URI/external-script guards, symlink-safe containment, and SVG coercion guards (`GDE-001`..`GDE-006`). |
| **Local MCP Server & MCP Apps (`herdr-sdd-mcp`)** | [`mcp_server/`](mcp_server/herdr_sdd_mcp.py) · [`mcp_config.json`](mcp_config.json) | Zero-dependency Python `3.10+` thin MCP facade (`stdio` + loopback `127.0.0.1` Streamable HTTP `/mcp` with SSRF/CSRF/DoS/session guards) exposing 7 tools (`sdd_validate_context`, `sdd_validate_guide`, `sdd_doctor`, `sdd_verify_branch`, `sdd_hud_dashboard`, `sdd_architecture_guide`, `sdd_request_approval`), durable MCP Tasks (`io.modelcontextprotocol/tasks`), §7 MCP Elicitation (`mode: "form"` -> `input_required` resumable via `tasks/update`), and two offline MCP Apps (`ui://herdr-sdd/hud-dashboard`, `ui://herdr-sdd/architecture-guide`) registered in `mcp_config.json` and `.claude-plugin/plugin.json`. |
| **Native Herdr Plugin & Doctor** | [`herdr-plugin.toml`](herdr-plugin.toml) · [`plugin/doctor.py`](plugin/doctor.py) | Zero-churn Herdr `0.9.5+` plugin (`id = "herdr-sdd"`, `v2.0.0`) exposing 5 palette actions, 2 panes (`sdd-dashboard` popup, `sdd-doctor` split), and 2 clickable artifact link handlers (`.orchestrator/report-*.md`, `context/changes/...`), plus `herdr-sdd-doctor` 24-harness, sandbox, optional `jj`, local OTLP `127.0.0.1:0`, optional MCP server (`prereqs.mcp`), and saved remote SSH `machines` diagnostics. |

---

## Prerequisites

- **OS:** macOS, WSL (run inside your WSL Linux distro — not PowerShell/Git Bash), or native Linux.
- **[Herdr `0.9.5+`](https://herdr.dev)** (Protocol `>= 22`):
  ```bash
  curl -fsSL https://herdr.dev/install.sh | sh
  ```
- **Runtime tools:** `python3 >= 3.10`, `node >= 20`, `git` (zero external `pip` or `npm` packages required; optional Jujutsu `jj` for `jj` workspaces, and optional `bubblewrap`/`bwrap` on Linux/WSL or `/usr/bin/sandbox-exec` on macOS for OS sandboxing).
- **Required for `Tier M/L` spec/plan reviews — [`egm`](https://github.com/google/elephant-goldfish-model):**
  ```bash
  claude plugin marketplace add google/elephant-goldfish-model && claude plugin install egm@egm
  agy plugin install https://github.com/google/elephant-goldfish-model
  # codex plugin marketplace add google/elephant-goldfish-model && codex plugin add egm@egm
  ```

---

## Installation

Choose whichever method fits your workflow.

### Option 1: Cross-Platform Installer (`install.sh` — Recommended)

Works on **macOS**, **WSL**, and **Linux**. It links `herdr-hud`, `herdr-sdd-doctor`, and `herdr-sdd-mcp` into `~/.local/bin`, links all 4 skills into `~/.agents/skills/` and every detected harness across **9 skill roots** (`~/.claude`, `~/.gemini/config`, `~/.codex`, `~/.copilot`, `~/.cursor`, `~/.config/opencode`, `~/.hermes`, `~/.kiro`, `~/.pi/agent`), bootstraps the base `herdr` skill via `herdr --skill`, registers `~/.local/bin` on your shell `PATH` (`~/.zshrc` or `~/.bashrc`), configures Herdr sidebar tokens, upgrades outdated Herdr integrations via `plugin/doctor.py --fix-integrations`, links the native `herdr-sdd` plugin (`herdr plugin link`), and checks for `egm`.

```bash
# Clone and run locally
git clone https://github.com/igenexxx/herdr-sdd.git
cd herdr-sdd && ./install.sh

# Or bootstrap directly in one command (clones into ~/.local/share/herdr-sdd)
curl -fsSL https://raw.githubusercontent.com/igenexxx/herdr-sdd/main/install.sh | bash

# Verify all 24 harnesses, OS sandbox, integrations, and plugin status
herdr-sdd-doctor
```

Supported flags: `--dry-run`, `--no-modify-path`, `--no-sidebar`, `--no-plugin` (decoupled from `--no-sidebar`), `--repo-dir <dir>`, `--uninstall`, `--help`.

### Option 2: Native Harness & Herdr Plugins

This repository ships cross-harness plugin manifests (`plugin.json`, `mcp_config.json`, `.claude-plugin/` with inline `mcpServers`, `.codex-plugin/`), the native Herdr `0.9.5+` plugin (`herdr-plugin.toml`), and an always-on workflow rule ([`rules/AGENTS.md`](rules/AGENTS.md)). All skill scripts, `mcp_server/herdr_sdd_mcp.py`, and `bin/herdr-hud` resolve relative to the installed plugin directory.

```bash
# Native Herdr 0.9.5+ plugin (when Herdr server is running)
herdr plugin link /path/to/herdr-sdd

# Claude Code
claude plugin marketplace add igenexxx/herdr-sdd
claude plugin install herdr-sdd@herdr-sdd

# Antigravity
agy plugin install https://github.com/igenexxx/herdr-sdd

# OpenAI Codex
codex plugin marketplace add igenexxx/herdr-sdd
codex plugin add herdr-sdd@herdr-sdd
```

### Option 3: Open Skills CLI (`npx skills`)

```bash
npx skills add igenexxx/herdr-sdd -g
```

*(Then symlink `herdr-hud`, `herdr-sdd-doctor`, and `herdr-sdd-mcp` into `~/.local/bin` if you want direct shell access, run `herdr-hud setup-sidebar && herdr server reload-config`, and link `herdr-plugin.toml` via `herdr plugin link`.)*

---

## MCP Platform, Visual 2.0, Remote Workers, FinOps, Failover, Pluggable VCS & Safety 2.0 Highlights

- **Thin Local MCP Server, Durable Tasks, §7 Elicitation & MCP Apps (`herdr-sdd-mcp`):** Zero-dependency Python `3.10+` MCP server running over `--transport stdio` (default) or loopback-only `--transport http --host 127.0.0.1 --port 0` (`/mcp`, enforcing exact `Host`/`Origin` `403`, mandatory `Content-Type: application/json` `415`, `Transfer-Encoding` `400`, `<= 2 MiB` `413`, `NaN` `400`, `Mcp-Session-Id` with `MAX_SESSIONS=64`, and `16`-handler concurrency cap `503`). Auto-registered via `mcp_config.json` (Antigravity) and inline `.claude-plugin/plugin.json` `mcpServers` (Claude Code). Exposes 7 zero-duplication tools (`sdd_validate_context`, `sdd_validate_guide`, `sdd_doctor`, `sdd_verify_branch`, `sdd_hud_dashboard`, `sdd_architecture_guide`, `sdd_request_approval`), durable MCP Tasks (`tasks/get|result|list|cancel|update`), non-blocking §7 MCP Elicitation (`mode: "form"` -> `input_required`), and offline MCP Apps (`ui://herdr-sdd/hud-dashboard` & `ui://herdr-sdd/architecture-guide`, strict empty-domain CSP, zero `innerHTML`, `event.source === window.parent` `postMessage` bridge).
- **Visual 2.0 Compile-Time Architecture Layout (`layout-guide.mjs`):** Compiles D2 (`.d2`), LikeC4 (`.c4`/`.likec4`), or JSON (`.json`) architecture models into zero-overlap orthogonal SVG layouts using the zero-dependency `builtin` engine or an optional compile-time `ELK.js` adapter (`--engine elk --elk-module /path/to/elk.bundled.js` or `HERDR_ELK_MODULE`, with recursive Lowest Common Ancestor edge coordinate translation), emitting offline single-file HTML that passes `validate-guide.mjs --strict`.
- **Remote SSH Workers (`herdr --machine` via `remote_machine.py`):** Declare optional `unit.machine` and portable `unit.remoteCwd` in `plan.json` (validated by `CTX-016`), discover reachable SSH targets with `orch-guard.py probe-machines --json`, and emit allowlisted dry-run `herdr --machine <label> ...` commands via `orch-guard.py remote-plan --plan ... --unit ... --dry-run --json` (strict `REMOTE_ALLOWED_SUBCOMMANDS` + leading-dash rejection). `herdr-hud` displays sanitized `@<machine>` unit badges and skips local-pane `stale` flips for remote units.

- **Local OTLP FinOps Collector & Budget Circuit Breaker (`herdr-hud otlp`):** Zero-dependency `127.0.0.1`-only HTTP JSON collector (`/v1/metrics` and `/v1/traces`) rejecting non-loopback `Host`/`Origin` (`403`), `Transfer-Encoding`, `> 2 MiB` payloads, and `NaN`/excessive nesting. Writes single-writer `<session_dir>/finops.json` and PII-redacted `0o600` rotating `otel-traces.jsonl`, propagates worker env via `build_otlp_env(endpoint, unit_id)`, displays `$X.XX/$Y.YY` and `⚠ BUDGET` badges in SDD headers, and pauses wave launches via `herdr-hud watch` until the human raises the cap with `herdr-hud update --state-json '{"budget_override_usd": N}'`.
- **Cross-Provider `429` Failover (`failover_router.py` + `watchdog.py`):** Declare ordered `fallbackKinds` in `plan.json` (unit or root) or `defaultFallbackKinds` in `config/model-routing.json`. When a worker hits `429`, `herdr-hud watch` persists `quota_failover` (retrying wakeups if Lead is busy) and displays `↻ FAILOVER <from>→<to>`; Lead runs `orch-guard.py resolve-models --blocked-kind <kind>`, persisting cumulative `blockedKinds[]`, clearing foreign model/kind pins, recomputing launch flags, and emitting `unit.failover` events in `events.jsonl`.
- **Pluggable Git & Jujutsu (`jj`) `VcsAdapter` (`vcs_adapter.py`):** Set `vcsMode: auto|git|jj` in `plan.json` or pass `--vcs-mode` to `init-worktree`, `verify-branch`, and `vcs-rollback`. `orch-guard.py vcs-rollback` performs workspace-isolated resets by default (`git reset --hard` or `jj new` + local abandon) and guards explicit `--global-op` (`jj op restore <op_id>`) against active sibling units.
- **Multi-Backend SDD Interop & Git-Aware Semantic Drift (`repo-context`):** `CTX-015` enforces single-backend SSOT across OpenSpec (`openspec/`), Spec Kit (`.specify/` + `.specify/specs/` or `specs/`), Kiro (`.kiro/specs/`), and Beads (`.beads/` + `.beads/issues.jsonl`), while `CTX-017` warns when active canonical `code_refs` accumulate git churn since `verified_commit` (automatically exempting active change `touches_canonical`; opt out via `--no-git-drift`).
- **Direct Protocol 22 Unix Socket (`herdr.sock`):** `herdr-hud` uses `SocketHerdrClient` + `AdaptiveHerdrClient` + `HerdrEventStream` (`--transport auto|socket|subprocess`, env `HERDR_HUD_TRANSPORT`) for zero-fork 1 Hz updates with automatic exponential-backoff fallback to subprocesses on connection or protocol failure.
- **Pre-Execution `PreToolUse` Hooks + OS Sandboxing:** `orch-guard.py init-worktree` writes tamper-resistant unit policies **outside** `worktreeRoot` (`<primary-repo>/.orchestrator/policies/`, `0o700`), installs fail-closed dialect hooks (`agy` `.agents/hooks.json`, `claude` `.claude/settings.local.json`, `copilot` `.github/hooks/herdr-sdd-guard.json`) with `.jj/**` & `jj` destructive shell guards, tracked-file protection, and flock-safe `<git-common-dir>/info/exclude` + `<primary>/.jj/repo/config.toml` `[snapshot] auto-track` excludes, probes live OS sandboxing (`bwrap` userns check on Linux/WSL; `/usr/bin/sandbox-exec` on macOS), and logs explicit `--no-sandbox` opt-outs to `.orchestrator/decisions.md` + `events.jsonl`.
- **Flock-Protected `events.jsonl` & Crash Recovery:** `orch-guard.py record-event` and `orch-guard.py rebuild-state` serialize all state updates under advisory `fcntl.flock` (`.state.lock`) and materialize `state.json` losslessly from `events.jsonl`.
- **24-Harness Diagnostics (`herdr-sdd-doctor`):** Run `herdr-sdd-doctor` (or `--json`, `--fix-integrations`, `--install-missing`, `--strict`) to inspect runtime versions, optional `jj` binary/colocated repo detection, local OTLP `127.0.0.1:0` loopback bind readiness, optional local MCP server readiness (`prereqs.mcp`), saved/reachable remote SSH `machines`, live `bwrap`/`sandbox-exec` availability, `herdr-sdd` plugin warnings, all 24 Herdr harnesses, 9 skill roots, 18 integrations, and 4-tier safety classifications (`hook+sandbox`, `hook-only`, `sandbox-only`, `post-hoc-only`).

---

## macOS vs. WSL Notes

- **macOS:** Uses `/usr/bin/sandbox-exec` (Seatbelt) for OS sandboxing, `/usr/bin/caffeinate -dims -t <sec>` for timed sleep protection during long `Tier M/L` runs, and appends `~/.local/bin` to `~/.zshrc` (default shell).
- **WSL (Windows Subsystem for Linux):**
  - Run `install.sh`, `herdr-sdd-doctor`, and `herdr` **inside your WSL Linux distro** (not native PowerShell or Git Bash).
  - Install native Linux `herdr`, `python3`, `node`, `git`, and optional `bwrap` inside WSL — both `install.sh` and `herdr-sdd-doctor` ignore Windows `/mnt/c/.../*.exe` binaries on `PATH` and warn if only a Windows `.exe` is detected.
  - Keep repositories under the native WSL filesystem (`~/...`) rather than `/mnt/c/...` for fast `git worktree` I/O and reliable POSIX permissions.
  - `.gitattributes` enforces `LF` line endings across scripts, TOML manifests, and executable shims (`herdr-hud`, `herdr-sdd-doctor`, `herdr-sdd-mcp`) so Windows `core.autocrlf=true` never breaks shebangs.
  - On Linux/WSL, `bwrap` is functionally probed for unprivileged userns support (catching Ubuntu 24.04+ AppArmor restrictions cleanly); Linux sleep daemons are skipped on WSL (the Windows host controls sleep).
  - Config path honors `$XDG_CONFIG_HOME/herdr/config.toml` (default: `~/.config/herdr/config.toml`).

---

## Typical Workflows (Inside Any Herdr Pane)

- **Default (`herdr-orchestrate`):** right-sizes `Tier S` (~15m) / `Tier M` (30m–2h) / `Tier L` (2h–multi-day), auto-starts `herdr-hud` with a custom interactive `render.py` / `full_render.py`, provisions Safety 2.0 worktrees via `orch-guard.py init-worktree`, runs workers in **real Herdr tabs/panes**, autonomously invokes `repo-context`, and drives cross-tab `egm` spec reviews.
- **Native Herdr Actions:** open the Herdr palette (`sdd:dashboard`, `sdd:verify-branch`, `sdd:jump-blocked`, `sdd:doctor`, `sdd:open-artifact`) or click `.orchestrator/report-*.md` and `context/changes/...` paths directly in terminal output.
- **HUD-only (`herdr-hud`):** invoke explicitly when you only want a live top dashboard above a single pane without worker orchestration.
- **Visual walkthrough (`interactive-architecture-guide`):** compile D2/LikeC4/JSON with `layout-guide.mjs` or author a code-verified zero-server `guide/index.html` after delivery (also viewable in MCP Apps hosts via `ui://herdr-sdd/architecture-guide`).

---

## Running Tests

```bash
bash -n install.sh
shellcheck install.sh
ruff check --isolated --target-version py310 mcp_server mcp_server/herdr-sdd-mcp plugin plugin/herdr-sdd-doctor skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests
python3 -m unittest discover -s tests -v
(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)
python3 -m unittest discover -s skills/herdr-orchestrate/tests -v
node --test skills/repo-context/scripts/validate-context.test.mjs
node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs skills/interactive-architecture-guide/scripts/layout-guide.test.mjs
node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict
```

## License

[MIT](LICENSE)
