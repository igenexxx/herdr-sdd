"""Unified OTLP metadata, FinOps usage summaries, and frozen execution clocks."""

from __future__ import annotations

import math
import os
import re
import shlex
from collections.abc import Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .ansi import strip_ansi
from .state import read_json_file, write_json_atomic

OTLP_META_FILENAME = "otlp.json"

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_LOOPBACK_EP_RE = re.compile(r"^http://(?:127\.0\.0\.1|localhost)(?::([0-9]{1,5}))?\Z", re.ASCII)
_SLICE_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}\Z", re.ASCII)
_ENV_KEY_RE = re.compile(r"^[A-Z0-9_]+\Z", re.ASCII)
_ACTIVE_PANE_STATUSES = frozenset({"working", "running", "blocked"})
_CONTINUOUS_ACTIVE = frozenset({"working", "running"})
_TERMINAL_UNIT_STATUSES = frozenset({"done", "merged", "failed", "skipped"})
_ACTIVE_UNIT_STATUSES = frozenset({"running", "review", "briefed", "blocked"})


def _nonneg_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    val = float(raw)
    return val if (math.isfinite(val) and val >= 0.0) else None


def _nonneg_int(raw: Any) -> int:
    val = _nonneg_float(raw)
    return round(val) if val is not None else 0


def _bucket_total_tokens(entry: Mapping[str, Any]) -> int:
    explicit = _nonneg_int(entry.get("total_tokens"))
    return explicit if explicit > 0 else sum(_nonneg_int(entry.get(k)) for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens"))


def is_valid_loopback_endpoint(endpoint: str) -> str:
    """Validate an HTTP loopback endpoint (127.0.0.1 or localhost) and strip trailing slashes."""
    if not isinstance(endpoint, str):
        raise TypeError(f"OTLP endpoint must be a string, got {type(endpoint).__name__}")
    clean = endpoint.strip().rstrip("/")
    match = _LOOPBACK_EP_RE.fullmatch(clean)
    if not match or (match.group(1) is not None and not (1 <= int(match.group(1)) <= 65535)):
        raise ValueError(f"OTLP endpoint must target loopback http://127.0.0.1 or localhost, got {endpoint!r}")
    return clean


def sanitize_slice_slug(raw: Any) -> str:
    """Strip ANSI/control chars and return a valid ASCII slice slug or '' if invalid."""
    if not isinstance(raw, str):
        return ""
    cleaned = _CTRL_RE.sub("", strip_ansi(raw)).strip()
    return cleaned if (cleaned and ".." not in cleaned and _SLICE_SLUG_RE.fullmatch(cleaned)) else ""


def validate_slice_slug(raw: str) -> str:
    """Validate an optional slice slug strictly, raising ValueError on invalid non-empty values."""
    if not isinstance(raw, str):
        raise TypeError(f"slice_slug must be a string, got {type(raw).__name__}")
    cleaned = raw.strip()
    if not cleaned:
        return ""
    if ".." in cleaned or not _SLICE_SLUG_RE.fullmatch(cleaned):
        raise ValueError(f"slice_slug must match ^[A-Za-z0-9_.-]{{1,64}}$ without '..', got {raw!r}")
    return cleaned


def write_otlp_metadata(session_dir: Path, endpoint: str, *, pid: int, started_at: float) -> Path:
    """Atomically write live collector metadata to <session_dir>/otlp.json."""
    clean_ep = is_valid_loopback_endpoint(endpoint)
    match = _LOOPBACK_EP_RE.fullmatch(clean_ep)
    port = int(match.group(1)) if (match and match.group(1)) else 80
    meta_path = session_dir / OTLP_META_FILENAME
    write_json_atomic(meta_path, {"endpoint": clean_ep, "port": port, "pid": int(pid), "started_at": round(float(started_at), 3)})
    return meta_path


def _pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def read_otlp_endpoint(session_dir: Path | str | None, session: Mapping[str, Any] | None = None) -> str:
    """Resolve live loopback OTLP endpoint from <session_dir>/otlp.json or session.json fallback."""
    if session_dir:
        meta = read_json_file(Path(session_dir) / OTLP_META_FILENAME)
        raw_ep, pid = meta.get("endpoint"), meta.get("pid")
        alive = True if pid is None else (isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and _pid_is_alive(pid))
        if alive and isinstance(raw_ep, str) and raw_ep.strip():
            try:
                return is_valid_loopback_endpoint(raw_ep)
            except ValueError:
                pass
    if isinstance(session, Mapping) and isinstance(session.get("otlp_endpoint"), str):
        try:
            return is_valid_loopback_endpoint(session["otlp_endpoint"])
        except ValueError:
            return ""
    return ""


def clear_otlp_metadata(session_dir: Path, *, endpoint: str, pid: int) -> None:
    """Remove <session_dir>/otlp.json only if it still points to this exact collector instance."""
    meta_path = session_dir / OTLP_META_FILENAME
    meta = read_json_file(meta_path)
    meta_pid = meta.get("pid")
    if meta.get("endpoint") == endpoint and isinstance(meta_pid, int) and not isinstance(meta_pid, bool) and meta_pid == pid:
        meta_path.unlink(missing_ok=True)


def format_otlp_env_shell(env: Mapping[str, str]) -> str:
    """Format an OTLP env mapping as a single POSIX-safe 'export KEY=VAL ...' line."""
    parts: list[str] = []
    for key in sorted(env):
        if not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key) or not isinstance(env[key], str):
            raise ValueError(f"Invalid shell env entry: {key!r}")
        parts.append(f"{key}={shlex.quote(env[key])}")
    return f"export {' '.join(parts)}" if parts else ""


