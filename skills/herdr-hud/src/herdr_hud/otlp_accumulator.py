"""Thread-safe FinOps telemetry accumulator with OTLP metrics/traces dedup and PII redaction."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import FinOpsConfig
from .finops_view import (
    compute_token_cost,
    parse_nonneg_num,
    parse_pos_float,
    sanitize_label,
    sanitize_unit_id,
)
from .state import write_json_atomic

_MAX_UNITS = 256
_MAX_HIGH_WATER = 2048
_METRIC_NAMES = frozenset({"claude_code.token.usage", "claude_code.cost.usage", "gen_ai.client.token.usage"})
_TOKEN_TYPE_MAP: Mapping[str, str] = {
    "input": "input", "output": "output",
    "cacheread": "cache_read", "cache_read": "cache_read", "cache": "cache_read",
    "cachecreation": "cache_creation", "cache_creation": "cache_creation",
}


def _dicts(seq: Any) -> Iterator[Mapping[str, Any]]:
    if isinstance(seq, list):
        for item in seq:
            if isinstance(item, Mapping):
                yield item


def _extract_attrs(raw_attrs: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in _dicts(raw_attrs):
        key, val = item.get("key"), item.get("value")
        if isinstance(key, str) and isinstance(val, Mapping):
            for field_name in ("stringValue", "intValue", "doubleValue", "boolValue"):
                if field_name in val:
                    out[key] = val[field_name]
                    break
    return out


def _parse_status_code(span: Mapping[str, Any]) -> int | str:
    status = span.get("status")
    code = status.get("code", 0) if isinstance(status, Mapping) else 0
    if isinstance(code, int) and not isinstance(code, bool):
        return code
    return sanitize_label(code, max_len=32) or 0 if isinstance(code, str) else 0


def _span_duration_ms(span: Mapping[str, Any]) -> float:
    start_ns = parse_nonneg_num(span.get("startTimeUnixNano"))
    end_ns = parse_nonneg_num(span.get("endTimeUnixNano"))
    if start_ns is None or end_ns is None or end_ns < start_ns:
        return 0.0
    return round((end_ns - start_ns) / 1_000_000.0, 3)


def _trace_record(
    now: float, endpoint: str, uid: str, model: str, *, in_tok: int = 0, out_tok: int = 0,
    cr_tok: int = 0, cc_tok: int = 0, cost_usd: float = 0.0, span_name: str = "",
    duration_ms: float = 0.0, status_code: int | str = 0,
) -> dict[str, Any]:
    return {
        "ts": round(now, 3), "endpoint": endpoint, "unit_id": uid, "model": model,
        "input_tokens": in_tok, "output_tokens": out_tok, "cache_read_tokens": cr_tok,
        "cache_creation_tokens": cc_tok, "cost_usd": round(cost_usd, 6), "span_name": span_name,
        "duration_ms": duration_ms, "status_code": status_code,
    }


@dataclass
class _TokenBucket:
    has_data: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    explicit_cost_usd: float = 0.0
    has_explicit_cost: bool = False
    estimated_cost_usd: float = 0.0
    genai_cost_usd: float = 0.0
    model: str = ""

    def cost_usd(self) -> float:
        return (self.explicit_cost_usd if self.has_explicit_cost else self.estimated_cost_usd) + self.genai_cost_usd


@dataclass
class _UnitCounters:
    metrics: _TokenBucket = field(default_factory=_TokenBucket)
    traces: _TokenBucket = field(default_factory=_TokenBucket)


class FinOpsAccumulator:
    """Thread-safe single-writer FinOps aggregator writing finops.json and redacted JSONL traces."""

    def __init__(
        self, *, session_dir: Path, cfg: FinOpsConfig, trace_file: Path | None = None,
        enable_traces: bool = True, budget_usd: float | None = None, clock: Callable[[], float] = time.time,
    ) -> None:
        self._session_dir, self._cfg, self._clock = session_dir, cfg, clock
        self._finops_path = session_dir / cfg.finops_filename
        self._trace_path = (trace_file or (session_dir / cfg.trace_filename)) if enable_traces else None
        self._budget_usd = parse_pos_float(budget_usd) if budget_usd is not None else None
        self._lock = threading.Lock()
        self._units: dict[str, _UnitCounters] = {}
        self._overflow = _UnitCounters()
        self._high_water: dict[tuple[str, str, str, str, str], float] = {}
        self._session_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._session_dir, 0o700)
        except OSError:
            pass

    @property
    def finops_path(self) -> Path:
        return self._finops_path

    @property
    def trace_path(self) -> Path | None:
        return self._trace_path

    def _unit_counters(self, unit_id: str) -> _UnitCounters:
        if unit_id in self._units:
            return self._units[unit_id]
        if len(self._units) < _MAX_UNITS:
            self._units[unit_id] = _UnitCounters()
            return self._units[unit_id]
        return self._overflow

    def _apply_high_water(self, key: tuple[str, str, str, str, str], curr: float) -> float:
        prev = self._high_water.get(key)
        delta = curr if (prev is None or curr < prev) else (curr - prev)
        if key in self._high_water:
            del self._high_water[key]
        elif len(self._high_water) >= _MAX_HIGH_WATER:
            del self._high_water[next(iter(self._high_water))]
        self._high_water[key] = curr
        return delta

    def _append_trace_records(self, records: list[dict[str, Any]]) -> None:
        if self._trace_path is None or not records:
            return
        self._trace_path.parent.mkdir(parents=True, exist_ok=True)
        chunk = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records).encode("utf-8")
        if self._trace_path.is_file():
            try:
                cur_size = self._trace_path.stat().st_size
            except OSError:
                cur_size = 0
            if cur_size > 0 and (cur_size + len(chunk)) > self._cfg.max_trace_bytes:
                os.replace(self._trace_path, self._trace_path.with_name(f"{self._trace_path.name}.1"))
        fd = os.open(self._trace_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "ab") as handle:
            handle.write(chunk)
            handle.flush()

    @staticmethod
    def _summarize_unit(counters: _UnitCounters) -> tuple[dict[str, Any], float, int]:
        use_metrics = counters.metrics.has_data
        b = counters.metrics if use_metrics else counters.traces
        raw_cost = b.cost_usd()
        denom = (
            (b.input_tokens + b.cache_read_tokens + b.cache_creation_tokens)
            if use_metrics
            else max(b.input_tokens, b.cache_read_tokens + b.cache_creation_tokens)
        )
        ratio = (b.cache_read_tokens / denom) if denom > 0 else 0.0
        entry = {
            "cost_usd": round(raw_cost, 6), "input_tokens": b.input_tokens, "output_tokens": b.output_tokens,
            "cache_read_tokens": b.cache_read_tokens, "cache_creation_tokens": b.cache_creation_tokens,
            "cache_hit_ratio": round(min(1.0, ratio), 4), "source": "metrics" if use_metrics else "traces", "model": b.model,
        }
        return entry, raw_cost, denom

    def _build_snapshot_locked(self, now: float) -> dict[str, Any]:
        by_unit: dict[str, dict[str, Any]] = {}
        tot_usd = 0.0
        tot_in = tot_out = tot_cr = tot_cc = tot_denom = 0
        for uid, counters in [*sorted(self._units.items()), ("", self._overflow)]:
            if not (counters.metrics.has_data or counters.traces.has_data):
                continue
            entry, raw_cost, denom = self._summarize_unit(counters)
            if uid:
                by_unit[uid] = entry
            tot_usd += raw_cost
            tot_in += entry["input_tokens"]
            tot_out += entry["output_tokens"]
            tot_cr += entry["cache_read_tokens"]
            tot_cc += entry["cache_creation_tokens"]
            tot_denom += denom
        payload: dict[str, Any] = {
            "schema_version": "1.0", "source": "otlp", "updated_at": round(now, 3),
            "total_usd": round(tot_usd, 6), "total_input_tokens": tot_in, "total_output_tokens": tot_out,
            "total_cache_read_tokens": tot_cr, "total_cache_creation_tokens": tot_cc,
            "cache_hit_ratio": round(min(1.0, tot_cr / tot_denom), 4) if tot_denom > 0 else 0.0,
            "by_unit": by_unit,
        }
        if self._budget_usd is not None:
            payload["budget_usd"] = self._budget_usd
        return payload

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._build_snapshot_locked(self._clock())

    def _ingest_metric_dp(
        self, name: str, dp: Mapping[str, Any], res_attrs: Mapping[str, Any], *, is_cumul: bool, is_hist: bool, now: float,
    ) -> dict[str, Any] | None:
        dp_attrs = _extract_attrs(dp.get("attributes"))
        uid = sanitize_unit_id(res_attrs.get("herdr.unit_id") or dp_attrs.get("herdr.unit_id"))
        model = sanitize_label(
            dp_attrs.get("gen_ai.request.model") or dp_attrs.get("gen_ai.response.model")
            or dp_attrs.get("model") or res_attrs.get("gen_ai.request.model") or res_attrs.get("model")
        )
        raw_val = dp.get("sum") if is_hist else (dp.get("asDouble") if "asDouble" in dp else dp.get("asInt"))
        curr = parse_nonneg_num(raw_val)
        if curr is None:
            return None
        if name == "claude_code.cost.usage":
            token_type = "cost"
        else:
            raw_tt = (
                dp_attrs.get("gen_ai.token.type") if name == "gen_ai.client.token.usage" else dp_attrs.get("token.type")
            ) or dp_attrs.get("token.type") or dp_attrs.get("gen_ai.token.type") or dp_attrs.get("type")
            token_type = _TOKEN_TYPE_MAP.get(str(raw_tt or "").strip().lower(), "")
            if not token_type:
                return None
        delta = self._apply_high_water((name, uid, model, token_type, str(dp.get("startTimeUnixNano", "") or "")), curr) if is_cumul else curr
        b = self._unit_counters(uid).metrics
        b.has_data = True
        if model:
            b.model = model
        toks = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}
        if token_type == "cost":
            b.has_explicit_cost = True
            b.explicit_cost_usd += delta
            cost_usd = delta
        else:
            tok = round(delta)
            toks[token_type] = tok
            setattr(b, f"{token_type}_tokens", getattr(b, f"{token_type}_tokens") + tok)
            cost_usd = compute_token_cost(
                model, input_tokens=toks["input"], output_tokens=toks["output"],
                cache_read_tokens=toks["cache_read"], cache_creation_tokens=toks["cache_creation"], pricing=self._cfg.pricing_per_mtok,
            )
            if name == "gen_ai.client.token.usage":
                b.genai_cost_usd += cost_usd
            else:
                b.estimated_cost_usd += cost_usd
        if delta <= 0:
            return None
        return _trace_record(
            now, "/v1/metrics", uid, model, in_tok=toks["input"], out_tok=toks["output"],
            cr_tok=toks["cache_read"], cc_tok=toks["cache_creation"], cost_usd=cost_usd, span_name=name,
        )

    def _ingest_span(self, span: Mapping[str, Any], res_attrs: Mapping[str, Any], now: float) -> dict[str, Any]:
        attrs = _extract_attrs(span.get("attributes"))
        uid = sanitize_unit_id(res_attrs.get("herdr.unit_id") or attrs.get("herdr.unit_id"))
        model = sanitize_label(
            attrs.get("gen_ai.request.model") or attrs.get("gen_ai.response.model")
            or attrs.get("model") or res_attrs.get("gen_ai.request.model")
        )
        in_tok = round(parse_nonneg_num(attrs.get("gen_ai.usage.input_tokens")) or 0.0)
        out_tok = round(parse_nonneg_num(attrs.get("gen_ai.usage.output_tokens")) or 0.0)
        cr_tok = round(parse_nonneg_num(attrs.get("gen_ai.usage.cache_read.input_tokens")) or 0.0)
        cc_tok = round(parse_nonneg_num(attrs.get("gen_ai.usage.cache_creation.input_tokens")) or 0.0)
        exp_cost = parse_nonneg_num(attrs.get("claude_code.cost.usage"))
        if exp_cost is None:
            exp_cost = parse_nonneg_num(attrs.get("gen_ai.usage.cost"))
        cost_usd = exp_cost if exp_cost is not None else (
            compute_token_cost(
                model, input_tokens=max(0, in_tok - cr_tok - cc_tok), output_tokens=out_tok,
                cache_read_tokens=cr_tok, cache_creation_tokens=cc_tok, pricing=self._cfg.pricing_per_mtok,
            ) if (in_tok or out_tok or cr_tok or cc_tok) else 0.0
        )
        b = self._unit_counters(uid).traces
        if in_tok or out_tok or cr_tok or cc_tok or cost_usd > 0:
            b.has_data = True
            b.input_tokens += in_tok
            b.output_tokens += out_tok
            b.cache_read_tokens += cr_tok
            b.cache_creation_tokens += cc_tok
            b.estimated_cost_usd += cost_usd
            if model:
                b.model = model
        return _trace_record(
            now, "/v1/traces", uid, model, in_tok=in_tok, out_tok=out_tok, cr_tok=cr_tok, cc_tok=cc_tok,
            cost_usd=cost_usd, span_name=sanitize_label(span.get("name")),
            duration_ms=_span_duration_ms(span), status_code=_parse_status_code(span),
        )

    def ingest_metrics(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Ingest an OTLP/HTTP JSON /v1/metrics payload under lock and persist finops.json."""
        now, records = self._clock(), []
        with self._lock:
            for rm in _dicts(payload.get("resourceMetrics")):
                res_attrs = _extract_attrs(rm["resource"].get("attributes")) if isinstance(rm.get("resource"), Mapping) else {}
                for sm in _dicts(rm.get("scopeMetrics")):
                    for metric in _dicts(sm.get("metrics")):
                        name = sanitize_label(metric.get("name"))
                        if name not in _METRIC_NAMES:
                            continue
                        block, is_hist = next(
                            ((metric[k], k == "histogram") for k in ("sum", "histogram", "gauge") if isinstance(metric.get(k), Mapping)),
                            (None, False),
                        )
                        if not isinstance(block, Mapping):
                            continue
                        is_cumul = block.get("aggregationTemporality") in (2, "2", "AGGREGATION_TEMPORALITY_CUMULATIVE")
                        for dp in _dicts(block.get("dataPoints")):
                            if (rec := self._ingest_metric_dp(name, dp, res_attrs, is_cumul=is_cumul, is_hist=is_hist, now=now)) is not None:
                                records.append(rec)
            self._append_trace_records(records)
            snap = self._build_snapshot_locked(now)
            write_json_atomic(self._finops_path, snap)
            return snap

    def ingest_traces(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Ingest an OTLP/HTTP JSON /v1/traces payload with strict PII allowlist redaction."""
        now, records = self._clock(), []
        with self._lock:
            for rs in _dicts(payload.get("resourceSpans")):
                res_attrs = _extract_attrs(rs["resource"].get("attributes")) if isinstance(rs.get("resource"), Mapping) else {}
                for ss in _dicts(rs.get("scopeSpans")):
                    for span in _dicts(ss.get("spans")):
                        records.append(self._ingest_span(span, res_attrs, now))
            self._append_trace_records(records)
            snap = self._build_snapshot_locked(now)
            write_json_atomic(self._finops_path, snap)
            return snap
