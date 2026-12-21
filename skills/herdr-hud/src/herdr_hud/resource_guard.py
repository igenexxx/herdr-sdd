"""Watchdog memory/WIP alerts, secret-safe RSS probe, and 6-predicate merged-worker reaper."""

from __future__ import annotations

import inspect
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from .ansi import style
from .config import ResourcesConfig
from .herdr_client import HerdrCommandError, HerdrPort
from .pulse import related_workspace_ids

REAPABLE_AGENT_STATUSES: frozenset[str] = frozenset({"idle", "done"})
REAPABLE_UNIT_STATUSES: frozenset[str] = frozenset({"merged", "done", "skipped", "failed"})
MAX_REAPED_HISTORY, MAX_TOP_COMMS = 20, 5
_PS_ARGV: tuple[str, ...] = ("ps", "-eo", "pid,ppid,rss,comm")
_VM_PAGE_SIZE_RE = re.compile(r"page size of (\d+) bytes", re.IGNORECASE)
_VM_STAT_LINE_RE = re.compile(r"^Pages\s+(free|inactive|purgeable):\s+(\d+)\.", re.IGNORECASE)
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_UNAVAIL: Mapping[str, Any] = {"available_mb": None, "total_mb": None, "swap_free_mb": None, "swap_total_mb": None, "source": "unavailable"}


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_low_mem(available_mb: int | None, min_available_mem_mb: int) -> bool:
    return isinstance(available_mb, int) and not isinstance(available_mb, bool) and available_mb < min_available_mem_mb


def _probe_linux_meminfo(proc_meminfo: Path) -> dict[str, Any]:
    try:
        text = proc_meminfo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return dict(_UNAVAIL)
    parsed = {
        k.strip(): int(toks[0])
        for ln in text.splitlines()
        if ":" in ln for k, rest in [ln.split(":", 1)] if (toks := rest.strip().split()) and toks[0].isdigit()
    }
    if "MemAvailable" not in parsed:
        return dict(_UNAVAIL)
    return {
        "available_mb": parsed["MemAvailable"] // 1024, "total_mb": (parsed["MemTotal"] // 1024) if "MemTotal" in parsed else None,
        "swap_free_mb": (parsed["SwapFree"] // 1024) if "SwapFree" in parsed else None, "swap_total_mb": (parsed["SwapTotal"] // 1024) if "SwapTotal" in parsed else None, "source": "proc_meminfo",
    }


def _probe_macos_vm_stat(timeout_sec: float) -> dict[str, Any]:
    try:
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=timeout_sec, check=False, shell=False)
    except (OSError, subprocess.SubprocessError):
        return dict(_UNAVAIL)
    if vm.returncode != 0 or not vm.stdout:
        return dict(_UNAVAIL)
    page_m = _VM_PAGE_SIZE_RE.search(vm.stdout)
    page_size = int(page_m.group(1)) if page_m else 4096
    pages = {m.group(1).lower(): int(m.group(2)) for ln in vm.stdout.splitlines() if (m := _VM_STAT_LINE_RE.match(ln.strip()))}
    if not pages or page_size <= 0:
        return dict(_UNAVAIL)
    avail_mb = (pages.get("free", 0) + pages.get("inactive", 0) + pages.get("purgeable", 0)) * page_size // 1_048_576
    total_mb: int | None = None
    try:
        sc = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=timeout_sec, check=False, shell=False)
        total_mb = (int(sc.stdout.strip()) // 1_048_576) if (sc.returncode == 0 and sc.stdout.strip().isdigit()) else None
    except (OSError, subprocess.SubprocessError, ValueError):
        total_mb = None
    return {"available_mb": avail_mb, "total_mb": total_mb, "swap_free_mb": None, "swap_total_mb": None, "source": "vm_stat"}


def probe_memory_mb(timeout_sec: float = 1.0, *, proc_meminfo: Path = Path("/proc/meminfo"), platform: str | None = None) -> dict[str, Any]:
    """Read OS available/total/swap memory in MiB using stdlib only; fail soft when unavailable."""
    plat = sys.platform if platform is None else platform
    if plat.startswith("linux"):
        return _probe_linux_meminfo(proc_meminfo)
    return _probe_macos_vm_stat(timeout_sec) if plat == "darwin" else dict(_UNAVAIL)


def probe_process_rss_summary(timeout_sec: float = 1.0) -> list[dict[str, Any]]:
    """Return top 5 process comm groups by total RSS MiB via strictly `ps -eo pid,ppid,rss,comm`."""
    try:
        proc = subprocess.run(list(_PS_ARGV), capture_output=True, text=True, timeout=timeout_sec, check=False, shell=False)
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0 or not proc.stdout:
        return []
    totals: dict[str, list[int]] = {}
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit() and (comm := _CTRL_RE.sub("", parts[3].strip().rsplit("/", 1)[-1])[:32]):
            entry = totals.setdefault(comm, [0, 0])
            entry[0] += 1
            entry[1] += int(parts[2])
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1][1], kv[0]))[:MAX_TOP_COMMS]
    return [{"comm": comm, "count": cnt, "rss_mb": round(kb / 1024.0, 1)} for comm, (cnt, kb) in ranked]


