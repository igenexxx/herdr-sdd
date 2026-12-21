---
id: architecture/conventions
title: "Repository Conventions, Testing & Packaging"
kind: canonical
status: active
owns:
  - repo-conventions
  - testing-standards
  - packaging-standards
code_refs:
  - install.sh
  - plugin.json
  - herdr-plugin.toml
  - mcp_config.json
  - mcp_server/__init__.py
  - mcp_server/herdr-sdd-mcp
  - plugin/doctor.py
  - plugin/resource_audit.py
  - plugin/toml_subset.py
  - .claude-plugin/plugin.json
  - .claude-plugin/marketplace.json
  - .codex-plugin/plugin.json
  - .github/workflows/ci.yml
  - rules/AGENTS.md
  - skills/repo-context/package.json
  - skills/interactive-architecture-guide/package.json
  - tests/test_install.py
  - tests/test_skill_frontmatter.py
  - tests/test_plugin_and_doctor.py
  - tests/test_mcp_server.py
updated_at: "2026-12-21"
verified_commit: "a6604ce"
---

# Repository Conventions, Testing & Packaging

[<- Context Index](../index.md)

## 1. Repository Layout

```text
herdr-sdd/
  AGENTS.md                               # Root agent entrypoint (<= 60 lines)
  context/                                # Canonical repo-context SSOT + active/archived changes
  plugin.json                             # Antigravity plugin manifest
  .claude-plugin/{plugin,marketplace}.json# Claude Code plugin & marketplace manifests
  .codex-plugin/plugin.json               # OpenAI Codex plugin manifest
  .github/workflows/ci.yml                # Cross-OS CI matrix (ubuntu + macos, Py 3.10/3.13, Node 20/22)
  herdr-plugin.toml                       # Native Herdr 0.9.5+ plugin manifest (Zero-Churn Option A)
  mcp_config.json                         # Antigravity MCP server manifest (${PLUGIN_ROOT})
  mcp_server/                             # Thin local Python 3.10+ MCP server, Tasks, Elicitation, 2 MCP Apps
  plugin/                                 # Native plugin actions, 24-harness doctor (jj/OTLP/MCP/machines)
  rules/AGENTS.md                         # Always-on Herdr workflow rule (scoped to mutating/multi-step work)
  install.sh                              # Cross-platform 9-harness installer + plugin/doctor/mcp integration
  docs/herdr-sdd-guide.md                 # Comprehensive Russian operator guide
  tests/test_install.py                   # Installer integration tests (incl. herdr-sdd-mcp symlink)
  tests/test_skill_frontmatter.py         # agentskills.io, <24KB SKILL.md, 13-source v2.0.0 & release tests
  tests/test_plugin_and_doctor.py         # Native plugin, 24-harness doctor (jj/OTLP/MCP/machines) & TOML tests
  tests/test_mcp_server.py                # Stdio/HTTP MCP protocol, Tasks, Elicitation & MCP Apps compliance tests
  skills/
    herdr-hud/                            # Zero-dep Python 3.10+ HUD + Protocol 22 socket + OTLP FinOps + @machine
    herdr-orchestrate/                    # Zero-dep Python 3.10+ orch-guard, failover, git/jj, remote_machine, Safety 2.0
    repo-context/                         # Zero-dep Node 20+ ESM context validator (CTX-001..017) + templates
    interactive-architecture-guide/       # Zero-dep Node 20+ ESM guide validator + Visual 2.0 layout-guide.mjs
```

## 2. Engineering & Code-Size Guardrails

- **Module Size:** Every non-test source file MUST stay `<= 350` lines (hard refactor trigger at `400` lines; `skills/repo-context/scripts/** <= 249` lines, enforced in CI via `G4-loc` including `mcp_server/herdr-sdd-mcp`). Every function targets `<= 40–45` lines.
- **Zero External Runtime Dependencies & Python `3.10` Compatibility:** Python modules use only the standard library (`3.10+`) and must pass `ruff check --isolated --target-version py310` (no Python `3.12+` f-string backslashes; no bare `import tomllib` — use `plugin/toml_subset.py` fallback). Node modules use only `node:*` built-ins (`>=20.0.0` `engines`). Dev/CI linters (`ruff`, `shellcheck`) run out-of-band in CI only.
- **Clean Architecture & DI:** External process/socket/filesystem boundaries sit behind narrow protocols/ports (e.g., `HerdrPort`, `ProbeRunnerFn`, `VcsAdapter`) so unit tests run deterministically without live Herdr or network access.
- **Fail-Closed Config:** All external JSON configs (`defaults.json`, `model-routing.json`, `validator-rules.json`) must validate schema and ranges on load and raise typed configuration errors on missing/invalid keys.
- **Cross-Platform Hygiene:** `.gitattributes` enforces `LF` line endings across all scripts; WSL paths under `/mnt/<drive>/...` are rejected when resolving native binaries; config paths honor `$XDG_CONFIG_HOME/herdr/config.toml`; memory probes across orchestrator, HUD, and doctor standardize `source` tags to `"proc_meminfo"` (Linux/WSL), `"vm_stat"` (macOS), or `"unavailable"`.
- **Reusable Worker Slot Naming:** Bounded worker pools name reusable worktree/pane slots `slot-dev-<N>` (write/implementation slots) and `slot-gate-<N>` (readonly review/QA/security slots) under `state.json["slots"]`.

