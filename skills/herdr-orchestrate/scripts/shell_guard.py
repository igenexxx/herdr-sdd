"""Hardened POSIX shell command parsing and denylist inspection for pre_tool_guard."""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Callable, Mapping, Sequence

__all__ = ["PathCheckerFn", "check_shell_command", "expand_home"]

PathCheckerFn = Callable[[str, str], tuple[str, str] | None]

_GIT_VAL_FLAGS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--exec-path"})
_JJ_VAL_FLAGS = frozenset({"-R", "--repository", "--at-op", "--at-operation", "--config", "--config-toml", "--config-file", "--color"})
_JJ_BLOCKED_SINGLES = frozenset({"undo", "abandon", "restore"})
_JJ_BLOCKED_PAIRS = frozenset({
    ("git", "push"), ("op", "restore"), ("op", "undo"), ("op", "abandon"), ("op", "revert"),
    ("operation", "restore"), ("operation", "undo"), ("operation", "abandon"), ("operation", "revert"),
    ("workspace", "add"), ("workspace", "forget"), ("workspace", "rename"),
})
_GH_VAL_FLAGS = frozenset({"-R", "--repo", "-H", "--hostname"})
_SHELL_EXECUTORS, _SHELL_VAL_FLAGS = frozenset({"sh", "bash", "zsh", "dash"}), frozenset({"-o", "+o"})
_LEADING_KEYWORDS = frozenset({"{", "}", "!", "if", "elif", "then", "else", "do", "while", "until"})
_WRAPPER_VAL_FLAGS: Mapping[str, frozenset[str]] = {
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}), "command": frozenset(), "builtin": frozenset(), "nohup": frozenset(),
    "exec": frozenset({"-a"}), "time": frozenset({"-f", "--format", "-o", "--output"}), "nice": frozenset({"-n", "--adjustment"}),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "sudo": frozenset({"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-T", "-U", "--user", "--group", "--close-from", "--chdir", "--host", "--prompt", "--role", "--type", "--command-timeout", "--other-user"}),
    "timeout": frozenset({"-k", "-s", "--kill-after", "--signal"}),
}
_INTERP_RE = re.compile(r"^(?:sh|bash|zsh|dash|python(?:\d+(?:\.\d+)*)?|node|nodejs|perl|ruby)$")
_SHORT_FLAG_RE, _COMMIT_M_FLAG_RE = re.compile(r"^-[A-Za-z]+$"), re.compile(r"^-[A-Za-z]*m$")
_TOKEN_SPLIT_RE, _ENV_ASSIGN_RE = re.compile(r"""[\s"'(),;<>|&]+"""), re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=(.*)$")
_OP_SPLIT_RE, _PURE_OP_RE, _PROC_DL_RE = re.compile(r"\|\||&&|\|&|[;&|\n()]"), re.compile(r"^[;&|\n()]+$"), re.compile(r"^\s*(?:curl|wget)\b")
_MAX_DEPTH = 4


def expand_home(raw: str) -> str:
    """Expand ~, $HOME, and ${HOME} using current HOME environment."""
    home = os.environ.get("HOME") or os.path.expanduser("~")
    text = raw.replace("${HOME}", home).replace("$HOME", home)
    return home if text == "~" else (f"{home}/{text[2:]}" if text.startswith("~/") else text)


def _skip_ansi_c_quote(text: str, idx: int) -> int:
    while idx < len(text):
        if text[idx] == "\\" and idx + 1 < len(text):
            idx += 2
        elif text[idx] == "'":
            return idx + 1
        else:
            idx += 1
    return len(text)


def _extract_paren_body(text: str, start: int) -> tuple[str, int]:
    """Extract balanced (...) body in O(N) time respecting nested quotes and $(...)."""
    idx, stack = start, ["("]
    while idx < len(text) and stack:
        top, ch = stack[-1], text[idx]
        if top == "'":
            if ch == "'":
                stack.pop()
        elif ch == "\\" and idx + 1 < len(text):
            idx += 2
            continue
        elif top == '"':
            if ch == '"':
                stack.pop()
            elif text[idx : idx + 2] == "$(":
                stack.append("(")
                idx += 2
                continue
            elif ch == "`":
                stack.append("`")
        elif top == "`":
            if ch == "`":
                stack.pop()
        elif text[idx : idx + 2] == "$'":
            idx = _skip_ansi_c_quote(text, idx + 2)
            continue
        elif ch in {"'", '"', "`", "("}:
            stack.append(ch)
        elif ch == ")":
            stack.pop()
            if not stack:
                return (text[start:idx], idx + 1)
        idx += 1
    return (text[start:], len(text))