def _protected_panes(lead_pane_id: str, hud_pane_id: str, orch_state: Mapping[str, Any]) -> frozenset[str]:
    hud = orch_state.get("hud")
    raw = (lead_pane_id, hud_pane_id, hud.get("hudPaneId") if isinstance(hud, Mapping) else None, orch_state.get("watchdogPaneId"), orch_state.get("otlpPaneId"), os.environ.get("HERDR_PANE_ID", ""))
    return frozenset(p.strip() for p in raw if isinstance(p, str) and p.strip())


def _index_unit_panes(orch_state: Mapping[str, Any]) -> dict[str, tuple[str, str, bool]]:
    grouped: dict[str, tuple[list[str], bool]] = {}
    for unit in orch_state.get("units", []) if isinstance(orch_state.get("units"), list) else ():
        if isinstance(unit, Mapping) and (pid := str(unit.get("paneId") or unit.get("pane_id") or "").strip()):
            uid = str(unit.get("id") or "?").strip() or "?"
            ok = str(unit.get("status", "")).strip() in REAPABLE_UNIT_STATUSES
            ids, all_ok = grouped.get(pid, ([], True))
            ids.append(uid)
            grouped[pid] = (ids, all_ok and ok)
    return {pid: (ids[-1], ",".join(sorted(ids)), all_ok) for pid, (ids, all_ok) in grouped.items()}


def _index_slot_panes(orch_state: Mapping[str, Any]) -> dict[str, str] | None:
    if "slots" not in orch_state or orch_state["slots"] is None:
        return {}
    raw = orch_state["slots"]
    if not isinstance(raw, (Mapping, list)):
        return None
    items = raw.values() if isinstance(raw, Mapping) else raw
    unit_panes: dict[str, list[str]] = {}
    for unit in orch_state.get("units", []) if isinstance(orch_state.get("units"), list) else ():
        if isinstance(unit, Mapping) and (uid := str(unit.get("id") or "").strip()) and (pid := str(unit.get("paneId") or unit.get("pane_id") or "").strip()):
            unit_panes.setdefault(uid, []).append(pid)
    by_pane: dict[str, str] = {}
    for slot in items:
        if not isinstance(slot, Mapping):
            return None
        last_units = slot.get("lastUnits")
        if last_units is not None and not isinstance(last_units, list):
            return None
        status = str(slot.get("status", "")).strip().lower() or "busy"
        if status == "hibernated":
            if direct := str(slot.get("paneId") or slot.get("pane_id") or "").strip():
                by_pane.setdefault(direct, "hibernated")
            continue
        pids: list[str] = []
        if direct := str(slot.get("paneId") or slot.get("pane_id") or "").strip():
            pids.append(direct)
        for ref in [slot.get("unitId"), *(last_units or ())]:
            if isinstance(ref, str) and (mapped := unit_panes.get(ref.strip())):
                pids.extend(mapped)
        for pid in pids:
            prev = by_pane.get(pid)
            if prev is None or prev == "hibernated" or (prev == "free" and status != "free"):
                by_pane[pid] = status
    return by_pane


