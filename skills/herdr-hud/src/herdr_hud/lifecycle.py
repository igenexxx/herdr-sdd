"""Adaptive A+B lifecycle orchestration: start, update, status, stop."""

from __future__ import annotations

import shlex
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .config import AppConfig
from .herdr_client import (
    CallerContext,
    HerdrCommandError,
    HerdrPort,
    HudEnvironmentError,
    read_caller_context,
)
from .pulse import related_workspace_ids
from .sidebar import clear_sidebar_metadata, sync_sidebar_metadata
from .state import read_json_file, resolve_session_dir, write_json_atomic
from .telemetry import read_otlp_endpoint

__all__ = ["CallerContext", "HudEnvironmentError", "HudLifecycleService", "read_caller_context"]


def _pane_is_live(snapshot: Mapping[str, Any], pane_id: str) -> bool:
    panes = snapshot.get("panes", [])
    return any(isinstance(p, Mapping) and p.get("pane_id") == pane_id for p in panes)


def _merge_worker_updates(
    existing: Mapping[str, Any],
    updates: Sequence[str],
    clears: Sequence[str],
) -> dict[str, dict[str, str]]:
    merged: dict[str, dict[str, str]] = {
        str(k): dict(v) for k, v in existing.items() if isinstance(v, Mapping)
    }
    for entry in updates:
        if "=" not in entry:
            continue
        pane_id, task = entry.split("=", 1)
        pane_id = pane_id.strip()
        if not pane_id:
            continue
        current = merged.get(pane_id, {})
        current["task"] = task.strip()
        merged[pane_id] = current
    for pane_id in clears:
        merged.pop(pane_id.strip(), None)
    return merged


