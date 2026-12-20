"""Hardened 127.0.0.1-only OTLP/HTTP JSON server for local FinOps telemetry."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, NoReturn, final

from .config import FinOpsConfig, load_config
from .finops_view import parse_pos_float
from .otlp_accumulator import FinOpsAccumulator
from .state import read_json_file
from .telemetry import clear_otlp_metadata, read_otlp_endpoint, write_otlp_metadata

__all__ = ["FinOpsAccumulator", "OtlpCollectorServer", "start_embedded_otlp"]

_MAX_CONCURRENT_REQUESTS = 16
_HANDLER_TIMEOUT_SEC = 5.0
_VALID_PATHS = frozenset({"/v1/metrics", "/v1/traces"})

_HOST_RE = re.compile(r"^(?:127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?\Z", re.ASCII)
_ORIGIN_RE = re.compile(r"^http://(?:127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?\Z", re.ASCII)
_CONTENT_LENGTH_RE = re.compile(r"^[0-9]+\Z", re.ASCII)


def _reject_json_constant(token: str) -> NoReturn:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _valid_port_match(match: re.Match[str] | None) -> bool:
    return match is not None and (match.group(1) is None or (1 <= int(match.group(1)) <= 65535))


class _OtlpThreadingHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = _MAX_CONCURRENT_REQUESTS
    allow_reuse_address = True

    def __init__(
        self,
        addr: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        accumulator: FinOpsAccumulator,
        max_payload_bytes: int,
    ) -> None:
        self.accumulator = accumulator
        self.max_payload_bytes = max_payload_bytes
        self.concurrency_sem = threading.Semaphore(_MAX_CONCURRENT_REQUESTS)
        super().__init__(addr, handler_cls)


class _OtlpRequestHandler(BaseHTTPRequestHandler):
    timeout = _HANDLER_TIMEOUT_SEC
    server: _OtlpThreadingHttpServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, body: Mapping[str, Any]) -> None:
        encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(encoded)
        self.close_connection = True

    def _reject_method(self) -> None:
        self._send_json(405, {"error": "Method not allowed; use POST"})

    def __getattr__(self, name: str) -> Any:
        if name.startswith("do_"):
            return self._reject_method
        raise AttributeError(name)

    def _validate_headers(self) -> bool:
        hosts = self.headers.get_all("Host")
        if not hosts or len(hosts) != 1 or not _valid_port_match(_HOST_RE.fullmatch(hosts[0])):
            return False
        origins = self.headers.get_all("Origin")
        return origins is None or (len(origins) == 1 and _valid_port_match(_ORIGIN_RE.fullmatch(origins[0])))

    def _parse_request_json(self) -> tuple[int, dict[str, Any] | None]:
        if not self._validate_headers():
            return 403, None
        if self.path not in _VALID_PATHS:
            return 404, None
        if self.headers.get_all("Transfer-Encoding"):
            return 400, None
        lengths = self.headers.get_all("Content-Length")
        if not lengths or len(lengths) != 1 or not _CONTENT_LENGTH_RE.fullmatch(lengths[0]):
            return 411, None
        length = int(lengths[0])
        if length > self.server.max_payload_bytes:
            return 413, None
        raw_body = self.rfile.read(length) if length > 0 else b""
        if len(raw_body) != length:
            return 400, None
        try:
            payload = json.loads(raw_body.decode("utf-8"), parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError, ValueError):
            return 400, None
        if not isinstance(payload, dict):
            return 400, None
        return 200, payload

    def do_POST(self) -> None:
        if not self.server.concurrency_sem.acquire(blocking=False):
            self._send_json(503, {"error": "Collector concurrency limit exceeded"})
            return
        try:
            status, payload = self._parse_request_json()
            if status != 200 or payload is None:
                self._send_json(status, {"error": f"Request rejected ({status})"})
                return
            if self.path == "/v1/metrics":
                self.server.accumulator.ingest_metrics(payload)
            else:
                self.server.accumulator.ingest_traces(payload)
            self._send_json(200, {"partialSuccess": {}})
        except OSError:
            self.close_connection = True
        finally:
            self.server.concurrency_sem.release()


@final
class OtlpCollectorServer:
    """Loopback-only OTLP/HTTP JSON server lifecycle wrapper."""

    def __init__(
        self,
        *,
        session_dir: Path,
        cfg: FinOpsConfig | None = None,
        host: str | None = None,
        port: int = 0,
        trace_file: Path | None = None,
        enable_traces: bool = True,
        budget_usd: float | None = None,
        plan_path: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        finops_cfg = cfg if cfg is not None else load_config().finops
        bind_host = finops_cfg.bind_host if host is None else host
        if bind_host != "127.0.0.1":
            raise ValueError(f"OTLP collector must bind strictly to 127.0.0.1, got {bind_host!r}")
        if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
            raise ValueError(f"Invalid OTLP bind port: {port!r}")
        if budget_usd is not None and parse_pos_float(budget_usd) is None:
            raise ValueError(f"budget_usd must be a positive finite number, got {budget_usd!r}")
        resolved_budget = (
            budget_usd
            if budget_usd is not None
            else (parse_pos_float(read_json_file(plan_path).get("budgetUsd")) if plan_path else None)
        )
        self._session_dir = session_dir
        self._clock = clock
        self._accumulator = FinOpsAccumulator(
            session_dir=session_dir,
            cfg=finops_cfg,
            trace_file=trace_file,
            enable_traces=enable_traces,
            budget_usd=resolved_budget,
            clock=clock,
        )
        self._httpd = _OtlpThreadingHttpServer(
            (bind_host, port),
            _OtlpRequestHandler,
            accumulator=self._accumulator,
            max_payload_bytes=finops_cfg.max_payload_bytes,
        )
        self._thread: threading.Thread | None = None
        self._serving = False
        self._closed = False

    @property
    def host(self) -> str:
        return str(self._httpd.server_address[0])

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def endpoint(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def accumulator(self) -> FinOpsAccumulator:
        return self._accumulator

    @property
    def trace_path(self) -> Path | None:
        return self._accumulator.trace_path

    def start(self) -> None:
        write_otlp_metadata(self._session_dir, self.endpoint, pid=os.getpid(), started_at=self._clock())
        if self._thread is None:
            self._thread = threading.Thread(
                target=self.serve_forever,
                daemon=True,
            )
            self._thread.start()

    def serve_forever(self) -> None:
        self._serving = True
        try:
            self._httpd.serve_forever(poll_interval=0.1)
        finally:
            self._serving = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        clear_otlp_metadata(self._session_dir, endpoint=self.endpoint, pid=os.getpid())
        if self._thread is not None or self._serving:
            self._httpd.shutdown()
            if self._thread is not None:
                self._thread.join(timeout=2.0)
        self._httpd.server_close()

    def __enter__(self) -> OtlpCollectorServer:
        self.start()
        return self

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.close()


def start_embedded_otlp(
    session_dir: Path,
    cfg: FinOpsConfig,
    session: Mapping[str, Any],
    *,
    enable_otlp: bool | None = None,
    clock: Callable[[], float] = time.time,
) -> OtlpCollectorServer | None:
    """Start an embedded loopback OTLP collector for a HUD runner unless disabled or already live."""
    want_otlp = enable_otlp if enable_otlp is not None else bool(session.get("otlp_enabled", True))
    if not want_otlp or read_otlp_endpoint(session_dir):
        return None
    raw_plan = str(session.get("plan_path", "")).strip()
    resolved_plan: Path | None = None
    if raw_plan:
        cand = Path(raw_plan).expanduser()
        resolved_plan = cand if cand.is_absolute() else (Path(str(session.get("project_dir") or os.getcwd())) / cand)
    try:
        srv = OtlpCollectorServer(session_dir=session_dir, cfg=cfg, port=0, plan_path=resolved_plan, clock=clock)
        srv.start()
        return srv
    except OSError:
        return None
