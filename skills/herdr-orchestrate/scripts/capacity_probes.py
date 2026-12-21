"""Host memory/agent capacity probes, admission checks, and init-worktree capacity gate."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from branch_guard import _read_json_optional
from capacity_slots import (
    DEFAULT_CAPACITY,
    GATE_ROLES,
    TERMINAL_UNIT_STATUSES,
    check_int,
    find_unit,
    load_capacity_defaults,
    pick_limit,
    record_capacity_override,
    slot_panes,
    slot_worktree,
    terminal_cleanup_hint,
    units_by_id,
    utc_now,
)
from vcs_adapter import find_repo_root

__all__ = [
    "DEFAULT_CAPACITY", "GATE_ROLES", "TERMINAL_UNIT_STATUSES", "CapacityRunnerFn",
    "check_capacity", "check_int", "enforce_init_worktree_capacity", "find_unit",
    "load_capacity_defaults", "pick_limit", "probe_live_agents", "probe_memory_mb",
    "reapable_panes_rejection", "record_capacity_override", "terminal_cleanup_hint", "utc_now",
]

_ACTIVE_UNIT_STATUSES: frozenset[str] = frozenset({"running", "briefed", "review"})
_DEAD_AGENT_STATUSES: frozenset[str] = frozenset({"exited", "stopped", "dead", "closed"})
_MEMINFO_RE = re.compile(r"^(MemAvailable|MemTotal|SwapFree|SwapTotal):\s+(\d+)\b")
_VMSTAT_PAGE_RE = re.compile(r"page size of\s+(\d+)\s+bytes", re.IGNORECASE)
_VMSTAT_LINE_RE = re.compile(r"^Pages\s+(free|inactive|purgeable):\s+(\d+)\.?", re.IGNORECASE)
_MINIMAL_MCP_ADVISORY = (
    "workerMcpProfile='minimal' is advisory only: agy has no non-persistent per-session MCP "
    "suppression key; relying on capacity limits, slot pool, and auto-reaper."
)
CapacityRunnerFn = Callable[[list[str], float], Any]


def _exec_cmd(cmd: list[str], *, timeout: float, runner: CapacityRunnerFn | None = None) -> tuple[int, str, str]:
    try:
        if runner is not None:
            res = runner(list(cmd), timeout)
            if isinstance(res, tuple) and len(res) == 3:
                return (int(res[0]), str(res[1] or ""), str(res[2] or ""))
            if hasattr(res, "returncode"):
                return (int(res.returncode), str(getattr(res, "stdout", "") or ""), str(getattr(res, "stderr", "") or ""))
            return (127, "", f"Unexpected runner return type: {type(res).__name__}")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=False, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


def probe_memory_mb(
    *, platform_name: str | None = None, meminfo_path: Path | None = None, runner: CapacityRunnerFn | None = None,
) -> dict[str, Any]:
    """Read host available/total/swap RAM in MiB using Python stdlib only; fail-soft to unavailable."""
    unavail: dict[str, Any] = {"availableMb": None, "totalMb": None, "swapFreeMb": None, "swapTotalMb": None, "source": "unavailable"}
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("linux"):
        try:
            text = (meminfo_path or Path("/proc/meminfo")).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return unavail
        vals = {m.group(1): int(m.group(2)) // 1024 for ln in text.splitlines() if (m := _MEMINFO_RE.match(ln.strip()))}
        if "MemAvailable" not in vals:
            return unavail
        return {"availableMb": vals["MemAvailable"], "totalMb": vals.get("MemTotal"), "swapFreeMb": vals.get("SwapFree"), "swapTotalMb": vals.get("SwapTotal"), "source": "proc_meminfo"}
    if plat == "darwin":
        rc, out, _ = _exec_cmd(["vm_stat"], timeout=1.0, runner=runner)
        if rc != 0 or not (pm := _VMSTAT_PAGE_RE.search(out)) or (page_size := int(pm.group(1))) <= 0:
            return unavail
        pages = {m.group(1).lower(): int(m.group(2)) for ln in out.splitlines() if (m := _VMSTAT_LINE_RE.match(ln.strip()))}
        if "free" not in pages or "inactive" not in pages:
            return unavail
        avail = (pages["free"] + pages["inactive"] + pages.get("purgeable", 0)) * page_size // 1048576
        src_rc, src_out, _ = _exec_cmd(["sysctl", "-n", "hw.memsize"], timeout=1.0, runner=runner)
        total = int(src_out.strip()) // 1048576 if (src_rc == 0 and src_out.strip().isdigit()) else None
        return {"availableMb": avail, "totalMb": total, "swapFreeMb": None, "swapTotalMb": None, "source": "vm_stat"}
    return unavail


def _extract_agent_list(raw: Any) -> list[Mapping[str, Any]] | None:
    if isinstance(raw, list):
        return [a for a in raw if isinstance(a, Mapping)]
    if not isinstance(raw, Mapping) or raw.get("error"):
        return None
    for box in (raw.get("result"), raw):
        if isinstance(box, list):
            return [a for a in box if isinstance(a, Mapping)]
        if isinstance(box, Mapping):
            for key in ("agents", "items"):
                if isinstance(box.get(key), list):
                    return [a for a in box[key] if isinstance(a, Mapping)]
    return None


def _pane_unit_index(state: Mapping[str, Any]) -> tuple[dict[str, Mapping[str, Any]], set[str], set[str]]:
    by_pane: dict[str, Mapping[str, Any]] = {}
    for u in (state.get("units") or ()):
        if isinstance(u, Mapping) and u.get("paneId"):
            pid = str(u["paneId"]).strip()
            if pid and (pid not in by_pane or str(u.get("status") or "") not in TERMINAL_UNIT_STATUSES):
                by_pane[pid] = u
    umap = units_by_id(state)
    slots = state.get("slots") if isinstance(state.get("slots"), Mapping) else {}
    busy: set[str] = set()
    tracked: set[str] = set(by_pane.keys())
    for s in slots.values():
        if not isinstance(s, Mapping):
            continue
        sp = slot_panes(s, umap)
        tracked.update(sp)
        if s.get("status") == "busy":
            busy.update(sp)
    for pid in (state.get("ownedPanes") or ()):
        p = str(pid or "").strip()
        if p:
            tracked.add(p)
    return (by_pane, busy, tracked)


def _hibernated_index(state: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    hib_units: set[str] = set()
    hib_panes: set[str] = set()
    raw_hib = state.get("hibernatedSessions")
    if isinstance(raw_hib, Mapping):
        for uid, rec in raw_hib.items():
            if not isinstance(rec, Mapping):
                continue
            if u := str(rec.get("unitId") or uid or "").strip():
                hib_units.add(u)
            if cp := str(rec.get("closedPaneId") or "").strip():
                hib_panes.add(cp)
    for s in (state.get("slots") if isinstance(state.get("slots"), Mapping) else {}).values():
        if isinstance(s, Mapping) and s.get("status") == "hibernated":
            if u := str(s.get("unitId") or "").strip():
                hib_units.add(u)
            if sp := str(s.get("paneId") or "").strip():
                hib_panes.add(sp)
    return (hib_units, hib_panes)


def reapable_panes_rejection(reapable: Sequence[Mapping[str, Any]], *, queued: bool = False) -> dict[str, Any]:
    return {
        "ok": False,
        "code": "REAPABLE_PANES_PRESENT",
        "reason": (
            "Hibernate or close settled terminal worker panes first "
            "(orch-guard.py hibernate-slot + herdr pane close), or pass --force-override."
        ),
        "reapableMergedPanes": list(reapable),
        "warnings": [],
        **({"queued": True} if queued else {}),
    }


def _offline_agent_census(
    st: Mapping[str, Any], eff_ws: str, excluded: set[str], unit_by_pane: Mapping[str, Mapping[str, Any]],
    busy_panes: set[str], hib_units: set[str], hib_panes: set[str],
) -> dict[str, Any]:
    live_keys: set[str] = set()
    reapable: list[dict[str, Any]] = []
    umap = units_by_id(st)
    for u in (st.get("units") or ()):
        if isinstance(u, Mapping) and str(u.get("status") or "") in _ACTIVE_UNIT_STATUSES:
            uid = str(u.get("id") or "").strip()
            pid = str(u.get("paneId") or "").strip()
            if uid not in hib_units and pid not in excluded and pid not in hib_panes:
                live_keys.add(pid or f"unit:{uid}")
    for sid, s in (st.get("slots") if isinstance(st.get("slots"), Mapping) else {}).items():
        if isinstance(s, Mapping):
            sp = slot_panes(s, umap)
            pid = str(s.get("paneId") or "").strip() or (next(iter(sorted(sp)), ""))
            if s.get("status") == "busy" and pid not in excluded:
                uid = str(s.get("unitId") or "").strip()
                live_keys.add(pid or (f"unit:{uid}" if uid else f"slot:{sid}"))
            elif s.get("status") == "free" and pid and pid not in excluded:
                live_keys.add(pid)
    for pid in (st.get("ownedPanes") or ()):
        p = str(pid or "").strip()
        if p and p not in excluded and p not in busy_panes and p not in hib_panes and p in unit_by_pane:
            u = unit_by_pane[p]
            uid = str(u.get("id") or "")
            if str(u.get("status") or "") in TERMINAL_UNIT_STATUSES and uid not in hib_units:
                live_keys.add(p)
                reapable.append({"paneId": p, "tabId": u.get("tabId"), "unitId": uid, "unitStatus": str(u.get("status")), "agentStatus": "idle"})
    return {"ok": True, "code": "OK", "offline": True, "workspace": eff_ws, "globalLiveAgents": len(live_keys), "workspaceLiveWorkers": len(live_keys), "reapableMergedPanes": reapable, "agents": []}


def probe_live_agents(
    *, state: Mapping[str, Any] | None = None, workspace: str | None = None, lead_pane: str | None = None,
    offline: bool = False, runner: CapacityRunnerFn | None = None, env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Inspect live Herdr agents across workspaces and identify reapable merged worker panes."""
    st, env_map = (state if isinstance(state, Mapping) else {}), (os.environ if env is None else env)
    hud = st.get("hud") if isinstance(st.get("hud"), Mapping) else {}
    eff_lead = (lead_pane or str(st.get("leadPaneId") or "").strip() or str(env_map.get("HERDR_PANE_ID") or "").strip())
    eff_ws = (workspace or str(st.get("workspaceId") or "").strip() or (eff_lead.split(":", 1)[0] if ":" in eff_lead else "") or str(env_map.get("HERDR_WORKSPACE_ID") or "").strip())
    excluded = {str(p).strip() for p in (eff_lead, hud.get("hudPaneId"), st.get("watchdogPaneId"), st.get("otlpPaneId")) if isinstance(p, str) and p.strip()}
    unit_by_pane, busy_panes, tracked_panes = _pane_unit_index(st)
    hib_units, hib_panes = _hibernated_index(st)
    if offline:
        return _offline_agent_census(st, eff_ws, excluded, unit_by_pane, busy_panes, hib_units, hib_panes)
    rc, out, err = _exec_cmd(["herdr", "agent", "list"], timeout=4.0, runner=runner)
    if rc != 0:
        return {"ok": False, "code": "AGENT_PROBE_FAILED", "reason": f"herdr agent list failed (rc={rc}): {(err or out).strip() or f'exit {rc}'}", "globalLiveAgents": 0, "workspaceLiveWorkers": 0, "reapableMergedPanes": [], "agents": []}
    try:
        entries = _extract_agent_list(json.loads(out))
    except json.JSONDecodeError as exc:
        entries, err = None, f"invalid JSON: {exc.msg}"
    if entries is None:
        return {"ok": False, "code": "AGENT_PROBE_FAILED", "reason": f"herdr agent list returned unusable payload: {err or out.strip()[:120]}", "globalLiveAgents": 0, "workspaceLiveWorkers": 0, "reapableMergedPanes": [], "agents": []}
    agents, reapable, ws_workers = [], [], 0
    for item in entries:
        status = str(item.get("agent_status") or item.get("status") or "").strip().lower()
        if item.get("alive") is False or status in _DEAD_AGENT_STATUSES:
            continue
        pid = str(item.get("pane_id") or item.get("paneId") or "").strip()
        ws = str(item.get("workspace_id") or item.get("workspaceId") or (pid.split(":", 1)[0] if ":" in pid else "")).strip()
        tid = str(item.get("tab_id") or item.get("tabId") or "").strip()
        agents.append({"paneId": pid, "workspaceId": ws, "tabId": tid, "status": status, "kind": str(item.get("agent") or item.get("kind") or "").strip()})
        if (not eff_ws or ws == eff_ws or (pid and pid in tracked_panes)) and pid not in excluded:
            ws_workers += 1
            if status in {"idle", "done"} and pid in unit_by_pane and pid not in busy_panes and pid not in hib_panes:
                u = unit_by_pane[pid]
                uid = str(u.get("id") or "")
                if str(u.get("status") or "") in TERMINAL_UNIT_STATUSES and uid not in hib_units:
                    reapable.append({"paneId": pid, "tabId": tid or u.get("tabId"), "unitId": uid, "unitStatus": str(u.get("status")), "agentStatus": status})
    return {"ok": True, "code": "OK", "offline": False, "workspace": eff_ws, "globalLiveAgents": len(agents), "workspaceLiveWorkers": ws_workers, "reapableMergedPanes": reapable, "agents": agents}


