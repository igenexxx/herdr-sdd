"""Adversarial unit tests for Protocol 22 SocketHerdrClient, AdaptiveHerdrClient, and HerdrEventStream."""

from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from herdr_hud.cli import main as cli_main
from herdr_hud.config import HerdrClientConfig, load_config
from herdr_hud.event_stream import (
    DEFAULT_SUBSCRIPTIONS,
    HerdrEventStream,
    extract_event_pane_id,
)
from herdr_hud.herdr_client import HerdrCommandError, PaneRect, SubprocessHerdrClient
from herdr_hud.runner import HudRunner
from herdr_hud.socket_client import (
    MAX_FRAME_BYTES,
    AdaptiveHerdrClient,
    HerdrTransportError,
    SocketHerdrClient,
    create_herdr_client,
    resolve_socket_path,
)
from herdr_hud.watchdog import MarathonWatchdog


class MockHerdrSocketServer:
    """Minimal AF_UNIX NDJSON Protocol 22 test server using a short /tmp path (< 108 bytes)."""

    def __init__(self, handler: Callable[[socket.socket, dict[str, Any]], None]) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="hs-", dir="/tmp")
        self.socket_path = Path(self._tmpdir.name) / "h.sock"
        self._handler = handler
        self._stop = threading.Event()
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._conns: list[socket.socket] = []
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(str(self.socket_path))
        self._srv.listen(16)
        self._srv.settimeout(0.1)
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with self._lock:
                self._conns.append(conn)
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _handle_conn(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(2.0)
            buf = bytearray()
            while b"\n" not in buf:
                chunk = conn.recv(65536)
                if not chunk:
                    return
                buf.extend(chunk)
            line = bytes(buf[: buf.find(b"\n")])
            req = json.loads(line.decode("utf-8"))
            with self._lock:
                self.requests.append(req)
            self._handler(conn, req)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self) -> None:
        self._stop.set()
        try:
            self._srv.close()
        except OSError:
            pass
        with self._lock:
            conns = list(self._conns)
            self._conns.clear()
        for conn in conns:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass
        self._thread.join(timeout=1.5)
        self._tmpdir.cleanup()

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _send_json(conn: socket.socket, obj: Mapping[str, Any]) -> None:
    conn.sendall((json.dumps(obj) + "\n").encode("utf-8"))


class _StubPort:
    def __init__(self, *, tag: str) -> None:
        self.tag = tag
        self.calls: list[str] = []
        self.error: Exception | None = None

    def _hit(self, name: str, value: Any = None) -> Any:
        self.calls.append(name)
        if self.error is not None:
            raise self.error
        return value

    def snapshot(self) -> Mapping[str, Any]:
        return self._hit("snapshot", {"source": self.tag})

    def pane_rect(self, pane_id: str) -> PaneRect:
        return self._hit("pane_rect", PaneRect(80, 24))

    def pane_process_info(self, pane_id: str) -> Mapping[str, Any]:
        return self._hit("pane_process_info", {"shell_pid": 1})

    def pane_read_visible(self, pane_id: str) -> str:
        return self._hit("pane_read_visible", self.tag)

    def pane_read_recent(self, pane_id: str, lines: int = 30) -> str:
        return self._hit("pane_read_recent", self.tag)

    def pane_read_detection(self, pane_id: str, lines: int = 15) -> str:
        return self._hit("pane_read_detection", self.tag)

    def agent_prompt(self, target: str, message: str) -> None:
        self._hit("agent_prompt")

    def split_pane(self, pane_id: str, *, direction: str, ratio: float, cwd: str) -> str:
        return self._hit("split_pane", "w1:p2")

    def swap_panes(self, source_pane: str, target_pane: str) -> None:
        self._hit("swap_panes")

    def rename_pane(self, pane_id: str, label: str) -> None:
        self._hit("rename_pane")

    def run_in_pane(self, pane_id: str, command: str) -> None:
        self._hit("run_in_pane")

    def close_pane(self, pane_id: str) -> None:
        self._hit("close_pane")

    def close_tab(self, tab_id: str) -> None:
        self._hit("close_tab")

    def report_workspace_metadata(
        self, workspace_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = ()
    ) -> None:
        self._hit("report_workspace_metadata")

    def report_pane_metadata(
        self, pane_id: str, *, tokens: Mapping[str, str] | None = None, clear_tokens: Sequence[str] = (),
        state_labels: Mapping[str, str] | None = None, clear_state_labels: bool = False,
    ) -> None:
        self._hit("report_pane_metadata")


