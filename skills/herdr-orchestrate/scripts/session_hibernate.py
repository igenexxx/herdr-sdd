"""Session-ID worker hibernation, resume-plan builder, and CLI subcommands for herdr-orchestrate."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from branch_guard import _read_json_optional
from capacity_probes import CapacityRunnerFn, _exec_cmd, _extract_agent_list
from capacity_slots import backfill_slot_coords, find_unit, units_by_id, utc_now
from event_log import locked_state_update
from harness_probe import ProbeRunnerFn, _read_cache, load_or_probe_capabilities
from model_router import load_routing_config

__all__ = [
    "RESUME_FLAG_RE", "SESSION_ID_RE", "build_resume_plan", "hibernate_slot",
    "is_valid_resume_flag", "is_valid_session_id", "probe_pane_session_id",
    "register_hibernate_subcommands", "validate_resume_flag", "validate_session_id",
]

SESSION_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:-]{3,127}\Z")
RESUME_FLAG_RE = re.compile(r"\A--[a-z][a-z0-9-]{1,31}\Z")


def is_valid_session_id(value: Any) -> bool:
    return isinstance(value, str) and bool(SESSION_ID_RE.match(value))


def is_valid_resume_flag(value: Any) -> bool:
    return isinstance(value, str) and bool(RESUME_FLAG_RE.match(value))


def validate_session_id(value: Any) -> str:
    if not is_valid_session_id(value):
        raise ValueError(f"Invalid sessionId {value!r}: must match ^[A-Za-z0-9][A-Za-z0-9._:-]{{3,127}}$")
    return str(value)


def validate_resume_flag(value: Any) -> str:
    if not is_valid_resume_flag(value):
        raise ValueError(f"Invalid resumeFlag {value!r}: must match ^--[a-z][a-z0-9-]{{1,31}}$")
    return str(value)


def _str_list(raw: Any) -> list[str]:
    return [str(x) for x in raw if isinstance(x, str) and x] if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else []


def _pick(item: Mapping[str, Any], *keys: str) -> str:
    return next((str(item[k]).strip() for k in keys if item.get(k) is not None and str(item[k]).strip()), "")


def probe_pane_session_id(
    *, pane_id: str | None = None, agent_name: str | None = None, workspace: str | None = None,
    offline: bool = False, runner: CapacityRunnerFn | None = None,
) -> dict[str, Any]:
    """Query `herdr agent list` for a pane's `agent_session.value` (fail-soft when absent/offline)."""
    empty: dict[str, Any] = {"sessionId": None, "paneId": pane_id, "tabId": None, "kind": None, "source": None}
    eff_pane, eff_name, eff_ws = (pane_id or "").strip(), (agent_name or "").strip(), (workspace or "").strip()
    if offline or (not eff_pane and not eff_name):
        return {**empty, "fallbackReason": "offline" if offline else "missing paneId and agentName"}
    rc, out, err = _exec_cmd(["herdr", "agent", "list"], timeout=4.0, runner=runner)
    if rc != 0:
        return {**empty, "fallbackReason": f"herdr agent list failed (rc={rc}): {(err or out).strip() or f'exit {rc}'}"}
    try:
        entries = _extract_agent_list(json.loads(out))
    except json.JSONDecodeError as exc:
        return {**empty, "fallbackReason": f"invalid herdr agent list JSON: {exc.msg}"}
    if entries is None:
        return {**empty, "fallbackReason": "unusable herdr agent list payload"}
    matched = next((it for it in entries if eff_pane and _pick(it, "pane_id", "paneId") == eff_pane), None)
    if matched is None and eff_name:
        matched = next((it for it in entries if _pick(it, "name", "agent_name", "agentName") == eff_name and (not eff_ws or (_pick(it, "workspace_id", "workspaceId") or _pick(it, "pane_id", "paneId").split(":", 1)[0]) == eff_ws)), None)
    if matched is None:
        return {**empty, "fallbackReason": "pane not found in live herdr agent list"}
    base = {"paneId": _pick(matched, "pane_id", "paneId") or eff_pane or None, "tabId": _pick(matched, "tab_id", "tabId") or None, "kind": _pick(matched, "agent", "kind") or None}
    sess = matched.get("agent_session") if isinstance(matched.get("agent_session"), Mapping) else matched.get("agentSession")
    if not isinstance(sess, Mapping) or not sess.get("value"):
        return {**base, "sessionId": None, "source": None, "fallbackReason": "agent_session.value absent"}
    raw_val = sess.get("value")
    return {**base, "sessionId": str(raw_val), "source": sess.get("source"), "fallbackReason": None} if is_valid_session_id(raw_val) else {**base, "sessionId": None, "source": sess.get("source"), "fallbackReason": "invalid agent_session.value"}


