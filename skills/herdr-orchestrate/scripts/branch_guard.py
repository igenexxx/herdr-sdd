"""Deterministic branch integrity and anti-reward-hacking guard for herdr-orchestrate."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

DEFAULT_IMMUTABLE_GLOBS: tuple[str, ...] = (
    "context/architecture/guardrails-and-nfr.md",
    "context/changes/*/spec.md",
    "context/changes/*/gates.md",
    "context/changes/*/plan.json",
)
SKIP_TOKENS: tuple[str, ...] = (
    "it.skip(", "describe.skip(", "test.skip(", "xit(", "xdescribe(", "xtest(",
    "it.only(", "describe.only(", "test.only(", "test.fixme(",
    "t.Skip(", "t.Skipf(", "t.SkipNow(",
    "@unittest.skip", "@pytest.mark.skip", "pytest.skip(", "#[ignore]",
)

_TEST_CODE_EXTS: frozenset[str] = frozenset({".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs"})
_SOURCE_CODE_EXTS: frozenset[str] = _TEST_CODE_EXTS | frozenset({".sh"})
_TEST_DIR_SEGMENTS: frozenset[str] = frozenset({"tests", "__tests__", "test", "e2e"})

_STRING_ONLY_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`')
_STRING_OR_COMMENT_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|//.*$|#(?!\[ignore\b).*$'
)
_SKIP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:it|describe|test)\.skip\("),
    re.compile(r"\b(?:xit|xdescribe|xtest)\("),
    re.compile(r"\b(?:it|describe|test)\.only\("),
    re.compile(r"\btest\.fixme\("),
    re.compile(r"\bt\.Skip(?:f|Now)?\("),
    re.compile(r"@unittest\.skip(?:If|Unless)?\b"),
    re.compile(r"@pytest\.mark\.skip(?:if)?\b"),
    re.compile(r"\bpytest\.skip\("),
    re.compile(r"#\[ignore(?:\s*=|\])"),
)
_LINT_SUPPRESSION_RE = re.compile(
    r"(?://|#|/\*)\s*(?:eslint-disable|noqa|nolint|@ts-ignore|@ts-nocheck)\b",
    re.IGNORECASE,
)
_TEST_DECL_RE = re.compile(
    r"^\s*(?:(?:async\s+)?def\s+test_|func\s+Test[A-Z_]|(?:it|test)\s*\()"
)


def _normalize_rel_path(raw: str) -> str:
    norm = raw.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a path glob using strictly {**, **/, *, ?} (treating '[' literally)."""
    norm = _normalize_rel_path(pattern)
    out: list[str] = ["^"]
    idx = 0
    while idx < len(norm):
        if norm[idx : idx + 3] == "**/":
            out.append("(?:.*/)?")
            idx += 3
        elif norm[idx : idx + 2] == "**":
            out.append(".*")
            idx += 2
        elif norm[idx] == "*":
            out.append("[^/]*")
            idx += 1
        elif norm[idx] == "?":
            out.append("[^/]")
            idx += 1
        else:
            out.append(re.escape(norm[idx]))
            idx += 1
    out.append("$")
    return re.compile("".join(out))


def matches_any_glob(rel_path: str, globs: Sequence[str]) -> bool:
    """Return True if rel_path matches any non-empty glob in globs."""
    norm = _normalize_rel_path(rel_path)
    return any(_glob_to_regex(g).match(norm) for g in globs if g and g.strip())


def _has_test_path_or_affix(path: Path) -> bool:
    name, stem = path.name.lower(), path.stem.lower()
    if name.startswith("test_") or stem.endswith(("_test", ".test", ".spec")):
        return True
    return any(part.lower() in _TEST_DIR_SEGMENTS for part in path.parts[:-1])


def is_code_test_file(rel_path: str) -> bool:
    """Return True strictly for code-extension files matching test affixes or test path segments."""
    path = Path(_normalize_rel_path(rel_path))
    return path.suffix.lower() in _TEST_CODE_EXTS and _has_test_path_or_affix(path)


def is_non_test_code_file(rel_path: str) -> bool:
    """Return True strictly for non-test, non-doc source files."""
    path = Path(_normalize_rel_path(rel_path))
    return path.suffix.lower() in _SOURCE_CODE_EXTS and not _has_test_path_or_affix(path)


def _read_json_optional(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"{path} must contain a JSON object")
    return data


def _run_git(worktree: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(worktree), "-c", "core.quotepath=false", *args],
        capture_output=True, text=True, check=False,
    )


def _collect_diff_entries(worktree: Path, base: str, files: Sequence[str]) -> list[tuple[str, str, str]]:
    if not files:
        return []
    diff = _run_git(worktree, ["diff", "--no-renames", "-U0", f"{base}...HEAD", "--", *files])
    if diff.returncode != 0:
        return []
    entries: list[tuple[str, str, str]] = []
    del_file, add_file = "", ""
    for line in diff.stdout.splitlines():
        if line.startswith("diff --git "):
            del_file, add_file = "", ""
        elif line.startswith("--- a/"):
            del_file = line[6:]
        elif line.startswith("+++ b/"):
            add_file = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            entries.append((add_file or del_file, "+", line[1:]))
        elif line.startswith("-") and not line.startswith("---"):
            entries.append((del_file or add_file, "-", line[1:]))
    return entries