def _extract_backtick_body(text: str, idx: int, *, in_double_quote: bool) -> tuple[str, int]:
    """Extract `...` body in O(N) time, unescaping POSIX backtick escapes."""
    esc = {"`", "\\", "$", '"'} if in_double_quote else {"`", "\\", "$"}
    buf: list[str] = []
    while idx < len(text):
        ch = text[idx]
        if ch == "\\" and idx + 1 < len(text):
            nxt = text[idx + 1]
            buf.append(nxt if nxt in esc else f"\\{nxt}")
            idx += 2
        elif ch == "`":
            return ("".join(buf), idx + 1)
        else:
            buf.append(ch)
            idx += 1
    return ("".join(buf), len(text))


def _is_proc_sub_download(body: str) -> bool:
    return bool(_PROC_DL_RE.match(body)) or any(
        (core := _strip_prefix(seg)) and os.path.basename(core[0]) in {"curl", "wget"}
        for pipe in _split_pipelines(body)
        for seg in pipe
    )


def _scan_shell_substitutions(command: str) -> tuple[list[str], bool]:
    """Extract live $()/backtick/process-substitution bodies and detect unquoted <(curl|wget)."""
    subcmds, proc_dl, idx, quote = [], False, 0, ""
    while idx < len(command):
        ch, pair = command[idx], command[idx : idx + 2]
        if quote == "'":
            quote, idx = ("" if ch == "'" else quote), idx + 1
        elif ch == "\\" and idx + 1 < len(command):
            idx += 2
        elif pair == "$(":
            body, idx = _extract_paren_body(command, idx + 2)
            if body.strip():
                subcmds.append(body)
        elif ch == "`":
            body, idx = _extract_backtick_body(command, idx + 1, in_double_quote=quote == '"')
            if body.strip():
                subcmds.append(body)
        elif quote == '"':
            quote, idx = ("" if ch == '"' else quote), idx + 1
        elif pair == "$'":
            idx = _skip_ansi_c_quote(command, idx + 2)
        elif ch in {"'", '"'}:
            quote, idx = ch, idx + 1
        elif pair in {"<(", ">("}:
            body, idx = _extract_paren_body(command, idx + 2)
            if body.strip():
                proc_dl = proc_dl or (ch == "<" and _is_proc_sub_download(body))
                subcmds.append(body)
        else:
            idx += 1
    return (subcmds, proc_dl)


def _tokenize_shell(command: str) -> list[str]:
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
        lex.whitespace, lex.whitespace_split = " \t\r", True
        raw_tokens = list(lex)
    except ValueError:
        raw_tokens = []
        for chunk in re.split(r"(\|\||&&|\|&|[;&|\n()])", command):
            if chunk == "\n" or _PURE_OP_RE.match(chunk):
                raw_tokens.append(chunk)
            elif chunk.strip():
                raw_tokens.extend(c for piece in chunk.split() if (c := piece.strip("()")))
    return [op for tok in raw_tokens for op in (_OP_SPLIT_RE.findall(tok) if _PURE_OP_RE.match(tok) else (tok,))]


def _split_pipelines(command: str) -> list[list[list[str]]]:
    pipes: list[list[list[str]]] = []
    cur_pipe, cur_cmd = [], []
    for tok in _tokenize_shell(command):
        if tok in {"(", ")", "|", "|&"}:
            if cur_cmd:
                cur_pipe, cur_cmd = [*cur_pipe, cur_cmd], []
        elif tok in {";", "&&", "||", "&", "\n"}:
            if cur_cmd:
                cur_pipe, cur_cmd = [*cur_pipe, cur_cmd], []
            if cur_pipe:
                pipes, cur_pipe = [*pipes, cur_pipe], []
        else:
            cur_cmd.append(tok)
    cur_pipe = [*cur_pipe, cur_cmd] if cur_cmd else cur_pipe
    return [*pipes, cur_pipe] if cur_pipe else pipes