class SocketClientAndStreamTest(unittest.TestCase):
    def setUp(self) -> None:
        self.app_cfg = load_config()
        self.cfg = HerdrClientConfig(
            command="herdr",
            command_timeout_sec=1.5,
            metadata_source="herdr-hud",
            metadata_ttl_ms=60000,
        )

    def test_all_protocol_22_unary_rpcs_exact_wire_contract(self) -> None:
        def handler(conn: socket.socket, req: dict[str, Any]) -> None:
            rid, method, params = req["id"], req["method"], req["params"]
            if method == "ping":
                _send_json(conn, {"id": rid, "result": {"type": "pong", "protocol": 22, "version": "0.9.5"}})
            elif method == "session.snapshot":
                _send_json(conn, {"id": rid, "result": {"type": "session_snapshot", "snapshot": {"workspaces": [{"workspace_id": "w1"}]}}})
            elif method == "pane.layout":
                if params["pane_id"] == "w1:p1":
                    _send_json(conn, {"id": rid, "result": {"type": "pane_layout", "layout": {"panes": [{"pane_id": "w1:p1", "rect": {"width": 120, "height": 40, "x": 1, "y": 2}}]}}})
                else:
                    _send_json(conn, {"id": rid, "result": {"type": "pane_layout", "layout": {"area": {"width": 90, "height": 30, "x": 0, "y": 0}, "panes": []}}})
            elif method == "pane.process_info":
                _send_json(conn, {"id": rid, "result": {"type": "pane_process_info", "process_info": {"shell_pid": 42, "foreground_process_group_id": 42}}})
            elif method == "pane.read":
                if params["pane_id"] == "w1:missing":
                    _send_json(conn, {"id": rid, "error": {"code": "pane_not_found", "message": "gone"}})
                else:
                    _send_json(conn, {"id": rid, "result": {"type": "pane_read", "read": {"text": f"read:{params['source']}:{params.get('lines')}"}}})
            elif method == "pane.split":
                if params["target_pane_id"] == "w1:bad":
                    _send_json(conn, {"id": rid, "result": {"type": "pane_info", "pane": {}}})
                else:
                    _send_json(conn, {"id": rid, "result": {"type": "pane_info", "pane": {"pane_id": "w1:p9"}}})
            else:
                _send_json(conn, {"id": rid, "result": {"type": "ok"}})

        with MockHerdrSocketServer(handler) as srv:
            self.assertLess(len(str(srv.socket_path)), 108)
            client = SocketHerdrClient(self.cfg, socket_path=srv.socket_path)
            self.assertEqual(client.ping()["protocol"], 22)
            self.assertEqual(client.snapshot(), {"workspaces": [{"workspace_id": "w1"}]})
            self.assertEqual(client.pane_rect("w1:p1"), PaneRect(width=120, height=40, x=1, y=2))
            self.assertEqual(client.pane_rect("w1:area"), PaneRect(width=90, height=30, x=0, y=0))
            self.assertEqual(client.pane_process_info("w1:p1")["shell_pid"], 42)
            self.assertEqual(client.pane_read_visible("w1:p1"), "read:visible:None")
            self.assertEqual(client.pane_read_recent("w1:p1", lines=0), "read:recent_unwrapped:1")
            self.assertEqual(client.pane_read_detection("w1:p1", lines=25), "read:detection:25")
            # Non-fatal domain error on pane.read returns empty string matching SubprocessHerdrClient
            self.assertEqual(client.pane_read_visible("w1:missing"), "")
            client.agent_prompt("w1:p1", "continue")
            self.assertEqual(client.split_pane("w1:p1", direction="down", ratio=0.2, cwd="/tmp"), "w1:p9")
            with self.assertRaises(HerdrCommandError) as bad_split:
                client.split_pane("w1:bad", direction="down", ratio=0.2, cwd="/tmp")
            self.assertNotIsInstance(bad_split.exception, HerdrTransportError)
            client.swap_panes("w1:p1", "w1:p9")
            client.rename_pane("w1:p9", "hud")
            client.run_in_pane("w1:p9", "echo hi")
            client.close_pane("w1:p9")
            client.close_tab("w1:t2")
            client.report_workspace_metadata("w1", tokens={"goal": "ship"}, clear_tokens=["progress"])
            client.report_workspace_metadata("w1")
            client.report_pane_metadata("w1:p2", tokens={"task": "u01"}, clear_tokens=["old"], state_labels={"working": "dev"}, clear_state_labels=True)

            by_method = [(r["method"], r["params"]) for r in srv.requests]
            self.assertIn(("agent.prompt", {"target": "w1:p1", "text": "continue"}), by_method)
            self.assertIn(("pane.split", {"target_pane_id": "w1:p1", "direction": "down", "ratio": 0.2, "cwd": "/tmp", "focus": False}), by_method)
            self.assertIn(("pane.swap", {"source_pane_id": "w1:p1", "target_pane_id": "w1:p9"}), by_method)
            self.assertIn(("pane.rename", {"pane_id": "w1:p9", "label": "hud"}), by_method)
            # run_in_pane MUST emit pane.send_text followed immediately by pane.send_keys Enter
            send_idx = by_method.index(("pane.send_text", {"pane_id": "w1:p9", "text": "echo hi"}))
            self.assertEqual(by_method[send_idx + 1], ("pane.send_keys", {"pane_id": "w1:p9", "keys": ["Enter"]}))
            self.assertIn(("pane.close", {"pane_id": "w1:p9"}), by_method)
            self.assertIn(("tab.close", {"tab_id": "w1:t2"}), by_method)
            self.assertIn(("workspace.report_metadata", {"workspace_id": "w1", "source": "herdr-hud", "ttl_ms": 60000, "tokens": {"goal": "ship", "progress": None}}), by_method)
            self.assertIn(("workspace.report_metadata", {"workspace_id": "w1", "source": "herdr-hud", "ttl_ms": 60000, "tokens": {}}), by_method)
            self.assertIn(("pane.report_metadata", {"pane_id": "w1:p2", "source": "herdr-hud", "ttl_ms": 60000, "tokens": {"task": "u01", "old": None}, "state_labels": {"working": "dev"}, "clear_state_labels": True}), by_method)

    def test_socket_client_security_and_adversarial_framing(self) -> None:
        self.assertEqual(MAX_FRAME_BYTES, 8 * 1024 * 1024)
        with tempfile.TemporaryDirectory(prefix="hs-", dir="/tmp") as tmp:
            # Missing socket -> HerdrTransportError
            missing = SocketHerdrClient(self.cfg, socket_path=Path(tmp) / "nope.sock")
            with self.assertRaises(HerdrTransportError):
                missing.snapshot()

            # Regular file -> HerdrTransportError (not a Unix socket)
            regular = Path(tmp) / "not-a-sock"
            regular.write_text("hi", encoding="utf-8")
            with self.assertRaises(HerdrTransportError):
                SocketHerdrClient(self.cfg, socket_path=regular).snapshot()

        mode = {"case": "ok"}

        def handler(conn: socket.socket, req: dict[str, Any]) -> None:
            rid = req["id"]
            c = mode["case"]
            if c == "empty":
                return
            if c == "bad_json":
                conn.sendall(b"{not-json\n")
            elif c == "non_obj":
                conn.sendall(b"[1,2,3]\n")
            elif c == "wrong_id":
                _send_json(conn, {"id": "other-id", "result": {"type": "ok"}})
            elif c == "no_result":
                _send_json(conn, {"id": rid})
            elif c == "oversized":
                conn.sendall(b"{" + b"a" * 2048 + b"}\n")
            elif c == "timeout":
                time.sleep(0.4)
            elif c == "old_proto":
                _send_json(conn, {"id": rid, "result": {"type": "pong", "protocol": 21}})
            elif c == "bool_proto":
                _send_json(conn, {"id": rid, "result": {"type": "pong", "protocol": True}})
            elif c == "not_pong":
                _send_json(conn, {"id": rid, "result": {"type": "ok", "protocol": 22}})
            elif c == "domain_err":
                _send_json(conn, {"id": rid, "error": {"code": "pane_not_found", "message": "no such pane"}})
            elif c == "proto_err":
                _send_json(conn, {"id": rid, "error": {"code": "protocol_mismatch", "message": "upgrade"}})

        with MockHerdrSocketServer(handler) as srv:
            fast_cfg = HerdrClientConfig("herdr", 0.12, "herdr-hud", 60000)
            client = SocketHerdrClient(fast_cfg, socket_path=srv.socket_path, max_frame_bytes=1024)

            # Wrong UID check (st_uid != os.getuid())
            real_stat = os.stat(srv.socket_path)
            fake_stat = mock.MagicMock(st_mode=real_stat.st_mode, st_uid=os.getuid() + 1)
            with mock.patch("herdr_hud.socket_client.os.stat", return_value=fake_stat):
                with self.assertRaises(HerdrTransportError) as uid_err:
                    client.snapshot()
                self.assertIn("uid", str(uid_err.exception))

            for bad_case in ("empty", "bad_json", "non_obj", "wrong_id", "no_result", "oversized", "timeout", "proto_err"):
                with self.subTest(case=bad_case):
                    mode["case"] = bad_case
                    with self.assertRaises(HerdrTransportError) as err_ctx:
                        client.snapshot()
                    if bad_case == "timeout":
                        self.assertEqual(err_ctx.exception.exit_code, 124)

            for bad_ping in ("old_proto", "bool_proto", "not_pong"):
                with self.subTest(ping=bad_ping):
                    mode["case"] = bad_ping
                    with self.assertRaises(HerdrTransportError):
                        client.ping()

            # Domain RPC error MUST raise HerdrCommandError (not HerdrTransportError)
            mode["case"] = "domain_err"
            with self.assertRaises(HerdrCommandError) as dom_ctx:
                client.close_pane("w1:gone")
            self.assertNotIsInstance(dom_ctx.exception, HerdrTransportError)
            self.assertIn("pane_not_found", str(dom_ctx.exception))

    def test_adaptive_client_backoff_fallback_and_domain_error_passthrough(self) -> None:
        sock_stub = _StubPort(tag="socket")
        sub_stub = _StubPort(tag="subprocess")
        now = [100.0]
        client = AdaptiveHerdrClient(
            self.cfg, socket_client=sock_stub, subprocess_client=sub_stub, monotonic=lambda: now[0]
        )

        # Healthy calls use socket exclusively
        self.assertEqual(client.snapshot(), {"source": "socket"})
        self.assertEqual((client.socket_calls, client.subprocess_calls, client.fallback_count), (1, 0, 0))

        # Domain RPC error (non-transport) re-raises without fallback or backoff
        sock_stub.error = HerdrCommandError(["pane.close"], 1, "pane_not_found")
        with self.assertRaises(HerdrCommandError):
            client.close_pane("w1:p9")
        self.assertEqual((client.socket_calls, client.subprocess_calls, client.fallback_count), (2, 0, 0))
        self.assertEqual(sub_stub.calls, [])

        # Transport errors trigger fallback and exact backoff schedule: 1, 2, 4, 8, 16, 30, 30
        sock_stub.error = HerdrTransportError(["session.snapshot"], 1, "refused")
        expected_delays = (1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0)
        for step_idx, delay in enumerate(expected_delays, start=1):
            sock_before = len(sock_stub.calls)
            res = client.snapshot()
            self.assertEqual(res, {"source": "subprocess"})
            self.assertEqual(len(sock_stub.calls), sock_before + 1)
            self.assertEqual(client.fallback_count, step_idx)

            # Call before backoff expires skips socket completely
            now[0] += delay - 0.1
            sock_mid = len(sock_stub.calls)
            self.assertEqual(client.pane_read_visible("w1:p1"), "subprocess")
            self.assertEqual(len(sock_stub.calls), sock_mid)

            # Advance past backoff deadline so next iteration probes socket again
            now[0] += 0.2

        # Once socket recovers, next call succeeds and resets backoff to 1.0s
        sock_stub.error = None
        self.assertEqual(client.snapshot(), {"source": "socket"})
        sock_stub.error = HerdrTransportError(["session.snapshot"], 1, "blip")
        self.assertEqual(client.snapshot(), {"source": "subprocess"})
        now[0] += 1.05
        sock_stub.error = None
        self.assertEqual(client.snapshot(), {"source": "socket"})

    def test_create_herdr_client_precedence_and_cli_transport_propagation(self) -> None:
        self.assertIsInstance(create_herdr_client(self.cfg, env={}), AdaptiveHerdrClient)
        self.assertIsInstance(create_herdr_client(self.cfg, env={"HERDR_HUD_TRANSPORT": "subprocess"}), SubprocessHerdrClient)
        self.assertIsInstance(create_herdr_client(self.cfg, transport="socket", env={"HERDR_HUD_TRANSPORT": "subprocess"}), SocketHerdrClient)
        self.assertIsInstance(create_herdr_client(self.cfg, env={"HERDR_HUD_TRANSPORT": ""}), AdaptiveHerdrClient)

        with self.assertRaises(ValueError):
            create_herdr_client(self.cfg, transport="grpc", env={})
        with self.assertRaises(ValueError):
            create_herdr_client(self.cfg, transport="", env={})

        self.assertEqual(resolve_socket_path("/tmp/a.sock", env={"HERDR_SOCKET_PATH": "/tmp/b.sock"}), Path("/tmp/a.sock"))
        self.assertEqual(resolve_socket_path(None, env={"HERDR_SOCKET_PATH": "/tmp/b.sock"}), Path("/tmp/b.sock"))
        self.assertEqual(resolve_socket_path(None, env={"XDG_CONFIG_HOME": "/tmp/xdg"}), Path("/tmp/xdg/herdr/herdr.sock"))

        # cli.py:main propagates --transport into HERDR_HUD_TRANSPORT
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HERDR_HUD_TRANSPORT", None)
            with (
                contextlib.redirect_stdout(io.StringIO()),
                mock.patch("herdr_hud.cli.apply_sidebar_config", return_value={"status": "unchanged"}),
            ):
                rc = cli_main(["--transport", "subprocess", "setup-sidebar", "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertEqual(os.environ.get("HERDR_HUD_TRANSPORT"), "subprocess")

        # Real SocketHerdrClient transport error on pane_read_* triggers AdaptiveHerdrClient fallback
        with tempfile.TemporaryDirectory(prefix="hs-", dir="/tmp") as tmp:
            sub = _StubPort(tag="sub-fallback")
            sock = SocketHerdrClient(self.cfg, socket_path=Path(tmp) / "missing.sock")
            adaptive = AdaptiveHerdrClient(self.cfg, socket_client=sock, subprocess_client=sub)
            self.assertEqual(adaptive.pane_read_visible("w1:p1"), "sub-fallback")
            self.assertEqual((adaptive.socket_calls, adaptive.subprocess_calls, adaptive.fallback_count), (0, 1, 1))

    def test_event_stream_subscribe_envelopes_wakeup_queue_cap_reconnect_and_close(self) -> None:
        conn_count = [0]
        seen_subs: list[list[dict[str, Any]]] = []
        second_conn_ready = threading.Event()
        release_second = threading.Event()

        def handler(conn: socket.socket, req: dict[str, Any]) -> None:
            conn_count[0] += 1
            attempt = conn_count[0]
            seen_subs.append(req["params"]["subscriptions"])
            ack = json.dumps({"id": req["id"], "result": {"type": "subscription_started"}}) + "\n"
            if attempt == 1:
                # Coalesce ack + global underscore event + per-pane dot event + HUD self-event in one write
                ev1 = json.dumps({"event": "pane_updated", "data": {"type": "pane_updated", "pane": {"pane_id": "w9:hud"}}}) + "\n"
                ev2 = json.dumps({"event": "pane.agent_status_changed", "data": {"pane_id": "w9:p2", "workspace_id": "w9", "agent_status": "idle"}}) + "\n"
                ev3 = json.dumps({"event": "pane.output_matched", "data": {"pane_id": "w9:p3", "matched_line": "429", "read": {"pane_id": "w9:p3", "text": "429"}}}) + "\n"
                conn.sendall((ack + ev1 + ev2 + ev3).encode("utf-8"))
                # Close to force automatic reconnect
                return
            conn.sendall(ack.encode("utf-8"))
            ev_reconnect = json.dumps({"event": "tab_created", "data": {"type": "tab_created", "tab": {"tab_id": "w9:t9"}}}) + "\n"
            conn.sendall(ev_reconnect.encode("utf-8"))
            second_conn_ready.set()
            release_second.wait(timeout=3.0)

        with MockHerdrSocketServer(handler) as srv:
            stream = HerdrEventStream(socket_path=srv.socket_path, backoff_schedule=(0.02, 0.04))
            try:
                self.assertTrue(stream.wait_started(timeout=2.0))
                self.assertEqual(seen_subs[0], list(DEFAULT_SUBSCRIPTIONS))
                self.assertTrue(second_conn_ready.wait(timeout=2.0))
                self.assertGreaterEqual(stream.reconnect_count, 1)

                # Wait briefly for all 4 frames to land in queue
                deadline = time.monotonic() + 1.5
                collected: list[dict[str, Any]] = []
                while len(collected) < 4 and time.monotonic() < deadline:
                    collected.extend(stream.poll_events())
                    if len(collected) < 4:
                        time.sleep(0.02)
                self.assertEqual(
                    [e["event"] for e in collected],
                    ["pane_updated", "pane.agent_status_changed", "pane.output_matched", "tab_created"],
                )
                self.assertEqual(extract_event_pane_id(collected[0]), "w9:hud")
                self.assertEqual(extract_event_pane_id(collected[1]), "w9:p2")
                self.assertEqual(extract_event_pane_id(collected[2]), "w9:p3")
                self.assertEqual(extract_event_pane_id(collected[3]), "")
            finally:
                release_second.set()
                t0 = time.monotonic()
                stream.close()
                self.assertLess(time.monotonic() - t0, 1.0)
                self.assertTrue(stream.closed)

    def test_event_stream_ignore_hud_pane_and_bounded_deque_maxlen(self) -> None:
        release = threading.Event()
        pushed = threading.Event()

        def handler(conn: socket.socket, req: dict[str, Any]) -> None:
            _send_json(conn, {"id": req["id"], "result": {"type": "subscription_started"}})
            # Push 270 HUD-only events -> deque(maxlen=256) caps cleanly and drain_wakeup ignores HUD pane
            payload = "".join(
                json.dumps({"event": "pane_updated", "data": {"type": "pane_updated", "pane": {"pane_id": "w9:hud"}, "seq": i}}) + "\n"
                for i in range(270)
            )
            conn.sendall(payload.encode("utf-8"))
            pushed.set()
            release.wait(timeout=3.0)

        with MockHerdrSocketServer(handler) as srv:
            custom_subs = [{"type": "pane.agent_status_changed", "pane_id": "w9:p2"}]
            with HerdrEventStream(socket_path=srv.socket_path, subscriptions=custom_subs) as stream:
                self.assertTrue(stream.wait_started(timeout=2.0))
                self.assertTrue(pushed.wait(timeout=2.0))
                time.sleep(0.05)
                events = stream.poll_events()
                self.assertEqual(len(events), 256)
                self.assertEqual(events[0]["data"]["seq"], 14)
                self.assertEqual(events[-1]["data"]["seq"], 269)

                # Re-inject HUD-only event and verify drain_wakeup ignores it while waking on worker event
                stream._enqueue_line(json.dumps({"event": "pane_updated", "data": {"pane": {"pane_id": "w9:hud"}}}).encode("utf-8"))
                self.assertFalse(stream.drain_wakeup(ignore_pane_id="w9:hud"))
                stream._enqueue_line(json.dumps({"event": "pane_exited", "data": {"pane_id": "w9:p2"}}).encode("utf-8"))
                self.assertTrue(stream.drain_wakeup(ignore_pane_id="w9:hud"))
            release.set()

    def test_runner_and_watchdog_event_wakeup_and_debounce(self) -> None:
        class _FakeEvents:
            def __init__(self) -> None:
                self.wake_ready = False
                self.calls: list[str] = []

            def drain_wakeup(self, *, ignore_pane_id: str = "") -> bool:
                self.calls.append(ignore_pane_id)
                if self.wake_ready:
                    self.wake_ready = False
                    return True
                return False

        now = [100.0]
        sleeps: list[float] = []

        def fake_sleep(sec: float) -> None:
            sleeps.append(sec)
            now[0] += sec

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            fake_events = _FakeEvents()
            fake_events.wake_ready = True
            runner = HudRunner(
                cfg=self.app_cfg,
                herdr=_StubPort(tag="stub"),
                session_dir=sdir,
                interval_sec=2.0,
                clock=lambda: now[0],
                event_stream=fake_events,
            )
            runner._hud_pane_id = "w9:hud"
            runner._dirty = False
            with mock.patch("herdr_hud.runner.time.sleep", side_effect=fake_sleep):
                runner._wait_for_next_tick(None)
            # Must honor >= 0.25s debounce floor and wake well before 2.0s interval
            self.assertGreaterEqual(now[0] - 100.0, 0.25)
            self.assertLess(now[0] - 100.0, 0.6)
            self.assertTrue(runner._dirty)
            self.assertEqual(fake_events.calls, ["w9:hud"])

            # Runner does NOT create HerdrEventStream for SubprocessHerdrClient or test stubs
            for herdr_impl in (SubprocessHerdrClient(self.cfg), _StubPort(tag="stub")):
                with self.subTest(herdr=type(herdr_impl).__name__):
                    r_no_stream = HudRunner(
                        cfg=self.app_cfg,
                        herdr=herdr_impl,
                        session_dir=sdir,
                        out=io.StringIO(),
                        clock=lambda: 10.0,
                        size_fn=lambda: (80, 5),
                    )
                    r_no_stream._stop = True
                    with (
                        mock.patch("herdr_hud.runner.HerdrEventStream") as stream_cls,
                        mock.patch("herdr_hud.runner.sys.stdin.isatty", return_value=False),
                    ):
                        self.assertEqual(r_no_stream.run_forever(), 0)
                        stream_cls.assert_not_called()

            # Watchdog early-wakeup returns on event without sleeping full 15s interval
            wd_now = [500.0]
            wd_sleeps: list[float] = []

            def wd_sleep(sec: float) -> None:
                wd_sleeps.append(sec)
                wd_now[0] += sec

            wd_events = _FakeEvents()
            wd_events.wake_ready = True
            dog = MarathonWatchdog(
                cfg=self.app_cfg,
                herdr=_StubPort(tag="stub"),
                session_dir=sdir,
                interval_sec=15.0,
                clock=lambda: wd_now[0],
                sleep_fn=wd_sleep,
                event_stream=wd_events,
            )
            dog._hud_pane_id = "w9:hud"
            dog._wait_interval(wd_events)
            self.assertEqual(wd_sleeps, [0.25])
            self.assertEqual(wd_events.calls, ["w9:hud"])


if __name__ == "__main__":
    unittest.main()