def find_reapable_panes(
    snapshot: Mapping[str, Any], orch_state: Mapping[str, Any], *,
    lead_pane_id: str, hud_pane_id: str, available_mb: int | None, min_available_mem_mb: int,
    workspace_id: str = "",
) -> list[dict[str, Any]]:
    """Return panes satisfying predicates 1-4 (protected, idle/done, terminal unit, slot guard)."""
    slots = _index_slot_panes(orch_state)
    if slots is None:
        return []
    protected, units = _protected_panes(lead_pane_id, hud_pane_id, orch_state), _index_unit_panes(orch_state)
    ws_ids = related_workspace_ids(snapshot, workspace_id.strip()) if workspace_id.strip() else frozenset()
    agents_by_pane: dict[str, list[Mapping[str, Any]]] = {}
    for agent in snapshot.get("agents", []) if isinstance(snapshot.get("agents"), list) else ():
        if isinstance(agent, Mapping) and (pid := str(agent.get("pane_id", "")).strip()):
            agents_by_pane.setdefault(pid, []).append(agent)
    low_mem, out = _is_low_mem(available_mb, min_available_mem_mb), []
    for pid, entries in agents_by_pane.items():
        if pid in protected or (ws_ids and any(a.get("workspace_id") not in ws_ids for a in entries)):
            continue
        if any(str(a.get("agent_status", "")).strip() not in REAPABLE_AGENT_STATUSES for a in entries):
            continue
        u_entry, s_status = units.get(pid), slots.get(pid)
        if not u_entry or not u_entry[2] or (s_status is not None and (s_status != "free" or not low_mem)):
            continue
        out.append({"pane_id": pid, "unit_id": u_entry[0], "unit_sig": u_entry[1], "reason": "low_memory_free_slot" if s_status == "free" else "merged_idle"})
    return out


def reap_merged_panes(
    herdr: HerdrPort, snapshot: Mapping[str, Any], orch_state: Mapping[str, Any], eligible_since: dict[str, float], *,
    lead_pane_id: str, hud_pane_id: str, now: float, auto_reap_merged: bool, reap_merged_after_sec: int,
    available_mb: int | None, min_available_mem_mb: int,
    prev_reaped: Sequence[Mapping[str, Any]] = (), prev_reaped_count: int = 0,
    workspace_id: str = "", eligible_units: dict[str, str] | None = None,
) -> tuple[list[str], list[dict[str, Any]], int]:
    """Track continuous eligibility (predicate 5) and reap via close_pane when all 6 predicates hold."""
    candidates = find_reapable_panes(snapshot, orch_state, lead_pane_id=lead_pane_id, hud_pane_id=hud_pane_id, available_mb=available_mb, min_available_mem_mb=min_available_mem_mb, workspace_id=workspace_id)
    cand_sigs = {c["pane_id"]: str(c.get("unit_sig") or c["unit_id"]) for c in candidates}
    for mapping in (eligible_since, eligible_units) if eligible_units is not None else (eligible_since,):
        for stale in [pid for pid in mapping if pid not in cand_sigs]:
            del mapping[stale]
    for pid, sig in cand_sigs.items():
        if eligible_units is not None and pid in eligible_since and eligible_units.get(pid) != sig:
            eligible_since[pid] = now
        else:
            eligible_since.setdefault(pid, now)
        if eligible_units is not None:
            eligible_units[pid] = sig
    history = [dict(x) for x in prev_reaped if isinstance(x, Mapping)][-MAX_REAPED_HISTORY:]
    total = max(prev_reaped_count, len(history))
    if not auto_reap_merged:
        return [], history, total
    closed: list[str] = []
    for cand in candidates:
        pid = cand["pane_id"]
        if (now - eligible_since[pid]) < reap_merged_after_sec:
            continue
        try:
            herdr.close_pane(pid)
        except HerdrCommandError:
            continue
        eligible_since.pop(pid, None)
        if eligible_units is not None:
            eligible_units.pop(pid, None)
        closed.append(pid)
        history.append({"pane_id": pid, "unit_id": cand["unit_id"], "reason": cand["reason"], "reaped_at": now})
        total += 1
    return closed, history[-MAX_REAPED_HISTORY:], total


def _opt_int(sources: Sequence[Mapping[str, Any]], key: str, lo: int, hi: int, default: int) -> int:
    for src in sources:
        if _is_int(val := src.get(key)) and lo <= int(val) <= hi:
            return int(val)
    return default


def _invoke_probe(fn: Callable[..., Any] | None, default_fn: Callable[[float], Any], timeout_sec: float) -> Any:
    if fn is None:
        return default_fn(timeout_sec)
    return fn(timeout_sec) if len(inspect.signature(fn).parameters) > 0 else fn()


