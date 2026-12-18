"""ANSI-aware and Unicode display-width utilities for flicker-free clipping."""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, List, Sequence

ANSI_ESCAPE_RE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)
RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"

FG_COLORS: dict[str, str] = {
    "cyan": "\x1b[38;5;81m",
    "green": "\x1b[38;5;114m",
    "yellow": "\x1b[38;5;221m",
    "red": "\x1b[38;5;203m",
    "blue": "\x1b[38;5;75m",
    "magenta": "\x1b[38;5;176m",
    "gray": "\x1b[38;5;245m",
    "white": "\x1b[38;5;255m",
}

BG_PULSE = "\x1b[48;5;236m"


def style(text: str, *, fg: str | None = None, bg: str = "", bold: bool = False, dim: bool = False) -> str:
    """Wrap text in ANSI style codes and reset afterward."""
    prefix = "".join(
        code
        for code in (
            BOLD if bold else "",
            DIM if dim else "",
            FG_COLORS.get(fg, "") if fg else "",
            bg,
        )
        if code
    )
    return f"{prefix}{text}{RESET}" if prefix else text


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def char_width(ch: str) -> int:
    """Compute terminal column width of a single Unicode code point."""
    code = ord(ch)
    if code < 32 or code == 127:
        return 0
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Cf", "Mn", "Me"):
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def visible_width(text: str) -> int:
    return sum(char_width(ch) for ch in strip_ansi(text))


def _tokenize_ansi(text: str) -> List[tuple[bool, str]]:
    """Split text into (is_escape, segment) tuples."""
    tokens: List[tuple[bool, str]] = []
    pos = 0
    for match in ANSI_ESCAPE_RE.finditer(text):
        start, end = match.span()
        if start > pos:
            tokens.append((False, text[pos:start]))
        tokens.append((True, match.group(0)))
        pos = end
    if pos < len(text):
        tokens.append((False, text[pos:]))
    return tokens


def clip_ansi_line(line: str, max_cols: int, *, ellipsis: str = "…") -> str:
    """Clip a single line to at most max_cols visible terminal columns while preserving ANSI SGR codes."""
    if max_cols <= 0:
        return ""
    clean_line = line.replace("\r", "").replace("\t", "  ")
    if visible_width(clean_line) <= max_cols:
        return f"{clean_line}{RESET}" if "\x1b[" in clean_line else clean_line

    budget = max(0, max_cols - (char_width(ellipsis) if max_cols >= 2 else 0))
    out: List[str] = []
    used = 0
    truncated = False

    for is_esc, segment in _tokenize_ansi(clean_line):
        if is_esc:
            if not truncated:
                out.append(segment)
            continue
        for ch in segment:
            w = char_width(ch)
            if used + w > budget:
                truncated = True
                break
            out.append(ch)
            used += w
        if truncated:
            break

    suffix = f"{ellipsis}{RESET}" if truncated and max_cols >= 2 else RESET
    return "".join(out) + suffix


def fit_lines_to_viewport(lines: Sequence[str], rows: int, cols: int) -> List[str]:
    """Clip and pad a sequence of lines to exactly rows x cols."""
    if rows <= 0 or cols <= 0:
        return []
    clipped = [clip_ansi_line(line, cols) for line in lines[:rows]]
    padding = [""] * max(0, rows - len(clipped))
    return clipped + padding


def join_badges(items: Iterable[str], separator: str, max_cols: int) -> str:
    """Join styled badges until adding another would exceed max_cols."""
    sep_width = visible_width(separator)
    kept: List[str] = []
    used = 0
    for item in items:
        item_w = visible_width(item)
        extra = item_w + (sep_width if kept else 0)
        if used + extra > max_cols:
            break
        kept.append(item)
        used += extra
    return separator.join(kept)