## 3. Agent Skills (`agentskills.io`) & Plugin Standards

- Every `skills/<name>/SKILL.md` frontmatter MUST satisfy the `agentskills.io` open specification:
  - `name`: lowercase `[a-z0-9-]`, `<= 64` chars, matching parent folder name.
  - `description`: non-empty, `<= 1024` chars, stating both *what* and *when* to trigger.
  - Standard optional fields (active across all 4 skills, validated by `tests/test_skill_frontmatter.py`): `license: MIT`, `compatibility` (`<= 500` chars), and `metadata` (`author`, `version`).
  - **Size Guardrail (`< 24,000` bytes):** Every `skills/<name>/SKILL.md` MUST stay strictly `< 24,000` bytes (enforced by `tests/test_skill_frontmatter.py` to prevent Antigravity truncation); extract verbose tables/playbooks into `skills/<name>/references/`.
- Keep all **13 version sources** synchronized on every release (`plugin.json`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, `herdr-plugin.toml`, `mcp_server/__init__.py`, `skills/herdr-hud/src/herdr_hud/__init__.py`, `skills/repo-context/package.json`, `skills/interactive-architecture-guide/package.json`, and all 4 `skills/*/SKILL.md` `metadata.version` fields — currently `"2.0.0"`).
- User-facing UI text, CLI help strings, HUD labels, and English default guides remain in English (`docs/herdr-sdd-guide.md` is the dedicated Russian handbook).

## 4. Testing & CI Verification Matrix

Every PR / Refinery merge MUST pass all suites plus CLI `--help` smoke tests:
```bash
bash -n install.sh
ruff check --isolated --target-version py310 mcp_server mcp_server/herdr-sdd-mcp plugin plugin/herdr-sdd-doctor skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests
python3 -m unittest discover -s tests -v
(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)
python3 -m unittest discover -s skills/herdr-orchestrate/tests -v
node --test skills/repo-context/scripts/validate-context.test.mjs
node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs skills/interactive-architecture-guide/scripts/layout-guide.test.mjs
python3 plugin/doctor.py --json
mcp_server/herdr-sdd-mcp --help >/dev/null
node skills/interactive-architecture-guide/scripts/layout-guide.mjs --help >/dev/null
skills/herdr-hud/bin/herdr-hud otlp --help >/dev/null
python3 skills/herdr-orchestrate/scripts/orch-guard.py vcs-rollback --help >/dev/null
python3 skills/herdr-orchestrate/scripts/orch-guard.py probe-machines --help >/dev/null
python3 skills/herdr-orchestrate/scripts/orch-guard.py remote-plan --help >/dev/null
python3 skills/herdr-orchestrate/scripts/orch-guard.py check-capacity --help >/dev/null
python3 skills/herdr-orchestrate/scripts/orch-guard.py hibernate-slot --help >/dev/null
python3 skills/herdr-orchestrate/scripts/orch-guard.py resume-plan --help >/dev/null
skills/herdr-hud/bin/herdr-hud watch --help >/dev/null
node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict
```
- **Semantic Drift Workflow (`CTX-017`):** Canonical docs listed in an active change pack's `touches_canonical` are automatically exempted from `CTX-017` while the change is in-flight; when folding and archiving a slice, refresh `verified_commit` on all canonical docs so `--strict` passes without `--no-git-drift`. Use `--no-git-drift` only for temporary offline/shallow-clone runs.
- **Adversarial Testing:** Cover boundary values, malformed JSON/YAML, non-ASCII/CJK ANSI widths, broken CLI shims, symlinked skill roots, concurrent lock contention, shell/hook/OTLP/`jj`/MCP/remote bypass vectors, and every CLI `<subcommand> --help` invocation.
- **CI (Active):** `.github/workflows/ci.yml` runs on `ubuntu-latest` and `macos-latest` with Python `3.10` + `3.13`, Node `20` + `22`, `bash -n`, `shellcheck`, `ruff check --isolated --target-version py310` (incl. `mcp_server/`), `G4-loc` ceiling check, all 6 test suites (`351` automated tests: `51` root + `114` HUD + `89` orchestrate + `55` repo-context + `42` guide), CLI `--help` (`herdr-sdd-mcp`, `layout-guide`, `otlp`, `vcs-rollback`, `probe-machines`, `remote-plan`, `check-capacity`, `hibernate-slot`, `resume-plan`, `watch`) + `doctor.py --json` smoke tests, starter guide validation, and `validate-context --strict`.
