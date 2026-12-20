"""Zero-LLM Marathon Watchdog: quota cooldown auto-resume, stall detection, and safe Lead wakeup."""

from __future__ import annotations

import hashlib
import os
import re
import signal
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import AppConfig
from .herdr_client import HerdrCommandError, HerdrPort
from .herdr_insights import parse_pane_detection
from .pulse import related_workspace_ids
from .state import read_json_file, write_json_atomic

TERMINAL_UNIT_STATUSES = frozenset({"merged", "done", "skipped", "failed"})
WAKEABLE_LEAD_STATUSES = frozenset({"idle", "done"})
_MIN_QUOTA_COOLDOWN_SEC = 30
_DETECTION_ERRORS = (
    HerdrCommandError, OSError, RuntimeError, subprocess.SubprocessError,
    ValueError, TypeError, AttributeError, LookupError,
)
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


@dataclass(frozen=True)
class UnitProgress:
    revision: int
    git_fp: str
    last_activity_at: float
    last_git_change_at: float


def default_git_fingerprint(worktree: str) -> str:
    """Compute a compact SHA-1 fingerprint of HEAD + porcelain status for a worktree."""
    if not worktree or not Path(worktree).is_dir():
        return ""
    try:
        head = subprocess.run(["git", "-C", worktree, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=0.5, check=False)
        stat = subprocess.run(["git", "-C", worktree, "status", "--porcelain"], capture_output=True, text=True, timeout=0.5, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return hashlib.sha1(f"{head.stdout.strip()}\n{stat.stdout}".encode("utf-8", errors="ignore")).hexdigest()[:12]


def lead_is_wakeable(snapshot: Mapping[str, Any], lead_pane_id: str, herdr: HerdrPort | None = None) -> bool:
    """Return True strictly when lead_pane_id is idle/done with no active bg shells or subagents."""
    if not lead_pane_id:
        return False
    is_idle = any(
        isinstance(a, Mapping)
        and str(a.get("pane_id", "")) == lead_pane_id
        and str(a.get("agent_status", "")) in WAKEABLE_LEAD_STATUSES
        for a in snapshot.get("agents", [])
    )
    if not is_idle:
        return False
    if herdr is None:
        return True
    try:
        det_text = herdr.pane_read_detection(lead_pane_id, lines=25)
    except _DETECTION_ERRORS:
        return False
    if not isinstance(det_text, str):
        return False
    det = parse_pane_detection(det_text)
    return int(det.get("bg_shells", 0)) == 0 and int(det.get("subagent_count", 0)) == 0


def _non_diff_lines(text: str) -> list[str]:
    return [s for line in text.splitlines() if (s := line.lstrip()) and s[0] not in ("+", "-")]


def _match_quota_hit(text: str, patterns: tuple[str, ...]) -> str:
    lowered = tuple(pat.lower() for pat in patterns)
    for line in reversed(_non_diff_lines(text)):
        low = line.lower()
        if any(pat in low for pat in lowered):
            return line[:160]
    return ""


def _tail_from_hit(tail: str, hit: str) -> str:
    lines = _non_diff_lines(tail)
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


class MarathonWatchdog:
    """Supervises long-running Herdr SDLC orchestrations at 0 LLM tokens."""

    def __init__(
        self, *, cfg: AppConfig, herdr: HerdrPort, session_dir: Path,
        interval_sec: float | None = None, clock: Callable[[], float] = time.time,
        sleep_fn: Callable[[float], None] = time.sleep,
        git_fingerprint_fn: Callable[[str], str] = default_git_fingerprint,
    ) -> None:
        self._cfg = cfg
        self._herdr = herdr
        self._session_dir = session_dir
        self._interval = interval_sec if interval_sec is not None else cfg.watchdog.poll_interval_sec
        self._clock = clock
        self._sleep = sleep_fn
        self._git_fp = git_fingerprint_fn
        self._stop = False
        self._unit_progress: dict[str, UnitProgress] = {}
        self._seen_quota_sigs: set[str] = set()
        self._last_wake_at = 0.0
        self._lead_idle_since: float | None = None

    def _save_watchdog_state(self, hud_state: dict[str, Any], payload: Mapping[str, Any]) -> None:
        hud_state["watchdog"] = dict(payload)
        write_json_atomic(self._session_dir / self._cfg.session.state_filename, hud_state)

    def _maybe_wake_lead(self, snapshot: Mapping[str, Any], lead_pane_id: str, message: str, now: float) -> bool:
        if not lead_is_wakeable(snapshot, lead_pane_id, self._herdr):
            return False
        if (now - self._last_wake_at) < self._cfg.watchdog.wake_cooldown_sec:
            return False
        try:
            self._herdr.agent_prompt(lead_pane_id, message)
        except HerdrCommandError:
            return False
        self._last_wake_at = now
        self._lead_idle_since = None
        return True

    def _detect_limit_hit(
        self, snapshot: Mapping[str, Any], lead_pane_id: str, units: list[Mapping[str, Any]],
    ) -> tuple[str, str, str, int]:
        lead_agent = next(
            (a for a in snapshot.get("agents", []) if isinstance(a, Mapping) and str(a.get("pane_id", "")) == lead_pane_id),
            {},
        )
        candidate_panes = [
            *([] if str(lead_agent.get("agent_status", "")) == "working" or not lead_pane_id else [lead_pane_id]),
            *[str(u["paneId"]) for u in units if str(u.get("status", "")) == "running" and u.get("paneId")],
        ]
        tails: list[tuple[str, str]] = []
        for pane_id in dict.fromkeys(candidate_panes):
            try:
                tail = self._herdr.pane_read_recent(pane_id, self._cfg.watchdog.pane_tail_lines)
            except _DETECTION_ERRORS:
                tail = ""
            if not isinstance(tail, str) or not tail:
                continue
            tails.append((pane_id, tail))
            billing_hit = _match_quota_hit(tail, self._cfg.watchdog.billing_patterns)
            if billing_hit:
                return "billing", pane_id, billing_hit, 0
        for pane_id, tail in tails:
            hit = _match_quota_hit(tail, self._cfg.watchdog.quota_patterns)
            sig = f"{pane_id}:{hit}"
            if hit and sig not in self._seen_quota_sigs:
                self._seen_quota_sigs.add(sig)
                cooldown = _parse_quota_cooldown_sec(
                    _tail_from_hit(tail, hit),
                    default_sec=self._cfg.watchdog.quota_cooldown_sec,
                    max_sec=self._cfg.watchdog.max_quota_cooldown_sec,
                )
                return "quota", pane_id, hit, cooldown
        return "", "", "", 0

    def _detect_stalled_unit(self, snapshot: Mapping[str, Any], units: list[Mapping[str, Any]], now: float) -> tuple[str, str]:
        stall_sec = self._cfg.watchdog.stall_timeout_sec
        for unit in units:
            if str(unit.get("status", "")) != "running":
                continue
            uid = str(unit.get("id", "?"))
            pane_id = str(unit.get("paneId", ""))
            wt = str(unit.get("worktree", ""))
            rev = _pane_revision(snapshot, pane_id) if pane_id else 0
            gfp = self._git_fp(wt) if wt else ""
            prev = self._unit_progress.get(uid)
            if prev is None:
                self._unit_progress[uid] = UnitProgress(rev, gfp, now, now)
                continue
            last_act = now if (rev != prev.revision or gfp != prev.git_fp) else prev.last_activity_at
            last_git = now if (gfp != prev.git_fp or not wt) else prev.last_git_change_at
            self._unit_progress[uid] = UnitProgress(rev, gfp, last_act, last_git)
            if (now - last_act) >= stall_sec or (wt and (now - last_git) >= stall_sec * 2):
                return uid, pane_id
        return "", ""

    def _handle_active_cooldown(
        self, hud_state: dict[str, Any], snapshot: Mapping[str, Any], lead_pane_id: str, now: float,
    ) -> dict[str, Any] | None:
        wd = hud_state.get("watchdog") if isinstance(hud_state.get("watchdog"), Mapping) else {}
        if wd.get("status") == "billing_blocked":
            return {"done": False, "action": "billing_blocked"}
        if wd.get("status") != "quota_cooldown":
            return None
        if now < float(wd.get("resume_at", 0.0)):
            return {"done": False, "action": "cooldown_wait"}
        woke = self._maybe_wake_lead(
            snapshot, lead_pane_id,
            "[watchdog] Quota cooldown elapsed. Run §6 sweep on .orchestrator/state.json and continue.", now,
        )
        if woke:
            self._save_watchdog_state(hud_state, {"status": "watching", "updated_at": now})
        return {"done": False, "action": "quota_resumed" if woke else "cooldown_await_lead"}

    def _handle_orphan_idle(
        self, hud_state: dict[str, Any], snapshot: Mapping[str, Any], workspace_id: str,
        lead_pane_id: str, units: list[Mapping[str, Any]], now: float,
    ) -> dict[str, Any] | None:
        ws_ids = related_workspace_ids(snapshot, workspace_id)
        any_worker_running = any(
            isinstance(a, Mapping)
            and a.get("workspace_id") in ws_ids
            and str(a.get("pane_id", "")) != lead_pane_id
            and str(a.get("agent_status", "")) == "working"
            for a in snapshot.get("agents", [])
        )
        has_non_terminal = any(str(u.get("status", "")) not in TERMINAL_UNIT_STATUSES for u in units)
        if not (has_non_terminal and not any_worker_running and lead_is_wakeable(snapshot, lead_pane_id, self._herdr)):
            self._lead_idle_since = None
            return None
        if self._lead_idle_since is None:
            self._lead_idle_since = now
            return None
        if (now - self._lead_idle_since) < self._cfg.watchdog.wake_cooldown_sec:
            return None
        woke = self._maybe_wake_lead(
            snapshot, lead_pane_id,
            "[watchdog] All workers settled while non-terminal units remain. Run §6 sweep on .orchestrator/state.json and continue.",
            now,
        )
        self._save_watchdog_state(hud_state, {"status": "watching", "updated_at": now})
        return {"done": False, "action": "orphan_idle_woke" if woke else "watching"}

    def step(self) -> dict[str, Any]:
        """Run one deterministic watchdog evaluation tick."""
        now = self._clock()
        session = read_json_file(self._session_dir / self._cfg.session.session_filename)
        hud_state = read_json_file(self._session_dir / self._cfg.session.state_filename)
        project_dir = str(session.get("project_dir") or os.getcwd())
        lead_pane_id = str(session.get("lead_pane_id", ""))
        workspace_id = str(session.get("workspace_id", ""))
        orch_state = read_json_file(Path(project_dir) / ".orchestrator" / "state.json")

        if _all_units_terminal(orch_state):
            self._save_watchdog_state(hud_state, {"status": "completed", "updated_at": now})
            return {"done": True, "action": "completed"}

        try:
            snapshot = self._herdr.snapshot()
        except HerdrCommandError as exc:
            self._save_watchdog_state(hud_state, {"status": "error", "error": str(exc)[:120], "updated_at": now})
            return {"done": False, "action": "snapshot_error"}

        cooldown_res = self._handle_active_cooldown(hud_state, snapshot, lead_pane_id, now)
        if cooldown_res is not None:
            return cooldown_res

        units = [u for u in orch_state.get("units", []) if isinstance(u, Mapping)]
        hit_kind, hit_pane, hit_line, cooldown_sec = self._detect_limit_hit(snapshot, lead_pane_id, units)
        if hit_kind == "billing":
            self._save_watchdog_state(hud_state, {"status": "billing_blocked", "target": hit_pane, "reason": hit_line, "updated_at": now})
            return {"done": False, "action": "billing_blocked"}
        if hit_kind == "quota":
            self._save_watchdog_state(
                hud_state,
                {"status": "quota_cooldown", "target": hit_pane, "reason": hit_line, "resume_at": now + cooldown_sec, "updated_at": now},
            )
            return {"done": False, "action": "quota_cooldown"}

        stalled_uid, stalled_pane = self._detect_stalled_unit(snapshot, units, now)
        if stalled_uid:
            self._save_watchdog_state(hud_state, {"status": "stall_detected", "stalled_unit": stalled_uid, "pane_id": stalled_pane, "updated_at": now})
            woke = self._maybe_wake_lead(
                snapshot, lead_pane_id,
                f"[watchdog] Unit {stalled_uid} ({stalled_pane or 'no-pane'}) stalled without progress. Run §6 sweep and apply circuit-breaker recovery.",
                now,
            )
            return {"done": False, "action": "stall_woke" if woke else "stall_detected"}

        orphan_res = self._handle_orphan_idle(hud_state, snapshot, workspace_id, lead_pane_id, units, now)
        if orphan_res is not None:
            return orphan_res

        self._save_watchdog_state(hud_state, {"status": "watching", "updated_at": now})
        return {"done": False, "action": "watching"}

    def run_forever(self, *, once: bool = False) -> int:
        """Run watchdog loop until delivery completes or interrupted."""
        def _stop_handler(_signum: int, _frame: Any) -> None:
            self._stop = True

        signal.signal(signal.SIGINT, _stop_handler)
        signal.signal(signal.SIGTERM, _stop_handler)
        while not self._stop:
            res = self.step()
            if once or res.get("done"):
                return 0
            self._sleep(self._interval)
        return 0
