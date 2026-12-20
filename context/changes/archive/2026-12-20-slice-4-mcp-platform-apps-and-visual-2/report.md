---
id: "changes/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/report"
title: "Completion Report: Slice 4 — MCP Platform, MCP Apps & Visual 2.0"
kind: change
status: archived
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
updated_at: "2026-12-20"
verified_commit: "1ab5429"
---

# Completion Report: Slice 4 — MCP Platform, MCP Apps & Visual 2.0

[<- Change Overview](README.md) · [Spec](spec.md) · [Gates](gates.md) · [Plan](plan.json)

- **Status:** `archived` (folded into canonical `context/` and archived — completes all 4 slices of the strategic roadmap at `v2.0.0`)
- **Verified Commit:** `1ab5429` (`e602d44..1ab5429`, 9 commits across `f69fbdb`, `u01`–`u05`, `u04-fix`, `u02-fix`, and `u01-fix`)
- **QA Verdict (`u06`):** `PASS` (`271/271` automated tests + all 4 live Gate `G4` checks)
- **Review Verdict (`u07`):** `PASS` after `u04-fix`, `u02-fix`, and `u01-fix` (`0` Blocker, `0` Major, `0` Minor, `0` Nit remaining — `0` deferred defects)

## 1. Delivered Commits

| Unit | Commit | Scope Summary |
|---|---|---|
| Stage 0 | `f69fbdb` | Slice 4 change pack, Spike `T5` (`ELK.js` LCA coordinate offset verification + `herdr --machine` API boundary + `agy` `mcp_config.json` `${PLUGIN_ROOT}` validation), and `spec:egm4` resolutions |
| `u04` | `a43ee9b` | `repo-context` Slice 4 `unit.machine` & `unit.remoteCwd` schema + `CTX-016` rules; `plugin/{harness_audit,doctor}.py` optional `prereqs.mcp` & top-level `machines` diagnostics |
| `u03` | `503048e` | `herdr-orchestrate/scripts/remote_machine.py` (strict allowlist `workspace\|tab\|pane\|agent\|worktree\|api`, fail-closed label/`remoteCwd` validation, `probe-machines`, `remote-plan --dry-run`) + `herdr-hud` sanitized `@<machine>` badges and non-stale remote handling |
| `u01` | `dba3f6b` | `mcp_server/` zero-dep Python `3.10+` thin local MCP server (`herdr-sdd-mcp` launcher, bounded `2 MiB` stdio, loopback `127.0.0.1` Streamable HTTP with `Host`/`Origin` `403`, `Content-Type` `415`, `Mcp-Session-Id` `MAX_SESSIONS=64`, durable `TaskManager` `MAX_TASKS=256`, §7 `sdd_request_approval` Elicitation, 7 SDD tool wrappers, and 2 offline CSP-hardened MCP Apps `ui://herdr-sdd/hud-dashboard` & `ui://herdr-sdd/architecture-guide`) |
| `u02` | `75d5e9c` | Visual 2.0 compile-time architecture layout (`layout-guide.mjs`, D2/LikeC4/JSON parsers, zero-dep layered orthogonal engine, optional compile-time `ELK.js` adapter with recursive container & true LCA edge translation, offline single-file HTML compiler passing `validate-guide.mjs --strict`) + closed Slice 3 Nit `N-03` (`parser.mjs`) |
| `u05` | `8e9bd4a` | Atomic `v2.0.0` release parity across all **13 version sources**, `mcp_config.json` (`${PLUGIN_ROOT}`) + inline `mcpServers` in `.claude-plugin/plugin.json` (`${CLAUDE_PLUGIN_ROOT}`), `install.sh` (`herdr-sdd-mcp` CRLF/chmod/symlink/uninstall), CI `G4-loc` + `mcp_server` ruff/smokes, and synced `SKILL.md`/`references/`/`README.md`/`docs/herdr-sdd-guide.md` |
| `u04-fix` | `651358b` | Closed `u07` Major `M-02` (`rules-plan.mjs` segment-normalized `hasHomeDotdir` + `!machine.includes('..')` + `257` `maxLength` parity with `remote_machine.py`) |
| `u02-fix` | `ecd8014` | Closed `u07` Major `M-01` (`ROOT_CONTAINER_ID = '$root'` sentinel preventing user `"root"` group/node collisions in `builtin` & `elk`) and Minor `m-01` (reject empty `steps: []`, guard `#btnPrev`/`#btnNext`, `JSON.stringify` object payloads) |
| `u01-fix` | `1ab5429` | Closed `u07` Minor `m-02` (`resolve_worktree_dir` repo containment first + trusted `git -C <repo> worktree list --porcelain` eliminating directory-existence oracle & forged `.git` pointers) and Nits `N-01` (`OverflowError -> -32602`) & `N-02` (case-insensitive loopback `Host`/`Origin`) |

