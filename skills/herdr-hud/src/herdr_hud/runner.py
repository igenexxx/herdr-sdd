"""Flicker-free alternate-screen TUI loop for the Top Horizontal HUD pane."""

from __future__ import annotations

import os
import select
import shutil
import signal
import sys
import termios
import time
import tty
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, TextIO

from . import herdr_insights, pulse, telemetry
from .ansi import RESET, fit_lines_to_viewport
from .canvas import CanvasContext, is_full_frame_renderer, render_canvas
from .config import AppConfig
from .event_stream import HerdrEventStream
from .herdr_client import HerdrCommandError, HerdrPort
from .otlp_collector import start_embedded_otlp
from .pulse import WorkerBadgeData
from .resource_view import compute_live_resource_summary
from .sdd import load_sdd_state_and_plan
from .sidebar import sync_sidebar_metadata
from .socket_client import AdaptiveHerdrClient, SocketHerdrClient
from .state import read_json_file, write_json_atomic

ALT_SCREEN_ENTER = "\x1b[?1049h\x1b[?25l\x1b[?7l"
ALT_SCREEN_LEAVE = "\x1b[?7h\x1b[?25h\x1b[?1049l"
SYNC_START = "\x1b[?2026h"
SYNC_END = "\x1b[?2026l"


def build_frame(lines: list[str]) -> str:
    """Assemble an atomic, synchronized full-screen frame without scroll or flicker."""
    body = "\r\n".join(f"{line}{RESET}\x1b[K" for line in lines)
    return f"{SYNC_START}\x1b[H{body}\x1b[J{SYNC_END}"


def build_snapshot_payload(
    *, snapshot: Mapping[str, Any], session: Mapping[str, Any], state: Mapping[str, Any],
    workers: list[WorkerBadgeData], lead_bg_shells: int = 0, tabs: Sequence[Mapping[str, Any]] = (),
    detection: Mapping[str, Any] | None = None, ui: Mapping[str, Any] | None = None,
    otlp_endpoint: str = "", usage_summary: Mapping[str, Any] | None = None,
    live_resources: Mapping[str, Any] | None = None,
    now: float, tick: int, cols: int, canvas_rows: int,
) -> dict[str, Any]:
    """Build the unified JSON payload saved to snapshot.json and piped to render scripts."""
    return {
        "now": now, "tick": tick, "elapsed_sec": telemetry.compute_session_elapsed_sec(session, state, now),
        "lead_bg_shells": lead_bg_shells,
        "otlp_endpoint": otlp_endpoint or None,
        "usage_summary": dict(usage_summary) if usage_summary is not None else telemetry.summarize_finops_usage(None, otlp_endpoint=otlp_endpoint),
        "live_resources": dict(live_resources) if live_resources is not None else None,
        "detection": dict(detection) if detection is not None else herdr_insights.empty_detection(),
        "tabs": [dict(t) for t in tabs],
        "ui": dict(ui) if ui is not None else {"view": 1, "hide_done": False, "scroll": 0},
        "viewport": {"cols": cols, "canvas_rows": canvas_rows, "total_rows": canvas_rows + 1},
        "session": dict(session), "state": dict(state),
        "workers": [asdict(w) for w in workers], "herdr_snapshot": dict(snapshot),
    }


