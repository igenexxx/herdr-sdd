---
id: "changes/2026-12-20-slice-2-herdr-native-plugin-and-safety/report"
title: "Completion Report: Slice 2 — Herdr Native Plugin, Socket Subscriptions & Safety 2.0"
kind: change
status: archived
touches_canonical:
  - index
  - plan/roadmap
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
  - discussion/open-questions
updated_at: "2026-12-20"
verified_commit: "4592c4b"
---

# Completion Report: Slice 2 — Herdr Native Plugin, Socket Subscriptions & Safety 2.0

[<- Change Overview](README.md) · [Spec](spec.md) · [Gates](gates.md) · [Plan](plan.json)

- **Status:** `archived` (folded into canonical `context/` and archived)
- **Verified Commit:** `4592c4b` (`104f143..4592c4b`, 8 commits across `09aaca4`, `u01`–`u05`, `u05-fix`, and `u02-fix`)
- **QA Verdict (`u06`):** `PASS` (`175/175` automated tests + all 5 live Gate `G2` checks)
- **Review Verdict (`u07`):** `PASS` after `u02-fix` (`0` Blocker, `0` Major remaining; `4` non-blocking follow-ups tracked in Slice 3)

## 1. Delivered Commits

| Unit | Commit | Scope Summary |
|---|---|---|
| Stage 0 | `09aaca4` | Slice 2 change pack + measured live Stage 0 spikes `T1`–`T3` |
| `u03` | `263c52b` | `interactive-architecture-guide`: linear `<script(?=[/\s>])` parser, raw `<!--` rejection, macOS-safe `isInsideDir`, `//` URL/root containment, SVG `num()`/`&#39;`/`getTotalLength()` guards, Node `>=20.0.0` `engines` parity (`24/24` guide tests) |
| `u04` | `ee6bb11` | Native `herdr-plugin.toml` (Zero-Churn Option A: 5 actions, 2 panes, 2 link handlers, 0 warnings), `plugin/{herdr_sdd_plugin.py,doctor.py,harness_audit.py,toml_subset.py,herdr-sdd-doctor}` (24 harnesses, 18 integrations, 9 skill roots, 4 safety tiers, Python `3.10` TOML fallback) |
| `u01` | `6553ebf` | `herdr-hud`: `socket_client.py` (Protocol 22 `AF_UNIX` NDJSON, `st_uid` + 8 MiB cap, `AdaptiveHerdrClient` backoff/fallback), `event_stream.py` (`HerdrEventStream`), `watchdog_filters.py` (3-state diff filter), `--transport`, `sdd.py` `^G\d+-` gate pill strip (`52/52` HUD tests) |
| `u02` | `43106aa` | `herdr-orchestrate`: `event_log.py` (`fcntl.flock` `.state.lock` + 2-primitive materializer), `pre_tool_guard.py`, `safety_hooks.py`, `orch-guard.py` (`init-worktree`, `record-event`, `rebuild-state`), hardened `branch_guard.py` (`PLAN_NOT_FOUND`, `UNKNOWN_UNIT`, `DIRTY_WORKTREE`, `READONLY_UNIT_MODIFIED`, `SYMLINK_ESCAPE`, hunk-aware `+++`/`---`) |
| `u05` | `44cddb0` | Split `skills/herdr-orchestrate/SKILL.md` (`39,816 B` -> `20,102 B`, `< 24 KB`) + 3 `references/`; upgraded `install.sh` (`298` LOC, `$HOME`-relative map, `herdr-sdd-doctor` symlink, `--no-plugin`, `doctor.py --fix-integrations`); 10-source `"1.0.0"` parity; CI `G2-loc` + smoke checks; synced `README.md` & `docs/herdr-sdd-guide.md` |
| `u05-fix` | `881abdc` | Removed Python `3.12+` f-string backslashes in `tests/test_install.py` + enforced `ruff --target-version py310` in CI (`31/31` root tests) |
| `u02-fix` | `4592c4b` | Extracted `skills/herdr-orchestrate/scripts/shell_guard.py` (`334` LOC) closing all 4 `u07` Major `M-01` bypass families (`(...)` subshells, `$()`/backticks/`<(curl)`, `sh`/`bash -c`/`eval`/`env -S`, `{}`/`!`/wrappers `nohup`/`exec`/`time`/`timeout`/`sudo`) + `m-03` `branch_guard.py` `--base` leading-dash & empty-plan `UNKNOWN_UNIT` (`37/37` orch tests) |

## 2. Verification & Gate Evidence

- **Automated Suites (`175/175` passed):** `bash -n install.sh`, `shellcheck install.sh` (0 errors), `ruff check --isolated --target-version py310` (0 errors), `tests` (`31`), `herdr-hud/tests` (`52`), `herdr-orchestrate/tests` (`37`), `validate-context.test.mjs` (`31`), `validate-guide.test.mjs` (`24`), `LOC_OK` (all non-test source `<= 350` LOC; `repo-context/scripts/** <= 250` LOC).
- **Live Gates (`G2` passed):** raw evidence stored under `.evidence/2026-12-20-slice-2-herdr-native-plugin-and-safety/`:
  - `G2-socket`: `60` socket calls / `0` CLI forks in `119 ms`, `events.subscribe` acked `subscription_started`.
  - `G2-plugin`: `herdr plugin link .` loaded with `0` warnings; all 5 actions + 2 panes listed; `sdd:doctor` exit `0`.
  - `G2-hooks`: `36/36` core vectors + `48` `M-01` shell-bypass vectors verified across `agy`, `claude`, and `copilot`.
  - `G2-doctor`: `python3 plugin/doctor.py --json` reported all `24` harnesses, `18` integrations, and live functional `bwrap`.
  - `G2-agy-skill`: `0` `SKILL.md` size warnings across all 4 skills (`< 24,000` bytes).

## 3. Folded Canonical Docs & Slice 3 Follow-Ups

- Folded into: `AGENTS.md`, `context/index.md`, `context/plan/roadmap.md`, `context/architecture/architecture.md`, `context/architecture/data-contracts.md`, `context/architecture/guardrails-and-nfr.md`, `context/architecture/conventions.md`, and `context/discussion/open-questions.md`.
- **Tracked Slice 3 Non-Blocking Follow-Ups (`u07`):**
  1. `m-01`: Broaden `EXTERNAL_URL_RE` in `skills/interactive-architecture-guide/scripts/lib/rules.mjs` to `/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i` so `data:`/`file:`/`javascript:` URI schemes are also rejected.
  2. `m-02`: Replace `html.matchAll(SCRIPT_TAG_RE)` in `skills/interactive-architecture-guide/scripts/lib/parser.mjs` `extractScriptBlocks` with a sequential `SCRIPT_OPEN_RE`/`SCRIPT_CLOSE_RE` cursor loop.
  3. `N-01`: Filter leading-`-` `paneId`/`tabId` in `plugin/herdr_sdd_plugin.py` `_find_blocked_in_state`.
  4. `N-02`: Bump internal Node skill `package.json` `"version"` fields (`0.1.0`/`0.2.0` -> `"1.0.0"`).

## 4. Residual Risks

- `skills/herdr-orchestrate/scripts/shell_guard.py` (`334` LOC) and `branch_guard.py` sit near the `350` LOC ceiling; Slice 3 changes should extract helpers rather than appending in place.
- Ubuntu 24.04+ AppArmor user-namespace restrictions can disable unprivileged `bwrap`; `safety_hooks.py` and `doctor.py` probe functionally and degrade cleanly to `hook-only` with warnings.
- `.github/workflows/ci.yml` macOS legs (`macos-latest`) execute on GitHub Actions upon push/PR.
