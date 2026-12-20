"""Comprehensive adversarial unit and integration tests for mcp_server (herdr-sdd-mcp)."""

from __future__ import annotations

import concurrent.futures
import http.client
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import mcp_server
from mcp_server.herdr_sdd_mcp import (
    MAX_LINE_BYTES,
    McpHttpServer,
    McpProtocolEngine,
    ToolContext,
    serve_stdio,
)
from mcp_server.protocol import (
    DEFAULT_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    SessionState,
)
from mcp_server.tasks import MAX_TASKS, TaskManager
from mcp_server.tools import (
    MAX_FILE_BYTES,
    ToolInputError,
    extract_guide_data_html,
    resolve_repo_file,
    resolve_worktree_dir,
    safe_id,
)
from mcp_server.ui_apps import ARCHITECTURE_GUIDE_URI, HUD_DASHBOARD_URI, MCP_APP_MIME

REPO_ROOT = Path(__file__).resolve().parent.parent
LAUNCHER_PATH = REPO_ROOT / "mcp_server" / "herdr-sdd-mcp"
SCRIPT_PATH = REPO_ROOT / "mcp_server" / "herdr_sdd_mcp.py"
STARTER_GUIDE_REL = "skills/interactive-architecture-guide/templates/single-file-starter.html"


def _raw_http(port: int, raw_request: bytes) -> tuple[int, dict[str, str], bytes]:
    with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
        sock.sendall(raw_request)
        chunks: list[bytes] = []
        while True:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
    raw = b"".join(chunks)
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").splitlines()
    status = int(lines[0].split()[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers, body


def _http_post_rpc(
    port: int,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
    path: str = "/mcp",
) -> tuple[int, dict[str, str], bytes]:
    body = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        conn.request("POST", path, body=body, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()


def _http_delete(port: int, headers: dict[str, str] | None = None, path: str = "/mcp") -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        conn.request("DELETE", path, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def _init_msg(req_id: int = 1, version: str = "2025-11-25", capabilities: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "initialize",
        "params": {
            "protocolVersion": version,
            "capabilities": capabilities or {},
            "clientInfo": {"name": "test-client", "version": "1.0.0"},
        },
    }


def _make_engine(
    repo_root: Path = REPO_ROOT,
    *,
    session_dir: Path | None = None,
    run_cmd: Any = None,
    elicitation_callback: Any = None,
    task_manager: TaskManager | None = None,
) -> McpProtocolEngine:
    kw: dict[str, Any] = {"repo_root": repo_root, "plugin_root": REPO_ROOT, "session_dir": session_dir}
    if run_cmd is not None:
        kw["run_cmd"] = run_cmd
    return McpProtocolEngine(
        ToolContext(**kw),
        task_manager=task_manager,
        elicitation_callback=elicitation_callback,
    )


class TestCliAndLauncher(unittest.TestCase):
    def test_launcher_is_executable_lf_only_and_symlink_safe(self) -> None:
        raw = LAUNCHER_PATH.read_bytes()
        self.assertTrue(raw.startswith(b"#!/usr/bin/env python3\n"))
        self.assertNotIn(b"\r\n", raw)
        self.assertTrue(os.access(LAUNCHER_PATH, os.X_OK))

        expected = f"herdr-sdd-mcp {mcp_server.__version__}"
        for cmd in ([str(LAUNCHER_PATH), "--version"], [sys.executable, str(SCRIPT_PATH), "--version"]):
            with self.subTest(cmd=cmd):
                proc = subprocess.run(cmd, cwd="/tmp", capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual((proc.stdout or proc.stderr).strip(), expected)

        # Symlink resolution from an unrelated directory
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "herdr-sdd-mcp"
            link.symlink_to(LAUNCHER_PATH)
            proc = subprocess.run([str(link), "--version"], cwd=tmp, capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual((proc.stdout or proc.stderr).strip(), expected)

            help_proc = subprocess.run([str(link), "--help"], cwd=tmp, capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(help_proc.returncode, 0)
            for flag in ("--transport", "--host", "--port", "--repo", "--session-dir", "--version"):
                self.assertIn(flag, help_proc.stdout)

    def test_cli_and_http_server_reject_non_loopback_hosts_and_bad_args(self) -> None:
        for bad_host in ("0.0.0.0", "localhost", "::1", "192.168.1.9", ""):
            for transport in ("stdio", "http"):
                with self.subTest(host=bad_host, transport=transport):
                    proc = subprocess.run(
                        [sys.executable, str(SCRIPT_PATH), "--transport", transport, "--host", bad_host],
                        capture_output=True, text=True, timeout=10, check=False,
                    )
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn("127.0.0.1", proc.stderr)

        for bad_port in ("-1", "65536"):
            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--port", bad_port],
                capture_output=True, text=True, timeout=10, check=False,
            )
            self.assertEqual(proc.returncode, 2)

        missing_repo = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--repo", "/nonexistent-herdr-sdd-path-xyz"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(missing_repo.returncode, 2)

        engine = _make_engine()
        try:
            for bad_host in ("0.0.0.0", "localhost", "::1", "10.0.0.1", ""):
                with self.subTest(server_host=bad_host), self.assertRaises(ValueError):
                    McpHttpServer(engine, host=bad_host)
            for bad_port in (-1, 65536, True):
                with self.subTest(server_port=bad_port), self.assertRaises(ValueError):
                    McpHttpServer(engine, port=bad_port)
            with self.assertRaises(ValueError):
                McpHttpServer(engine, max_payload_bytes=MAX_LINE_BYTES + 1)
            with self.assertRaises(ValueError):
                McpHttpServer(engine, max_sessions=0)
        finally:
            engine.close()


class TestStdioTransportAndProtocol(unittest.TestCase):
    def test_live_stdio_end_to_end_negotiation_tools_and_resources(self) -> None:
        requests = [
            _init_msg(1, "2026-07-28"),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": HUD_DASHBOARD_URI}},
            {"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {"uri": "ui://herdr-sdd/unknown"}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "sdd_doctor", "arguments": {}}},
            {
                "jsonrpc": "2.0", "id": 8, "method": "tools/call",
                "params": {"name": "sdd_validate_context", "arguments": {"mode": "active", "noGitDrift": True}},
            },
        ]
        stdin_payload = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [str(LAUNCHER_PATH), "--transport", "stdio", "--repo", str(REPO_ROOT)],
            input=stdin_payload, capture_output=True, text=True, timeout=30, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        # 8 responses (notification emits zero lines)
        self.assertEqual(len(lines), 8)
        by_id = {m["id"]: m for m in lines}

        init_res = by_id[1]["result"]
        self.assertEqual(init_res["protocolVersion"], "2026-07-28")
        self.assertEqual(init_res["serverInfo"], {"name": "herdr-sdd-mcp", "version": mcp_server.__version__})
        caps = init_res["capabilities"]
        self.assertEqual(caps["tools"], {"listChanged": False})
        self.assertEqual(caps["resources"], {"subscribe": False, "listChanged": False})
        self.assertEqual(caps["tasks"], {"list": {}, "cancel": {}, "requests": {"tools": {"call": {}}}})
        self.assertEqual(caps["extensions"]["io.modelcontextprotocol/ui"], {"mimeTypes": [MCP_APP_MIME]})
        self.assertEqual(caps["extensions"]["io.modelcontextprotocol/tasks"], {})

        self.assertEqual(by_id[2]["result"], {})

        tools = {t["name"]: t for t in by_id[3]["result"]["tools"]}
        self.assertEqual(
            set(tools.keys()),
            {
                "sdd_validate_context", "sdd_validate_guide", "sdd_doctor",
                "sdd_verify_branch", "sdd_hud_dashboard", "sdd_architecture_guide", "sdd_request_approval",
            },
        )
        self.assertEqual(tools["sdd_hud_dashboard"]["_meta"], {"ui": {"resourceUri": HUD_DASHBOARD_URI}})
        self.assertEqual(tools["sdd_architecture_guide"]["_meta"], {"ui": {"resourceUri": ARCHITECTURE_GUIDE_URI}})

        res_uris = {r["uri"]: r for r in by_id[4]["result"]["resources"]}
        self.assertEqual(set(res_uris.keys()), {HUD_DASHBOARD_URI, ARCHITECTURE_GUIDE_URI})
        self.assertEqual(by_id[5]["result"]["contents"][0]["mimeType"], MCP_APP_MIME)
        self.assertEqual(by_id[6]["error"]["code"], -32002)

        doc_sc = by_id[7]["result"]["structuredContent"]
        self.assertIn("report", doc_sc)
        self.assertIsInstance(doc_sc["report"]["prereqs"], dict)

        ctx_sc = by_id[8]["result"]["structuredContent"]
        self.assertTrue(ctx_sc["ok"], ctx_sc)
        self.assertEqual(ctx_sc["report"]["errors"], 0)

    def test_protocol_version_negotiation_and_adversarial_stdio_framing(self) -> None:
        engine = _make_engine()
        try:
            for ver in SUPPORTED_PROTOCOL_VERSIONS:
                resp = engine.handle_message(_init_msg(1, ver), session=SessionState())
                assert resp is not None
                self.assertEqual(resp["result"]["protocolVersion"], ver)
            fallback = engine.handle_message(_init_msg(1, "1999-01-01"), session=SessionState())
            assert fallback is not None
            self.assertEqual(fallback["result"]["protocolVersion"], DEFAULT_PROTOCOL_VERSION)

            # Bounded stdio framing: oversized line drains cleanly without desyncing subsequent ping!
            tiny_cap = 128
            oversized = b'{"jsonrpc":"2.0","id":99,"method":"ping","pad":"' + (b"x" * 400) + b'"}\n'
            exact_over_with_nl = b'{"a":"' + (b"z" * tiny_cap) + b'"}\n'
            frames = (
                b"\n"
                + oversized
                + b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
                + exact_over_with_nl
                + b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n'
                + b'{"jsonrpc":"2.0","id":3,"method":"ping","x":NaN}\n'
                + b"\xff\xfe\n"
                + b"[]\n"
                + b'{"jsonrpc":"2.0","id":true,"method":"ping"}\n'
                + b'{"jsonrpc":"2.0","id":4,"method":"unknown/op"}\n'
                + b'{"jsonrpc":"2.0","id":5,"method":"ping","params":[1,2]}\n'
                + b'{"jsonrpc":"2.0","id":6,"method":"ping"}\n'
            )
            in_buf = io.BytesIO(frames)
            out_buf = io.BytesIO()
            rc = serve_stdio(engine, in_stream=in_buf, out_stream=out_buf, max_line_bytes=tiny_cap)
            self.assertEqual(rc, 0)
            out_msgs = [json.loads(line) for line in out_buf.getvalue().splitlines()]
            self.assertEqual(len(out_msgs), 11)
            self.assertEqual(out_msgs[0]["error"]["code"], -32600)
            self.assertEqual(out_msgs[1], {"jsonrpc": "2.0", "id": 1, "result": {}})
            self.assertEqual(out_msgs[2]["error"]["code"], -32600)
            self.assertEqual(out_msgs[3], {"jsonrpc": "2.0", "id": 2, "result": {}})
            self.assertEqual(out_msgs[4]["error"]["code"], -32700)
            self.assertEqual(out_msgs[5]["error"]["code"], -32700)
            self.assertEqual(out_msgs[6]["error"]["code"], -32600)
            self.assertEqual(out_msgs[7]["error"]["code"], -32600)
            self.assertEqual(out_msgs[8]["error"]["code"], -32601)
            self.assertEqual(out_msgs[9]["error"]["code"], -32602)
            self.assertEqual(out_msgs[10], {"jsonrpc": "2.0", "id": 6, "result": {}})

            # Re-verify a final ping after errors works (no desync)
            in2 = io.BytesIO(b'{"a":"' + (b"y" * 300) + b'"}')  # oversized EOF without newline
            out2 = io.BytesIO()
            serve_stdio(engine, in_stream=in2, out_stream=out2, max_line_bytes=tiny_cap)
            self.assertEqual(json.loads(out2.getvalue())["error"]["code"], -32600)
        finally:
            engine.close()


class TestLoopbackHttpSecurityAndSessions(unittest.TestCase):
    def test_all_ssrf_csrf_dos_and_session_guards(self) -> None:
        engine = _make_engine()
        try:
            with McpHttpServer(engine, max_payload_bytes=MAX_LINE_BYTES, max_sessions=64) as srv:
                port = srv.port
                self.assertEqual(srv.host, "127.0.0.1")
                self.assertEqual(srv.endpoint, f"http://127.0.0.1:{port}/mcp")
                self.assertTrue(srv._httpd.daemon_threads)
                self.assertEqual(srv._httpd.request_queue_size, 16)

                # Unsupported methods -> 405
                for method in ("GET", "PUT", "PATCH", "HEAD", "OPTIONS", "TRACE"):
                    with self.subTest(method=method):
                        st, _, _ = _raw_http(port, f"{method} /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
                        self.assertEqual(st, 405)

                # Unsupported paths -> 404
                for bad_path in ("/", "/mcp/", "/mcp?x=1", "/v1/metrics", "/../mcp"):
                    with self.subTest(path=bad_path):
                        st, _, _ = _http_post_rpc(port, _init_msg(), path=bad_path)
                        self.assertEqual(st, 404)
                        st_del, _ = _http_delete(port, path=bad_path)
                        self.assertEqual(st_del, 404)

                # Host attacks -> 403
                init_bytes = json.dumps(_init_msg()).encode("utf-8")
                host_cases = (
                    ("missing_host", f"POST /mcp HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"),
                    ("dup_host", f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"),
                    ("evil_host", f"POST /mcp HTTP/1.1\r\nHost: evil.com\r\nContent-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"),
                    ("localhost_evil", f"POST /mcp HTTP/1.1\r\nHost: localhost.evil.com\r\nContent-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"),
                    ("upper_localhost_evil", f"POST /mcp HTTP/1.1\r\nHost: LOCALHOST.EVIL.COM\r\nContent-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"),
                    ("port_zero", f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:0\r\nContent-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"),
                    ("port_overflow", f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:99999\r\nContent-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"),
                )
                for name, head in host_cases:
                    with self.subTest(host_case=name):
                        st, _, _ = _raw_http(port, head.encode() + init_bytes)
                        self.assertEqual(st, 403)

                # RFC 9110 case-insensitive Host/Origin loopback hostnames -> 200 with zero CORS headers
                for upper_host, upper_origin in (
                    (f"LOCALHOST:{port}", "HTTP://LOCALHOST:3000"),
                    (f"LocalHost:{port}", "HTTPS://LocalHost:8443"),
                ):
                    with self.subTest(upper_host=upper_host, upper_origin=upper_origin):
                        req = (
                            f"POST /mcp HTTP/1.1\r\nHost: {upper_host}\r\nOrigin: {upper_origin}\r\n"
                            f"Content-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"
                        ).encode() + init_bytes
                        st_u, hdrs_u, _ = _raw_http(port, req)
                        self.assertEqual(st_u, 200)
                        for cors_hdr in hdrs_u:
                            self.assertFalse(cors_hdr.startswith("access-control-"), cors_hdr)

                # Origin attacks -> 403; absent or valid loopback http/https Origin -> 200 with ZERO CORS headers
                for bad_origin in (
                    "Origin: null",
                    "Origin: http://localhost.evil.com",
                    "Origin: HTTP://LOCALHOST.EVIL.COM",
                    "Origin: HTTPS://LOCALHOST.EVIL.COM:3000",
                    "Origin: https://127.0.0.1.evil.com:8080",
                    "Origin: http://127.0.0.1:8080/path",
                    "Origin: http://127.0.0.1:0",
                    "Origin: http://127.0.0.1:65536",
                    f"Origin: http://127.0.0.1:{port}\r\nOrigin: http://evil.com",
                ):
                    with self.subTest(bad_origin=bad_origin):
                        req = (
                            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{bad_origin}\r\n"
                            f"Content-Type: application/json\r\nContent-Length: {len(init_bytes)}\r\n\r\n"
                        ).encode() + init_bytes
                        st, _, _ = _raw_http(port, req)
                        self.assertEqual(st, 403)

                for good_origin in (
                    None,
                    f"http://127.0.0.1:{port}",
                    "https://127.0.0.1:8443",
                    "http://localhost",
                    "https://localhost:3000",
                    "HTTP://LOCALHOST:3000",
                    "HTTPS://LocalHost:8443",
                ):
                    with self.subTest(good_origin=good_origin):
                        hdrs = {"Origin": good_origin} if good_origin is not None else {}
                        st, resp_hdrs, _ = _http_post_rpc(port, _init_msg(), headers=hdrs)
                        self.assertEqual(st, 200)
                        for cors_hdr in resp_hdrs:
                            self.assertFalse(cors_hdr.startswith("access-control-"), cors_hdr)

                # Content-Type CSRF guard -> 415
                for bad_ct in (
                    "",
                    "Content-Type: text/plain\r\n",
                    "Content-Type: application/x-www-form-urlencoded\r\n",
                    "Content-Type: multipart/form-data; boundary=x\r\n",
                    "Content-Type: application/json+evil\r\n",
                    "Content-Type: application/json\r\nContent-Type: text/plain\r\n",
                ):
                    with self.subTest(ct=bad_ct):
                        req = (
                            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{bad_ct}"
                            f"Content-Length: {len(init_bytes)}\r\n\r\n"
                        ).encode() + init_bytes
                        st, _, _ = _raw_http(port, req)
                        self.assertEqual(st, 415)

                # Case-insensitive Content-Type with charset parameter -> 200
                st_ct, _, _ = _http_post_rpc(port, _init_msg(), headers={"Content-Type": "APPLICATION/JSON; charset=utf-8"})
                self.assertEqual(st_ct, 200)

                # Transfer-Encoding -> 400 (with or without Content-Type)
                for te_ct in ("Content-Type: application/json\r\n", ""):
                    st_te, _, _ = _raw_http(
                        port,
                        f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{te_ct}Transfer-Encoding: chunked\r\n\r\n2\r\n{{}}\r\n0\r\n\r\n".encode(),
                    )
                    self.assertEqual(st_te, 400)

                # Content-Length validation -> 411 & 413 (> 2 MiB)
                for cl_name, cl_hdr in (
                    ("missing", ""),
                    ("negative", "Content-Length: -5\r\n"),
                    ("plus", "Content-Length: +2\r\n"),
                    ("non_num", "Content-Length: abc\r\n"),
                    ("dup", "Content-Length: 2\r\nContent-Length: 2\r\n"),
                ):
                    with self.subTest(cl=cl_name):
                        req = f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n{cl_hdr}\r\n{{}}".encode()
                        st, _, _ = _raw_http(port, req)
                        self.assertEqual(st, 411)

                st_big, _, _ = _raw_http(
                    port,
                    f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {MAX_LINE_BYTES + 1}\r\n\r\n".encode(),
                )
                self.assertEqual(st_big, 413)

                # Malformed bodies, NaN/Infinity, RecursionError -> 400
                for body_name, raw_body in (
                    ("empty", b""),
                    ("bad_utf8", b"\xff\xfe"),
                    ("broken", b"{bad"),
                    ("nan", b'{"jsonrpc":"2.0","id":1,"method":"ping","x":NaN}'),
                    ("inf", b'{"jsonrpc":"2.0","id":1,"method":"ping","x":Infinity}'),
                    ("neg_inf", b'{"jsonrpc":"2.0","id":1,"method":"ping","x":-Infinity}'),
                    ("list_root", b"[]"),
                    ("null_root", b"null"),
                ):
                    with self.subTest(body=body_name):
                        req = (
                            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\n"
                            f"Content-Length: {len(raw_body)}\r\n\r\n"
                        ).encode() + raw_body
                        st, _, _ = _raw_http(port, req)
                        self.assertEqual(st, 400)

                with mock.patch("mcp_server.http_transport.json.loads", side_effect=RecursionError("deep")):
                    st_rec, _, _ = _http_post_rpc(port, _init_msg())
                    self.assertEqual(st_rec, 400)

                # Session lifecycle: initialize -> active session -> notification 202 -> DELETE 200 -> 404
                st_i, hdrs_i, raw_i = _http_post_rpc(port, _init_msg(10, "2025-11-25"))
                self.assertEqual(st_i, 200)
                sid = hdrs_i["mcp-session-id"]
                self.assertEqual(len(sid), 32)
                self.assertEqual(hdrs_i["mcp-protocol-version"], "2025-11-25")
                self.assertEqual(json.loads(raw_i)["result"]["protocolVersion"], "2025-11-25")

                # Missing session ID on non-initialize -> 400; unknown -> 404
                st_nosid, _, _ = _http_post_rpc(port, {"jsonrpc": "2.0", "id": 11, "method": "ping"})
                self.assertEqual(st_nosid, 400)
                st_badsid, _, _ = _http_post_rpc(port, {"jsonrpc": "2.0", "id": 11, "method": "ping"}, headers={"Mcp-Session-Id": "deadbeef"})
                self.assertEqual(st_badsid, 404)

                # Active session ping -> 200; notification -> 202 empty body
                st_ping, _, raw_ping = _http_post_rpc(port, {"jsonrpc": "2.0", "id": 12, "method": "ping"}, headers={"Mcp-Session-Id": sid})
                self.assertEqual(st_ping, 200)
                self.assertEqual(json.loads(raw_ping)["result"], {})

                st_notif, _, raw_notif = _http_post_rpc(port, {"jsonrpc": "2.0", "method": "notifications/initialized"}, headers={"Mcp-Session-Id": sid})
                self.assertEqual(st_notif, 202)
                self.assertEqual(raw_notif, b"")

                # DELETE missing/unknown -> 404; active -> 200; subsequent use -> 404
                self.assertEqual(_http_delete(port)[0], 404)
                self.assertEqual(_http_delete(port, {"Mcp-Session-Id": "unknown"})[0], 404)
                self.assertEqual(_http_delete(port, {"Mcp-Session-Id": sid})[0], 200)
                self.assertEqual(_http_delete(port, {"Mcp-Session-Id": sid})[0], 404)
                st_after_del, _, _ = _http_post_rpc(port, {"jsonrpc": "2.0", "id": 13, "method": "ping"}, headers={"Mcp-Session-Id": sid})
                self.assertEqual(st_after_del, 404)

                # Semaphore saturation -> 503 then recovers -> 200
                acquired = 0
                try:
                    for _ in range(16):
                        self.assertTrue(srv._httpd.concurrency_sem.acquire(timeout=2.0))
                        acquired += 1
                    st_busy, _, _ = _http_post_rpc(port, _init_msg())
                    self.assertEqual(st_busy, 503)
                finally:
                    for _ in range(acquired):
                        srv._httpd.concurrency_sem.release()
                st_ok, _, _ = _http_post_rpc(port, _init_msg())
                self.assertEqual(st_ok, 200)

                # MAX_SESSIONS = 64 eviction: create 70 sessions -> oldest evicted, newest retained
                issued: list[str] = []
                for idx in range(70):
                    st_n, h_n, _ = _http_post_rpc(port, _init_msg(idx + 100))
                    self.assertEqual(st_n, 200)
                    issued.append(h_n["mcp-session-id"])
                self.assertEqual(srv.active_session_count(), 64)
                st_evicted, _, _ = _http_post_rpc(port, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"Mcp-Session-Id": issued[0]})
                self.assertEqual(st_evicted, 404)
                st_live, _, _ = _http_post_rpc(port, {"jsonrpc": "2.0", "id": 2, "method": "ping"}, headers={"Mcp-Session-Id": issued[-1]})
                self.assertEqual(st_live, 200)
        finally:
            engine.close()

    def test_cli_http_emits_startup_json_and_stops_cleanly_on_sigterm(self) -> None:
        with subprocess.Popen(
            [str(LAUNCHER_PATH), "--transport", "http", "--port", "0", "--repo", str(REPO_ROOT)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as proc:
            try:
                assert proc.stdout is not None
                first_line = proc.stdout.readline()
                self.assertTrue(first_line.strip(), "Expected flushed startup JSON line")
                info = json.loads(first_line)
                self.assertTrue(info["ok"])
                self.assertEqual(info["host"], "127.0.0.1")
                self.assertGreater(info["port"], 0)
                self.assertEqual(info["endpoint"], f"http://127.0.0.1:{info['port']}/mcp")

                st_i, h_i, _ = _http_post_rpc(info["port"], _init_msg())
                self.assertEqual(st_i, 200)
                sid = h_i["mcp-session-id"]
                st_call, _, body_call = _http_post_rpc(
                    info["port"],
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "sdd_hud_dashboard", "arguments": {}}},
                    headers={"Mcp-Session-Id": sid},
                )
                self.assertEqual(st_call, 200)
                res = json.loads(body_call)["result"]
                self.assertEqual(res["_meta"], {"ui": {"resourceUri": HUD_DASHBOARD_URI}})
                self.assertEqual(_http_delete(info["port"], {"Mcp-Session-Id": sid})[0], 200)
            finally:
                proc.send_signal(signal.SIGTERM)
                ret = proc.wait(timeout=5)
        self.assertEqual(ret, 0)


class TestTasksAndElicitation(unittest.TestCase):
    def test_async_task_lifecycle_cancel_failure_and_eviction(self) -> None:
        gate = threading.Event()

        def _fake_cmd(argv: Any, _cwd: Any, _timeout: Any) -> tuple[int, str, str]:
            if any("doctor.py" in str(a) for a in argv):
                gate.wait(timeout=3.0)
                return (0, json.dumps({"ok": True, "prereqs": {}}), "")
            return (0, json.dumps({"ok": True}), "")

        engine = _make_engine(run_cmd=_fake_cmd)
        try:
            # 1. Start task -> working -> cancel while blocked
            create1 = engine.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "sdd_doctor", "arguments": {}, "task": {"ttl": 30000}}}
            )
            assert create1 is not None
            tid1 = create1["result"]["task"]["taskId"]
            self.assertEqual(create1["result"]["task"]["pollInterval"], 250)

            cancelled = engine.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tasks/cancel", "params": {"taskId": tid1}})
            assert cancelled is not None
            self.assertEqual(cancelled["result"]["status"], "cancelled")
            # Cancelling already terminal task -> -32602
            cancel_again = engine.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tasks/cancel", "params": {"taskId": tid1}})
            assert cancel_again is not None
            self.assertEqual(cancel_again["error"]["code"], -32602)

            # 2. Release gate -> task completes -> tasks/result returns CallToolResult & tasks/get includes inline result
            gate.set()
            create2 = engine.handle_message(
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "sdd_doctor", "arguments": {}, "task": {}}}
            )
            assert create2 is not None
            tid2 = create2["result"]["task"]["taskId"]
            res2 = engine.handle_message({"jsonrpc": "2.0", "id": 5, "method": "tasks/result", "params": {"taskId": tid2, "timeoutMs": 5000}})
            assert res2 is not None
            self.assertTrue(res2["result"]["structuredContent"]["ok"])

            get2 = engine.handle_message({"jsonrpc": "2.0", "id": 6, "method": "tasks/get", "params": {"taskId": tid2}})
            assert get2 is not None
            self.assertEqual(get2["result"]["status"], "completed")
            self.assertIn("result", get2["result"])

            listed = engine.handle_message({"jsonrpc": "2.0", "id": 7, "method": "tasks/list"})
            assert listed is not None
            listed_ids = {t["taskId"] for t in listed["result"]["tasks"]}
            self.assertTrue({tid1, tid2}.issubset(listed_ids))

            # 3. Failing background task surfaces inline error in tasks/get
            def _boom() -> dict[str, Any]:
                raise RuntimeError("simulated worker boom")

            fail_meta = engine.tasks.submit_async("sdd_doctor", _boom)
            fail_res = engine.handle_message({"jsonrpc": "2.0", "id": 8, "method": "tasks/result", "params": {"taskId": fail_meta["taskId"]}})
            assert fail_res is not None
            self.assertEqual(fail_res["error"]["code"], -32602)
            fail_get = engine.handle_message({"jsonrpc": "2.0", "id": 9, "method": "tasks/get", "params": {"taskId": fail_meta["taskId"]}})
            assert fail_get is not None
            self.assertEqual(fail_get["result"]["status"], "failed")
            self.assertIn("simulated worker boom", fail_get["result"]["error"]["message"])
        finally:
            gate.set()
            engine.close()

        # 4. MAX_TASKS = 256 oldest-terminal eviction + concurrent stress
        tm = TaskManager(max_tasks=MAX_TASKS, max_workers=4)
        try:
            def _submit_one(idx: int) -> str:
                meta = tm.submit_async("noop", lambda: {"content": [], "structuredContent": {"i": idx}, "isError": False})
                tm.get_result(meta["taskId"], timeout_sec=5.0)
                return meta["taskId"]

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                all_ids = list(pool.map(_submit_one, range(MAX_TASKS + 20)))
            self.assertEqual(len(all_ids), MAX_TASKS + 20)
            self.assertEqual(len(tm.list_tasks()), MAX_TASKS)
        finally:
            tm.close()

    def test_elicitation_input_required_strict_validation_and_all_update_shapes(self) -> None:
        engine = _make_engine()
        try:
            # Even if client claims capabilities.elicitation, WITHOUT a callback it MUST NOT block stdin
            sess = SessionState()
            engine.handle_message(_init_msg(1, capabilities={"elicitation": {"form": {}}}), session=sess)
            self.assertTrue(sess.client_supports_elicitation)

            call_resp = engine.handle_message(
                {
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {
                        "name": "sdd_request_approval",
                        "arguments": {
                            "actionKind": "budget_override_usd",
                            "summary": "Raise slice budget to $25",
                            "proposedBudgetUsd": 25.0,
                        },
                    },
                },
                session=sess,
            )
            assert call_resp is not None
            task = call_resp["result"]["task"]
            tid = task["taskId"]
            self.assertEqual(task["status"], "input_required")
            self.assertEqual(task["elicitation"]["mode"], "form")
            props = task["elicitation"]["requestedSchema"]["properties"]
            self.assertEqual(set(props.keys()), {"approved", "rationale", "budgetLimitUsd"})

            # tasks/get exposes inline elicitation; tasks/result fails fast without blocking
            got = engine.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tasks/get", "params": {"taskId": tid}})
            assert got is not None
            self.assertEqual(got["result"]["status"], "input_required")
            self.assertEqual(got["result"]["elicitation"]["mode"], "form")

            early_res = engine.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tasks/result", "params": {"taskId": tid}})
            assert early_res is not None
            self.assertEqual(early_res["error"]["code"], -32602)

            # Strict schema rejection cases (bool-as-number, NaN, Infinity, <=0, missing required, extra field, non-bool)
            bad_contents: tuple[tuple[str, Any], ...] = (
                ("bool_as_number", {"approved": True, "rationale": "ok", "budgetLimitUsd": True}),
                ("nan_float", {"approved": True, "rationale": "ok", "budgetLimitUsd": float("nan")}),
                ("inf_float", {"approved": True, "rationale": "ok", "budgetLimitUsd": float("inf")}),
                ("huge_int_overflow", {"approved": True, "rationale": "ok", "budgetLimitUsd": 10**400}),
                ("neg_huge_int_overflow", {"approved": True, "rationale": "ok", "budgetLimitUsd": -(10**400)}),
                ("zero_budget", {"approved": True, "rationale": "ok", "budgetLimitUsd": 0}),
                ("neg_budget", {"approved": True, "rationale": "ok", "budgetLimitUsd": -5.0}),
                ("int_as_bool", {"approved": 1, "rationale": "ok", "budgetLimitUsd": 25}),
                ("empty_rationale", {"approved": True, "rationale": "", "budgetLimitUsd": 25}),
                ("missing_budget", {"approved": True, "rationale": "ok"}),
                ("extra_prop", {"approved": True, "rationale": "ok", "budgetLimitUsd": 25, "evil": 1}),
                ("non_object", "approved"),
            )
            for name, bad_content in bad_contents:
                with self.subTest(bad_content=name):
                    upd = engine.handle_message(
                        {"jsonrpc": "2.0", "id": 5, "method": "tasks/update", "params": {"taskId": tid, "action": "accept", "content": bad_content}}
                    )
                    assert upd is not None
                    self.assertEqual(upd["error"]["code"], -32602)
            # Still input_required after invalid attempts
            self.assertEqual(engine.tasks.get_task(tid)["status"], "input_required")

            # Shape 1: direct {taskId, action, content} -> completed
            ok_upd = engine.handle_message(
                {
                    "jsonrpc": "2.0", "id": 6, "method": "tasks/update",
                    "params": {"taskId": tid, "action": "accept", "content": {"approved": True, "rationale": "Approved", "budgetLimitUsd": 25.0}},
                }
            )
            assert ok_upd is not None
            self.assertEqual(ok_upd["result"]["status"], "completed")
            self.assertTrue(ok_upd["result"]["result"]["structuredContent"]["approved"])
            res_after = engine.handle_message({"jsonrpc": "2.0", "id": 7, "method": "tasks/result", "params": {"taskId": tid}})
            assert res_after is not None
            self.assertEqual(res_after["result"]["structuredContent"]["content"]["budgetLimitUsd"], 25.0)

            # Shape 2: {taskId, elicitationResponse: {action: "decline"}} -> cancelled
            r2 = engine.handle_message(
                {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "sdd_request_approval", "arguments": {"actionKind": "git_push", "summary": "Push branch"}}}
            )
            assert r2 is not None
            tid2 = r2["result"]["task"]["taskId"]
            d2 = engine.handle_message(
                {"jsonrpc": "2.0", "id": 9, "method": "tasks/update", "params": {"taskId": tid2, "elicitationResponse": {"action": "decline"}}}
            )
            assert d2 is not None
            self.assertEqual(d2["result"]["status"], "cancelled")

            # Shape 3: {taskId, response: {action: "cancel"}} -> cancelled
            r3 = engine.handle_message(
                {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "sdd_request_approval", "arguments": {"actionKind": "deploy_prod", "summary": "Deploy v2"}}}
            )
            assert r3 is not None
            tid3 = r3["result"]["task"]["taskId"]
            d3 = engine.handle_message(
                {"jsonrpc": "2.0", "id": 11, "method": "tasks/update", "params": {"taskId": tid3, "response": {"action": "cancel"}}}
            )
            assert d3 is not None
            self.assertEqual(d3["result"]["status"], "cancelled")
        finally:
            engine.close()

        # Interactive elicitation callback path (only when BOTH negotiated AND callback passed)
        seen: list[dict[str, Any]] = []

        def _cb(payload: dict[str, Any]) -> dict[str, Any]:
            seen.append(payload)
            return {"action": "accept", "content": {"approved": True, "rationale": "Interactive ok"}}

        engine_cb = _make_engine(elicitation_callback=_cb)
        try:
            sess_cb = SessionState()
            engine_cb.handle_message(_init_msg(1, capabilities={"elicitation": {}}), session=sess_cb)
            direct = engine_cb.handle_message(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "sdd_request_approval", "arguments": {"actionKind": "global_op_rollback", "summary": "Rollback jj op"}}},
                session=sess_cb,
            )
            assert direct is not None
            self.assertEqual(len(seen), 1)
            self.assertTrue(direct["result"]["structuredContent"]["approved"])
            self.assertNotIn("task", direct["result"])
        finally:
            engine_cb.close()

    def test_huge_integer_overflow_returns_invalid_params(self) -> None:
        huge = 10**400
        engine = _make_engine()
        try:
            # 1. proposedBudgetUsd = 10**400 / -10**400 (including JSON round-trip) -> -32602 (never -32603)
            for label, val in (("pos_huge", huge), ("neg_huge", -huge)):
                with self.subTest(case=f"proposedBudgetUsd_{label}"):
                    raw_msg = json.loads(
                        json.dumps({
                            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {
                                "name": "sdd_request_approval",
                                "arguments": {
                                    "actionKind": "budget_override_usd",
                                    "summary": "Huge budget test",
                                    "proposedBudgetUsd": val,
                                },
                            },
                        })
                    )
                    resp = engine.handle_message(raw_msg)
                    assert resp is not None
                    self.assertEqual(resp["error"]["code"], -32602)

            # 2. tasks/update budgetLimitUsd = 10**400 -> -32602 and task remains input_required
            created = engine.handle_message(
                {
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {
                        "name": "sdd_request_approval",
                        "arguments": {"actionKind": "budget_override_usd", "summary": "Cap check", "proposedBudgetUsd": 10},
                    },
                }
            )
            assert created is not None
            tid = created["result"]["task"]["taskId"]
            upd_msg = json.loads(
                json.dumps({
                    "jsonrpc": "2.0", "id": 3, "method": "tasks/update",
                    "params": {
                        "taskId": tid,
                        "action": "accept",
                        "content": {"approved": True, "rationale": "huge", "budgetLimitUsd": huge},
                    },
                })
            )
            upd_resp = engine.handle_message(upd_msg)
            assert upd_resp is not None
            self.assertEqual(upd_resp["error"]["code"], -32602)
            self.assertEqual(engine.tasks.get_task(tid)["status"], "input_required")

            # 3. tasks/result timeoutMs = 10**400 / -10**400 -> -32602
            for label, val in (("pos_huge", huge), ("neg_huge", -huge)):
                with self.subTest(case=f"timeoutMs_{label}"):
                    res_msg = json.loads(
                        json.dumps({
                            "jsonrpc": "2.0", "id": 4, "method": "tasks/result",
                            "params": {"taskId": tid, "timeoutMs": val},
                        })
                    )
                    res_resp = engine.handle_message(res_msg)
                    assert res_resp is not None
                    self.assertEqual(res_resp["error"]["code"], -32602)
        finally:
            engine.close()

        # 4. Interactive elicitation callback returning budgetLimitUsd = 10**400 -> -32602
        engine_cb = _make_engine(
            elicitation_callback=lambda _p: {
                "action": "accept",
                "content": {"approved": True, "rationale": "huge", "budgetLimitUsd": huge},
            }
        )
        try:
            sess = SessionState()
            engine_cb.handle_message(_init_msg(1, capabilities={"elicitation": {}}), session=sess)
            cb_resp = engine_cb.handle_message(
                {
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {
                        "name": "sdd_request_approval",
                        "arguments": {"actionKind": "budget_override_usd", "summary": "Interactive huge"},
                    },
                },
                session=sess,
            )
            assert cb_resp is not None
            self.assertEqual(cb_resp["error"]["code"], -32602)
        finally:
            engine_cb.close()


class TestToolsContainmentAndWorktrees(unittest.TestCase):
    def test_path_and_id_containment_blocks_escapes_symlinks_oversized_and_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            outside = Path(tmp) / "outside"
            root.mkdir()
            outside.mkdir()
            (outside / "secret.html").write_text("<html>secret</html>", encoding="utf-8")
            (root / "escape.html").symlink_to(outside / "secret.html")
            (root / "-leading-dash.html").write_text("<html>dash</html>", encoding="utf-8")
            big_file = root / "huge.html"
            with big_file.open("wb") as fh:
                fh.truncate(MAX_FILE_BYTES + 1)

            for bad_path in (
                "", "../outside/secret.html", "sub/../../outside/secret.html",
                "escape.html", "-leading-dash.html", "huge.html",
                "a.html\x00.txt", "bad\nname.html", "file:///etc/passwd", str(outside / "secret.html"),
            ):
                with self.subTest(bad_path=bad_path), self.assertRaises(ToolInputError):
                    resolve_repo_file(root, bad_path)

            for bad_id in ("", "-flag", "--help", "main..HEAD", "a b", "bad\x00id", "x" * 129, 123):
                with self.subTest(bad_id=bad_id):
                    self.assertIsNone(safe_id(bad_id))
            for good_id in ("main", "slice4/u01", "u01", "origin/main", "v2.0.0"):
                self.assertEqual(safe_id(good_id), good_id)

            # Symlinked .orchestrator/state.json escaping repo is ignored by sdd_hud_dashboard
            (outside / "state.json").write_text(json.dumps({"changeSlug": "leaked-secret"}), encoding="utf-8")
            (root / ".orchestrator").mkdir()
            (root / ".orchestrator" / "state.json").symlink_to(outside / "state.json")
            engine = _make_engine(repo_root=root)
            try:
                dash = engine.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "sdd_hud_dashboard", "arguments": {}}})
                assert dash is not None
                self.assertFalse(dash["result"]["structuredContent"]["statePresent"])
                self.assertEqual(dash["result"]["structuredContent"]["changeSlug"], "")

                # Invalid tool argument types/enums rejected with -32602
                bad_calls = (
                    ("sdd_validate_context", {"mode": "invalid"}),
                    ("sdd_validate_context", {"strict": "yes"}),
                    ("sdd_validate_guide", {"entry": "-leading-dash.html"}),
                    ("sdd_validate_guide", {"entry": "escape.html", "lang": "--bad"}),
                    ("sdd_request_approval", {"actionKind": "unknown_op", "summary": "x"}),
                    ("sdd_request_approval", {"actionKind": "budget_override_usd", "summary": "x", "proposedBudgetUsd": True}),
                    ("sdd_request_approval", {"actionKind": "budget_override_usd", "summary": "x", "proposedBudgetUsd": -1}),
                    ("unknown_tool", {}),
                )
                for tool_name, tool_args in bad_calls:
                    with self.subTest(tool=tool_name, args=tool_args):
                        resp = engine.handle_message(
                            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool_name, "arguments": tool_args}}
                        )
                        assert resp is not None
                        self.assertEqual(resp["error"]["code"], -32602)
            finally:
                engine.close()

    def test_verify_branch_allows_linked_worktree_and_rejects_unrelated_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            main_repo = base / "main-repo"
            linked_wt = base / "linked-wt"
            other_repo = base / "other-repo"
            plain_dir = base / "plain-dir"
            plain_dir.mkdir()

            def _git(cwd: Path, *args: str) -> None:
                p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
                self.assertEqual(p.returncode, 0, p.stderr)

            main_repo.mkdir()
            _git(main_repo, "init", "-b", "main")
            _git(main_repo, "config", "user.email", "test@example.com")
            _git(main_repo, "config", "user.name", "Tester")
            (main_repo / "README.md").write_text("# Test\n", encoding="utf-8")
            _git(main_repo, "add", "README.md")
            _git(main_repo, "commit", "-m", "init")
            _git(main_repo, "worktree", "add", "-b", "feat/u01", str(linked_wt))

            other_repo.mkdir()
            _git(other_repo, "init", "-b", "main")

            from mcp_server.tools import _default_run_cmd

            # Linked worktree outside main_repo registered via git worktree list -> ALLOWED!
            git_calls: list[tuple[list[str], str | None]] = []

            def _audited_run(argv: Any, cwd: Any, timeout: Any) -> tuple[int, str, str]:
                git_calls.append((list(argv), cwd))
                return _default_run_cmd(argv, cwd, timeout)

            resolved_linked = resolve_worktree_dir(main_repo, str(linked_wt), _audited_run)
            self.assertEqual(resolved_linked, linked_wt.resolve())
            self.assertEqual(resolve_worktree_dir(main_repo, "../linked-wt", _audited_run), linked_wt.resolve())

            # In-repo subdir is allowed without invoking git at all
            in_repo_sub = main_repo / "sub"
            in_repo_sub.mkdir()
            calls_before_in_repo = len(git_calls)
            self.assertEqual(resolve_worktree_dir(main_repo, "sub", _audited_run), in_repo_sub.resolve())
            self.assertEqual(len(git_calls), calls_before_in_repo)

            # Forged external dirs with fake .git pointers pointing at main_repo/.git (or its worktrees dir) -> REJECTED!
            forged_main_ptr = base / "forged-main-ptr"
            forged_main_ptr.mkdir()
            (forged_main_ptr / ".git").write_text(f"gitdir: {main_repo.resolve() / '.git'}\n", encoding="utf-8")

            forged_wt_ptr = base / "forged-wt-ptr"
            forged_wt_ptr.mkdir()
            (forged_wt_ptr / ".git").write_text(
                f"gitdir: {main_repo.resolve() / '.git' / 'worktrees' / 'linked-wt'}\n",
                encoding="utf-8",
            )

            # External regular file, nonexistent path, and in-repo symlinks to existing vs nonexistent external paths
            ext_file = base / "outside-file.txt"
            ext_file.write_text("x", encoding="utf-8")
            nonexistent_ext = base / "definitely-does-not-exist-xyz"
            (main_repo / "sym-existing").symlink_to(plain_dir)
            (main_repo / "sym-missing").symlink_to(nonexistent_ext)

            expected_uniform_msg = "Worktree escapes repository and is not a linked worktree"
            external_rejected = (
                ("other_repo", str(other_repo)),
                ("plain_dir", str(plain_dir)),
                ("forged_main_ptr", str(forged_main_ptr)),
                ("forged_wt_ptr", str(forged_wt_ptr)),
                ("ext_file", str(ext_file)),
                ("nonexistent_abs", str(nonexistent_ext)),
                ("nonexistent_root", "/nonexistent-wt-xyz"),
                ("symlink_existing", "sym-existing"),
                ("symlink_missing", "sym-missing"),
            )
            error_messages: dict[str, str] = {}
            for label, bad_wt in external_rejected:
                with self.subTest(bad_wt=label):
                    with self.assertRaises(ToolInputError) as exc_ctx:
                        resolve_worktree_dir(main_repo, bad_wt, _audited_run)
                    self.assertIsInstance(exc_ctx.exception, ValueError)
                    error_messages[label] = str(exc_ctx.exception)
                    self.assertEqual(error_messages[label], expected_uniform_msg)
            # Nonexistent vs existing unrelated dirs MUST yield the exact same uniform error message
            self.assertEqual(error_messages["plain_dir"], error_messages["nonexistent_abs"])
            self.assertEqual(error_messages["forged_main_ptr"], error_messages["nonexistent_root"])
            self.assertEqual(error_messages["symlink_existing"], error_messages["symlink_missing"])

            # Git MUST ONLY ever have been invoked against main_repo (NEVER against any external/forged dir!)
            real_main_str = os.path.realpath(str(main_repo))
            self.assertGreater(len(git_calls), 0)
            for argv_call, cwd_call in git_calls:
                self.assertEqual(argv_call[:3], ["git", "-C", real_main_str])
                self.assertEqual(cwd_call, real_main_str)

            # Flag injection -> REJECTED!
            with self.assertRaises(ToolInputError):
                resolve_worktree_dir(main_repo, "--upload-pack=evil", _audited_run)

            # Deleted/prunable registered worktree -> REJECTED with uniform error!
            prunable_wt = base / "prunable-wt"
            _git(main_repo, "worktree", "add", "-b", "feat/prunable", str(prunable_wt))
            shutil.rmtree(prunable_wt)
            with self.assertRaises(ToolInputError) as prunable_ctx:
                resolve_worktree_dir(main_repo, str(prunable_wt), _audited_run)
            self.assertEqual(str(prunable_ctx.exception), expected_uniform_msg)

            # Verify sdd_verify_branch forwards linked worktree cleanly via ToolContext
            recorded: list[list[str]] = []

            def _stub_run(argv: Any, cwd: Any, timeout: Any) -> tuple[int, str, str]:
                if argv[0] == "git":
                    return _default_run_cmd(argv, cwd, timeout)
                recorded.append(list(argv))
                return (0, json.dumps({"ok": True, "unit": "u01"}), "")

            engine = _make_engine(repo_root=main_repo, run_cmd=_stub_run)
            try:
                resp = engine.handle_message(
                    {
                        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "sdd_verify_branch", "arguments": {"base": "main", "unit": "u01", "worktree": str(linked_wt)}},
                    }
                )
                assert resp is not None
                self.assertTrue(resp["result"]["structuredContent"]["ok"])
                self.assertEqual(len(recorded), 1)
                self.assertIn("--worktree", recorded[0])
                self.assertIn(str(linked_wt.resolve()), recorded[0])

                # Forged external worktree via RPC -> -32602 with uniform error (never invokes orch-guard)
                forged_call = engine.handle_message(
                    {
                        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "sdd_verify_branch", "arguments": {"base": "main", "unit": "u01", "worktree": str(forged_main_ptr)}},
                    }
                )
                assert forged_call is not None
                self.assertEqual(forged_call["error"]["code"], -32602)
                self.assertEqual(forged_call["error"]["message"], expected_uniform_msg)
                self.assertEqual(len(recorded), 1)

                # Unsafe base/unit rejected with -32602
                bad_call = engine.handle_message(
                    {
                        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "sdd_verify_branch", "arguments": {"base": "-evil", "unit": "u01"}},
                    }
                )
                assert bad_call is not None
                self.assertEqual(bad_call["error"]["code"], -32602)
            finally:
                engine.close()

    def test_hud_dashboard_and_architecture_guide_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            sess = Path(tmp) / "sess"
            (repo / ".orchestrator").mkdir(parents=True)
            (repo / "context" / "changes" / "2026-12-20-demo").mkdir(parents=True)
            sess.mkdir()

            (repo / "context" / "changes" / "2026-12-20-demo" / "plan.json").write_text(
                json.dumps({"changeSlug": "2026-12-20-demo", "tier": "M", "units": [{"id": "u01", "title": "API", "role": "dev-back"}]}),
                encoding="utf-8",
            )
            (repo / ".orchestrator" / "state.json").write_text(
                json.dumps({"changeSlug": "2026-12-20-demo", "tier": "M", "leadShift": 2, "units": [{"id": "u01", "status": "merged"}]}),
                encoding="utf-8",
            )
            (sess / "finops.json").write_text(json.dumps({"total_usd": 1.75, "cache_hit_ratio": 0.8}), encoding="utf-8")

            engine = _make_engine(repo_root=repo, session_dir=sess)
            try:
                dash = engine.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "sdd_hud_dashboard", "arguments": {}}})
                assert dash is not None
                sc = dash["result"]["structuredContent"]
                self.assertEqual(dash["result"]["_meta"], {"ui": {"resourceUri": HUD_DASHBOARD_URI}})
                self.assertEqual(sc["changeSlug"], "2026-12-20-demo")
                self.assertEqual(sc["summary"]["done"], 1)
                self.assertEqual(sc["summary"]["progressPct"], 100)
                self.assertEqual(sc["finops"]["total_usd"], 1.75)
            finally:
                engine.close()

        # Real starter guide extraction & validation
        engine_real = _make_engine(repo_root=REPO_ROOT)
        try:
            guide_res = engine_real.handle_message(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "sdd_architecture_guide", "arguments": {"entry": STARTER_GUIDE_REL}}}
            )
            assert guide_res is not None
            self.assertEqual(guide_res["result"]["_meta"], {"ui": {"resourceUri": ARCHITECTURE_GUIDE_URI}})
            gsc = guide_res["result"]["structuredContent"]
            self.assertGreaterEqual(len(gsc["nodes"]), 3)
            self.assertGreaterEqual(len(gsc["edges"]), 2)
            self.assertGreaterEqual(len(gsc["scenarios"]), 1)

            # Starter template cites example paths not in REPO_ROOT -> GDE-006 confirms --repo wiring
            val_starter = engine_real.handle_message(
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "sdd_validate_guide", "arguments": {"entry": STARTER_GUIDE_REL, "mode": "single-file"}}}
            )
            assert val_starter is not None
            starter_report = val_starter["result"]["structuredContent"]["report"]
            self.assertEqual(starter_report["mode"], "single-file")
            self.assertTrue(all(i["id"] == "GDE-006" for i in starter_report["issues"]))
        finally:
            engine_real.close()

        # Passing sdd_validate_guide --strict inside a temp repo containing the starter guide's cited files
        with tempfile.TemporaryDirectory() as tmp:
            g_repo = Path(tmp)
            starter_html = (REPO_ROOT / STARTER_GUIDE_REL).read_text(encoding="utf-8")
            (g_repo / "guide").mkdir()
            (g_repo / "guide" / "index.html").write_text(starter_html, encoding="utf-8")
            for rel_src in (
                "src/client/app.ts", "src/api/handler.ts", "src/db/repository.ts",
                "infra/api.construct.ts", "infra/db.construct.ts",
            ):
                p = g_repo / rel_src
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("// stub\n", encoding="utf-8")
            engine_g = _make_engine(repo_root=g_repo)
            try:
                val_ok = engine_g.handle_message(
                    {
                        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "sdd_validate_guide", "arguments": {"entry": "guide/index.html", "mode": "single-file", "lang": "en", "strict": True}},
                    }
                )
                assert val_ok is not None
                sc_ok = val_ok["result"]["structuredContent"]
                self.assertTrue(sc_ok["ok"], sc_ok)
                self.assertEqual(sc_ok["report"]["errors"], 0)
                self.assertEqual(sc_ok["report"]["warnings"], 0)
            finally:
                engine_g.close()

        # Adversarial HTML guide-data rejection (no code execution, rejects raw </script, <!--, NaN, unclosed)
        for bad_html in (
            "<html><body>no script</body></html>",
            '<script type="application/json" id="guide-data"></script>',
            '<script type="application/json" id="guide-data">{"nodes":[],"edges":[],"scenarios":[]}</script><script type="application/json" id="guide-data">{}</script>',
            '<script type="application/json" id="guide-data">{"nodes":["</script"],"edges":[],"scenarios":[]}</script>',
            '<script type="application/json" id="guide-data">{"nodes":["<!--"],"edges":[],"scenarios":[]}</script>',
            '<script type="application/json" id="guide-data">{"nodes":NaN,"edges":[],"scenarios":[]}</script>',
            '<script type="application/json" id="guide-data">{"nodes":[]}',
        ):
            with self.subTest(bad_html=bad_html), self.assertRaises(ToolInputError):
                extract_guide_data_html(bad_html)


