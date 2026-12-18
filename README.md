# Herdr SDD Stack

Spec-Driven SDLC orchestration, Zero-LLM live generative Top HUD, repository context compiler, and interactive architecture guides for [Herdr `0.9.5+`](https://herdr.dev).

Works across **macOS**, **WSL** (Linux inside Windows Subsystem for Linux), and **native Linux** — compatible with **Claude Code**, **Antigravity (`agy`)**, **OpenAI Codex CLI**, and **GitHub Copilot CLI**.

> **Полное практическое руководство на русском:** [`docs/herdr-sdd-guide.md`](docs/herdr-sdd-guide.md)

---

## How the Stack Fits Together

```text
repo-context (Intent & Spec Compiler)
  AGENTS.md + context/ + changes/<slug>/{spec.md, gates.md, plan.json}
  └─ validate-context.mjs (CTX-001..CTX-016: DAG acyclicity, disjoint ownedPaths, readRoute)
         │
         ▼
herdr-orchestrate (Team Lead & Delivery Manager)
  orch-guard.py hydrate -> Herdr tabs + isolated git worktrees (Tier S / M / L)
  └─ Refinery rebase + orch-guard.py verify-branch (anti-reward-hacking) -> squash-merge -> repo-context fold
         │
         ▼
herdr-hud (Zero-LLM Live Visualizer & Marathon Supervisor @ 1 Hz / $0 tokens)
  Top horizontal HUD (Pulse Bar + custom render.py / full_render.py) + Native Herdr Sidebar ($goal/$progress/$task)
  └─ herdr-hud watch (quota 429 cooldown auto-resume, stall/thrash detection, safe idle-Lead wakeup)
         │
         ▼
interactive-architecture-guide (Post-Build Visual Walkthrough)
  Zero-server animated SVG guide/index.html verified by validate-guide.mjs (GDE-001..GDE-006)
```

---

## Included Skills

| Skill | Docs | Description |
| --- | --- | --- |
| **herdr-hud** | [README](skills/herdr-hud/README.md) · [SKILL](skills/herdr-hud/SKILL.md) | Pure HUD visualizer & CLI (`bin/herdr-hud` + zero-dep Python 3.10+ runtime): adaptive Top Horizontal Generative HUD (`render.py` / full-pane `full_render.py`, interactive keys `1-4`/`Tab`/`h`/`j`/`k`), Native Herdr Sidebar telemetry, and `herdr-hud watch`. |
| **herdr-orchestrate** | [README](skills/herdr-orchestrate/README.md) · [SKILL](skills/herdr-orchestrate/SKILL.md) | Team Lead & Delivery Manager scaling from ~15-minute `Tier S` tasks to multi-day `Tier L` marathons across real Herdr tabs/worktrees: autonomous `repo-context` invocation, live harness model/flag introspection (`orch-guard.py`), cross-tab `egm` spec reviews, Refinery verification, and episodic Lead shifts. |
| **repo-context** | [README](skills/repo-context/README.md) · [SKILL](skills/repo-context/SKILL.md) | Full lifecycle management of repository engineering context (`AGENTS.md` + `context/`): `init`, `bootstrap`, `explore`, `change` packs + `plan.json`, `verify`, `fold`, `audit` (`CTX-001`..`CTX-016`), and OpenSpec interop (zero-dep Node.js 20+). |
| **interactive-architecture-guide** | [README](skills/interactive-architecture-guide/README.md) · [SKILL](skills/interactive-architecture-guide/SKILL.md) | Interactive animated SVG architecture guides with vector service icons, step-by-step packet animations, deep engineering narratives, and deterministic validation (`GDE-001`..`GDE-006`). |

---

## Prerequisites

- **OS:** macOS, WSL (run inside your WSL Linux distro — not PowerShell/Git Bash), or native Linux.
- **[Herdr `0.9.5+`](https://herdr.dev):**
  ```bash
  curl -fsSL https://herdr.dev/install.sh | sh
  ```
- **Runtime tools:** `python3 >= 3.10`, `node >= 20`, `git` (zero external `pip` or `npm` packages required).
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

Works on **macOS**, **WSL**, and **Linux**. It links `herdr-hud` into `~/.local/bin`, links all 4 skills into `~/.agents/skills/` and every detected harness (`~/.claude`, `~/.gemini/config`, `~/.codex`, `~/.copilot`), bootstraps the base `herdr` skill via `herdr --skill`, registers `~/.local/bin` on your shell `PATH` (`~/.zshrc` or `~/.bashrc`), configures Herdr sidebar tokens, and checks for `egm`.

```bash
# Clone and run locally
git clone https://github.com/igenexxx/herdr-sdd.git
cd herdr-sdd && ./install.sh

# Or bootstrap directly in one command (clones into ~/.local/share/herdr-sdd)
curl -fsSL https://raw.githubusercontent.com/igenexxx/herdr-sdd/main/install.sh | bash
```

Supported flags: `--dry-run`, `--no-modify-path`, `--no-sidebar`, `--repo-dir <dir>`, `--uninstall`, `--help`.

### Option 2: Native Harness Plugin (1-Command Bundle)

This repository ships cross-harness plugin manifests (`plugin.json`, `.claude-plugin/`, `.codex-plugin/`) plus an always-on workflow rule ([`rules/AGENTS.md`](rules/AGENTS.md)). All skill scripts and `bin/herdr-hud` resolve relative to the installed plugin directory.

```bash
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

*(Then symlink `herdr-hud` into `~/.local/bin` if you also want to invoke `herdr-hud` manually from the shell, and run `herdr-hud setup-sidebar && herdr server reload-config`.)*

---

## macOS vs. WSL Notes

- **macOS:** Uses `/usr/bin/caffeinate -dims -t <sec>` for timed sleep protection during long `Tier M/L` runs and appends `~/.local/bin` to `~/.zshrc` (default shell).
- **WSL (Windows Subsystem for Linux):**
  - Run `install.sh` and `herdr` **inside your WSL Linux distro** (not native PowerShell or Git Bash).
  - Install native Linux `herdr`, `python3`, `node`, and `git` inside WSL — `install.sh` ignores Windows `/mnt/c/.../*.exe` binaries on `PATH` and warns if only a Windows `.exe` is detected.
  - Keep repositories under the native WSL filesystem (`~/...`) rather than `/mnt/c/...` for fast `git worktree` I/O and reliable POSIX permissions.
  - `.gitattributes` enforces `LF` line endings so Windows `core.autocrlf=true` never breaks script shebangs.
  - On WSL, Linux sleep daemons are skipped (the Windows host controls sleep); on native Linux, `systemd-inhibit` is optional.
  - Config path honors `$XDG_CONFIG_HOME/herdr/config.toml` (default: `~/.config/herdr/config.toml`).

---

## Typical Workflows (Inside Any Herdr Pane)

- **Default (`herdr-orchestrate`):** right-sizes `Tier S` (~15m) / `Tier M` (30m–2h) / `Tier L` (2h–multi-day), auto-starts `herdr-hud` with a custom interactive `render.py` / `full_render.py`, runs workers in **real Herdr tabs/panes**, autonomously invokes `repo-context` when context is missing or needs enrichment, and drives cross-tab `egm` spec reviews.
- **HUD-only (`herdr-hud`):** invoke explicitly when you only want a live top dashboard above a single pane without worker orchestration.
- **Visual walkthrough (`interactive-architecture-guide`):** generate a code-verified zero-server `guide/index.html` after delivery.

---

## Running Tests

```bash
bash -n install.sh
python3 -m unittest discover -s tests -v
(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)
python3 -m unittest discover -s skills/herdr-orchestrate/tests -v
node --test skills/repo-context/scripts/validate-context.test.mjs
node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs
```

## License

[MIT](LICENSE)
