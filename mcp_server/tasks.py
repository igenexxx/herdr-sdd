"""Thread-safe durable MCP Tasks engine backed by a bounded thread pool."""

from __future__ import annotations

import concurrent.futures
import secrets
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .elicitation import (
    VALID_ELICITATION_ACTIONS,
    build_elicitation_result,
    validate_against_schema,
)

__all__ = [
    "DEFAULT_POLL_INTERVAL_MS",
    "DEFAULT_TTL_MS",
    "MAX_TASKS",
    "MAX_WAIT_SEC",
    "TERMINAL_STATUSES",
    "TaskError",
    "TaskManager",
    "TaskNotFoundError",
    "TaskStateError",
    "validate_against_schema",
]

MAX_TASKS = 256
DEFAULT_POLL_INTERVAL_MS = 250
DEFAULT_TTL_MS = 300_000
MAX_WAIT_SEC = 10.0
TERMINAL_STATUSES: frozenset[str] = frozenset({"completed", "failed", "cancelled"})
_WORKER_ERRORS = (OSError, ValueError, TypeError, KeyError, RuntimeError, LookupError, ArithmeticError)


class TaskError(ValueError):
    """Base error for MCP task validation or execution failures."""


class TaskNotFoundError(TaskError):
    """Raised when a requested taskId does not exist."""