class HudRunner:
    """Runs the 1 Hz flicker-free two-layer HUD loop inside the top Herdr pane."""

    def __init__(
        self, *, cfg: AppConfig, herdr: HerdrPort, session_dir: Path,
        interval_sec: float | None = None, out: TextIO | None = None,
        clock: Callable[[], float] = time.time,
        size_fn: Callable[[], tuple[int, int]] | None = None,
        event_stream: HerdrEventStream | None = None,
        enable_otlp: bool | None = None,
    ) -> None:
        self._cfg, self._herdr, self._session_dir = cfg, herdr, session_dir
        self._interval = interval_sec if interval_sec is not None else cfg.hud.refresh_interval_sec
        self._out, self._enable_otlp = out or sys.stdout, enable_otlp
        self._clock, self._size_fn, self._events = clock, size_fn or self._terminal_size, event_stream
        self._hud_pane_id, self._tracker, self._stop, self._dirty = "", pulse.StatusClockTracker(), False, True
        self._last_sidebar_sync = self._last_utility_poll = self._last_bg_poll = 0.0
        self._active_utility_ids: frozenset[str] = frozenset()
        self._detection: dict[str, Any] = herdr_insights.empty_detection()
        self._view, self._hide_done, self._scroll = 1, False, 0

    def _probe_active_utilities(self, candidates: list[Mapping[str, Any]], now: float) -> frozenset[str]:
        if not candidates:
            self._active_utility_ids = frozenset()
            return self._active_utility_ids
        if (now - self._last_utility_poll) < self._cfg.pulse.utility_poll_interval_sec:
            return self._active_utility_ids
        active: list[str] = []
        for pane in candidates:
            pid = str(pane.get("pane_id", ""))
            try:
                info = self._herdr.pane_process_info(pid)
            except HerdrCommandError:
                continue
            shell_pid = info.get("shell_pid")
            fg_pgid = info.get("foreground_process_group_id")
            if shell_pid and fg_pgid and fg_pgid != shell_pid:
                active.append(pid)
        self._active_utility_ids = frozenset(active)
        self._last_utility_poll = now
        return self._active_utility_ids

    def _probe_pane_detections(
        self, lead_pane_id: str, agent_workers: Sequence[WorkerBadgeData], now: float,
    ) -> dict[str, Any]:
        if (now - self._last_bg_poll) < self._cfg.pulse.lead_bg_poll_interval_sec:
            return self._detection
        lines = max(20, self._cfg.pulse.lead_bg_tail_lines)
        lead_det = herdr_insights.parse_pane_detection(self._herdr.pane_read_detection(lead_pane_id, lines=lines)) if lead_pane_id else herdr_insights.empty_detection()
        active = [w for w in agent_workers if not w.is_lead and not w.is_utility and w.status == "working"][:2]
        worker_dets = [(w.label, herdr_insights.parse_pane_detection(self._herdr.pane_read_detection(w.pane_id, lines=lines))) for w in active]
        self._detection = herdr_insights.merge_detections(lead_det, worker_dets)
        self._last_bg_poll = now
        return self._detection

    @staticmethod
    def _terminal_size() -> tuple[int, int]:
        size = shutil.get_terminal_size(fallback=(100, 8))
        return max(20, size.columns), max(2, size.lines)

    def render_once(self, tick: int) -> str:
        """Fetch live Herdr snapshot, run Layer 1 + Layer 2 renderers, and return full frame."""
        now = self._clock()
        cols, total_rows = self._size_fn()
        canvas_rows = max(0, total_rows - 1)
        full_frame = is_full_frame_renderer(self._session_dir)
        effective_rows = total_rows if full_frame else canvas_rows

        session = read_json_file(self._session_dir / self._cfg.session.session_filename)
        state = read_json_file(self._session_dir / self._cfg.session.state_filename)
        workspace_id = str(session.get("workspace_id") or os.environ.get("HERDR_WORKSPACE_ID", ""))
        tab_id = str(session.get("tab_id") or os.environ.get("HERDR_TAB_ID", ""))
        lead_pane_id = str(session.get("lead_pane_id", ""))
        hud_pane_id = str(session.get("hud_pane_id") or os.environ.get("HERDR_PANE_ID", ""))
        self._hud_pane_id = hud_pane_id
        project_dir = str(session.get("project_dir") or os.getcwd())
        sdd_enabled = bool(session.get("sdd_enabled", False))
        plan_path = str(session.get("plan_path", ""))
        elapsed_sec = telemetry.compute_session_elapsed_sec(session, state, now)

        snapshot: Mapping[str, Any] = {}
        snapshot_error = ""
        try:
            snapshot = self._herdr.snapshot()
        except HerdrCommandError as exc:
            snapshot_error = str(exc)

        tracked_tabs = frozenset(str(t) for t in session.get("worker_tabs", []) if t)
        agent_workers = pulse.extract_workspace_workers(
            snapshot, workspace_id=workspace_id, lead_pane_id=lead_pane_id, hud_pane_id=hud_pane_id,
            state=state, tracker=self._tracker, now=now, tracked_tabs=tracked_tabs,
        )
        custom_workers = state.get("workers") if isinstance(state.get("workers"), Mapping) else {}
        tracked_panes = frozenset(str(k) for k in custom_workers)
        util_workers: list[WorkerBadgeData] = []
        detection = herdr_insights.empty_detection()
        tabs: list[dict[str, Any]] = []
        live_resources: dict[str, Any] | None = None
        if not snapshot_error:
            candidates = pulse.select_utility_candidates(
                snapshot, workspace_id=workspace_id, hud_pane_id=hud_pane_id,
                agent_pane_ids=frozenset(w.pane_id for w in agent_workers),
                tracked_panes=tracked_panes, tracked_tabs=tracked_tabs,
                label_prefixes=self._cfg.pulse.utility_label_prefixes, max_panes=self._cfg.pulse.max_utility_panes,
            )
            active_utils = self._probe_active_utilities(candidates, now)
            util_workers = pulse.build_utility_workers(
                snapshot, candidates, active_utils,
                workspace_id=workspace_id, state=state, tracker=self._tracker, now=now,
            )
            detection = self._probe_pane_detections(lead_pane_id, agent_workers, now)
            tabs = herdr_insights.extract_workspace_tabs(snapshot, pulse.related_workspace_ids(snapshot, workspace_id))
            orch_state, plan = load_sdd_state_and_plan(project_dir, plan_path=plan_path, state_max_age_sec=self._cfg.sdd.state_max_age_sec, now=now)[:2] if (sdd_enabled and project_dir) else ({}, {})
            live_resources = compute_live_resource_summary(
                snapshot, orch_state, plan=plan, workspace_id=workspace_id,
                lead_pane_id=lead_pane_id, hud_pane_id=hud_pane_id,
                max_live_workers=self._cfg.resources.max_live_workers,
                max_global_agents=self._cfg.resources.max_global_agents,
            )
        lead_bg_shells = int(detection.get("bg_shells", 0))
        workers = sorted([*agent_workers, *util_workers], key=lambda w: (w.is_lead, pulse.STATUS_PRIORITY.get(w.status, 9), w.label))

        snapshot_path = self._session_dir / self._cfg.session.snapshot_filename
        finops = read_json_file(self._session_dir / self._cfg.finops.finops_filename)
        otlp_endpoint = telemetry.read_otlp_endpoint(self._session_dir, session)
        active_slice = telemetry.resolve_active_slice(state, project_dir=project_dir, plan_path=plan_path)
        usage_summary = telemetry.summarize_finops_usage(finops, active_slice=active_slice, otlp_endpoint=otlp_endpoint)
        payload = build_snapshot_payload(
            snapshot=snapshot, session=session, state=state, workers=workers,
            lead_bg_shells=lead_bg_shells, tabs=tabs, detection=detection,
            ui={"view": self._view, "hide_done": self._hide_done, "scroll": self._scroll},
            otlp_endpoint=otlp_endpoint, usage_summary=usage_summary, live_resources=live_resources,
            now=now, tick=tick, cols=cols, canvas_rows=effective_rows,
        )
        if finops:
            payload["finops"] = finops
        write_json_atomic(snapshot_path, payload)

        if workspace_id and (now - self._last_sidebar_sync) >= 30.0:
            sync_sidebar_metadata(self._herdr, self._cfg, workspace_id=workspace_id, state=state)
            self._last_sidebar_sync = now

        pulse_bar = pulse.render_pulse_bar(
            cols=cols, tick=tick, elapsed_sec=elapsed_sec,
            goal=str(state.get("goal", "")), workers=workers, snapshot_error=snapshot_error,
            lead_bg_shells=lead_bg_shells, lead_subagents=int(detection.get("subagent_count", 0)),
            tokens_text=telemetry.format_pulse_usage_label(usage_summary),
        )
        live_pane_ids = (
            frozenset(str(p["pane_id"]) for p in snapshot.get("panes", []) if isinstance(p, Mapping) and p.get("pane_id"))
            if not snapshot_error else None
        )
        live_tab_ids = (
            frozenset(str(t["tab_id"]) for t in snapshot.get("tabs", []) if isinstance(t, Mapping) and t.get("tab_id"))
            if not snapshot_error else None
        )
        canvas_ctx = CanvasContext(
            session_dir=self._session_dir, snapshot_path=snapshot_path, cols=cols, rows=effective_rows,
            total_rows=total_rows, workspace_id=workspace_id, tab_id=tab_id, lead_pane_id=lead_pane_id,
            state=state, workers=workers, payload=payload, timeout_sec=self._cfg.hud.renderer_timeout_sec,
            max_error_preview_chars=self._cfg.hud.max_error_preview_chars, project_dir=project_dir,
            sdd_enabled=sdd_enabled, plan_path=plan_path, sdd_state_max_age_sec=self._cfg.sdd.state_max_age_sec,
            live_pane_ids=live_pane_ids, live_tab_ids=live_tab_ids, live_resources=live_resources,
        )
        raw_canvas = render_canvas(canvas_ctx)
        if full_frame:
            return build_frame(fit_lines_to_viewport(raw_canvas, total_rows, cols))
        fitted_canvas = fit_lines_to_viewport(raw_canvas, canvas_rows, cols)
        return build_frame([pulse_bar, *fitted_canvas])

    def _install_signals(self) -> None:
        def _handle_stop(_signum: int, _frame: Any) -> None:
            self._stop = True

        def _handle_winch(_signum: int, _frame: Any) -> None:
            self._dirty = True

        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGTERM, _handle_stop)
        if hasattr(signal, "SIGWINCH"):
            signal.signal(signal.SIGWINCH, _handle_winch)

    def _wait_for_next_tick(self, stdin_fd: int | None) -> None:
        start = self._clock()
        deadline, debounce_until = start + self._interval, start + 0.25
        while not self._stop and not self._dirty:
            now = self._clock()
            remaining = deadline - now
            if remaining <= 0:
                break
            if self._events is not None and now >= debounce_until and self._events.drain_wakeup(ignore_pane_id=self._hud_pane_id):
                self._dirty = True
                break
            wait_sec = min(0.1, remaining)
            if stdin_fd is None:
                time.sleep(wait_sec)
                continue
            try:
                ready, _, _ = select.select([stdin_fd], [], [], wait_sec)
            except (InterruptedError, OSError, ValueError):
                continue
            if ready:
                self._consume_key(stdin_fd)

    def _apply_key(self, ch: str) -> None:
        if "q" in ch or "\x03" in ch:
            self._stop = True
            return
        if ch in ("1", "2", "3", "4"):
            self._view, self._scroll, self._dirty = int(ch), 0, True
        elif ch in ("\t", "\x1b[C"):
            self._view, self._scroll, self._dirty = (self._view % 3) + 1, 0, True
        elif ch in ("\x1b[Z", "\x1b[D"):
            self._view, self._scroll, self._dirty = ((self._view - 2) % 3) + 1, 0, True
        elif "h" in ch:
            self._hide_done, self._scroll, self._dirty = not self._hide_done, 0, True
        elif ch in ("j", "\x1b[B"):
            self._scroll, self._dirty = self._scroll + 1, True
        elif ch in ("k", "\x1b[A"):
            self._scroll, self._dirty = max(0, self._scroll - 1), True
        elif "r" in ch:
            self._dirty = True

    def _consume_key(self, stdin_fd: int) -> None:
        try:
            ch = os.read(stdin_fd, 8).decode("utf-8", errors="ignore")
        except OSError:
            return
        self._apply_key(ch)

    def run_forever(self) -> int:
        """Enter alternate screen and render continuously until stopped."""
        self._install_signals()
        is_tty = sys.stdin.isatty()
        stdin_fd = sys.stdin.fileno() if is_tty else None
        old_term = termios.tcgetattr(stdin_fd) if stdin_fd is not None else None

        session = read_json_file(self._session_dir / self._cfg.session.session_filename)
        owned_otlp = start_embedded_otlp(
            self._session_dir, self._cfg.finops, session, enable_otlp=self._enable_otlp, clock=self._clock,
        )
        owned_events: HerdrEventStream | None = None
        if self._events is None and isinstance(self._herdr, (SocketHerdrClient, AdaptiveHerdrClient)):
            owned_events = HerdrEventStream(socket_path=self._herdr.socket_path)
            self._events = owned_events
        try:
            if stdin_fd is not None:
                tty.setcbreak(stdin_fd)
            self._out.write(ALT_SCREEN_ENTER)
            self._out.flush()

            tick = 0
            while not self._stop:
                self._dirty = False
                frame = self.render_once(tick)
                self._out.write(frame)
                self._out.flush()
                tick += 1
                self._wait_for_next_tick(stdin_fd)
        finally:
            if owned_otlp is not None:
                owned_otlp.close()
            if owned_events is not None:
                owned_events.close()
                self._events = None
            if stdin_fd is not None and old_term is not None:
                termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_term)
            self._out.write(ALT_SCREEN_LEAVE)
            self._out.flush()
        return 0
