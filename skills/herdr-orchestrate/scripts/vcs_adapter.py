"""Pluggable VCS adapter (Git worktree + Jujutsu jj workspace) for herdr-orchestrate."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

__all__ = [
    "EXCLUDED_HOOK_FILES", "IGNORED_DIRTY_PREFIXES", "VALID_VCS_MODES",
    "GitVcsAdapter", "JjVcsAdapter", "VcsAdapter", "VcsError", "VcsRunnerFn",
    "create_vcs_adapter", "detect_vcs_mode", "exec_vcs_cmd", "find_repo_root",
    "normalize_rel_path", "resolve_git_common_dir", "resolve_jj_repo_dir",
    "validate_op_id", "validate_vcs_ref", "vcs_rollback",
]

VcsRunnerFn = Callable[[list[str], float, str | None], tuple[int, str, str]]
VALID_VCS_MODES: tuple[str, ...] = ("auto", "git", "jj")
EXCLUDED_HOOK_FILES: frozenset[str] = frozenset({
    ".agents/hooks.json", ".claude/settings.local.json", ".github/hooks/herdr-sdd-guard.json",
})
IGNORED_DIRTY_PREFIXES: tuple[str, ...] = (".orchestrator", ".evidence")
_ACTIVE_STATUSES: frozenset[str] = frozenset({"running", "briefed", "review", "active", "in_progress"})
_VCS_REF_RE, _OP_ID_RE = re.compile(r"^[A-Za-z0-9._/-]{1,128}$"), re.compile(r"^[0-9a-f]{4,128}$")
_JJ_BRACED_RE, _DIFF_PATH_RE = re.compile(r"^(.*)\{(.*?)\s*=>\s*(.*?)\}(.*)$"), re.compile(r"^(?:--- a/|\+\+\+ b/)(.+)$", re.MULTILINE)


class VcsError(RuntimeError):
    """Raised when a VCS command fails or violates safety preconditions."""


def normalize_rel_path(raw: str) -> str:
    norm = re.sub(r"/+", "/", raw.strip().replace("\\", "/"))
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _is_ignored_dir(rel: str) -> bool:
    return any(rel == p or rel.startswith(f"{p}/") for p in IGNORED_DIRTY_PREFIXES)


def validate_vcs_ref(raw: str, *, label: str = "ref") -> str:
    c = raw.strip() if isinstance(raw, str) else ""
    if not c or c.startswith(("-", "/")) or c.endswith("/") or c == "." or ".." in c or "//" in c or not _VCS_REF_RE.match(c):
        raise ValueError(f"Invalid {label}: {raw!r}")
    return c


def validate_op_id(raw: str) -> str:
    if not isinstance(raw, str) or not _OP_ID_RE.match(raw.strip()):
        raise ValueError(f"Invalid op_id: {raw!r}")
    return raw.strip()


def exec_vcs_cmd(
    cmd: Sequence[str], *, timeout: float = 30.0, cwd: str | None = None, runner: VcsRunnerFn | None = None,
) -> tuple[int, str, str]:
    try:
        if runner is not None:
            return runner(list(cmd), timeout, cwd)
        proc = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
        return (proc.returncode, proc.stdout or "", proc.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (127, "", str(exc))


def resolve_jj_repo_dir(worktree: Path) -> tuple[Path, Path, bool]:
    """Resolve (primary_repo_root, jj_repo_dir, is_secondary_workspace) for a jj workspace."""
    jj_dir = worktree / ".jj"
    if not jj_dir.is_dir():
        raise VcsError(f"Not a jj workspace (missing .jj directory): {worktree}")
    repo_entry = jj_dir / "repo"
    if repo_entry.is_file():
        raw = repo_entry.read_text(encoding="utf-8").strip()
        if not raw:
            raise VcsError(f"Empty .jj/repo pointer file in {worktree}")
        jj_repo = Path(os.path.realpath(str(Path(raw) if Path(raw).is_absolute() else (jj_dir / raw))))
        primary, secondary = (jj_repo.parent.parent if (jj_repo.name == "repo" and jj_repo.parent.name == ".jj") else jj_repo.parent), True
    else:
        real_jj = Path(os.path.realpath(str(jj_dir)))
        primary, jj_repo, secondary = real_jj.parent, real_jj / "repo", False
    if not jj_repo.is_dir():
        raise VcsError(f"Missing .jj/repo directory: {jj_repo}")
    return (primary, jj_repo, secondary)


def resolve_git_common_dir(worktree: Path, *, runner: VcsRunnerFn | None = None) -> Path:
    """Return canonicalized <git-common-dir> for a git worktree."""
    rc, out, err = exec_vcs_cmd(["git", "-C", str(worktree), "rev-parse", "--git-common-dir"], timeout=10.0, runner=runner)
    if rc != 0 or not out.strip():
        raise ValueError(f"Failed to resolve git-common-dir for {worktree}: {err.strip()}")
    raw = Path(out.strip())
    return Path(os.path.realpath(str(raw if raw.is_absolute() else (worktree / raw))))


def _walk_vcs_marker(start: Path) -> tuple[str, Path] | None:
    cur = Path(os.path.realpath(str(start)))
    for cand in (p := cur.parent if cur.is_file() else cur, *p.parents):
        if (cand / ".jj").is_dir():
            return ("jj", cand)
        if (cand / ".git").exists():
            return ("git", cand)
    return None


def find_repo_root(start: Path) -> Path:
    for origin in (start, Path.cwd()):
        if hit := _walk_vcs_marker(origin):
            return resolve_jj_repo_dir(hit[1])[0] if hit[0] == "jj" else hit[1]
        rc, out, _ = exec_vcs_cmd(["git", "-C", str(origin), "rev-parse", "--show-toplevel"], timeout=10.0)
        if rc == 0 and out.strip():
            return Path(os.path.realpath(out.strip()))
    return Path(os.path.realpath(str(start)))


def detect_vcs_mode(repo_root: Path, explicit_mode: str = "auto") -> str:
    mode = "auto" if explicit_mode is None else (explicit_mode.strip().lower() if isinstance(explicit_mode, str) else "")
    if mode not in VALID_VCS_MODES:
        raise ValueError(f"Invalid vcsMode: {explicit_mode!r}")
    return mode if mode != "auto" else ((hit := _walk_vcs_marker(repo_root)) and hit[0] or "git")


@runtime_checkable
class VcsAdapter(Protocol):
    mode: str
    def create_workspace(self, repo: Path, wt: Path, name: str, base: str) -> None: ...
    def remove_workspace(self, repo: Path, wt: Path, name: str) -> None: ...
    def is_rebased(self, wt: Path, base: str) -> bool: ...
    def rebase(self, wt: Path, base: str) -> None: ...
    def changed_files(self, wt: Path, base: str) -> list[str]: ...
    def dirty_files(self, wt: Path, base: str | None = None) -> list[str]: ...
    def unified_diff(self, wt: Path, base: str, files: Sequence[str]) -> str: ...
    def snapshot_op(self, wt: Path) -> dict[str, str]: ...
    def rollback(self, wt: Path, target: str, *, global_op: bool = False, state_path: Path | None = None) -> dict[str, Any]: ...


class _BaseAdapter:
    mode: str = ""
    def __init__(self, *, runner: VcsRunnerFn | None = None) -> None:
        self._runner = runner
    def _ok(self, cmd: Sequence[str], label: str) -> str:
        rc, out, err = exec_vcs_cmd(cmd, runner=self._runner)
        if rc != 0:
            raise VcsError(f"{label} failed: {err.strip() or f'exit {rc}'}")
        return out


class GitVcsAdapter(_BaseAdapter):
    """Git worktree VCS adapter."""

    mode: str = "git"

    def _cmd(self, path: Path, args: Sequence[str]) -> list[str]:
        return ["git", "-C", str(path), "-c", "core.quotepath=false", *args]

    def create_workspace(self, repo: Path, wt: Path, name: str, base: str) -> None:
        self._ok(self._cmd(repo, ["worktree", "add", "-b", validate_vcs_ref(name, label="workspace name"), str(wt), validate_vcs_ref(base, label="base ref")]), "git worktree add")

    def remove_workspace(self, repo: Path, wt: Path, name: str) -> None:
        validate_vcs_ref(name, label="workspace name")
        self._ok(self._cmd(repo, ["worktree", "remove", "--force", str(wt)]), "git worktree remove")

    def is_rebased(self, wt: Path, base: str) -> bool:
        return exec_vcs_cmd(self._cmd(wt, ["merge-base", "--is-ancestor", validate_vcs_ref(base, label="base ref"), "HEAD"]), runner=self._runner)[0] == 0

    def rebase(self, wt: Path, base: str) -> None:
        self._ok(self._cmd(wt, ["rebase", validate_vcs_ref(base, label="base ref")]), "git rebase")

    def changed_files(self, wt: Path, base: str) -> list[str]:
        out = self._ok(self._cmd(wt, ["diff", "--no-renames", "--name-only", f"{validate_vcs_ref(base, label='base ref')}...HEAD"]), "git diff")
        return [normalize_rel_path(ln) for ln in out.splitlines() if ln.strip()]

    def dirty_files(self, wt: Path, base: str | None = None) -> list[str]:
        rc, out, _ = exec_vcs_cmd(self._cmd(wt, ["status", "--porcelain", "--untracked-files=all"]), runner=self._runner)
        return [] if rc != 0 else [
            rel for ln in out.splitlines() if len(ln) >= 4
            and (rel := normalize_rel_path(ln[3:].split(" -> ")[-1].strip().strip('"'))) and not _is_ignored_dir(rel)
        ]

    def unified_diff(self, wt: Path, base: str, files: Sequence[str]) -> str:
        b = validate_vcs_ref(base, label="base ref")
        if not files:
            return ""
        rc, out, _ = exec_vcs_cmd(self._cmd(wt, ["diff", "--no-renames", "-U0", f"{b}...HEAD", "--", *files]), runner=self._runner)
        return out if rc == 0 else ""

    def snapshot_op(self, wt: Path) -> dict[str, str]:
        out = self._ok(self._cmd(wt, ["rev-parse", "HEAD"]), "git rev-parse HEAD").strip()
        if not out:
            raise VcsError("git rev-parse HEAD returned empty output")
        return {"vcsMode": "git", "commit": out}

    def rollback(self, wt: Path, target: str, *, global_op: bool = False, state_path: Path | None = None) -> dict[str, Any]:
        if global_op:
            raise ValueError("--global-op is only supported for jj workspaces")
        t = validate_vcs_ref(target, label="target ref")
        self._ok(self._cmd(wt, ["rev-parse", "--verify", "--quiet", f"{t}^{{commit}}"]), f"git verify target '{t}'")
        self._ok(self._cmd(wt, ["reset", "--hard", t]), "git reset --hard")
        return {"ok": True, "vcsMode": "git", "worktree": os.path.realpath(str(wt)), "target": t, "globalOp": False}


def _parse_jj_summary_paths(rest: str) -> list[str]:
    if m := _JJ_BRACED_RE.match(rest):
        return [p for p in (normalize_rel_path(f"{m.group(1)}{m.group(2)}{m.group(4)}"), normalize_rel_path(f"{m.group(1)}{m.group(3)}{m.group(4)}")) if p]
    if " => " in rest:
        left, right = rest.split(" => ", 1)
        return [p for p in (normalize_rel_path(left), normalize_rel_path(right)) if p]
    return [p] if (p := normalize_rel_path(rest)) else []


def _synth_del_diff(path: str, content: str) -> str:
    lines = content.splitlines()
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ /dev/null\n@@ -1,{len(lines)} +0,0 @@\n" + "".join(f"-{ln}\n" for ln in lines) if lines else ""


def _check_no_sibling_active_units(wt: Path, state_path: Path | None) -> None:
    if state_path is None:
        try:
            state_path = resolve_jj_repo_dir(wt)[0] / ".orchestrator" / "state.json"
        except VcsError:
            return
    if not state_path.is_file():
        return
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VcsError(f"Failed to read state.json for sibling check: {exc}") from exc
    if not isinstance(state, Mapping):
        raise VcsError(f"Invalid state.json at {state_path}")
    real_wt = os.path.realpath(str(wt))
    siblings = [
        str(u.get("id") or "?") for u in (state.get("units") or [])
        if isinstance(u, Mapping) and str(u.get("status", "")).lower() in _ACTIVE_STATUSES
        and (not str(u.get("worktree") or "").strip() or os.path.realpath(str(u["worktree"])) != real_wt)
    ]
    if siblings:
        raise VcsError(f"Refusing global jj op restore while sibling active unit(s) exist: {', '.join(siblings)}")


class JjVcsAdapter(_BaseAdapter):
    """Jujutsu (jj) workspace VCS adapter."""

    mode: str = "jj"

    def _cmd(self, path: Path, args: Sequence[str]) -> list[str]:
        return ["jj", "-R", str(path), *args]

    def create_workspace(self, repo: Path, wt: Path, name: str, base: str) -> None:
        self._ok(self._cmd(repo, ["workspace", "add", str(wt), "--name", validate_vcs_ref(name, label="workspace name"), "-r", validate_vcs_ref(base, label="base ref")]), "jj workspace add")

    def remove_workspace(self, repo: Path, wt: Path, name: str) -> None:
        n, real_repo, real_wt = validate_vcs_ref(name, label="workspace name"), Path(os.path.realpath(str(repo))), Path(os.path.realpath(str(wt)))
        if real_wt in {Path("/"), Path(os.path.realpath(os.path.expanduser("~"))), real_repo} or real_wt in real_repo.parents:
            raise VcsError(f"Refusing unsafe workspace directory removal: {real_wt}")
        self._ok(self._cmd(repo, ["workspace", "forget", n]), "jj workspace forget")
        (wt.unlink() if wt.is_symlink() else (shutil.rmtree(wt) if wt.is_dir() else None))

    def is_rebased(self, wt: Path, base: str) -> bool:
        b = validate_vcs_ref(base, label="base ref")
        return not self._ok(self._cmd(wt, ["log", "--no-graph", "-r", f'"{b}" ~ ::@', "-T", "commit_id"]), "jj is_rebased").strip()

    def rebase(self, wt: Path, base: str) -> None:
        b = validate_vcs_ref(base, label="base ref")
        self._ok(self._cmd(wt, ["rebase", "-s", f'roots("{b}"..@)', "-d", f'"{b}"']), "jj rebase")

    def changed_files(self, wt: Path, base: str) -> list[str]:
        out = self._ok(self._cmd(wt, ["diff", "--summary", "-r", f'"{validate_vcs_ref(base, label="base ref")}"..@']), "jj diff --summary")
        return list(dict.fromkeys(
            p for ln in out.splitlines() if len(parts := ln.strip().split(None, 1)) == 2
            for p in (_parse_jj_summary_paths(parts[1]) if parts[0] in {"R", "C"} else [normalize_rel_path(parts[1])])
            if p and p not in EXCLUDED_HOOK_FILES and not _is_ignored_dir(p)
        ))

    def dirty_files(self, wt: Path, base: str | None = None) -> list[str]:
        rev = f'("{validate_vcs_ref(base, label="base ref")}"..@) & conflict()' if base else "@ & conflict()"
        commits = self._ok(self._cmd(wt, ["log", "--no-graph", "-r", rev, "-T", "commit_id"]), "jj conflict log").split()
        rrc, rout, rerr = exec_vcs_cmd(self._cmd(wt, ["resolve", "--list"]), runner=self._runner)
        if rrc != 0 and "no conflicts" not in f"{rerr}\n{rout}".lower():
            raise VcsError(f"jj resolve --list failed: {rerr.strip() or f'exit {rrc}'}")
        paths = [] if rrc != 0 else [normalize_rel_path(re.split(r"\s{2,}|\t", ln.strip(), maxsplit=1)[0].split()[0]) for ln in rout.splitlines() if ln.strip()]
        return list(dict.fromkeys(paths)) if paths else [f"conflict:{cid}" for cid in commits]

    def _show_del(self, wt: Path, base: str, path: str) -> str:
        frc, fout, _ = exec_vcs_cmd(self._cmd(wt, ["file", "show", "-r", f'"{base}"', "--", path]), runner=self._runner)
        return _synth_del_diff(path, fout) if (frc == 0 and fout) else ""

    def unified_diff(self, wt: Path, base: str, files: Sequence[str]) -> str:
        b, norm = validate_vcs_ref(base, label="base ref"), [normalize_rel_path(f) for f in files if f and f.strip()]
        rc, out, _ = exec_vcs_cmd(self._cmd(wt, ["diff", "--git", "--context", "0", "-r", f'"{b}"..@', "--", *norm]), runner=self._runner) if norm else (1, "", "")
        if rc != 0:
            return ""
        fset, rebuilt, seen = set(norm), [], set()
        for sec in (s for s in re.split(r"(?=^diff --git )", out, flags=re.MULTILINE) if s.strip()):
            hdr = sec.split("\n@@ ", 1)[0]
            seen.update(normalize_rel_path(p) for p in _DIFF_PATH_RE.findall(hdr))
            om, nm = re.search(r"^rename from (.+)$", hdr, re.MULTILINE), re.search(r"^rename to (.+)$", hdr, re.MULTILINE)
            old_r, new_r = (normalize_rel_path(om.group(1)) if om else ""), (normalize_rel_path(nm.group(1)) if nm else "")
            if old_r:
                seen.add(old_r)
            rebuilt.append((self._show_del(wt, b, old_r) or sec) if (old_r in fset and new_r and new_r not in fset) else sec)
        rebuilt.extend(d for f in norm if f not in seen and not (wt / f).exists() and (d := self._show_del(wt, b, f)))
        return "\n".join(rebuilt)

    def snapshot_op(self, wt: Path) -> dict[str, str]:
        commit = self._ok(self._cmd(wt, ["log", "--no-graph", "-r", "@-", "-T", "commit_id"]), "jj snapshot commit").split()
        op_id = self._ok(self._cmd(wt, ["op", "log", "--limit", "1", "--no-graph", "-T", "id"]), "jj snapshot op_id").split()
        if not commit or not op_id:
            raise VcsError("jj snapshot returned empty commit or op_id")
        return {"vcsMode": "jj", "commit": commit[0], "opId": op_id[0]}

    def rollback(self, wt: Path, target: str, *, global_op: bool = False, state_path: Path | None = None) -> dict[str, Any]:
        real_wt = os.path.realpath(str(wt))
        if global_op:
            op = validate_op_id(target)
            _check_no_sibling_active_units(wt, state_path)
            self._ok(self._cmd(wt, ["op", "restore", op]), "jj op restore")
            return {"ok": True, "vcsMode": "jj", "worktree": real_wt, "target": op, "globalOp": True}
        t = validate_vcs_ref(target, label="target commit")
        if not self._ok(self._cmd(wt, ["log", "--no-graph", "-r", f'"{t}"', "-T", "commit_id"]), "jj verify target").strip():
            raise VcsError(f"Unknown jj target commit: {t!r}")
        rev = f'("{t}"..@) ~ ::(immutable() | bookmarks() | remote_bookmarks() | (working_copies() ~ @))'
        local = self._ok(self._cmd(wt, ["log", "--no-graph", "-r", rev, "-T", 'commit_id ++ "\\n"']), "jj local descendants").split()
        self._ok(self._cmd(wt, ["new", f'"{t}"']), "jj new")
        if local:
            self._ok(self._cmd(wt, ["abandon", *local]), "jj abandon")
        return {"ok": True, "vcsMode": "jj", "worktree": real_wt, "target": t, "globalOp": False}


def create_vcs_adapter(repo_root: Path, explicit_mode: str = "auto", *, runner: VcsRunnerFn | None = None) -> VcsAdapter:
    return JjVcsAdapter(runner=runner) if detect_vcs_mode(repo_root, explicit_mode) == "jj" else GitVcsAdapter(runner=runner)


def vcs_rollback(
    *, worktree: Path, target: str, vcs_mode: str = "auto", global_op: bool = False,
    state_path: Path | None = None, runner: VcsRunnerFn | None = None,
) -> dict[str, Any]:
    return create_vcs_adapter(worktree, vcs_mode, runner=runner).rollback(worktree, target, global_op=global_op, state_path=state_path)
