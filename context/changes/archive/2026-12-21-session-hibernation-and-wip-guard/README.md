---
id: "changes/2026-12-21-session-hibernation-and-wip-guard/README"
title: "Change: Session-ID Worker Hibernation, Strict Override Guard & Tier-M Live WIP HUD"
kind: change
status: completed
touches_canonical:
  - architecture/architecture
  - architecture/data-contracts
  - architecture/guardrails-and-nfr
  - architecture/conventions
invariants_preserved:
  - "Zero external pip/npm runtime dependencies (Python 3.10+ stdlib, Node 20+ ESM)"
  - "Every non-test source file <= 350 LOC (skills/repo-context/scripts/** <= 249 LOC)"
  - "Every skills/*/SKILL.md strictly < 24,000 bytes"
  - "Never close Lead, HUD, watchdog, or OTLP panes; never kill -9 or rm -rf active worktrees; never touch unowned panes/tabs"
  - "Backward compatibility for existing plan.json v1.0 files and .orchestrator/state.json records without hibernatedSessions"
code_refs:
  - skills/herdr-orchestrate/scripts/session_hibernate.py
  - skills/herdr-orchestrate/scripts/orch-guard.py
  - skills/herdr-orchestrate/scripts/capacity_guard.py
  - skills/herdr-orchestrate/scripts/capacity_probes.py
  - skills/herdr-orchestrate/scripts/capacity_slots.py
  - skills/herdr-orchestrate/scripts/harness_probe.py
  - skills/herdr-orchestrate/config/model-routing.json
  - skills/herdr-orchestrate/SKILL.md
  - skills/herdr-hud/src/herdr_hud/resource_guard.py
  - skills/herdr-hud/src/herdr_hud/resource_view.py
  - skills/herdr-hud/src/herdr_hud/sdd.py
  - skills/herdr-hud/src/herdr_hud/canvas.py
  - skills/herdr-hud/src/herdr_hud/runner.py
  - skills/herdr-hud/SKILL.md
updated_at: "2026-12-21"
verified_commit: "a6604ce"
---

# Change: Session-ID Worker Hibernation, Strict Override Guard & Tier-M Live WIP HUD

[<- Context Index](../../../index.md) · [Spec](spec.md) · [Gates](gates.md) · [Report](report.md) · [Executable Plan](plan.json)

## 1. Goal & Scope

Resolve the live production contradiction observed on `2026-12-21` during a `Tier M` `herdr-orchestrate` run (`agent-memory`, 10 units):
- Lead parked two already-`merged` Wave 3 dev panes (`await-gate`) in RAM to keep rework context warm while launching three parallel Wave 4 gate panes, producing `5/3` workspace workers (`8/6` global agents, ~500 MiB + 12–21 child MCP processes per idle pane).
- Because `SKILL.md` §6 told Lead to keep `dev-*` panes open in `await-gate` while `init-worktree --skip-capacity-check` silently bypassed admission control even when `reapableMergedPanes` was non-empty, the new `Worker Lifecycle & OOM Guard` was completely bypassed.
- Because `Tier M` does not launch a dedicated `herdr-hud watch` tab, `hud_state["watchdog"]` stayed empty and the Top HUD displayed zero `⚠ WIP 5/3` warning.
- Meanwhile, keeping a local CLI process open in RAM does **not** extend LLM server-side prompt cache TTL; closing the pane after saving its Herdr `agent_session.value` UUID (`agy --conversation <id>` / `claude --resume <id>`) frees 100% of local RAM/MCP children while preserving full conversation history and allowing prompt-cache prefix hits on identical launch flags within TTL.

**Three cohesive layers delivered in this change:**
1. **Session-ID Hibernation & Resume Planning (`skills/herdr-orchestrate/scripts/session_hibernate.py`, Unit `u01`):**
   - Persist `state.json["hibernatedSessions"][unitId]` (`sessionId`, `kind`, `model`, `effort`, `launchFlags`, `autoApproveFlags`, `sandboxFlags`, `worktree`, `branch`, `role`, `hibernatedAt`, `reason`) via `orch-guard.py hibernate-slot` (and `release-slot --action hibernate`), auto-discovering `agent_session.value` from `herdr agent list` when not passed explicitly.
   - Discover harness resume flags dynamically via `harness_probe.py` (`resumeFlag` in `flagProbes` + `model-routing.json`) and expose `orch-guard.py resume-plan --unit <uid>` returning prefix-preserving argv flags (or clean `fallbackFresh: true` when a harness lacks resume-by-ID).
   - Update `herdr-orchestrate/SKILL.md` and `references/` to replace live `await-gate` parking after `merged` with Session-ID Hibernation.
2. **Fail-Closed Override Guard When Reapable Panes Exist (`capacity_probes.py`, `capacity_guard.py`, Unit `u01`):**
   - Reject `--skip-capacity-check` on `init-worktree` and `claim-slot` with `REAPABLE_PANES_PRESENT` whenever live idle panes mapped to terminal units (`merged`/`done`/`failed`/`skipped`) are still open, requiring Lead to hibernate/close them first or pass explicit `--force-override` (audited with `reapableCount` in `decisions.md` and `events.jsonl`).
