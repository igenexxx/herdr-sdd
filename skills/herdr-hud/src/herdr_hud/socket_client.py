"""Protocol 22 Unix socket client and adaptive fallback adapter for Herdr."""

from __future__ import annotations

import itertools
import json
import os
import socket
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .config import HerdrClientConfig
from .herdr_client import HerdrCommandError, HerdrPort, PaneRect, SubprocessHerdrClient

MAX_FRAME_BYTES = 8 * 1024 * 1024
MIN_PROTOCOL_VERSION = 22
BACKOFF_SCHEDULE_SEC: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0, 16.0, 30.0)
VALID_TRANSPORTS: frozenset[str] = frozenset({"auto", "socket", "subprocess"})
_PROTOCOL_ERROR_CODES: frozenset[str] = frozenset({"protocol_mismatch", "unsupported_protocol"})


class HerdrTransportError(HerdrCommandError):
    """Raised when the Herdr Unix socket transport fails or returns invalid framing."""


def resolve_socket_path(socket_path: str | Path | None = None, env: Mapping[str, str] | None = None) -> Path:
    """Resolve Herdr Unix socket path from explicit arg, $HERDR_SOCKET_PATH, or XDG default."""
    if socket_path is not None and str(socket_path).strip():
        return Path(str(socket_path).strip()).expanduser()
    environ = os.environ if env is None else env
    if from_env := environ.get("HERDR_SOCKET_PATH", "").strip():
        return Path(from_env).expanduser()
    xdg = environ.get("XDG_CONFIG_HOME", "").strip()
    return (Path(xdg).expanduser() if xdg else Path.home() / ".config") / "herdr" / "herdr.sock"


def verify_socket_owner(socket_path: Path, method: str) -> None:
    """Verify socket_path exists, is a Unix socket, and is owned by the current UID."""
    try:
        st = os.stat(socket_path)
    except OSError as exc:
        raise HerdrTransportError([method], 1, f"Socket unavailable at {socket_path}: {exc}") from exc
    if not stat.S_ISSOCK(st.st_mode):
        raise HerdrTransportError([method], 1, f"Path is not a Unix socket: {socket_path}")
    uid = os.getuid()
    if st.st_uid != uid:
        raise HerdrTransportError([method], 1, f"Refusing socket owned by uid {st.st_uid} (expected {uid})")


def _merge_tokens(tokens: Mapping[str, str] | None, clear_tokens: Sequence[str]) -> dict[str, str | None]:
    return {**{str(k): str(v) for k, v in (tokens or {}).items()}, **{str(k): None for k in clear_tokens}}


def _apply_deadline(
    sock: socket.socket, method: str, deadline: float, timeout_sec: float, monotonic: Callable[[], float]
) -> None:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise HerdrTransportError([method], 124, f"Socket RPC timed out after {timeout_sec}s")
    sock.settimeout(remaining)


def _read_framed_line(
    sock: socket.socket, *, method: str, deadline: float, timeout_sec: float,
    max_frame_bytes: int, monotonic: Callable[[], float],
) -> bytes:
    """Read one NDJSON line enforcing monotonic deadline and max_frame_bytes cap."""
    buf = bytearray()
    while True:
        _apply_deadline(sock, method, deadline, timeout_sec, monotonic)
        chunk = sock.recv(65536)
        if not chunk:
            break
        nl_idx = chunk.find(b"\n")
        buf.extend(chunk[:nl_idx] if nl_idx != -1 else chunk)
        if len(buf) > max_frame_bytes:
            raise HerdrTransportError([method], 1, f"Response frame exceeds {max_frame_bytes} bytes")
        if nl_idx != -1:
            break
    if not buf:
        raise HerdrTransportError([method], 1, "Empty response from Herdr socket")
    return bytes(buf)