def evaluate_resources(
    snapshot: Mapping[str, Any], orch_state: Mapping[str, Any], *, workspace_id: str, lead_pane_id: str,
    hud_pane_id: str, cfg: ResourcesConfig, plan: Mapping[str, Any] | None = None,
    mem_info: Mapping[str, Any] | None = None, rss_probe_fn: Callable[..., list[dict[str, Any]]] | None = None,
    closed_pane_ids: AbstractSet[str] = frozenset(),
) -> tuple[str, dict[str, Any]]:
    """Evaluate live worker/global agent caps and OS memory pressure, returning (status, payload)."""
    sources = [s for s in (orch_state, plan or {}) if isinstance(s, Mapping)]
    max_live = _opt_int(sources, "maxLiveWorkers", 1, 32, cfg.max_live_workers)
    max_global = _opt_int(sources, "maxGlobalAgents", 1, 64, cfg.max_global_agents)
    min_mem = _opt_int(sources, "minAvailableMemMb", 128, 65536, cfg.min_available_mem_mb)
    mem = dict(mem_info) if isinstance(mem_info, Mapping) else probe_memory_mb(cfg.ps_probe_timeout_sec)
    avail_mb, swap_free_mb = mem.get("available_mb"), mem.get("swap_free_mb")
    protected, ws_ids = _protected_panes(lead_pane_id, hud_pane_id, orch_state), related_workspace_ids(snapshot, workspace_id)
    live_agents = [a for a in snapshot.get("agents", []) if isinstance(a, Mapping) and str(a.get("pane_id", "")).strip() not in closed_pane_ids]
    global_agents = len(live_agents)
    live_workers = sum(1 for a in live_agents if str(a.get("pane_id", "")).strip() not in protected and (not ws_ids or a.get("workspace_id") in ws_ids))
    reapable = [c for c in find_reapable_panes(snapshot, orch_state, lead_pane_id=lead_pane_id, hud_pane_id=hud_pane_id, available_mb=avail_mb, min_available_mem_mb=min_mem, workspace_id=workspace_id) if c["pane_id"] not in closed_pane_ids]
    status = "low_memory" if _is_low_mem(avail_mb, min_mem) else ("worker_limit_exceeded" if (live_workers > max_live or global_agents > max_global) else "")
    top_comms = _invoke_probe(rss_probe_fn, probe_process_rss_summary, cfg.ps_probe_timeout_sec) if status else []
    return status, {
        "live_workers": live_workers, "max_live_workers": max_live, "global_agents": global_agents, "max_global_agents": max_global,
        "reapable_count": len(reapable), "available_mb": avail_mb, "min_available_mem_mb": min_mem, "swap_free_mb": swap_free_mb, "top_comms": top_comms,
    }


def build_resource_prompt(status: str, payload: Mapping[str, Any]) -> str:
    """Build concise Lead wakeup prompt for low_memory or worker_limit_exceeded."""
    if status == "low_memory":
        return f"[watchdog] Low available memory ({payload.get('available_mb')}MB < {payload.get('min_available_mem_mb')}MB; workers={payload.get('live_workers')}, global={payload.get('global_agents')}, reapable={payload.get('reapable_count')}). Pause new launches and close settled idle panes."
    return f"[watchdog] Live agent cap exceeded (workers={payload.get('live_workers')}/{payload.get('max_live_workers')}, global={payload.get('global_agents')}/{payload.get('max_global_agents')}, reapable={payload.get('reapable_count')}). Close or park finished worker tabs before launching new units."


def render_resource_badge(hud_state: Mapping[str, Any]) -> str:
    """Render styled SDD header badge for low memory, WIP overflow, or reaped worker count."""
    wd = hud_state.get("watchdog") if isinstance(hud_state, Mapping) and isinstance(hud_state.get("watchdog"), Mapping) else {}
    status = str(wd.get("status", "")).strip()
    if status == "low_memory":
        avail = wd.get("available_mb")
        return style(f"⚠ MEM {int(avail)}M" if isinstance(avail, (int, float)) and not isinstance(avail, bool) else "⚠ MEM ?M", fg="red", bold=True)
    if status == "worker_limit_exceeded":
        live, mx, gl, gm = wd.get("live_workers"), wd.get("max_live_workers"), wd.get("global_agents"), wd.get("max_global_agents")
        if _is_int(live) and _is_int(mx) and int(live) > int(mx):
            return style(f"⚠ WIP {live}/{mx}", fg="red" if int(live) >= int(mx) + 2 else "yellow", bold=True)
        if _is_int(gl) and _is_int(gm) and int(gl) > int(gm):
            return style(f"⚠ WIP {gl}/{gm}", fg="red" if int(gl) >= int(gm) + 2 else "yellow", bold=True)
        return style(f"⚠ WIP {live if _is_int(live) else '?'}/{mx if _is_int(mx) else '?'}", fg="yellow", bold=True)
    if status in ("", "watching", "completed"):
        rc, rp = wd.get("reaped_count"), wd.get("reaped_panes")
        count = int(rc) if _is_int(rc) else (len(rp) if isinstance(rp, list) else 0)
        return style(f"♻ {count} reaped", fg="gray") if count > 0 else ""
    return ""


