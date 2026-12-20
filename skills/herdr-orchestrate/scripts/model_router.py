"""Externalized, fail-closed model and subagent routing for herdr-orchestrate."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

from harness_probe import (
    ProbeRunnerFn,
    classify_and_rank_models,
    discover_installed_kinds,
    format_auto_approve_flags,
    load_or_probe_capabilities,
)

_REQUIRED_KEYS: tuple[str, ...] = (
    "schemaVersion", "defaultKind", "probeTimeoutSeconds", "cacheTtlSeconds",
    "helpProbeArgs", "helpValidMarkers", "herdrKindsProbe", "listSkipPrefixes",
    "flagProbes", "autoApproveProbeOrder", "modelsSubcommandPatterns",
    "inlineModelQuotePattern", "possibleValuesPattern", "inlineModelStopwords",
    "effortTokenPattern", "excludeModelPatterns", "deprioritizeModelPatterns",
    "validModelTiers", "tierEscalationOrder", "validEfforts", "defaultRoleTiers",
    "fallbackRoleTier", "defaultTierEfforts", "suffixedLevelTokens",
    "modelClassificationRules", "defaultSubagentPolicy", "harnesses",
)

_TIER_TOKEN_PREFIX = "@tier:"

ProbeFn = Callable[[str], Sequence[str]]


class ModelRoutingConfigError(RuntimeError):
    """Raised when model-routing.json is missing, malformed, or fails validation."""

    def __init__(self, message: str, *, code: str = "MODEL_ROUTING_CONFIG_ERROR") -> None:
        super().__init__(message)
        self.code = code


def _default_config_path() -> Path:
    return Path(__file__).resolve().parents[1] / "config" / "model-routing.json"


def load_routing_config(
    config_path: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Load and validate model routing configuration (fail-closed)."""
    env_map = os.environ if env is None else env
    raw_path = config_path if config_path is not None else env_map.get("HERDR_ORCH_MODEL_CONFIG")
    path = Path(raw_path) if raw_path else _default_config_path()
    if not path.is_file():
        raise ModelRoutingConfigError(f"Model routing config not found: {path}", code="CONFIG_NOT_FOUND")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ModelRoutingConfigError(f"Failed to read model routing config {path}: {exc}", code="CONFIG_INVALID_JSON") from exc
    if not isinstance(data, dict):
        raise ModelRoutingConfigError("Model routing config root must be a JSON object", code="CONFIG_SCHEMA_ERROR")
    missing = [key for key in _REQUIRED_KEYS if key not in data]
    if missing:
        raise ModelRoutingConfigError(f"Model routing config missing key(s): {', '.join(missing)}", code="CONFIG_SCHEMA_ERROR")
    tiers, order = data.get("validModelTiers"), data.get("tierEscalationOrder")
    if not isinstance(tiers, list) or not tiers or not isinstance(order, list) or not order:
        raise ModelRoutingConfigError("validModelTiers and tierEscalationOrder must be non-empty arrays", code="CONFIG_SCHEMA_ERROR")
    if data.get("fallbackRoleTier") not in tiers or not isinstance(data.get("harnesses"), dict):
        raise ModelRoutingConfigError("Invalid fallbackRoleTier or harnesses map", code="CONFIG_SCHEMA_ERROR")
    if not isinstance(data.get("flagProbes"), dict) or not isinstance(data.get("modelClassificationRules"), list):
        raise ModelRoutingConfigError("Invalid flagProbes or modelClassificationRules", code="CONFIG_SCHEMA_ERROR")
    raw_fb = data.get("defaultFallbackKinds", [])
    if not isinstance(raw_fb, list) or not all(isinstance(item, str) for item in raw_fb):
        raise ModelRoutingConfigError("defaultFallbackKinds must be an array of strings", code="CONFIG_SCHEMA_ERROR")
    return data


