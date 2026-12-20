#!/usr/bin/env python3
"""Deterministic SDLC marathon guard for herdr-orchestrate (hydrate, verify-branch, handoff)."""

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
from harness_probe import _write_json_atomic
from model_router import (
    ModelRoutingConfigError,
    ProbeFn,
    apply_routing_to_units,
    build_probe_report,
    load_routing_config,
)

__all__ = [
    "DEFAULT_IMMUTABLE_GLOBS", "DONE_STATUSES", "SKIP_TOKENS",
    "compute_ready_units", "hydrate_state", "main", "matches_any_glob",
    "resolve_models_in_state", "verify_branch", "write_handoff",
]

DONE_STATUSES = frozenset({"merged", "done"})
_PLAN_UNIT_KEYS: tuple[str, ...] = (
    "id", "title", "role", "mode", "dependsOn", "ownedPaths", "readRoute", "verifyCmds",
    "requiredGates", "browserGate", "kind", "modelTier", "model", "effort",
    "subagentPolicy", "allowImmutableEdits",
)


def _read_json(path: Path) -> dict[str, Any]:
    return _read_json_optional(path)


def compute_ready_units(units: Sequence[Mapping[str, Any]]) -> list[str]:
    done_ids = {str(u["id"]) for u in units if u.get("id") and str(u.get("status", "")) in DONE_STATUSES}
    return [
        str(u["id"])
        for u in units
        if u.get("id")
        and str(u.get("status", "pending")) == "pending"
        and all(str(dep) in done_ids for dep in (u.get("dependsOn") or []))
    ]


def _merge_plan_unit(pu: Mapping[str, Any], existing: Mapping[str, Any]) -> dict[str, Any]:
    pins = {f"{k}Pinned": True for k in ("kind", "modelTier", "model", "effort") if pu.get(k)}
    return {
        "status": "pending", "attempts": 0, "negativeConstraints": [],
        **existing, **{k: pu[k] for k in _PLAN_UNIT_KEYS if k in pu}, **pins,
    }


def hydrate_state(
    plan_path: Path, state_path: Path, *, default_kind: str | None = None,
    config_path: Path | None = None, probe_fn: ProbeFn | None = None,
    blocked_models: frozenset[str] = frozenset(), resolve_models: bool = True,
    refresh_harnesses: bool = False,
) -> dict[str, Any]:
    plan = _read_json(plan_path)
    if not plan or not isinstance(plan.get("units"), list):
        raise ValueError(f"Invalid plan.json at {plan_path}")
    state = _read_json(state_path)
    existing_by_id = {
        str(u["id"]): dict(u) for u in (state.get("units") or []) if isinstance(u, Mapping) and u.get("id")
    }
    hydrated = [
        _merge_plan_unit(pu, existing_by_id.get(str(pu["id"]), {}))
        for pu in plan["units"]
        if isinstance(pu, Mapping) and pu.get("id")
    ]
    kind = default_kind or state.get("defaultKind") or plan.get("defaultKind")
    if resolve_models:
        cfg = load_routing_config(config_path)
        kind = kind or cfg["defaultKind"]
        hydrated = apply_routing_to_units(
            hydrated, cfg=cfg, default_kind=kind, blocked_models=blocked_models,
            probe_fn=probe_fn, cache_path=state_path.parent / "harness-capabilities.json",
            refresh_harnesses=refresh_harnesses,
        )
    next_state = {
        "leadShift": int(state.get("leadShift", 1)), "ownedTabs": list(state.get("ownedTabs", [])),
        "ownedPanes": list(state.get("ownedPanes", [])), "sessions": list(state.get("sessions", [])),
        "processes": list(state.get("processes", [])), **state,
        **({"defaultKind": kind} if kind else {}), "changeSlug": plan.get("changeSlug", ""),
        "planPath": str(plan_path), "tier": plan.get("tier", "M"), "baseBranch": plan.get("baseBranch", "main"),
        "immutablePaths": list(plan.get("immutablePaths", [])),
        "globalVerifyCmds": list(plan.get("globalVerifyCmds", [])), "units": hydrated,
    }
    _write_json_atomic(state_path, next_state)
    return {
        "ok": True, "changeSlug": next_state["changeSlug"], "statePath": str(state_path),
        "totalUnits": len(hydrated), "readyUnits": compute_ready_units(hydrated),
    }


def resolve_models_in_state(
    state_path: Path, *, default_kind: str | None = None, unit_id: str | None = None,
    escalate: bool = False, blocked_models: frozenset[str] = frozenset(),
    config_path: Path | None = None, probe_fn: ProbeFn | None = None, refresh_harnesses: bool = False,
) -> dict[str, Any]:
    state = _read_json(state_path)
    if not state or not isinstance(state.get("units"), list):
        raise ValueError(f"Missing or invalid state.json at {state_path}")
    cfg = load_routing_config(config_path)
    kind = default_kind or state.get("defaultKind") or cfg["defaultKind"]
    updated = apply_routing_to_units(
        state["units"], cfg=cfg, default_kind=kind, blocked_models=blocked_models,
        target_unit_id=unit_id, force_escalate=escalate, probe_fn=probe_fn,
        cache_path=state_path.parent / "harness-capabilities.json", refresh_harnesses=refresh_harnesses,
    )
    _write_json_atomic(state_path, {**state, "defaultKind": kind, "units": updated})
    keys = ("id", "kind", "modelTier", "model", "effort", "fallbackModel", "launchFlags", "autoApproveFlags")
    return {"ok": True, "defaultKind": kind, "units": [{k: u.get(k) for k in keys} for u in updated]}