def attach_reap_history(
    payload: Mapping[str, Any], prev_watchdog: Mapping[str, Any] | None = None, *,
    reaped_panes: Sequence[Mapping[str, Any]] = (), reaped_count: int = 0,
) -> dict[str, Any]:
    """Merge existing reaped_panes/reaped_count from memory or prior watchdog state into payload."""
    merged, prev = dict(payload), prev_watchdog if isinstance(prev_watchdog, Mapping) else {}
    prev_rp = [dict(x) for x in prev.get("reaped_panes", []) if isinstance(x, Mapping)][-MAX_REAPED_HISTORY:] if isinstance(prev.get("reaped_panes"), list) else []
    prev_rc = max(0, int(prev["reaped_count"])) if _is_int(prev.get("reaped_count")) else len(prev_rp)
    mem_rp = [dict(x) for x in reaped_panes if isinstance(x, Mapping)][-MAX_REAPED_HISTORY:]
    mem_rc = max(reaped_count, len(mem_rp))
    rp = mem_rp if (mem_rc > prev_rc or (mem_rp and not prev_rp)) else prev_rp
    rc = max(mem_rc, prev_rc, len(rp))
    if rc > 0 or rp:
        merged.setdefault("reaped_panes", rp)
        merged.setdefault("reaped_count", rc)
    return merged


class ResourceMonitor:
    """Stateful per-watchdog coordinator for eligibility timers, safe reaping, and resource alerts."""

    def __init__(self, cfg: ResourcesConfig, *, auto_reap_override: bool | None = None, reap_after_override: int | None = None, mem_probe_fn: Callable[..., Mapping[str, Any]] | None = None, rss_probe_fn: Callable[..., list[dict[str, Any]]] | None = None) -> None:
        self._cfg, self._auto_ov, self._after_ov, self._mem_fn, self._rss_fn = cfg, auto_reap_override, reap_after_override, mem_probe_fn, rss_probe_fn
        self.eligible_since: dict[str, float] = {}
        self.eligible_units: dict[str, str] = {}
        self.reaped_panes: list[dict[str, Any]] = []
        self.reaped_count = 0

    def attach_reap_history(self, payload: Mapping[str, Any], prev_watchdog: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return attach_reap_history(payload, prev_watchdog, reaped_panes=self.reaped_panes, reaped_count=self.reaped_count)

    def step(self, *, herdr: HerdrPort, snapshot: Mapping[str, Any], orch_state: Mapping[str, Any], plan: Mapping[str, Any], hud_state: Mapping[str, Any], workspace_id: str, lead_pane_id: str, hud_pane_id: str, now: float) -> tuple[str, dict[str, Any]]:
        sources = [s for s in (orch_state, plan) if isinstance(s, Mapping)]
        auto_reap = self._cfg.auto_reap_merged if self._auto_ov is None else self._auto_ov
        reap_after = self._after_ov if self._after_ov is not None else _opt_int(sources, "reapMergedAfterSec", 10, 3600, self._cfg.reap_merged_after_sec)
        min_mem = _opt_int(sources, "minAvailableMemMb", 128, 65536, self._cfg.min_available_mem_mb)
        prev_wd = hud_state.get("watchdog") if isinstance(hud_state.get("watchdog"), Mapping) else {}
        prev_rp = prev_wd.get("reaped_panes") if isinstance(prev_wd.get("reaped_panes"), list) else self.reaped_panes
        prev_rc = int(prev_wd["reaped_count"]) if _is_int(prev_wd.get("reaped_count")) else max(self.reaped_count, len(prev_rp))
        mem_info = _invoke_probe(self._mem_fn, probe_memory_mb, self._cfg.ps_probe_timeout_sec)
        avail_mb = mem_info.get("available_mb") if isinstance(mem_info, Mapping) else None
        closed, self.reaped_panes, self.reaped_count = reap_merged_panes(herdr, snapshot, orch_state, self.eligible_since, lead_pane_id=lead_pane_id, hud_pane_id=hud_pane_id, now=now, auto_reap_merged=auto_reap, reap_merged_after_sec=reap_after, available_mb=avail_mb, min_available_mem_mb=min_mem, prev_reaped=prev_rp, prev_reaped_count=prev_rc, workspace_id=workspace_id, eligible_units=self.eligible_units)
        return evaluate_resources(snapshot, orch_state, workspace_id=workspace_id, lead_pane_id=lead_pane_id, hud_pane_id=hud_pane_id, cfg=self._cfg, plan=plan, mem_info=mem_info, rss_probe_fn=self._rss_fn, closed_pane_ids=frozenset(closed))
