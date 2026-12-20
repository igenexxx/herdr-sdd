"""FinOps budget evaluation, OTLP env helpers, and HUD/Watchdog badge renderers."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .ansi import strip_ansi, style
from .pulse import format_duration
from .state import read_json_file
from .telemetry import (
    format_compact_tokens,
    is_valid_loopback_endpoint,
    summarize_finops_usage,
    validate_slice_slug,
)

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_UNIT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z", re.ASCII)


def sanitize_label(raw: Any, *, max_len: int = 128) -> str:
    """Strip ANSI escapes and control characters from telemetry strings and enforce max_len."""
    if not isinstance(raw, str):
        return ""
    return _CTRL_RE.sub("", strip_ansi(raw)).strip()[:max_len]


def format_machine_badge(machine: Any) -> str:
    """Return a sanitized '@<machine>' badge (max 20 chars) or '' if blank/control-only."""
    cleaned = sanitize_label(machine, max_len=20)
    return f"@{cleaned}" if cleaned else ""


def sanitize_unit_id(raw: Any, *, fallback: str = "unknown") -> str:
    """Sanitize a herdr.unit_id attribute to strict ^[A-Za-z0-9_-]{1,64}$."""
    cleaned = sanitize_label(raw, max_len=64)
    return cleaned if _UNIT_ID_RE.fullmatch(cleaned) else fallback


def parse_nonneg_num(value: Any) -> float | None:
    """Coerce ProtoJSON numeric string or JSON int/float (excluding bool) to finite >= 0 float."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            num = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return num if (math.isfinite(num) and num >= 0.0) else None


def parse_pos_float(value: Any) -> float | None:
    """Parse a positive finite JSON number (excluding bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    num = float(value)
    return num if (math.isfinite(num) and num > 0.0) else None


def match_model_pricing(model: str, pricing: Mapping[str, Mapping[str, float]]) -> Mapping[str, float]:
    """Match pricing_per_mtok case-insensitively by longest matching substring with default fallback."""
    needle = model.lower()
    best_key = ""
    if needle:
        for key in pricing:
            low = key.lower()
            if low and low != "default" and low in needle and len(low) > len(best_key):
                best_key = key
    return pricing[best_key] if best_key else pricing["default"]


def compute_token_cost(
    model: str, *, input_tokens: int = 0, output_tokens: int = 0,
    cache_read_tokens: int = 0, cache_creation_tokens: int = 0,
    pricing: Mapping[str, Mapping[str, float]],
) -> float:
    """Compute USD cost for token counts using per-million-token rates."""
    rates = match_model_pricing(model, pricing)
    return (
        max(0, input_tokens) * float(rates["input"])
        + max(0, output_tokens) * float(rates["output"])
        + max(0, cache_read_tokens) * float(rates["cache_read"])
        + max(0, cache_creation_tokens) * float(rates["cache_creation"])
    ) / 1_000_000.0


def load_finops(session_dir: Path | str | None, filename: str = "finops.json") -> dict[str, Any]:
    """Read collector-owned finops.json without touching state.json."""
    return read_json_file(Path(session_dir) / filename) if session_dir else {}


def resolve_finops_data(
    finops: Mapping[str, Any] | None,
    hud_state: Mapping[str, Any] | None,
    session_dir: Path | str | None,
    filename: str = "finops.json",
) -> dict[str, Any]:
    """Resolve finops payload from explicit arg, hud_state, or dedicated finops.json."""
    if isinstance(finops, Mapping):
        return dict(finops)
    if isinstance(hud_state, Mapping) and isinstance(hud_state.get("finops"), Mapping):
        return dict(hud_state["finops"])
    return load_finops(session_dir, filename)


def evaluate_budget(
    finops: Mapping[str, Any] | None,
    plan: Mapping[str, Any] | None,
    hud_state: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate plan-level (with budget_override_usd precedence) and per-unit FinOps budgets."""
    fin = finops if isinstance(finops, Mapping) else {}
    pln = plan if isinstance(plan, Mapping) else {}
    state = hud_state if isinstance(hud_state, Mapping) else {}

    total_usd = parse_nonneg_num(fin.get("total_usd")) or 0.0
    budget_usd = (
        parse_pos_float(state.get("budget_override_usd"))
        or parse_pos_float(pln.get("budgetUsd"))
        or parse_pos_float(fin.get("budget_usd"))
    )
    root_exceeded = bool(budget_usd is not None and total_usd >= budget_usd)

    by_unit = fin.get("by_unit") if isinstance(fin.get("by_unit"), Mapping) else {}
    unit_ov = state.get("unit_budget_overrides") if isinstance(state.get("unit_budget_overrides"), Mapping) else {}
    breached_units: list[dict[str, Any]] = []
    for unit in pln.get("units", []) if isinstance(pln.get("units"), list) else []:
        if not isinstance(unit, Mapping):
            continue
        uid = str(unit.get("id", "")).strip()
        u_cap = (parse_pos_float(unit_ov.get(uid)) or parse_pos_float(unit.get("budgetUsd"))) if uid else None
        if u_cap is None:
            continue
        u_entry = by_unit.get(uid) if isinstance(by_unit.get(uid), Mapping) else {}
        u_cost = parse_nonneg_num(u_entry.get("cost_usd")) or 0.0
        if u_cost >= u_cap:
            breached_units.append({"unit_id": uid, "cost_usd": round(u_cost, 6), "budget_usd": u_cap})

    return {
        "total_usd": round(total_usd, 6),
        "budget_usd": budget_usd,
        "root_exceeded": root_exceeded,
        "budget_exceeded": bool(root_exceeded or breached_units),
        "breached_units": breached_units,
    }


