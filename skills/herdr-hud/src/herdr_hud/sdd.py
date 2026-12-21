"""Zero-LLM SDD dashboard renderer combining repo-context plan.json and .orchestrator/state.json."""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .ansi import style
from .finops_view import (
    _render_watchdog_badge,
    format_machine_badge,
    render_header_status_badges,
    resolve_finops_data,
)
from .pulse import format_duration
from .resource_view import count_hibernated_sessions, render_live_resource_badges
from .state import read_json_file
from .telemetry import compute_unit_duration_sec, format_unit_finops_badge

__all__ = ["_render_watchdog_badge", "discover_active_plan", "load_sdd_state_and_plan", "render_sdd_dashboard"]

_ACTIVE_STATUSES: frozenset[str] = frozenset({"running", "briefed", "review"})

_UNIT_STATUS_STYLE: Mapping[str, tuple[str, str]] = {
    "merged": ("✓", "green"), "done": ("✓", "green"), "running": ("▸", "cyan"),
    "briefed": ("▸", "cyan"), "review": ("▸", "yellow"), "blocked": ("⚠", "red"),
    "failed": ("✗", "red"), "stale": ("◌", "gray"), "skipped": ("–", "gray"), "pending": ("○", "gray"),
}

_UNIT_PRIORITY: Mapping[str, int] = {
    "blocked": 0, "failed": 1, "running": 2, "review": 3, "briefed": 4,
    "stale": 5, "pending": 6, "merged": 7, "done": 8, "skipped": 9,
}

_GATE_GLYPH: Mapping[str, tuple[str, str]] = {
    "pass": ("✓", "green"), "done": ("✓", "green"), "merged": ("✓", "green"),
    "running": ("⠋", "cyan"), "fail": ("✗", "red"), "failed": ("✗", "red"),
    "blocked": ("⚠", "red"), "stale": ("◌", "gray"), "skipped": ("–", "gray"), "pending": ("○", "gray"),
}

_DIFF_INS_RE = re.compile(r"(\d+)\s+insertion")
_DIFF_DEL_RE = re.compile(r"(\d+)\s+deletion")
_MODEL_DATE_RE = re.compile(r"-\d{8}$")
_MODEL_VENDOR_RE = re.compile(r"^(?:claude|gemini)-", re.IGNORECASE)
_GATE_PREFIX_RE = re.compile(r"^G\d+-", re.IGNORECASE)


def discover_active_plan(project_dir: Path) -> Mapping[str, Any]:
    """Return the first active context/changes/<slug>/plan.json outside archive/."""
    changes_dir = project_dir / "context" / "changes"
    if not changes_dir.is_dir():
        return {}
    candidates = sorted(
        p for p in changes_dir.glob("*/plan.json")
        if p.is_file() and p.parent.name != "archive"
    )
    return read_json_file(candidates[0]) if candidates else {}


def _resolve_plan_path(root: Path, raw_path: str) -> Path:
    candidate = Path(raw_path).expanduser()
    return candidate if candidate.is_absolute() else (root / candidate)


def _resolve_plan(root: Path, plan_path: str, orch_state: Mapping[str, Any], *, is_stale: bool) -> Mapping[str, Any]:
    if plan_path.strip():
        return read_json_file(_resolve_plan_path(root, plan_path.strip()))
    state_plan = str(orch_state.get("planPath", "")).strip() if not is_stale else ""
    if state_plan:
        loaded = read_json_file(_resolve_plan_path(root, state_plan))
        if loaded:
            return loaded
    return discover_active_plan(root)


def _state_matches_plan(orch_state: Mapping[str, Any], plan: Mapping[str, Any]) -> bool:
    if not orch_state:
        return False
    plan_slug = str(plan.get("changeSlug", "")).strip()
    if not plan or not plan_slug:
        return True
    state_slug = str(orch_state.get("changeSlug", "")).strip()
    return bool(state_slug) and state_slug == plan_slug