## 2. Verification & Gate Evidence

- **Automated Suites (`271/271` passed, 0 failures, 0 skips):** `bash -n install.sh`, `shellcheck install.sh`, `ruff check --isolated --target-version py310` (0 errors), root `tests/` (`49`), `herdr-hud/tests/` (`71`), `herdr-orchestrate/tests/` (`58`), `repo-context` (`51`, including `<= 249` LOC / zero `switch`/`else if`/`let = bool` / `SKILL.md <= 219` lines self-test), `interactive-architecture-guide` (`42` across `validate-guide.test.mjs` & `layout-guide.test.mjs` + starter guide `errors=0 warnings=0`), `G4-loc` (`LOC_OK`), `doctor.py --json` (`ok: true`, `24` harnesses, `prereqs.mcp.available=True`, `machines` present), `agy plugin validate . --json` (`mcpServers: 1`, `skills: 4`, 0 warnings on `mcp_config.json`).
- **Live Gates (`G4` passed, 4/4):** raw evidence stored under `.evidence/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/`:
  - `g4-mcp.json`: live stdio + loopback `127.0.0.1:0` Streamable HTTP (`initialize`, `Mcp-Session-Id`, `tools/call`, durable MCP Task `tasks/get`/`tasks/result`/`tasks/cancel`, §7 Elicitation `input_required` -> `tasks/update` -> `completed`, both MCP Apps `text/html;profile=mcp-app` + empty CSP + `ui/notifications/initialized` + 0 external URLs, `DELETE /mcp`, and all 6 adversarial HTTP vectors `415`/`403`/`400`/`400`/`413`/`400`).
  - `g4-visual.txt`: live `layout-guide.mjs` on D2 & LikeC4 models with BOTH `--engine builtin` AND `--engine elk` (0 overlaps, `0.00px` max intra-group LCA edge error, 0 external URLs, `validate-guide.mjs --strict` `errors=0, warnings=0`).
  - `g4-remote.txt`: live `orch-guard.py probe-machines` + `remote-plan --dry-run` (reachable/disabled/offline/unknown + leading-`-`/allowlist blocks) + HUD `@<machine>` badge & non-stale remote handling.
  - `g4-release.txt`: all 13 `"2.0.0"` version sources, `agy plugin validate . --json` (`mcpServers: 1`, `skills: 4`, 0 MCP warnings), `herdr plugin list` (0 warnings), `install.sh --dry-run` (exit `0`, includes `herdr-sdd-mcp`).

## 3. Folded Canonical Docs & Review Closure

- Folded into: `AGENTS.md`, `context/index.md`, `context/overview/vision.md`, `context/overview/glossary.md`, `context/plan/roadmap.md`, `context/architecture/stack-decision.md`, `context/architecture/architecture.md`, `context/architecture/data-contracts.md`, `context/architecture/guardrails-and-nfr.md`, `context/architecture/conventions.md`, and `context/discussion/open-questions.md` (all 10 canonical docs refreshed to `verified_commit: "1ab5429"`).
- **Review Findings Closed (`6/6`, `0` deferred defects):** `M-01`, `M-02`, `m-01`, `m-02`, `N-01`, and `N-02` all resolved and re-verified before fold.

## 4. Residual Notes

- `herdr --machine` remote planning was verified against a simulated multi-machine Herdr CLI shim because no remote SSH machines are configured on the verification host; operators using saved SSH machines should run `orch-guard.py probe-machines --json` and `remote-plan --dry-run` against their live targets first.
- Optional `--engine elk` layout requires an external compile-time `elkjs` installation (`--elk-module` / `HERDR_ELK_MODULE` / `node_modules/elkjs`); zero-dep `--engine builtin` remains the default and `elkjs` is never bundled into generated HTML.
- `.github/workflows/ci.yml` macOS legs (`macos-latest`) execute on GitHub Actions upon push/PR.