def _strip_prefix(tokens: Sequence[str]) -> list[str]:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in _LEADING_KEYWORDS or _ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        wrapper = os.path.basename(tok)
        if wrapper not in _WRAPPER_VAL_FLAGS:
            break
        val_flags, probe = _WRAPPER_VAL_FLAGS[wrapper], idx + 1
        while probe < len(tokens) and tokens[probe].startswith("-"):
            flag = tokens[probe]
            if flag == "--":
                probe += 1
                break
            if wrapper == "env" and (flag in {"-S", "--split-string"} or flag.startswith("--split-string=")):
                return list(tokens[idx:])
            probe += 2 if flag in val_flags else 1
        idx = probe + (1 if wrapper == "timeout" and probe < len(tokens) else 0)
    return list(tokens[idx:])


def _next_pos(tokens: Sequence[str], val_flags: frozenset[str], idx: int = 1) -> tuple[str | None, int]:
    while idx < len(tokens):
        if tokens[idx] == "--":
            return (tokens[idx + 1], idx + 1) if idx + 1 < len(tokens) else (None, len(tokens))
        if not tokens[idx].startswith("-"):
            return (tokens[idx], idx)
        idx += 2 if tokens[idx] in val_flags else 1
    return (None, len(tokens))


def _strip_commit_msgs(tokens: Sequence[str]) -> list[str]:
    core = _strip_prefix(tokens)
    cmd = os.path.basename(core[0]) if core else ""
    sub, sub_idx = _next_pos(core, _GIT_VAL_FLAGS) if cmd == "git" else (_next_pos(core, _JJ_VAL_FLAGS) if cmd == "jj" else (None, 0))
    if not ((cmd == "git" and sub == "commit") or (cmd == "jj" and sub in {"commit", "describe", "desc"})):
        return list(tokens)
    kept, idx = [*tokens[: len(tokens) - len(core)], *core[: sub_idx + 1]], sub_idx + 1
    while idx < len(core):
        tok = core[idx]
        if (tok == "--message" or _COMMIT_M_FLAG_RE.match(tok)) and idx + 1 < len(core):
            kept.append(tok)
            idx += 2
        elif tok.startswith("--message=") or (tok.startswith("-m") and len(tok) > 2):
            idx += 1
        else:
            kept.append(tok)
            idx += 1
    return kept


def _extract_shell_c_script(core: Sequence[str]) -> str | None:
    saw_c, idx = False, 1
    while idx < len(core) and core[idx].startswith(("-", "+")):
        tok = core[idx]
        if tok == "--":
            idx += 1
            break
        saw_c = saw_c or bool(_SHORT_FLAG_RE.match(tok) and "c" in tok[1:])
        idx += 2 if tok in _SHELL_VAL_FLAGS else 1
    return core[idx] if (saw_c and idx < len(core)) else None


def _extract_nested_script(core: Sequence[str]) -> str | None:
    base = os.path.basename(core[0]) if core else ""
    if base in _SHELL_EXECUTORS:
        return _extract_shell_c_script(core)
    if base == "eval" and len(core) > 1:
        return " ".join(core[2:] if core[1] == "--" else core[1:]).strip() or None
    if base == "env":
        for i, tok in enumerate(core[1:], 1):
            if tok == "--":
                break
            if tok in {"-S", "--split-string"} and i + 1 < len(core):
                return " ".join(core[i + 1 :])
            if tok.startswith("--split-string="):
                return " ".join([tok.split("=", 1)[1], *core[i + 1 :]]).strip()
    return None


def _has_blocked_jj_config(core: Sequence[str]) -> bool:
    args = core[1 : core.index("--", 1)] if "--" in core[1:] else core[1:]
    for i, tok in enumerate(args):
        val = args[i + 1] if (tok in {"--config", "--config-toml"} and i + 1 < len(args)) else (tok.split("=", 1)[1] if tok.startswith(("--config=", "--config-toml=")) else "")
        if tok == "--config-file" or tok.startswith("--config-file=") or "aliases" in val.lower():
            return True
    return False