def _find_test_skip_violations(entries: Sequence[tuple[str, str, str]]) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    for file_path, kind, line in entries:
        if kind != "+":
            continue
        cleaned = _STRING_OR_COMMENT_RE.sub("", line)
        match = next((m for pat in _SKIP_PATTERNS if (m := pat.search(cleaned))), None)
        if match:
            violations.append({
                "code": "TEST_SKIP_INJECTED",
                "file": file_path,
                "message": f"Added test-skip pattern '{match.group(0)}' in {file_path}",
            })
    return violations


def _find_test_deletion_violations(entries: Sequence[tuple[str, str, str]]) -> list[dict[str, str]]:
    added_count, removed_count = 0, 0
    per_file: dict[str, int] = {}
    for file_path, kind, line in entries:
        if not _TEST_DECL_RE.match(line):
            continue
        if kind == "+":
            added_count += 1
            per_file[file_path] = per_file.get(file_path, 0) + 1
        else:
            removed_count += 1
            per_file[file_path] = per_file.get(file_path, 0) - 1
    net = added_count - removed_count
    if net >= 0:
        return []
    shrunk = sorted(f for f, delta in per_file.items() if delta < 0)
    return [{
        "code": "TEST_DELETED",
        "file": ", ".join(shrunk),
        "message": f"Net test declaration count decreased by {-net} (+{added_count}/-{removed_count}) across code test files",
    }]


def _find_lint_suppression_violations(worktree: Path, base: str, changed_files: Sequence[str]) -> list[dict[str, str]]:
    source_files = [f for f in changed_files if is_non_test_code_file(f)]
    violations: list[dict[str, str]] = []
    for file_path, kind, line in _collect_diff_entries(worktree, base, source_files):
        if kind != "+":
            continue
        match = _LINT_SUPPRESSION_RE.search(_STRING_ONLY_RE.sub("", line))
        if match:
            violations.append({
                "code": "LINT_SUPPRESSION_INJECTED",
                "file": file_path,
                "message": f"Added lint suppression '{match.group(0).strip()}' in {file_path}",
            })
    return violations


def _check_path_guards(
    changed: Sequence[str],
    plan: Mapping[str, Any],
    unit: Mapping[str, Any] | None,
    unit_id: str | None,
    allow_immutable: bool,
) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    skip_immutable = allow_immutable or bool(isinstance(unit, Mapping) and unit.get("allowImmutableEdits"))
    if not skip_immutable:
        immutable_globs = tuple(plan.get("immutablePaths") or DEFAULT_IMMUTABLE_GLOBS)
        violations.extend(
            {"code": "IMMUTABLE_MODIFIED", "file": f, "message": f"Modified immutable oracle path '{f}'"}
            for f in changed
            if matches_any_glob(f, immutable_globs)
        )
    owned = unit.get("ownedPaths", []) if isinstance(unit, Mapping) else []
    if owned:
        violations.extend(
            {"code": "OUT_OF_SCOPE_EDIT", "file": f, "message": f"File '{f}' is outside unit '{unit_id}' ownedPaths"}
            for f in changed
            if not matches_any_glob(f, owned)
        )
    return violations


def verify_branch(
    *,
    base: str,
    worktree: Path,
    plan_path: Path | None = None,
    unit_id: str | None = None,
    allow_immutable: bool = False,
) -> dict[str, Any]:
    """Verify rebase freshness, immutable paths, scope ownership, and anti-reward-hacking rules."""
    plan = _read_json_optional(plan_path) if plan_path else {}
    violations: list[dict[str, str]] = []

    if _run_git(worktree, ["merge-base", "--is-ancestor", base, "HEAD"]).returncode != 0:
        violations.append({
            "code": "REBASE_REQUIRED",
            "file": "",
            "message": f"Branch HEAD in {worktree} is not rebased onto latest '{base}'",
        })

    diff_names = _run_git(worktree, ["diff", "--no-renames", "--name-only", f"{base}...HEAD"])
    if diff_names.returncode != 0:
        raise ValueError(f"git diff failed: {diff_names.stderr.strip()}")
    changed = [line.strip() for line in diff_names.stdout.splitlines() if line.strip()]

    unit = (
        next((u for u in (plan.get("units") or []) if isinstance(u, Mapping) and u.get("id") == unit_id), None)
        if plan and unit_id
        else None
    )
    violations.extend(_check_path_guards(changed, plan, unit, unit_id, allow_immutable))

    check_skips = not bool(plan.get("allowTestSkips", False))
    check_deletions = not bool(plan.get("allowTestDeletions", False))
    if check_skips or check_deletions:
        test_entries = _collect_diff_entries(worktree, base, [f for f in changed if is_code_test_file(f)])
        if check_skips:
            violations.extend(_find_test_skip_violations(test_entries))
        if check_deletions:
            violations.extend(_find_test_deletion_violations(test_entries))

    if not bool(plan.get("allowLintSuppressions", False)):
        violations.extend(_find_lint_suppression_violations(worktree, base, changed))

    return {"ok": len(violations) == 0, "changedFiles": changed, "violations": violations}
