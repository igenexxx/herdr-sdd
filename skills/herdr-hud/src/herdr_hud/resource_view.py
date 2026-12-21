"""Watchdog-independent, zero-subprocess live WIP and hibernated-session HUD view."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .ansi import style
from .pulse import related_workspace_ids
from .resource_guard import (
    _is_int,
    _opt_int,
    _protected_panes,
    find_reapable_panes,
    render_resource_badge,
)

_WATCHDOG_ALERT_STATUSES: frozenset[str] = frozenset({"low_memory", "worker_limit_exceeded"})


def count_hibernated_sessions(orch_state: Mapping[str, Any] | None) -> int:
    """Count hibernated sessions from hibernatedSessions map or fallback hibernated slots."""
    if not isinstance(orch_state, Mapping):
        return 0
    hib = orch_state.get("hibernatedSessions")
    if isinstance(hib, Mapping):
        return len(hib)
    slots = orch_state.get("slots")
    items = slots.values() if isinstance(slots, Mapping) else (slots if isinstance(slots, list) else ())
    return sum(1 for slot in items if isinstance(slot, Mapping) and str(slot.get("status", "")).strip().lower() == "hibernated")


def compute_live_resource_summary(
    snapshot: Mapping[str, Any],
    orch_state: Mapping[str, Any] | None = None,
    *,
    plan: Mapping[str, Any] | None = None,
    workspace_id: str = "",
    lead_pane_id: str = "",
    hud_pane_id: str = "",
    max_live_workers: int = 3,
    max_global_agents: int = 6,
) -> dict[str, Any]:
    """Compute in-memory live WIP, reapable, and hibernated counts with zero subprocesses."""
    snap = snapshot if isinstance(snapshot, Mapping) else {}
    state = orch_state if isinstance(orch_state, Mapping) else {}
    plan_map = plan if isinstance(plan, Mapping) else {}
    sources = [s for s in (state, plan_map) if s]
    max_live = _opt_int(sources, "maxLiveWorkers", 1, 32, max_live_workers)
    max_global = _opt_int(sources, "maxGlobalAgents", 1, 64, max_global_agents)
    protected = _protected_panes(lead_pane_id, hud_pane_id, state)
    ws_ids = related_workspace_ids(snap, workspace_id.strip()) if workspace_id.strip() else frozenset()
    raw_agents = snap.get("agents")
    live_agents = [a for a in raw_agents if isinstance(a, Mapping)] if isinstance(raw_agents, list) else []
    global_agents = len(live_agents)
    live_workers = sum(
        1
        for a in live_agents
        if str(a.get("pane_id", "")).strip() not in protected
        and (not ws_ids or a.get("workspace_id") in ws_ids)
    )
    reapable = find_reapable_panes(
        snap,
        state,
        lead_pane_id=lead_pane_id,
        hud_pane_id=hud_pane_id,
        available_mb=None,
        min_available_mem_mb=1200,
        workspace_id=workspace_id,
    )
    return {
        "live_workers": live_workers,
        "max_live_workers": max_live,
        "global_agents": global_agents,
        "max_global_agents": max_global,
        "reapable_count": len(reapable),
        "hibernated_count": count_hibernated_sessions(state),
        "wip_exceeded": bool(live_workers > max_live or global_agents > max_global),
    }


def _format_live_wip_badge(live: Mapping[str, Any]) -> str:
    lw, mlw = live.get("live_workers"), live.get("max_live_workers")
    ga, mga = live.get("global_agents"), live.get("max_global_agents")
    rc = live.get("reapable_count")
    suffix = f"·{int(rc)} idle" if _is_int(rc) and int(rc) > 0 else ""
    if _is_int(lw) and _is_int(mlw) and int(lw) > int(mlw):
        cur, cap = int(lw), int(mlw)
        return style(f"⚠ WIP {cur}/{cap}{suffix}", fg="red" if cur >= cap + 2 else "yellow", bold=True)
    if _is_int(ga) and _is_int(mga) and int(ga) > int(mga):
        cur, cap = int(ga), int(mga)
        return style(f"⚠ WIP {cur}/{cap}{suffix}", fg="red" if cur >= cap + 2 else "yellow", bold=True)
    cur_txt = str(lw) if _is_int(lw) else "?"
    cap_txt = str(mlw) if _is_int(mlw) else "?"
    return style(f"⚠ WIP {cur_txt}/{cap_txt}{suffix}", fg="yellow", bold=True)


def render_live_resource_badges(
    hud_state: Mapping[str, Any],
    live_resources: Mapping[str, Any] | None = None,
) -> list[str]:
    """Render header WIP/MEM/reaped and hibernated badges with watchdog alert precedence."""
    wd = hud_state.get("watchdog") if isinstance(hud_state, Mapping) and isinstance(hud_state.get("watchdog"), Mapping) else {}
    wd_status = str(wd.get("status", "")).strip()
    wd_badge = render_resource_badge(hud_state)
    live = live_resources if isinstance(live_resources, Mapping) else {}
    badges: list[str] = []
    if wd_status in _WATCHDOG_ALERT_STATUSES:
        if wd_badge:
            badges.append(wd_badge)
    elif live.get("wip_exceeded") is True:
        badges.append(_format_live_wip_badge(live))
    elif wd_badge:
        badges.append(wd_badge)
    hib = live.get("hibernated_count")
    if _is_int(hib) and int(hib) > 0:
        badges.append(style(f"💤 {int(hib)} hib", fg="gray", dim=True))
    return badges