def _resolve_resume_flag(
    kind: str, *, state_path: Path, config_path: Path | None = None,
    offline: bool = False, refresh_harnesses: bool = False, probe_runner: ProbeRunnerFn | None = None,
) -> str | None:
    if not kind:
        return None
    cache_path = state_path.parent / "harness-capabilities.json"
    if offline and probe_runner is None:
        harnesses = _read_cache(cache_path).get("harnesses")
        entry = harnesses.get(kind) if isinstance(harnesses, Mapping) and isinstance(harnesses.get(kind), Mapping) else {}
        flag = entry.get("resumeFlag") if entry.get("usable", True) else None
        return str(flag) if is_valid_resume_flag(flag) else None
    cfg = load_routing_config(config_path)
    caps = load_or_probe_capabilities([kind], cfg=cfg, cache_path=cache_path, refresh=refresh_harnesses, runner_fn=probe_runner).get(kind) or {}
    flag = caps.get("resumeFlag") if caps.get("usable", True) else None
    return str(flag) if is_valid_resume_flag(flag) else None


def _resolve_target(state: Mapping[str, Any], unit_id: str | None, slot_id: str | None) -> tuple[str, str | None, Mapping[str, Any], Mapping[str, Any]]:
    slots = {str(k): v for k, v in (state.get("slots") or {}).items() if isinstance(v, Mapping)} if isinstance(state.get("slots"), Mapping) else {}
    resolved_slot: str | None = None
    if slot_id:
        if slot_id not in slots:
            raise ValueError(f"No slot found for slot={slot_id!r}")
        if unit_id and slots[slot_id].get("unitId") not in (None, "", unit_id):
            raise ValueError(f"Slot {slot_id!r} is bound to unit {slots[slot_id].get('unitId')!r}, not {unit_id!r}")
        resolved_slot = slot_id
    elif unit_id:
        u_pane = str(find_unit(unit_id, state, {}).get("paneId") or "").strip()
        resolved_slot = next((sid for sid, s in slots.items() if s.get("unitId") == unit_id), None) or next((sid for sid, s in slots.items() if s.get("status") != "busy" and s.get("unitId") in (None, "", unit_id) and (not (isinstance(s.get("lastUnits"), list) and s["lastUnits"] and s["lastUnits"][-1] != unit_id)) and ((u_pane and str(s.get("paneId") or "").strip() == u_pane) or (isinstance(s.get("lastUnits"), list) and s["lastUnits"] and s["lastUnits"][-1] == unit_id))), None)
    slot = slots.get(resolved_slot, {}) if resolved_slot else {}
    resolved_unit = (unit_id or "").strip() or str(slot.get("unitId") or "").strip() or (str(slot["lastUnits"][-1]).strip() if isinstance(slot.get("lastUnits"), list) and slot["lastUnits"] else "")
    if not resolved_unit:
        raise ValueError("hibernate-slot requires --unit or a --slot bound to a unit")
    unit = find_unit(resolved_unit, state, {})
    if not unit and not resolved_slot:
        raise ValueError(f"No unit or slot found for unit={resolved_unit!r}")
    return resolved_unit, resolved_slot, unit, slot


def _pane_owned_by_other(state: Mapping[str, Any], pane: str | None, unit_id: str, slot_id: str | None) -> bool:
    if not pane:
        return False
    if any(isinstance(u, Mapping) and str(u.get("id") or "") != unit_id and str(u.get("status") or "") in {"running", "briefed", "review"} and str(u.get("paneId") or "").strip() == pane for u in (state.get("units") or ())):
        return True
    slots = state.get("slots") if isinstance(state.get("slots"), Mapping) else {}
    return any(isinstance(s, Mapping) and sid != slot_id and s.get("status") in {"busy", "free"} and str(s.get("paneId") or "").strip() == pane and bool(owner := str(s.get("unitId") or (s["lastUnits"][-1] if isinstance(s.get("lastUnits"), list) and s["lastUnits"] else "") or "").strip()) and owner != unit_id for sid, s in slots.items())