3. **Watchdog-Independent Live WIP & Hibernation Badges in Top HUD (`skills/herdr-hud/src/herdr_hud/resource_view.py`, `sdd.py`, `canvas.py`, `runner.py`, `resource_guard.py`, Unit `u02`):**
   - Compute zero-subprocess live workspace/global WIP and `reapable_count` directly from the `herdr_snapshot` already fetched by `HudRunner.render_once()`, rendering `⚠ WIP <live>/<max>` (plus idle-reapable hint) and `💤 <N> hib` in the SDD header on **all tiers (`S`/`M`/`L`)** even when `herdr-hud watch` is not running.
   - Recognize slot status `"hibernated"` cleanly in `resource_guard.py` and `capacity_slots.py` so hibernated slots never count against live WIP caps or trigger false reaper/capacity errors.

## 2. Decisions (Do Not Reopen Mid-Build)

| # | Decision | Rationale |
|---|---|---|
| D1 | Place hibernation & resume logic in a dedicated submodule `skills/herdr-orchestrate/scripts/session_hibernate.py` (`<= 280` LOC) and HUD live-WIP rendering helper in `skills/herdr-hud/src/herdr_hud/resource_view.py` (`<= 180` LOC) | Keeps `orch-guard.py` (`348`), `capacity_guard.py` (`298`), `capacity_probes.py` (`281`), `sdd.py` (`344`), `runner.py` (`346`), `canvas.py` (`310`), and `resource_guard.py` (`333`) strictly `<= 350` LOC. |
| D2 | Validate `sessionId` strictly (`^[A-Za-z0-9][A-Za-z0-9._:-]{3,127}$`, no leading `-`, no control chars or whitespace) and never construct shell strings | Prevents flag/argument injection when `resume-plan` returns argv tokens for `herdr agent start ... -- <resumeFlags>`. |
| D3 | Discover `resumeFlag` dynamically via `harness_probe.py` `flagProbes` (`--conversation`, `--resume`) backed by `model-routing.json`, degrading cleanly to `fallbackFresh: true` for harnesses without CLI resume-by-ID | Avoids hardcoding fragile CLI flags across 24 harnesses while supporting `agy` (`--conversation`) and `claude` (`--resume`) out of the box. |
| D4 | Keep Top HUD live-WIP computation strictly in-memory over `herdr_snapshot` + `orch_state` + `plan` (zero `ps`/`vm_stat`/subprocess calls in `HudRunner.render_once()`) | Preserves `< 200 ms` 1 Hz HUD render budget and avoids leaking child `args` or stalling the TUI loop. |
| D5 | Preserve `hibernatedSessions` as an additive optional dict in `state.json` (plus compact summary entries in `sessions[]`) | Guarantees 100% backward compatibility with existing `.orchestrator/state.json` files and `plan.json` v1.0 schemas. |

## 3. Out of Scope & Do Not Touch
- Auto-executing `herdr pane close` or `herdr agent start` directly inside `orch-guard.py` (keeps `orch-guard.py` a pure state/plan/guard engine while Lead or `herdr-hud watch` executes pane mutations).
- Changing `skills/repo-context/**`, `install.sh`, `herdr-plugin.toml`, `mcp_server/**`, `plugin/**`, or `skills/interactive-architecture-guide/**`.
- Modifying `plan.json` schema v1.0 (no new required or optional `plan.json` keys needed).

## 4. Execution Waves (`plan.json`)

| Wave | Units | Parallelism | Focus |
|---|---|---|---|
| **Wave 1** | `u01`, `u02` | 2 disjoint `write` tabs | Session-ID hibernation, `resume-plan`, `REAPABLE_PANES_PRESENT` override guard & docs (`u01`); Watchdog-independent Tier-M live WIP + `💤 hib` HUD badges & `"hibernated"` slot awareness (`u02`) |
| **Wave 2** | `u03`, `u04` | 2 `readonly` tabs | Full QA matrix + live `G6` hibernation/WIP gates (`u03`) & adversarial security/LOC/contract review (`u04`) |
| **Wave 3** | `u05` | 1 `write` tab | Fold verified deltas into canonical docs in `touches_canonical`, refresh `verified_commit`, archive with `report.md` |

## 5. Fold-In Checklist (Mandatory on Completion)
1. Run read-only `verify` comparing `git diff` against every `ADDED` / `MODIFIED` requirement in `spec.md` and every task/gate in `gates.md`.
2. Apply deltas to all canonical docs in `touches_canonical` (`updated_at >= 2026-12-21`, updated `verified_commit` and `code_refs`).
3. Move raw gate logs to `.evidence/2026-12-21-session-hibernation-and-wip-guard/`; write concise `report.md`, set `status: completed`, and archive folder to `context/changes/archive/2026-12-21-session-hibernation-and-wip-guard/`.
4. Run `node skills/repo-context/scripts/validate-context.mjs --repo . --mode active --strict`.
