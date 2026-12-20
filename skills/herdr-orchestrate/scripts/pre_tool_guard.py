#!/usr/bin/env python3
"""Dialect-aware fail-closed PreToolUse guard for herdr-orchestrate workers."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from branch_guard import DEFAULT_IMMUTABLE_GLOBS, matches_any_glob

DIALECTS: tuple[str, ...] = ("agy", "claude", "copilot")
DELIVERABLE_GLOBS: tuple[str, ...] = (".orchestrator/report-*.md", ".orchestrator/screenshots/**", ".evidence/**")
CONTROL_PLANE_GLOBS: tuple[str, ...] = (
    ".git", ".git/**", ".agents", ".agents/**", ".claude", ".claude/**",
    ".github/hooks", ".github/hooks/**", ".mcp.json", ".orchestrator", ".orchestrator/**",
)
_SECRET_DIRS = frozenset({".ssh", ".aws", ".gnupg", ".kube"})
_SECRET_PAIRS = ((".config", "gh"), (".config", "gcloud"), (".docker", "config.json"))
_SECRET_BASES = frozenset({".netrc", ".npmrc", ".pypirc", "id_rsa", "id_ed25519", "credentials.json", ".env"})
_SAFE_ENV_BASES = frozenset({".env.example", ".env.sample"})
_SECRET_EXTS = (".pem", ".key", ".p12", ".pfx")
_EXT_CP_PAIRS = ((".orchestrator", "policies"), (".github", "hooks"), (".agents", "hooks.json"), (".claude", "settings.local.json"))
_SHELL_TOOLS = frozenset({"bash", "shell", "sh", "powershell", "pwsh", "terminal", "run_command", "run_shell_command", "execute_command", "exec_command", "command"})
_WRITE_TOOLS = frozenset({
    "write", "edit", "multiedit", "notebookedit", "create", "delete", "remove", "rename", "move", "patch",
    "write_file", "write_to_file", "edit_file", "create_file", "delete_file", "remove_file", "move_file",
    "rename_file", "apply_patch", "patch_file", "replace_file_content", "multi_replace_file_content", "insert_edit_into_file",
})
_WRITE_PREFIXES = ("write_", "edit_", "create_file", "delete_file", "remove_file", "replace_file", "apply_patch", "patch_file", "move_file", "rename_file")
_PATH_KEYS = ("Path", "TargetFile", "FilePath", "DirectoryPath", "SearchPath", "Destination", "Source", "TargetPath", "file_path", "path", "filePath", "target_file", "notebook_path", "directory", "dest", "src", "old_path", "new_path")
_PATH_LIST_KEYS = ("Paths", "Files", "paths", "files", "file_paths")
_CMD_KEYS = ("CommandLine", "command", "cmd", "script", "Command")
_GIT_VAL_FLAGS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--exec-path"})
_GH_VAL_FLAGS = frozenset({"-R", "--repo", "-H", "--hostname"})
_INTERP_RE = re.compile(r"^(?:sh|bash|zsh|dash|python(?:\d+(?:\.\d+)*)?|node|nodejs|perl|ruby)$")
_PATCH_FILE_RE = re.compile(r"^\*\*\*\s+(?:Update|Add|Delete)\s+File:\s+(.+)$", re.MULTILINE)
_SUBCMD_RE = re.compile(r"\$\(([^)]+)\)|`([^`]+)`")
_TOKEN_SPLIT_RE = re.compile(r"""[\s"'(),;<>|&]+""")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=(.*)$")


def _expand_home(raw: str) -> str:
    home = os.environ.get("HOME") or os.path.expanduser("~")
    text = raw.replace("${HOME}", home).replace("$HOME", home)
    return home if text == "~" else (f"{home}/{text[2:]}" if text.startswith("~/") else text)


def _segments(raw: str) -> list[str]:
    norm = re.sub(r"/+", "/", _expand_home(raw).strip().replace("\\", "/"))
    return [seg for seg in norm.split("/") if seg and seg != "."]


def is_secret_path(raw: str, *, worktree_root: str | None = None) -> bool:
    """Return True if raw (or its realpath under worktree_root) targets a denylisted secret path."""
    cands = [raw]
    if worktree_root:
        exp = _expand_home(raw)
        cands.append(os.path.realpath(exp if os.path.isabs(exp) else os.path.join(worktree_root, exp)))
    for cand in cands:
        parts = [p.lower() for p in _segments(cand)]
        if not parts:
            continue
        base = parts[-1]
        if any(s in _SECRET_DIRS for s in parts) or any((parts[i], parts[i + 1]) in _SECRET_PAIRS for i in range(len(parts) - 1)):
            return True
        if base in _SECRET_BASES or (base.startswith(".env.") and base not in _SAFE_ENV_BASES) or base.endswith(_SECRET_EXTS):
            return True
    return False