def hibernate_slot(
    state_path: Path, *, unit_id: str | None = None, slot_id: str | None = None,
    pane_id: str | None = None, tab_id: str | None = None, worktree: str | None = None,
    session_id: str | None = None, reason: str = "await-gate", config_path: Path | None = None,
    offline: bool = False, refresh_harnesses: bool = False,
    agent_runner: CapacityRunnerFn | None = None, probe_runner: ProbeRunnerFn | None = None,
) -> dict[str, Any]:
    """Persist a worker's resumable session metadata and release its live slot weight under flock."""
    if not unit_id and not slot_id:
        raise ValueError("hibernate-slot requires --unit or --slot")
    explicit_sid, pre_state = (validate_session_id(session_id) if session_id is not None else None), _read_json_optional(state_path)
    if not pre_state:
        raise ValueError(f"Missing or invalid state.json at {state_path}")
    resolved_unit, resolved_slot, pre_unit, pre_slot = _resolve_target(pre_state, unit_id, slot_id)
    eff_pane = (pane_id or str(pre_unit.get("paneId") or pre_slot.get("paneId") or "")).strip() or None
    eff_tab = (tab_id or str(pre_unit.get("tabId") or pre_slot.get("tabId") or "")).strip() or None
    if _pane_owned_by_other(pre_state, eff_pane, resolved_unit, resolved_slot):
        eff_pane, eff_tab = None, None
    eff_wt = (worktree or str(pre_unit.get("worktree") or pre_slot.get("worktree") or "")).strip() or None
    eff_kind = str(pre_unit.get("kind") or pre_slot.get("kind") or pre_state.get("defaultKind") or "").strip()
    eff_name = str(pre_unit.get("agentName") or pre_unit.get("agent") or "").strip() or None
    eff_ws = str(pre_state.get("workspaceId") or "").strip() or (eff_pane.split(":", 1)[0] if eff_pane and ":" in eff_pane else None)
    warnings, fallback_reason = [], None
    if explicit_sid is not None:
        eff_sid: str | None = explicit_sid
    else:
        probed = probe_pane_session_id(pane_id=eff_pane, agent_name=eff_name, workspace=eff_ws, offline=offline, runner=agent_runner)
        if _pane_owned_by_other(pre_state, probed["paneId"], resolved_unit, resolved_slot):
            eff_sid, fallback_reason = None, "pane re-owned by another unit"
        else:
            eff_sid, eff_pane, eff_tab, eff_kind = probed["sessionId"], eff_pane or probed["paneId"], eff_tab or probed["tabId"], eff_kind or str(probed["kind"] or "")
            fallback_reason = str(probed.get("fallbackReason") or "unavailable") if eff_sid is None else None
        if eff_sid is None:
            warnings.append(f"No live sessionId discovered ({fallback_reason}); rework will fall back to fresh session.")
    resume_flag = _resolve_resume_flag(eff_kind, state_path=state_path, config_path=config_path, offline=offline, refresh_harnesses=refresh_harnesses, probe_runner=probe_runner)
    resume_supported = bool(eff_sid and resume_flag)
    if eff_sid and not resume_flag:
        warnings.append(f"Harness {eff_kind or 'unknown'} has no verified resumeFlag; rework will fall back to fresh session.")
    result_box: dict[str, Any] = {}

    def _update(state: dict[str, Any]) -> dict[str, Any]:
        uid, sid, unit, _ = _resolve_target(state, resolved_unit, resolved_slot)
        now_ts, umap = utc_now(), units_by_id(state)
        slots = {str(k): backfill_slot_coords(dict(v), umap) for k, v in (state.get("slots") or {}).items() if isinstance(v, Mapping)}
        final_wt = eff_wt or (str(slots[sid].get("worktree") or "").strip() or None if sid and sid in slots else None)
        record: dict[str, Any] = {
            "unitId": uid, "slotId": sid, "role": str(unit.get("role") or (slots[sid].get("role") if sid and sid in slots else "") or ""),
            "kind": eff_kind, "sessionId": eff_sid, "resumeFlag": resume_flag, "resumeSupported": resume_supported,
            "model": unit.get("model"), "effort": unit.get("effort"),
            "launchFlags": _str_list(unit.get("launchFlags")), "autoApproveFlags": _str_list(unit.get("autoApproveFlags")),
            "sandboxFlags": _str_list(unit.get("sandboxFlags")), "worktree": final_wt, "branch": unit.get("branch"),
            "closedPaneId": eff_pane, "closedTabId": eff_tab, "hibernatedAt": now_ts, "reason": str(reason or "await-gate"),
            **({"fallbackReason": fallback_reason} if fallback_reason else {}),
        }
        hib_map = {**{str(k): dict(v) for k, v in (state.get("hibernatedSessions") or {}).items() if isinstance(v, Mapping)}, uid: record}
        sessions = [dict(s) for s in (state.get("sessions") or []) if isinstance(s, Mapping) and str(s.get("unitId") or "") != uid]
        sessions.append({"unitId": uid, "slotId": sid, "kind": eff_kind, "sessionId": eff_sid, "status": "hibernated", "worktree": final_wt, "updatedAt": now_ts})
        if sid and sid in slots:
            slots[sid].update({"status": "hibernated", "unitId": uid, "paneId": None, "tabId": None, "sessionId": eff_sid, "lastReleasedAt": now_ts, **({"worktree": final_wt} if final_wt else {})})
        result_box.update({"ok": True, "unitId": uid, "slotId": sid, "sessionId": eff_sid, "resumeSupported": resume_supported, "resumeFlag": resume_flag, "closePaneId": eff_pane, "closeTabId": eff_tab, "clearHudWorker": eff_pane, "record": record, "warnings": list(warnings)})
        out = {**state, "hibernatedSessions": hib_map, "sessions": sessions}
        return {**out, "slots": slots} if (slots or "slots" in state) else out

    locked_state_update(state_path, _update, event_type="session.hibernated", actor="lead", unit_id=resolved_unit, extra_payload={"slotId": resolved_slot, "sessionId": eff_sid, "resumeSupported": resume_supported, "reason": str(reason or "await-gate")})
    return result_box