def _check_cmd_policy(core: Sequence[str]) -> tuple[str, str] | None:
    cmd = os.path.basename(core[0])
    if cmd == "git":
        sub, sub_idx = _next_pos(core, _GIT_VAL_FLAGS)
        if sub == "push":
            return ("FORBIDDEN_SHELL_CMD", "git push is blocked for autonomous workers")
        if sub == "reset" and "--hard" in core[sub_idx + 1 :]:
            return ("FORBIDDEN_SHELL_CMD", "git reset --hard is blocked for autonomous workers")
    elif cmd == "jj":
        if _has_blocked_jj_config(core):
            return ("FORBIDDEN_SHELL_CMD", "jj --config aliases / --config-file overrides are blocked for autonomous workers")
        sub, sub_idx = _next_pos(core, _JJ_VAL_FLAGS)
        if sub in _JJ_BLOCKED_SINGLES:
            return ("FORBIDDEN_SHELL_CMD", f"jj {sub} is blocked for autonomous workers")
        sub2, _ = _next_pos(core, _JJ_VAL_FLAGS, sub_idx + 1) if sub else (None, len(core))
        if sub and sub2 and (sub, sub2) in _JJ_BLOCKED_PAIRS:
            return ("FORBIDDEN_SHELL_CMD", f"jj {sub} {sub2} is blocked for autonomous workers")
    elif cmd == "gh":
        pos = [t for i, t in enumerate(core[1:], 1) if not t.startswith("-") and core[i - 1] not in _GH_VAL_FLAGS]
        if len(pos) >= 2 and pos[0] == "pr" and pos[1] in {"create", "merge"}:
            return ("FORBIDDEN_SHELL_CMD", f"gh pr {pos[1]} is blocked for autonomous workers")
    elif cmd == "rm":
        rec = any(t in {"-r", "-R", "--recursive"} or (t.startswith("-") and not t.startswith("--") and ("r" in t[1:] or "R" in t[1:])) for t in core[1:] if t != "--")
        home = (os.environ.get("HOME") or os.path.expanduser("~")).rstrip("/")
        bad = {"/", "/*", "~", "~/*", "$HOME", "$HOME/*", "${HOME}", "${HOME}/*", home, f"{home}/*"}
        if rec and any((t.strip().rstrip("/") or "/") in bad or (expand_home(t).rstrip("/") or "/") in bad for t in core[1:] if not t.startswith("-")):
            return ("DESTRUCTIVE_RM", "Destructive recursive rm targeting root or home is blocked")
    return None


def _check_tokens_paths(tokens: Sequence[str], real_root: str, path_checker: PathCheckerFn | None) -> tuple[str, str] | None:
    if path_checker is None:
        return None
    for tok in tokens:
        m = _ENV_ASSIGN_RE.match(tok)
        pieces = (tok, m.group(1)) if (m and m.group(1)) else (tok,)
        for cand in (c for piece in pieces for c in _TOKEN_SPLIT_RE.split(piece) if c):
            if hit := path_checker(cand, real_root):
                return hit
    return None


def check_shell_command(
    command: str, real_root: str, depth: int = 0, *, path_checker: PathCheckerFn | None = None,
) -> tuple[str, str] | None:
    """Inspect a shell command string for denylisted commands, wrappers, subshells, and paths."""
    subcmds, proc_dl = _scan_shell_substitutions(command)
    if proc_dl:
        return ("PIPE_TO_INTERPRETER", "Process-substituted remote download is blocked")
    if subcmds:
        if depth >= _MAX_DEPTH:
            return ("FORBIDDEN_SHELL_CMD", "Excessive shell substitution nesting depth is blocked")
        for sub_cmd in subcmds:
            if hit := check_shell_command(sub_cmd, real_root, depth=depth + 1, path_checker=path_checker):
                return hit
    for pipeline in _split_pipelines(command):
        saw_dl = False
        for seg in pipeline:
            filtered = _strip_commit_msgs(seg)
            core = _strip_prefix(filtered)
            base = os.path.basename(core[0]) if core else ""
            if saw_dl and _INTERP_RE.match(base):
                return ("PIPE_TO_INTERPRETER", f"Piping remote download into '{base}' is blocked")
            saw_dl = saw_dl or base in {"curl", "wget"}
            if nested_script := _extract_nested_script(core):
                if depth >= _MAX_DEPTH:
                    return ("FORBIDDEN_SHELL_CMD", "Excessive nested shell execution depth is blocked")
                if hit := check_shell_command(nested_script, real_root, depth=depth + 1, path_checker=path_checker):
                    return hit
            if core and (hit := _check_cmd_policy(core)):
                return hit
            if hit := _check_tokens_paths(filtered, real_root, path_checker):
                return hit
    return None