def parse_iso_epoch(raw: Any) -> float | None:
    """Parse finite numeric epoch seconds or ISO-8601 UTC timestamp string."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    if isinstance(raw, str) and (text := raw.strip()):
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).timestamp()
    return None


def compute_session_elapsed_sec(session: Mapping[str, Any], state: Mapping[str, Any], now: float) -> int:
    """Return frozen elapsed seconds when ended_at is set, otherwise live elapsed seconds."""
    started = parse_iso_epoch(session.get("started_at"))
    ended = parse_iso_epoch(state.get("ended_at"))
    if ended is None:
        ended = parse_iso_epoch(session.get("ended_at"))
    return max(0, int((now if ended is None else ended) - (now if started is None else started)))


def compute_unit_duration_sec(unit: Mapping[str, Any], now: float) -> tuple[int | None, bool]:
    """Return (duration_sec, is_frozen) for an SDD unit without ticking terminal units."""
    status = str(unit.get("status", "")).strip().lower()
    if status in _TERMINAL_UNIT_STATUSES:
        for key in ("durationSec", "duration_sec"):
            if (dur := _nonneg_float(unit.get(key))) is not None:
                return int(dur), True
        start, end = parse_iso_epoch(unit.get("startedAt") or unit.get("started_at")), parse_iso_epoch(unit.get("endedAt") or unit.get("ended_at"))
        return (max(0, int(end - start)), True) if (start is not None and end is not None) else (None, True)
    if status in _ACTIVE_UNIT_STATUSES:
        start = parse_iso_epoch(unit.get("startedAt") or unit.get("started_at"))
        return (max(0, int(now - start)), False) if start is not None else (None, False)
    return None, False


def format_compact_tokens(total: float) -> str:
    """Format a positive token count compactly (e.g. 850, 154.2k, 1.4M) or '' for <= 0."""
    val = _nonneg_float(total)
    if val is None or val <= 0.0:
        return ""
    return f"{val / 1_000_000.0:.1f}M" if val >= 1_000_000.0 else (f"{val / 1_000.0:.1f}k" if val >= 1_000.0 else str(round(val)))


def summarize_finops_usage(
    finops: Mapping[str, Any] | None, *, active_slice: str = "", otlp_endpoint: str = "",
) -> dict[str, Any]:
    """Normalize session, slice, and per-unit FinOps token/USD usage from finops.json."""
    fin = finops if isinstance(finops, Mapping) else {}
    tot_in, tot_out = _nonneg_int(fin.get("total_input_tokens")), _nonneg_int(fin.get("total_output_tokens"))
    tot_cr, tot_cc = _nonneg_int(fin.get("total_cache_read_tokens")), _nonneg_int(fin.get("total_cache_creation_tokens"))
    explicit = _nonneg_int(fin.get("total_tokens"))
    total_tokens = explicit if explicit > 0 else (tot_in + tot_out + tot_cr + tot_cc)
    total_usd = round(_nonneg_float(fin.get("total_usd")) or 0.0, 6)
    cache_hit_ratio = round(min(1.0, _nonneg_float(fin.get("cache_hit_ratio")) or 0.0), 4)
    raw_units = fin.get("by_unit") if isinstance(fin.get("by_unit"), Mapping) else {}
    by_unit = {str(u): {**dict(e), "total_tokens": _bucket_total_tokens(e)} for u, e in raw_units.items() if isinstance(e, Mapping)}
    raw_slices = fin.get("by_slice") if isinstance(fin.get("by_slice"), Mapping) else {}
    by_slice = {
        str(s): {
            **dict(e), "total_tokens": _bucket_total_tokens(e), "cost_usd": round(_nonneg_float(e.get("cost_usd")) or 0.0, 6),
            "units": [str(u) for u in e.get("units", []) if isinstance(u, str)] if isinstance(e.get("units"), list) else [],
        }
        for s, e in raw_slices.items() if isinstance(e, Mapping)
    }
    clean_slice = sanitize_slice_slug(active_slice)
    active_summary = (
        {"slug": clean_slice, "total_tokens": by_slice[clean_slice]["total_tokens"], "cost_usd": by_slice[clean_slice]["cost_usd"]}
        if (clean_slice and clean_slice in by_slice) else None
    )
    return {
        "total_input_tokens": tot_in, "total_output_tokens": tot_out,
        "total_cache_read_tokens": tot_cr, "total_cache_creation_tokens": tot_cc,
        "total_tokens": total_tokens, "total_usd": total_usd, "cache_hit_ratio": cache_hit_ratio,
        "by_unit": by_unit, "by_slice": by_slice, "active_slice": active_summary,
        "otlp_active": bool(otlp_endpoint), "has_data": bool(total_tokens > 0 or total_usd > 0.0),
    }


def format_pulse_usage_label(usage: Mapping[str, Any]) -> str:
    """Format aggregated session/slice OTLP usage for the Layer 1 Pulse Bar."""
    if usage.get("has_data"):
        total_tokens, usd = _nonneg_int(usage.get("total_tokens")), _nonneg_float(usage.get("total_usd")) or 0.0
        tot_tok, usd_part = format_compact_tokens(total_tokens), (f" · ${usd:.2f}" if usd > 0.0 else "")
        sl = usage.get("active_slice")
        if isinstance(sl, Mapping) and 0 < (sl_tok := _nonneg_int(sl.get("total_tokens"))) < total_tokens:
            return f"slice {format_compact_tokens(sl_tok)} · Σ {tot_tok} tok{usd_part}"
        return f"Σ {tot_tok} tok{usd_part}" if tot_tok else f"Σ ${usd:.2f}"
    return "OTLP 0 tok" if usage.get("otlp_active") else ""


def format_unit_finops_badge(finops: Mapping[str, Any] | None, unit_id: str) -> str:
    """Format compact per-unit token/USD badge (e.g. '42.1k/$0.18') from finops.json."""
    by_unit = finops.get("by_unit") if isinstance(finops, Mapping) else None
    entry = by_unit.get(unit_id) if (unit_id and isinstance(by_unit, Mapping)) else None
    if not isinstance(entry, Mapping):
        return ""
    tok, cost = format_compact_tokens(_bucket_total_tokens(entry)), _nonneg_float(entry.get("cost_usd")) or 0.0
    return f"{tok}/${cost:.2f}" if (tok and cost > 0.0) else (tok or (f"${cost:.2f}" if cost > 0.0 else ""))


def resolve_active_slice(state: Mapping[str, Any], *, project_dir: str = "", plan_path: str = "") -> str:
    """Resolve current SDD slice slug from HUD state, plan.json, or .orchestrator/state.json."""
    for key in ("changeSlug", "slice_slug"):
        if slug := sanitize_slice_slug(state.get(key)):
            return slug
    root = Path(project_dir) if project_dir else None
    if plan_path.strip():
        cand = Path(plan_path.strip()).expanduser()
        cand = cand if (cand.is_absolute() or root is None) else (root / cand)
        if slug := sanitize_slice_slug(read_json_file(cand).get("changeSlug")):
            return slug
    if root is not None and (slug := sanitize_slice_slug(read_json_file(root / ".orchestrator" / "state.json").get("changeSlug"))):
        return slug
    return ""


class ExecutionClockTracker:
    """Tracks per-pane active execution time and freezes the elapsed clock on completion."""

    def __init__(self) -> None:
        self._seen: dict[str, tuple[str, float | None, int | None]] = {}

    def elapsed_for(self, pane_id: str, status: str, now: float) -> int:
        prev = self._seen.get(pane_id)
        is_active = status in _ACTIVE_PANE_STATUSES
        if prev is None:
            self._seen[pane_id] = (status, now, None) if is_active else (status, None, 0)
            return 0
        prev_status, started_at, frozen = prev
        was_active = prev_status in _ACTIVE_PANE_STATUSES
        if is_active:
            continuous = status == prev_status or (status in _CONTINUOUS_ACTIVE and prev_status in _CONTINUOUS_ACTIVE)
            if was_active and started_at is not None and continuous:
                self._seen[pane_id] = (status, started_at, None)
                return max(0, int(now - started_at))
            self._seen[pane_id] = (status, now, None)
            return 0
        dur = max(0, int(now - started_at)) if (was_active and started_at is not None) else (frozen or 0)
        self._seen[pane_id] = (status, None, dur)
        return dur


def iter_otlp_dicts(seq: Any) -> Iterator[Mapping[str, Any]]:
    """Yield mapping items from an OTLP JSON list safely."""
    return (item for item in seq if isinstance(item, Mapping)) if isinstance(seq, list) else iter(())


def extract_otlp_attrs(raw_attrs: Any) -> dict[str, Any]:
    """Extract OTLP KeyValue attribute list into a plain Python dictionary."""
    out: dict[str, Any] = {}
    for item in iter_otlp_dicts(raw_attrs):
        key, val = item.get("key"), item.get("value")
        if isinstance(key, str) and isinstance(val, Mapping):
            for field_name in ("stringValue", "intValue", "doubleValue", "boolValue"):
                if field_name in val:
                    out[key] = val[field_name]
                    break
    return out


def finalize_slice_rollups(slice_acc: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Convert internal per-slice accumulator counters into finops.json by_slice entries."""
    return {
        sid: {
            "cost_usd": round(sa["cost"], 6),
            "total_tokens": sa["in"] + sa["out"] + sa["cr"] + sa["cc"],
            "input_tokens": sa["in"],
            "output_tokens": sa["out"],
            "cache_read_tokens": sa["cr"],
            "cache_creation_tokens": sa["cc"],
            "cache_hit_ratio": round(min(1.0, sa["cr"] / sa["denom"]), 4) if sa["denom"] > 0 else 0.0,
            "units": sorted(sa["units"]),
        }
        for sid, sa in sorted(slice_acc.items())
    }
