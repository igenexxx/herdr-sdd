---
id: changes/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/readme
title: "Slice 4: MCP Platform, MCP Apps & Visual 2.0"
kind: change
status: archived
owns:
  - slice-4-mcp-platform-apps-visual-2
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
  - context/plan/roadmap.md
  - context/architecture/architecture.md
  - context/architecture/data-contracts.md
  - context/architecture/guardrails-and-nfr.md
  - context/discussion/open-questions.md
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

# Slice 4 (P3): MCP Platform, MCP Apps & Visual 2.0

[<- Roadmap](../../../plan/roadmap.md) | [Delta Spec](spec.md) | [Acceptance Gates](gates.md) | [Executable Plan](plan.json) | [Completion Report](report.md)

## 1. Objective

Deliver the final P3 slice of the Herdr SDD Stack roadmap (`v2.0.0`) with zero external runtime dependencies across all core Python (`3.10+` stdlib) and Node.js (`20+` ESM) modules:

1. **Thin Local MCP Server (`mcp_server/` — `herdr-sdd-mcp`, Unit `u01`):** Python `3.10+` stdlib stdio + loopback Streamable HTTP (`127.0.0.1` only) MCP server (packaged under `mcp_server/` to avoid shadowing PyPI `mcp`, with Python executable launcher `mcp_server/herdr-sdd-mcp`) wrapping existing repo validators/guards (`validate-context`, `validate-guide`, `doctor`, `orch-guard verify-branch`, live HUD state, architecture guide data island) with durable **MCP Tasks** (`tasks/get`, `tasks/result`, `tasks/list`, `tasks/cancel`, `tasks/update`), structured **MCP Elicitation** (`sdd_request_approval` for §7 human approvals), and **MCP Apps (`io.modelcontextprotocol/ui`)** serving sandboxed `text/html;profile=mcp-app` `ui://` views for the live SDD HUD Dashboard and Interactive Architecture Guide.
2. **Visual 2.0 Compile-Time Architecture Layout (`skills/interactive-architecture-guide/`, Unit `u02`):** Zero-dep D2 / LikeC4 / JSON model parsers, deterministic collision-free layered orthogonal layout engine, optional compile-time `ELK.js` adapter (with recursive container-offset & true LCA edge translation verified in Spike `T5`, never bundled into generated HTML), `layout-guide.mjs` single-file HTML generator passing `validate-guide.mjs --strict` offline on `file://`, plus Slice 3 deferred Nit `N-03` (`parser.mjs` empty-`cleanSrc` `?query`/`#hash`/whitespace error reporting).
3. **Remote Workers (`herdr --machine`) (`skills/herdr-orchestrate/`, `skills/herdr-hud/`, `skills/repo-context/`, `plugin/`, Units `u03` & `u04`):** Allowlisted `herdr --machine` API-command routing (`remote_machine.py`), `orch-guard.py probe-machines` & `remote-plan` (`--dry-run` default), optional `unit.machine` / `unit.remoteCwd` in `plan.json` (`CTX-016`), HUD `@<machine>` unit badges (exempting remote units from local pane-liveness false `stale` flips), and `doctor.py` MCP + saved SSH machines diagnostics.
4. **Atomic `v2.0.0` Release & Cross-Harness Packaging (`u05`):** Synchronize all **13 version sources** to `"2.0.0"`, ship verified cross-harness MCP registrations (`mcp_config.json` with `${PLUGIN_ROOT}` + inline `mcpServers` in `.claude-plugin/plugin.json` with `${CLAUDE_PLUGIN_ROOT}`), install `herdr-sdd-mcp` in `install.sh`, upgrade CI (`G4-loc` + `mcp_server/` ruff/tests + new CLI smoke checks), and sync all `SKILL.md` (`< 24 KB`, `repo-context/SKILL.md <= 219` lines), `references/`, `README.md`, and Russian `docs/herdr-sdd-guide.md`.

## 2. Stage 0 Pre-Flight & `spec:egm4` Findings (Resolved)

- **Spike `T5` (`ELK.js` compile-time layout):** Verified live with `elkjs/lib/elk.bundled.js` loaded via `pathToFileURL` (`89.9 ms`, 2 groups / 5 nodes / 5 edges, `952x208`). ELK attaches edges to their Lowest Common Ancestor (LCA) container's coordinate frame; `layout-engine.mjs` computes recursive container offsets and true LCA offsets across arbitrary nesting depths.
- **Herdr `0.9.5` `--machine` surface:** Confirmed `herdr machine list/status --json` (`[]`), API-command boundary, and strict subcommand allowlist (`workspace`, `tab`, `pane`, `agent`, `worktree`, `api`).
- **Cross-harness MCP manifests & `spec:egm4` fixes:** Named Python package `mcp_server/` (no PyPI `mcp` shadowing), Python launcher `mcp_server/herdr-sdd-mcp` (lint-clean under `ruff --target-version py310`), root `mcp_config.json` with `${PLUGIN_ROOT}/mcp_server/herdr_sdd_mcp.py` (Antigravity `mcpServers: 1`, 0 warnings), inline `mcpServers` in `.claude-plugin/plugin.json` (no path-root ambiguity), strict `Content-Type: application/json` (`415`) + optional-when-absent `Origin` (`403` when present & non-loopback) + strict post-init `Mcp-Session-Id` (`MAX_SESSIONS=64`) on Streamable HTTP, and `ui/notifications/initialized` in MCP Apps bridge.

## 3. Execution Waves (`plan.json`)

| Wave | Units | Parallelism | Focus |
|---|---|---|---|
| **Wave 1** | `u01`, `u02`, `u03`, `u04` | 4 disjoint `write` tabs | MCP server (`u01`), Visual 2.0 layout + `N-03` (`u02`), `herdr --machine` orch+HUD (`u03`), `repo-context` schema + `doctor` MCP/machines (`u04`) |
| **Wave 2** | `u05` | 1 `write` tab | Atomic `v2.0.0` bump (13 sources), `mcp_config.json`/`.claude-plugin/plugin.json`, `install.sh`, CI `G4-loc`, release tests & docs sync |
| **Wave 3** | `u06`, `u07` | 2 `readonly` tabs | Full QA matrix + 4 live `G4` gates (`u06`) & adversarial security/MCP/ELK/remote review (`u07`) |
| **Wave 4** | `u08` | 1 `write` tab | Fold Slice 4 into all 10 canonical docs + `AGENTS.md`, refresh `verified_commit`, archive with `report.md` |
