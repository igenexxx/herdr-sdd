"""Capacity admission control, reusable worker slot pool, and CLI subcommands for herdr-orchestrate."""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from branch_guard import _read_json_optional
from capacity_probes import (
    DEFAULT_CAPACITY,
    GATE_ROLES,
    TERMINAL_UNIT_STATUSES,
    CapacityRunnerFn,
    check_capacity,
    check_int,
    enforce_init_worktree_capacity,
    find_unit,
    load_capacity_defaults,
    pick_limit,
    probe_live_agents,
    probe_memory_mb,
    reapable_panes_rejection,
    record_capacity_override,
    terminal_cleanup_hint,
    utc_now,
)
from capacity_slots import (
    backfill_slot_coords,
    safe_slot_weight,
    slot_role_compatible,
    units_by_id,
)
from event_log import locked_state_update
from session_hibernate import hibernate_slot

__all__ = [
    "DEFAULT_CAPACITY", "GATE_ROLES", "TERMINAL_UNIT_STATUSES", "CapacityRunnerFn",
    "check_capacity", "claim_slot", "enforce_init_worktree_capacity", "probe_live_agents",
    "probe_memory_mb", "record_capacity_override", "register_capacity_subcommands",
    "release_slot", "terminal_cleanup_hint",
]

_slot_role_compatible = slot_role_compatible


class _SlotRejected(Exception):
    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result


def _inflight_probe_adjustment(
    slots: Mapping[str, Mapping[str, Any]],
    *,
    live_probe: Mapping[str, Any],
    live_by_pane: Mapping[str, str],
    eff_offline: bool,
    state: Mapping[str, Any],
    workspace: str | None,
    lead_pane: str | None,
    env: Mapping[str, str] | None,
) -> dict[str, Any]:
    """Fold unspawned busy slots and slot weights into agents_probe under flock."""
    if eff_offline:
        base = probe_live_agents(state=state, workspace=workspace, lead_pane=lead_pane, offline=True, env=env)
        extra = sum(max(0, safe_slot_weight(s) - 1) for s in slots.values() if s.get("status") == "busy")
        return {**base, "workspaceLiveWorkers": base["workspaceLiveWorkers"] + extra, "globalLiveAgents": base["globalLiveAgents"] + extra}
    extra_ws, extra_global = 0, 0
    for s in slots.values():
        if s.get("status") != "busy":
            continue
        w = safe_slot_weight(s)
        pid = str(s.get("paneId") or "").strip()
        if not pid or pid not in live_by_pane:
            extra_ws += w
            extra_global += w
        elif w > 1:
            extra_ws += w - 1
            extra_global += w - 1
    return {**live_probe, "workspaceLiveWorkers": live_probe["workspaceLiveWorkers"] + extra_ws, "globalLiveAgents": live_probe["globalLiveAgents"] + extra_global}