def synthetic_capabilities(kind: str, *, cfg: Mapping[str, Any], available_models: Sequence[str] = ()) -> dict[str, Any]:
    """Build synthetic capabilities for offline/unit-test calls without running --help."""
    harness = cfg["harnesses"].get(kind) if isinstance(cfg["harnesses"].get(kind), Mapping) else {}
    hints = harness.get("offlineFlagHints") if isinstance(harness.get("offlineFlagHints"), Mapping) else {}
    seeds = [str(s) for s in (harness.get("seedAliases") or []) if str(s).strip()]
    models = list(dict.fromkeys([*(str(m) for m in available_models if str(m).strip()), *seeds])) if available_models else []
    cands = harness.get("binaryCandidates")
    default_bin = (
        str(cands[0]).strip()
        if isinstance(cands, Sequence) and not isinstance(cands, (str, bytes)) and cands
        else str(harness.get("binary") or kind)
    )
    return {
        "kind": kind, "binary": default_bin, "usable": True,
        "modelFlag": hints.get("modelFlag"), "effortFlag": hints.get("effortFlag"),
        "fallbackFlag": hints.get("fallbackFlag"), "autoTierFlag": hints.get("autoTierFlag"),
        "settingsFlag": hints.get("settingsFlag"), "supportedEfforts": [], "autoApproveFlags": [],
        "modelsSubcommand": None, "discoveredModels": models,
        "classifiedTiers": classify_and_rank_models(models, cfg=cfg, kind=kind), "warnings": [],
    }


def _pinned_str(unit: Mapping[str, Any], key: str) -> tuple[str, bool]:
    raw = str(unit.get(key) or "").strip()
    pin_key = f"{key}Pinned"
    pinned = bool(unit[pin_key]) if pin_key in unit else bool(raw)
    return (raw if pinned else ""), pinned


def _escalate_tier(base_tier: str, order: Sequence[str], should_escalate: bool) -> str:
    if not should_escalate or base_tier not in order:
        return base_tier
    return order[min(order.index(base_tier) + 1, len(order) - 1)]


def _clamp_effort(requested: str, supported: Sequence[str], valid_efforts: Sequence[str]) -> str:
    if not requested:
        return ""
    if not supported:
        return requested
    sup_set = {str(s).lower() for s in supported}
    req = requested.lower()
    if req in sup_set:
        return req
    if req not in valid_efforts:
        return ""
    return next((str(e) for e in valid_efforts[valid_efforts.index(req) ::-1] if str(e).lower() in sup_set), "")


def _pick_model(
    classified: Mapping[str, Sequence[str]],
    tier: str,
    order: Sequence[str],
    blocked: AbstractSet[str],
    explicit: str,
) -> str | None:
    if explicit and explicit not in blocked:
        return explicit
    start_idx = order.index(tier) if tier in order else len(order) - 1
    candidates = list(dict.fromkeys(
        str(m) for t in order[start_idx::-1] for m in (classified.get(t) or []) if str(m).strip()
    ))
    return next((m for m in candidates if m not in blocked), None)


def _pick_fallback(
    harness: Mapping[str, Any],
    classified: Mapping[str, Sequence[str]],
    tier: str,
    order: Sequence[str],
    chosen: str | None,
    blocked: AbstractSet[str],
    has_fallback_flag: bool,
) -> str | None:
    if not has_fallback_flag or not chosen:
        return None
    fb_map = harness.get("fallbackCandidates") if isinstance(harness.get("fallbackCandidates"), Mapping) else {}
    if tier in fb_map:
        cand = str(fb_map.get(tier) or "").strip()
        all_known = {str(m) for items in classified.values() for m in items}
        if not cand or cand == chosen or cand in blocked or (all_known and cand not in all_known):
            return None
        return cand
    start_idx = order.index(tier) if tier in order else len(order) - 1
    pool = list(dict.fromkeys(str(m) for t in order[start_idx::-1] for m in (classified.get(t) or [])))
    return next((m for m in pool if m != chosen and m not in blocked), None)


