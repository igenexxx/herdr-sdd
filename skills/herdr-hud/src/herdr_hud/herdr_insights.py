"""Pure-Herdr live session insights extracted from API snapshots and pane detection text."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

_BG_STILL_RUNNING_RE = re.compile(r"[·•]\s*(\d+)\s+shells?\s+still\s+running\b", re.IGNORECASE)
_BG_STATUS_BAR_RE = re.compile(r"[·•]\s*(\d+)\s+shells?\s*[·•]", re.IGNORECASE)
_SUB_COUNT_BAR_RE = re.compile(r"[·•]\s*(?:←\s*)?(\d+)\s+agents?\b", re.IGNORECASE)
_SUB_WAIT_RE = re.compile(r"waiting\s+for\s+(\d+)\s+background\s+agents?\b", re.IGNORECASE)
_SUBAGENT_LINE_RE = re.compile(
    r"^\s*[◯●⏺⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]\s+(?!main\b)([a-zA-Z0-9_:-]+)\s{2,}(.+?)"
    r"(?:\s{2,}([0-9]+[hms](?:\s*[0-9]+[hms])*))?"
    r"(?:\s*[·•]\s*[↓↑]?\s*([0-9]+(?:\.[0-9]+)?[kKmM]?)\s*tokens?)?\s*$"
)
_TOKEN_RE = re.compile(r"[↓↑]?\s*([0-9]+(?:\.[0-9]+)?[kKmM]?)\s*tokens?\b", re.IGNORECASE)
_MODEL_FOOTER_RE = re.compile(r"\b(?:auto|plan|accept-edits)\s*[·•]\s*(.+?)\s*$", re.IGNORECASE)
_UNIT_MULT: Mapping[str, float] = {"k": 1_000.0, "m": 1_000_000.0}


def empty_detection() -> dict[str, Any]:
    return {"bg_shells": 0, "subagent_count": 0, "subagents": [], "tokens_text": "", "model_text": ""}


def parse_token_value(raw: str) -> float:
    """Parse compact token strings like '154.2k', '1.2M', or '850' into a count."""
    text = raw.strip()
    if not text:
        return 0.0
    mult = _UNIT_MULT.get(text[-1].lower(), 1.0)
    num_str = text[:-1] if mult != 1.0 else text
    try:
        return max(0.0, float(num_str) * mult)
    except ValueError:
        return 0.0


def format_token_value(total: float) -> str:
    """Format a token count compactly (e.g. '850', '154.2k', '1.2M')."""
    if total <= 0:
        return ""
    if total >= 1_000_000.0:
        return f"{total / 1_000_000.0:.1f}M"
    if total >= 1_000.0:
        return f"{total / 1_000.0:.1f}k"
    return str(round(total))


def _parse_bg_shells(lines: Sequence[str]) -> int:
    tail = "\n".join(lines[-20:])
    matches = _BG_STILL_RUNNING_RE.findall(tail)
    if matches:
        return max(0, int(matches[-1]))
    bar_matches = _BG_STATUS_BAR_RE.findall("\n".join(lines[-4:]))
    return max(0, int(bar_matches[-1])) if bar_matches else 0


def _parse_subagents(lines: Sequence[str]) -> tuple[list[dict[str, str]], int]:
    subagents: list[dict[str, str]] = []
    for line in lines[-25:]:
        m = _SUBAGENT_LINE_RE.match(line)
        if not m:
            continue
        elapsed = re.sub(r"\s+", "", (m.group(3) or "").strip())
        subagents.append({
            "type": m.group(1).strip(),
            "task": m.group(2).strip(),
            "elapsed": elapsed,
            "tokens": (m.group(4) or "").strip(),
        })
    tail = "\n".join(lines[-20:])
    counts = [int(n) for n in (*_SUB_COUNT_BAR_RE.findall(tail), *_SUB_WAIT_RE.findall(tail))]
    return subagents, max([len(subagents), *counts])


def _parse_model_footer(lines: Sequence[str]) -> str:
    for line in reversed(lines[-4:]):
        m = _MODEL_FOOTER_RE.search(line)
        if m:
            return m.group(1).strip()[:48]
    return ""


def parse_pane_detection(detection_text: str) -> dict[str, Any]:
    """Extract bg shells, subagents, visible tokens, and model footer from Herdr detection output."""
    if not detection_text:
        return empty_detection()
    lines = [line.rstrip() for line in detection_text.splitlines() if line.strip()]
    if not lines:
        return empty_detection()
    subagents, sub_count = _parse_subagents(lines)
    token_total = sum(parse_token_value(tok) for tok in _TOKEN_RE.findall("\n".join(lines[-25:])))
    return {
        "bg_shells": _parse_bg_shells(lines),
        "subagent_count": sub_count,
        "subagents": subagents,
        "tokens_text": format_token_value(token_total),
        "model_text": _parse_model_footer(lines),
    }


def merge_detections(
    lead_det: Mapping[str, Any],
    worker_dets: Sequence[tuple[str, Mapping[str, Any]]],
    *,
    max_subagents: int = 8,
) -> dict[str, Any]:
    """Combine lead and active-worker pane detection summaries without duplicates."""
    combined_subs: list[dict[str, str]] = [dict(s) for s in (lead_det.get("subagents") or []) if isinstance(s, Mapping)]
    for label, det in worker_dets:
        for sub in (det.get("subagents") or []):
            if isinstance(sub, Mapping):
                combined_subs.append({**dict(sub), "owner": label})
    total_sub_count = int(lead_det.get("subagent_count", 0)) + sum(int(d.get("subagent_count", 0)) for _, d in worker_dets)
    total_tokens = parse_token_value(str(lead_det.get("tokens_text", ""))) + sum(
        parse_token_value(str(d.get("tokens_text", ""))) for _, d in worker_dets
    )
    return {
        "bg_shells": int(lead_det.get("bg_shells", 0)),
        "subagent_count": max(len(combined_subs), total_sub_count),
        "subagents": combined_subs[:max_subagents],
        "tokens_text": format_token_value(total_tokens),
        "model_text": str(lead_det.get("model_text", "")),
    }


def extract_workspace_tabs(snapshot: Mapping[str, Any], workspace_ids: frozenset[str]) -> list[dict[str, Any]]:
    """Return sorted compact tab summaries for the workspace and its linked worktrees."""
    raw_tabs = snapshot.get("tabs", [])
    tabs = [
        {
            "tab_id": str(tab["tab_id"]),
            "number": int(tab.get("number", 0) or 0),
            "label": str(tab.get("label") or str(tab["tab_id"]).split(":")[-1]),
            "pane_count": int(tab.get("pane_count", 1) or 1),
            "agent_status": str(tab.get("agent_status") or "idle"),
            "focused": bool(tab.get("focused", False)),
        }
        for tab in raw_tabs
        if isinstance(tab, Mapping) and tab.get("tab_id") and tab.get("workspace_id") in workspace_ids
    ]
    return sorted(tabs, key=lambda t: (t["number"], t["tab_id"]))
