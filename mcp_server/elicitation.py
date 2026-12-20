"""MCP Elicitation form builder and strict flat-primitive JSON Schema validator."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

__all__ = [
    "APPROVAL_ACTION_KINDS",
    "VALID_ELICITATION_ACTIONS",
    "build_approval_elicitation",
    "build_elicitation_result",
    "validate_against_schema",
]

APPROVAL_ACTION_KINDS: frozenset[str] = frozenset({
    "git_push",
    "budget_override_usd",
    "global_op_rollback",
    "deploy_prod",
})
VALID_ELICITATION_ACTIONS: frozenset[str] = frozenset({"accept", "decline", "cancel"})


def _to_finite_float(val: Any, field: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise TypeError(f"Field '{field}' must be a number")
    try:
        num = float(val)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"Field '{field}' must be a finite number") from exc
    if not math.isfinite(num):
        raise ValueError(f"Field '{field}' must be a finite number")
    return num


def _validate_property_value(key: str, val: Any, prop: Mapping[str, Any]) -> None:
    expected = prop.get("type")
    if expected == "boolean":
        if not isinstance(val, bool):
            raise TypeError(f"Field '{key}' must be a boolean")
    elif expected == "integer":
        if isinstance(val, bool) or not isinstance(val, int):
            raise TypeError(f"Field '{key}' must be an integer")
    elif expected == "number":
        num = _to_finite_float(val, key)
        if "minimum" in prop and num < _to_finite_float(prop["minimum"], key):
            raise ValueError(f"Field '{key}' must be >= {prop['minimum']}")
        if "exclusiveMinimum" in prop and num <= _to_finite_float(prop["exclusiveMinimum"], key):
            raise ValueError(f"Field '{key}' must be > {prop['exclusiveMinimum']}")
        if "maximum" in prop and num > _to_finite_float(prop["maximum"], key):
            raise ValueError(f"Field '{key}' must be <= {prop['maximum']}")
        if "exclusiveMaximum" in prop and num >= _to_finite_float(prop["exclusiveMaximum"], key):
            raise ValueError(f"Field '{key}' must be < {prop['exclusiveMaximum']}")
    elif expected == "string":
        if not isinstance(val, str):
            raise TypeError(f"Field '{key}' must be a string")
        if "minLength" in prop and len(val) < int(prop["minLength"]):
            raise ValueError(f"Field '{key}' length must be >= {prop['minLength']}")
        if "maxLength" in prop and len(val) > int(prop["maxLength"]):
            raise ValueError(f"Field '{key}' length must be <= {prop['maxLength']}")
    if "enum" in prop and val not in prop["enum"]:
        raise ValueError(f"Field '{key}' must be one of {prop['enum']!r}")


def validate_against_schema(content: Any, schema: Mapping[str, Any]) -> dict[str, Any]:
    """Validate an elicitation response object strictly against a flat primitive JSON Schema."""
    if not isinstance(content, Mapping):
        raise TypeError("Elicitation content must be a JSON object")
    props = schema.get("properties")
    prop_map = props if isinstance(props, Mapping) else {}
    required = schema.get("required")
    if isinstance(required, list):
        for req_key in required:
            if req_key not in content:
                raise ValueError(f"Missing required elicitation field: '{req_key}'")
    if schema.get("additionalProperties") is False:
        unknown = [k for k in content if k not in prop_map]
        if unknown:
            raise ValueError(f"Unexpected elicitation field(s): {', '.join(sorted(str(k) for k in unknown))}")
    validated: dict[str, Any] = {}
    for key, val in content.items():
        if key in prop_map and isinstance(prop_map[key], Mapping):
            _validate_property_value(str(key), val, prop_map[key])
        validated[str(key)] = val
    return validated


def build_approval_elicitation(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Validate sdd_request_approval args and build an MCP elicitation/create mode='form' payload."""
    action_kind = arguments.get("actionKind")
    if not isinstance(action_kind, str) or action_kind not in APPROVAL_ACTION_KINDS:
        raise ValueError(f"actionKind must be one of {sorted(APPROVAL_ACTION_KINDS)}")
    summary = arguments.get("summary")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 500:
        raise ValueError("summary must be a non-empty string (<= 500 chars)")
    proposed_budget = arguments.get("proposedBudgetUsd")
    budget_val: float | None = None
    if proposed_budget is not None:
        try:
            budget_val = _to_finite_float(proposed_budget, "proposedBudgetUsd")
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("proposedBudgetUsd must be a positive finite number") from exc
        if budget_val <= 0.0:
            raise ValueError("proposedBudgetUsd must be a positive finite number")

    props: dict[str, Any] = {
        "approved": {
            "type": "boolean",
            "title": "Approve action",
            "description": "Set true to explicitly authorize this guarded action.",
        },
        "rationale": {
            "type": "string",
            "title": "Rationale",
            "description": "Short reason for approving or rejecting this request.",
            "minLength": 1,
            "maxLength": 500,
        },
    }
    required = ["approved", "rationale"]
    if action_kind == "budget_override_usd" or budget_val is not None:
        budget_prop: dict[str, Any] = {
            "type": "number",
            "title": "Budget limit (USD)",
            "description": "Approved USD spending cap (> 0).",
            "exclusiveMinimum": 0,
        }
        if budget_val is not None:
            budget_prop["default"] = budget_val
        props["budgetLimitUsd"] = budget_prop
        if action_kind == "budget_override_usd":
            required.append("budgetLimitUsd")

    clean_summary = summary.strip()
    return {
        "mode": "form",
        "message": f"Human approval required for {action_kind}: {clean_summary}",
        "requestedSchema": {
            "type": "object",
            "properties": props,
            "required": required,
            "additionalProperties": False,
        },
        "actionKind": action_kind,
        "summary": clean_summary,
    }


def build_elicitation_result(
    elicitation: Mapping[str, Any],
    *,
    action: str,
    content: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build a standard CallToolResult payload for a resolved approval elicitation."""
    approved = bool(action == "accept" and isinstance(content, Mapping) and content.get("approved") is True)
    structured: dict[str, Any] = {
        "actionKind": elicitation.get("actionKind"),
        "summary": elicitation.get("summary"),
        "action": action,
        "approved": approved,
        "content": content,
    }
    return {
        "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
        "structuredContent": structured,
        "isError": False,
    }
