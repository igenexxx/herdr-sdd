"""Cross-provider quota failover routing for herdr-orchestrate."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from event_log import _append_event_unlocked, events_path_for
from harness_probe import ProbeRunnerFn, load_or_probe_capabilities
from model_router import (
    ProbeFn,
    _pinned_str,
    resolve_unit_model,
    synthetic_capabilities,
)

__all__ = [
    "apply_failover_routing",
    "collect_fallback_kinds",
    "collect_probe_kinds",
    "emit_failover_events_unlocked",
    "merge_blocked_kinds",
    "resolve_unit_with_failover",
]

_TERMINAL_ROUTING_STATUSES = frozenset({"merged", "done"})


def _clean_kind_list(raw: Any) -> list[str]:
    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes, Mapping)):
        return []
    return list(dict.fromkeys(cleaned for item in raw if isinstance(item, str) and (cleaned := item.strip())))


def merge_blocked_kinds(*sources: Iterable[Any] | None) -> list[str]:
    """Merge and deduplicate blocked harness kinds preserving insertion order."""
    merged: list[str] = []
    seen: set[str] = set()
    for src in sources:
        for kind in _clean_kind_list(src):
            if kind not in seen:
                seen.add(kind)
                merged.append(kind)
    return merged


def _effective_primary_kind(unit: Mapping[str, Any], default_kind: str | None, cfg: Mapping[str, Any]) -> str:
    raw_kind, _ = _pinned_str(unit, "kind")
    if raw_kind:
        return raw_kind
    if unit.get("failoverFromKind") and str(unit.get("kind") or "").strip():
        return str(unit["kind"]).strip()
    return str(default_kind or cfg["defaultKind"]).strip()


def collect_fallback_kinds(
    unit: Mapping[str, Any],
    *,
    plan_fallback_kinds: Sequence[str] = (),
    cfg: Mapping[str, Any],
    primary_kind: str,
    blocked_kinds: AbstractSet[str] = frozenset(),
) -> list[str]:
    """Return deduplicated fallback kinds (unit > plan > config) excluding primary and blocked kinds."""
    excluded = {primary_kind, *(k.strip() for k in blocked_kinds if isinstance(k, str) and k.strip())}
    ordered = [
        *_clean_kind_list(unit.get("fallbackKinds")),
        *_clean_kind_list(plan_fallback_kinds),
        *_clean_kind_list(cfg.get("defaultFallbackKinds", ())),
    ]
    return list(dict.fromkeys(k for k in ordered if k not in excluded))


def collect_probe_kinds(
    units: Sequence[Mapping[str, Any]],
    *,
    cfg: Mapping[str, Any],
    default_kind: str | None = None,
    plan_fallback_kinds: Sequence[str] = (),
    target_unit_id: str | None = None,
) -> list[str]:
    """Return deduplicated union of primary kinds and all unit/plan/config fallback kinds."""
    fallback_default = str(default_kind or cfg["defaultKind"]).strip()
    scoped_units = (
        [u for u in units if str(u.get("id", "")) == target_unit_id]
        if target_unit_id is not None
        else list(units)
    )
    kinds: list[str] = []
    for unit in scoped_units:
        kinds.append(_effective_primary_kind(unit, fallback_default, cfg))
        kinds.extend(_clean_kind_list(unit.get("fallbackKinds")))
    kinds.extend(_clean_kind_list(plan_fallback_kinds))
    kinds.extend(_clean_kind_list(cfg.get("defaultFallbackKinds", ())))
    return list(dict.fromkeys(k for k in kinds if k))


def _resolve_candidate_unit(
    unit: Mapping[str, Any],
    *,
    primary_kind: str,
    candidate_kind: str,
    candidate_caps: Mapping[str, Any],
    cfg: Mapping[str, Any],
    blocked_models: AbstractSet[str],
    force_escalate: bool,
) -> dict[str, Any] | None:
    if not bool(candidate_caps.get("usable", True)):
        return None
    rebound = {
        **dict(unit),
        "kind": candidate_kind,
        "kindPinned": False,
        "model": None,
        "modelPinned": False,
        "failoverFromKind": primary_kind,
        "failoverExhausted": False,
    }
    resolved = resolve_unit_model(
        rebound,
        cfg=cfg,
        default_kind=candidate_kind,
        blocked_models=blocked_models,
        force_escalate=force_escalate,
        capabilities=candidate_caps,
    )
    return resolved if resolved.get("model") is not None else None


def resolve_unit_with_failover(
    unit: Mapping[str, Any],
    *,
    cfg: Mapping[str, Any],
    default_kind: str | None = None,
    capabilities_by_kind: Mapping[str, Mapping[str, Any]],
    blocked_models: AbstractSet[str] = frozenset(),
    blocked_kinds: AbstractSet[str] = frozenset(),
    plan_fallback_kinds: Sequence[str] = (),
    force_escalate: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Resolve routing for a unit with cross-provider failover when primary is blocked/unusable/empty."""
    blocked_set = frozenset(_clean_kind_list(blocked_kinds))
    primary_kind = _effective_primary_kind(unit, default_kind, cfg)
    prev_kind = str(unit.get("kind") or primary_kind).strip()
    primary_caps = capabilities_by_kind.get(primary_kind) or synthetic_capabilities(primary_kind, cfg=cfg)
    candidates = collect_fallback_kinds(
        unit,
        plan_fallback_kinds=plan_fallback_kinds,
        cfg=cfg,
        primary_kind=primary_kind,
        blocked_kinds=blocked_set,
    )

    is_blocked_kind = primary_kind in blocked_set
    is_unusable = not bool(primary_caps.get("usable", True))
    primary_resolved = resolve_unit_model(
        unit,
        cfg=cfg,
        default_kind=primary_kind,
        blocked_models=blocked_models,
        force_escalate=force_escalate,
        capabilities=primary_caps,
    )
    primary_has_model = primary_resolved.get("model") is not None
    no_unblocked_model = (not primary_has_model) and (
        bool(blocked_models) or bool(primary_caps.get("discoveredModels")) or bool(candidates)
    )
    if not (is_blocked_kind or is_unusable or no_unblocked_model):
        return ({**primary_resolved, "failoverExhausted": False}, None)

    reason = (
        "blocked_kind" if is_blocked_kind else ("unusable_harness" if is_unusable else "no_unblocked_model")
    )
    for cand_kind in candidates:
        cand_caps = capabilities_by_kind.get(cand_kind) or synthetic_capabilities(cand_kind, cfg=cfg)
        cand_resolved = _resolve_candidate_unit(
            unit,
            primary_kind=primary_kind,
            candidate_kind=cand_kind,
            candidate_caps=cand_caps,
            cfg=cfg,
            blocked_models=blocked_models,
            force_escalate=force_escalate,
        )
        if cand_resolved is None:
            continue
        event = (
            {
                "unitId": str(unit.get("id", "")),
                "fromKind": primary_kind,
                "toKind": cand_kind,
                "reason": reason,
                "model": cand_resolved.get("model"),
            }
            if cand_kind != prev_kind
            else None
        )
        return (cand_resolved, event)

    if is_blocked_kind or is_unusable:
        blocked_caps = {**dict(primary_caps), "usable": False}
        exhausted = resolve_unit_model(
            unit,
            cfg=cfg,
            default_kind=primary_kind,
            blocked_models=blocked_models,
            force_escalate=force_escalate,
            capabilities=blocked_caps,
        )
        return ({**exhausted, "failoverExhausted": True}, None)
    return ({**primary_resolved, "failoverExhausted": True}, None)


