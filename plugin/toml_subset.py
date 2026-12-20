"""Python 3.10-safe TOML subset parser with stdlib tomllib acceleration on 3.11+."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

_IDENT_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_INT_RE = re.compile(r"^[+-]?\d+$")


def _strip_toml_comment(line: str) -> str:
    in_s = in_d = esc = False
    for idx, ch in enumerate(line):
        if esc:
            esc = False
        elif in_d and ch == "\\":
            esc = True
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "'" and not in_d:
            in_s = not in_s
        elif ch == "#" and not in_s and not in_d:
            return line[:idx]
    return line


def _bracket_delta(text: str) -> int:
    in_s = in_d = esc = False
    delta = 0
    for ch in text:
        if esc:
            esc = False
        elif in_d and ch == "\\":
            esc = True
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "'" and not in_d:
            in_s = not in_s
        elif not in_s and not in_d:
            delta += 1 if ch == "[" else (-1 if ch == "]" else 0)
    return delta


def _split_toml_array(inner: str) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    in_s = in_d = esc = False
    depth = 0
    for ch in inner:
        if esc:
            buf.append(ch)
            esc = False
        elif in_d and ch == "\\":
            buf.append(ch)
            esc = True
        elif ch == '"' and not in_s:
            in_d = not in_d
            buf.append(ch)
        elif ch == "'" and not in_d:
            in_s = not in_s
            buf.append(ch)
        elif not in_s and not in_d and ch in "[]":
            depth += 1 if ch == "[" else -1
            buf.append(ch)
        elif not in_s and not in_d and depth == 0 and ch == ",":
            token = "".join(buf).strip()
            if token:
                items.append(token)
            buf = []
        else:
            buf.append(ch)
    if in_s or in_d or depth != 0:
        raise ValueError(f"Unclosed TOML array or string: {inner!r}")
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _parse_toml_value(raw: str) -> Any:
    val = raw.strip()
    if not val:
        raise ValueError("Empty TOML value")
    if val[0] == '"':
        if len(val) < 2 or val[-1] != '"':
            raise ValueError(f"Unclosed basic string: {val!r}")
        return json.loads(val)
    if val[0] == "'":
        if len(val) < 2 or val[-1] != "'" or "'" in val[1:-1]:
            raise ValueError(f"Invalid literal string: {val!r}")
        return val[1:-1]
    if val[0] == "[":
        if val[-1] != "]":
            raise ValueError(f"Unclosed array: {val!r}")
        return [_parse_toml_value(item) for item in _split_toml_array(val[1:-1])]
    if val in ("true", "false"):
        return val == "true"
    if _INT_RE.match(val):
        return int(val)
    raise ValueError(f"Unsupported TOML value: {val!r}")


def _enter_section(root: dict[str, Any], header: str) -> dict[str, Any]:
    if header.startswith("[[") and header.endswith("]]"):
        name = header[2:-2].strip()
        if not _IDENT_RE.match(name):
            raise ValueError(f"Invalid TOML array-table header: {header!r}")
        arr = root.setdefault(name, [])
        if not isinstance(arr, list):
            raise ValueError(f"TOML key {name!r} conflicts with existing non-list")
        entry: dict[str, Any] = {}
        arr.append(entry)
        return entry
    name = header[1:-1].strip()
    if not _IDENT_RE.match(name):
        raise ValueError(f"Invalid TOML table header: {header!r}")
    existing = root.get(name)
    if existing is None:
        tbl: dict[str, Any] = {}
        root[name] = tbl
        return tbl
    if isinstance(existing, dict):
        return existing
    raise ValueError(f"TOML key {name!r} conflicts with existing non-table")


def parse_toml_subset(text: str) -> dict[str, Any]:
    """Parse TOML top-level scalars, string arrays, [table], and [[table]] sections."""
    root: dict[str, Any] = {}
    target: dict[str, Any] = root
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").splitlines()
    idx = 0
    while idx < len(lines):
        cleaned = _strip_toml_comment(lines[idx]).strip()
        idx += 1
        if not cleaned:
            continue
        if cleaned.startswith("[") and cleaned.endswith("]"):
            target = _enter_section(root, cleaned)
            continue
        if "=" not in cleaned:
            raise ValueError(f"Invalid TOML assignment at line {idx}: {cleaned!r}")
        key, raw_val = cleaned.split("=", 1)
        key = key.strip()
        if not _IDENT_RE.match(key):
            raise ValueError(f"Invalid TOML key: {key!r}")
        val_buf = raw_val.strip()
        depth = _bracket_delta(val_buf)
        while depth > 0 and idx < len(lines):
            nxt = _strip_toml_comment(lines[idx]).strip()
            idx += 1
            val_buf = f"{val_buf} {nxt}"
            depth += _bracket_delta(nxt)
        if depth != 0:
            raise ValueError(f"Unclosed multiline array for key {key!r}")
        target[key] = _parse_toml_value(val_buf)
    return root


def load_toml_file(path: Path) -> dict[str, Any]:
    """Load TOML via stdlib tomllib on Python 3.11+ or parse_toml_subset on Python 3.10."""
    text = path.read_text(encoding="utf-8")
    return tomllib.loads(text) if tomllib is not None else parse_toml_subset(text)
