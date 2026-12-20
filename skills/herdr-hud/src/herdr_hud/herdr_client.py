"""DI-friendly adapter for the Herdr CLI and Socket API responses."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from .config import HerdrClientConfig


class HerdrCommandError(RuntimeError):
    """Raised when a herdr CLI invocation fails."""

    def __init__(self, args: Sequence[str], code: int, stderr: str) -> None:
        super().__init__(f"herdr {' '.join(args)} failed (exit {code}): {stderr.strip()}")
        self.args_list = list(args)
        self.exit_code = code
        self.stderr = stderr


class HudEnvironmentError(RuntimeError):
    """Raised when herdr-hud is invoked outside a Herdr-managed pane."""


@dataclass(frozen=True)
class CallerContext:
    workspace_id: str
    tab_id: str
    pane_id: str
    cwd: str


def read_caller_context(env: Mapping[str, str] | None = None, cwd: str | None = None) -> CallerContext:
    """Validate HERDR_ENV=1 and extract caller workspace/tab/pane identifiers."""
    import os

    environ = os.environ if env is None else env
    if environ.get("HERDR_ENV") != "1":
        raise HudEnvironmentError("Not running inside Herdr (HERDR_ENV != 1).")
    workspace_id = environ.get("HERDR_WORKSPACE_ID", "").strip()
    tab_id = environ.get("HERDR_TAB_ID", "").strip()
    pane_id = environ.get("HERDR_PANE_ID", "").strip()
    if not workspace_id or not pane_id:
        raise HudEnvironmentError("Missing HERDR_WORKSPACE_ID or HERDR_PANE_ID in environment.")
    return CallerContext(
        workspace_id=workspace_id,
        tab_id=tab_id,
        pane_id=pane_id,
        cwd=cwd or os.getcwd(),
    )


@dataclass(frozen=True)
class PaneRect:
    width: int
    height: int
    x: int = 0
    y: int = 0


class HerdrPort(Protocol):
    """Abstract port for Herdr operations, enabling pure unit testing."""

    def snapshot(self) -> Mapping[str, Any]: ...
    def pane_rect(self, pane_id: str) -> PaneRect: ...
    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]: ...
    def pane_read_visible(self, pane_id: str) -> str: ...
    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str: ...
    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str: ...
    def agent_prompt(self, target: str, message: str) -> None: ...
    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str: ...
    def swap_panes(self, source_pane: str, target_pane: str) -> None: ...
    def rename_pane(self, pane_id: str, label: str) -> None: ...
    def run_in_pane(self, pane_id: str, command: str) -> None: ...
    def close_pane(self, pane_id: str) -> None: ...
    def close_tab(self, tab_id: str) -> None: ...
    def report_workspace_metadata(
        self,
        workspace_id: str,
        *,
        tokens: Mapping[str, str] | None = None,
        clear_tokens: Sequence[str] = (),
    ) -> None: ...
    def report_pane_metadata(
        self,
        pane_id: str,
        *,
        tokens: Mapping[str, str] | None = None,
        clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None,
        clear_state_labels: bool = False,
    ) -> None: ...


class SubprocessHerdrClient:
    """Executes `herdr` CLI subcommands and parses structured JSON responses."""

    def __init__(self, config: HerdrClientConfig) -> None:
        self._cfg = config

    def _run_json(self, args: Sequence[str]) -> Mapping[str, Any]:
        cmd = [self._cfg.command, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self._cfg.command_timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise HerdrCommandError(args, 124, f"timed out after {self._cfg.command_timeout_sec}s") from exc
        except OSError as exc:
            raise HerdrCommandError(args, 127, str(exc)) from exc

        if proc.returncode != 0:
            raise HerdrCommandError(args, proc.returncode, proc.stderr or proc.stdout)
        stdout = proc.stdout.strip()
        if not stdout:
            return {}
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise HerdrCommandError(args, proc.returncode, f"Invalid JSON output: {exc}") from exc
        return data if isinstance(data, Mapping) else {}

    def snapshot(self) -> Mapping[str, Any]:
        payload = self._run_json(["api", "snapshot"])
        snap = payload.get("result", {}).get("snapshot", {})
        return snap if isinstance(snap, Mapping) else {}

    def pane_rect(self, pane_id: str) -> PaneRect:
        payload = self._run_json(["pane", "layout", "--pane", pane_id])
        layout = payload.get("result", {}).get("layout", {})
        panes = layout.get("panes", [])
        match = next((p for p in panes if p.get("pane_id") == pane_id), None)
        rect = (match or {}).get("rect") or layout.get("area") or {}
        return PaneRect(
            width=int(rect.get("width", 0)),
            height=int(rect.get("height", 0)),
            x=int(rect.get("x", 0)),
            y=int(rect.get("y", 0)),
        )

    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]:
        payload = self._run_json(["pane", "process-info", "--pane", pane_id])
        info = payload.get("result", {}).get("process_info", {})
        return info if isinstance(info, Mapping) else {}

    def _pane_read(self, pane_id: str, *, source: str, lines: int | None = None) -> str:
        cmd = [self._cfg.command, "pane", "read", pane_id, "--source", source]
        if lines is not None:
            cmd.extend(["--lines", str(max(1, lines))])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=self._cfg.command_timeout_sec, check=False)
        except (subprocess.TimeoutExpired, OSError):
            return ""
        return proc.stdout if proc.returncode == 0 else ""

    def pane_read_visible(self, pane_id: str) -> str:
        return self._pane_read(pane_id, source="visible")

    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str:
        return self._pane_read(pane_id, source="recent-unwrapped", lines=lines)

    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str:
        return self._pane_read(pane_id, source="detection", lines=lines)

    def agent_prompt(self, target: str, message: str) -> None:
        self._run_json(["agent", "prompt", target, message])

    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str:
        payload = self._run_json([
            "pane", "split", pane_id,
            "--direction", direction,
            "--ratio", f"{ratio:.2f}",
            "--cwd", cwd,
            "--no-focus",
        ])
        new_id = payload.get("result", {}).get("pane", {}).get("pane_id")
        if not isinstance(new_id, str) or not new_id:
            raise HerdrCommandError(["pane", "split"], 1, "Missing pane_id in split response")
        return new_id

    def swap_panes(self, source_pane: str, target_pane: str) -> None:
        self._run_json(["pane", "swap", "--source-pane", source_pane, "--target-pane", target_pane])

    def rename_pane(self, pane_id: str, label: str) -> None:
        self._run_json(["pane", "rename", pane_id, label])

    def run_in_pane(self, pane_id: str, command: str) -> None:
        self._run_json(["pane", "run", pane_id, command])

    def close_pane(self, pane_id: str) -> None:
        self._run_json(["pane", "close", pane_id])

    def close_tab(self, tab_id: str) -> None:
        self._run_json(["tab", "close", tab_id])

    def report_workspace_metadata(
        self,
        workspace_id: str,
        *,
        tokens: Mapping[str, str] | None = None,
        clear_tokens: Sequence[str] = (),
    ) -> None:
        args = [
            "workspace", "report-metadata", workspace_id,
            "--source", self._cfg.metadata_source,
            "--ttl-ms", str(self._cfg.metadata_ttl_ms),
        ]
        for key, value in (tokens or {}).items():
            args.extend(["--token", f"{key}={value}"])
        for key in clear_tokens:
            args.extend(["--clear-token", key])
        self._run_json(args)

    def report_pane_metadata(
        self,
        pane_id: str,
        *,
        tokens: Mapping[str, str] | None = None,
        clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None,
        clear_state_labels: bool = False,
    ) -> None:
        args = [
            "pane", "report-metadata", pane_id,
            "--source", self._cfg.metadata_source,
            "--ttl-ms", str(self._cfg.metadata_ttl_ms),
        ]
        for key, value in (tokens or {}).items():
            args.extend(["--token", f"{key}={value}"])
        for key in clear_tokens:
            args.extend(["--clear-token", key])
        for state, label in (state_labels or {}).items():
            args.extend(["--state-label", f"{state}={label}"])
        if clear_state_labels:
            args.append("--clear-state-labels")
        self._run_json(args)
