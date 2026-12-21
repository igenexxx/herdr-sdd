# Herdr SDD Stack — Agent Entry Point

> Read this file first. Canonical specs live in [context/index.md](context/index.md).

## 1. Status & Scope
- **Status:** `active`
- **Purpose:** Spec-Driven SDLC orchestration, Zero-LLM live Top HUD & Watchdog, repository context compiler, and code-verified interactive architecture guides for Herdr `0.9.5+`.
- **Stack:** Zero-dependency Python `3.10+` (`herdr-hud`, `herdr-orchestrate`, `plugin/`, `mcp_server/`), zero-dependency Node.js `20+` ESM (`repo-context`, `interactive-architecture-guide`), POSIX Bash (`install.sh`), native `herdr-plugin.toml` + cross-harness plugin/MCP manifests.
- **Platform context:** None (standalone repository).

## 2. Where to Read Next
1. **Orient:** [context/index.md](context/index.md) (pitch, document map, reading routes, conflict precedence)
2. **Architecture & Contracts:** [context/architecture/architecture.md](context/architecture/architecture.md), [context/architecture/data-contracts.md](context/architecture/data-contracts.md)
3. **Production Guardrails:** [context/architecture/guardrails-and-nfr.md](context/architecture/guardrails-and-nfr.md)
4. **Open Decisions & Spikes:** [context/discussion/open-questions.md](context/discussion/open-questions.md)
5. **Roadmap & Archived Slices:** [context/plan/roadmap.md](context/plan/roadmap.md), [Slice 1](context/changes/archive/2026-12-20-slice-1-stabilization-and-ci/README.md), [Slice 2](context/changes/archive/2026-12-20-slice-2-herdr-native-plugin-and-safety/README.md), [Slice 3](context/changes/archive/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/README.md), [Slice 4](context/changes/archive/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/README.md), [Worker Lifecycle & OOM Guard](context/changes/archive/2026-12-21-worker-lifecycle-and-oom-guard/README.md), [Session Hibernation & WIP Guard](context/changes/archive/2026-12-21-session-hibernation-and-wip-guard/README.md)

## 3. Active Engineering Skills / Playbooks
- Load applicable skills: `repo-context`, `herdr-orchestrate`, `herdr-hud`, `interactive-architecture-guide`, `herdr`.
- Project conventions & file-size guardrails: [context/architecture/conventions.md](context/architecture/conventions.md).

## 4. Verification Commands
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
skills/herdr-hud/bin/herdr-hud otlp --help >/dev/null
python3 skills/herdr-orchestrate/scripts/orch-guard.py vcs-rollback --help >/dev/null
node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict
```

## 5. Non-Negotiable Rules
- Never create `context2/`, `context3/`, or duplicate sibling specs; use `context/changes/<YYYY-MM-DD>-<slug>/`, verify before folding, and archive completed packs to `context/changes/archive/`.
- Keep binary screenshots, raw logs, and test dumps out of `context/` (store in `.evidence/`).
- Never hardcode machine-local absolute paths, secrets, or volatile model IDs in docs or source.
- Preserve zero external `pip`/`npm` runtime dependencies across all core skills and keep every non-test source file `<= 350` lines.
- Check [context/architecture/guardrails-and-nfr.md](context/architecture/guardrails-and-nfr.md) before changing IPC/socket code, hooks, sandboxes, or HTML/JS parsers.
