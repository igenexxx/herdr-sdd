"""Persistent AF_UNIX Protocol 22 event stream reader for Herdr."""

from __future__ import annotations

import itertools
import json
import socket
import threading
import time
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .socket_client import (
    BACKOFF_SCHEDULE_SEC,
    MAX_FRAME_BYTES,
    HerdrTransportError,
    resolve_socket_path,
    verify_socket_owner,
)

DEFAULT_SUBSCRIPTIONS: tuple[dict[str, Any], ...] = (
    {"type": "pane.updated"},
    {"type": "pane.agent_detected"},
    {"type": "pane.exited"},
    {"type": "tab.created"},
    {"type": "tab.closed"},
    {"type": "workspace.updated"},
)


def extract_event_pane_id(event: Mapping[str, Any]) -> str:
    """Extract target pane_id from global EventEnvelope or per-pane SubscriptionEventEnvelope."""
    data = event.get("data")
    if isinstance(data, Mapping):
        if isinstance(data.get("pane_id"), str) and data["pane_id"].strip():
            return data["pane_id"].strip()
        pane = data.get("pane")
        if isinstance(pane, Mapping) and isinstance(pane.get("pane_id"), str) and pane["pane_id"].strip():
            return pane["pane_id"].strip()
        read_obj = data.get("read")
        if isinstance(read_obj, Mapping) and isinstance(read_obj.get("pane_id"), str) and read_obj["pane_id"].strip():
            return read_obj["pane_id"].strip()
    top = event.get("pane_id")
    return top.strip() if isinstance(top, str) and top.strip() else ""


