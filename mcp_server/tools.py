"""Thin zero-duplication MCP tool facade wrapping canonical Herdr SDD scripts."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from .elicitation import build_approval_elicitation
from .tool_schemas import (
    MAX_FILE_BYTES,
    TOOL_NAMES,
    CmdRunner,
    ToolInputError,
    list_tool_definitions,
    require_safe_id,
    resolve_repo_file,
    resolve_worktree_dir,
    safe_id,
    validate_bcp47_lang,
)
from .ui_apps import ARCHITECTURE_GUIDE_URI, HUD_DASHBOARD_URI

__all__ = [
    "MAX_FILE_BYTES",
    "SUBPROCESS_TIMEOUT_SEC",
    "TOOL_NAMES",
    "CmdRunner",
    "ToolContext",
    "ToolInputError",
    "build_approval_elicitation",
    "execute_tool",
    "extract_guide_data_html",
    "list_tool_definitions",
    "resolve_repo_file",
    "resolve_worktree_dir",
    "safe_id",
]

SUBPROCESS_TIMEOUT_SEC = 30.0
_DONE_STATUSES = frozenset({"merged", "done"})
_ACTIVE_STATUSES = frozenset({"running", "briefed", "review"})
_BLOCKED_STATUSES = frozenset({"blocked", "failed"})
_VALID_CONTEXT_MODES = frozenset({"active", "init"})
_VALID_GUIDE_MODES = frozenset({"auto", "single-file", "multi-file"})
_VALID_VCS_MODES = frozenset({"auto", "git", "jj"})

_SCRIPT_OPEN_RE = re.compile(r"<script(?=[/\s>])((?:[^<>\"']|\"[^\"]*\"|'[^']*')*)>", re.IGNORECASE)
_SCRIPT_CLOSE_RE = re.compile(r"</script(?=[/\t\n\f >])((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.IGNORECASE)
_ATTR_RE = re.compile(r'([a-zA-Z_:][a-zA-Z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'=<>`]+)))?')
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_RAW_SCRIPT_CLOSE_RE = re.compile(r"</script", re.IGNORECASE)


def _reject_json_constant(token: str) -> NoReturn:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _default_run_cmd(argv: Sequence[str], cwd: str | None, timeout: float) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


@dataclass(frozen=True)
class ToolContext:
    """Injectable runtime boundary for tool execution against a target repo."""

    repo_root: Path
    plugin_root: Path
    session_dir: Path | None = None
    run_cmd: CmdRunner = _default_run_cmd


def _tool_result(
    structured: Mapping[str, Any],
    *,
    is_error: bool = False,
    meta: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
        "structuredContent": dict(structured),
        "isError": is_error,
    }
    if meta is not None:
        out["_meta"] = dict(meta)
    return out


def _require_bool(val: Any, field: str, default: bool = False) -> bool:
    if val is None:
        return default
    if not isinstance(val, bool):
        raise ToolInputError(f"Field '{field}' must be a boolean")
    return val


def _run_json_subprocess(ctx: ToolContext, argv: Sequence[str]) -> dict[str, Any]:
    rc, out, err = ctx.run_cmd(argv, str(ctx.repo_root), SUBPROCESS_TIMEOUT_SEC)
    parsed: Any = None
    stripped = out.strip()
    if stripped:
        try:
            parsed = json.loads(stripped, parse_constant=_reject_json_constant)
        except (json.JSONDecodeError, ValueError, RecursionError):
            parsed = None
    payload: dict[str, Any] = {"ok": rc == 0, "exitCode": rc, "report": parsed, "stderr": err.strip()}
    if parsed is None and stripped:
        payload["stdout"] = stripped
    return _tool_result(payload, is_error=(rc != 0 and parsed is None))


def _read_bounded_json_dict(path: Path) -> dict[str, Any]:
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE_BYTES:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _parse_attrs(attr_text: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in _ATTR_RE.finditer(attr_text):
        key = match.group(1).lower()
        if key not in attrs:
            attrs[key] = match.group(2) or match.group(3) or match.group(4) or ""
    return attrs


def extract_guide_data_html(html: str) -> dict[str, Any]:
    """Safely extract <script type='application/json' id='guide-data'> without code execution."""
    matches: list[str] = []
    pos = 0
    while True:
        open_match = _SCRIPT_OPEN_RE.search(html, pos)
        if open_match is None:
            break
        attrs = _parse_attrs(open_match.group(1) or "")
        close_match = _SCRIPT_CLOSE_RE.search(html, open_match.end())
        if close_match is None:
            raise ToolInputError(f"Unclosed <script> tag at offset {open_match.start()}")
        body = html[open_match.end() : close_match.start()].strip()
        pos = close_match.end()
        if "src" in attrs:
            continue
        if attrs.get("type", "").split(";")[0].strip().lower() == "application/json" and attrs.get("id") == "guide-data":
            matches.append(body)

    if len(matches) != 1:
        msg = 'Missing <script type="application/json" id="guide-data"> data island' if not matches else "Multiple guide-data blocks found"
        raise ToolInputError(msg)
    raw_body = matches[0]
    if not raw_body:
        raise ToolInputError("Empty guide-data JSON block")
    if _RAW_SCRIPT_CLOSE_RE.search(raw_body):
        raise ToolInputError('Raw "</script" sequence is forbidden inside guide-data')
    if "<!--" in raw_body:
        raise ToolInputError('Raw "<!--" sequence is forbidden inside guide-data')
    try:
        parsed = json.loads(raw_body, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ToolInputError(f"Invalid JSON in guide-data: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ToolInputError("guide-data must contain a JSON object")
    nodes, edges, scenarios = (parsed.get("nodes", parsed.get("NODES")), parsed.get("edges", parsed.get("EDGES")), parsed.get("scenarios", parsed.get("SCENARIOS")))
    if not (isinstance(nodes, list) and isinstance(edges, list) and isinstance(scenarios, list)):
        raise ToolInputError("guide-data must contain list keys: nodes, edges, scenarios")
    title_match = _TITLE_RE.search(html)
    return {"title": title_match.group(1).strip() if title_match else "Architecture Guide", "nodes": nodes, "edges": edges, "scenarios": scenarios}


def _read_contained_json_dict(root: Path, rel_path: str) -> dict[str, Any]:
    try:
        target = resolve_repo_file(root, rel_path)
    except ToolInputError:
        return {}
    return _read_bounded_json_dict(target)


def _discover_plan(repo_root: Path, state: Mapping[str, Any], explicit_plan: Any) -> dict[str, Any]:
    if explicit_plan is not None:
        return _read_bounded_json_dict(resolve_repo_file(repo_root, explicit_plan))
    state_plan = str(state.get("planPath") or "").strip()
    if state_plan:
        loaded = _read_contained_json_dict(repo_root, state_plan)
        if loaded:
            return loaded
    changes_dir = repo_root / "context" / "changes"
    if changes_dir.is_dir():
        for cand in sorted(changes_dir.glob("*/plan.json")):
            if cand.parent.name != "archive" and cand.is_file():
                rel = os.path.relpath(str(cand), str(repo_root))
                loaded = _read_contained_json_dict(repo_root, rel)
                if loaded:
                    return loaded
    return {}


def _merge_dashboard_units(state: Mapping[str, Any], plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    plan_units = [dict(u) for u in (plan.get("units") or []) if isinstance(u, Mapping)]
    state_units = [dict(u) for u in (state.get("units") or []) if isinstance(u, Mapping)]
    plan_slug = str(plan.get("changeSlug") or "").strip()
    state_slug = str(state.get("changeSlug") or "").strip()
    if plan_slug and state_slug and plan_slug != state_slug:
        state_units = []
    if not plan_units:
        return state_units
    if not state_units:
        return plan_units
    by_id = {str(u.get("id", "")): u for u in state_units if u.get("id")}
    merged = [{**pu, **by_id.get(str(pu.get("id", "")), {})} for pu in plan_units]
    plan_ids = {str(pu.get("id", "")) for pu in plan_units}
    return [*merged, *(u for u in state_units if str(u.get("id", "")) not in plan_ids)]


def _run_validate_context(ctx: ToolContext, args: Mapping[str, Any]) -> dict[str, Any]:
    mode = args.get("mode", "active")
    if not isinstance(mode, str) or mode not in _VALID_CONTEXT_MODES:
        raise ToolInputError("mode must be 'active' or 'init'")
    strict = _require_bool(args.get("strict"), "strict", False)
    no_git_drift = _require_bool(args.get("noGitDrift"), "noGitDrift", False)
    script = ctx.plugin_root / "skills" / "repo-context" / "scripts" / "validate-context.mjs"
    argv = ["node", str(script), "--repo", str(ctx.repo_root), "--mode", mode, "--json"]
    if strict:
        argv.append("--strict")
    if no_git_drift:
        argv.append("--no-git-drift")
    return _run_json_subprocess(ctx, argv)


def _run_validate_guide(ctx: ToolContext, args: Mapping[str, Any]) -> dict[str, Any]:
    entry_path = resolve_repo_file(ctx.repo_root, args.get("entry"))
    mode = args.get("mode", "auto")
    if not isinstance(mode, str) or mode not in _VALID_GUIDE_MODES:
        raise ToolInputError("mode must be 'auto', 'single-file', or 'multi-file'")
    strict = _require_bool(args.get("strict"), "strict", False)
    lang = validate_bcp47_lang(args["lang"]) if args.get("lang") is not None else None
    script = ctx.plugin_root / "skills" / "interactive-architecture-guide" / "scripts" / "validate-guide.mjs"
    argv = ["node", str(script), "--entry", str(entry_path), "--mode", mode, "--repo", str(ctx.repo_root), "--json"]
    if lang is not None:
        argv.extend(["--lang", lang])
    if strict:
        argv.append("--strict")
    return _run_json_subprocess(ctx, argv)


def _run_doctor(ctx: ToolContext, _args: Mapping[str, Any]) -> dict[str, Any]:
    return _run_json_subprocess(ctx, [sys.executable, str(ctx.plugin_root / "plugin" / "doctor.py"), "--json"])


def _run_verify_branch(ctx: ToolContext, args: Mapping[str, Any]) -> dict[str, Any]:
    base = require_safe_id(args.get("base"), "base")
    unit = require_safe_id(args.get("unit"), "unit")
    vcs_mode = require_safe_id(args.get("vcsMode", "auto"), "vcsMode")
    if vcs_mode not in _VALID_VCS_MODES:
        raise ToolInputError("vcsMode must be 'auto', 'git', or 'jj'")
    wt_path = (
        resolve_worktree_dir(ctx.repo_root, args["worktree"], ctx.run_cmd)
        if args.get("worktree") is not None
        else ctx.repo_root.resolve()
    )
    plan_path = resolve_repo_file(ctx.repo_root, args["plan"]) if args.get("plan") is not None else None
    script = ctx.plugin_root / "skills" / "herdr-orchestrate" / "scripts" / "orch-guard.py"
    argv = [sys.executable, str(script), "verify-branch", "--base", base, "--unit", unit, "--worktree", str(wt_path), "--vcs-mode", vcs_mode]
    if plan_path is not None:
        argv.extend(["--plan", str(plan_path)])
    return _run_json_subprocess(ctx, argv)


def _run_hud_dashboard(ctx: ToolContext, args: Mapping[str, Any]) -> dict[str, Any]:
    state = _read_contained_json_dict(ctx.repo_root, ".orchestrator/state.json")
    plan = _discover_plan(ctx.repo_root, state, args.get("plan"))
    finops = _read_contained_json_dict(ctx.session_dir, "finops.json") if ctx.session_dir is not None else {}
    units = _merge_dashboard_units(state, plan)
    total = len(units)
    done = sum(1 for u in units if str(u.get("status", "")) in _DONE_STATUSES)
    active = sum(1 for u in units if str(u.get("status", "")) in _ACTIVE_STATUSES)
    blocked = sum(1 for u in units if str(u.get("status", "")) in _BLOCKED_STATUSES)
    payload = {
        "changeSlug": str(state.get("changeSlug") or plan.get("changeSlug") or ""),
        "tier": str(state.get("tier") or plan.get("tier") or ""),
        "leadShift": state.get("leadShift"),
        "statePresent": bool(state),
        "planPresent": bool(plan),
        "summary": {
            "total": total, "done": done, "active": active, "blocked": blocked,
            "pending": max(0, total - done - active - blocked),
            "progressPct": round((done / total) * 100) if total else 0,
        },
        "units": units,
        "finops": finops,
    }
    return _tool_result(payload, meta={"ui": {"resourceUri": HUD_DASHBOARD_URI}})


def _run_architecture_guide(ctx: ToolContext, args: Mapping[str, Any]) -> dict[str, Any]:
    entry_path = resolve_repo_file(ctx.repo_root, args.get("entry"))
    try:
        html = entry_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ToolInputError(f"Unable to read UTF-8 guide HTML: {exc}") from exc
    extracted = extract_guide_data_html(html)
    rel = os.path.relpath(str(entry_path), os.path.realpath(str(ctx.repo_root)))
    return _tool_result({"entry": rel.replace(os.sep, "/"), **extracted}, meta={"ui": {"resourceUri": ARCHITECTURE_GUIDE_URI}})


_TOOL_DISPATCH = {
    "sdd_validate_context": _run_validate_context,
    "sdd_validate_guide": _run_validate_guide,
    "sdd_doctor": _run_doctor,
    "sdd_verify_branch": _run_verify_branch,
    "sdd_hud_dashboard": _run_hud_dashboard,
    "sdd_architecture_guide": _run_architecture_guide,
}


def execute_tool(ctx: ToolContext, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Execute one of the registered synchronous tools against ctx."""
    handler = _TOOL_DISPATCH.get(name)
    if handler is None:
        raise ToolInputError(f"Unknown tool: {name!r}")
    return handler(ctx, arguments)