def _decode_rpc_response(raw: bytes, *, method: str, expected_id: str) -> Mapping[str, Any]:
    """Decode NDJSON RPC response, separating transport/protocol errors from domain RPC errors."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HerdrTransportError([method], 1, f"Invalid JSON response from socket: {exc}") from exc
    if not isinstance(data, Mapping):
        raise HerdrTransportError([method], 1, "Socket response must be a JSON object")
    if "id" in data and str(data["id"]) != expected_id:
        raise HerdrTransportError([method], 1, f"Mismatched response id: {data['id']!r}")
    if (err := data.get("error")) is not None:
        code = str(err.get("code", "rpc_error")) if isinstance(err, Mapping) else "rpc_error"
        msg = str(err.get("message", err)) if isinstance(err, Mapping) else str(err)
        err_cls = HerdrTransportError if code in _PROTOCOL_ERROR_CODES else HerdrCommandError
        raise err_cls([method], 1, f"{code}: {msg}")
    result = data.get("result")
    if not isinstance(result, Mapping):
        raise HerdrTransportError([method], 1, "Missing result object in socket response")
    return result


class SocketHerdrClient:
    """Zero-fork Protocol 22 Herdr client using short-lived per-RPC AF_UNIX connections."""

    def __init__(
        self, config: HerdrClientConfig, *, socket_path: str | Path | None = None,
        env: Mapping[str, str] | None = None, monotonic: Callable[[], float] = time.monotonic,
        max_frame_bytes: int = MAX_FRAME_BYTES,
    ) -> None:
        self._cfg = config
        self._socket_path = resolve_socket_path(socket_path, env=env)
        self._monotonic = monotonic
        self._max_frame_bytes = max_frame_bytes
        self._req_ids = itertools.count(1)

    @property
    def socket_path(self) -> Path:
        return self._socket_path

    def _rpc(self, method: str, params: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        verify_socket_owner(self._socket_path, method)
        req_id = f"hud-{next(self._req_ids)}"
        wire = json.dumps({"id": req_id, "method": method, "params": dict(params or {})}, separators=(",", ":")).encode("utf-8") + b"\n"
        timeout_sec = self._cfg.command_timeout_sec
        deadline = self._monotonic() + timeout_sec
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                _apply_deadline(sock, method, deadline, timeout_sec, self._monotonic)
                sock.connect(str(self._socket_path))
                _apply_deadline(sock, method, deadline, timeout_sec, self._monotonic)
                sock.sendall(wire)
                raw = _read_framed_line(
                    sock, method=method, deadline=deadline, timeout_sec=timeout_sec,
                    max_frame_bytes=self._max_frame_bytes, monotonic=self._monotonic,
                )
        except HerdrTransportError:
            raise
        except TimeoutError as exc:
            raise HerdrTransportError([method], 124, f"Socket RPC timed out after {timeout_sec}s") from exc
        except OSError as exc:
            raise HerdrTransportError([method], 1, f"Socket RPC failed: {exc}") from exc
        return _decode_rpc_response(raw, method=method, expected_id=req_id)

    def ping(self) -> Mapping[str, Any]:
        """Verify live Herdr socket liveness and Protocol >= 22 compatibility."""
        result = self._rpc("ping", {})
        if result.get("type") != "pong":
            raise HerdrTransportError(["ping"], 1, f"Unexpected ping result type: {result.get('type')!r}")
        raw_proto = result.get("protocol")
        try:
            protocol = -1 if isinstance(raw_proto, bool) or raw_proto is None else int(raw_proto)
        except (TypeError, ValueError) as exc:
            raise HerdrTransportError(["ping"], 1, f"Invalid protocol version: {raw_proto!r}") from exc
        if protocol < MIN_PROTOCOL_VERSION:
            raise HerdrTransportError(["ping"], 1, f"Protocol {raw_proto!r} < minimum required {MIN_PROTOCOL_VERSION}")
        return result

    def snapshot(self) -> Mapping[str, Any]:
        snap = self._rpc("session.snapshot", {}).get("snapshot", {})
        return snap if isinstance(snap, Mapping) else {}

    def pane_rect(self, pane_id: str) -> PaneRect:
        layout = self._rpc("pane.layout", {"pane_id": pane_id}).get("layout", {})
        layout = layout if isinstance(layout, Mapping) else {}
        match = next((p for p in layout.get("panes", []) if isinstance(p, Mapping) and p.get("pane_id") == pane_id), None)
        rect = (match or {}).get("rect") or layout.get("area") or {}
        rect = rect if isinstance(rect, Mapping) else {}
        return PaneRect(width=int(rect.get("width", 0)), height=int(rect.get("height", 0)), x=int(rect.get("x", 0)), y=int(rect.get("y", 0)))

    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]:
        info = self._rpc("pane.process_info", {"pane_id": pane_id}).get("process_info", {})
        return info if isinstance(info, Mapping) else {}

    def _pane_read(self, pane_id: str, *, source: str, lines: int | None = None) -> str:
        params: dict[str, Any] = {"pane_id": pane_id, "source": source, "format": "text", "strip_ansi": True}
        if lines is not None:
            params["lines"] = max(1, lines)
        try:
            read_obj = self._rpc("pane.read", params).get("read", {})
        except HerdrTransportError:
            raise
        except HerdrCommandError:
            return ""
        text = read_obj.get("text", "") if isinstance(read_obj, Mapping) else ""
        return text if isinstance(text, str) else ""

    def pane_read_visible(self, pane_id: str) -> str:
        return self._pane_read(pane_id, source="visible")
    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str:
        return self._pane_read(pane_id, source="recent_unwrapped", lines=lines)
    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str:
        return self._pane_read(pane_id, source="detection", lines=lines)
    def agent_prompt(self, target: str, message: str) -> None:
        self._rpc("agent.prompt", {"target": target, "text": message})

    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str:
        pane = self._rpc("pane.split", {"target_pane_id": pane_id, "direction": direction, "ratio": ratio, "cwd": cwd, "focus": False}).get("pane", {})
        new_id = pane.get("pane_id") if isinstance(pane, Mapping) else None
        if not isinstance(new_id, str) or not new_id:
            raise HerdrCommandError(["pane.split"], 1, "Missing pane_id in split response")
        return new_id

    def swap_panes(self, source_pane: str, target_pane: str) -> None:
        self._rpc("pane.swap", {"source_pane_id": source_pane, "target_pane_id": target_pane})
    def rename_pane(self, pane_id: str, label: str) -> None:
        self._rpc("pane.rename", {"pane_id": pane_id, "label": label})
    def run_in_pane(self, pane_id: str, command: str) -> None:
        self._rpc("pane.send_text", {"pane_id": pane_id, "text": command})
        self._rpc("pane.send_keys", {"pane_id": pane_id, "keys": ["Enter"]})
    def close_pane(self, pane_id: str) -> None:
        self._rpc("pane.close", {"pane_id": pane_id})
    def close_tab(self, tab_id: str) -> None:
        self._rpc("tab.close", {"tab_id": tab_id})

    def report_workspace_metadata(
        self, workspace_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = ()
    ) -> None:
        self._rpc("workspace.report_metadata", {
            "workspace_id": workspace_id, "source": self._cfg.metadata_source,
            "ttl_ms": self._cfg.metadata_ttl_ms, "tokens": _merge_tokens(tokens, clear_tokens),
        })

    def report_pane_metadata(
        self, pane_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None, clear_state_labels: bool = False,
    ) -> None:
        params: dict[str, Any] = {
            "pane_id": pane_id, "source": self._cfg.metadata_source,
            "ttl_ms": self._cfg.metadata_ttl_ms, "tokens": _merge_tokens(tokens, clear_tokens),
        }
        if state_labels:
            params["state_labels"] = {str(k): str(v) for k, v in state_labels.items()}
        if clear_state_labels:
            params["clear_state_labels"] = True
        self._rpc("pane.report_metadata", params)


class AdaptiveHerdrClient:
    """Routes HerdrPort calls via SocketHerdrClient with exponential-backoff CLI fallback."""

    def __init__(
        self, config: HerdrClientConfig, *, socket_client: HerdrPort | None = None,
        subprocess_client: HerdrPort | None = None, socket_path: str | Path | None = None,
        env: Mapping[str, str] | None = None, monotonic: Callable[[], float] = time.monotonic,
        backoff_schedule: Sequence[float] = BACKOFF_SCHEDULE_SEC,
    ) -> None:
        if not backoff_schedule:
            raise ValueError("backoff_schedule must be non-empty")
        self._socket: HerdrPort = socket_client or SocketHerdrClient(config, socket_path=socket_path, env=env, monotonic=monotonic)
        self._subprocess: HerdrPort = subprocess_client or SubprocessHerdrClient(config)
        self._socket_path = getattr(self._socket, "socket_path", resolve_socket_path(socket_path, env=env))
        self._monotonic = monotonic
        self._backoff_schedule = tuple(float(s) for s in backoff_schedule)
        self._consecutive_failures = 0
        self._retry_after = 0.0
        self.socket_calls = 0
        self.subprocess_calls = 0
        self.fallback_count = 0

    @property
    def socket_path(self) -> Path:
        return self._socket_path

    def _call(self, method_name: str, *args: Any, **kwargs: Any) -> Any:
        now = self._monotonic()
        if now >= self._retry_after:
            try:
                res = getattr(self._socket, method_name)(*args, **kwargs)
            except HerdrTransportError:
                idx = min(self._consecutive_failures, len(self._backoff_schedule) - 1)
                self._retry_after = now + self._backoff_schedule[idx]
                self._consecutive_failures += 1
                self.fallback_count += 1
            except HerdrCommandError:
                self.socket_calls += 1
                self._consecutive_failures = 0
                self._retry_after = 0.0
                raise
            else:
                self.socket_calls += 1
                self._consecutive_failures = 0
                self._retry_after = 0.0
                return res
        self.subprocess_calls += 1
        return getattr(self._subprocess, method_name)(*args, **kwargs)

    def snapshot(self) -> Mapping[str, Any]:
        return self._call("snapshot")
    def pane_rect(self, pane_id: str) -> PaneRect:
        return self._call("pane_rect", pane_id)
    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]:
        return self._call("pane_process_info", pane_id)
    def pane_read_visible(self, pane_id: str) -> str:
        return self._call("pane_read_visible", pane_id)
    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str:
        return self._call("pane_read_recent", pane_id, lines=lines)
    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str:
        return self._call("pane_read_detection", pane_id, lines=lines)
    def agent_prompt(self, target: str, message: str) -> None:
        self._call("agent_prompt", target, message)
    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str:
        return self._call("split_pane", pane_id, direction=direction, ratio=ratio, cwd=cwd)
    def swap_panes(self, source_pane: str, target_pane: str) -> None:
        self._call("swap_panes", source_pane, target_pane)
    def rename_pane(self, pane_id: str, label: str) -> None:
        self._call("rename_pane", pane_id, label)
    def run_in_pane(self, pane_id: str, command: str) -> None:
        self._call("run_in_pane", pane_id, command)
    def close_pane(self, pane_id: str) -> None:
        self._call("close_pane", pane_id)
    def close_tab(self, tab_id: str) -> None:
        self._call("close_tab", tab_id)
    def report_workspace_metadata(
        self, workspace_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = ()
    ) -> None:
        self._call("report_workspace_metadata", workspace_id, tokens=tokens, clear_tokens=clear_tokens)
    def report_pane_metadata(
        self, pane_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None, clear_state_labels: bool = False,
    ) -> None:
        self._call("report_pane_metadata", pane_id, tokens=tokens, clear_tokens=clear_tokens, state_labels=state_labels, clear_state_labels=clear_state_labels)


def create_herdr_client(
    cfg: HerdrClientConfig, *, transport: str | None = None,
    env: Mapping[str, str] | None = None, socket_path: str | Path | None = None,
) -> HerdrPort:
    """Create HerdrPort respecting explicit transport > $HERDR_HUD_TRANSPORT > 'auto'."""
    environ = os.environ if env is None else env
    raw = transport if transport is not None else (environ.get("HERDR_HUD_TRANSPORT") or "auto")
    mode = raw.strip().lower()
    if mode not in VALID_TRANSPORTS:
        raise ValueError(f"Invalid Herdr transport {raw!r}; expected one of: auto, socket, subprocess")
    if mode == "subprocess":
        return SubprocessHerdrClient(cfg)
    if mode == "socket":
        return SocketHerdrClient(cfg, socket_path=socket_path, env=environ)
    return AdaptiveHerdrClient(cfg, socket_path=socket_path, env=environ)