def _format_budget_badge(root_exceeded: bool, total_usd: float, budget_usd: float | None, breached_units: Sequence[Any]) -> str:
    if root_exceeded and budget_usd is not None:
        return style(f"⚠ BUDGET ${total_usd:.2f}/${budget_usd:.2f}", fg="red", bold=True)
    if breached_units and isinstance(breached_units[0], Mapping):
        first = breached_units[0]
        uid = str(first.get("unit_id", "?"))
        u_cost = parse_nonneg_num(first.get("cost_usd")) or 0.0
        u_cap = parse_nonneg_num(first.get("budget_usd")) or 0.0
        return style(f"⚠ BUDGET {uid} ${u_cost:.2f}/${u_cap:.2f}", fg="red", bold=True)
    if budget_usd is not None:
        return style(f"⚠ BUDGET ${total_usd:.2f}/${budget_usd:.2f}", fg="red", bold=True)
    return style("⚠ BUDGET", fg="red", bold=True)


def _render_watchdog_badge(hud_state: Mapping[str, Any], now: float) -> str:
    """Render styled watchdog status badge (cooldown, failover, budget, billing, stall, watching)."""
    wd = hud_state.get("watchdog") if isinstance(hud_state.get("watchdog"), Mapping) else {}
    status = str(wd.get("status", "")).strip()
    if status == "quota_cooldown":
        rem = max(0, int(float(wd.get("resume_at", now)) - now))
        return style(f"⏸ QUOTA {format_duration(rem)}", fg="yellow", bold=True)
    if status == "quota_failover":
        from_k = sanitize_label(wd.get("failed_kind"), max_len=24) or "?"
        to_k = sanitize_label(wd.get("fallback_kind"), max_len=24) or "?"
        return style(f"↻ FAILOVER {from_k}→{to_k}", fg="yellow", bold=True)
    if status == "budget_exceeded":
        breached = wd.get("breached_units") if isinstance(wd.get("breached_units"), list) else []
        return _format_budget_badge(
            bool(wd.get("root_exceeded", False)),
            parse_nonneg_num(wd.get("total_usd")) or 0.0,
            parse_pos_float(wd.get("budget_usd")),
            breached,
        )
    if status == "billing_blocked":
        return style("⛔ BILLING", fg="red", bold=True)
    if status == "stall_detected":
        return style(f"⚠ STALL {wd.get('stalled_unit', '?')}", fg="red", bold=True)
    if status == "watching":
        return style("🛡 Watchdog", fg="green")
    if status == "completed":
        return style("✓ Watchdog done", fg="gray")
    return ""


