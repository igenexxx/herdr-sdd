"""Hardened 127.0.0.1-only Streamable HTTP transport for herdr-sdd-mcp."""

from __future__ import annotations

import json
import re
import secrets
import threading
from collections import OrderedDict
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, NoReturn, final

from .protocol import McpProtocolEngine, SessionState

__all__ = [
    "MAX_CONCURRENT_REQUESTS",
    "MAX_PAYLOAD_BYTES",
    "MAX_SESSIONS",
    "MCP_PATH",
    "McpHttpServer",
]

MCP_PATH = "/mcp"
MAX_PAYLOAD_BYTES = 2_097_152
MAX_SESSIONS = 64
MAX_CONCURRENT_REQUESTS = 16
HANDLER_TIMEOUT_SEC = 5.0

_HOST_RE = re.compile(r"^(?:127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?\Z", re.ASCII | re.IGNORECASE)
_ORIGIN_RE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?\Z", re.ASCII | re.IGNORECASE)
_CONTENT_LENGTH_RE = re.compile(r"^[0-9]+\Z", re.ASCII)


def _reject_json_constant(token: str) -> NoReturn:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _valid_port_match(match: re.Match[str] | None) -> bool:
    return match is not None and (match.group(1) is None or (1 <= int(match.group(1)) <= 65535))


class _McpThreadingHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = MAX_CONCURRENT_REQUESTS
    allow_reuse_address = True

    def __init__(
        self,
        addr: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        engine: McpProtocolEngine,
        max_payload_bytes: int,
        max_sessions: int,
    ) -> None:
        self.engine = engine
        self.max_payload_bytes = max_payload_bytes
        self.max_sessions = max_sessions
        self.concurrency_sem = threading.Semaphore(MAX_CONCURRENT_REQUESTS)
        self.session_lock = threading.Lock()
        self.sessions: OrderedDict[str, SessionState] = OrderedDict()
        super().__init__(addr, handler_cls)

    def create_session(self, state: SessionState) -> str:
        sid = secrets.token_hex(16)
        with self.session_lock:
            while len(self.sessions) >= self.max_sessions:
                self.sessions.popitem(last=False)
            self.sessions[sid] = state
        return sid

    def get_session(self, sid: str) -> SessionState | None:
        with self.session_lock:
            return self.sessions.get(sid)

    def delete_session(self, sid: str) -> bool:
        with self.session_lock:
            return self.sessions.pop(sid, None) is not None


