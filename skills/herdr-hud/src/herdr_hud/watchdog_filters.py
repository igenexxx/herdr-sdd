"""3-state unified diff filter and quota/retry matchers for MarathonWatchdog."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

TERMINAL_UNIT_STATUSES = frozenset({"merged", "done", "skipped", "failed"})

_MIN_QUOTA_COOLDOWN_SEC = 30
_RETRY_IN_RE = re.compile(
    r"\bretry\s+in\s+(?:(?P<h>\d+)\s*(?:hours?|hrs?|h)(?![a-z]))?\s*"
    r"(?:(?P<m>\d+)\s*(?:minutes?|mins?|m)(?![a-z]))?\s*"
    r"(?:(?P<s>\d+)\s*(?:seconds?|secs?|s)(?![a-z]))?",
    re.IGNORECASE,
)
_RETRY_AFTER_RE = re.compile(
    r"\bretry-after\s*(?:[:=]\s*|\s+)(\d+)\s*(?:seconds?|secs?|s)?(?![a-z])",
    re.IGNORECASE,
)

_DIFF_HEADER_START_RE = re.compile(r"^\s*(?:diff --git |---\s+(?:a/|/dev/null))")
_DIFF_HEADER_CONT_RE = re.compile(
    r"^\s*(?:index |new file|deleted file|old mode|new mode|similarity |dissimilarity |rename |copy |Binary files )"
)
_DIFF_PLUS_HEADER_RE = re.compile(r"^\s*\+\+\+\s+(?:b/|/dev/null)")
_HUNK_HEADER_RE = re.compile(r"^\s*@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_SHELL_PROMPT_RE = re.compile(r"^\s*[$❯>#](?:\s|$)")

_OUTSIDE = 0
_HEADER = 1
_HUNK_UNCOUNTED = 2
_HUNK_COUNTED = 3


def _parse_hunk_counts(match: re.Match[str]) -> tuple[int, int]:
    old_cnt = int(match.group(2)) if match.group(2) is not None else 1
    new_cnt = int(match.group(4)) if match.group(4) is not None else 1
    return old_cnt, new_cnt


def _step_counted_hunk(line: str, stripped: str, rem_old: int, rem_new: int) -> tuple[bool, int, int]:
    """Consume one counted-hunk line; return (consumed, new_rem_old, new_rem_new)."""
    if not stripped:
        if rem_old > 0 and rem_new > 0:
            return True, rem_old - 1, rem_new - 1
        return False, 0, 0
    if stripped.startswith("\\ "):
        return True, rem_old, rem_new
    if stripped[0] == "-" and rem_old > 0:
        return True, rem_old - 1, rem_new
    if stripped[0] == "+" and rem_new > 0:
        return True, rem_old, rem_new - 1
    if line[0] in (" ", "\t") and rem_old > 0 and rem_new > 0:
        return True, rem_old - 1, rem_new - 1
    return False, 0, 0


def _try_enter_diff(line: str) -> tuple[int, int, int] | None:
    if _DIFF_HEADER_START_RE.match(line):
        return _HEADER, 0, 0
    if _DIFF_PLUS_HEADER_RE.match(line):
        return _HUNK_UNCOUNTED, 0, 0
    if m := _HUNK_HEADER_RE.match(line):
        rem_old, rem_new = _parse_hunk_counts(m)
        return (_HUNK_COUNTED if (rem_old > 0 or rem_new > 0) else _OUTSIDE), rem_old, rem_new
    return None


def filter_non_diff_lines(text: str) -> list[str]:
    """Return non-empty stripped lines outside unified diffs while preserving bulleted errors."""
    out: list[str] = []
    state = _OUTSIDE
    rem_old = 0
    rem_new = 0

    for line in text.splitlines():
        stripped = line.lstrip()
        if state == _HUNK_COUNTED:
            consumed, rem_old, rem_new = _step_counted_hunk(line, stripped, rem_old, rem_new)
            if consumed:
                continue
            state = _OUTSIDE
        elif state == _HUNK_UNCOUNTED:
            if not stripped:
                state = _OUTSIDE
                continue
            if entered := _try_enter_diff(line):
                state, rem_old, rem_new = entered
                continue
            if _SHELL_PROMPT_RE.match(line):
                state = _OUTSIDE
            elif stripped.startswith("\\ ") or stripped[0] in ("+", "-") or line[0] in (" ", "\t"):
                continue
            else:
                state = _OUTSIDE
        elif state == _HEADER:
            if _DIFF_HEADER_CONT_RE.match(line):
                continue
            if entered := _try_enter_diff(line):
                state, rem_old, rem_new = entered
                continue
            state = _OUTSIDE

        if not stripped:
            continue
        if entered := _try_enter_diff(line):
            state, rem_old, rem_new = entered
            continue
        out.append(stripped)
    return out


def _match_quota_hit(text: str, patterns: tuple[str, ...]) -> str:
    lowered = tuple(pat.lower() for pat in patterns)
    for line in reversed(filter_non_diff_lines(text)):
        low = line.lower()
        if any(pat in low for pat in lowered):
            return line[:160]
    return ""


def _tail_from_hit(tail: str, hit: str) -> str:
    lines = filter_non_diff_lines(tail)
    for idx in range(len(lines) - 1, -1, -1):
        if lines[idx][:160] == hit:
            return "\n".join(lines[idx:])
    return hit


def _parse_quota_cooldown_sec(text: str, *, default_sec: int, max_sec: int) -> int:
    """Parse relative retry duration from error text, clamped to [30, max_sec]."""
    if m := _RETRY_AFTER_RE.search(text):
        return max(_MIN_QUOTA_COOLDOWN_SEC, min(int(m.group(1)), max_sec))
    for m in _RETRY_IN_RE.finditer(text):
        h, mins, s = m.group("h"), m.group("m"), m.group("s")
        if h is not None or mins is not None or s is not None:
            total = int(h or 0) * 3600 + int(mins or 0) * 60 + int(s or 0)
            return max(_MIN_QUOTA_COOLDOWN_SEC, min(total, max_sec))
    return default_sec


def _jj_fingerprint(wt_path: Path) -> str:
    """Compute a compact SHA-1 fingerprint for a Jujutsu (.jj) workspace."""
    commit_id = ""
    try:
        proc = subprocess.run(
            ["jj", "-R", str(wt_path), "--ignore-working-copy", "log", "--no-graph", "-r", "@", "-T", "commit_id"],
            capture_output=True, text=True, timeout=0.5, check=False,
        )
        if proc.returncode == 0:
            commit_id = proc.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        pass
    checkout_meta = ""
    checkout_path = wt_path / ".jj" / "working_copy" / "checkout"
    try:
        if checkout_path.is_file() and os.access(checkout_path, os.R_OK):
            st = checkout_path.stat()
            checkout_meta = f"{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        pass
    if not commit_id and not checkout_meta:
        return ""
    return hashlib.sha1(f"{commit_id}\n{checkout_meta}".encode("utf-8", errors="ignore")).hexdigest()[:12]


def default_git_fingerprint(worktree: str) -> str:
    """Compute a compact SHA-1 fingerprint of HEAD + porcelain status (git) or @ + checkout (jj)."""
    if not worktree:
        return ""
    wt_path = Path(worktree)
    try:
        if not wt_path.is_dir():
            return ""
        is_jj = (wt_path / ".jj").is_dir()
    except (OSError, ValueError):
        return ""
    if is_jj:
        return _jj_fingerprint(wt_path)
    try:
        head = subprocess.run(["git", "-C", worktree, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=0.5, check=False)
        if head.returncode != 0 or not head.stdout.strip():
            return ""
        stat = subprocess.run(["git", "-C", worktree, "status", "--porcelain"], capture_output=True, text=True, timeout=0.5, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    if stat.returncode != 0:
        return ""
    return hashlib.sha1(f"{head.stdout.strip()}\n{stat.stdout}".encode("utf-8", errors="ignore")).hexdigest()[:12]


def _pane_revision(snapshot: Mapping[str, Any], pane_id: str) -> int:
    for pane in snapshot.get("panes", []):
        if isinstance(pane, Mapping) and str(pane.get("pane_id", "")) == pane_id:
            return int(pane.get("revision", 0))
    return 0


def _all_units_terminal(orch_state: Mapping[str, Any]) -> bool:
    if str(orch_state.get("status", "")).lower() == "completed":
        return True
    units = orch_state.get("units")
    if not isinstance(units, list) or not units:
        return False
    return all(isinstance(u, Mapping) and str(u.get("status", "")) in TERMINAL_UNIT_STATUSES for u in units)
