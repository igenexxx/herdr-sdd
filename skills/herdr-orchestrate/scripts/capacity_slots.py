"""Slot domain helpers, role-independence graph, config defaults, and override auditing."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from event_log import ensure_private_dir, record_event, state_lock

__all__ = [
    "DEFAULT_CAPACITY",
    "GATE_ROLES",
    "TERMINAL_UNIT_STATUSES",
    "backfill_slot_coords",
    "check_int",
    "collect_target_units",
    "find_unit",
    "load_capacity_defaults",
    "pick_limit",
    "record_capacity_override",
    "safe_slot_weight",
    "slot_panes",
    "slot_role_compatible",
    "slot_worktree",
    "terminal_cleanup_hint",
    "units_by_id",
    "utc_now",
]

DEFAULT_CAPACITY: dict[str, int] = {
    "maxLiveWorkers": 3, "maxGlobalAgents": 6, "minAvailableMemMb": 1200,
    "reapMergedAfterSec": 60, "slotWeightDefault": 1,
}
_CAP_BOUNDS: dict[str, tuple[int, int]] = {
    "maxLiveWorkers": (1, 32), "maxGlobalAgents": (1, 64), "minAvailableMemMb": (128, 65536),
    "reapMergedAfterSec": (10, 3600), "slotWeightDefault": (1, 4),
}
TERMINAL_UNIT_STATUSES: frozenset[str] = frozenset({"merged", "done", "failed", "skipped"})
GATE_ROLES: frozenset[str] = frozenset({"rev", "sec", "qa"})
_COORD_FIELDS: tuple[str, ...] = ("paneId", "tabId", "worktree")


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def check_int(val: Any, name: str, lo: int, hi: int) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < lo or val > hi:
        raise ValueError(f"{name} must be an integer in [{lo}, {hi}], got {val!r}")
    return val


def load_capacity_defaults(config_path: Path | None = None) -> dict[str, int]:
    path = config_path if config_path is not None else Path(__file__).resolve().parents[1] / "config" / "model-routing.json"
    out = dict(DEFAULT_CAPACITY)
    if not path.is_file():
        return out
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid model-routing config at {path}: {exc}") from exc
    if not isinstance(data, Mapping) or "capacityDefaults" not in data:
        return out
    raw = data["capacityDefaults"]
    if not isinstance(raw, Mapping):
        raise TypeError("capacityDefaults in model-routing.json must be a JSON object")
    unknown = sorted(str(k) for k in raw if k not in _CAP_BOUNDS)
    if unknown:
        raise ValueError(f"Unknown keys in capacityDefaults: {', '.join(unknown)}")
    for key, (lo, hi) in _CAP_BOUNDS.items():
        if key in raw:
            out[key] = check_int(raw[key], f"capacityDefaults.{key}", lo, hi)
    return out


def pick_limit(key: str, cli_val: int | None, state: Mapping[str, Any], plan: Mapping[str, Any], defaults: Mapping[str, int]) -> int:
    lo, hi = _CAP_BOUNDS[key]
    for src in (cli_val, state.get(key), plan.get(key), defaults[key]):
        if src is not None:
            return check_int(src, key, lo, hi)
    return defaults[key]


def find_unit(unit_id: str | None, state: Mapping[str, Any], plan: Mapping[str, Any]) -> Mapping[str, Any]:
    if not unit_id:
        return {}
    for src in (state, plan):
        for u in (src.get("units") or ()):
            if isinstance(u, Mapping) and str(u.get("id") or "") == unit_id:
                return u
    return {}


def units_by_id(state: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    if not isinstance(state, Mapping):
        return {}
    return {str(u["id"]).strip(): u for u in (state.get("units") or ()) if isinstance(u, Mapping) and str(u.get("id") or "").strip()}


def _slot_candidate_units(slot: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    cur = str(slot.get("unitId") or "").strip()
    if cur:
        out.append(cur)
    raw_lu = slot.get("lastUnits")
    if isinstance(raw_lu, list):
        for item in reversed(raw_lu):
            uid = str(item or "").strip()
            if uid and uid not in out:
                out.append(uid)
    return out


def backfill_slot_coords(
    slot: dict[str, Any],
    units_map: Mapping[str, Mapping[str, Any]],
    *,
    pane_id: str | None = None,
    tab_id: str | None = None,
    worktree: str | None = None,
) -> dict[str, Any]:
    """Backfill missing slot paneId/tabId/worktree from explicit flags or bound units."""
    explicit = {"paneId": pane_id, "tabId": tab_id, "worktree": worktree}
    candidates = _slot_candidate_units(slot)
    fields = ("worktree",) if slot.get("status") == "hibernated" else _COORD_FIELDS
    for field in fields:
        ov = explicit[field]
        if isinstance(ov, str) and ov.strip():
            slot[field] = ov.strip()
            continue
        cur_val = slot.get(field)
        if isinstance(cur_val, str) and cur_val.strip():
            slot[field] = cur_val.strip()
            continue
        for uid in candidates:
            u = units_map.get(uid)
            val = u.get(field) if isinstance(u, Mapping) else None
            if isinstance(val, str) and val.strip():
                slot[field] = val.strip()
                break
    return slot


def slot_panes(slot: Mapping[str, Any], units_map: Mapping[str, Mapping[str, Any]]) -> set[str]:
    if slot.get("status") == "hibernated":
        return set()
    panes: set[str] = set()
    pid = slot.get("paneId")
    if isinstance(pid, str) and pid.strip():
        panes.add(pid.strip())
    for uid in _slot_candidate_units(slot):
        u = units_map.get(uid)
        upid = u.get("paneId") if isinstance(u, Mapping) else None
        if isinstance(upid, str) and upid.strip():
            panes.add(upid.strip())
    return panes


def slot_worktree(slot: Mapping[str, Any], units_map: Mapping[str, Mapping[str, Any]]) -> str | None:
    wt = slot.get("worktree")
    if isinstance(wt, str) and wt.strip():
        return wt.strip()
    for uid in _slot_candidate_units(slot):
        u = units_map.get(uid)
        uwt = u.get("worktree") if isinstance(u, Mapping) else None
        if isinstance(uwt, str) and uwt.strip():
            return uwt.strip()
    return None


def safe_slot_weight(slot: Mapping[str, Any]) -> int:
    w = slot.get("weight")
    if isinstance(w, bool) or not isinstance(w, int):
        return 1
    return max(1, w)


def collect_target_units(unit_id: str, role: str, state: Mapping[str, Any], plan: Mapping[str, Any]) -> set[str]:
    """Compute transitive dependsOn closure across state and plan, plus stripped <uid>-<gate> prefixes."""
    gate_suffixes = tuple(sorted(GATE_ROLES | ({role} if role in GATE_ROLES else set())))
    queue: list[str] = [unit_id]
    visited: set[str] = set()
    while queue:
        cur = str(queue.pop() or "").strip()
        if not cur or cur in visited:
            continue
        visited.add(cur)
        for g in gate_suffixes:
            suf = f"-{g}"
            if cur.endswith(suf) and len(cur) > len(suf):
                base = cur[: -len(suf)]
                if base and base not in visited:
                    queue.append(base)
        for src in (state, plan):
            for u in (src.get("units") or ()):
                if isinstance(u, Mapping) and str(u.get("id") or "") == cur:
                    deps = u.get("dependsOn")
                    if isinstance(deps, (list, tuple)):
                        for dep in deps:
                            ds = str(dep or "").strip()
                            if ds and ds not in visited:
                                queue.append(ds)
    return visited


def slot_role_compatible(
    slot: Mapping[str, Any], *, unit_id: str, role: str, state: Mapping[str, Any], plan: Mapping[str, Any],
) -> bool:
    """Fail-closed role-independence check preventing write authors from gating their own/upstream units."""
    if role not in GATE_ROLES:
        return True
    if "lastModes" in slot and not isinstance(slot.get("lastModes"), Mapping):
        return False
    raw_units = slot.get("lastUnits")
    if "lastUnits" in slot and not isinstance(raw_units, list):
        return False
    raw_modes = slot.get("lastModes")
    last_modes = dict(raw_modes) if isinstance(raw_modes, Mapping) else {}
    if raw_units and not last_modes:
        return False
    eff_modes: dict[str, str] = {str(k): str(v) for k, v in last_modes.items()}
    is_dev_slot = str(slot.get("slotId") or "").startswith("slot-dev-")
    for item in (raw_units or ()):
        uid = str(item or "").strip()
        if uid and eff_modes.get(uid) not in {"write", "readonly"} and (
            str(find_unit(uid, state, plan).get("mode") or "") == "write" or is_dev_slot
        ):
            eff_modes[uid] = "write"
    if is_dev_slot and not eff_modes:
        return False
    targets = collect_target_units(unit_id, role, state, plan)
    if any(eff_modes.get(tid) == "write" for tid in targets):
        return False
    author_roles = {str(find_unit(tid, state, plan).get("role") or "") for tid in targets} - {""} - GATE_ROLES
    return not (slot.get("role") in author_roles and "write" in set(eff_modes.values()))


def record_capacity_override(
    state_path: Path,
    decisions_path: Path | None = None,
    *,
    actor: str = "lead",
    reason: str,
    metrics: Mapping[str, Any] | None = None,
    unit_id: str | None = None,
) -> Path:
    """Append a timestamped CAPACITY_OVERRIDE line to decisions.md and emit capacity.override to events.jsonl."""
    dec_path = decisions_path if decisions_path is not None else state_path.parent / "decisions.md"
    payload = {**(dict(metrics) if isinstance(metrics, Mapping) else {}), "reason": reason, "decisionsPath": str(dec_path)}
    unit_tok = f" unit={unit_id}" if unit_id else ""
    metrics_tok = f" metrics={json.dumps(dict(metrics), ensure_ascii=False, sort_keys=True)}" if isinstance(metrics, Mapping) and metrics else ""
    line = f"- [{utc_now()}] CAPACITY_OVERRIDE actor={actor}{unit_tok}: {reason}{metrics_tok}\n"
    with state_lock(state_path):
        ensure_private_dir(dec_path.parent)
        with dec_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    record_event(state_path, event_type="capacity.override", actor=actor, unit_id=unit_id, payload=payload)
    return dec_path


def terminal_cleanup_hint(state: Mapping[str, Any] | None, unit_id: str | None, unit_patch: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Return a cleanup hint when record-event transitions a live-pane unit to a terminal status."""
    if not isinstance(unit_patch, Mapping) or str(unit_patch.get("status") or "") not in TERMINAL_UNIT_STATUSES:
        return None
    uid = str(unit_id or unit_patch.get("id") or "").strip()
    if not uid:
        return None
    unit = find_unit(uid, state if isinstance(state, Mapping) else {}, {})
    pane_id = unit.get("paneId") if unit.get("paneId") is not None else unit_patch.get("paneId")
    tab_id = unit.get("tabId") if unit.get("tabId") is not None else unit_patch.get("tabId")
    if not pane_id and not tab_id:
        return None
    worktree = unit.get("worktree") if unit.get("worktree") is not None else unit_patch.get("worktree")
    return {"action": "hibernate_or_close", "unitId": uid, "paneId": pane_id, "tabId": tab_id, "worktree": worktree}