def render_finops_badge(
    finops: Mapping[str, Any] | None, plan: Mapping[str, Any] | None,
    hud_state: Mapping[str, Any] | None = None, *, active_slice: str = "",
) -> str:
    """Render FinOps spend/tokens/cache or ⚠ BUDGET badge from finops.json + plan + hud_state."""
    if not isinstance(finops, Mapping) or not finops:
        return ""
    ev = evaluate_budget(finops, plan, hud_state)
    if ev["budget_exceeded"]:
        return _format_budget_badge(bool(ev["root_exceeded"]), float(ev["total_usd"]), ev["budget_usd"], ev["breached_units"])
    total_usd, budget_usd = float(ev["total_usd"]), ev["budget_usd"]
    usage = summarize_finops_usage(finops, active_slice=active_slice)
    tok_prefix = ""
    if usage["total_tokens"] > 0:
        sl, tot_tok = usage["active_slice"], format_compact_tokens(usage["total_tokens"])
        if sl and 0 < sl["total_tokens"] < usage["total_tokens"]:
            tok_prefix = f"slice {format_compact_tokens(sl['total_tokens'])} / Σ {tot_tok} tok · "
        else:
            tok_prefix = f"Σ {tot_tok} tok · "
    ratio = min(1.0, parse_nonneg_num(finops.get("cache_hit_ratio")) or 0.0)
    cache_part = f" · {round(ratio * 100)}% cache"
    if budget_usd is not None:
        return style(f"💰 {tok_prefix}${total_usd:.2f}/${budget_usd:.2f}{cache_part}", fg="yellow" if total_usd >= (0.8 * budget_usd) else "green")
    return style(f"💰 {tok_prefix}${total_usd:.2f}{cache_part}", fg="green")


def render_header_status_badges(
    finops: Mapping[str, Any] | None, plan: Mapping[str, Any] | None,
    hud_state: Mapping[str, Any], now: float, *, active_slice: str = "",
) -> list[str]:
    """Return deduplicated FinOps and Watchdog header badges for the SDD dashboard."""
    fin_badge = render_finops_badge(finops, plan, hud_state, active_slice=active_slice)
    wd_badge = _render_watchdog_badge(hud_state, now)
    if "⚠ BUDGET" in fin_badge and "⚠ BUDGET" in wd_badge:
        wd_badge = ""
    return [b for b in (fin_badge, wd_badge) if b]


def build_otlp_env(endpoint: str, unit_id: str, *, slice_slug: str = "") -> dict[str, str]:
    """Build unified OTLP/HTTP JSON environment variables for spawned worker harnesses."""
    clean_ep = is_valid_loopback_endpoint(endpoint)
    if not isinstance(unit_id, str) or not _UNIT_ID_RE.fullmatch(unit_id.strip()):
        raise ValueError(f"unit_id must match ^[A-Za-z0-9_-]{{1,64}}$, got {unit_id!r}")
    uid = unit_id.strip()
    clean_slice = validate_slice_slug(slice_slug) if slice_slug else ""
    attrs = f"herdr.unit_id={uid},herdr.slice={clean_slice}" if clean_slice else f"herdr.unit_id={uid}"
    return {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "GEMINI_TELEMETRY_ENABLED": "true",
        "GEMINI_TELEMETRY_TARGET": "local",
        "GEMINI_TELEMETRY_OTLP_ENDPOINT": clean_ep,
        "GEMINI_TELEMETRY_OTLP_PROTOCOL": "http",
        "GEMINI_TELEMETRY_TRACES_ENABLED": "true",
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "none",
        "OTEL_METRIC_EXPORT_INTERVAL": "5000",
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/json",
        "OTEL_EXPORTER_OTLP_ENDPOINT": clean_ep,
        "OTEL_RESOURCE_ATTRIBUTES": attrs,
    }


