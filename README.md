# Herdr SDD Stack

Spec-Driven SDLC orchestration, Zero-LLM live generative Top HUD over Protocol 22 Unix sockets, native Herdr `0.9.5+` plugin + 24-harness doctor, Safety 2.0 `PreToolUse` hooks & OS sandboxing, repository context compiler, and interactive architecture guides for [Herdr `0.9.5+`](https://herdr.dev).

Works across **macOS**, **WSL** (Linux inside Windows Subsystem for Linux), and **native Linux** — compatible with **Claude Code**, **Antigravity (`agy`)**, **OpenAI Codex CLI**, **GitHub Copilot CLI**, and all **24 Herdr-supported harnesses** (`install.sh` auto-links 9 skill roots; `herdr-sdd-doctor` audits all 24 harnesses and 18 Herdr integrations).

> **Полное практическое руководство на русском:** [`docs/herdr-sdd-guide.md`](docs/herdr-sdd-guide.md)

---

## How the Stack Fits Together

```text
repo-context (Intent & Spec Compiler)
  AGENTS.md + context/ + changes/<slug>/{spec.md, gates.md, plan.json}
  └─ validate-context.mjs (CTX-001..CTX-016: DAG acyclicity, disjoint ownedPaths, readRoute)
         │
         ▼
herdr-orchestrate (Team Lead & Delivery Manager + Safety 2.0)
  orch-guard.py hydrate -> init-worktree (native herdr worktree / git + PreToolUse hooks + OS sandbox)
  └─ flock events.jsonl (record-event / rebuild-state) -> Refinery rebase + verify-branch -> squash-merge -> fold
         │
         ▼
herdr-hud (Zero-LLM Live Visualizer & Watchdog @ 1 Hz / $0 tokens, Protocol 22 herdr.sock)
  Adaptive AF_UNIX socket transport (--transport auto|socket|subprocess) + HerdrEventStream + Native Sidebar
  └─ herdr-hud watch (3-state diff filter, quota 429 cooldown auto-resume, stall detection, idle-Lead wakeup)
         │
         ▼
Native Herdr Plugin (herdr-plugin.toml) & herdr-sdd-doctor
  5 actions (sdd:dashboard, sdd:verify-branch, sdd:jump-blocked, sdd:doctor, sdd:open-artifact), 2 panes, 2 link handlers
  └─ herdr-sdd-doctor (--json, --fix-integrations): 24 harnesses, 9 skill roots, 18 integrations, live bwrap/Seatbelt probe
         │
         ▼
interactive-architecture-guide (Post-Build Visual Walkthrough)
  Zero-server animated SVG guide/index.html verified by validate-guide.mjs (GDE-001..GDE-006)
```

---

## Included Skills & Native Plugin

| Component | Docs | Description |
| --- | --- | --- |
| **herdr-hud** | [README](skills/herdr-hud/README.md) · [SKILL](skills/herdr-hud/SKILL.md) | Pure HUD visualizer & CLI (`bin/herdr-hud` + zero-dep Python 3.10+ runtime): direct Protocol 22 `herdr.sock` transport (`--transport auto\|socket\|subprocess` with automatic subprocess fallback) + `HerdrEventStream`, adaptive Top Horizontal Generative HUD (`render.py` / `full_render.py`, interactive keys `1-4`/`Tab`/`h`/`j`/`k`), Native Herdr Sidebar telemetry, and `herdr-hud watch` with 3-state diff filtering. |
| **herdr-orchestrate** | [README](skills/herdr-orchestrate/README.md) · [SKILL](skills/herdr-orchestrate/SKILL.md) | Team Lead & Delivery Manager scaling from ~15-minute `Tier S` tasks to multi-day `Tier L` marathons across real Herdr tabs/worktrees: Safety 2.0 `PreToolUse` dialect hooks (`agy`/`claude`/`copilot`) + live OS sandboxing (`bwrap`/`sandbox-exec`), flock-safe `events.jsonl` (`init-worktree`, `record-event`, `rebuild-state`), autonomous `repo-context` invocation, live harness model/flag introspection, cross-tab `egm` spec reviews, hardened Refinery `verify-branch`, and episodic Lead shifts (`SKILL.md < 24 KB` with modular `references/`). |
| **repo-context** | [README](skills/repo-context/README.md) · [SKILL](skills/repo-context/SKILL.md) | Full lifecycle management of repository engineering context (`AGENTS.md` + `context/`): `init`, `bootstrap`, `explore`, `change` packs + `plan.json`, `verify`, `fold`, `audit` (`CTX-001`..`CTX-016`), and OpenSpec interop (zero-dep Node.js 20+). |
| **interactive-architecture-guide** | [README](skills/interactive-architecture-guide/README.md) · [SKILL](skills/interactive-architecture-guide/SKILL.md) | Interactive animated SVG architecture guides with vector service icons, step-by-step packet animations, deep engineering narratives, ReDoS-hardened parser + symlink-safe containment + SVG coercion guards (`GDE-001`..`GDE-006`). |
| **Native Herdr Plugin & Doctor** | [`herdr-plugin.toml`](herdr-plugin.toml) · [`plugin/doctor.py`](plugin/doctor.py) | Zero-churn Herdr `0.9.5+` plugin (`id = "herdr-sdd"`) exposing 5 palette actions, 2 panes (`sdd-dashboard` popup, `sdd-doctor` split), and 2 clickable artifact link handlers (`.orchestrator/report-*.md`, `context/changes/...`), plus `herdr-sdd-doctor` 24-harness environment & sandbox diagnostics. |

---

## Prerequisites

- **OS:** macOS, WSL (run inside your WSL Linux distro — not PowerShell/Git Bash), or native Linux.
- **[Herdr `0.9.5+`](https://herdr.dev)** (Protocol `>= 22`):
  ```bash
  curl -fsSL https://herdr.dev/install.sh | sh
  ```
- **Runtime tools:** `python3 >= 3.10`, `node >= 20`, `git` (zero external `pip` or `npm` packages required; optional `bubblewrap`/`bwrap` on Linux/WSL or `/usr/bin/sandbox-exec` on macOS for OS sandboxing).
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

Works on **macOS**, **WSL**, and **Linux**. It links `herdr-hud` and `herdr-sdd-doctor` into `~/.local/bin`, links all 4 skills into `~/.agents/skills/` and every detected harness across **9 skill roots** (`~/.claude`, `~/.gemini/config`, `~/.codex`, `~/.copilot`, `~/.cursor`, `~/.config/opencode`, `~/.hermes`, `~/.kiro`, `~/.pi/agent`), bootstraps the base `herdr` skill via `herdr --skill`, registers `~/.local/bin` on your shell `PATH` (`~/.zshrc` or `~/.bashrc`), configures Herdr sidebar tokens, upgrades outdated Herdr integrations via `plugin/doctor.py --fix-integrations`, links the native `herdr-sdd` plugin (`herdr plugin link`), and checks for `egm`.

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

This repository ships cross-harness plugin manifests (`plugin.json`, `.claude-plugin/`, `.codex-plugin/`), the native Herdr `0.9.5+` plugin (`herdr-plugin.toml`), and an always-on workflow rule ([`rules/AGENTS.md`](rules/AGENTS.md)). All skill scripts and `bin/herdr-hud` resolve relative to the installed plugin directory.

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

*(Then symlink `herdr-hud` and `herdr-sdd-doctor` into `~/.local/bin` if you want direct shell access, run `herdr-hud setup-sidebar && herdr server reload-config`, and link `herdr-plugin.toml` via `herdr plugin link`.)*

---

## Safety 2.0, Socket Transport & Diagnostics Highlights

- **Direct Protocol 22 Unix Socket (`herdr.sock`):** `herdr-hud` uses `SocketHerdrClient` + `AdaptiveHerdrClient` + `HerdrEventStream` (`--transport auto|socket|subprocess`, env `HERDR_HUD_TRANSPORT`) for zero-fork 1 Hz updates with automatic exponential-backoff fallback to subprocesses on connection or protocol failure.
- **Pre-Execution `PreToolUse` Hooks + OS Sandboxing:** `orch-guard.py init-worktree` writes tamper-resistant unit policies **outside** `worktreeRoot` (`<git-common-dir-parent>/.orchestrator/policies/`, `0o700`), installs fail-closed dialect hooks (`agy` `.agents/hooks.json`, `claude` `.claude/settings.local.json`, `copilot` `.github/hooks/herdr-sdd-guard.json`) with tracked-file protection and flock-safe `<git-common-dir>/info/exclude`, probes live OS sandboxing (`bwrap` userns check on Linux/WSL; `/usr/bin/sandbox-exec` on macOS), and logs explicit `--no-sandbox` opt-outs to `.orchestrator/decisions.md` + `events.jsonl`.
- **Flock-Protected `events.jsonl` & Crash Recovery:** `orch-guard.py record-event` and `orch-guard.py rebuild-state` serialize all state updates under advisory `fcntl.flock` (`.state.lock`) and materialize `state.json` losslessly from `events.jsonl`.
- **24-Harness Diagnostics (`herdr-sdd-doctor`):** Run `herdr-sdd-doctor` (or `--json`, `--fix-integrations`, `--install-missing`, `--strict`) to inspect runtime versions, live `bwrap`/`sandbox-exec` availability, `herdr-sdd` plugin warnings, all 24 Herdr harnesses, 9 skill roots, 18 integrations, and 4-tier safety classifications (`hook+sandbox`, `hook-only`, `sandbox-only`, `post-hoc-only`).

---

## macOS vs. WSL Notes

- **macOS:** Uses `/usr/bin/sandbox-exec` (Seatbelt) for OS sandboxing, `/usr/bin/caffeinate -dims -t <sec>` for timed sleep protection during long `Tier M/L` runs, and appends `~/.local/bin` to `~/.zshrc` (default shell).
- **WSL (Windows Subsystem for Linux):**
  - Run `install.sh`, `herdr-sdd-doctor`, and `herdr` **inside your WSL Linux distro** (not native PowerShell or Git Bash).
  - Install native Linux `herdr`, `python3`, `node`, `git`, and optional `bwrap` inside WSL — both `install.sh` and `herdr-sdd-doctor` ignore Windows `/mnt/c/.../*.exe` binaries on `PATH` and warn if only a Windows `.exe` is detected.
  - Keep repositories under the native WSL filesystem (`~/...`) rather than `/mnt/c/...` for fast `git worktree` I/O and reliable POSIX permissions.
  - `.gitattributes` enforces `LF` line endings across scripts, TOML manifests, and executable shims (`herdr-hud`, `herdr-sdd-doctor`) so Windows `core.autocrlf=true` never breaks shebangs.
  - On Linux/WSL, `bwrap` is functionally probed for unprivileged userns support (catching Ubuntu 24.04+ AppArmor restrictions cleanly); Linux sleep daemons are skipped on WSL (the Windows host controls sleep).
  - Config path honors `$XDG_CONFIG_HOME/herdr/config.toml` (default: `~/.config/herdr/config.toml`).

---

## Typical Workflows (Inside Any Herdr Pane)

- **Default (`herdr-orchestrate`):** right-sizes `Tier S` (~15m) / `Tier M` (30m–2h) / `Tier L` (2h–multi-day), auto-starts `herdr-hud` with a custom interactive `render.py` / `full_render.py`, provisions Safety 2.0 worktrees via `orch-guard.py init-worktree`, runs workers in **real Herdr tabs/panes**, autonomously invokes `repo-context`, and drives cross-tab `egm` spec reviews.
- **Native Herdr Actions:** open the Herdr palette (`sdd:dashboard`, `sdd:verify-branch`, `sdd:jump-blocked`, `sdd:doctor`, `sdd:open-artifact`) or click `.orchestrator/report-*.md` and `context/changes/...` paths directly in terminal output.
- **HUD-only (`herdr-hud`):** invoke explicitly when you only want a live top dashboard above a single pane without worker orchestration.
- **Visual walkthrough (`interactive-architecture-guide`):** generate a code-verified zero-server `guide/index.html` after delivery.

---

## Running Tests

```bash
bash -n install.sh
shellcheck install.sh
ruff check --isolated plugin plugin/herdr-sdd-doctor skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests
python3 -m unittest discover -s tests -v
(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)
python3 -m unittest discover -s skills/herdr-orchestrate/tests -v
node --test skills/repo-context/scripts/validate-context.test.mjs
node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs
node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict
```

## License

[MIT](LICENSE)
