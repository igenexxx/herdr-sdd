"""Layer 2 Generative Agent Canvas — declarative renderer strategy registry."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ansi import (
    auto_progress_bar,
    format_progress_bar,
    join_badges,
    render_view_tabs,
    style,
)
from .pulse import SPINNER_FRAMES, WorkerBadgeData, format_duration
from .sdd import render_sdd_dashboard
from .telemetry import format_pulse_usage_label


@dataclass(frozen=True)
class CanvasContext:
    session_dir: Path
    snapshot_path: Path
    cols: int
    rows: int
    total_rows: int
    workspace_id: str
    tab_id: str
    lead_pane_id: str
    state: Mapping[str, Any]
    workers: Sequence[WorkerBadgeData]
    payload: Mapping[str, Any]
    timeout_sec: float
    max_error_preview_chars: int
    project_dir: str = ""
    sdd_enabled: bool = False
    plan_path: str = ""
    sdd_state_max_age_sec: int | None = None
    live_pane_ids: frozenset[str] | None = None
    live_tab_ids: frozenset[str] | None = None
    live_resources: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class RendererSpec:
    filename: str
    kind: str  # "exec" | "static"
    command_prefix: tuple[str, ...] = ()
    full_frame: bool = False


RENDERER_SPECS: tuple[RendererSpec, ...] = (
    RendererSpec(filename="full_render.py", kind="exec", command_prefix=("python3",), full_frame=True),
    RendererSpec(filename="full_render.mjs", kind="exec", command_prefix=("node",), full_frame=True),
    RendererSpec(filename="full_render.js", kind="exec", command_prefix=("node",), full_frame=True),
    RendererSpec(filename="full_render.sh", kind="exec", command_prefix=("bash",), full_frame=True),
    RendererSpec(filename="full_board.ansi", kind="static", full_frame=True),
    RendererSpec(filename="full_board.txt", kind="static", full_frame=True),
    RendererSpec(filename="render.py", kind="exec", command_prefix=("python3",)),
    RendererSpec(filename="render.mjs", kind="exec", command_prefix=("node",)),
    RendererSpec(filename="render.js", kind="exec", command_prefix=("node",)),
    RendererSpec(filename="render.sh", kind="exec", command_prefix=("bash",)),
    RendererSpec(filename="board.ansi", kind="static"),
    RendererSpec(filename="board.txt", kind="static"),
)


def discover_renderer(session_dir: Path) -> tuple[RendererSpec, Path] | None:
    """Return the highest-priority renderer artifact present in session_dir."""
    return next(
        ((spec, candidate) for spec in RENDERER_SPECS if (candidate := session_dir / spec.filename).is_file()),
        None,
    )


def is_full_frame_renderer(session_dir: Path) -> bool:
    """Return True when the active renderer owns all terminal rows (including Row 1)."""
    discovered = discover_renderer(session_dir)
    return bool(discovered and discovered[0].full_frame)


def _renderer_env(ctx: CanvasContext) -> dict[str, str]:
    env = dict(os.environ)
    src_dir = str(Path(__file__).resolve().parents[1])
    existing_pp = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and p != src_dir]
    ui = ctx.payload.get("ui") if isinstance(ctx.payload.get("ui"), Mapping) else {}
    env.update({
        "HUD_COLS": str(ctx.cols),
        "HUD_ROWS": str(ctx.rows),
        "HUD_TOTAL_ROWS": str(ctx.total_rows),
        "HUD_SESSION_DIR": str(ctx.session_dir),
        "HUD_SNAPSHOT_PATH": str(ctx.snapshot_path),
        "HUD_WORKSPACE_ID": ctx.workspace_id,
        "HUD_TAB_ID": ctx.tab_id,
        "HUD_LEAD_PANE_ID": ctx.lead_pane_id,
        "HUD_SRC_DIR": src_dir,
        "HUD_VIEW": str(int(ui.get("view", 1) or 1)),
        "HUD_HIDE_DONE": "1" if ui.get("hide_done") else "0",
        "HUD_SCROLL": str(max(0, int(ui.get("scroll", 0) or 0))),
        "PYTHONPATH": os.pathsep.join([src_dir, *existing_pp]),
        "CLICOLOR_FORCE": "1",
        "FORCE_COLOR": "1",
    })
    if ctx.project_dir:
        env["HUD_PROJECT_DIR"] = ctx.project_dir
    return env


def _format_error_banner(filename: str, reason: str, max_chars: int) -> list[str]:
    compact = " ".join(reason.strip().splitlines()[-2:])[:max_chars]
    return [
        style(f" ⚠ Canvas renderer error ({filename}):", fg="red", bold=True),
        style(f"   {compact or 'no stderr output'}", fg="yellow"),
        style("   Fix the script — hot-reloads automatically on next tick.", fg="gray", dim=True),
    ]


def _run_exec_renderer(spec: RendererSpec, path: Path, ctx: CanvasContext) -> list[str]:
    cmd = [*spec.command_prefix, str(path)]
    stdin_data = json.dumps(ctx.payload, ensure_ascii=False)
    try:
        proc = subprocess.run(
            cmd,
            input=stdin_data,
            capture_output=True,
            text=True,
            timeout=ctx.timeout_sec,
            env=_renderer_env(ctx),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return _format_error_banner(spec.filename, f"timed out after {ctx.timeout_sec:.1f}s", ctx.max_error_preview_chars)
    except OSError as exc:
        return _format_error_banner(spec.filename, str(exc), ctx.max_error_preview_chars)

    if proc.returncode != 0:
        detail = proc.stderr or proc.stdout or f"exit code {proc.returncode}"
        return _format_error_banner(spec.filename, detail, ctx.max_error_preview_chars)
    return proc.stdout.splitlines()


def _read_static_renderer(spec: RendererSpec, path: Path, ctx: CanvasContext) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return _format_error_banner(spec.filename, str(exc), ctx.max_error_preview_chars)


_STRATEGY_HANDLERS: Mapping[str, Callable[[RendererSpec, Path, CanvasContext], list[str]]] = {
    "exec": _run_exec_renderer,
    "static": _read_static_renderer,
}


_TAB_GLYPH: Mapping[str, tuple[str, str]] = {
    "working": ("●", "cyan"),
    "blocked": ("⚠", "red"),
    "done": ("✓", "green"),
    "idle": ("•", "gray"),
}


def _render_tabs_line(tabs: Any, cols: int) -> str:
    if not isinstance(tabs, list) or not tabs:
        return ""
    badges = [
        style(
            f"[#{t.get('number') or i + 1} {str(t.get('label', ''))[:14]} {g}{st}]",
            fg=fg,
            bold=bool(t.get("focused")) or st in ("working", "blocked"),
        )
        for i, t in enumerate(tabs)
        if isinstance(t, Mapping)
        for st in [str(t.get("agent_status", "idle"))]
        for g, fg in [_TAB_GLYPH.get(st, ("•", "gray"))]
    ]
    joined = join_badges(badges, " ", max(10, cols - 8))
    return f" {style('Tabs:', fg='gray')} {joined}" if joined else ""


def _render_subagent_lines(detection: Mapping[str, Any], tick: int, limit: int) -> list[str]:
    subs = detection.get("subagents") if isinstance(detection.get("subagents"), list) else []
    if not subs or limit <= 0:
        return []
    spin = SPINNER_FRAMES[tick % len(SPINNER_FRAMES)]
    out: list[str] = []
    for sub in subs[:limit]:
        if not isinstance(sub, Mapping):
            continue
        owner = f"{sub['owner']}/" if sub.get("owner") else ""
        meta = " · ".join(p for p in (str(sub.get("elapsed", "")), f"{sub['tokens']} tok" if sub.get("tokens") else "") if p)
        tail = f"  {style(meta, fg='magenta')}" if meta else ""
        out.append(f"  {style('↳', fg='gray')} {style(spin, fg='cyan')} {style(owner + str(sub.get('type', 'sub')), fg='blue')}: {sub.get('task', '')}{tail}")
    return out


def _render_worker_rows(workers: Sequence[WorkerBadgeData], tick: int, limit: int) -> list[str]:
    spin = SPINNER_FRAMES[tick % len(SPINNER_FRAMES)]
    rows: list[str] = []
    for w in workers[: max(0, limit)]:
        if w.status in ("working", "running"):
            glyph, fg = spin, "cyan" if w.status == "working" else "yellow"
        elif w.status == "done":
            glyph, fg = "✓", "green"
        elif w.status == "blocked":
            glyph, fg = "⚠", "red"
        else:
            glyph, fg = "•", "gray"
        dur_text = format_duration(w.elapsed_sec) if (w.status in ("working", "running", "blocked") or w.elapsed_sec > 0) else "—"
        rows.append(
            f" {style(glyph, fg=fg)} {style(w.label, fg='white', bold=not w.is_lead)}  "
            f"{style(w.status, fg=fg)}  {style(dur_text, fg='gray')}  {style(w.task or w.agent_kind, fg='blue')}"
        )
    return rows


def _render_steps_lines(steps: Sequence[Any], limit: int, *, hide_done: bool = False, scroll: int = 0) -> list[str]:
    icon_map = {"done": ("✓", "green"), "in_progress": ("▸", "cyan"), "blocked": ("⚠", "red"), "pending": ("○", "gray")}
    filtered = [s for s in steps if isinstance(s, Mapping) and (not hide_done or str(s.get("status", "")) != "done")]
    return [
        " " + style(f"{icon} {item.get('title', '')}", fg=fg, dim=(str(item.get("status", "")) == "done"))
        for item in filtered[scroll : scroll + max(1, limit)]
        for icon, fg in [icon_map.get(str(item.get("status", "pending")), ("○", "gray"))]
    ]


def _render_fallback_header(ctx: CanvasContext, det: Mapping[str, Any], steps: Sequence[Any]) -> str:
    elapsed = int(ctx.payload.get("elapsed_sec", 0) or 0)
    phase = str(ctx.state.get("phase", "")).strip()
    progress_raw = str(ctx.state.get("progress", "")).strip()
    if not progress_raw and steps:
        done_n = sum(1 for s in steps if isinstance(s, Mapping) and str(s.get("status", "")) == "done")
        progress_str = f"{format_progress_bar(done_n, len(steps), width=14)} {style(f'{done_n}/{len(steps)}', fg='gray')}"
    else:
        progress_str = auto_progress_bar(progress_raw, width=14)
    usage = ctx.payload.get("usage_summary")
    if isinstance(usage, Mapping) and (usage.get("has_data") or usage.get("otlp_active")):
        usage_label = format_pulse_usage_label(usage)
        tok_part = style(usage_label, fg="gray" if usage_label.startswith("OTLP") else "magenta") if usage_label else ""
    else:
        tok_part = style(f"{det['tokens_text']} tok", fg="magenta") if det.get("tokens_text") else ""
    parts = [
        p for p in (
            style(phase, fg="cyan", bold=True) if phase else "",
            progress_str,
            style(f"⏱ {format_duration(elapsed)}", fg="gray") if elapsed > 0 and (phase or progress_str or det.get("model_text")) else "",
            style(str(det.get("model_text", "")), fg="blue") if det.get("model_text") else "",
            tok_part,
        )
        if p
    ]
    return (" " + "  │  ".join(parts)) if parts else ""


def render_fallback_canvas(ctx: CanvasContext) -> list[str]:
    """Built-in lively fallback canvas supporting interactive view switching, hide-done, and scroll."""
    ui = ctx.payload.get("ui") if isinstance(ctx.payload.get("ui"), Mapping) else {}
    view, hide_done, scroll = int(ui.get("view", 1) or 1), bool(ui.get("hide_done", False)), max(0, int(ui.get("scroll", 0) or 0))
    det = ctx.payload.get("detection") if isinstance(ctx.payload.get("detection"), Mapping) else {}
    tick = int(ctx.payload.get("tick", 0) or 0)
    steps = ctx.state.get("steps") if isinstance(ctx.state.get("steps"), list) else []
    body_budget = max(1, ctx.rows - (1 if ctx.rows >= 4 else 0))
    lines: list[str] = []
    if view == 2:
        if tabs_line := _render_tabs_line(ctx.payload.get("tabs"), ctx.cols):
            lines.append(tabs_line)
        rows = [*_render_worker_rows(ctx.workers, tick, 32), *_render_subagent_lines(det, tick, 32)]
        lines.extend(rows[scroll : scroll + max(0, body_budget - len(lines))] or [style(" No active agents or subagents.", fg="gray", dim=True)])
    else:
        if header := _render_fallback_header(ctx, det, steps):
            lines.append(header)
        if steps:
            lines.extend(_render_steps_lines(steps, body_budget - len(lines), hide_done=hide_done, scroll=scroll))
        elif ctx.sdd_enabled:
            lines.extend(render_sdd_dashboard(
                ctx.project_dir, ctx.state, ctx.cols, max(1, body_budget - len(lines)),
                plan_path=ctx.plan_path, live_pane_ids=ctx.live_pane_ids,
                live_tab_ids=ctx.live_tab_ids, state_max_age_sec=ctx.sdd_state_max_age_sec,
                session_dir=ctx.session_dir, finops=ctx.payload.get("finops"),
                live_resources=ctx.live_resources,
            ))
        if view == 1:
            if not lines:
                lines.extend(_render_worker_rows(ctx.workers, tick, body_budget))
            if (tabs_line := _render_tabs_line(ctx.payload.get("tabs"), ctx.cols)) and len(lines) < body_budget:
                lines.append(tabs_line)
            lines.extend(_render_subagent_lines(det, tick, max(0, body_budget - len(lines))))
    if not lines:
        lines.append(style(" Waiting for custom renderer (render.py / full_render.py / board.txt)...", fg="gray", dim=True))
    lines = lines[:body_budget]
    if ctx.rows >= 4:
        lines.append(render_view_tabs(("Overview", "Agents", "Items"), view, hide_done=hide_done))
    elif len(lines) < ctx.rows:
        lines.append(style(f" canvas: {ctx.session_dir}/render.py  ({ctx.cols}×{ctx.rows})", fg="gray", dim=True))
    return lines


def render_canvas(ctx: CanvasContext) -> list[str]:
    """Render Layer 2 canvas via highest-priority agent renderer or built-in fallback."""
    if ctx.rows <= 0:
        return []
    discovered = discover_renderer(ctx.session_dir)
    if discovered is None:
        return render_fallback_canvas(ctx)
    spec, path = discovered
    handler = _STRATEGY_HANDLERS[spec.kind]
    return handler(spec, path, ctx)