def _units_by_status(units: Sequence[Mapping[str, Any]], wanted: AbstractSet[str]) -> list[str]:
    return [f"{u.get('id')} ({u.get('role', '?')})" for u in units if str(u.get("status", "")) in wanted]


def write_handoff(state_path: Path, out_path: Path, decisions_path: Path | None = None, note: str = "") -> dict[str, Any]:
    state = _read_json(state_path)
    if not state:
        raise ValueError(f"Missing or empty state.json at {state_path}")
    next_shift = int(state.get("leadShift", 1)) + 1
    state["leadShift"] = next_shift
    _write_json_atomic(state_path, state)

    units = [u for u in (state.get("units") or []) if isinstance(u, Mapping)]
    ready = compute_ready_units(units)
    dec_tail = (
        decisions_path.read_text(encoding="utf-8").splitlines()[-10:]
        if decisions_path and decisions_path.is_file()
        else []
    )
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


def _cmd_hydrate(args: argparse.Namespace) -> int:
    res = hydrate_state(
        Path(args.plan), Path(args.state), default_kind=args.kind,
        config_path=Path(args.model_config) if args.model_config else None,
        blocked_models=frozenset(args.blocked_model or ()), refresh_harnesses=bool(args.refresh_harnesses),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def _cmd_resolve_models(args: argparse.Namespace) -> int:
    res = resolve_models_in_state(
        Path(args.state), default_kind=args.kind, unit_id=args.unit, escalate=bool(args.escalate),
        blocked_models=frozenset(args.blocked_model or ()), refresh_harnesses=bool(args.refresh_harnesses),
        config_path=Path(args.model_config) if args.model_config else None,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def _cmd_probe_harness(args: argparse.Namespace) -> int:
    cfg = load_routing_config(Path(args.model_config) if args.model_config else None)
    res = build_probe_report(
        cfg=cfg, kind=args.kind, all_installed=bool(args.all_installed), worktree_dir=args.worktree,
        cache_path=Path(args.cache) if args.cache else None, refresh=bool(args.refresh),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def _cmd_verify_branch(args: argparse.Namespace) -> int:
    res = verify_branch(
        base=args.base, worktree=Path(args.worktree), plan_path=Path(args.plan) if args.plan else None,
        unit_id=args.unit, allow_immutable=bool(args.allow_immutable),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


def _cmd_handoff(args: argparse.Namespace) -> int:
    res = write_handoff(
        Path(args.state), Path(args.out), Path(args.decisions) if args.decisions else None, note=args.note,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


_HANDLERS: Mapping[str, Callable[[argparse.Namespace], int]] = {
    "hydrate": _cmd_hydrate, "resolve-models": _cmd_resolve_models,
    "probe-harness": _cmd_probe_harness, "verify-branch": _cmd_verify_branch, "handoff": _cmd_handoff,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orch-guard", description="Deterministic SDLC marathon guard.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_hyd = sub.add_parser("hydrate", help="Compile plan.json into .orchestrator/state.json.")
    for opt, kw in (("--plan", {"required": True}), ("--state", {"default": ".orchestrator/state.json"}), ("--kind", {}), ("--blocked-model", {"action": "append", "default": []}), ("--model-config", {}), ("--refresh-harnesses", {"action": "store_true"})):
        p_hyd.add_argument(opt, **kw)

    p_rm = sub.add_parser("resolve-models", help="Resolve or escalate model routing flags in state.json.")
    for opt, kw in (("--state", {"default": ".orchestrator/state.json"}), ("--kind", {}), ("--unit", {}), ("--escalate", {"action": "store_true"}), ("--blocked-model", {"action": "append", "default": []}), ("--model-config", {}), ("--refresh-harnesses", {"action": "store_true"})):
        p_rm.add_argument(opt, **kw)

    p_pr = sub.add_parser("probe-harness", help="Probe live harness CLI --help flags and available models.")
    for opt, kw in (("--kind", {}), ("--all-installed", {"action": "store_true"}), ("--worktree", {}), ("--cache", {}), ("--refresh", {"action": "store_true"}), ("--model-config", {})):
        p_pr.add_argument(opt, **kw)

    p_ver = sub.add_parser("verify-branch", help="Verify rebase freshness, immutable paths, scope, and test integrity.")
    for opt, kw in (("--base", {"required": True}), ("--worktree", {"required": True}), ("--plan", {}), ("--unit", {}), ("--allow-immutable", {"action": "store_true"})):
        p_ver.add_argument(opt, **kw)

    p_ho = sub.add_parser("handoff", help="Increment leadShift and generate compact handoff.md.")
    for opt, kw in (("--state", {"default": ".orchestrator/state.json"}), ("--out", {"default": ".orchestrator/handoff.md"}), ("--decisions", {"default": ".orchestrator/decisions.md"}), ("--note", {"default": ""})):
        p_ho.add_argument(opt, **kw)

    args = parser.parse_args(argv)
    try:
        return _HANDLERS[args.command](args)
    except (ValueError, TypeError, OSError, json.JSONDecodeError, ModelRoutingConfigError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