def check_capacity(
    *, state_path: Path | None = None, plan_path: Path | None = None, config_path: Path | None = None,
    state: Mapping[str, Any] | None = None, plan: Mapping[str, Any] | None = None, unit_id: str | None = None,
    workspace: str | None = None, lead_pane: str | None = None, max_workers: int | None = None,
    max_global: int | None = None, min_mem_mb: int | None = None, weight: int | None = None,
    allow_unknown_mem: bool = False, offline: bool = False, agents_probe: Mapping[str, Any] | None = None,
    agent_runner: CapacityRunnerFn | None = None, mem_runner: CapacityRunnerFn | None = None,
    platform_name: str | None = None, meminfo_path: Path | None = None, env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Evaluate worker/global concurrency caps and host memory pressure fail-closed."""
    st = state if state is not None else (_read_json_optional(state_path) if state_path else {})
    pl = plan if plan is not None else (_read_json_optional(plan_path) if plan_path else {})
    defaults = load_capacity_defaults(config_path)
    eff_max_w, eff_max_g = pick_limit("maxLiveWorkers", max_workers, st, pl, defaults), pick_limit("maxGlobalAgents", max_global, st, pl, defaults)
    eff_min_m, unit_rec = pick_limit("minAvailableMemMb", min_mem_mb, st, pl, defaults), find_unit(unit_id, st, pl)
    raw_w = weight if weight is not None else (unit_rec.get("slotWeight") if unit_rec.get("slotWeight") is not None else defaults["slotWeightDefault"])
    eff_w = check_int(raw_w, "weight", 1, 4)
    warnings = [_MINIMAL_MCP_ADVISORY] if (unit_rec.get("workerMcpProfile") or st.get("workerMcpProfile") or pl.get("workerMcpProfile")) == "minimal" else []
    agents = dict(agents_probe) if agents_probe is not None else probe_live_agents(state=st, workspace=workspace, lead_pane=lead_pane, offline=offline, runner=agent_runner, env=env)
    mem = probe_memory_mb(platform_name=platform_name, meminfo_path=meminfo_path, runner=mem_runner)
    metrics = {
        "workspaceLiveWorkers": agents["workspaceLiveWorkers"], "globalLiveAgents": agents["globalLiveAgents"],
        "weight": eff_w, "maxLiveWorkers": eff_max_w, "maxGlobalAgents": eff_max_g, "minAvailableMemMb": eff_min_m,
        "availableMb": mem["availableMb"], "totalMb": mem["totalMb"],
        "swapFreeMb": mem["swapFreeMb"], "swapTotalMb": mem["swapTotalMb"], "memSource": mem["source"], "offline": bool(offline),
    }
    if not agents["ok"]:
        return {"ok": False, "code": "AGENT_PROBE_FAILED", "reason": agents["reason"], "metrics": metrics, "reapableMergedPanes": [], "warnings": warnings}
    if agents["workspaceLiveWorkers"] + eff_w > eff_max_w:
        return {"ok": False, "code": "WORKER_LIMIT_EXCEEDED", "reason": f"workspace workers {agents['workspaceLiveWorkers']} + weight {eff_w} > maxLiveWorkers {eff_max_w}", "metrics": metrics, "reapableMergedPanes": agents["reapableMergedPanes"], "warnings": warnings}
    if agents["globalLiveAgents"] + eff_w > eff_max_g:
        return {"ok": False, "code": "GLOBAL_AGENT_LIMIT_EXCEEDED", "reason": f"global agents {agents['globalLiveAgents']} + weight {eff_w} > maxGlobalAgents {eff_max_g}", "metrics": metrics, "reapableMergedPanes": agents["reapableMergedPanes"], "warnings": warnings}
    if mem["availableMb"] is not None and mem["availableMb"] < eff_min_m:
        return {"ok": False, "code": "LOW_MEMORY", "reason": f"available memory {mem['availableMb']} MiB < minAvailableMemMb {eff_min_m} MiB", "metrics": metrics, "reapableMergedPanes": agents["reapableMergedPanes"], "warnings": warnings}
    if mem["availableMb"] is None:
        if not allow_unknown_mem:
            return {"ok": False, "code": "MEMORY_PROBE_UNAVAILABLE", "reason": "host memory probe returned unavailable; pass --allow-unknown-mem to override", "metrics": metrics, "reapableMergedPanes": agents["reapableMergedPanes"], "warnings": warnings}
        warnings.append("Host memory probe unavailable; continuing because unknown memory is permitted.")
    return {"ok": True, "code": "OK", "reason": None, "metrics": metrics, "reapableMergedPanes": agents["reapableMergedPanes"], "warnings": warnings}


def enforce_init_worktree_capacity(args: argparse.Namespace, *, agent_runner: CapacityRunnerFn | None = None) -> dict[str, Any]:
    """Run admission check for orch-guard init-worktree (verify retarget/slot reuse; audit overrides)."""
    wt, plan_path = Path(args.worktree), Path(args.plan)
    try:
        repo_root = find_repo_root(plan_path.resolve().parent)
    except ValueError:
        repo_root = plan_path.resolve().parent
    state_path = Path(args.state) if args.state else repo_root / ".orchestrator" / "state.json"
    decisions_path = Path(args.decisions) if args.decisions else state_path.parent / "decisions.md"
    st = _read_json_optional(state_path)
    umap = units_by_id(st)
    slots = st.get("slots") if isinstance(st.get("slots"), Mapping) else {}
    wt_real = os.path.realpath(str(wt))
    wt_exists = (wt / ".git").exists() or (wt / ".jj").is_dir()
    if bool(getattr(args, "retarget", False)):
        if wt_exists:
            return {"ok": True, "skipped": True, "warnings": []}
        return {"ok": False, "code": "RETARGET_NOT_FOUND", "reason": f"--retarget requires an existing git/jj worktree at {wt}", "warnings": []}
    audited_unit_slot = any(
        isinstance(s, Mapping) and s.get("unitId") == args.unit and s.get("status") == "busy"
        and ((swt := slot_worktree(s, umap)) is None or os.path.realpath(swt) == wt_real)
        and (s.get("capacityChecked") is True or s.get("overrideAudited") is True)
        for s in slots.values()
    )
    if wt_exists or audited_unit_slot:
        return {"ok": True, "skipped": True, "warnings": []}
    if bool(getattr(args, "skip_capacity_check", False)):
        is_offline = bool(getattr(args, "offline", False))
        force_override = bool(getattr(args, "force_override", False))
        reapable: list[dict[str, Any]] = []
        if not is_offline:
            live = probe_live_agents(state=st, offline=False, runner=agent_runner)
            if live.get("ok"):
                reapable = list(live.get("reapableMergedPanes") or [])
        if reapable and not force_override:
            return reapable_panes_rejection(reapable)
        metrics: dict[str, Any] = {"branch": args.branch, "worktree": str(wt)}
        if force_override:
            metrics.update({"forceOverride": True, "reapableCount": len(reapable)})
        record_capacity_override(
            state_path, decisions_path, actor="lead", unit_id=args.unit,
            reason="init-worktree --skip-capacity-check", metrics=metrics,
        )
        return {"ok": True, "skipped": True, "override": True, "warnings": ["Capacity check skipped via --skip-capacity-check (logged to decisions.md and events.jsonl)."]}
    return check_capacity(
        state_path=state_path, plan_path=plan_path, unit_id=args.unit,
        allow_unknown_mem=not bool(getattr(args, "strict_mem", False)),
        offline=bool(getattr(args, "offline", False)), agent_runner=agent_runner,
    )
