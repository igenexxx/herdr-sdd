#!/usr/bin/env python3
"""Deterministic SDLC marathon guard for herdr-orchestrate (hydrate, verify-branch, handoff, safety, vcs)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from branch_guard import (
    DEFAULT_IMMUTABLE_GLOBS,
    SKIP_TOKENS,
    _read_json_optional,
    matches_any_glob,
    verify_branch,
)
from capacity_guard import (
    enforce_init_worktree_capacity,
    register_capacity_subcommands,
    terminal_cleanup_hint,
)
from event_log import locked_state_update, rebuild_state, record_event
from failover_router import (
    apply_failover_routing,
    emit_failover_events_unlocked,
    merge_blocked_kinds,
)
from model_router import (
    ModelRoutingConfigError,
    ProbeFn,
    build_probe_report,
    load_routing_config,
)
from remote_machine import register_remote_subcommands, validate_unit_remote_fields
from safety_hooks import init_worktree
from session_hibernate import register_hibernate_subcommands
from vcs_adapter import VALID_VCS_MODES, VcsError, vcs_rollback

__all__ = [
    "DEFAULT_IMMUTABLE_GLOBS", "DONE_STATUSES", "SKIP_TOKENS",
    "compute_ready_units", "hydrate_state", "init_worktree", "main", "matches_any_glob",
    "rebuild_state", "record_event", "resolve_models_in_state", "vcs_rollback", "verify_branch", "write_handoff",
]

DONE_STATUSES = frozenset({"merged", "done"})
_PLAN_UNIT_KEYS: tuple[str, ...] = (
    "id", "title", "role", "mode", "dependsOn", "ownedPaths", "readRoute", "verifyCmds",
    "requiredGates", "browserGate", "kind", "modelTier", "model", "effort",
    "subagentPolicy", "allowImmutableEdits", "budgetUsd", "fallbackKinds", "machine", "remoteCwd",
    "slotWeight", "workerMcpProfile",
)
_PLAN_CAP_KEYS: tuple[str, ...] = ("maxLiveWorkers", "maxGlobalAgents", "minAvailableMemMb", "reapMergedAfterSec", "workerMcpProfile")
_RESOLVE_OUTPUT_KEYS: tuple[str, ...] = (
    "id", "kind", "modelTier", "model", "effort", "fallbackModel",
    "launchFlags", "autoApproveFlags", "failoverFromKind", "failoverExhausted",
)
_read_json = _read_json_optional


def compute_ready_units(units: Sequence[Mapping[str, Any]]) -> list[str]:
    done_ids = {str(u["id"]) for u in units if u.get("id") and str(u.get("status", "")) in DONE_STATUSES}
    return [
        str(u["id"]) for u in units
        if u.get("id") and str(u.get("status", "pending")) == "pending"
        and all(str(dep) in done_ids for dep in (u.get("dependsOn") or []))
    ]


def _merge_plan_unit(pu: Mapping[str, Any], existing: Mapping[str, Any]) -> dict[str, Any]:
    validate_unit_remote_fields(pu)
    pins = {f"{k}Pinned": True for k in ("kind", "modelTier", "model", "effort") if pu.get(k)}
    return {
        "status": "pending", "attempts": 0, "negativeConstraints": [],
        **existing, **{k: pu[k] for k in _PLAN_UNIT_KEYS if k in pu}, **pins,
    }


def hydrate_state(
    plan_path: Path, state_path: Path, *, default_kind: str | None = None,
    config_path: Path | None = None, probe_fn: ProbeFn | None = None,
    blocked_models: frozenset[str] = frozenset(), blocked_kinds: Sequence[str] | AbstractSet[str] = (),
    resolve_models: bool = True, refresh_harnesses: bool = False,
) -> dict[str, Any]:
    plan = _read_json(plan_path)
    if not plan or not isinstance(plan.get("units"), list):
        raise ValueError(f"Invalid plan.json at {plan_path}")
    cfg = load_routing_config(config_path) if resolve_models else None

    def _update(state: dict[str, Any]) -> dict[str, Any]:
        existing = {str(u["id"]): dict(u) for u in (state.get("units") or []) if isinstance(u, Mapping) and u.get("id")}
        hydrated = [_merge_plan_unit(pu, existing.get(str(pu["id"]), {})) for pu in plan["units"] if isinstance(pu, Mapping) and pu.get("id")]
        kind = default_kind or state.get("defaultKind") or plan.get("defaultKind")
        merged_blocked = merge_blocked_kinds(state.get("blockedKinds"), blocked_kinds)
        plan_fallbacks = list(plan["fallbackKinds"]) if "fallbackKinds" in plan else list(state.get("fallbackKinds") or (cfg.get("defaultFallbackKinds", []) if cfg else []))
        vcs_mode = str(plan["vcsMode"]) if "vcsMode" in plan else str(state.get("vcsMode", "auto"))
        failover_events: list[dict[str, Any]] = []
        if resolve_models and cfg is not None:
            kind = kind or cfg["defaultKind"]
            hydrated, failover_events = apply_failover_routing(
                hydrated, cfg=cfg, default_kind=kind, blocked_models=blocked_models,
                blocked_kinds=merged_blocked, plan_fallback_kinds=plan_fallbacks,
                probe_fn=probe_fn, cache_path=state_path.parent / "harness-capabilities.json",
                refresh_harnesses=refresh_harnesses,
            )
        next_state = {
            "leadShift": int(state.get("leadShift", 1)), "ownedTabs": list(state.get("ownedTabs", [])),
            "ownedPanes": list(state.get("ownedPanes", [])), "sessions": list(state.get("sessions", [])),
            "processes": list(state.get("processes", [])), **state,
            **({"defaultKind": kind} if kind else {}),
            **({"budgetUsd": plan["budgetUsd"]} if "budgetUsd" in plan else {}),
            **{k: plan[k] for k in _PLAN_CAP_KEYS if k in plan},
            "fallbackKinds": plan_fallbacks, "vcsMode": vcs_mode, "blockedKinds": merged_blocked,
            "changeSlug": plan.get("changeSlug", ""), "planPath": str(plan_path),
            "tier": plan.get("tier", "M"), "baseBranch": plan.get("baseBranch", "main"),
            "immutablePaths": list(plan.get("immutablePaths", [])),
            "globalVerifyCmds": list(plan.get("globalVerifyCmds", [])), "units": hydrated,
        }
        emit_failover_events_unlocked(state_path, failover_events, merged_blocked)
        return next_state

    next_state, _ = locked_state_update(state_path, _update, event_type="state.hydrate", actor="lead")
    return {
        "ok": True, "changeSlug": next_state["changeSlug"], "statePath": str(state_path),
        "totalUnits": len(next_state["units"]), "readyUnits": compute_ready_units(next_state["units"]),
    }


def resolve_models_in_state(
    state_path: Path, *, default_kind: str | None = None, unit_id: str | None = None,
    escalate: bool = False, blocked_models: frozenset[str] = frozenset(),
    blocked_kinds: Sequence[str] | AbstractSet[str] = (),
    config_path: Path | None = None, probe_fn: ProbeFn | None = None, refresh_harnesses: bool = False,
) -> dict[str, Any]:
    cfg = load_routing_config(config_path)

    def _update(state: dict[str, Any]) -> dict[str, Any]:
        if not state or not isinstance(state.get("units"), list):
            raise ValueError(f"Missing or invalid state.json at {state_path}")
        kind = default_kind or state.get("defaultKind") or cfg["defaultKind"]
        merged_blocked = merge_blocked_kinds(state.get("blockedKinds"), blocked_kinds)
        updated, failover_events = apply_failover_routing(
            state["units"], cfg=cfg, default_kind=kind, blocked_models=blocked_models,
            blocked_kinds=merged_blocked, plan_fallback_kinds=state.get("fallbackKinds") or (),
            target_unit_id=unit_id, force_escalate=escalate, probe_fn=probe_fn,
            cache_path=state_path.parent / "harness-capabilities.json", refresh_harnesses=refresh_harnesses,
        )
        next_state = {**state, "defaultKind": kind, "blockedKinds": merged_blocked, "units": updated}
        emit_failover_events_unlocked(state_path, failover_events, merged_blocked)
        return next_state

    next_state, _ = locked_state_update(state_path, _update, event_type="models.resolve", actor="lead", unit_id=unit_id)
    return {
        "ok": True, "defaultKind": next_state["defaultKind"],
        "blockedKinds": list(next_state.get("blockedKinds", [])),
        "units": [{k: u.get(k) for k in _RESOLVE_OUTPUT_KEYS} for u in next_state["units"]],
    }


def _units_by_status(units: Sequence[Mapping[str, Any]], wanted: AbstractSet[str]) -> list[str]:
    return [f"{u.get('id')} ({u.get('role', '?')})" for u in units if str(u.get("status", "")) in wanted]


def write_handoff(state_path: Path, out_path: Path, decisions_path: Path | None = None, note: str = "") -> dict[str, Any]:
    def _update(state: dict[str, Any]) -> dict[str, Any]:
        if not state:
            raise ValueError(f"Missing or empty state.json at {state_path}")
        return {**state, "leadShift": int(state.get("leadShift", 1)) + 1}

    state, _ = locked_state_update(state_path, _update, event_type="lead.handoff", actor="lead")
    next_shift = int(state["leadShift"])
    units = [u for u in (state.get("units") or []) if isinstance(u, Mapping)]
    ready = compute_ready_units(units)
    dec_tail = decisions_path.read_text(encoding="utf-8").splitlines()[-10:] if (decisions_path and decisions_path.is_file()) else []
    md_lines = [
        f"# Lead Shift Handoff — Shift #{next_shift}",
        f"- Change: `{state.get('changeSlug') or 'ad-hoc'}` | Tier: `{state.get('tier', '?')}` | Base: `{state.get('baseBranch', 'main')}`",
        f"- Merged/Done: {', '.join(_units_by_status(units, DONE_STATUSES)) or 'none'}",
        f"- Active: {', '.join(_units_by_status(units, {'running', 'briefed', 'review'})) or 'none'}",
        f"- Blocked/Failed: {', '.join(_units_by_status(units, {'blocked', 'failed'})) or 'none'}",
        f"- Ready Next Wave: {', '.join(ready) or 'none'}",
        *(["", f"## Note\n{note}"] if note else []),
        *(["", "## Recent Decisions", *dec_tail] if dec_tail else []),
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(md_lines[:60]) + "\n", encoding="utf-8")
    return {"ok": True, "leadShift": next_shift, "handoffPath": str(out_path), "readyUnits": ready}


def _parse_json_obj(raw: str | None, flag: str) -> dict[str, Any] | None:
    if raw is None:
        return None
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise TypeError(f"{flag} must be a JSON object")
    return parsed


def _emit_json(res: Mapping[str, Any], rc: int = 0) -> int:
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return rc


def _cmd_hydrate(args: argparse.Namespace) -> int:
    return _emit_json(hydrate_state(
        Path(args.plan), Path(args.state), default_kind=args.kind, config_path=Path(args.model_config) if args.model_config else None,
        blocked_models=frozenset(args.blocked_model or ()), blocked_kinds=tuple(args.blocked_kind or ()), refresh_harnesses=bool(args.refresh_harnesses),
    ))


def _cmd_resolve_models(args: argparse.Namespace) -> int:
    return _emit_json(resolve_models_in_state(
        Path(args.state), default_kind=args.kind, unit_id=args.unit, escalate=bool(args.escalate),
        blocked_models=frozenset(args.blocked_model or ()), blocked_kinds=tuple(args.blocked_kind or ()),
        refresh_harnesses=bool(args.refresh_harnesses), config_path=Path(args.model_config) if args.model_config else None,
    ))


def _cmd_probe_harness(args: argparse.Namespace) -> int:
    cfg = load_routing_config(Path(args.model_config) if args.model_config else None)
    return _emit_json(build_probe_report(
        cfg=cfg, kind=args.kind, all_installed=bool(args.all_installed), worktree_dir=args.worktree,
        cache_path=Path(args.cache) if args.cache else None, refresh=bool(args.refresh),
    ))


def _cmd_verify_branch(args: argparse.Namespace) -> int:
    res = verify_branch(
        base=args.base, worktree=Path(args.worktree), plan_path=Path(args.plan) if args.plan else None,
        unit_id=args.unit, allow_immutable=bool(args.allow_immutable), vcs_mode=args.vcs_mode,
    )
    return _emit_json(res, 0 if res["ok"] else 1)


def _cmd_handoff(args: argparse.Namespace) -> int:
    return _emit_json(write_handoff(Path(args.state), Path(args.out), Path(args.decisions) if args.decisions else None, note=args.note))


def _cmd_record_event(args: argparse.Namespace) -> int:
    unit_patch = _parse_json_obj(args.unit_patch, "--unit-patch")
    res = record_event(
        Path(args.state), event_type=args.type, actor=args.actor, unit_id=args.unit,
        state_patch=_parse_json_obj(args.state_patch, "--state-patch"), unit_patch=unit_patch,
        payload=_parse_json_obj(args.payload, "--payload"), events_path=Path(args.events) if args.events else None,
    )
    if unit_patch and (hint := terminal_cleanup_hint(_read_json(Path(args.state)), args.unit, unit_patch)):
        res = {**res, "cleanupHint": hint}
    return _emit_json(res)


def _cmd_rebuild_state(args: argparse.Namespace) -> int:
    return _emit_json(rebuild_state(Path(args.state), Path(args.events) if args.events else None))


def _cmd_init_worktree(args: argparse.Namespace) -> int:
    gate = enforce_init_worktree_capacity(args)
    if not gate.get("ok"):
        return _emit_json(gate, 2)
    res = init_worktree(
        plan_path=Path(args.plan), unit_id=args.unit, worktree=Path(args.worktree), branch=args.branch, base=args.base,
        kind=args.kind, use_herdr_worktree=bool(args.use_herdr_worktree), no_sandbox=bool(args.no_sandbox),
        vcs_mode=args.vcs_mode, decisions_path=Path(args.decisions) if args.decisions else None,
        state_path=Path(args.state) if args.state else None,
    )
    return _emit_json({**res, "warnings": [*res.get("warnings", []), *gate["warnings"]]} if gate.get("warnings") else res)


def _cmd_vcs_rollback(args: argparse.Namespace) -> int:
    return _emit_json(vcs_rollback(
        worktree=Path(args.worktree), target=args.target, vcs_mode=args.vcs_mode,
        global_op=bool(args.global_op), state_path=Path(args.state) if args.state else None,
    ))


_HANDLERS: Mapping[str, Callable[[argparse.Namespace], int]] = {
    "hydrate": _cmd_hydrate, "resolve-models": _cmd_resolve_models, "probe-harness": _cmd_probe_harness,
    "verify-branch": _cmd_verify_branch, "handoff": _cmd_handoff, "record-event": _cmd_record_event,
    "rebuild-state": _cmd_rebuild_state, "init-worktree": _cmd_init_worktree, "vcs-rollback": _cmd_vcs_rollback,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orch-guard", description="Deterministic SDLC marathon guard.")
    sub = parser.add_subparsers(dest="command", required=True)
    specs: tuple[tuple[str, str, tuple[tuple[str, dict[str, Any]], ...]], ...] = (
        ("hydrate", "Compile plan.json into .orchestrator/state.json.", (
            ("--plan", {"required": True}), ("--state", {"default": ".orchestrator/state.json"}), ("--kind", {}),
            ("--blocked-model", {"action": "append", "default": []}), ("--blocked-kind", {"action": "append", "default": []}),
            ("--model-config", {}), ("--refresh-harnesses", {"action": "store_true"}),
        )),
        ("resolve-models", "Resolve or escalate model routing flags in state.json.", (
            ("--state", {"default": ".orchestrator/state.json"}), ("--kind", {}), ("--unit", {}), ("--escalate", {"action": "store_true"}),
            ("--blocked-model", {"action": "append", "default": []}), ("--blocked-kind", {"action": "append", "default": []}),
            ("--model-config", {}), ("--refresh-harnesses", {"action": "store_true"}),
        )),
        ("probe-harness", "Probe live harness CLI --help flags and available models.", (
            ("--kind", {}), ("--all-installed", {"action": "store_true"}), ("--worktree", {}),
            ("--cache", {}), ("--refresh", {"action": "store_true"}), ("--model-config", {}),
        )),
        ("verify-branch", "Verify rebase freshness, immutable paths, scope, and test integrity.", (
            ("--base", {"required": True}), ("--worktree", {"required": True}), ("--plan", {}),
            ("--unit", {}), ("--allow-immutable", {"action": "store_true"}),
            ("--vcs-mode", {"choices": VALID_VCS_MODES, "default": "auto"}),
        )),
        ("handoff", "Increment leadShift and generate compact handoff.md.", (
            ("--state", {"default": ".orchestrator/state.json"}), ("--out", {"default": ".orchestrator/handoff.md"}),
            ("--decisions", {"default": ".orchestrator/decisions.md"}), ("--note", {"default": ""}),
        )),
        ("record-event", "Append an event to events.jsonl and materialize patches into state.json.", (
            ("--state", {"default": ".orchestrator/state.json"}), ("--events", {}), ("--type", {"required": True}),
            ("--actor", {"default": "lead"}), ("--unit", {}), ("--state-patch", {}), ("--unit-patch", {}), ("--payload", {}),
        )),
        ("rebuild-state", "Replay events.jsonl atomically into state.json.", (
            ("--state", {"default": ".orchestrator/state.json"}), ("--events", {}),
        )),
        ("init-worktree", "Create isolated workspace, install Safety 2.0 hooks/sandbox, and record audit events.", (
            ("--plan", {"required": True}), ("--unit", {"required": True}), ("--worktree", {"required": True}),
            ("--branch", {"required": True}), ("--base", {}), ("--kind", {}),
            ("--vcs-mode", {"choices": VALID_VCS_MODES, "default": "auto"}),
            ("--use-herdr-worktree", {"action": "store_true"}), ("--no-sandbox", {"action": "store_true"}),
            ("--retarget", {"action": "store_true"}), ("--skip-capacity-check", {"action": "store_true"}), ("--force-override", {"action": "store_true"}),
            ("--strict-mem", {"action": "store_true"}), ("--offline", {"action": "store_true"}), ("--decisions", {}), ("--state", {}),
        )),
        ("vcs-rollback", "Roll back a git/jj workspace to a target commit ref or global jj op ID.", (
            ("--worktree", {"required": True}), ("--target", {"required": True}),
            ("--vcs-mode", {"choices": VALID_VCS_MODES, "default": "auto"}),
            ("--global-op", {"action": "store_true"}), ("--state", {}),
        )),
    )
    for name, help_text, opts in specs:
        p = sub.add_parser(name, help=help_text)
        for opt, kw in opts:
            p.add_argument(opt, **kw)
    register_remote_subcommands(sub)
    register_capacity_subcommands(sub)
    register_hibernate_subcommands(sub)
    args = parser.parse_args(argv)
    try:
        handler = getattr(args, "handler", None) or _HANDLERS[args.command]
        return handler(args)
    except (ValueError, TypeError, OSError, json.JSONDecodeError, ModelRoutingConfigError, VcsError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