def _state_freshness(state_file: Path, ts: float, max_age_sec: int | None) -> tuple[bool, int | None]:
    if not state_file.is_file():
        return False, None
    try:
        mtime = state_file.stat().st_mtime
    except OSError:
        return False, None
    age = max(0, int(ts - mtime))
    return bool(max_age_sec is not None and age > max_age_sec), age


def _format_stale_age(age_sec: int) -> str:
    return f"{age_sec // 86400}d" if age_sec >= 86400 else format_duration(age_sec)


def _unit_is_live(unit: Mapping[str, Any], live_pane_ids: frozenset[str] | None, live_tab_ids: frozenset[str] | None) -> bool:
    if live_pane_ids is None or format_machine_badge(unit.get("machine")):
        return True
    pane_id = str(unit.get("paneId") or unit.get("pane_id") or "").strip()
    if pane_id and pane_id in live_pane_ids:
        return True
    tab_id = str(unit.get("tabId") or unit.get("tab_id") or "").strip()
    return bool(tab_id and live_tab_ids and tab_id in live_tab_ids)


def _reconcile_unit(
    unit: Mapping[str, Any], *, is_stale: bool, live_pane_ids: frozenset[str] | None, live_tab_ids: frozenset[str] | None
) -> dict[str, Any]:
    status = str(unit.get("status", "pending"))
    if status not in _ACTIVE_STATUSES or (not is_stale and _unit_is_live(unit, live_pane_ids, live_tab_ids)):
        return dict(unit)
    updated = {**dict(unit), "status": "stale"}
    if str(updated.get("currentStage", "")) in _ACTIVE_STATUSES:
        updated["currentStage"] = "stale"
    stage_states = updated.get("stageStates")
    if isinstance(stage_states, Mapping):
        updated["stageStates"] = {k: ("stale" if str(v) in _ACTIVE_STATUSES else v) for k, v in stage_states.items()}
    return updated