def _str_list(raw: Any) -> list[str]:
    return [item.strip() for item in raw if isinstance(item, str) and item.strip()] if isinstance(raw, list) else []


def select_failover_kind(
    hit_pane: str,
    units: Sequence[Mapping[str, Any]],
    plan: Mapping[str, Any],
    orch_state: Mapping[str, Any],
    snapshot: Mapping[str, Any],
) -> tuple[str, str]:
    """Return (failed_kind, fallback_kind) for a rate-limited worker, or ('', '') if exhausted."""
    unit = next((u for u in units if str(u.get("paneId", "")) == hit_pane), None)
    plan_units = {str(u.get("id", "")): u for u in plan.get("units", []) if isinstance(u, Mapping)}
    plan_unit = plan_units.get(str(unit.get("id", ""))) if unit else None
    snap_agent = next(
        (a for a in snapshot.get("agents", []) if isinstance(a, Mapping) and str(a.get("pane_id", "")) == hit_pane),
        {},
    )
    failed_kind = str(
        (unit.get("kind") if unit else "")
        or (plan_unit.get("kind") if plan_unit else "")
        or snap_agent.get("agent", "")
        or orch_state.get("defaultKind", "")
        or plan.get("defaultKind", "")
    ).strip()

    blocked = set(_str_list(orch_state.get("blockedKinds")))
    if failed_kind:
        blocked.add(failed_kind)

    candidates = [
        *_str_list(unit.get("fallbackKinds") if unit else []),
        *_str_list(plan_unit.get("fallbackKinds") if plan_unit else []),
        *_str_list(orch_state.get("fallbackKinds")),
        *_str_list(plan.get("fallbackKinds")),
    ]
    for kind in dict.fromkeys(candidates):
        if kind not in blocked:
            return (failed_kind or "unknown"), kind
    return "", ""


def build_budget_watchdog_payload(ev: Mapping[str, Any], alerted: bool, now: float) -> dict[str, Any]:
    """Build persisted watchdog state payload for a FinOps budget circuit-breaker pause."""
    return {
        "status": "budget_exceeded",
        "total_usd": ev["total_usd"],
        "budget_usd": ev["budget_usd"],
        "root_exceeded": ev["root_exceeded"],
        "breached_units": ev["breached_units"],
        "alerted": alerted,
        "updated_at": now,
    }


def build_budget_prompt(ev: Mapping[str, Any]) -> str:
    """Build one-shot Lead wakeup prompt when FinOps budget is exceeded."""
    if ev.get("root_exceeded") and ev.get("budget_usd") is not None:
        detail = f"total spend ${float(ev['total_usd']):.2f} reached cap ${float(ev['budget_usd']):.2f}"
    elif ev.get("breached_units"):
        first = ev["breached_units"][0]
        detail = f"unit {first['unit_id']} spend ${float(first['cost_usd']):.2f} reached cap ${float(first['budget_usd']):.2f}"
    else:
        detail = "configured FinOps cap reached"
    return (
        f"[watchdog] FinOps budget exceeded ({detail}). "
        "Pause new wave launches and await human approval or budget_override_usd."
    )


def build_failover_prompt(target: str, failed_kind: str, fallback_kind: str) -> str:
    """Build Lead wakeup prompt instructing cross-provider quota failover."""
    safe_target = sanitize_label(target, max_len=32) or "?"
    safe_failed = sanitize_label(failed_kind, max_len=32) or "?"
    safe_fallback = sanitize_label(fallback_kind, max_len=32) or "?"
    return (
        f"[watchdog] Worker {safe_target} ({safe_failed}) hit 429 quota limit. "
        f"Run orch-guard.py resolve-models --blocked-kind {safe_failed} to failover to {safe_fallback} and relaunch queued units."
    )