def _build_launch_flags(
    caps: Mapping[str, Any], harness: Mapping[str, Any], model: str | None,
    effort: str, fallback: str | None, suffixed_tokens: Sequence[str],
) -> list[str]:
    if not caps.get("usable", True):
        return []
    m_flag, e_flag, f_flag = caps.get("modelFlag"), caps.get("effortFlag"), caps.get("fallbackFlag")
    is_suffixed = bool(model) and any(model.endswith(tok) for tok in suffixed_tokens)
    include_effort = bool(e_flag and effort and not (harness.get("omitEffortWhenModelSuffixed") and is_suffixed))
    return [
        *([str(m_flag), model] if m_flag and model else []),
        *([str(e_flag), effort] if include_effort else []),
        *([str(f_flag), fallback] if f_flag and fallback and fallback != model else []),
    ]


def _resolve_policy_value(
    value: Any,
    *,
    classified: Mapping[str, Sequence[str]],
    order: Sequence[str],
    blocked: AbstractSet[str],
) -> Any:
    if not isinstance(value, str) or not value.startswith(_TIER_TOKEN_PREFIX):
        return value
    target_tier = value[len(_TIER_TOKEN_PREFIX) :].strip()
    if not target_tier:
        return value
    picked = _pick_model(classified, target_tier, order, blocked, "")
    return picked if picked is not None else target_tier


def _merge_subagent_policy(
    cfg: Mapping[str, Any],
    harness: Mapping[str, Any],
    tier: str,
    custom: Any,
    *,
    classified: Mapping[str, Sequence[str]] | None = None,
    blocked: AbstractSet[str] = frozenset(),
) -> dict[str, Any]:
    default_map = cfg["defaultSubagentPolicy"].get(tier) if isinstance(cfg["defaultSubagentPolicy"].get(tier), Mapping) else {}
    h_policies = harness.get("subagentPolicy") if isinstance(harness.get("subagentPolicy"), Mapping) else {}
    h_tier = h_policies.get(tier) if isinstance(h_policies.get(tier), Mapping) else {}
    user_map = dict(custom) if isinstance(custom, Mapping) else {}
    merged = {**(h_tier if h_tier else default_map), **user_map}
    order = tuple(str(t) for t in cfg["tierEscalationOrder"])
    tiers_map = classified if classified is not None else {}
    return {
        key: _resolve_policy_value(val, classified=tiers_map, order=order, blocked=blocked)
        for key, val in merged.items()
    }


