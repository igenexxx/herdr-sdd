#!/usr/bin/env python3
"""Herdr SDD Stack thin local MCP server (stdio + loopback 127.0.0.1 Streamable HTTP)."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, BinaryIO, NoReturn

MAX_LINE_BYTES = 2_097_152
_DRAIN_CHUNK_BYTES = 65_536


def _bootstrap_package() -> tuple[str, Any, Any, Any, Path]:
    repo_root = Path(__file__).resolve().parent.parent
    root_str = str(repo_root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    import mcp_server
    from mcp_server import http_transport, protocol, tools

    return (mcp_server.__version__, http_transport, protocol, tools, repo_root)


__version__, _http_transport, _protocol, _tools, _PLUGIN_ROOT = _bootstrap_package()
McpHttpServer = _http_transport.McpHttpServer
McpProtocolEngine = _protocol.McpProtocolEngine
SessionState = _protocol.SessionState
ToolContext = _tools.ToolContext
make_error = _protocol.make_error


def _reject_json_constant(token: str) -> NoReturn:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _write_json_line(out_stream: BinaryIO, payload: Mapping[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
    out_stream.write(encoded)
    out_stream.flush()


def _drain_until_newline(in_stream: BinaryIO) -> None:
    while True:
        chunk = in_stream.readline(_DRAIN_CHUNK_BYTES)
        if not chunk or chunk.endswith(b"\n"):
            return


def serve_stdio(
    engine: Any,
    *,
    in_stream: BinaryIO | None = None,
    out_stream: BinaryIO | None = None,
    max_line_bytes: int = MAX_LINE_BYTES,
) -> int:
    """Serve bounded single-line JSON-RPC 2.0 MCP frames over stdio without desync."""
    reader = in_stream if in_stream is not None else sys.stdin.buffer
    writer = out_stream if out_stream is not None else sys.stdout.buffer
    session = SessionState()

    while True:
        raw = reader.readline(max_line_bytes + 1)
        if not raw:
            break
        if len(raw) > max_line_bytes and not raw.endswith(b"\n"):
            _drain_until_newline(reader)
            _write_json_line(writer, make_error(None, -32600, "Invalid Request: frame exceeds 2 MiB limit"))
            continue
        if len(raw.rstrip(b"\r\n")) > max_line_bytes:
            _write_json_line(writer, make_error(None, -32600, "Invalid Request: frame exceeds 2 MiB limit"))
            continue
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            msg = json.loads(stripped.decode("utf-8"), parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError, ValueError):
            _write_json_line(writer, make_error(None, -32700, "Parse error"))
            continue
        response = engine.handle_message(msg, session=session)
        if response is not None:
            _write_json_line(writer, response)
    return 0


def _serve_http_cli(engine: Any, *, host: str, port: int) -> int:
    server = McpHttpServer(engine, host=host, port=port)
    stop_event = threading.Event()

    def _handle_stop(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)
    server.start()
    try:
        startup = {
            "ok": True,
            "endpoint": server.endpoint,
            "host": server.host,
            "port": server.port,
        }
        print(json.dumps(startup, ensure_ascii=False, separators=(",", ":")), flush=True)
        while not stop_event.wait(0.25):
            pass
    finally:
        server.close()
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="herdr-sdd-mcp",
        description="Thin local MCP server for Herdr SDD Stack (stdio + 127.0.0.1 Streamable HTTP).",
    )
    parser.add_argument("--version", action="version", version=f"herdr-sdd-mcp {__version__}")
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="MCP transport mode (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback bind host (strictly 127.0.0.1 only).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="TCP port for --transport http (default: 0 for ephemeral).",
    )
    parser.add_argument(
        "--repo",
        default=".",
        help="Target repository root for SDD tool containment (default: current directory).",
    )
    parser.add_argument(
        "--session-dir",
        default=None,
        help="Optional HUD session directory containing finops.json.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.host != "127.0.0.1":
        print(f"ERROR: --host must be strictly '127.0.0.1', got {args.host!r}", file=sys.stderr)
        return 2
    if not (0 <= args.port <= 65535):
        print(f"ERROR: --port must be within 0..65535, got {args.port!r}", file=sys.stderr)
        return 2

    repo_root = Path(args.repo).expanduser().resolve()
    if not repo_root.is_dir():
        print(f"ERROR: --repo directory does not exist: {repo_root}", file=sys.stderr)
        return 2
    session_dir = Path(args.session_dir).expanduser().resolve() if args.session_dir else None

    tool_ctx = ToolContext(repo_root=repo_root, plugin_root=_PLUGIN_ROOT, session_dir=session_dir)
    engine = McpProtocolEngine(tool_ctx)
    try:
        if args.transport == "http":
            return _serve_http_cli(engine, host=args.host, port=args.port)
        return serve_stdio(engine)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        engine.close()


if __name__ == "__main__":
    raise SystemExit(main())
