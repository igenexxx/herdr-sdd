"""Flock-synchronized append-only event log and lossless state materializer."""

from __future__ import annotations

import copy
import fcntl
import json
import os
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from branch_guard import _read_json_optional
from harness_probe import _write_json_atomic

_ACTIVE_UNIT_STATUSES = frozenset({"running"})
_STAGED_RETRY_STATUSES = frozenset({"pending", "briefed"})
_TERMINAL_UNIT_STATUSES = frozenset({"done", "merged", "failed", "skipped"})

__all__ = [
    "append_event",
    "ensure_private_dir",
    "events_path_for",
    "locked_state_update",
    "materialize_state",
    "read_events",
    "rebuild_state",
    "record_event",
    "state_lock",
]


def ensure_private_dir(path: Path) -> None:
    """Create directory with 0o700 permissions (preserving 0o700 on private dirs)."""
    existed = path.exists()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not existed or path.name in {".orchestrator", "policies"}:
        os.chmod(path, 0o700)


def events_path_for(state_path: Path, events_path: Path | None = None) -> Path:
    """Return events.jsonl path derived from state_path.parent unless explicitly given."""
    return events_path if events_path is not None else state_path.parent / "events.jsonl"


@contextmanager
def state_lock(state_path: Path) -> Iterator[None]:
    """Acquire an exclusive advisory flock on state_path.parent/.state.lock without unlinking."""
    ensure_private_dir(state_path.parent)
    lock_path = state_path.parent / ".state.lock"
    with lock_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _deep_merge(dst: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = copy.deepcopy(dict(dst))
    for key, val in patch.items():
        if isinstance(val, Mapping) and isinstance(out.get(key), Mapping):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = copy.deepcopy(val)
    return out


def _scan_events_file(events_path: Path) -> tuple[list[dict[str, Any]], int, bool]:
    """Return (valid_events, valid_end_offset, had_truncated_tail)."""
    if not events_path.is_file():
        return ([], 0, False)
    raw = events_path.read_bytes()
    if not raw:
        return ([], 0, False)
    lines = raw.splitlines(keepends=True)
    non_empty_indices = [i for i, chunk in enumerate(lines) if chunk.strip()]
    if not non_empty_indices:
        return ([], 0, False)
    last_non_empty = non_empty_indices[-1]
    events: list[dict[str, Any]] = []
    offset = 0
    valid_end = 0
    truncated_tail = False
    for idx, chunk in enumerate(lines):
        if not chunk.strip():
            offset += len(chunk)
            continue
        try:
            parsed = json.loads(chunk.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise TypeError("NDJSON record must be a JSON object")
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
            if idx == last_non_empty:
                truncated_tail = True
                break
            raise ValueError(f"Corrupt NDJSON event at line {idx + 1} in {events_path}: {exc}") from exc
        events.append(parsed)
        offset += len(chunk)
        valid_end = offset
    return (events, valid_end, truncated_tail)


def read_events(events_path: Path) -> list[dict[str, Any]]:
    """Read NDJSON events from events_path, tolerating a truncated trailing line."""
    events, _, _ = _scan_events_file(events_path)
    return events


def _append_event_unlocked(
    events_path: Path,
    *,
    event_type: str,
    actor: str = "lead",
    unit_id: str | None = None,
    payload: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    ensure_private_dir(events_path.parent)
    existing, valid_end, truncated_tail = _scan_events_file(events_path)
    next_seq = max((int(ev.get("seq", 0)) for ev in existing if isinstance(ev.get("seq"), int)), default=0) + 1
    record: dict[str, Any] = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "seq": next_seq,
        "actor": str(actor),
        "type": str(event_type),
        "unitId": str(unit_id) if unit_id is not None else None,
        "payload": copy.deepcopy(dict(payload)) if payload is not None else {},
    }
    encoded = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    mode = "r+b" if events_path.is_file() else "w+b"
    with events_path.open(mode) as handle:
        if truncated_tail:
            handle.seek(valid_end)
            handle.truncate(valid_end)
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        if size > 0:
            handle.seek(size - 1)
            if handle.read(1) != b"\n":
                handle.seek(0, os.SEEK_END)
                handle.write(b"\n")
        handle.seek(0, os.SEEK_END)
        handle.write(encoded)
        handle.flush()
        os.fsync(handle.fileno())
    return record


def append_event(
    events_path: Path,
    *,
    event_type: str,
    actor: str = "lead",
    unit_id: str | None = None,
    payload: Mapping[str, Any] | None = None,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Append a single NDJSON event under advisory flock."""
    lock_anchor = state_path if state_path is not None else events_path.parent / "state.json"
    with state_lock(lock_anchor):
        return _append_event_unlocked(
            events_path, event_type=event_type, actor=actor, unit_id=unit_id, payload=payload,
        )


def _parse_iso_ts(raw: Any) -> float | None:
    """Parse an ISO-8601 UTC timestamp string into epoch seconds, or None if invalid."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _stamp_unit_lifecycle(
    merged: dict[str, Any],
    had_prior_end: bool,
    unit_patch: Mapping[str, Any],
    event_ts: str | None,
) -> None:
    """Deterministically stamp startedAt and freeze endedAt/durationSec from event_ts."""
    if "status" not in unit_patch or _parse_iso_ts(event_ts) is None:
        return
    new_status = str(unit_patch.get("status", ""))
    if new_status in _STAGED_RETRY_STATUSES:
        if had_prior_end:
            for key in ("startedAt", "endedAt", "durationSec"):
                if key not in unit_patch:
                    merged.pop(key, None)
    elif new_status in _ACTIVE_UNIT_STATUSES:
        if had_prior_end:
            if "startedAt" not in unit_patch:
                merged["startedAt"] = event_ts
            if "endedAt" not in unit_patch:
                merged.pop("endedAt", None)
            if "durationSec" not in unit_patch:
                merged.pop("durationSec", None)
        elif not merged.get("startedAt") and "startedAt" not in unit_patch:
            merged["startedAt"] = event_ts
    elif new_status in _TERMINAL_UNIT_STATUSES:
        if not merged.get("endedAt") and "endedAt" not in unit_patch:
            merged["endedAt"] = event_ts
        if "durationSec" not in unit_patch and (
            merged.get("durationSec") is None or "endedAt" in unit_patch
        ):
            start_ep = _parse_iso_ts(merged.get("startedAt"))
            end_ep = _parse_iso_ts(merged.get("endedAt"))
            if start_ep is not None and end_ep is not None:
                merged["durationSec"] = max(0, int(end_ep - start_ep))


def _apply_unit_patch(
    state: dict[str, Any],
    uid: str,
    unit_patch: Mapping[str, Any],
    *,
    event_ts: str | None = None,
) -> None:
    raw_units = state.get("units")
    units: list[dict[str, Any]] = [dict(u) for u in raw_units if isinstance(u, Mapping)] if isinstance(raw_units, list) else []
    for idx, unit in enumerate(units):
        if str(unit.get("id", "")) == uid:
            had_prior_end = (
                str(unit.get("status", "")) in _TERMINAL_UNIT_STATUSES
                or unit.get("endedAt") is not None
                or unit.get("durationSec") is not None
            )
            merged = _deep_merge(unit, unit_patch)
            _stamp_unit_lifecycle(merged, had_prior_end, unit_patch, event_ts)
            units[idx] = merged
            state["units"] = units
            return
    merged = _deep_merge({"id": uid}, unit_patch)
    _stamp_unit_lifecycle(merged, False, unit_patch, event_ts)
    units.append(merged)
    state["units"] = units


def materialize_state(
    events: Sequence[Mapping[str, Any]],
    base_state: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Losslessly replay snapshot + statePatch/unitPatch events onto base_state."""
    state: dict[str, Any] = copy.deepcopy(dict(base_state)) if isinstance(base_state, Mapping) else {}
    for ev in events:
        if not isinstance(ev, Mapping):
            continue
        payload = ev.get("payload") if isinstance(ev.get("payload"), Mapping) else {}
        if isinstance(payload.get("snapshot"), Mapping):
            state = copy.deepcopy(dict(payload["snapshot"]))
        if isinstance(payload.get("statePatch"), Mapping):
            state = _deep_merge(state, payload["statePatch"])
        if isinstance(payload.get("unitPatch"), Mapping):
            uid = ev.get("unitId") or payload.get("unitId") or payload["unitPatch"].get("id")
            if uid:
                ev_ts = ev.get("ts") if isinstance(ev.get("ts"), str) else None
                _apply_unit_patch(state, str(uid), payload["unitPatch"], event_ts=ev_ts)
        seq = ev.get("seq")
        if isinstance(seq, int) and not isinstance(seq, bool):
            state["lastEventSeq"] = seq
    return state


def locked_state_update(
    state_path: Path,
    updater: Callable[[dict[str, Any]], dict[str, Any]],
    *,
    event_type: str = "state.update",
    actor: str = "lead",
    unit_id: str | None = None,
    events_path: Path | None = None,
    extra_payload: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run updater(current_state) under flock, append snapshot event, and atomically persist state."""
    ev_path = events_path_for(state_path, events_path)
    with state_lock(state_path):
        current = _read_json_optional(state_path)
        next_state = dict(updater(copy.deepcopy(current)))
        payload: dict[str, Any] = dict(extra_payload) if extra_payload else {}
        payload["snapshot"] = next_state
        event = _append_event_unlocked(
            ev_path, event_type=event_type, actor=actor, unit_id=unit_id, payload=payload,
        )
        next_state["lastEventSeq"] = event["seq"]
        _write_json_atomic(state_path, next_state)
        return (next_state, event)


def record_event(
    state_path: Path,
    *,
    event_type: str,
    actor: str = "lead",
    unit_id: str | None = None,
    state_patch: Mapping[str, Any] | None = None,
    unit_patch: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None,
    events_path: Path | None = None,
) -> dict[str, Any]:
    """Append an event under flock and materialize patches into state.json."""
    ev_path = events_path_for(state_path, events_path)
    ev_payload: dict[str, Any] = dict(payload) if payload is not None else {}
    if state_patch is not None:
        ev_payload["statePatch"] = dict(state_patch)
    if unit_patch is not None:
        ev_payload["unitPatch"] = dict(unit_patch)
    with state_lock(state_path):
        event = _append_event_unlocked(
            ev_path, event_type=event_type, actor=actor, unit_id=unit_id, payload=ev_payload,
        )
        has_mutation = any(k in ev_payload for k in ("snapshot", "statePatch", "unitPatch"))
        if state_path.is_file() or has_mutation:
            current = _read_json_optional(state_path)
            next_state = materialize_state([event], base_state=current)
            _write_json_atomic(state_path, next_state)
    return {
        "ok": True,
        "seq": event["seq"],
        "statePath": str(state_path),
        "eventsPath": str(ev_path),
    }


def rebuild_state(state_path: Path, events_path: Path | None = None) -> dict[str, Any]:
    """Replay events.jsonl under flock and atomically materialize state.json."""
    ev_path = events_path_for(state_path, events_path)
    with state_lock(state_path):
        events = read_events(ev_path)
        rebuilt = materialize_state(events)
        _write_json_atomic(state_path, rebuilt)
    return {
        "ok": True,
        "replayed": len(events),
        "lastEventSeq": int(rebuilt.get("lastEventSeq", 0)),
        "statePath": str(state_path),
    }