class HerdrEventStream:
    """Background AF_UNIX subscriber buffering Herdr Protocol 22 NDJSON events."""

    def __init__(
        self,
        *,
        socket_path: str | Path | None = None,
        subscriptions: Sequence[Mapping[str, Any]] | None = None,
        env: Mapping[str, str] | None = None,
        connect_timeout_sec: float = 2.0,
        max_queue_size: int = 256,
        max_frame_bytes: int = MAX_FRAME_BYTES,
        backoff_schedule: Sequence[float] = BACKOFF_SCHEDULE_SEC,
        auto_start: bool = True,
    ) -> None:
        if max_queue_size < 1:
            raise ValueError("max_queue_size must be >= 1")
        if not backoff_schedule:
            raise ValueError("backoff_schedule must be non-empty")
        self._socket_path = resolve_socket_path(socket_path, env=env)
        src_subs = DEFAULT_SUBSCRIPTIONS if subscriptions is None else subscriptions
        self._subscriptions: list[dict[str, Any]] = [dict(s) for s in src_subs]
        self._connect_timeout_sec = float(connect_timeout_sec)
        self._max_frame_bytes = max_frame_bytes
        self._backoff_schedule = tuple(float(s) for s in backoff_schedule)
        self._queue: deque[dict[str, Any]] = deque(maxlen=max_queue_size)
        self._queue_lock = threading.Lock()
        self._sock_lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self._started_event = threading.Event()
        self._req_ids = itertools.count(1)
        self._thread: threading.Thread | None = None
        self.reconnect_count = 0
        if auto_start:
            self.start()

    @property
    def subscribed(self) -> bool:
        return self._started_event.is_set()

    @property
    def closed(self) -> bool:
        return self._stop_event.is_set()

    def start(self) -> None:
        """Start background event reader thread (idempotent)."""
        if self._stop_event.is_set() or (self._thread is not None and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run_loop, name="herdr-event-stream", daemon=True)
        self._thread.start()

    def wait_started(self, timeout: float = 2.0) -> bool:
        """Wait until initial subscription_started ack is received."""
        return self._started_event.wait(timeout)

    def poll_events(self) -> list[dict[str, Any]]:
        """Non-blocking FIFO drain of buffered Herdr event envelopes."""
        with self._queue_lock:
            if not self._queue:
                return []
            items = list(self._queue)
            self._queue.clear()
            return items

    def drain_wakeup(self, *, ignore_pane_id: str = "") -> bool:
        """Drain buffered events and return True if any event targets a pane other than ignore_pane_id."""
        events = self.poll_events()
        if not events:
            return False
        if not ignore_pane_id:
            return True
        return any(extract_event_pane_id(ev) != ignore_pane_id for ev in events)

    def _close_active_socket(self) -> None:
        with self._sock_lock:
            sock, self._sock = self._sock, None
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def close(self) -> None:
        """Stop reader thread cleanly via SHUT_RDWR + close()."""
        self._stop_event.set()
        self._close_active_socket()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _enqueue_line(self, raw: bytes) -> None:
        if not raw.strip():
            return
        try:
            frame = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if isinstance(frame, Mapping) and isinstance(frame.get("event"), str) and frame["event"]:
            with self._queue_lock:
                self._queue.append(dict(frame))

    def _handshake(self, sock: socket.socket, buf: bytearray) -> bool:
        req_id = f"sub-{next(self._req_ids)}"
        wire = json.dumps(
            {"id": req_id, "method": "events.subscribe", "params": {"subscriptions": self._subscriptions}},
            separators=(",", ":"),
        ).encode("utf-8") + b"\n"
        deadline = time.monotonic() + self._connect_timeout_sec
        sock.settimeout(self._connect_timeout_sec)
        sock.sendall(wire)
        while True:
            nl_idx = buf.find(b"\n")
            if nl_idx != -1:
                ack_raw = bytes(buf[:nl_idx])
                del buf[: nl_idx + 1]
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._stop_event.is_set():
                return False
            sock.settimeout(remaining)
            chunk = sock.recv(65536)
            if not chunk:
                return False
            buf.extend(chunk)
            if len(buf) > self._max_frame_bytes:
                return False
        if len(ack_raw) > self._max_frame_bytes:
            return False
        try:
            ack = json.loads(ack_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return False
        if not isinstance(ack, Mapping):
            return False
        if "id" in ack and str(ack["id"]) != req_id:
            return False
        result = ack.get("result")
        return isinstance(result, Mapping) and result.get("type") == "subscription_started"

    def _drain_buffer_lines(self, buf: bytearray) -> bool:
        while (nl_idx := buf.find(b"\n")) != -1:
            line = bytes(buf[:nl_idx])
            del buf[: nl_idx + 1]
            if len(line) > self._max_frame_bytes:
                return False
            self._enqueue_line(line)
        return len(buf) <= self._max_frame_bytes

    def _stream_once(self) -> bool:
        verify_socket_owner(self._socket_path, "events.subscribe")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._connect_timeout_sec)
        registered = False
        healthy = False
        try:
            sock.connect(str(self._socket_path))
            with self._sock_lock:
                if self._stop_event.is_set():
                    return False
                self._sock = sock
                registered = True
            buf = bytearray()
            if not self._handshake(sock, buf):
                return False
            self._started_event.set()
            connected_at = time.monotonic()
            if not self._drain_buffer_lines(buf):
                return False
            sock.settimeout(0.5)
            while not self._stop_event.is_set():
                try:
                    chunk = sock.recv(65536)
                except TimeoutError:
                    continue
                if not chunk:
                    break
                buf.extend(chunk)
                if not self._drain_buffer_lines(buf):
                    break
            healthy = (time.monotonic() - connected_at) >= 1.0 or bool(self._queue)
            return healthy
        finally:
            if registered:
                self._close_active_socket()
            else:
                try:
                    sock.close()
                except OSError:
                    pass

    def _run_loop(self) -> None:
        failures = 0
        while not self._stop_event.is_set():
            healthy = False
            try:
                healthy = self._stream_once()
            except (HerdrTransportError, OSError):
                healthy = False
            if self._stop_event.is_set():
                break
            if healthy:
                failures = 0
            if self._started_event.is_set():
                self.reconnect_count += 1
            delay = self._backoff_schedule[min(failures, len(self._backoff_schedule) - 1)]
            failures += 1
            self._stop_event.wait(delay)