def _rel_in_root(target: str, root: str) -> str | None:
    try:
        if os.path.commonpath([root, target]) != root:
            return None
    except ValueError:
        return None
    rel = os.path.relpath(target, root).replace("\\", "/")
    return "" if rel == "." else rel


def _resolve_rel(raw_path: str, real_root: str) -> tuple[str | None, str | None]:
    exp = _expand_home(raw_path)
    joined = exp if os.path.isabs(exp) else os.path.join(real_root, exp)
    return (_rel_in_root(os.path.realpath(joined), real_root), _rel_in_root(os.path.normpath(joined), real_root))


def _is_control_plane(rel: str | None) -> bool:
    return bool(rel and not matches_any_glob(rel, DELIVERABLE_GLOBS) and matches_any_glob(rel, CONTROL_PLANE_GLOBS))


def _is_external_cp(raw: str) -> bool:
    parts = [p.lower() for p in _segments(raw)]
    return bool(parts and (".git" in parts or parts[-1] == ".mcp.json" or any((parts[i], parts[i + 1]) in _EXT_CP_PAIRS for i in range(len(parts) - 1))))


def _load_policy(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("Policy file must be a JSON object")
    root, mode = str(data.get("worktreeRoot") or "").strip(), str(data.get("mode") or "").strip()
    owned, immut = data.get("ownedPaths", []), data.get("immutablePaths", list(DEFAULT_IMMUTABLE_GLOBS))
    if not root or mode not in {"write", "readonly"} or not isinstance(owned, list) or not isinstance(immut, list):
        raise ValueError("Invalid policy schema")
    return {
        "worktreeRoot": os.path.realpath(root), "mode": mode,
        "ownedPaths": [str(g) for g in owned if isinstance(g, str)],
        "immutablePaths": [str(g) for g in immut if isinstance(g, str)],
        "allowImmutableEdits": bool(data.get("allowImmutableEdits", False)),
    }


def _extract_call(payload: Mapping[str, Any], dialect: str) -> tuple[str, dict[str, Any]]:
    if dialect == "agy":
        call = payload.get("toolCall")
        if not isinstance(call, Mapping):
            raise ValueError("Missing toolCall object for agy dialect")
        name, raw_args = call.get("name"), call.get("args", {})
    elif dialect in {"claude", "copilot"}:
        n_key, a_key = ("tool_name", "tool_input") if dialect == "claude" else ("toolName", "toolArgs")
        name, raw_args = payload.get(n_key), payload.get(a_key, {})
    else:
        raise ValueError(f"Unsupported dialect: {dialect}")
    if isinstance(raw_args, str):
        raw_args = json.loads(raw_args) if raw_args.strip() else {}
    if not isinstance(name, str) or not name.strip() or not isinstance(raw_args, Mapping):
        raise ValueError("Missing or invalid tool call fields")
    return (name.strip(), dict(raw_args))


def _classify_tool(name: str, args: Mapping[str, Any]) -> str:
    short = name.strip().lower().split(":")[-1].split(".")[-1].split("/")[-1]
    if short == "str_replace_editor":
        return "read" if str(args.get("command", "")).lower() == "view" else "write"
    if short in _SHELL_TOOLS or short.endswith(("_bash", "_shell", "_command")):
        return "shell"
    return "write" if (short in _WRITE_TOOLS or short.startswith(_WRITE_PREFIXES)) else "read"


def _extract_paths(name: str, args: Mapping[str, Any]) -> list[str]:
    found = [args[k].strip() for k in _PATH_KEYS if isinstance(args.get(k), str) and args[k].strip()]
    found.extend(v.strip() for k in _PATH_LIST_KEYS if isinstance(args.get(k), list) for v in args[k] if isinstance(v, str) and v.strip())
    if isinstance(args.get("edits"), list):
        found.extend(it[k].strip() for it in args["edits"] if isinstance(it, Mapping) for k in ("Path", "file_path", "path") if isinstance(it.get(k), str) and it[k].strip())
    if "patch" in name.lower() and isinstance(args.get("patch") or args.get("input"), str):
        found.extend(m.strip() for m in _PATCH_FILE_RE.findall(str(args.get("patch") or args.get("input"))) if m.strip())
    return list(dict.fromkeys(found))


def _strip_prefix(tokens: Sequence[str]) -> list[str]:
    idx = 0
    while idx < len(tokens):
        if tokens[idx] in {"env", "command", "sudo"}:
            idx += 1
            while idx < len(tokens) and tokens[idx].startswith("-"):
                idx += 1
        elif _ENV_ASSIGN_RE.match(tokens[idx]):
            idx += 1
        else:
            break
    return list(tokens[idx:])


def _git_subcmd(tokens: Sequence[str]) -> tuple[str | None, int]:
    idx = 1
    while idx < len(tokens):
        if tokens[idx] in _GIT_VAL_FLAGS:
            idx += 2
        elif tokens[idx].startswith("-"):
            idx += 1
        else:
            return (tokens[idx], idx)
    return (None, len(tokens))


def _strip_commit_msgs(tokens: Sequence[str]) -> tuple[list[str], list[str]]:
    core = _strip_prefix(tokens)
    sub, sub_idx = _git_subcmd(core) if (core and os.path.basename(core[0]) == "git") else (None, 0)
    if sub != "commit":
        return (list(tokens), [])
    kept, nested, idx = list(core[: sub_idx + 1]), [], sub_idx + 1
    while idx < len(core):
        tok = core[idx]
        if tok in {"-m", "--message"} and idx + 1 < len(core):
            nested.extend(a or b for a, b in _SUBCMD_RE.findall(core[idx + 1]))
            kept.append(tok)
            idx += 2
        elif tok.startswith("--message=") or (tok.startswith("-m") and len(tok) > 2):
            nested.extend(a or b for a, b in _SUBCMD_RE.findall(tok.split("=", 1)[1] if "=" in tok else tok[2:]))
            idx += 1
        else:
            kept.append(tok)
            idx += 1
    return (kept, nested)


def _split_pipelines(command: str) -> list[list[list[str]]]:
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        tokens = [t for t in re.split(r"(\|\||&&|[;&|\n])", command) if t and t.strip()]
    pipes: list[list[list[str]]] = []
    cur_pipe, cur_cmd = [], []
    for tok in tokens:
        if tok in {";", "&&", "||", "&", "\n", "|"}:
            if cur_cmd:
                cur_pipe, cur_cmd = [*cur_pipe, cur_cmd], []
            if tok != "|" and cur_pipe:
                pipes, cur_pipe = [*pipes, cur_pipe], []
        else:
            cur_cmd.append(tok)
    cur_pipe = [*cur_pipe, cur_cmd] if cur_cmd else cur_pipe
    return [*pipes, cur_pipe] if cur_pipe else pipes


def _check_cmd_policy(core: Sequence[str], joined: str) -> tuple[str, str] | None:
    cmd = os.path.basename(core[0])
    if _INTERP_RE.match(cmd) and re.search(r"<\(\s*(?:curl|wget)\b", joined):
        return ("PIPE_TO_INTERPRETER", f"Process-substituted download into '{cmd}' is blocked")
    if cmd == "git":
        sub, sub_idx = _git_subcmd(core)
        if sub == "push":
            return ("FORBIDDEN_SHELL_CMD", "git push is blocked for autonomous workers")
        if sub == "reset" and "--hard" in core[sub_idx + 1 :]:
            return ("FORBIDDEN_SHELL_CMD", "git reset --hard is blocked for autonomous workers")
    elif cmd == "gh":
        pos = [t for i, t in enumerate(core[1:], 1) if not t.startswith("-") and core[i - 1] not in _GH_VAL_FLAGS]
        if len(pos) >= 2 and pos[0] == "pr" and pos[1] in {"create", "merge"}:
            return ("FORBIDDEN_SHELL_CMD", f"gh pr {pos[1]} is blocked for autonomous workers")
    elif cmd == "rm":
        flags = [t for t in core[1:] if t.startswith("-") and t != "--"]
        rec = any(t in {"-r", "-R", "--recursive"} or (not t.startswith("--") and ("r" in t[1:] or "R" in t[1:])) for t in flags)
        home = (os.environ.get("HOME") or os.path.expanduser("~")).rstrip("/")
        bad = {"/", "/*", "~", "~/*", "$HOME", "$HOME/*", "${HOME}", "${HOME}/*", home, f"{home}/*"}
        if rec and any((t.strip().rstrip("/") or "/") in bad or (_expand_home(t).rstrip("/") or "/") in bad for t in core[1:] if not t.startswith("-")):
            return ("DESTRUCTIVE_RM", "Destructive recursive rm targeting root or home is blocked")
    return None


def _check_shell_command(command: str, real_root: str, depth: int = 0) -> tuple[str, str] | None:
    for pipeline in _split_pipelines(command):
        saw_dl = False
        for seg in pipeline:
            filtered, nested = _strip_commit_msgs(seg)
            joined = " ".join(filtered)
            nested.extend(a or b for a, b in _SUBCMD_RE.findall(joined))
            if depth < 4:
                for sub_cmd in nested:
                    if hit := _check_shell_command(sub_cmd, real_root, depth=depth + 1):
                        return hit
            core = _strip_prefix(filtered)
            base = os.path.basename(core[0]) if core else ""
            if saw_dl and _INTERP_RE.match(base):
                return ("PIPE_TO_INTERPRETER", f"Piping remote download into '{base}' is blocked")
            saw_dl = saw_dl or base in {"curl", "wget"}
            if core and (hit := _check_cmd_policy(core, joined)):
                return hit
            for tok in filtered:
                m = _ENV_ASSIGN_RE.match(tok)
                for piece in ((tok, m.group(1)) if (m and m.group(1)) else (tok,)):
                    for cand in (c for c in _TOKEN_SPLIT_RE.split(piece) if c):
                        if is_secret_path(cand, worktree_root=real_root):
                            return ("SECRET_PATH", f"Shell command targets denylisted secret path '{cand}'")
                        rrel, lrel = _resolve_rel(cand, real_root)
                        if _is_control_plane(rrel) or _is_control_plane(lrel) or _is_external_cp(cand):
                            return ("CONTROL_PLANE_PATH", f"Shell command targets control-plane path '{cand}'")
    return None


def evaluate_tool_call(payload: Mapping[str, Any], policy: Mapping[str, Any], dialect: str) -> tuple[bool, str, str]:
    """Return (allowed, code, reason) for a single PreToolUse payload."""
    name, args = _extract_call(payload, dialect)
    kind, real_root = _classify_tool(name, args), str(policy["worktreeRoot"])
    if kind == "shell":
        cmd = next((args[k] for k in _CMD_KEYS if isinstance(args.get(k), str) and args[k].strip()), None)
        if not isinstance(cmd, str):
            return (False, "INVALID_INPUT", f"Shell tool '{name}' missing command string")
        hit = _check_shell_command(cmd, real_root)
        return (False, hit[0], hit[1]) if hit else (True, "", "")
    paths = _extract_paths(name, args)
    if kind == "write" and not paths:
        return (False, "INVALID_INPUT", f"Write tool '{name}' missing target path")
    for raw in paths:
        if is_secret_path(raw, worktree_root=real_root):
            return (False, "SECRET_PATH", f"Access to secret path '{raw}' is blocked")
        if kind != "write":
            continue
        real_rel, lex_rel = _resolve_rel(raw, real_root)
        if not real_rel:
            return (False, "WORKTREE_ESCAPE", f"Write target '{raw}' escapes worktree root")
        if _is_control_plane(real_rel) or _is_control_plane(lex_rel):
            return (False, "CONTROL_PLANE_PATH", f"Write to control-plane path '{raw}' is blocked")
        if matches_any_glob(real_rel, DELIVERABLE_GLOBS):
            continue
        if policy["mode"] == "readonly":
            return (False, "READONLY_MODE", f"Write to '{real_rel}' blocked in readonly mode")
        if not policy["allowImmutableEdits"] and matches_any_glob(real_rel, policy["immutablePaths"]):
            return (False, "IMMUTABLE_PATH", f"Write to immutable path '{real_rel}' is blocked")
        if not matches_any_glob(real_rel, policy["ownedPaths"]):
            return (False, "OUT_OF_SCOPE", f"Write to '{real_rel}' is outside ownedPaths")
    return (True, "", "")


def _emit(dialect: str, allowed: bool, code: str = "", reason: str = "") -> int:
    if dialect == "agy":
        print(json.dumps({} if allowed else {"decision": "deny", "reason": f"BLOCKED [{code}]: {reason}"}, ensure_ascii=False))
        return 0
    if not allowed:
        print(f"BLOCKED [{code}]: {reason}", file=sys.stderr)
        return 2
    return 0


def main(argv: Sequence[str] | None = None, *, stdin_text: str | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    fb = next((args_list[i + 1] if a == "--dialect" and i + 1 < len(args_list) else a.split("=", 1)[1] for i, a in enumerate(args_list) if (a == "--dialect" and i + 1 < len(args_list) and args_list[i + 1] in DIALECTS) or (a.startswith("--dialect=") and a.split("=", 1)[1] in DIALECTS)), "claude")
    parser = argparse.ArgumentParser(prog="pre_tool_guard", description="Fail-closed PreToolUse guard.")
    parser.add_argument("--policy", required=True, help="Path to unit policy JSON file.")
    parser.add_argument("--dialect", required=True, choices=DIALECTS, help="Harness hook dialect.")
    try:
        ns = parser.parse_args(args_list)
    except SystemExit as exc:
        return 0 if exc.code == 0 else _emit(fb, False, "CLI_ERROR", "Invalid or missing CLI arguments")
    dialect = str(ns.dialect)
    guard_errors: tuple[type[Exception], ...] = (Exception,)
    try:
        policy = _load_policy(Path(ns.policy))
        payload = json.loads(sys.stdin.read() if stdin_text is None else stdin_text)
        if not isinstance(payload, dict):
            return _emit(dialect, False, "INVALID_INPUT", "Hook stdin payload must be a JSON object")
        return _emit(dialect, *evaluate_tool_call(payload, policy, dialect))
    except guard_errors as exc:
        return _emit(dialect, False, "GUARD_ERROR", str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