class TestMcpAppsCompliance(unittest.TestCase):
    def test_mcp_apps_csp_offline_hygiene_and_live_postmessage_bridge(self) -> None:
        engine = _make_engine()
        try:
            for uri, expected_tool in (
                (HUD_DASHBOARD_URI, "sdd_hud_dashboard"),
                (ARCHITECTURE_GUIDE_URI, "sdd_architecture_guide"),
            ):
                with self.subTest(uri=uri):
                    resp = engine.handle_message({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": uri}})
                    assert resp is not None
                    item = resp["result"]["contents"][0]
                    self.assertEqual(item["uri"], uri)
                    self.assertEqual(item["mimeType"], MCP_APP_MIME)
                    self.assertEqual(item["_meta"], {"ui": {"csp": {"connectDomains": [], "resourceDomains": []}}})
                    html = item["text"]

                    # Zero external URLs / CDNs and zero unsafe DOM sinks
                    for forbidden in ("http://", "https://", "//", "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
                        self.assertNotIn(forbidden, html)

                    # Required MCP Apps bridge tokens
                    for token in (
                        "event.source !== window.parent",
                        "ui/initialize",
                        "ui/notifications/initialized",
                        "ui/notifications/tool-result",
                        "ui/notifications/host-context-changed",
                        "ui/notifications/size-changed",
                        "tools/call",
                        expected_tool,
                    ):
                        self.assertIn(token, html)

                    # Extract bridge script and verify LIVE postMessage handshake & source-verification in Node
                    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.DOTALL | re.IGNORECASE)
                    self.assertEqual(len(scripts), 2)
                    bridge_js, app_js = scripts[0], scripts[1]

                    # Syntax check app_js
                    syn = subprocess.run(["node", "-e", "new Function(process.argv[1])", app_js], capture_output=True, text=True, check=False)
                    self.assertEqual(syn.returncode, 0, syn.stderr)

                    # Behavioral test of bridge_js in Node
                    harness = r"""
const bridgeSrc = process.argv[1];
const sent = [];
const listeners = [];
const parentObj = { postMessage: (m) => sent.push(m) };
const docEl = { dataset: {}, scrollWidth: 800, scrollHeight: 420 };
globalThis.document = { documentElement: docEl, body: { scrollHeight: 420 } };
globalThis.window = {
  parent: parentObj,
  innerWidth: 800,
  addEventListener: (ev, fn) => { if (ev === "message") listeners.push(fn); }
};
new Function(bridgeSrc)();
const received = [];
window.HERDR_MCP_BRIDGE.onToolResult((d) => received.push(d));
window.HERDR_MCP_BRIDGE.init();
if (sent.length !== 1 || sent[0].method !== "ui/initialize") throw new Error("Missing ui/initialize");
const initId = sent[0].id;
// Spoofed event.source MUST be ignored
listeners.forEach((fn) => fn({ source: {}, data: { jsonrpc: "2.0", id: initId, result: {} } }));
if (window.HERDR_MCP_BRIDGE.isReady()) throw new Error("Spoofed source accepted");
// Authentic window.parent reply triggers ui/notifications/initialized + size-changed + theme
listeners.forEach((fn) => fn({ source: parentObj, data: { jsonrpc: "2.0", id: initId, result: { hostContext: { theme: "dark" } } } }));
if (!window.HERDR_MCP_BRIDGE.isReady()) throw new Error("Bridge not ready after init");
if (docEl.dataset.theme !== "dark") throw new Error("Theme not applied");
if (!sent.some((m) => m.method === "ui/notifications/initialized")) throw new Error("Missing initialized notification");
if (!sent.some((m) => m.method === "ui/notifications/size-changed")) throw new Error("Missing size-changed notification");
// Tool result notification
listeners.forEach((fn) => fn({ source: parentObj, data: { jsonrpc: "2.0", method: "ui/notifications/tool-result", params: { structuredContent: { ok: true } } } }));
if (received.length !== 1 || !received[0].ok) throw new Error("Tool result not delivered");
// Host context changed notification
listeners.forEach((fn) => fn({ source: parentObj, data: { jsonrpc: "2.0", method: "ui/notifications/host-context-changed", params: { theme: "light" } } }));
if (docEl.dataset.theme !== "light") throw new Error("Host context theme change ignored");
// tools/call refresh
const callPromise = window.HERDR_MCP_BRIDGE.callTool();
const callMsg = sent.find((m) => m.method === "tools/call");
if (!callMsg) throw new Error("Missing tools/call request");
listeners.forEach((fn) => fn({ source: parentObj, data: { jsonrpc: "2.0", id: callMsg.id, result: { structuredContent: { refreshed: true } } } }));
callPromise.then((res) => {
  if (!res || !res.refreshed) process.exit(1);
  console.log("BRIDGE_OK");
});
"""
                    run_js = subprocess.run(["node", "-e", harness, bridge_js], capture_output=True, text=True, timeout=10, check=False)
                    self.assertEqual(run_js.returncode, 0, run_js.stderr)
                    self.assertIn("BRIDGE_OK", run_js.stdout)
        finally:
            engine.close()

    def test_hud_dashboard_app_renders_tokens_by_unit_and_frozen_duration(self) -> None:
        engine = _make_engine()
        try:
            resp = engine.handle_message({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": HUD_DASHBOARD_URI}})
            assert resp is not None
            html = resp["result"]["contents"][0]["text"]
            for forbidden in ("http://", "https://", "//", "innerHTML", "outerHTML"):
                self.assertNotIn(forbidden, html)
            for token in ("total_tokens", "by_unit", "durationSec", "fmtTokens", "fmtDuration"):
                self.assertIn(token, html)

            scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.DOTALL | re.IGNORECASE)
            self.assertEqual(len(scripts), 2)
            app_js = scripts[1]

            harness = r"""
const appSrc = process.argv[1];
function makeNode(tag) {
  return {
    tag, className: "", textContent: "", style: {}, disabled: false, children: [],
    get firstChild() { return this.children[0] || null; },
    removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); },
    appendChild(c) { this.children.push(c); return c; },
    addEventListener() {}
  };
}
const nodes = {
  slugTitle: makeNode("strong"),
  headerMeta: makeNode("div"),
  finopsBadge: makeNode("span"),
  barFill: makeNode("div"),
  unitsGrid: makeNode("section"),
  btnRefresh: makeNode("button"),
};
let onResultCb = null;
globalThis.document = {
  getElementById: (id) => nodes[id],
  createElement: (tag) => makeNode(tag),
};
globalThis.window = {
  HERDR_MCP_BRIDGE: {
    onToolResult: (cb) => { onResultCb = cb; },
    init: () => {},
    callTool: () => Promise.resolve({}),
  }
};
new Function(appSrc)();
onResultCb({
  changeSlug: "otlp-fix",
  tier: "S",
  leadShift: 1,
  summary: { done: 2, total: 3, progressPct: 67 },
  finops: {
    total_usd: 1.25,
    total_tokens: 154200,
    cache_hit_ratio: 0.6,
    by_unit: {
      u01: { total_tokens: 412000, cost_usd: 0.85 },
      u02: { input_tokens: 600, output_tokens: 250, cost_usd: 0 },
      u03: { cost_usd: 0.1 },
    }
  },
  units: [
    { id: "u01", title: "Collector", status: "done", role: "dev-back", durationSec: 125 },
    { id: "u02", title: "Event log", status: "merged", role: "dev-back", durationSec: 3900 },
    { id: "u03", title: "Short task", status: "running", role: "qa", durationSec: 45 },
    { id: "u04", title: "Bad dur", status: "pending", durationSec: -5 },
  ]
});
function collectText(n) {
  return [n.textContent].concat(n.children.map(collectText)).filter(Boolean).join(" || ");
}
const out = {
  badge: nodes.finopsBadge.textContent,
  cards: nodes.unitsGrid.children.map(collectText),
};
// Also verify fallback when total_tokens is 0
onResultCb({
  changeSlug: "zero-tok",
  summary: { done: 0, total: 0, progressPct: 0 },
  finops: { total_usd: 0.5, total_tokens: 0, cache_hit_ratio: 0.2 },
  units: []
});
out.badgeZeroTok = nodes.finopsBadge.textContent;
console.log(JSON.stringify(out));
"""
            run_js = subprocess.run(["node", "-e", harness, app_js], capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(run_js.returncode, 0, run_js.stderr)
            rendered = json.loads(run_js.stdout)
            self.assertEqual(rendered["badge"], "Σ 154.2k tok · $1.25 (60% cache)")
            self.assertEqual(rendered["badgeZeroTok"], "$0.50 (20% cache)")
            self.assertIn("2m05s", rendered["cards"][0])
            self.assertIn("412.0k/$0.85", rendered["cards"][0])
            self.assertIn("1h05m", rendered["cards"][1])
            self.assertIn("850", rendered["cards"][1])
            self.assertIn("45s", rendered["cards"][2])
            self.assertIn("$0.10", rendered["cards"][2])
            self.assertNotIn("-5", rendered["cards"][3])
        finally:
            engine.close()


if __name__ == "__main__":
    unittest.main()
