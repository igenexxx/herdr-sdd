"""Layer 1 Pulse Bar renderer and live worker status/duration tracker."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .ansi import BG_PULSE, RESET, clip_ansi_line, join_badges, style, visible_width
from .herdr_insights import parse_pane_detection
from .telemetry import ExecutionClockTracker

StatusClockTracker = ExecutionClockTracker

SPINNER_FRAMES: tuple[str, ...] = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

STATUS_STYLES: Mapping[str, tuple[str, str]] = {
    "working": ("cyan", ""),
    "running": ("yellow", ""),
    "blocked": ("red", "⚠"),
    "done": ("green", "✓"),
    "idle": ("gray", "•"),
    "unknown": ("yellow", "?"),
}

STATUS_PRIORITY: Mapping[str, int] = {
    "blocked": 0,
    "working": 1,
    "running": 2,
    "done": 3,
    "unknown": 4,
    "idle": 5,
}


@dataclass(frozen=True)
class WorkerBadgeData:
    pane_id: str
    tab_id: str
    label: str
    agent_kind: str
    status: str
    elapsed_sec: int
    task: str
    is_lead: bool
    is_tracked: bool = False
    is_utility: bool = False


def parse_bg_shell_count(detection_text: str) -> int:
    """Extract running background shell count from a harness detection snapshot (e.g. Claude Code)."""
    return int(parse_pane_detection(detection_text).get("bg_shells", 0))


def format_duration(seconds: int) -> str:
    """Compact human-readable elapsed duration."""
    sec = max(0, int(seconds))
    if sec < 60:
        return f"{sec}s"
    mins, rem = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m{rem:02d}s"
    hours, rem_mins = divmod(mins, 60)
    return f"{hours}h{rem_mins:02d}m"


def related_workspace_ids(snapshot: Mapping[str, Any], workspace_id: str) -> frozenset[str]:
    """Return workspace_id plus any linked worktree workspaces sharing its repo root/key."""
    workspaces = [w for w in snapshot.get("workspaces", []) if isinstance(w, Mapping)]
    current = next((w for w in workspaces if w.get("workspace_id") == workspace_id), None)
    wt = current.get("worktree") if isinstance(current, Mapping) and isinstance(current.get("worktree"), Mapping) else {}
    repo_root = str(wt.get("repo_root") or "").strip()
    repo_key = str(wt.get("repo_key") or "").strip()
    if not repo_root and not repo_key:
        return frozenset({workspace_id}) if workspace_id else frozenset()
    linked = {
        str(w["workspace_id"])
        for w in workspaces
        if w.get("workspace_id")
        and isinstance(w.get("worktree"), Mapping)
        and (
            (repo_root and str(w["worktree"].get("repo_root") or "").strip() == repo_root)
            or (repo_key and str(w["worktree"].get("repo_key") or "").strip() == repo_key)
        )
    }
    return frozenset({workspace_id, *linked} if workspace_id else linked)


def _tab_label_map(snapshot: Mapping[str, Any], workspace_ids: frozenset[str]) -> dict[str, str]:
    tabs = snapshot.get("tabs", [])
    return {
        str(tab["tab_id"]): str(tab.get("label") or tab["tab_id"].split(":")[-1])
        for tab in tabs
        if isinstance(tab, Mapping) and tab.get("workspace_id") in workspace_ids and tab.get("tab_id")
    }


def _pane_label_map(
    snapshot: Mapping[str, Any],
    workspace_ids: frozenset[str],
    extra_panes: frozenset[str],
) -> dict[str, str]:
    panes = snapshot.get("panes", [])
    return {
        str(pane["pane_id"]): label
        for pane in panes
        if isinstance(pane, Mapping)
        and pane.get("pane_id")
        and (label := str(pane.get("label") or "").strip())
        and (pane.get("workspace_id") in workspace_ids or str(pane["pane_id"]) in extra_panes)
    }


def _short_worker_label(
    agent: Mapping[str, Any],
    pane_labels: Mapping[str, str],
    tab_labels: Mapping[str, str],
    custom_workers: Mapping[str, Any],
    *,
    is_lead: bool = False,
) -> str:
    pane_id = str(agent.get("pane_id", ""))
    meta = custom_workers.get(pane_id)
    if isinstance(meta, Mapping) and meta.get("name"):
        return str(meta["name"])
    pane_label = pane_labels.get(pane_id, "")
    if pane_label and pane_label != "hud":
        return pane_label
    if agent.get("name"):
        return str(agent["name"])
    tab_id = str(agent.get("tab_id", ""))
    fallback = tab_labels.get(tab_id, tab_id.split(":")[-1] or pane_id)
    if fallback.isdigit():
        kind = str(agent.get("agent") or "agent")
        return f"lead:{kind}" if is_lead else f"t{fallback}:{kind}"
    return fallback


def extract_workspace_workers(
    snapshot: Mapping[str, Any],
    *,
    workspace_id: str,
    lead_pane_id: str,
    hud_pane_id: str,
    state: Mapping[str, Any],
    tracker: StatusClockTracker,
    now: float,
    tracked_tabs: frozenset[str] = frozenset(),
) -> list[WorkerBadgeData]:
    """Extract sorted live agent entries for the workspace, linked worktrees, and tracked panes."""
    custom_workers = state.get("workers") if isinstance(state.get("workers"), Mapping) else {}
    ws_ids = related_workspace_ids(snapshot, workspace_id)
    tracked_panes = frozenset(str(k) for k in custom_workers)
    tab_labels = _tab_label_map(snapshot, ws_ids)
    pane_labels = _pane_label_map(snapshot, ws_ids, tracked_panes)
    raw_agents = snapshot.get("agents", [])

    workers = [
        WorkerBadgeData(
            pane_id=(pid := str(agent["pane_id"])),
            tab_id=(tid := str(agent.get("tab_id", ""))),
            label=_short_worker_label(agent, pane_labels, tab_labels, custom_workers, is_lead=(pid == lead_pane_id)),
            agent_kind=str(agent.get("agent", "agent")),
            status=str(agent.get("agent_status", "unknown")),
            elapsed_sec=tracker.elapsed_for(pid, str(agent.get("agent_status", "unknown")), now),
            task=str(custom_workers.get(pid, {}).get("task", ""))
            if isinstance(custom_workers.get(pid), Mapping)
            else "",
            is_lead=(pid == lead_pane_id),
            is_tracked=(pid in tracked_panes or (bool(tid) and tid in tracked_tabs)),
            is_utility=False,
        )
        for agent in raw_agents
        if isinstance(agent, Mapping)
        and str(agent.get("pane_id", "")) not in ("", hud_pane_id)
        and (agent.get("workspace_id") in ws_ids or str(agent.get("pane_id", "")) in tracked_panes)
    ]
    return sorted(workers, key=lambda w: (w.is_lead, STATUS_PRIORITY.get(w.status, 9), w.label))


def select_utility_candidates(
    snapshot: Mapping[str, Any],
    *,
    workspace_id: str,
    hud_pane_id: str,
    agent_pane_ids: frozenset[str],
    tracked_panes: frozenset[str],
    tracked_tabs: frozenset[str],
    label_prefixes: Sequence[str],
    max_panes: int,
) -> list[Mapping[str, Any]]:
    """Select non-agent, non-HUD utility panes (e.g. deploy:*, cmd:*) eligible for liveness probing."""
    if max_panes <= 0:
        return []
    ws_ids = related_workspace_ids(snapshot, workspace_id)
    prefixes = tuple(p.lower() for p in label_prefixes if p)
    scored: list[tuple[int, str, Mapping[str, Any]]] = []
    for pane in snapshot.get("panes", []):
        if not isinstance(pane, Mapping):
            continue
        pid = str(pane.get("pane_id", ""))
        if not pid or pid == hud_pane_id or pid in agent_pane_ids:
            continue
        tid = str(pane.get("tab_id", ""))
        in_scope = pane.get("workspace_id") in ws_ids or pid in tracked_panes or (tid in tracked_tabs)
        if not in_scope:
            continue
        label = str(pane.get("label") or "").strip()
        low = label.lower()
        matches_prefix = any(low.startswith(pref) for pref in prefixes)
        if not (matches_prefix or pid in tracked_panes or tid in tracked_tabs):
            continue
        prio = 0 if (pid in tracked_panes or low.startswith("deploy:")) else 1
        scored.append((prio, label or pid, pane))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in scored[:max_panes]]


def build_utility_workers(
    snapshot: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    active_pane_ids: frozenset[str],
    *,
    workspace_id: str,
    state: Mapping[str, Any],
    tracker: StatusClockTracker,
    now: float,
) -> list[WorkerBadgeData]:
    """Convert currently executing utility panes into WorkerBadgeData rows."""
    if not active_pane_ids:
        return []
    custom_workers = state.get("workers") if isinstance(state.get("workers"), Mapping) else {}
    tab_labels = _tab_label_map(snapshot, related_workspace_ids(snapshot, workspace_id))
    return [
        WorkerBadgeData(
            pane_id=(pid := str(pane["pane_id"])),
            tab_id=(tid := str(pane.get("tab_id", ""))),
            label=str(pane.get("label") or "").strip() or tab_labels.get(tid, pid),
            agent_kind="utility",
            status="running",
            elapsed_sec=tracker.elapsed_for(pid, "running", now),
            task=str(custom_workers.get(pid, {}).get("task", ""))
            if isinstance(custom_workers.get(pid), Mapping)
            else "",
            is_lead=False,
            is_tracked=True,
            is_utility=True,
        )
        for pane in candidates
        if str(pane.get("pane_id", "")) in active_pane_ids
    ]


def _render_worker_badge(worker: WorkerBadgeData, tick: int, *, lead_bg_shells: int = 0) -> str:
    fg, fixed_icon = STATUS_STYLES.get(worker.status, ("gray", "?"))
    icon = SPINNER_FRAMES[tick % len(SPINNER_FRAMES)] if worker.status in ("working", "running") else fixed_icon
    bg_note = f" bg:{lead_bg_shells}" if (worker.is_lead and lead_bg_shells > 0) else ""
    if worker.status == "blocked":
        suffix = " BLOCKED"
    elif worker.status in ("working", "running") or worker.elapsed_sec > 0:
        suffix = f" {format_duration(worker.elapsed_sec)}{bg_note}"
    else:
        suffix = bg_note
    text = f"[{worker.label} {icon}{suffix}]"
    return style(text, fg=fg, bg=BG_PULSE, bold=(worker.status in ("blocked", "working", "running")))


def _partition_workers(workers: Sequence[WorkerBadgeData]) -> tuple[WorkerBadgeData | None, list[WorkerBadgeData], bool]:
    lead = next((w for w in workers if w.is_lead), None)
    active_or_tracked = [w for w in workers if not w.is_lead and (w.status != "idle" or w.is_tracked)]
    has_active_agent = any(not w.is_utility and w.status in ("blocked", "working", "done") for w in active_or_tracked)
    return lead, active_or_tracked, has_active_agent


def _select_badge_pool(workers: Sequence[WorkerBadgeData], *, lead_bg_shells: int) -> list[WorkerBadgeData]:
    lead, active_or_tracked, has_active_agent = _partition_workers(workers)
    if active_or_tracked:
        show_lead = lead is not None and not has_active_agent and (lead.status in ("working", "blocked") or lead_bg_shells > 0)
        return [lead, *active_or_tracked] if show_lead else active_or_tracked
    return [lead] if lead is not None else []


def _render_counts(
    workers: Sequence[WorkerBadgeData], *, lead_bg_shells: int = 0, lead_subagents: int = 0, tokens_text: str = "",
) -> str:
    lead, active_or_tracked, has_active_agent = _partition_workers(workers)
    target = list(active_or_tracked)
    if lead is not None and not has_active_agent and (lead.status in ("working", "blocked") or not target):
        target = [lead, *target]

    has_cmd, has_bg, has_sub = any(w.status == "running" for w in target), lead_bg_shells > 0, lead_subagents > 0
    ordered = (("blocked", "red", "blocked"), ("working", "cyan", "working"), ("running", "yellow", "cmd"), ("done", "green", "done"))
    parts = [
        style(f"{count} {label}", fg=fg, bg=BG_PULSE, bold=(key in ("blocked", "running")))
        for key, fg, label in ordered
        if (count := sum(1 for w in target if w.status == key)) > 0
    ]
    if has_sub:
        parts.append(style(f"sub:{lead_subagents}", fg="cyan", bg=BG_PULSE, bold=True))
    if has_bg:
        parts.append(style(f"bg:{lead_bg_shells}", fg="yellow", bg=BG_PULSE, bold=True))
    if tokens_text:
        if tokens_text.startswith("OTLP"):
            parts.append(style(tokens_text, fg="gray", bg=BG_PULSE))
        elif "tok" in tokens_text or "$" in tokens_text:
            parts.append(style(tokens_text, fg="magenta", bg=BG_PULSE))
        else:
            parts.append(style(f"{tokens_text} tok", fg="magenta", bg=BG_PULSE))
    idle_count = sum(1 for w in target if w.status == "idle" and (not w.is_lead or (not has_cmd and not has_bg and not has_sub)))
    if idle_count > 0:
        parts.append(style(f"{idle_count} idle", fg="gray", bg=BG_PULSE))
    return style(" · ", fg="gray", bg=BG_PULSE).join(parts) if parts else style("idle" if lead else "no agents", fg="gray", bg=BG_PULSE)


def render_pulse_bar(
    *, cols: int, tick: int, elapsed_sec: int, goal: str, workers: Sequence[WorkerBadgeData],
    snapshot_error: str = "", lead_bg_shells: int = 0, lead_subagents: int = 0, tokens_text: str = "",
) -> str:
    """Render the single guaranteed top pulse bar fitted cleanly to cols."""
    title_text = goal.strip() or "herdr-hud"
    left = (
        style(" ⚡ ", fg="yellow", bg=BG_PULSE, bold=True)
        + style(title_text[:34], fg="white", bg=BG_PULSE, bold=True)
        + style(f" {format_duration(elapsed_sec)}", fg="gray", bg=BG_PULSE)
    )
    if snapshot_error:
        err_part = style(f" │ snapshot err: {snapshot_error[:40]}", fg="red", bg=BG_PULSE)
        raw = left + err_part
    else:
        counts = _render_counts(workers, lead_bg_shells=lead_bg_shells, lead_subagents=lead_subagents, tokens_text=tokens_text)
        pipe = style(" │ ", fg="gray", bg=BG_PULSE)
        right = f"{pipe}{counts}{style(' ', bg=BG_PULSE)}"
        badge_pool = _select_badge_pool(workers, lead_bg_shells=lead_bg_shells)
        sep = style(" ", bg=BG_PULSE)
        mid_budget = max(0, cols - visible_width(left) - visible_width(right) - 4)
        badges = join_badges((_render_worker_badge(w, tick, lead_bg_shells=lead_bg_shells) for w in badge_pool), sep, mid_budget)
        middle = f"{pipe}{badges}" if badges else ""
        gap = max(0, cols - visible_width(left) - visible_width(middle) - visible_width(right))
        raw = left + middle + style(" " * gap, bg=BG_PULSE) + right

    clipped = clip_ansi_line(raw, cols)
    pad = max(0, cols - visible_width(clipped))
    return f"{clipped}{BG_PULSE}{' ' * pad}{RESET}" if pad else clipped