class TaskStateError(TaskError):
    """Raised when an operation is invalid for the task's current status."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class _TaskRecord:
    task_id: str
    tool_name: str
    status: str
    status_message: str
    created_at: str
    last_updated_at: str
    ttl: int
    poll_interval: int
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    elicitation: dict[str, Any] | None = None
    done_event: threading.Event = field(default_factory=threading.Event)
    future: concurrent.futures.Future[Any] | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "taskId": self.task_id,
            "status": self.status,
            "statusMessage": self.status_message,
            "createdAt": self.created_at,
            "lastUpdatedAt": self.last_updated_at,
            "ttl": self.ttl,
            "pollInterval": self.poll_interval,
        }

    def detail(self) -> dict[str, Any]:
        out = self.summary()
        if self.status == "completed" and self.result is not None:
            out["result"] = self.result
        elif self.status == "failed" and self.error is not None:
            out["error"] = self.error
        elif self.status == "input_required" and self.elicitation is not None:
            out["elicitation"] = self.elicitation
        return out


class TaskManager:
    """Bounded, thread-safe durable MCP task registry with background execution."""

    def __init__(
        self,
        *,
        max_tasks: int = MAX_TASKS,
        max_workers: int = 4,
        poll_interval_ms: int = DEFAULT_POLL_INTERVAL_MS,
    ) -> None:
        if max_tasks < 1:
            raise ValueError("max_tasks must be >= 1")
        self._max_tasks = max_tasks
        self._poll_interval_ms = poll_interval_ms
        self._lock = threading.Lock()
        self._tasks: OrderedDict[str, _TaskRecord] = OrderedDict()
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, max_workers),
            thread_name_prefix="herdr-mcp-task",
        )
        self._closed = False

    def _evict_locked(self) -> None:
        while len(self._tasks) >= self._max_tasks:
            terminal_id = next(
                (tid for tid, rec in self._tasks.items() if rec.status in TERMINAL_STATUSES),
                None,
            )
            if terminal_id is not None:
                del self._tasks[terminal_id]
            else:
                self._tasks.popitem(last=False)

    def _make_record(
        self,
        *,
        tool_name: str,
        status: str,
        status_message: str,
        ttl_ms: int,
        elicitation: dict[str, Any] | None = None,
    ) -> _TaskRecord:
        now = _utc_now_iso()
        return _TaskRecord(
            task_id=f"task_{secrets.token_hex(8)}",
            tool_name=tool_name,
            status=status,
            status_message=status_message,
            created_at=now,
            last_updated_at=now,
            ttl=ttl_ms,
            poll_interval=self._poll_interval_ms,
            elicitation=elicitation,
        )

    def submit_async(
        self,
        tool_name: str,
        work_fn: Callable[[], dict[str, Any]],
        *,
        ttl_ms: int = DEFAULT_TTL_MS,
    ) -> dict[str, Any]:
        """Register a working task and execute work_fn on the bounded thread pool."""
        with self._lock:
            if self._closed:
                raise TaskStateError("TaskManager is closed")
            self._evict_locked()
            rec = self._make_record(
                tool_name=tool_name,
                status="working",
                status_message=f"Executing {tool_name}",
                ttl_ms=ttl_ms,
            )
            self._tasks[rec.task_id] = rec
            rec.future = self._executor.submit(self._run_worker, rec.task_id, work_fn)
            return rec.summary()

    def _run_worker(self, task_id: str, work_fn: Callable[[], dict[str, Any]]) -> None:
        try:
            res = work_fn()
        except _WORKER_ERRORS as exc:
            with self._lock:
                rec = self._tasks.get(task_id)
                if rec is None or rec.status in TERMINAL_STATUSES:
                    return
                rec.status = "failed"
                rec.status_message = str(exc) or exc.__class__.__name__
                rec.error = {"code": -32603, "message": rec.status_message}
                rec.last_updated_at = _utc_now_iso()
                rec.done_event.set()
            return
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None or rec.status in TERMINAL_STATUSES:
                return
            rec.status = "completed"
            rec.status_message = "Completed"
            rec.result = res
            rec.last_updated_at = _utc_now_iso()
            rec.done_event.set()

    def create_input_required(
        self,
        tool_name: str,
        elicitation: Mapping[str, Any],
        *,
        status_message: str = "Awaiting user approval input",
        ttl_ms: int = DEFAULT_TTL_MS,
    ) -> dict[str, Any]:
        """Create a durable input_required task resumable via tasks/update."""
        with self._lock:
            if self._closed:
                raise TaskStateError("TaskManager is closed")
            self._evict_locked()
            rec = self._make_record(
                tool_name=tool_name,
                status="input_required",
                status_message=status_message,
                ttl_ms=ttl_ms,
                elicitation=dict(elicitation),
            )
            self._tasks[rec.task_id] = rec
            return rec.detail()

    def get_task(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise TaskNotFoundError(f"Unknown taskId: {task_id!r}")
            return rec.detail()

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._lock:
            return [rec.summary() for rec in self._tasks.values()]

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise TaskNotFoundError(f"Unknown taskId: {task_id!r}")
            if rec.status in TERMINAL_STATUSES:
                raise TaskStateError(f"Task {task_id!r} is already {rec.status}")
            rec.status = "cancelled"
            rec.status_message = "Cancelled by client"
            rec.last_updated_at = _utc_now_iso()
            if rec.future is not None:
                rec.future.cancel()
            rec.done_event.set()
            return rec.summary()

    def get_result(self, task_id: str, *, timeout_sec: float = MAX_WAIT_SEC) -> dict[str, Any]:
        bounded = max(0.0, min(float(timeout_sec), MAX_WAIT_SEC))
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise TaskNotFoundError(f"Unknown taskId: {task_id!r}")
            if rec.status == "input_required":
                raise TaskStateError(f"Task {task_id!r} requires input via tasks/update")
            done_event = rec.done_event
        done_event.wait(timeout=bounded)
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise TaskNotFoundError(f"Unknown taskId: {task_id!r}")
            if rec.status == "completed" and rec.result is not None:
                return dict(rec.result)
            if rec.status == "failed":
                msg = str((rec.error or {}).get("message") or "Task failed")
                raise TaskStateError(msg)
            if rec.status == "cancelled":
                raise TaskStateError(f"Task {task_id!r} was cancelled")
            raise TaskStateError(f"Task {task_id!r} did not complete within {bounded:.1f}s")

    def update_task(self, task_id: str, *, action: str, content: Any = None) -> dict[str, Any]:
        """Resolve an input_required elicitation task using strict schema validation."""
        if not isinstance(action, str) or action not in VALID_ELICITATION_ACTIONS:
            raise TaskError(f"Invalid elicitation action {action!r}; expected one of accept, decline, cancel")
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                raise TaskNotFoundError(f"Unknown taskId: {task_id!r}")
            if rec.status != "input_required" or rec.elicitation is None:
                raise TaskStateError(f"Task {task_id!r} is not awaiting input (status={rec.status})")
            schema = rec.elicitation.get("requestedSchema")
            if action == "accept":
                try:
                    validated = validate_against_schema(content, schema if isinstance(schema, Mapping) else {})
                except (ValueError, TypeError, OverflowError) as exc:
                    raise TaskError(str(exc)) from exc
                rec.result = build_elicitation_result(rec.elicitation, action="accept", content=validated)
                rec.status = "completed"
                rec.status_message = "Approval response accepted"
            else:
                rec.result = build_elicitation_result(rec.elicitation, action=action, content=None)
                rec.status = "cancelled"
                rec.status_message = f"Elicitation {action}d by client"
            rec.last_updated_at = _utc_now_iso()
            rec.done_event.set()
            return rec.detail()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for rec in self._tasks.values():
                if rec.status not in TERMINAL_STATUSES:
                    rec.status = "cancelled"
                    rec.status_message = "Server shutting down"
                    rec.last_updated_at = _utc_now_iso()
                    if rec.future is not None:
                        rec.future.cancel()
                    rec.done_event.set()
        self._executor.shutdown(wait=False, cancel_futures=True)
