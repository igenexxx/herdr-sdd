"""Tool JSON schemas and strict repository path / ID containment guards."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from .elicitation import APPROVAL_ACTION_KINDS
from .ui_apps import ARCHITECTURE_GUIDE_URI, HUD_DASHBOARD_URI

__all__ = [
    "APPROVAL_ACTION_KINDS",
    "MAX_FILE_BYTES",
    "TOOL_NAMES",
    "CmdRunner",
    "ToolInputError",
    "list_tool_definitions",
    "require_safe_id",
    "resolve_repo_file",
    "resolve_worktree_dir",
    "safe_id",
    "validate_bcp47_lang",
]

CmdRunner = Callable[[Sequence[str], str | None, float], tuple[int, str, str]]

MAX_FILE_BYTES = 5 * 1024 * 1024
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_%][A-Za-z0-9_%:./-]{0,127}\Z", re.ASCII)
_BCP47_RE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})?\Z", re.ASCII)
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


class ToolInputError(ValueError):
    """Raised when tool arguments fail schema, ID, or path-containment checks."""


def safe_id(raw: Any) -> str | None:
    """Validate an identifier strictly against ^[A-Za-z0-9_%][A-Za-z0-9_%:./-]{0,127}$ (no '..')."""
    if not isinstance(raw, str) or not raw or ".." in raw:
        return None
    return raw if _SAFE_ID_RE.fullmatch(raw) else None


def require_safe_id(raw: Any, field: str) -> str:
    val = safe_id(raw)
    if val is None:
        raise ToolInputError(f"Invalid or unsafe {field}: {raw!r}")
    return val


def validate_bcp47_lang(raw: Any) -> str:
    if not isinstance(raw, str) or not _BCP47_RE.fullmatch(raw):
        raise ToolInputError(f"Invalid BCP-47 language tag: {raw!r}")
    return raw


def resolve_repo_file(repo_root: Path, raw_path: Any, *, max_bytes: int = MAX_FILE_BYTES) -> Path:
    """Resolve raw_path via realpath strictly inside repo_root as a regular file <= max_bytes."""
    if not isinstance(raw_path, str):
        raise ToolInputError("File path argument must be a string")
    cleaned = raw_path.strip()
    if not cleaned or _CTRL_RE.search(cleaned) or _SCHEME_RE.match(cleaned) or cleaned.startswith("-"):
        raise ToolInputError(f"Invalid or unsafe file path: {raw_path!r}")
    if any(part == ".." for part in Path(cleaned).parts):
        raise ToolInputError(f"Parent directory traversal ('..') is forbidden: {raw_path!r}")
    raw_name = Path(cleaned).name
    if not raw_name or raw_name in (".", "..") or raw_name.startswith("-"):
        raise ToolInputError(f"Rejected unsafe filename: {raw_path!r}")

    real_repo = os.path.realpath(str(repo_root))
    cand = Path(cleaned) if Path(cleaned).is_absolute() else (Path(real_repo) / cleaned)
    real_target = os.path.realpath(str(cand))
    try:
        inside = os.path.commonpath([real_repo, real_target]) == real_repo and real_target != real_repo
    except ValueError:
        inside = False
    if not inside:
        raise ToolInputError(f"Path escapes repository root: {raw_path!r}")
    resolved = Path(real_target)
    if resolved.name.startswith("-"):
        raise ToolInputError(f"Rejected unsafe resolved basename: {resolved.name!r}")
    try:
        st = os.stat(real_target)
    except OSError as exc:
        raise ToolInputError(f"File not found: {raw_path!r}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise ToolInputError(f"Target is not a regular file: {raw_path!r}")
    if st.st_size > max_bytes:
        raise ToolInputError(f"File exceeds {max_bytes} byte safety cap: {raw_path!r}")
    return resolved


_WORKTREE_ESCAPE_MSG = "Worktree escapes repository and is not a linked worktree"


def _registered_git_worktrees(real_repo: str, run_cmd: CmdRunner) -> frozenset[str]:
    """Query git from the trusted repository root for all registered worktree realpaths."""
    rc, out, _ = run_cmd(["git", "-C", real_repo, "worktree", "list", "--porcelain"], real_repo, 5.0)
    if rc != 0 or not out:
        return frozenset()
    worktrees: set[str] = set()
    for line in out.splitlines():
        if line.startswith("worktree "):
            raw_path = line[len("worktree ") :]
            if raw_path.strip():
                worktrees.add(os.path.realpath(raw_path))
    return frozenset(worktrees)


def resolve_worktree_dir(repo_root: Path, raw_worktree: Any, run_cmd: CmdRunner) -> Path:
    """Resolve a worktree directory inside repo_root OR registered via git worktree list."""
    if not isinstance(raw_worktree, str):
        raise ToolInputError("worktree argument must be a string")
    cleaned = raw_worktree.strip()
    if not cleaned or _CTRL_RE.search(cleaned) or _SCHEME_RE.match(cleaned) or cleaned.startswith("-"):
        raise ToolInputError(f"Invalid worktree path: {raw_worktree!r}")
    real_repo = os.path.realpath(str(repo_root))
    raw_p = Path(cleaned).expanduser()
    cand = raw_p if raw_p.is_absolute() else (Path(real_repo) / raw_p)
    real_wt = os.path.realpath(str(cand))
    try:
        inside = os.path.commonpath([real_repo, real_wt]) == real_repo
    except ValueError:
        inside = False
    if inside:
        if not os.path.isdir(real_wt):
            raise ToolInputError(f"Worktree directory does not exist: {raw_worktree!r}")
        if Path(real_wt).name.startswith("-"):
            raise ToolInputError(f"Rejected unsafe worktree basename: {raw_worktree!r}")
        return Path(real_wt)
    registered_worktrees = _registered_git_worktrees(real_repo, run_cmd)
    if real_wt in registered_worktrees and os.path.isdir(real_wt):
        if Path(real_wt).name.startswith("-"):
            raise ToolInputError(f"Rejected unsafe worktree basename: {raw_worktree!r}")
        return Path(real_wt)
    raise ToolInputError(_WORKTREE_ESCAPE_MSG)


def list_tool_definitions() -> list[dict[str, Any]]:
    """Return MCP tools/list metadata for all 7 zero-duplication Herdr SDD tools."""
    return [
        {
            "name": "sdd_validate_context",
            "description": "Validate repo-context canonical docs, change packs, and CTX-001..017 rules.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["active", "init"], "default": "active"},
                    "strict": {"type": "boolean", "default": False},
                    "noGitDrift": {"type": "boolean", "default": False},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "sdd_validate_guide",
            "description": "Validate an interactive architecture guide HTML file against GDE-001..006.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "entry": {"type": "string", "description": "Repo-relative path to guide HTML file."},
                    "mode": {"type": "string", "enum": ["auto", "single-file", "multi-file"], "default": "auto"},
                    "lang": {"type": "string", "description": "Optional expected BCP-47 language tag."},
                    "strict": {"type": "boolean", "default": False},
                },
                "required": ["entry"],
                "additionalProperties": False,
            },
        },
        {
            "name": "sdd_doctor",
            "description": "Run 24-harness, sandbox, plugin, and prerequisite diagnostics (plugin/doctor.py --json).",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "sdd_verify_branch",
            "description": "Verify branch rebase freshness, scope, immutable paths, and test integrity via orch-guard.py.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "base": {"type": "string", "description": "Base branch or ref."},
                    "unit": {"type": "string", "description": "Unit ID to verify."},
                    "worktree": {"type": "string", "description": "Optional worktree path (in-repo or linked worktree)."},
                    "plan": {"type": "string", "description": "Optional repo-relative path to plan.json."},
                    "vcsMode": {"type": "string", "enum": ["auto", "git", "jj"], "default": "auto"},
                },
                "required": ["base", "unit"],
                "additionalProperties": False,
            },
        },
        {
            "name": "sdd_hud_dashboard",
            "description": "Read-only SDD HUD dashboard combining .orchestrator/state.json, plan.json, and optional finops.json.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "plan": {"type": "string", "description": "Optional repo-relative path to plan.json."},
                },
                "additionalProperties": False,
            },
            "_meta": {"ui": {"resourceUri": HUD_DASHBOARD_URI}},
        },
        {
            "name": "sdd_architecture_guide",
            "description": "Extract structured architecture graph JSON from a single-file guide HTML without executing code.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "entry": {"type": "string", "description": "Repo-relative path to single-file guide HTML."},
                },
                "required": ["entry"],
                "additionalProperties": False,
            },
            "_meta": {"ui": {"resourceUri": ARCHITECTURE_GUIDE_URI}},
        },
        {
            "name": "sdd_request_approval",
            "description": "Request explicit human approval via MCP Elicitation for guarded high-risk actions.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "actionKind": {"type": "string", "enum": sorted(APPROVAL_ACTION_KINDS)},
                    "summary": {"type": "string", "minLength": 1, "maxLength": 500},
                    "proposedBudgetUsd": {"type": "number", "exclusiveMinimum": 0},
                },
                "required": ["actionKind", "summary"],
                "additionalProperties": False,
            },
        },
    ]


TOOL_NAMES: frozenset[str] = frozenset(t["name"] for t in list_tool_definitions())