def resolve_unit_model(
    unit: Mapping[str, Any],
    *,
    cfg: Mapping[str, Any],
    default_kind: str | None = None,
    available_models: Sequence[str] = (),
    blocked_models: AbstractSet[str] = frozenset(),
    force_escalate: bool = False,
    capabilities: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve kind, tier, model, effort, fallback, launchFlags, autoApproveFlags, and subagentPolicy."""
    raw_kind, is_kind_pinned = _pinned_str(unit, "kind")
    kind = raw_kind or str(default_kind or cfg["defaultKind"]).strip()
    harness = cfg["harnesses"].get(kind) if isinstance(cfg["harnesses"].get(kind), Mapping) else {}
    caps = capabilities if capabilities is not None else synthetic_capabilities(kind, cfg=cfg, available_models=available_models)
    raw_tier, is_pinned = _pinned_str(unit, "modelTier")
    base_tier = raw_tier or str(unit.get("modelTier") or "").strip() or str(cfg["defaultRoleTiers"].get(str(unit.get("role") or "").strip(), cfg["fallbackRoleTier"]))
    order = tuple(str(t) for t in cfg["tierEscalationOrder"])
    should_esc = force_escalate or (int(unit.get("attempts") or 0) >= 1 and not is_pinned and not bool(unit.get("modelEscalated")))
    tier = _escalate_tier(base_tier, order, should_esc)
    explicit_model, is_model_pinned = _pinned_str(unit, "model")
    classified = caps.get("classifiedTiers") if isinstance(caps.get("classifiedTiers"), Mapping) else {}
    model = _pick_model(classified, tier, order, blocked_models, explicit_model) if caps.get("usable", True) else None
    raw_effort, is_effort_pinned = _pinned_str(unit, "effort")
    req_effort = raw_effort or str(cfg["defaultTierEfforts"].get(tier) or "").strip()
    effort = _clamp_effort(req_effort, caps.get("supportedEfforts") or (), cfg["validEfforts"]) if caps.get("usable", True) else ""
    fallback = _pick_fallback(harness, classified, tier, order, model, blocked_models, bool(caps.get("fallbackFlag")))
    flags = _build_launch_flags(caps, harness, model, effort, fallback, cfg["suffixedLevelTokens"])
    auto_flags = format_auto_approve_flags(caps, cfg=cfg, kind=kind, worktree_dir=unit.get("worktree")) if caps.get("usable", True) else []
    return {
        **dict(unit), "kind": kind, "kindPinned": is_kind_pinned, "modelTier": tier, "modelTierPinned": is_pinned,
        "modelEscalated": bool(unit.get("modelEscalated")) or (tier != base_tier), "model": model,
        "modelPinned": is_model_pinned, "effort": effort, "effortPinned": is_effort_pinned,
        "fallbackModel": fallback, "launchFlags": flags, "autoApproveFlags": auto_flags,
        "subagentPolicy": _merge_subagent_policy(
            cfg,
            harness,
            tier,
            unit.get("subagentPolicy"),
            classified=classified if caps.get("usable", True) else {},
            blocked=blocked_models,
        ),
    }


def apply_routing_to_units(
    units: Sequence[Mapping[str, Any]],
    *,
    cfg: Mapping[str, Any],
    default_kind: str | None = None,
    blocked_models: AbstractSet[str] = frozenset(),
    target_unit_id: str | None = None,
    force_escalate: bool = False,
    probe_fn: ProbeFn | None = None,
    capabilities_by_kind: Mapping[str, Mapping[str, Any]] | None = None,
    cache_path: Path | None = None,
    refresh_harnesses: bool = False,
    runner_fn: ProbeRunnerFn | None = None,
) -> list[dict[str, Any]]:
    """Resolve routing across units using live cached capabilities or injected probe_fn."""
    fallback_kind = str(default_kind or cfg["defaultKind"]).strip()
    kinds = list(dict.fromkeys(str((_pinned_str(u, "kind")[0]) or fallback_kind).strip() for u in units))
    caps_map: Mapping[str, Mapping[str, Any]]
    if capabilities_by_kind is not None:
        caps_map = capabilities_by_kind
    elif probe_fn is not None:
        caps_map = {k: synthetic_capabilities(k, cfg=cfg, available_models=probe_fn(k)) for k in kinds}
    else:
        caps_map = load_or_probe_capabilities(kinds, cfg=cfg, cache_path=cache_path, refresh=refresh_harnesses, runner_fn=runner_fn)
    return [
        resolve_unit_model(
            unit, cfg=cfg, default_kind=fallback_kind, blocked_models=blocked_models,
            force_escalate=force_escalate, capabilities=caps_map.get(str((_pinned_str(unit, "kind")[0]) or fallback_kind).strip()),
        )
        if target_unit_id is None or str(unit.get("id", "")) == target_unit_id
        else dict(unit)
        for unit in units
    ]


def build_probe_report(
    *,
    cfg: Mapping[str, Any],
    kind: str | None = None,
    all_installed: bool = False,
    worktree_dir: str | None = None,
    cache_path: Path | None = None,
    refresh: bool = False,
    runner_fn: ProbeRunnerFn | None = None,
) -> dict[str, Any]:
    """Probe one harness or all installed Herdr-supported harnesses and return a JSON summary."""
    targets = discover_installed_kinds(cfg, runner_fn=runner_fn) if all_installed else (kind or str(cfg["defaultKind"]),)
    caps_map = load_or_probe_capabilities(targets, cfg=cfg, cache_path=cache_path, refresh=refresh, runner_fn=runner_fn)
    enriched = {
        k: {**v, "autoApproveFlags": format_auto_approve_flags(v, cfg=cfg, kind=k, worktree_dir=worktree_dir)} if v.get("usable") else v
        for k, v in caps_map.items()
    }
    return {"ok": True, "schemaVersion": cfg["schemaVersion"], "harnesses": enriched}