def _merge_units(orch_state: Mapping[str, Any], plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    plan_units = plan.get("units") if isinstance(plan.get("units"), list) else []
    use_state = _state_matches_plan(orch_state, plan)
    state_units = orch_state.get("units") if (use_state and isinstance(orch_state.get("units"), list)) else []
    if not state_units and not plan_units:
        return []
    if not plan_units:
        return [dict(u) for u in state_units if isinstance(u, Mapping)]
    if not state_units:
        return [dict(pu) for pu in plan_units if isinstance(pu, Mapping)]
    state_by_id = {
        str(u["id"]): dict(u) for u in state_units if isinstance(u, Mapping) and u.get("id")
    }
    merged = [
        {**dict(pu), **state_by_id.get(str(pu.get("id", "")), {})}
        for pu in plan_units
        if isinstance(pu, Mapping)
    ]
    plan_ids = {str(pu.get("id", "")) for pu in plan_units if isinstance(pu, Mapping)}
    extras = [dict(u) for u in state_units if isinstance(u, Mapping) and str(u.get("id", "")) not in plan_ids]
    return [*merged, *extras]


def _short_worktree_diff(worktree: str) -> str:
    if not worktree or not Path(worktree).is_dir():
        return ""
    try:
        proc = subprocess.run(
            ["git", "-C", worktree, "diff", "--shortstat"],
            capture_output=True, text=True, timeout=0.2, check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ""
    if proc.returncode != 0 or not proc.stdout.strip():
        return ""
    ins_m = _DIFF_INS_RE.search(proc.stdout)
    del_m = _DIFF_DEL_RE.search(proc.stdout)
    ins = int(ins_m.group(1)) if ins_m else 0
    dels = int(del_m.group(1)) if del_m else 0
    return f"+{ins} -{dels}" if (ins or dels) else ""


def _render_progress_blocks(units: list[dict[str, Any]]) -> str:
    glyph_for = {
        "merged": ("■", "green"),
        "done": ("■", "green"),
        "running": ("▸", "cyan"),
        "review": ("▸", "yellow"),
        "briefed": ("▸", "cyan"),
        "blocked": ("⚠", "red"),
        "failed": ("✗", "red"),
        "stale": ("◌", "gray"),
    }
    blocks = "".join(
        style(glyph, fg=fg)
        for u in units[:16]
        for glyph, fg in [glyph_for.get(str(u.get("status", "pending")), ("□", "gray"))]
    )
    done_cnt = sum(1 for u in units if str(u.get("status", "")) in ("merged", "done"))
    pct = round((done_cnt / len(units)) * 100) if units else 0
    return f"{blocks} {style(f'{done_cnt}/{len(units)} ({pct}%)', fg='green' if done_cnt == len(units) else 'white')}"


def _gate_label(name: Any) -> str:
    raw = str(name)
    return (_GATE_PREFIX_RE.sub("", raw) or raw)[:3].upper()


def _render_gate_pills(unit: Mapping[str, Any]) -> str:
    status = str(unit.get("status", "pending"))
    stage_states = unit.get("stageStates") if isinstance(unit.get("stageStates"), Mapping) else {}
    if stage_states:
        pills = [
            style(f"{_gate_label(name)}{glyph}", fg=fg)
            for name, st in list(stage_states.items())[:5]
            for glyph, fg in [_GATE_GLYPH.get(str(st), ("○", "gray"))]
        ]
        if status == "stale":
            pills.append(style("stale", fg="gray"))
        return " ".join(pills)
    if status == "stale":
        return style("stale", fg="gray")
    req_gates = unit.get("requiredGates") if isinstance(unit.get("requiredGates"), list) else []
    if req_gates:
        return " ".join(style(f"{_gate_label(g)}○", fg="gray") for g in req_gates[:4])
    stage = str(unit.get("currentStage") or status or "pending")
    _, fg = _UNIT_STATUS_STYLE.get(status, ("○", "gray"))
    return style(stage, fg=fg)


def _short_model(raw: str) -> str:
    name = raw.strip().rsplit("/", 1)[-1]
    name = _MODEL_DATE_RE.sub("", name)
    return _MODEL_VENDOR_RE.sub("", name)[:18]


def _format_unit_row(
    unit: Mapping[str, Any],
    diff_stat: str,
    *,
    now: float | None = None,
    finops: Mapping[str, Any] | None = None,
) -> str:
    status = str(unit.get("status", "pending"))
    icon, fg = _UNIT_STATUS_STYLE.get(status, ("○", "gray"))
    uid = str(unit.get("id", "?"))
    role = str(unit.get("role") or "").strip()
    tag = _short_model(str(unit.get("model") or "")) or str(unit.get("modelTier") or "").strip()[:18]
    badge = f"{role}·{tag}" if (role and tag) else (role or tag)
    role_part = f" [{badge}]" if badge else ""
    machine_badge = format_machine_badge(unit.get("machine"))
    machine_part = f" {style(machine_badge, fg='magenta')}" if machine_badge else ""
    gates = _render_gate_pills(unit)
    diff_part = f" {style(diff_stat, fg='yellow')}" if diff_stat else ""
    dur, is_frozen = compute_unit_duration_sec(unit, time.time() if now is None else now)
    dur_part = f" {style(format_duration(dur), fg='gray', dim=is_frozen)}" if dur is not None else ""
    fin_badge = format_unit_finops_badge(finops, uid)
    fin_part = f" {style(fin_badge, fg='magenta')}" if fin_badge else ""
    title = str(unit.get("title", ""))
    return (
        f" {style(icon, fg=fg, bold=(status in ('running', 'blocked', 'failed')))} "
        f"{style(uid, fg='white', bold=True)}{style(role_part, fg='blue')}{machine_part} "
        f"{gates}{diff_part}{dur_part}{fin_part}  {title}"
    )


def load_sdd_state_and_plan(
    project_dir: str, *, plan_path: str = "", state_max_age_sec: int | None = None, now: float | None = None,
) -> tuple[Mapping[str, Any], Mapping[str, Any], bool, int | None]:
    """Load effective orchestrator state and active plan.json with staleness metadata."""
    root = Path(project_dir)
    ts = time.time() if now is None else now
    state_file = root / ".orchestrator" / "state.json"
    orch_state = read_json_file(state_file)
    is_stale, state_age_sec = _state_freshness(state_file, ts, state_max_age_sec)
    plan = _resolve_plan(root, plan_path, orch_state, is_stale=is_stale)
    effective_state = orch_state if _state_matches_plan(orch_state, plan) else {}
    return effective_state, plan, is_stale, state_age_sec


def _build_header_line(
    effective_state: Mapping[str, Any], plan: Mapping[str, Any], units: list[dict[str, Any]],
    hud_state: Mapping[str, Any], *, ts: float, is_stale: bool, state_age_sec: int | None,
    finops: Mapping[str, Any] | None = None, live_resources: Mapping[str, Any] | None = None,
) -> str:
    slug = str(effective_state.get("changeSlug") or plan.get("changeSlug") or "")
    tier = str(effective_state.get("tier") or plan.get("tier") or "")
    shift = effective_state.get("leadShift")
    stale_badge = (
        style(f"◌ stale {_format_stale_age(state_age_sec)}", fg="yellow")
        if (is_stale and effective_state and state_age_sec is not None)
        else ""
    )
    parts = [
        p for p in (
            style(f"📦 {slug}", fg="cyan", bold=True) if slug else "",
            style(f"Tier {tier}", fg="blue") if tier else "",
            _render_progress_blocks(units),
            style(f"Shift #{shift}", fg="gray") if shift else "",
            stale_badge,
            *render_header_status_badges(finops, plan, hud_state, ts, active_slice=slug),
            *render_live_resource_badges(hud_state, live_resources),
        )
        if p
    ]
    return " " + "  │  ".join(parts)


def render_sdd_dashboard(
    project_dir: str, hud_state: Mapping[str, Any], cols: int, max_rows: int, *,
    now: float | None = None, plan_path: str = "", live_pane_ids: frozenset[str] | None = None,
    live_tab_ids: frozenset[str] | None = None, state_max_age_sec: int | None = None,
    session_dir: Path | str | None = None, finops: Mapping[str, Any] | None = None,
    live_resources: Mapping[str, Any] | None = None,
) -> list[str]:
    """Render compact SDD header + prioritized unit/gate/diff rows for Layer 2 HUD."""
    if not project_dir or max_rows <= 0:
        return []
    ts = time.time() if now is None else now
    effective_state, plan, is_stale, state_age_sec = load_sdd_state_and_plan(
        project_dir, plan_path=plan_path, state_max_age_sec=state_max_age_sec, now=ts,
    )
    raw_units = _merge_units(effective_state, plan)
    if not raw_units:
        return []
    units = [
        _reconcile_unit(u, is_stale=is_stale, live_pane_ids=live_pane_ids, live_tab_ids=live_tab_ids)
        for u in raw_units
    ]
    finops_data = resolve_finops_data(finops, hud_state, session_dir)
    effective_resources = live_resources if live_resources is not None else (
        {"hibernated_count": hib} if (hib := count_hibernated_sessions(effective_state)) > 0 else None
    )
    header = _build_header_line(
        effective_state, plan, units, hud_state, ts=ts, is_stale=is_stale,
        state_age_sec=state_age_sec, finops=finops_data, live_resources=effective_resources,
    )
    ordered = sorted(units, key=lambda u: (_UNIT_PRIORITY.get(str(u.get("status", "pending")), 10), str(u.get("id", ""))))
    diff_budget = 3
    row_lines: list[str] = []
    for unit in ordered[: max(0, max_rows - 1)]:
        wt = str(unit.get("worktree", ""))
        diff_stat = ""
        if str(unit.get("status", "pending")) in ("running", "review") and wt and diff_budget > 0 and not format_machine_badge(unit.get("machine")):
            diff_stat = _short_worktree_diff(wt)
            diff_budget -= 1
        row_lines.append(_format_unit_row(unit, diff_stat, now=ts, finops=finops_data))
    return [header, *row_lines]
