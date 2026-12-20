---
id: changes/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/gates
title: "Slice 3 Acceptance Gates & Verification Matrix"
kind: change
status: archived
owns:
  - slice-3-gates
touches_canonical:
  - plan/roadmap
  - architecture/guardrails-and-nfr
  - architecture/conventions
code_refs:
  - context/plan/roadmap.md
  - context/architecture/guardrails-and-nfr.md
  - .github/workflows/ci.yml
updated_at: "2026-12-20"
verified_commit: "dc560c1"
---

# Slice 3 Acceptance Gates

[<- Slice 3 README](README.md) | [Spec](spec.md) | [Executable Plan](plan.json) | [Report](report.md)

## 1. Automated Verification Matrix (Mandatory)

- [x] `G3-unit-root` — `python3 -m unittest discover -s tests -v` (100% pass: install, 12-source `"1.0.0"` version parity + `< 24,000` B `SKILL.md`, plugin `N-01` & `_cmd_verify_branch` guards, doctor `jj`/OTLP prereqs)
- [x] `G3-unit-hud` — `(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)` (100% pass: OTLP `Host`/`Origin` regex including `localhost.evil.com`, `NaN`/`Transfer-Encoding`/negative `Content-Length`, delta/cumulative + `startTimeUnixNano`, metrics-over-traces dedup, PII redaction, `finops.json` isolation, `⚠ BUDGET` + `budget_override_usd`, busy-Lead `quota_failover` retry, CLI help including `otlp`)
- [x] `G3-unit-orch` — `python3 -m unittest discover -s skills/herdr-orchestrate/tests -v` (100% pass: `failover_router` cumulative `blockedKinds` + foreign `modelPinned` clear + `unit.failover` unlocked event, `GitVcsAdapter` + `JjVcsAdapter` workspace/rename/conflict/isolated-rollback/`--global-op`, Safety 2.0 `.jj/**` & `jj git push`/`jj op restore` blocks, `vcs-rollback --help`)
- [x] `G3-unit-ctx` — `node --test skills/repo-context/scripts/validate-context.test.mjs` (100% pass: OpenSpec/Spec Kit/Kiro/Beads `CTX-015` + `openspecDir` retention, `CTX-017` git drift + active `touches_canonical` exemption + binary `--numstat` + `--no-git-drift`, Slice 3 `plan.json` schema, and `<= 249`-line / no `switch`/`else if`/`let = bool` self-test)
- [x] `G3-unit-guide` — `node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs` (100% pass: `m-01` non-HTTP + HTML-entity + `\\evil.com` URI rejection, `m-02` fresh-regex `O(N)` cursor-loop `extractScriptBlocks` preserving `extractExternalScripts` and catching unclosed `<script>`)
- [x] `G3-lint` — `bash -n install.sh`, `shellcheck install.sh`, and `ruff check --isolated --target-version py310 plugin plugin/herdr-sdd-doctor skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests` (0 errors)
- [x] `G3-context` — `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict` (0 errors, 0 warnings)
- [x] `G3-loc` — Executable check using POSIX paths (`p.as_posix()`): every non-test source file `<= 350` LOC and every `skills/repo-context/scripts/**/*.mjs` non-test file `<= 249` lines (`split('\n').length <= 250`):
  ```bash
  python3 -c 'import pathlib,sys; bad=[f"{len(p.read_text().splitlines())}:{p.as_posix()}" for p in sorted(pathlib.Path(".").rglob("*")) if p.is_file() and not any(x.startswith(".") or x in ("node_modules","__pycache__","archive") for x in p.parts) and "test" not in p.name and (p.suffix in (".py",".mjs",".sh",".html") or p.as_posix() in ("plugin/herdr-sdd-doctor","skills/herdr-hud/bin/herdr-hud")) and len(p.read_text().splitlines())>(249 if "skills/repo-context/scripts/" in p.as_posix() else 350)]; print("\n".join(bad) or "LOC_OK"); sys.exit(1 if bad else 0)'
  ```

## 2. Live Integration & Adversarial Gates

Store all live evidence artifacts under `.evidence/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/` (git-excluded).

| Gate | Status | Live Check | Pass Criteria | Evidence Artifact |
|---|---|---|---|---|
| `otlp` (`G3-otlp`) | `[x]` | Start live `OtlpCollectorServer` on `127.0.0.1:0`; POST Claude Code `/v1/metrics` + OTel GenAI `/v1/traces` (with `gen_ai.prompt` attribute), `Origin: http://localhost.evil.com`, `Transfer-Encoding: chunked`, `> 2 MiB` payload, and `NaN` JSON; exceed `budgetUsd` and render HUD header + watchdog step | Loopback `POST` returns `200` `{"partialSuccess":{}}`; evil `Origin` -> `403`, `Transfer-Encoding` -> `400`/`501`, `> 2 MiB` -> `413`, `NaN` -> `400`; `gen_ai.prompt` absent from `finops.json` and `otel-traces.jsonl`; HUD renders `⚠ BUDGET`; watchdog returns `action == "budget_exceeded"` | `.evidence/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/g3-otlp.json` |
| `failover` (`G3-failover`) | `[x]` | Run `orch-guard.py resolve-models --blocked-kind agy` on a plan with `fallbackKinds: ["copilot", "claude"]` and step `MarathonWatchdog` on simulated worker `429` (both busy-Lead retry and idle-Lead wakeup) | CLI exits `0` with `failoverFromKind == "agy"`, `blockedKinds == ["agy"]`, and `unit.failover` event appended in `events.jsonl`; watchdog persists `status == "quota_failover"` and wakes Lead with failover instruction | `.evidence/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/g3-failover.json` |
| `vcs-jj` (`G3-vcs-jj`) | `[x]` | Run `VcsAdapter` end-to-end against both a temp real `git` repo and a temp `.jj/` repo backed by executable `jj` shim (`init-worktree`, `verify-branch`, workspace-isolated `vcs-rollback`, and explicit `--global-op` `jj op restore`) | `detect_vcs_mode` returns `"jj"` on `.jj/`; `verify-branch` exits `0` with `violations == []`; `vcs-rollback` exits `0` with `{"ok": true}` invoking isolated reset by default and `jj op restore <op_id>` under `--global-op`; `pre_tool_guard` blocks `.jj/**` and `jj git push` | `.evidence/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/g3-vcs-jj.txt` |
| `interop` (`G3-interop`) | `[x]` | Run `validate-context.mjs --strict` against temp repos using Spec Kit (`.specify/`), Kiro (`.kiro/specs/`), Beads (`.beads/issues.jsonl`), and a temp git repo with `code_refs` churn `> 50` lines since `verified_commit` | Single declared backend exits `0` (`errors=0, warnings=0`); dual active trackers exit `1` (`CTX-015`); stale `code_refs` exits `1` under `--strict` with `CTX-017` warning and exits `0` with `--no-git-drift` | `.evidence/2026-12-20-slice-3-otel-finops-failover-and-vcs-interop/g3-interop.txt` |