def apply_failover_routing(
    units: Sequence[Mapping[str, Any]],
    *,
    cfg: Mapping[str, Any],
    default_kind: str | None = None,
    blocked_models: AbstractSet[str] = frozenset(),
    blocked_kinds: Iterable[str] = (),
    plan_fallback_kinds: Sequence[str] = (),
    target_unit_id: str | None = None,
    force_escalate: bool = False,
    probe_fn: ProbeFn | None = None,
    capabilities_by_kind: Mapping[str, Mapping[str, Any]] | None = None,
    cache_path: Path | None = None,
    refresh_harnesses: bool = False,
    runner_fn: ProbeRunnerFn | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve routing with failover across units and return (updated_units, failover_events)."""
    fallback_default = str(default_kind or cfg["defaultKind"]).strip()
    blocked_set = frozenset(_clean_kind_list(blocked_kinds))
    probe_kinds = collect_probe_kinds(
        units,
        cfg=cfg,
        default_kind=fallback_default,
        plan_fallback_kinds=plan_fallback_kinds,
        target_unit_id=target_unit_id,
    )
    caps_map: Mapping[str, Mapping[str, Any]]
    if capabilities_by_kind is not None:
        caps_map = capabilities_by_kind
    elif probe_fn is not None:
        caps_map = {k: synthetic_capabilities(k, cfg=cfg, available_models=probe_fn(k)) for k in probe_kinds}
    else:
        caps_map = load_or_probe_capabilities(
            probe_kinds, cfg=cfg, cache_path=cache_path, refresh=refresh_harnesses, runner_fn=runner_fn,
        )

    updated: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    for unit in units:
        uid = str(unit.get("id", ""))
        if target_unit_id is not None and uid != target_unit_id:
            updated.append(dict(unit))
            continue
        if target_unit_id is None and str(unit.get("status", "")) in _TERMINAL_ROUTING_STATUSES and unit.get("kind"):
            updated.append(dict(unit))
            continue
        resolved, event = resolve_unit_with_failover(
            unit,
            cfg=cfg,
            default_kind=fallback_default,
            capabilities_by_kind=caps_map,
            blocked_models=blocked_models,
            blocked_kinds=blocked_set,
            plan_fallback_kinds=plan_fallback_kinds,
            force_escalate=force_escalate,
        )
        updated.append(resolved)
        if event is not None:
            events.append(event)
    return (updated, events)


def emit_failover_events_unlocked(
    state_path: Path, events: Sequence[Mapping[str, Any]], blocked_kinds: Sequence[str],
) -> None:
    """Append unit.failover events using unlocked helper while caller holds state_lock."""
    if not events:
        return
    ev_path = events_path_for(state_path)
    for ev in events:
        _append_event_unlocked(
            ev_path,
            event_type="unit.failover",
            actor="lead",
            unit_id=str(ev.get("unitId") or "") or None,
            payload={**dict(ev), "blockedKinds": list(blocked_kinds)},
        )
