---
id: changes/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/gates
title: "Slice 4 Acceptance Gates & Verification Matrix"
kind: change
status: archived
owns:
  - slice-4-gates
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
  - context/architecture/guardrails-and-nfr.md
  - .github/workflows/ci.yml
updated_at: "2026-12-20"
verified_commit: "1ab5429"
---

# Slice 4 Acceptance Gates

[<- Slice 4 README](README.md) | [Spec](spec.md) | [Executable Plan](plan.json)

## 1. Automated Verification Matrix (Mandatory)

- [x] `G4-unit-root` — `python3 -m unittest discover -s tests -v` (100% pass: installer incl. `herdr-sdd-mcp`, 13-source `"2.0.0"` parity + release readiness + `< 24,000` B `SKILL.md`, plugin/doctor incl. `prereqs.mcp` & `machines`, and full `test_mcp_server.py` compliance suite)
- [x] `G4-unit-hud` — `(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)` (100% pass incl. `"2.0.0"` CLI version sync and `@<machine>` SDD unit badges + remote non-stale handling)
- [x] `G4-unit-orch` — `python3 -m unittest discover -s skills/herdr-orchestrate/tests -v` (100% pass incl. `test_remote_machine.py` allowlist/injection/placement guards and `probe-machines`/`remote-plan` CLI smokes)
- [x] `G4-unit-ctx` — `node --test skills/repo-context/scripts/validate-context.test.mjs` (100% pass incl. Slice 4 `unit.machine` & `unit.remoteCwd` validation and `<= 249`-line / zero `switch`/`else if`/`let = bool` / `SKILL.md <= 219`-line self-test)
- [x] `G4-unit-guide` — `node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs skills/interactive-architecture-guide/scripts/layout-guide.test.mjs` (100% pass incl. `N-03`, D2/LikeC4/JSON parsers, 16-node zero-overlap orthogonal layout, nested ELK LCA translation, and generated single-file HTML passing `validate-guide.mjs --strict`)
- [x] `G4-lint` — `bash -n install.sh`, `shellcheck install.sh`, and `ruff check --isolated --target-version py310 mcp_server mcp_server/herdr-sdd-mcp plugin plugin/herdr-sdd-doctor skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests` (0 errors)
- [x] `G4-context` — `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict` (0 errors, 0 warnings)
- [x] `G4-loc` — Every non-test source file `<= 350` LOC and every `skills/repo-context/scripts/**/*.mjs` non-test file `<= 249` lines:
  ```bash
  python3 -c 'import pathlib,sys; bad=[f"{len(p.read_text().splitlines())}:{p.as_posix()}" for p in sorted(pathlib.Path(".").rglob("*")) if p.is_file() and not any(x.startswith(".") or x in ("node_modules","__pycache__","archive") for x in p.parts) and "test" not in p.name and (p.suffix in (".py",".mjs",".sh",".html") or p.as_posix() in ("plugin/herdr-sdd-doctor","skills/herdr-hud/bin/herdr-hud","mcp_server/herdr-sdd-mcp")) and len(p.read_text().splitlines())>(249 if "skills/repo-context/scripts/" in p.as_posix() else 350)]; print("\n".join(bad) or "LOC_OK"); sys.exit(1 if bad else 0)'
  ```

## 2. Live Integration & Adversarial Gates

Store all live evidence artifacts under `.evidence/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/` (git-excluded).

| Gate | Status | Live Check | Pass Criteria | Evidence Artifact |
|---|---|---|---|---|
| `mcp` (`G4-mcp`) | `[x]` | Run live `mcp_server/herdr-sdd-mcp` over BOTH `--transport stdio` and `--transport http --port 0` (`127.0.0.1`): verify `initialize` (`Mcp-Session-Id` + `io.modelcontextprotocol/ui` + `tasks`), `tools/call` (`sdd_doctor`, `sdd_validate_context`), durable MCP Task (`params.task` -> `tasks/get` -> `tasks/result` & `tasks/cancel`), MCP Elicitation (`sdd_request_approval` -> `input_required` -> `tasks/update` -> `completed`), MCP Apps (`resources/read` on `ui://herdr-sdd/hud-dashboard` & `ui://herdr-sdd/architecture-guide` returning `text/html;profile=mcp-app` + CSP + `ui/notifications/initialized` + zero external URLs), and HTTP SSRF/CSRF/DoS blocks (`Content-Type: text/plain` -> `415`, `Origin: http://localhost.evil.com` -> `403`, missing `Mcp-Session-Id` -> `400`, `Transfer-Encoding: chunked` -> `400`, `> 2 MiB` -> `413`, `NaN` -> `400`) | All stdio & HTTP JSON-RPC flows succeed; MCP App HTML passes CSP/offline/handshake checks; all 6 adversarial HTTP vectors rejected with exact status codes | `.evidence/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/g4-mcp.json` |
| `visual` (`G4-visual`) | `[x]` | Run `layout-guide.mjs` against multi-group D2 (`.d2`) and LikeC4 (`.c4`) inputs using BOTH `--engine builtin` AND `--engine elk` (with temp `elkjs` installed in `/tmp`), generating self-contained single-file `guide/index.html` and running `validate-guide.mjs --strict` | Both engines emit zero overlapping node boxes; ELK intra-group edges align with container nodes via LCA offset; generated single-file HTML passes `validate-guide.mjs --strict` (`errors=0, warnings=0`) with zero external URLs | `.evidence/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/g4-visual.txt` |
| `remote` (`G4-remote`) | `[x]` | Run `orch-guard.py probe-machines --json` and `orch-guard.py remote-plan --dry-run` against a simulated multi-machine Herdr CLI shim (reachable, disabled, offline, unknown machines + leading-dash & non-allowlisted command rejection) and verify HUD `@<machine>` unit badge rendering & non-stale remote handling | Reachable machine produces exact `herdr --machine <m> ...` dry-run argv; disabled/offline/unknown/invalid-ID/non-allowlisted commands fail closed cleanly; HUD renders sanitized `@<machine>` badge without local stale flip | `.evidence/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/g4-remote.txt` |
| `release` (`G4-release`) | `[x]` | Verify all 13 `"2.0.0"` version sources, `agy plugin validate . --json` (`mcpServers: 1`, `skills: 4`, 0 warnings on `mcp_config.json`), `herdr plugin link .` / `herdr plugin list` (`version: 2.0.0`, 0 warnings), and `bash ./install.sh --dry-run` | All 13 sources == `"2.0.0"`; `agy` reports `mcpServers: 1` with 0 `mcp_config.json` warnings; Herdr native plugin loads at `"2.0.0"` with 0 warnings; `install.sh --dry-run` exits `0` | `.evidence/2026-12-20-slice-4-mcp-platform-apps-and-visual-2/g4-release.txt` |