_RATIO_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def format_progress_bar(done: int, total: int, *, width: int = 16) -> str:
    """Render a colored Unicode progress bar with percentage."""
    w = max(2, int(width))
    safe_total = max(1, int(total))
    clamped = max(0, min(int(done), safe_total))
    ratio = clamped / safe_total
    filled = int(round(ratio * w))
    complete = clamped == safe_total
    bar = style("█" * filled, fg="green" if complete else "cyan") + style("░" * (w - filled), fg="gray", dim=True)
    return f"{bar} {style(f'{int(round(ratio * 100))}%', fg='green' if complete else 'white')}"


def auto_progress_bar(progress_text: str, *, width: int = 14) -> str:
    """Turn '3/5' or '60%' progress strings into a bar while preserving existing bars/text."""
    text = progress_text.strip()
    if not text:
        return ""
    if "█" in text or "■" in text:
        return style(text, fg="green")
    if (m := _RATIO_RE.search(text)) and int(m.group(2)) > 0:
        return f"{format_progress_bar(int(m.group(1)), int(m.group(2)), width=width)} {style(text, fg='gray')}"
    if m := _PCT_RE.search(text):
        return f"{format_progress_bar(int(round(float(m.group(1)))), 100, width=width)} {style(text, fg='gray')}"
    return style(text, fg="green")


_SPARK_CHARS = "▁▂▃▄▅▆▇█"


def pad_ansi(text: str, width: int, *, align: str = "left") -> str:
    """Clip and pad an ANSI-styled string to an exact visible terminal column width."""
    if width <= 0:
        return ""
    clipped = clip_ansi_line(text, width)
    pad = max(0, width - visible_width(clipped))
    if align == "right":
        return f"{' ' * pad}{clipped}"
    if align == "center":
        left = pad // 2
        return f"{' ' * left}{clipped}{' ' * (pad - left)}"
    return f"{clipped}{' ' * pad}"


def columns(col_blocks: Sequence[Sequence[str]], widths: Sequence[int], *, gap: str = " │ ") -> List[str]:
    """Place multiple vertical line blocks side-by-side with exact ANSI-safe column alignment."""
    count = min(len(col_blocks), len(widths))
    if count <= 0:
        return []
    height = max((len(col_blocks[i]) for i in range(count)), default=0)
    return [
        gap.join(pad_ansi(col_blocks[i][r] if r < len(col_blocks[i]) else "", widths[i]) for i in range(count))
        for r in range(height)
    ]


def sparkline(values: Sequence[float]) -> str:
    """Render a compact Unicode sparkline for a numeric series."""
    vals = [float(v) for v in values]
    if not vals:
        return ""
    lo, hi = min(vals), max(vals)
    span = hi - lo
    if span <= 0:
        return _SPARK_CHARS[3] * len(vals)
    scale = len(_SPARK_CHARS) - 1
    return "".join(_SPARK_CHARS[min(scale, max(0, int(round((v - lo) / span * scale))))] for v in vals)


def kv_row(key: str, value: str, *, width: int = 26, key_fg: str = "gray") -> str:
    """Align key left and value right inside an exact visible terminal column width."""
    if width <= 0:
        return ""
    val_w = visible_width(value)
    key_w = max(1, width - val_w - 1)
    return pad_ansi(f"{pad_ansi(style(key, fg=key_fg), key_w)} {value}", width)


def render_view_tabs(
    views: Sequence[str],
    active_view: int = 1,
    *,
    hide_done: bool = False,
    hint: str = "Tab/1-3:view  h:done  j/k:scroll",
) -> str:
    """Render a 1-line interactive view switcher and hotkey strip."""
    tabs = [
        style(f"[{i}:{name}]", fg="cyan", bg=BG_PULSE, bold=True)
        if i == active_view
        else style(f" {i}:{name} ", fg="gray", dim=True)
        for i, name in enumerate(views, start=1)
    ]
    done_tag = style(" [done:hidden]", fg="yellow", dim=True) if hide_done else ""
    return f" {' '.join(tabs)}{done_tag}{style(f'  │  {hint}', fg='gray', dim=True)}"
