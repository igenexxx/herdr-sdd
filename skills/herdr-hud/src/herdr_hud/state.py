"""Atomic JSON state and session directory helpers (outside project repo by default)."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .config import SessionPathsConfig

_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def sanitize_id(value: str) -> str:
    return _SAFE_SEGMENT_RE.sub("_", value).strip("_") or "default"


def resolve_session_dir(
    paths_cfg: SessionPathsConfig,
    *,
    workspace_id: str,
    lead_pane_id: str,
    explicit_dir: str | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Resolve session directory under TMPDIR so git repositories stay completely clean."""
    if explicit_dir:
        return Path(explicit_dir).expanduser().resolve()
    environ = os.environ if env is None else env
    tmp_root = Path(environ.get("TMPDIR") or tempfile.gettempdir())
    slug = f"{sanitize_id(workspace_id)}-{sanitize_id(lead_pane_id)}"
    return tmp_root / paths_cfg.base_dir_name / slug


def read_json_file(path: Path) -> dict[str, Any]:
    """Read a JSON object file, returning an empty dict if missing or malformed."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return dict(data) if isinstance(data, Mapping) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    """Atomically write JSON via temp file + os.replace to prevent torn reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
