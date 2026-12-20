---
id: changes/2026-12-20-slice-2-herdr-native-plugin-and-safety/gates
title: "Slice 2 Acceptance Gates & Verification Matrix"
kind: change
status: archived
owns:
  - slice-2-gates
touches_canonical:
  - plan/roadmap
  - architecture/guardrails-and-nfr
code_refs:
  - context/plan/roadmap.md
  - .github/workflows/ci.yml
updated_at: "2026-12-20"
verified_commit: "4592c4b"
---

# Slice 2 Acceptance Gates

[<- Slice 2 README](README.md) | [Spec](spec.md) | [Executable Plan](plan.json)

## 1. Automated Verification Matrix (Mandatory)

- [x] `G2-unit-root` — `python3 -m unittest discover -s tests -v` (100% pass: install, frontmatter + 10-source version parity + `< 24,000` byte `SKILL.md` check, plugin & doctor including Python 3.10 TOML fallback)
- [x] `G2-unit-hud` — `(cd skills/herdr-hud && PYTHONPATH=src python3 -m unittest discover -s tests -v)` (100% pass: socket client, event stream, backoff/fallback, 3-state diff filter, CLI help)
- [x] `G2-unit-orch` — `python3 -m unittest discover -s skills/herdr-orchestrate/tests -v` (100% pass: `event_log` flock concurrency, `pre_tool_guard` all 3 dialects, `safety_hooks`, hardened `branch_guard`)
- [x] `G2-unit-ctx` — `node --test skills/repo-context/scripts/validate-context.test.mjs` (100% pass)
- [x] `G2-unit-guide` — `node --test skills/interactive-architecture-guide/scripts/validate-guide.test.mjs` (100% pass: single & multi-tag linear-time ReDoS, `<!--` rejection, macOS-safe `isInsideDir`, `//` URL/root escape, SVG guards)
- [x] `G2-lint` — `bash -n install.sh && (command -v shellcheck || echo uvx --from shellcheck-py shellcheck)` on `install.sh`, plus `ruff check --isolated plugin skills/herdr-hud/src skills/herdr-hud/tests skills/herdr-orchestrate/scripts skills/herdr-orchestrate/tests tests` (0 errors)
- [x] `G2-context` — `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict` (0 errors, 0 warnings)
- [x] `G2-loc` — Executable check: every non-test source file (`*.py`, `*.mjs`, `*.sh`, `*.html`, `plugin/herdr-sdd-doctor`, `skills/herdr-hud/bin/herdr-hud`) is `<= 350` LOC and every `skills/repo-context/scripts/**/*.mjs` non-test file is `<= 250` LOC:
  ```bash
  python3 -c 'import pathlib,sys; bad=[f"{len(p.read_text().splitlines())}:{p}" for p in sorted(pathlib.Path(".").rglob("*")) if p.is_file() and not any(x.startswith(".") or x in ("node_modules","__pycache__","archive") for x in p.parts) and "test" not in p.name and (p.suffix in (".py",".mjs",".sh",".html") or str(p) in ("plugin/herdr-sdd-doctor","skills/herdr-hud/bin/herdr-hud")) and len(p.read_text().splitlines())>(250 if "skills/repo-context/scripts/" in str(p) else 350)]; print("\n".join(bad) or "LOC_OK"); sys.exit(1 if bad else 0)'
  ```

## 2. Live Integration & Adversarial Gates

Store all live evidence artifacts under `.evidence/2026-12-20-slice-2-herdr-native-plugin-and-safety/` (git-excluded).

| Gate | Status | Live Check | Pass Criteria | Evidence Artifact |
|---|---|---|---|---|
| `socket` (`G2-socket`) | `[x]` | Run `AdaptiveHerdrClient` against live `$HERDR_SOCKET_PATH` for 20 ticks (`snapshot`, `pane_process_info`, `pane_read_visible`) + `HerdrEventStream` subscription smoke test | `socket_calls >= 60`, `subprocess_calls < 5` (0 expected), `events.subscribe` acks `subscription_started` | `.evidence/2026-12-20-slice-2-herdr-native-plugin-and-safety/g2-socket.json` |
| `plugin` (`G2-plugin`) | `[x]` | Run `herdr plugin link .`, `herdr plugin list`, `herdr plugin action list`, `herdr plugin action invoke herdr-sdd.sdd:doctor`, `herdr plugin log`, then unlink before final post-fold link | `herdr-sdd` loaded with `warnings == []`; all 5 actions and 2 panes listed; `sdd:doctor` succeeds | `.evidence/2026-12-20-slice-2-herdr-native-plugin-and-safety/g2-plugin.txt` |
| `hooks` (`G2-hooks`) | `[x]` | Run `pre_tool_guard.py` against adversarial payloads (out-of-scope write, `immutablePaths`, `.git`/`.agents` control-plane tamper, symlink escape, secret read, `git -C . push`, readonly write, malformed stdin JSON) plus allowed `.orchestrator/report-u01-dev.md` in `--dialect claude`, `--dialect copilot`, and `--dialect agy` | `claude`/`copilot`: exit `2` on every blocked/malformed payload, exit `0` on allowed; `agy`: exit `0` + `{"decision":"deny"}` on blocked/malformed, `{}` on allowed | `.evidence/2026-12-20-slice-2-herdr-native-plugin-and-safety/g2-hooks.txt` |
| `doctor` (`G2-doctor`) | `[x]` | Run `python3 plugin/doctor.py --json` | Valid JSON with required keys reporting all 24 harnesses, 18 integrations, functional sandbox probe, and plugin status | `.evidence/2026-12-20-slice-2-herdr-native-plugin-and-safety/g2-doctor.json` |
| `agy-skill` (`G2-agy-skill`) | `[x]` | Run `agy plugin validate .` | 0 warnings for any `skills/*/SKILL.md` body size (`< 24,000` bytes; root `AGENTS.md` warning is expected per `CTX-012`) | `.evidence/2026-12-20-slice-2-herdr-native-plugin-and-safety/g2-agy-skill.txt` |