class HudLifecycleService:
    """Coordinates Variant A (Top Horizontal HUD) + Variant B (Native Sidebar) lifecycle."""

    def __init__(
        self, *, cfg: AppConfig, herdr: HerdrPort, executable_path: Path,
        clock: Callable[[], float] = time.time, sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._cfg = cfg
        self._herdr = herdr
        self._executable = executable_path
        self._clock = clock
        self._sleep = sleep_fn

    def _session_dir(self, caller: CallerContext, explicit_dir: str | None) -> Path:
        return resolve_session_dir(
            self._cfg.session,
            workspace_id=caller.workspace_id,
            lead_pane_id=caller.pane_id,
            explicit_dir=explicit_dir,
        )

    def start(
        self, *, caller: CallerContext, goal: str = "", ratio: float | None = None,
        min_rows: int | None = None, sidebar_only: bool = False, sdd: bool = False,
        plan_path: str | None = None, explicit_session_dir: str | None = None, no_otlp: bool = False,
    ) -> dict[str, Any]:
        """Start (or idempotently reuse) the adaptive Top HUD + Sidebar session."""
        session_dir = self._session_dir(caller, explicit_session_dir)
        session_dir.mkdir(parents=True, exist_ok=True)
        session_file = session_dir / self._cfg.session.session_filename
        state_file = session_dir / self._cfg.session.state_filename

        existing_session = read_json_file(session_file)
        existing_state = read_json_file(state_file)
        if goal:
            existing_state["goal"] = goal
        elif "goal" not in existing_state:
            existing_state["goal"] = "herdr-hud"

        snapshot = self._herdr.snapshot()
        prev_hud_pane = str(existing_session.get("hud_pane_id", ""))
        reused = bool(prev_hud_pane and _pane_is_live(snapshot, prev_hud_pane))
        if not reused:
            existing_state.pop("ended_at", None)
            if str(existing_state.get("status", "")).strip().lower() in ("completed", "done"):
                existing_state.pop("status", None)

        rect = self._herdr.pane_rect(caller.pane_id)
        effective_ratio = ratio if ratio is not None else self._cfg.hud.split_ratio
        effective_min_rows = min_rows if min_rows is not None else self._cfg.hud.min_split_rows

        mode = "sidebar-only"
        hud_pane_id = ""
        canvas_rows = 0

        if reused:
            mode, hud_pane_id = "top-hud", prev_hud_pane
            canvas_rows = max(0, self._herdr.pane_rect(hud_pane_id).height - 1)
        elif not sidebar_only and rect.height >= effective_min_rows:
            mode = "top-hud"
            hud_pane_id = self._spawn_top_hud_pane(caller=caller, ratio=effective_ratio)
            canvas_rows = max(0, self._herdr.pane_rect(hud_pane_id).height - 1)

        effective_sdd = bool(sdd or (reused and existing_session.get("sdd_enabled", False)))
        effective_plan = (
            plan_path.strip()
            if plan_path is not None
            else (str(existing_session.get("plan_path", "")) if reused else "")
        )
        effective_otlp = False if no_otlp else (bool(existing_session.get("otlp_enabled", True)) if reused else True)

        session_payload = {
            "workspace_id": caller.workspace_id, "tab_id": caller.tab_id,
            "lead_pane_id": caller.pane_id, "hud_pane_id": hud_pane_id,
            "project_dir": str(existing_session.get("project_dir") or caller.cwd),
            "mode": mode, "sdd_enabled": effective_sdd, "plan_path": effective_plan,
            "otlp_enabled": effective_otlp,
            "started_at": float(existing_session.get("started_at", self._clock())),
            "worker_tabs": list(existing_session.get("worker_tabs", [])),
        }
        write_json_atomic(session_file, session_payload)
        write_json_atomic(state_file, existing_state)

        if mode == "top-hud" and not reused and hud_pane_id:
            self._launch_runner(hud_pane_id=hud_pane_id, session_dir=session_dir, enable_otlp=effective_otlp)

        otlp_endpoint = read_otlp_endpoint(session_dir, session_payload)
        warnings = sync_sidebar_metadata(self._herdr, self._cfg, workspace_id=caller.workspace_id, state=existing_state)
        return {
            "ok": True, "mode": mode, "reused": reused, "sdd_enabled": effective_sdd,
            "plan_path": effective_plan, "otlp_enabled": effective_otlp,
            "otlp_endpoint": otlp_endpoint or None, "session_dir": str(session_dir),
            "workspace_id": caller.workspace_id, "tab_id": caller.tab_id,
            "lead_pane_id": caller.pane_id, "hud_pane_id": hud_pane_id or None,
            "caller_rect": {"width": rect.width, "height": rect.height},
            "canvas_rows": canvas_rows, "renderer_path": str(session_dir / "render.py"),
            "warnings": warnings,
        }

    def _spawn_top_hud_pane(self, *, caller: CallerContext, ratio: float) -> str:
        """Split down with ratio and swap so HUD is on top & caller stays focused below."""
        hud_pane_id = self._herdr.split_pane(caller.pane_id, direction="down", ratio=ratio, cwd=caller.cwd)
        self._herdr.swap_panes(caller.pane_id, hud_pane_id)
        self._herdr.rename_pane(hud_pane_id, self._cfg.hud.pane_label)
        return hud_pane_id

    def _wait_for_shell_ready(self, pane_id: str) -> None:
        """Wait for two consecutive idle-shell readings so zsh/p10k init finishes cleanly."""
        deadline = self._clock() + self._cfg.hud.shell_ready_timeout_sec
        steady_hits = 0
        while self._clock() < deadline:
            try:
                info = self._herdr.pane_process_info(pane_id)
            except HerdrCommandError:
                info = {}
            is_shell_fg = bool(info.get("shell_pid")) and info.get("foreground_process_group_id") == info.get("shell_pid")
            has_output = bool(self._herdr.pane_read_visible(pane_id).strip())
            steady_hits = (steady_hits + 1) if (is_shell_fg and has_output) else 0
            if steady_hits >= 2:
                return
            self._sleep(0.15)

    def _launch_runner(self, *, hud_pane_id: str, session_dir: Path, enable_otlp: bool = True) -> None:
        """Wait for shell prompt, run hud-runner, and retry once if shell init ate the first line."""
        snapshot_file = session_dir / self._cfg.session.snapshot_filename
        before_mtime = snapshot_file.stat().st_mtime if snapshot_file.is_file() else 0.0
        otlp_flag = "" if enable_otlp else " --no-otlp"
        run_cmd = f"exec {shlex.quote(str(self._executable))} run --session-dir {shlex.quote(str(session_dir))}{otlp_flag}"

        self._wait_for_shell_ready(hud_pane_id)
        self._herdr.run_in_pane(hud_pane_id, run_cmd)

        deadline = self._clock() + self._cfg.hud.runner_start_timeout_sec
        while self._clock() < deadline:
            if snapshot_file.is_file() and snapshot_file.stat().st_mtime > before_mtime:
                return
            self._sleep(0.15)

        # Retry once in case a slow shell plugin flushed early input right after prompt appeared.
        self._herdr.run_in_pane(hud_pane_id, run_cmd)

    def update(
        self,
        *,
        caller: CallerContext,
        goal: str | None = None,
        progress: str | None = None,
        phase: str | None = None,
        worker_updates: Sequence[str] = (),
        clear_workers: Sequence[str] = (),
        track_tabs: Sequence[str] = (),
        state_patch: Mapping[str, Any] | None = None,
        explicit_session_dir: str | None = None,
    ) -> dict[str, Any]:
        """Update semantic state.json and immediately sync Variant B sidebar tokens."""
        session_dir = self._session_dir(caller, explicit_session_dir)
        session_file = session_dir / self._cfg.session.session_filename
        state_file = session_dir / self._cfg.session.state_filename

        state = read_json_file(state_file)
        if state_patch:
            state.update(state_patch)
            patch_status = str(state_patch.get("status", "")).strip().lower()
            if patch_status in ("completed", "done") and "ended_at" not in state:
                state["ended_at"] = self._clock()
            elif patch_status in ("running", "active") and "ended_at" not in state_patch:
                state.pop("ended_at", None)
        if goal is not None:
            state["goal"] = goal
        if progress is not None:
            state["progress"] = progress
        if phase is not None:
            state["phase"] = phase

        existing_workers = state.get("workers") if isinstance(state.get("workers"), Mapping) else {}
        if worker_updates or clear_workers:
            state["workers"] = _merge_worker_updates(existing_workers, worker_updates, clear_workers)

        write_json_atomic(state_file, state)

        if track_tabs:
            session = read_json_file(session_file)
            tracked = list(dict.fromkeys([*session.get("worker_tabs", []), *track_tabs]))
            session["worker_tabs"] = tracked
            write_json_atomic(session_file, session)

        warnings = sync_sidebar_metadata(
            self._herdr,
            self._cfg,
            workspace_id=caller.workspace_id,
            state=state,
        )
        for cleared_pane in clear_workers:
            try:
                self._herdr.report_pane_metadata(
                    cleared_pane.strip(),
                    clear_tokens=[self._cfg.sidebar.agent_task_token],
                    clear_state_labels=True,
                )
            except HerdrCommandError as exc:
                warnings.append(f"clear pane {cleared_pane}: {exc}")

        return {
            "ok": True,
            "session_dir": str(session_dir),
            "state": state,
            "warnings": warnings,
        }

    def status(
        self,
        *,
        caller: CallerContext,
        explicit_session_dir: str | None = None,
    ) -> dict[str, Any]:
        """Return current HUD session metadata, state, and live workspace agents."""
        session_dir = self._session_dir(caller, explicit_session_dir)
        session = read_json_file(session_dir / self._cfg.session.session_filename)
        state = read_json_file(session_dir / self._cfg.session.state_filename)
        snapshot = self._herdr.snapshot()
        hud_pane_id = str(session.get("hud_pane_id", ""))
        ws_ids = related_workspace_ids(snapshot, caller.workspace_id)
        tracked = frozenset(state.get("workers", {}).keys()) if isinstance(state.get("workers"), Mapping) else frozenset()
        agents = [
            a for a in snapshot.get("agents", [])
            if isinstance(a, Mapping) and (a.get("workspace_id") in ws_ids or str(a.get("pane_id", "")) in tracked)
        ]
        return {
            "ok": True,
            "session_dir": str(session_dir),
            "active": bool(session),
            "hud_pane_live": bool(hud_pane_id and _pane_is_live(snapshot, hud_pane_id)),
            "otlp_endpoint": read_otlp_endpoint(session_dir, session) or None,
            "session": session,
            "state": state,
            "workspace_agents": agents,
        }

    def stop(
        self,
        *,
        caller: CallerContext,
        close_workers: bool = False,
        explicit_session_dir: str | None = None,
    ) -> dict[str, Any]:
        """Close the HUD pane we created, clear sidebar metadata, and clean session file."""
        session_dir = self._session_dir(caller, explicit_session_dir)
        session_file = session_dir / self._cfg.session.session_filename
        state_file = session_dir / self._cfg.session.state_filename
        session = read_json_file(session_file)
        state = read_json_file(state_file)
        warnings: list[str] = []

        hud_pane_id = str(session.get("hud_pane_id", ""))
        closed_hud = False
        if hud_pane_id:
            try:
                self._herdr.close_pane(hud_pane_id)
                closed_hud = True
            except HerdrCommandError as exc:
                warnings.append(f"close hud pane {hud_pane_id}: {exc}")

        closed_tabs: list[str] = []
        if close_workers:
            for tab_id in session.get("worker_tabs", []):
                if tab_id and tab_id != caller.tab_id:
                    try:
                        self._herdr.close_tab(str(tab_id))
                        closed_tabs.append(str(tab_id))
                    except HerdrCommandError as exc:
                        warnings.append(f"close worker tab {tab_id}: {exc}")

        worker_panes = list(state.get("workers", {}).keys()) if isinstance(state.get("workers"), Mapping) else []
        warnings.extend(
            clear_sidebar_metadata(
                self._herdr,
                self._cfg,
                workspace_id=caller.workspace_id,
                worker_panes=worker_panes,
            )
        )
        session_file.unlink(missing_ok=True)
        (session_dir / self._cfg.session.snapshot_filename).unlink(missing_ok=True)
        return {
            "ok": True,
            "session_dir": str(session_dir),
            "closed_hud_pane": hud_pane_id if closed_hud else None,
            "closed_worker_tabs": closed_tabs,
            "warnings": warnings,
        }