class _McpRequestHandler(BaseHTTPRequestHandler):
    timeout = HANDLER_TIMEOUT_SEC
    server: _McpThreadingHttpServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(
        self,
        status: int,
        body: Mapping[str, Any],
        extra_headers: Mapping[str, str] | None = None,
    ) -> None:
        encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        if extra_headers:
            for key, val in extra_headers.items():
                self.send_header(key, val)
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(encoded)
        self.close_connection = True

    def _send_empty(self, status: int, extra_headers: Mapping[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        if extra_headers:
            for key, val in extra_headers.items():
                self.send_header(key, val)
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _reject_method(self) -> None:
        self._send_json(405, {"error": "Method not allowed; use POST or DELETE"})

    def __getattr__(self, name: str) -> Any:
        if name.startswith("do_"):
            return self._reject_method
        raise AttributeError(name)

    def _validate_host_and_origin(self) -> bool:
        hosts = self.headers.get_all("Host")
        if not hosts or len(hosts) != 1 or not _valid_port_match(_HOST_RE.fullmatch(hosts[0])):
            return False
        origins = self.headers.get_all("Origin")
        return origins is None or (len(origins) == 1 and _valid_port_match(_ORIGIN_RE.fullmatch(origins[0])))

    def _validate_content_type(self) -> bool:
        ctypes = self.headers.get_all("Content-Type")
        if not ctypes or len(ctypes) != 1:
            return False
        media_type = ctypes[0].split(";", 1)[0].strip().lower()
        return media_type == "application/json"

    def _parse_post_json(self) -> tuple[int, dict[str, Any] | None]:
        if not self._validate_host_and_origin():
            return 403, None
        if self.path != MCP_PATH:
            return 404, None
        if self.headers.get_all("Transfer-Encoding"):
            return 400, None
        if not self._validate_content_type():
            return 415, None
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

    def _single_session_id(self) -> tuple[int, str | None]:
        raw = self.headers.get_all("Mcp-Session-Id")
        if not raw:
            return 400, None
        if len(raw) != 1 or not raw[0].strip():
            return 400, None
        return 200, raw[0].strip()

    def do_POST(self) -> None:
        if not self.server.concurrency_sem.acquire(blocking=False):
            self._send_json(503, {"error": "Server concurrency limit exceeded"})
            return
        try:
            status, payload = self._parse_post_json()
            if status != 200 or payload is None:
                self._send_json(status, {"error": f"Request rejected ({status})"})
                return
            self._handle_post_rpc(payload)
        except OSError:
            self.close_connection = True
        finally:
            self.server.concurrency_sem.release()

    def _handle_post_rpc(self, payload: dict[str, Any]) -> None:
        if payload.get("method") == "initialize":
            if "id" not in payload:
                self._send_json(400, {"error": "initialize must be a JSON-RPC request with id"})
                return
            session = SessionState()
            resp = self.server.engine.handle_message(payload, session=session)
            if resp is None or "result" not in resp:
                self._send_json(400, resp or {"error": "Invalid initialize request"})
                return
            sid = self.server.create_session(session)
            headers = {"Mcp-Session-Id": sid, "MCP-Protocol-Version": session.protocol_version}
            self._send_json(200, resp, extra_headers=headers)
            return

        sid_status, sid = self._single_session_id()
        if sid_status != 200 or sid is None:
            self._send_json(400, {"error": "Missing or invalid Mcp-Session-Id header"})
            return
        session = self.server.get_session(sid)
        if session is None:
            self._send_json(404, {"error": "Unknown or expired Mcp-Session-Id"})
            return
        resp = self.server.engine.handle_message(payload, session=session)
        headers = {"Mcp-Session-Id": sid, "MCP-Protocol-Version": session.protocol_version}
        if resp is None:
            self._send_empty(202, extra_headers=headers)
            return
        self._send_json(200, resp, extra_headers=headers)

    def do_DELETE(self) -> None:
        if not self.server.concurrency_sem.acquire(blocking=False):
            self._send_json(503, {"error": "Server concurrency limit exceeded"})
            return
        try:
            if not self._validate_host_and_origin():
                self._send_json(403, {"error": "Request rejected (403)"})
                return
            if self.path != MCP_PATH:
                self._send_json(404, {"error": "Not found"})
                return
            sid_status, sid = self._single_session_id()
            if sid_status != 200 or sid is None or not self.server.delete_session(sid):
                self._send_json(404, {"error": "Unknown or missing Mcp-Session-Id"})
                return
            self._send_json(200, {"ok": True, "terminated": True})
        except OSError:
            self.close_connection = True
        finally:
            self.server.concurrency_sem.release()


@final
class McpHttpServer:
    """Loopback-only Streamable HTTP MCP server lifecycle wrapper."""

    def __init__(
        self,
        engine: McpProtocolEngine,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        max_payload_bytes: int = MAX_PAYLOAD_BYTES,
        max_sessions: int = MAX_SESSIONS,
    ) -> None:
        if host != "127.0.0.1":
            raise ValueError(f"MCP HTTP server must bind strictly to 127.0.0.1, got {host!r}")
        if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
            raise ValueError(f"Invalid MCP HTTP bind port: {port!r}")
        if max_payload_bytes < 1 or max_payload_bytes > MAX_PAYLOAD_BYTES:
            raise ValueError(f"max_payload_bytes must be within 1..{MAX_PAYLOAD_BYTES}")
        if max_sessions < 1:
            raise ValueError("max_sessions must be >= 1")
        self._engine = engine
        self._httpd = _McpThreadingHttpServer(
            (host, port),
            _McpRequestHandler,
            engine=engine,
            max_payload_bytes=max_payload_bytes,
            max_sessions=max_sessions,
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
        return f"http://{self.host}:{self.port}{MCP_PATH}"

    def active_session_count(self) -> int:
        with self._httpd.session_lock:
            return len(self._httpd.sessions)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self.serve_forever, daemon=True)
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
        if self._thread is not None or self._serving:
            self._httpd.shutdown()
            if self._thread is not None:
                self._thread.join(timeout=2.0)
        self._httpd.server_close()

    def __enter__(self) -> McpHttpServer:
        self.start()
        return self

    def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
        self.close()