def build_resume_plan(
    state_path: Path, *, unit_id: str, config_path: Path | None = None,
    refresh_harnesses: bool = False, clear_on_resume: bool = False, probe_runner: ProbeRunnerFn | None = None,
) -> dict[str, Any]:
    """Build a prefix-preserving argv resume plan or a clean fresh-session fallback for a hibernated unit."""
    state = _read_json_optional(state_path)
    if not state:
        raise ValueError(f"Missing or invalid state.json at {state_path}")
    hib_map = state.get("hibernatedSessions")
    if not isinstance(hib_map, Mapping) or unit_id not in hib_map or not isinstance(hib_map[unit_id], Mapping):
        raise ValueError(f"No hibernated session found for unit {unit_id!r}")
    rec = dict(hib_map[unit_id])
    kind = str(rec.get("kind") or state.get("defaultKind") or "").strip()
    worktree, branch, raw_sid = str(rec.get("worktree") or "").strip() or None, rec.get("branch"), rec.get("sessionId")
    all_launch = [*_str_list(rec.get("launchFlags")), *_str_list(rec.get("autoApproveFlags")), *_str_list(rec.get("sandboxFlags"))]
    warnings: list[str] = []
    wt_path = (Path(worktree) if Path(worktree).is_absolute() else state_path.resolve().parent.parent / worktree) if worktree else None
    worktree_ok = wt_path is not None and wt_path.is_dir()
    if not worktree_ok:
        warnings.append(f"Hibernated worktree does not exist on disk: {worktree!r}")
    valid_sid = str(raw_sid) if is_valid_session_id(raw_sid) else None
    if raw_sid is not None and valid_sid is None:
        warnings.append(f"Stored sessionId for {unit_id!r} failed validation; falling back to fresh session.")
    rec_flag = rec.get("resumeFlag")
    if rec_flag is not None and not is_valid_resume_flag(rec_flag):
        warnings.append(f"Stored resumeFlag {rec_flag!r} failed validation; ignoring.")
        rec_flag = None
    resume_flag = str(rec_flag) if (rec_flag and not refresh_harnesses) else _resolve_resume_flag(kind, state_path=state_path, config_path=config_path, offline=False, refresh_harnesses=refresh_harnesses, probe_runner=probe_runner)
    if valid_sid and resume_flag and worktree_ok:
        plan: dict[str, Any] = {"ok": True, "mode": "resume", "unitId": unit_id, "kind": kind, "worktree": worktree, "branch": branch, "sessionId": valid_sid, "resumeFlag": resume_flag, "resumeFlags": [resume_flag, valid_sid, *all_launch], "prefixPreserved": True, "warnings": warnings}
    else:
        reason = ("invalid sessionId" if raw_sid is not None else "missing sessionId") if not valid_sid else (f"harness {kind or 'unknown'} does not support session resume flag" if not resume_flag else f"worktree missing on disk: {worktree!r}")
        plan = {"ok": True, "mode": "fresh", "fallbackFresh": True, "reason": reason, "unitId": unit_id, "kind": kind, "worktree": worktree, "branch": branch, "launchFlags": all_launch, "warnings": warnings}
    if clear_on_resume:
        slot_id = str(rec.get("slotId") or "").strip() or None

        def _clear(st: dict[str, Any]) -> dict[str, Any]:
            now_ts = utc_now()
            hm = {str(k): dict(v) for k, v in (st.get("hibernatedSessions") or {}).items() if isinstance(v, Mapping)}
            if unit_id not in hm:
                raise ValueError(f"No hibernated session found for unit {unit_id!r}")
            hm.pop(unit_id)
            sessions = [{**dict(s), "status": "active", "updatedAt": now_ts} if isinstance(s, Mapping) and str(s.get("unitId") or "") == unit_id else dict(s) for s in (st.get("sessions") or []) if isinstance(s, Mapping)]
            slots = {str(k): dict(v) for k, v in (st.get("slots") or {}).items() if isinstance(v, Mapping)}
            tsid = slot_id if (slot_id and slot_id in slots) else next((k for k, v in slots.items() if v.get("status") == "hibernated" and v.get("unitId") == unit_id), None)
            if tsid and slots[tsid].get("status") == "hibernated":
                slots[tsid].update({"status": "busy", "unitId": unit_id, "lastReleasedAt": None})
            out = {**st, "hibernatedSessions": hm, "sessions": sessions}
            return {**out, "slots": slots} if (slots or "slots" in st) else out

        locked_state_update(state_path, _clear, event_type="session.resumed", actor="lead", unit_id=unit_id, extra_payload={"mode": plan["mode"], "sessionId": valid_sid})
        plan["cleared"] = True
    return plan