def claim_slot(
    state_path: Path, *, unit_id: str, role: str, kind: str, mode: str = "write",
    plan_path: Path | None = None, config_path: Path | None = None, max_slots: int | None = None,
    weight: int | None = None, skip_capacity_check: bool = False, force_override: bool = False,
    workspace: str | None = None, lead_pane: str | None = None, allow_unknown_mem: bool = False,
    offline: bool = False, pane_id: str | None = None, tab_id: str | None = None, worktree: str | None = None,
    decisions_path: Path | None = None,
    agent_runner: CapacityRunnerFn | None = None, mem_runner: CapacityRunnerFn | None = None,
    platform_name: str | None = None, meminfo_path: Path | None = None, env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Atomically claim a compatible free slot or allocate a new one under flock."""
    if mode not in {"write", "readonly"}:
        raise ValueError(f"Invalid mode: {mode!r}")
    if weight is not None:
        check_int(weight, "weight", 1, 4)
    pl, defaults = (_read_json_optional(plan_path) if plan_path else {}), load_capacity_defaults(config_path)
    pre_state = _read_json_optional(state_path)
    live_probe = probe_live_agents(state=pre_state, workspace=workspace, lead_pane=lead_pane, offline=offline, runner=agent_runner, env=env)
    reapable = list(live_probe.get("reapableMergedPanes") or []) if live_probe.get("ok") else []
    if skip_capacity_check and not offline and reapable and not force_override:
        return reapable_panes_rejection(reapable, queued=True)
    if not offline and not skip_capacity_check and not live_probe.get("ok"):
        return {**live_probe, "queued": True}
    live_by_pane = (
        {a["paneId"]: a["status"] for a in live_probe.get("agents", []) if a.get("paneId")}
        if live_probe.get("ok") else {}
    )
    claimed_out: dict[str, Any] = {}
    override_ctx: dict[str, Any] = {}

    def _update(state: dict[str, Any]) -> dict[str, Any]:
        eff_max = pick_limit("maxLiveWorkers", max_slots, state, pl, defaults)
        unit_rec = find_unit(unit_id, state, pl)
        raw_w = weight if weight is not None else (unit_rec.get("slotWeight") if unit_rec.get("slotWeight") is not None else defaults["slotWeightDefault"])
        eff_w = check_int(raw_w, "weight", 1, 4)
        umap = units_by_id(state)
        slots = {str(k): backfill_slot_coords(dict(v), umap) for k, v in (state.get("slots") or {}).items() if isinstance(v, Mapping)}
        candidates: list[str] = []
        active_weight = 0
        for sid in sorted(slots):
            s = slots[sid]
            st_val, pid, sw = str(s.get("status") or ""), str(s.get("paneId") or "").strip(), safe_slot_weight(s)
            if st_val == "busy":
                active_weight += sw
                continue
            if st_val != "free":
                continue
            pane_live = True if offline else (bool(pid) and pid in live_by_pane)
            pane_ready = True if offline else (bool(pid) and live_by_pane.get(pid) in {"idle", "done"})
            if pane_live:
                active_weight += sw
            if s.get("kind") == kind and pane_live and pane_ready and _slot_role_compatible(s, unit_id=unit_id, role=role, state=state, plan=pl):
                candidates.append(sid)
        reusable = next(
            (sid for sid in candidates if eff_w <= (old_w := safe_slot_weight(slots[sid])) or (active_weight - old_w + eff_w) <= eff_max),
            None,
        )
        if reusable is not None:
            s = slots[reusable]
            raw_lu = s.get("lastUnits")
            last_units = [str(x) for x in raw_lu if str(x).strip()] if isinstance(raw_lu, list) else []
            if unit_id not in last_units:
                last_units.append(unit_id)
            raw_lm = s.get("lastModes")
            last_modes = {str(k): str(v) for k, v in raw_lm.items()} if isinstance(raw_lm, Mapping) else {}
            if last_modes.get(unit_id) != "write":
                last_modes[unit_id] = mode
            s.update({
                "role": role, "unitId": unit_id, "status": "busy", "weight": eff_w,
                "lastUnits": last_units, "lastModes": last_modes, "lastReleasedAt": None,
            })
            if skip_capacity_check:
                s.pop("capacityChecked", None)
                s["overrideAudited"] = True
                override_ctx.update({
                    "slotId": reusable, "role": role, "kind": kind, "weight": eff_w,
                    "maxSlots": eff_max, "activeWeight": active_weight, "reused": True,
                })
            else:
                s.pop("overrideAudited", None)
                s["capacityChecked"] = True
            backfill_slot_coords(s, umap, pane_id=pane_id, tab_id=tab_id, worktree=worktree)
            claimed_out.update({"ok": True, "reused": True, "slot": dict(s)})
            return {**state, "slots": slots}
        if active_weight + eff_w > eff_max:
            raise _SlotRejected({"ok": False, "code": "SLOTS_EXHAUSTED", "reason": f"active slot weight {active_weight} + weight {eff_w} > maxSlots {eff_max}", "queued": True, "reapableMergedPanes": live_probe.get("reapableMergedPanes", [])})
        if not skip_capacity_check:
            adj_probe = _inflight_probe_adjustment(
                slots, live_probe=live_probe, live_by_pane=live_by_pane, eff_offline=offline,
                state=state, workspace=workspace, lead_pane=lead_pane, env=env,
            )
            cap = check_capacity(
                state=state, plan=pl, config_path=config_path, unit_id=unit_id, workspace=workspace, lead_pane=lead_pane,
                max_workers=max_slots, weight=eff_w, allow_unknown_mem=allow_unknown_mem, offline=offline,
                agents_probe=adj_probe, mem_runner=mem_runner, platform_name=platform_name, meminfo_path=meminfo_path, env=env,
            )
            if not cap["ok"]:
                raise _SlotRejected({**cap, "queued": True})
        prefix = "slot-gate" if (role in GATE_ROLES or mode == "readonly") else "slot-dev"
        idx = 1
        while f"{prefix}-{idx}" in slots:
            idx += 1
        sid = f"{prefix}-{idx}"
        new_slot: dict[str, Any] = {
            "slotId": sid, "paneId": None, "tabId": None, "worktree": None, "role": role, "kind": kind,
            "unitId": unit_id, "status": "busy", "weight": eff_w,
            "lastUnits": [unit_id], "lastModes": {unit_id: mode}, "lastReleasedAt": None,
            **({"overrideAudited": True} if skip_capacity_check else {"capacityChecked": True}),
        }
        backfill_slot_coords(new_slot, umap, pane_id=pane_id, tab_id=tab_id, worktree=worktree)
        slots[sid] = new_slot
        claimed_out.update({"ok": True, "reused": False, "slot": dict(new_slot)})
        if skip_capacity_check:
            override_ctx.update({
                "slotId": sid, "role": role, "kind": kind, "weight": eff_w,
                "maxSlots": eff_max, "activeWeight": active_weight, "reused": False,
            })
        return {**state, "slots": slots}

    try:
        locked_state_update(state_path, _update, event_type="slot.claimed", actor="lead", unit_id=unit_id)
    except _SlotRejected as rej:
        return rej.result
    if skip_capacity_check and override_ctx:
        if force_override:
            override_ctx.update({"forceOverride": True, "reapableCount": len(reapable)})
        record_capacity_override(
            state_path, decisions_path, actor="lead", unit_id=unit_id,
            reason="claim-slot --skip-capacity-check", metrics=override_ctx,
        )
    return claimed_out


def release_slot(
    state_path: Path, *, unit_id: str | None = None, slot_id: str | None = None, action: str = "park",
    pane_id: str | None = None, tab_id: str | None = None, worktree: str | None = None,
    session_id: str | None = None, reason: str = "await-gate", offline: bool = False,
    config_path: Path | None = None, agent_runner: CapacityRunnerFn | None = None, probe_runner: Any = None,
) -> dict[str, Any]:
    """Release a slot under flock, parking, closing, or hibernating its resumable session."""
    if action not in {"park", "close", "hibernate"}:
        raise ValueError(f"Invalid release action: {action!r}")
    if action == "hibernate":
        return hibernate_slot(
            state_path, unit_id=unit_id, slot_id=slot_id, pane_id=pane_id, tab_id=tab_id,
            worktree=worktree, session_id=session_id, reason=reason, config_path=config_path,
            offline=offline, agent_runner=agent_runner, probe_runner=probe_runner,
        )
    if not unit_id and not slot_id:
        raise ValueError("release-slot requires --unit or --slot")
    released: dict[str, Any] = {}

    def _update(state: dict[str, Any]) -> dict[str, Any]:
        umap = units_by_id(state)
        slots = {str(k): backfill_slot_coords(dict(v), umap) for k, v in (state.get("slots") or {}).items() if isinstance(v, Mapping)}
        target_id = slot_id if (slot_id and slot_id in slots) else next((sid for sid, s in slots.items() if unit_id and s.get("unitId") == unit_id), None)
        if target_id is None:
            raise ValueError(f"No slot found for slot={slot_id!r} unit={unit_id!r}")
        s = backfill_slot_coords(slots[target_id], umap, pane_id=pane_id, tab_id=tab_id, worktree=worktree)
        released.update({"ok": True, "action": action, "slotId": target_id, "unitId": s.get("unitId"), "paneId": s.get("paneId"), "tabId": s.get("tabId"), "worktree": s.get("worktree")})
        if action == "park":
            s.update({"status": "free", "unitId": None, "lastReleasedAt": utc_now()})
        else:
            del slots[target_id]
        return {**state, "slots": slots}

    locked_state_update(state_path, _update, event_type="slot.released", actor="lead", unit_id=unit_id)
    return released


def _emit(res: Mapping[str, Any]) -> int:
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 2


def _cmd_check_capacity(args: argparse.Namespace) -> int:
    return _emit(check_capacity(
        state_path=Path(args.state) if args.state else None, plan_path=Path(args.plan) if args.plan else None,
        config_path=Path(args.model_config) if args.model_config else None, unit_id=args.unit,
        workspace=args.workspace, lead_pane=args.lead_pane, max_workers=args.max_workers,
        max_global=args.max_global, min_mem_mb=args.min_mem_mb, weight=args.weight,
        allow_unknown_mem=bool(args.allow_unknown_mem), offline=bool(args.offline),
    ))


def _cmd_claim_slot(args: argparse.Namespace) -> int:
    return _emit(claim_slot(
        Path(args.state), unit_id=args.unit, role=args.role, kind=args.kind, mode=args.mode,
        plan_path=Path(args.plan) if args.plan else None, config_path=Path(args.model_config) if args.model_config else None,
        max_slots=args.max_slots, weight=args.weight, skip_capacity_check=bool(args.skip_capacity_check),
        force_override=bool(args.force_override), workspace=args.workspace, lead_pane=args.lead_pane,
        allow_unknown_mem=bool(args.allow_unknown_mem), offline=bool(args.offline),
        pane_id=args.pane, tab_id=args.tab, worktree=args.worktree,
        decisions_path=Path(args.decisions) if args.decisions else None,
    ))


def _cmd_release_slot(args: argparse.Namespace) -> int:
    return _emit(release_slot(
        Path(args.state), unit_id=args.unit, slot_id=args.slot, action=args.action,
        pane_id=args.pane, tab_id=args.tab, worktree=args.worktree, session_id=args.session_id,
        reason=args.reason, offline=bool(args.offline),
        config_path=Path(args.model_config) if args.model_config else None,
    ))


def register_capacity_subcommands(sub: Any) -> None:
    """Register `check-capacity`, `claim-slot`, and `release-slot` onto orch-guard's subparsers."""
    for name, help_text, handler, opts in (
        ("check-capacity", "Check live worker/global concurrency caps and host memory availability.", _cmd_check_capacity, (
            ("--state", {"default": ".orchestrator/state.json"}), ("--plan", {}), ("--workspace", {}), ("--lead-pane", {}),
            ("--max-workers", {"type": int}), ("--max-global", {"type": int}), ("--min-mem-mb", {"type": int}),
            ("--weight", {"type": int}), ("--unit", {}), ("--model-config", {}),
            ("--allow-unknown-mem", {"action": "store_true"}), ("--offline", {"action": "store_true"}),
        )),
        ("claim-slot", "Atomically claim a compatible free slot or allocate a new worker slot.", _cmd_claim_slot, (
            ("--state", {"default": ".orchestrator/state.json"}), ("--plan", {}), ("--unit", {"required": True}),
            ("--role", {"required": True}), ("--kind", {"required": True}), ("--mode", {"choices": ("write", "readonly"), "default": "write"}),
            ("--max-slots", {"type": int}), ("--weight", {"type": int}), ("--skip-capacity-check", {"action": "store_true"}),
            ("--force-override", {"action": "store_true"}), ("--workspace", {}), ("--lead-pane", {}),
            ("--pane", {}), ("--tab", {}), ("--worktree", {}), ("--decisions", {}),
            ("--allow-unknown-mem", {"action": "store_true"}), ("--offline", {"action": "store_true"}), ("--model-config", {}),
        )),
        ("release-slot", "Release a worker slot by parking, closing, or hibernating it.", _cmd_release_slot, (
            ("--state", {"default": ".orchestrator/state.json"}), ("--unit", {}), ("--slot", {}),
            ("--pane", {}), ("--tab", {}), ("--worktree", {}), ("--session-id", {}),
            ("--reason", {"default": "await-gate"}), ("--offline", {"action": "store_true"}), ("--model-config", {}),
            ("--action", {"choices": ("park", "close", "hibernate"), "default": "park"}),
        )),
    ):
        p = sub.add_parser(name, help=help_text)
        for opt, kw in opts:
            p.add_argument(opt, **kw)
        p.set_defaults(handler=handler)
