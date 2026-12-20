"""Adversarial unit and loopback integration tests for OTLP FinOps collector and FinOps view."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import http.client
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from herdr_hud.ansi import strip_ansi
from herdr_hud.config import HudConfigurationError, default_config_path, load_config
from herdr_hud.finops_view import (
    build_otlp_env,
    evaluate_budget,
    match_model_pricing,
    render_finops_badge,
)
from herdr_hud.otlp_collector import FinOpsAccumulator, OtlpCollectorServer
from herdr_hud.runner import HudRunner
from herdr_hud.telemetry import (
    clear_otlp_metadata,
    read_otlp_endpoint,
    write_otlp_metadata,
)

BIN_PATH = Path(__file__).resolve().parents[1] / "bin" / "herdr-hud"
ALLOWLIST_KEYS = frozenset({
    "ts",
    "endpoint",
    "unit_id",
    "model",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_creation_tokens",
    "cost_usd",
    "span_name",
    "duration_ms",
    "status_code",
})


def _raw_http(port: int, raw_request: bytes) -> tuple[int, bytes]:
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
    status_line = head.splitlines()[0].decode("ascii", errors="replace")
    return int(status_line.split()[1]), body


def _post_json(port: int, path: str, payload: dict[str, Any], headers: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
    try:
        conn.request("POST", path, body=body, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, json.loads(raw.decode("utf-8"))
    finally:
        conn.close()


def _metrics_payload(
    *,
    unit_id: str = "u01",
    metric_name: str = "claude_code.token.usage",
    value: Any = "10000",
    token_type: str = "input",
    model: str = "claude-sonnet-4-5-20250929",
    temporality: Any = 1,
    start_time_nano: str = "1000",
    as_double: bool = False,
    histogram: bool = False,
    token_attr_key: str = "token.type",
) -> dict[str, Any]:
    dp_attrs: list[dict[str, Any]] = []
    if model:
        dp_attrs.append({"key": "gen_ai.request.model" if "gen_ai" in metric_name else "model", "value": {"stringValue": model}})
    if metric_name != "claude_code.cost.usage":
        dp_attrs.append({"key": token_attr_key, "value": {"stringValue": token_type}})
    if histogram:
        dp: dict[str, Any] = {"startTimeUnixNano": start_time_nano, "sum": value, "attributes": dp_attrs}
        metric_body: dict[str, Any] = {"name": metric_name, "histogram": {"aggregationTemporality": temporality, "dataPoints": [dp]}}
    else:
        val_key = "asDouble" if as_double else "asInt"
        dp = {"startTimeUnixNano": start_time_nano, val_key: value, "attributes": dp_attrs}
        metric_body = {"name": metric_name, "sum": {"aggregationTemporality": temporality, "dataPoints": [dp]}}
    return {
        "resourceMetrics": [
            {
                "resource": {"attributes": [{"key": "herdr.unit_id", "value": {"stringValue": unit_id}}]},
                "scopeMetrics": [{"metrics": [metric_body]}],
            }
        ]
    }


def _traces_payload(
    *,
    unit_id: str = "u01",
    model: str = "claude-sonnet-4-5-20250929",
    span_name: str = "chat",
    in_tok: Any = "10000",
    out_tok: Any = "500",
    cr_tok: Any = "8000",
    cc_tok: Any = "1000",
    extra_attrs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    attrs: list[dict[str, Any]] = [
        {"key": "gen_ai.request.model", "value": {"stringValue": model}},
        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": in_tok}},
        {"key": "gen_ai.usage.output_tokens", "value": {"intValue": out_tok}},
        {"key": "gen_ai.usage.cache_read.input_tokens", "value": {"intValue": cr_tok}},
        {"key": "gen_ai.usage.cache_creation.input_tokens", "value": {"intValue": cc_tok}},
        *(extra_attrs or []),
    ]
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "herdr.unit_id", "value": {"stringValue": unit_id}}]},
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "name": span_name,
                                "startTimeUnixNano": "1000000000",
                                "endTimeUnixNano": "1250500000",
                                "status": {"code": 1},
                                "attributes": attrs,
                                "events": [{"name": "gen_ai.content.prompt", "attributes": [{"key": "event.body", "value": {"stringValue": "SECRET_EVENT_BODY"}}]}],
                            }
                        ]
                    }
                ],
            }
        ]
    }


class FinOpsConfigAndViewTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()

    def test_finops_config_defaults_and_fail_closed_validation(self) -> None:
        self.assertEqual(self.cfg.finops.bind_host, "127.0.0.1")
        self.assertEqual(self.cfg.finops.max_payload_bytes, 2_097_152)
        self.assertEqual(self.cfg.finops.finops_filename, "finops.json")
        self.assertEqual(self.cfg.finops.trace_filename, "otel-traces.jsonl")
        self.assertEqual(self.cfg.finops.max_trace_bytes, 10_485_760)
        for key in ("opus", "sonnet", "haiku", "gpt-5", "gemini", "default"):
            self.assertIn(key, self.cfg.finops.pricing_per_mtok)

        base_raw = json.loads(default_config_path().read_text(encoding="utf-8"))
        bad_cases = (
            ("non_loopback_host", {"bind_host": "0.0.0.0"}, "CONFIG_INVALID_HOST"),
            ("localhost_name_host", {"bind_host": "localhost"}, "CONFIG_INVALID_HOST"),
            ("oversized_payload_cap", {"max_payload_bytes": 2_097_153}, "CONFIG_OUT_OF_RANGE"),
            ("path_traversal_filename", {"finops_filename": "../evil.json"}, "CONFIG_INVALID_FILENAME"),
            ("missing_default_pricing", {"pricing_per_mtok": {"opus": {"input": 1, "output": 2, "cache_read": 0, "cache_creation": 0}}}, "CONFIG_INVALID_TYPE"),
            ("negative_rate", {"pricing_per_mtok": {"default": {"input": -1, "output": 2, "cache_read": 0, "cache_creation": 0}}}, "CONFIG_OUT_OF_RANGE"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            for name, patch, expected_code in bad_cases:
                with self.subTest(case=name):
                    mutated = json.loads(json.dumps(base_raw))
                    mutated["finops"].update(patch)
                    cfg_path = Path(tmp) / f"{name}.json"
                    cfg_path.write_text(json.dumps(mutated), encoding="utf-8")
                    with self.assertRaises(HudConfigurationError) as ctx:
                        load_config(cfg_path)
                    self.assertEqual(ctx.exception.code, expected_code)

    def test_build_otlp_env_and_validation(self) -> None:
        env = build_otlp_env("http://127.0.0.1:4318/", "u01")
        self.assertEqual(
            env,
            {
                "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
                "GEMINI_TELEMETRY_ENABLED": "true",
                "GEMINI_TELEMETRY_TARGET": "local",
                "GEMINI_TELEMETRY_OTLP_ENDPOINT": "http://127.0.0.1:4318",
                "GEMINI_TELEMETRY_OTLP_PROTOCOL": "http",
                "GEMINI_TELEMETRY_TRACES_ENABLED": "true",
                "OTEL_METRICS_EXPORTER": "otlp",
                "OTEL_TRACES_EXPORTER": "otlp",
                "OTEL_LOGS_EXPORTER": "none",
                "OTEL_METRIC_EXPORT_INTERVAL": "5000",
                "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
                "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4318",
                "OTEL_RESOURCE_ATTRIBUTES": "herdr.unit_id=u01",
            },
        )
        env_slice = build_otlp_env("http://localhost:4318", "u01", slice_slug="2026-12-20-otlp.v1")
        self.assertEqual(env_slice["OTEL_RESOURCE_ATTRIBUTES"], "herdr.unit_id=u01,herdr.slice=2026-12-20-otlp.v1")
        for bad_ep, bad_uid, bad_slice in (
            ("https://127.0.0.1:4318", "u01", ""),
            ("http://localhost.evil.com:4318", "u01", ""),
            ("http://0.0.0.0:4318", "u01", ""),
            ("http://127.0.0.1:99999", "u01", ""),
            ("http://127.0.0.1:4318", "u01,evil=1", ""),
            ("http://127.0.0.1:4318", "../escape", ""),
            ("http://127.0.0.1:4318", "", ""),
            ("http://127.0.0.1:4318", "u01", "../escape"),
            ("http://127.0.0.1:4318", "u01", "slice,inject=1"),
            ("http://127.0.0.1:4318", "u01", "a" * 65),
        ):
            with self.subTest(endpoint=bad_ep, unit_id=bad_uid, slice=bad_slice), self.assertRaises(ValueError):
                build_otlp_env(bad_ep, bad_uid, slice_slug=bad_slice)

    def test_evaluate_budget_and_render_finops_badge(self) -> None:
        plan = {
            "budgetUsd": 10.0,
            "units": [
                {"id": "u01", "budgetUsd": 3.0},
                {"id": "u02", "budgetUsd": 5.0},
            ],
        }
        fin_ok = {"total_usd": 4.25, "cache_hit_ratio": 0.75, "by_unit": {"u01": {"cost_usd": 2.0}, "u02": {"cost_usd": 2.25}}}
        ev_ok = evaluate_budget(fin_ok, plan, {})
        self.assertFalse(ev_ok["budget_exceeded"])
        self.assertEqual(ev_ok["budget_usd"], 10.0)
        self.assertEqual(ev_ok["breached_units"], [])
        self.assertIn("$4.25/$10.00", strip_ansi(render_finops_badge(fin_ok, plan, {})))
        self.assertIn("75% cache", strip_ansi(render_finops_badge(fin_ok, plan, {})))

        # Unit-only breach
        fin_unit = {"total_usd": 4.0, "cache_hit_ratio": 0.5, "by_unit": {"u01": {"cost_usd": 3.5}}}
        ev_unit = evaluate_budget(fin_unit, plan, {})
        self.assertTrue(ev_unit["budget_exceeded"])
        self.assertFalse(ev_unit["root_exceeded"])
        self.assertEqual(ev_unit["breached_units"][0]["unit_id"], "u01")
        self.assertEqual(strip_ansi(render_finops_badge(fin_unit, plan, {})), "⚠ BUDGET u01 $3.50/$3.00")

        # Plan-level breach + runtime budget_override_usd unpause
        fin_root = {"total_usd": 12.5, "cache_hit_ratio": 0.6, "by_unit": {"u01": {"cost_usd": 2.0}, "u02": {"cost_usd": 4.5}}}
        ev_root = evaluate_budget(fin_root, plan, {})
        self.assertTrue(ev_root["budget_exceeded"])
        self.assertEqual(strip_ansi(render_finops_badge(fin_root, plan, {})), "⚠ BUDGET $12.50/$10.00")

        ev_override = evaluate_budget(fin_root, plan, {"budget_override_usd": 20.0})
        self.assertFalse(ev_override["budget_exceeded"])
        self.assertEqual(ev_override["budget_usd"], 20.0)
        self.assertIn("$12.50/$20.00", strip_ansi(render_finops_badge(fin_root, plan, {"budget_override_usd": 20.0})))

    def test_longest_matching_pricing_substring(self) -> None:
        pricing = {
            "gpt-5": {"input": 2.5, "output": 10.0, "cache_read": 0.25, "cache_creation": 2.5},
            "gpt-5-mini": {"input": 0.5, "output": 2.0, "cache_read": 0.05, "cache_creation": 0.5},
            "default": {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_creation": 3.75},
        }
        self.assertEqual(match_model_pricing("OpenAI/GPT-5-Mini-2026", pricing)["input"], 0.5)
        self.assertEqual(match_model_pricing("gpt-5-codex", pricing)["input"], 2.5)
        self.assertEqual(match_model_pricing("unknown-model", pricing)["input"], 3.0)


class OtlpCollectorSecurityAndMathTest(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()

    def test_rejects_non_loopback_bind_host_and_invalid_params(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            for bad_host in ("0.0.0.0", "::1", "localhost", "192.168.1.5", ""):
                with self.subTest(host=bad_host), self.assertRaises(ValueError):
                    OtlpCollectorServer(session_dir=sdir, cfg=self.cfg.finops, host=bad_host)
            for bad_port in (-1, 65536, True):
                with self.subTest(port=bad_port), self.assertRaises(ValueError):
                    OtlpCollectorServer(session_dir=sdir, cfg=self.cfg.finops, port=bad_port)
            for bad_budget in (0.0, -2.5, float("nan"), float("inf"), True):
                with self.subTest(budget=bad_budget), self.assertRaises(ValueError):
                    OtlpCollectorServer(session_dir=sdir, cfg=self.cfg.finops, budget_usd=bad_budget)

    def test_edge_security_headers_methods_paths_lengths_and_json_constants(self) -> None:
        small_cfg = dataclasses.replace(self.cfg.finops, max_payload_bytes=16384)
        with tempfile.TemporaryDirectory() as tmp, OtlpCollectorServer(session_dir=Path(tmp), cfg=small_cfg) as srv:
            port = srv.port
            self.assertEqual(srv.host, "127.0.0.1")
            self.assertTrue(srv._httpd.daemon_threads)
            self.assertEqual(srv._httpd.request_queue_size, 16)

            # Non-POST methods -> 405
            for method in ("GET", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE"):
                with self.subTest(method=method):
                    status, _ = _raw_http(port, f"{method} /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
                    self.assertEqual(status, 405)

            # Invalid paths -> 404
            for bad_path in ("/", "/v1/logs", "/v1/metrics/", "/v1/metrics?a=1", "/v1/../v1/metrics"):
                with self.subTest(path=bad_path):
                    status, _ = _raw_http(
                        port,
                        f"POST {bad_path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 2\r\n\r\n{{}}".encode(),
                    )
                    self.assertEqual(status, 404)

            # Host header attacks -> 403
            host_cases = (
                ("missing_host", "POST /v1/metrics HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}"),
                ("dup_host", f"POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 2\r\n\r\n{{}}"),
                ("evil_host", "POST /v1/metrics HTTP/1.1\r\nHost: evil.com\r\nContent-Length: 2\r\n\r\n{}"),
                ("localhost_evil_host", "POST /v1/metrics HTTP/1.1\r\nHost: localhost.evil.com\r\nContent-Length: 2\r\n\r\n{}"),
                ("zero_port_host", "POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:0\r\nContent-Length: 2\r\n\r\n{}"),
                ("overflow_port_host", "POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:99999\r\nContent-Length: 2\r\n\r\n{}"),
            )
            for name, req in host_cases:
                with self.subTest(host_case=name):
                    status, _ = _raw_http(port, req.encode())
                    self.assertEqual(status, 403)

            # Origin header attacks -> 403; valid loopback Origin -> 200
            for bad_origin in (
                "Origin: null",
                "Origin: http://localhost.evil.com",
                "Origin: http://127.0.0.1.evil.com:4318",
                "Origin: https://127.0.0.1:4318",
                "Origin: http://127.0.0.1:4318/path",
                f"Origin: http://127.0.0.1:{port}\r\nOrigin: http://evil.com",
            ):
                with self.subTest(origin=bad_origin):
                    req = f"POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{bad_origin}\r\nContent-Length: 2\r\n\r\n{{}}"
                    status, _ = _raw_http(port, req.encode())
                    self.assertEqual(status, 403)

            for good_origin in (f"http://127.0.0.1:{port}", "http://localhost", "http://localhost:3000"):
                with self.subTest(good_origin=good_origin):
                    status, data = _post_json(port, "/v1/metrics", {}, headers={"Origin": good_origin})
                    self.assertEqual(status, 200)
                    self.assertEqual(data, {"partialSuccess": {}})

            # Transfer-Encoding -> 400
            status_te, _ = _raw_http(
                port,
                f"POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{{}}\r\n0\r\n\r\n".encode(),
            )
            self.assertEqual(status_te, 400)

            # Content-Length validation -> 411 & 413
            for cl_case, hdr in (
                ("missing", ""),
                ("negative", "Content-Length: -5\r\n"),
                ("plus", "Content-Length: +2\r\n"),
                ("non_numeric", "Content-Length: abc\r\n"),
                ("duplicate", "Content-Length: 2\r\nContent-Length: 2\r\n"),
            ):
                with self.subTest(cl=cl_case):
                    status, _ = _raw_http(port, f"POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{hdr}\r\n{{}}".encode())
                    self.assertEqual(status, 411)

            status_big, _ = _raw_http(
                port,
                f"POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: {small_cfg.max_payload_bytes + 1}\r\n\r\n".encode(),
            )
            self.assertEqual(status_big, 413)

            # Malformed bodies, NaN/Infinity, non-dict roots, invalid UTF-8 -> 400
            for body_case, raw_body in (
                ("empty", b""),
                ("invalid_utf8", b"\xff\xfe"),
                ("broken_json", b"{not-json"),
                ("nan_const", b'{"a": NaN}'),
                ("inf_const", b'{"a": Infinity}'),
                ("neg_inf_const", b'{"a": -Infinity}'),
                ("array_root", b"[]"),
                ("scalar_root", b"42"),
                ("null_root", b"null"),
            ):
                with self.subTest(body=body_case):
                    req = f"POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: {len(raw_body)}\r\n\r\n".encode() + raw_body
                    status, _ = _raw_http(port, req)
                    self.assertEqual(status, 400)

            # RecursionError during JSON decode -> 400 across all Python versions
            with mock.patch("herdr_hud.otlp_collector.json.loads", side_effect=RecursionError("deep")):
                status_rec, _ = _raw_http(
                    port,
                    f"POST /v1/metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 2\r\n\r\n{{}}".encode(),
                )
                self.assertEqual(status_rec, 400)

            # Concurrency semaphore saturation -> 503 then recovers -> 200
            acquired = [srv._httpd.concurrency_sem.acquire(blocking=False) for _ in range(16)]
            self.assertTrue(all(acquired))
            try:
                status_busy, _ = _post_json(port, "/v1/metrics", {})
                self.assertEqual(status_busy, 503)
            finally:
                for _ in acquired:
                    srv._httpd.concurrency_sem.release()
            status_ok, _ = _post_json(port, "/v1/metrics", {})
            self.assertEqual(status_ok, 200)

    def test_metrics_traces_dedup_cumulative_highwater_pii_redaction_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "session"
            sdir.mkdir()
            state_file = sdir / "state.json"
            state_sentinel = '{"goal":"untouched","watchdog":{"status":"watching"}}\n'
            state_file.write_text(state_sentinel, encoding="utf-8")

            with OtlpCollectorServer(session_dir=sdir, cfg=self.cfg.finops) as srv:
                # Session dir 0o700
                self.assertEqual(stat.S_IMODE(sdir.stat().st_mode), 0o700)

                # 1. Traces arrive FIRST for u01 with inclusive input_tokens=10000, cache_read=8000, cache_creation=1000, output=500
                # Uncached input = max(0, 10000 - 8000 - 1000) = 1000
                # Sonnet rates: (1000*3 + 500*15 + 8000*0.3 + 1000*3.75) / 1e6 = (3000 + 7500 + 2400 + 3750) / 1e6 = 0.01665
                pii_attrs = [
                    {"key": "gen_ai.prompt", "value": {"stringValue": "SUPER_SECRET_PROMPT_DATA"}},
                    {"key": "gen_ai.completion", "value": {"stringValue": "SUPER_SECRET_COMPLETION_DATA"}},
                    {"key": "gen_ai.input.messages", "value": {"stringValue": "SECRET_INPUT_MESSAGES"}},
                    {"key": "gen_ai.output.messages", "value": {"stringValue": "SECRET_OUTPUT_MESSAGES"}},
                    {"key": "event.body", "value": {"stringValue": "SECRET_RAW_EVENT_BODY"}},
                ]
                st, body = _post_json(srv.port, "/v1/traces", _traces_payload(unit_id="\x1b[31mu01\x1b[0m", extra_attrs=pii_attrs))
                self.assertEqual((st, body), (200, {"partialSuccess": {}}))
                fin1 = json.loads((sdir / "finops.json").read_text(encoding="utf-8"))
                self.assertEqual(fin1["by_unit"]["u01"]["source"], "traces")
                self.assertAlmostEqual(fin1["by_unit"]["u01"]["cost_usd"], 0.01665, places=6)
                self.assertAlmostEqual(fin1["by_unit"]["u01"]["cache_hit_ratio"], 0.8, places=4)

                # 2. Metrics arrive for u01 (metrics authoritative -> replaces traces without 2x double count)
                _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u01", metric_name="claude_code.token.usage", value="1000", token_type="input"))
                _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u01", metric_name="claude_code.token.usage", value="8000", token_type="cacheRead"))
                _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u01", metric_name="claude_code.token.usage", value="1000", token_type="cacheCreation"))
                _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u01", metric_name="claude_code.token.usage", value="500", token_type="output"))
                _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u01", metric_name="claude_code.cost.usage", value=0.02, as_double=True))

                # Second trace for u01 AFTER metrics -> must NOT double count u01 metrics
                _post_json(srv.port, "/v1/traces", _traces_payload(unit_id="u01", extra_attrs=pii_attrs))
                fin2 = json.loads((sdir / "finops.json").read_text(encoding="utf-8"))
                self.assertEqual(fin2["by_unit"]["u01"]["source"], "metrics")
                self.assertAlmostEqual(fin2["by_unit"]["u01"]["cost_usd"], 0.02, places=6)
                self.assertEqual(fin2["by_unit"]["u01"]["input_tokens"], 1000)
                self.assertEqual(fin2["by_unit"]["u01"]["cache_read_tokens"], 8000)

                # 3. Trace-only unit u02 coexists cleanly with metrics unit u01
                _post_json(srv.port, "/v1/traces", _traces_payload(unit_id="u02", model="claude-opus-4", in_tok="2000", out_tok="1000", cr_tok="0", cc_tok="0"))
                # Opus: (2000*15 + 1000*75)/1e6 = 0.105
                fin3 = json.loads((sdir / "finops.json").read_text(encoding="utf-8"))
                self.assertEqual(fin3["by_unit"]["u02"]["source"], "traces")
                self.assertAlmostEqual(fin3["by_unit"]["u02"]["cost_usd"], 0.105, places=6)
                self.assertAlmostEqual(fin3["total_usd"], 0.125, places=6)

                # Explicit trace cost & cache > input clamping (uncached input clamped to 0)
                _post_json(
                    srv.port,
                    "/v1/traces",
                    _traces_payload(
                        unit_id="u04",
                        model="claude-haiku-4",
                        in_tok="1000",
                        out_tok="0",
                        cr_tok="2000",
                        cc_tok="500",
                    ),
                )
                # Haiku: uncached=max(0, 1000-2000-500)=0; (2000*0.08 + 500*1.0)/1e6 = 0.00066
                _post_json(
                    srv.port,
                    "/v1/traces",
                    _traces_payload(
                        unit_id="u05",
                        in_tok="1000",
                        out_tok="100",
                        cr_tok="0",
                        cc_tok="0",
                        extra_attrs=[{"key": "gen_ai.usage.cost", "value": {"doubleValue": 0.075}}],
                    ),
                )
                fin_clamp = json.loads((sdir / "finops.json").read_text(encoding="utf-8"))
                self.assertAlmostEqual(fin_clamp["by_unit"]["u04"]["cost_usd"], 0.00066, places=6)
                self.assertAlmostEqual(fin_clamp["by_unit"]["u05"]["cost_usd"], 0.075, places=6)

                # 4. Cumulative temporality + drop reset + gen_ai.client.token.usage histogram
                for val, start_ns in ((1000, "100"), (2500, "100"), (2500, "100"), (400, "100"), (600, "200")):
                    _post_json(
                        srv.port,
                        "/v1/metrics",
                        _metrics_payload(
                            unit_id="u03",
                            metric_name="gen_ai.client.token.usage",
                            value=val,
                            token_type="input",
                            model="gemini-2.5-pro",
                            temporality="AGGREGATION_TEMPORALITY_CUMULATIVE",
                            start_time_nano=start_ns,
                            histogram=True,
                            token_attr_key="gen_ai.token.type",
                        ),
                    )
                # Expected deltas: 1000 + 1500 + 0 + 400 (drop reset) + 600 (new startTime) = 3500
                fin4 = json.loads((sdir / "finops.json").read_text(encoding="utf-8"))
                self.assertEqual(fin4["by_unit"]["u03"]["input_tokens"], 3500)
                self.assertAlmostEqual(fin4["by_unit"]["u03"]["cost_usd"], 3500 * 1.25 / 1_000_000.0, places=6)

                # 5. Negative / bool / invalid values ignored
                _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u03", value=-500))
                _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u03", value=True))
                fin5 = json.loads((sdir / "finops.json").read_text(encoding="utf-8"))
                self.assertEqual(fin5["by_unit"]["u03"]["input_tokens"], 3500)

                # 6. PII redaction & allowlist & 0o600 trace file & untouched state.json
                trace_path = sdir / "otel-traces.jsonl"
                self.assertEqual(stat.S_IMODE(trace_path.stat().st_mode), 0o600)
                raw_traces = trace_path.read_text(encoding="utf-8")
                raw_finops = (sdir / "finops.json").read_text(encoding="utf-8")
                for secret in (
                    "SUPER_SECRET_PROMPT_DATA",
                    "SUPER_SECRET_COMPLETION_DATA",
                    "SECRET_INPUT_MESSAGES",
                    "SECRET_OUTPUT_MESSAGES",
                    "SECRET_RAW_EVENT_BODY",
                    "SECRET_EVENT_BODY",
                ):
                    self.assertNotIn(secret, raw_traces)
                    self.assertNotIn(secret, raw_finops)
                for line in raw_traces.splitlines():
                    self.assertEqual(set(json.loads(line).keys()), ALLOWLIST_KEYS)
                self.assertEqual(state_file.read_text(encoding="utf-8"), state_sentinel)

    def test_cardinality_caps_rotation_and_concurrency(self) -> None:
        tiny_trace_cfg = dataclasses.replace(self.cfg.finops, max_trace_bytes=1024)
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            acc = FinOpsAccumulator(session_dir=sdir, cfg=tiny_trace_cfg)

            # High-water cap at 2048 and unit cap at 256
            for i in range(270):
                acc.ingest_metrics(_metrics_payload(unit_id=f"u{i:03d}", metric_name="claude_code.cost.usage", value=0.01, as_double=True))
            snap = acc.snapshot()
            self.assertEqual(len(snap["by_unit"]), 256)
            self.assertAlmostEqual(snap["total_usd"], 2.70, places=5)

            for i in range(2100):
                acc._apply_high_water(("m", "u000", "sonnet", "input", str(i)), float(i + 1))
            self.assertEqual(len(acc._high_water), 2048)

            # Rotation happened for >1024 bytes JSONL
            rotated = sdir / "otel-traces.jsonl.1"
            self.assertTrue(rotated.is_file())
            self.assertTrue((sdir / "otel-traces.jsonl").is_file())
            self.assertEqual(stat.S_IMODE((sdir / "otel-traces.jsonl").stat().st_mode), 0o600)

            # Sanitization: long model/span capped at 128 chars; invalid unit_id -> unknown
            acc.ingest_traces(_traces_payload(unit_id="../../etc/passwd", model="\x1b[31m" + ("m" * 200), span_name="s\x00" * 150))
            last_rec = json.loads((sdir / "otel-traces.jsonl").read_text(encoding="utf-8").splitlines()[-1])
            self.assertEqual(last_rec["unit_id"], "unknown")
            self.assertEqual(len(last_rec["model"]), 128)
            self.assertEqual(len(last_rec["span_name"]), 128)
            self.assertNotIn("\x1b", last_rec["model"])
            self.assertNotIn("\x00", last_rec["span_name"])

        # Multi-threaded HTTP ingestion produces exact deterministic sum
        with tempfile.TemporaryDirectory() as tmp, OtlpCollectorServer(session_dir=Path(tmp), cfg=self.cfg.finops) as srv:
            def _worker(idx: int) -> int:
                status, _ = _post_json(srv.port, "/v1/metrics", _metrics_payload(unit_id="u01", metric_name="claude_code.cost.usage", value=0.01, as_double=True))
                return status

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                statuses = list(pool.map(_worker, range(40)))
            self.assertTrue(all(s == 200 for s in statuses))
            saved = json.loads((Path(tmp) / "finops.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(saved["total_usd"], 0.40, places=5)

    def test_cli_otlp_runs_outside_herdr_env_flushes_json_and_stops_on_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "otlp-sess"
            env = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
            with subprocess.Popen(
                [sys.executable, str(BIN_PATH), "otlp", "--port", "0", "--session-dir", str(sdir), "--budget-usd", "5.0", "--no-traces"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            ) as proc:
                try:
                    assert proc.stdout is not None
                    first_line = proc.stdout.readline()
                    self.assertTrue(first_line.strip(), msg="Expected flushed startup JSON line")
                    info = json.loads(first_line)
                    self.assertTrue(info["ok"])
                    self.assertEqual(info["host"], "127.0.0.1")
                    self.assertGreater(info["port"], 0)
                    self.assertIsNone(info["trace_file"])

                    st, body = _post_json(info["port"], "/v1/metrics", _metrics_payload(unit_id="u01", metric_name="claude_code.cost.usage", value=1.25, as_double=True))
                    self.assertEqual((st, body), (200, {"partialSuccess": {}}))
                    saved = json.loads((sdir / "finops.json").read_text(encoding="utf-8"))
                    self.assertAlmostEqual(saved["total_usd"], 1.25, places=5)
                    self.assertEqual(saved["budget_usd"], 5.0)
                    self.assertFalse((sdir / "otel-traces.jsonl").exists())
                finally:
                    proc.send_signal(signal.SIGTERM)
                    ret = proc.wait(timeout=5)
            self.assertEqual(ret, 0)

    def test_runner_reads_finops_json_into_snapshot_without_mutating_state_json(self) -> None:
        class _StubHerdr:
            def snapshot(self) -> dict[str, object]:
                return {"workspaces": [], "tabs": [], "panes": [], "agents": []}

            def pane_process_info(self, _pid: str) -> dict[str, object]:
                return {}

            def pane_read_detection(self, _pid: str, lines: int = 15) -> str:
                return ""

            def report_workspace_metadata(self, _ws: str, **_kw: object) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            state_raw = '{"goal":"FinOps Demo"}\n'
            (sdir / "session.json").write_text(
                json.dumps({"workspace_id": "", "lead_pane_id": "", "hud_pane_id": "", "started_at": 0.0}),
                encoding="utf-8",
            )
            (sdir / "state.json").write_text(state_raw, encoding="utf-8")
            (sdir / "finops.json").write_text(
                json.dumps({"total_usd": 2.34, "cache_hit_ratio": 0.65, "by_unit": {"u01": {"cost_usd": 2.34}}}),
                encoding="utf-8",
            )
            runner = HudRunner(cfg=self.cfg, herdr=_StubHerdr(), session_dir=sdir, clock=lambda: 10.0, size_fn=lambda: (80, 5))
            runner.render_once(0)
            snap = json.loads((sdir / "snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(snap["finops"]["total_usd"], 2.34)
            self.assertEqual((sdir / "state.json").read_text(encoding="utf-8"), state_raw)

    def test_cross_provider_failover_claude_to_genai_accumulates_spend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            acc = FinOpsAccumulator(session_dir=sdir, cfg=self.cfg.finops)

            # 1. Unit u01 starts on Claude: token estimate ($0.03) superseded by explicit cost ($0.05)
            acc.ingest_metrics(
                _metrics_payload(
                    unit_id="u01",
                    metric_name="claude_code.token.usage",
                    value="10000",
                    token_type="input",
                    model="claude-sonnet-4-5-20250929",
                )
            )
            snap_est = acc.snapshot()
            self.assertAlmostEqual(snap_est["by_unit"]["u01"]["cost_usd"], 0.03, places=6)

            acc.ingest_metrics(
                _metrics_payload(
                    unit_id="u01",
                    metric_name="claude_code.cost.usage",
                    value=0.05,
                    as_double=True,
                )
            )
            snap_claude = acc.snapshot()
            self.assertAlmostEqual(snap_claude["by_unit"]["u01"]["cost_usd"], 0.05, places=6)

            # 2. u01 fails over under the same herdr.unit_id to Gemini exporting gen_ai.client.token.usage
            # Gemini rates: input $1.25/MTok (100k = $0.125), output $5.00/MTok (10k = $0.05) -> +$0.175
            acc.ingest_metrics(
                _metrics_payload(
                    unit_id="u01",
                    metric_name="gen_ai.client.token.usage",
                    value=100_000,
                    token_type="input",
                    model="gemini-2.5-pro",
                    histogram=True,
                    token_attr_key="gen_ai.token.type",
                )
            )
            acc.ingest_metrics(
                _metrics_payload(
                    unit_id="u01",
                    metric_name="gen_ai.client.token.usage",
                    value=10_000,
                    token_type="output",
                    model="gemini-2.5-pro",
                    histogram=True,
                    token_attr_key="gen_ai.token.type",
                )
            )
            snap_failover = acc.snapshot()
            self.assertAlmostEqual(snap_failover["by_unit"]["u01"]["cost_usd"], 0.225, places=6)
            self.assertAlmostEqual(snap_failover["total_usd"], 0.225, places=6)

            # 3. Reverse direction on u02: GenAI ($0.125) -> Claude token ($0.03) -> Claude explicit ($0.04)
            acc.ingest_metrics(
                _metrics_payload(
                    unit_id="u02",
                    metric_name="gen_ai.client.token.usage",
                    value=100_000,
                    token_type="input",
                    model="gemini-2.5-pro",
                    histogram=True,
                    token_attr_key="gen_ai.token.type",
                )
            )
            acc.ingest_metrics(
                _metrics_payload(
                    unit_id="u02",
                    metric_name="claude_code.token.usage",
                    value="10000",
                    token_type="input",
                    model="claude-sonnet-4-5-20250929",
                )
            )
            self.assertAlmostEqual(acc.snapshot()["by_unit"]["u02"]["cost_usd"], 0.155, places=6)

            acc.ingest_metrics(
                _metrics_payload(
                    unit_id="u02",
                    metric_name="claude_code.cost.usage",
                    value=0.04,
                    as_double=True,
                )
            )
            snap_both = acc.snapshot()
            self.assertAlmostEqual(snap_both["by_unit"]["u02"]["cost_usd"], 0.165, places=6)
            self.assertAlmostEqual(snap_both["total_usd"], 0.39, places=6)

    def test_multi_harness_metrics_by_slice_rollups_and_otlp_metadata_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            acc = FinOpsAccumulator(session_dir=sdir, cfg=self.cfg.finops)
            # Gemini CLI metric with thought & tool token types + herdr.slice
            gem_payload = _metrics_payload(
                unit_id="u01", metric_name="gemini_cli.token.usage", value=20_000,
                token_type="thought", model="gemini-2.5-pro",
            )
            gem_payload["resourceMetrics"][0]["resource"]["attributes"].append(
                {"key": "herdr.slice", "value": {"stringValue": "slice-a"}}
            )
            acc.ingest_metrics(gem_payload)
            # Codex metric with token_type=cached_input and reasoning + herdr.slice
            codex_payload = _metrics_payload(
                unit_id="u02", metric_name="codex.turn.v2.token_usage", value=30_000,
                token_type="cached_input", model="gpt-5-codex", token_attr_key="token_type",
            )
            codex_payload["resourceMetrics"][0]["resource"]["attributes"].append(
                {"key": "herdr.slice", "value": {"stringValue": "slice-b"}}
            )
            acc.ingest_metrics(codex_payload)
            snap = acc.snapshot()
            self.assertEqual(snap["total_tokens"], 50_000)
            self.assertEqual(snap["by_unit"]["u01"]["output_tokens"], 20_000)
            self.assertEqual(snap["by_unit"]["u01"]["total_tokens"], 20_000)
            self.assertEqual(snap["by_unit"]["u01"]["slice_id"], "slice-a")
            self.assertEqual(snap["by_unit"]["u02"]["cache_read_tokens"], 30_000)
            self.assertEqual(snap["by_slice"]["slice-a"]["total_tokens"], 20_000)
            self.assertEqual(snap["by_slice"]["slice-a"]["units"], ["u01"])
            self.assertEqual(snap["by_slice"]["slice-b"]["total_tokens"], 30_000)

            # otlp.json lifecycle: port field, live pid, PermissionError=alive, dead pid=stale, non-clobber on close
            write_otlp_metadata(sdir, "http://127.0.0.1:45001", pid=os.getpid(), started_at=100.0)
            meta = json.loads((sdir / "otlp.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["port"], 45001)
            self.assertEqual(read_otlp_endpoint(sdir), "http://127.0.0.1:45001")
            write_otlp_metadata(sdir, "http://127.0.0.1", pid=os.getpid(), started_at=100.0)
            self.assertEqual(json.loads((sdir / "otlp.json").read_text(encoding="utf-8"))["port"], 80)
            write_otlp_metadata(sdir, "http://127.0.0.1:45001", pid=os.getpid(), started_at=100.0)
            with mock.patch("herdr_hud.telemetry.os.kill", side_effect=PermissionError("eperm")):
                self.assertEqual(read_otlp_endpoint(sdir), "http://127.0.0.1:45001")
            with mock.patch("herdr_hud.telemetry.os.kill", side_effect=ProcessLookupError("esrch")):
                self.assertEqual(read_otlp_endpoint(sdir), "")
            # Closing a different collector must NOT clobber current otlp.json
            clear_otlp_metadata(sdir, endpoint="http://127.0.0.1:49999", pid=os.getpid())
            self.assertTrue((sdir / "otlp.json").is_file())
            clear_otlp_metadata(sdir, endpoint="http://127.0.0.1:45001", pid=os.getpid())
            self.assertFalse((sdir / "otlp.json").exists())

    def test_multi_slice_same_unit_id_preserves_both_slices_and_trace_only_slice2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            acc = FinOpsAccumulator(session_dir=Path(tmp), cfg=self.cfg.finops)
            # Slice 1: u01 reports metrics (10k input tokens + $0.05 explicit cost)
            s1_tok = _metrics_payload(unit_id="u01", metric_name="claude_code.token.usage", value="10000", token_type="input")
            s1_tok["resourceMetrics"][0]["resource"]["attributes"].append({"key": "herdr.slice", "value": {"stringValue": "slice-1"}})
            s1_cost = _metrics_payload(unit_id="u01", metric_name="claude_code.cost.usage", value=0.05, as_double=True)
            s1_cost["resourceMetrics"][0]["resource"]["attributes"].append({"key": "herdr.slice", "value": {"stringValue": "slice-1"}})
            acc.ingest_metrics(s1_tok)
            acc.ingest_metrics(s1_cost)

            # Slice 2: same unit_id u01 reports ONLY traces (2000 input, 500 output -> must NOT be blacked out by slice-1 metrics)
            s2_trace = _traces_payload(unit_id="u01", model="claude-sonnet-4-5-20250929", in_tok="2000", out_tok="500", cr_tok="0", cc_tok="0")
            s2_trace["resourceSpans"][0]["resource"]["attributes"].append({"key": "herdr.slice", "value": {"stringValue": "slice-2"}})
            acc.ingest_traces(s2_trace)

            snap = acc.snapshot()
            self.assertIn("slice-1", snap["by_slice"])
            self.assertIn("slice-2", snap["by_slice"])
            self.assertEqual(snap["by_slice"]["slice-1"]["total_tokens"], 10_000)
            self.assertAlmostEqual(snap["by_slice"]["slice-1"]["cost_usd"], 0.05, places=6)
            self.assertEqual(snap["by_slice"]["slice-2"]["total_tokens"], 2_500)
            self.assertEqual(snap["total_tokens"], 12_500)
            # by_unit['u01'] projects active/latest slice (slice-2) only
            self.assertEqual(snap["by_unit"]["u01"]["slice_id"], "slice-2")
            self.assertEqual(snap["by_unit"]["u01"]["source"], "traces")
            self.assertEqual(snap["by_unit"]["u01"]["total_tokens"], 2_500)

    def test_runner_embedded_otlp_autostart_no_otlp_and_frozen_ended_at(self) -> None:
        class _StopAfterOneTickHerdr:
            def __init__(self, runner_ref: list[HudRunner]) -> None:
                self._ref = runner_ref

            def snapshot(self) -> dict[str, object]:
                self._ref[0]._stop = True
                return {"workspaces": [], "tabs": [], "panes": [], "agents": []}

            def pane_process_info(self, _pid: str) -> dict[str, object]:
                return {}

            def pane_read_detection(self, _pid: str, lines: int = 15) -> str:
                return "◯ general-purpose  Scan  1m00s · ↓ 999.9k tokens\n"

            def report_workspace_metadata(self, _ws: str, **_kw: object) -> None:
                pass

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            (sdir / "session.json").write_text(
                json.dumps({"workspace_id": "", "lead_pane_id": "w1:p1", "hud_pane_id": "", "started_at": 100.0}),
                encoding="utf-8",
            )
            (sdir / "state.json").write_text(json.dumps({"goal": "OTLP Auto", "ended_at": 145.0}), encoding="utf-8")
            ref: list[HudRunner] = []
            out = mock.MagicMock()
            runner = HudRunner(
                cfg=self.cfg, herdr=_StopAfterOneTickHerdr(ref), session_dir=sdir,
                out=out, clock=lambda: 9999.0, size_fn=lambda: (120, 4),
            )
            ref.append(runner)
            with mock.patch("herdr_hud.runner.sys.stdin.isatty", return_value=False):
                self.assertEqual(runner.run_forever(), 0)
            snap = json.loads((sdir / "snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(snap["elapsed_sec"], 45)
            self.assertTrue(str(snap["otlp_endpoint"]).startswith("http://127.0.0.1:"))
            self.assertTrue(snap["usage_summary"]["otlp_active"])
            # After run_forever closes, otlp.json is cleaned up
            self.assertFalse((sdir / "otlp.json").exists())
            # Pulse bar & fallback header use OTLP usage_summary, NEVER screen-scraped 999.9k detection tokens
            rendered_lines = strip_ansi("".join(call.args[0] for call in out.write.call_args_list)).splitlines()
            pulse_line = next(line for line in rendered_lines if "OTLP Auto" in line)
            self.assertIn("OTLP 0 tok", pulse_line)
            self.assertNotIn("999.9k", pulse_line)

            # --no-otlp (enable_otlp=False) skips embedded collector
            ref2: list[HudRunner] = []
            runner2 = HudRunner(
                cfg=self.cfg, herdr=_StopAfterOneTickHerdr(ref2), session_dir=sdir,
                out=mock.MagicMock(), clock=lambda: 9999.0, size_fn=lambda: (120, 4), enable_otlp=False,
            )
            ref2.append(runner2)
            with mock.patch("herdr_hud.runner.sys.stdin.isatty", return_value=False):
                self.assertEqual(runner2.run_forever(), 0)
            snap2 = json.loads((sdir / "snapshot.json").read_text(encoding="utf-8"))
            self.assertIsNone(snap2["otlp_endpoint"])

    def test_cli_otlp_env_json_shell_errors_and_injection_rejection(self) -> None:
        env_clean = {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp)
            write_otlp_metadata(sdir, "http://127.0.0.1:43188", pid=os.getpid(), started_at=100.0)
            p_json = subprocess.run(
                [sys.executable, str(BIN_PATH), "otlp-env", "--unit", "u01", "--slice", "s-1", "--session-dir", str(sdir)],
                capture_output=True, text=True, env=env_clean, timeout=10, check=False,
            )
            self.assertEqual(p_json.returncode, 0, msg=p_json.stderr)
            parsed = json.loads(p_json.stdout)
            self.assertTrue(parsed["ok"])
            self.assertEqual(parsed["env"]["OTEL_RESOURCE_ATTRIBUTES"], "herdr.unit_id=u01,herdr.slice=s-1")

            p_sh = subprocess.run(
                [sys.executable, str(BIN_PATH), "otlp-env", "--unit", "u01", "--slice", "s-1", "--endpoint", "http://127.0.0.1:43188", "--format", "shell"],
                capture_output=True, text=True, env=env_clean, timeout=10, check=False,
            )
            self.assertEqual(p_sh.returncode, 0, msg=p_sh.stderr)
            self.assertTrue(p_sh.stdout.strip().startswith("export "))
            self.assertEqual(len(p_sh.stdout.strip().splitlines()), 1)
            self.assertIn("GEMINI_TELEMETRY_ENABLED=true", p_sh.stdout)

            # Missing endpoint in --format shell writes error to stderr, empty stdout
            p_err = subprocess.run(
                [sys.executable, str(BIN_PATH), "otlp-env", "--unit", "u01", "--session-dir", str(sdir / "empty"), "--format", "shell"],
                capture_output=True, text=True, env=env_clean, timeout=10, check=False,
            )
            self.assertEqual(p_err.returncode, 1)
            self.assertEqual(p_err.stdout.strip(), "")
            self.assertIn("No active OTLP", p_err.stderr)

            # Injection attempt in --slice rejected
            p_inj = subprocess.run(
                [sys.executable, str(BIN_PATH), "otlp-env", "--unit", "u01", "--slice", "x,evil=1", "--endpoint", "http://127.0.0.1:43188", "--format", "shell"],
                capture_output=True, text=True, env=env_clean, timeout=10, check=False,
            )
            self.assertEqual(p_inj.returncode, 1)
            self.assertEqual(p_inj.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