def _cmd_hibernate_slot(args: argparse.Namespace) -> int:
    print(json.dumps(hibernate_slot(Path(args.state), unit_id=args.unit, slot_id=args.slot, pane_id=args.pane, tab_id=args.tab, worktree=args.worktree, session_id=args.session_id, reason=args.reason, config_path=Path(args.model_config) if args.model_config else None, offline=bool(args.offline), refresh_harnesses=bool(args.refresh_harnesses)), ensure_ascii=False, indent=2))
    return 0


def _cmd_resume_plan(args: argparse.Namespace) -> int:
    print(json.dumps(build_resume_plan(Path(args.state), unit_id=args.unit, config_path=Path(args.model_config) if args.model_config else None, refresh_harnesses=bool(args.refresh_harnesses), clear_on_resume=bool(args.clear_on_resume)), ensure_ascii=False, indent=2))
    return 0


def register_hibernate_subcommands(sub: Any) -> None:
    """Register `hibernate-slot` and `resume-plan` onto orch-guard's subparsers."""
    for name, help_text, handler, opts in (
        ("hibernate-slot", "Persist a worker's resumable sessionId and release its live slot weight.", _cmd_hibernate_slot, (("--state", {"default": ".orchestrator/state.json"}), ("--unit", {}), ("--slot", {}), ("--pane", {}), ("--tab", {}), ("--worktree", {}), ("--session-id", {}), ("--reason", {"default": "await-gate"}), ("--model-config", {}), ("--offline", {"action": "store_true"}), ("--refresh-harnesses", {"action": "store_true"}))),
        ("resume-plan", "Build a prefix-preserving resume argv plan or fresh fallback for a hibernated unit.", _cmd_resume_plan, (("--state", {"default": ".orchestrator/state.json"}), ("--unit", {"required": True}), ("--model-config", {}), ("--refresh-harnesses", {"action": "store_true"}), ("--clear-on-resume", {"action": "store_true"}))),
    ):
        p = sub.add_parser(name, help=help_text)
        for opt, kw in opts:
            p.add_argument(opt, **kw)
        p.set_defaults(handler=handler)
