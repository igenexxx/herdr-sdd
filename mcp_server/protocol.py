"""MCP JSON-RPC 2.0 protocol engine (tools, resources, MCP Apps, Tasks, Elicitation)."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from . import __version__
from .elicitation import (
    build_approval_elicitation,
    build_elicitation_result,
    validate_against_schema,
)
from .tasks import (
    DEFAULT_TTL_MS,
    MAX_WAIT_SEC,
    TaskError,
    TaskManager,
    TaskNotFoundError,
    TaskStateError,
)
from .tools import (
    TOOL_NAMES,
    ToolContext,
    ToolInputError,
    execute_tool,
    list_tool_definitions,
)
from .ui_apps import MCP_APP_MIME, list_resources, read_resource

__all__ = [
    "DEFAULT_PROTOCOL_VERSION",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "ElicitationCallback",
    "McpProtocolEngine",
    "SessionState",
    "make_error",
    "make_result",
]

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("2025-11-25", "2025-06-18", "2026-07-28")
DEFAULT_PROTOCOL_VERSION = "2025-11-25"
_MAX_TTL_MS = 3_600_000
_MIN_TTL_MS = 1_000
_INTERNAL_ERRORS = (OSError, RuntimeError, LookupError, ArithmeticError, ValueError, TypeError)

ElicitationCallback = Callable[[dict[str, Any]], Mapping[str, Any]]


@dataclass
class SessionState:
    """Per-connection negotiated MCP protocol capabilities."""

    protocol_version: str = DEFAULT_PROTOCOL_VERSION
    initialized: bool = False
    client_supports_elicitation: bool = False


class _RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def make_result(req_id: Any, result: Mapping[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": dict(result)}


def make_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _valid_request_id(req_id: Any) -> bool:
    return req_id is None or (isinstance(req_id, (str, int)) and not isinstance(req_id, bool))


def _require_task_id(params: Mapping[str, Any]) -> str:
    tid = params.get("taskId")
    if not isinstance(tid, str) or not tid.strip():
        raise _RpcError(-32602, "Missing or invalid taskId")
    return tid.strip()


def _parse_task_ttl(task_spec: Any) -> int:
    if not isinstance(task_spec, Mapping):
        raise _RpcError(-32602, "params.task must be a JSON object")
    raw_ttl = task_spec.get("ttl")
    if raw_ttl is None:
        return DEFAULT_TTL_MS
    if isinstance(raw_ttl, bool) or not isinstance(raw_ttl, int):
        raise _RpcError(-32602, "params.task.ttl must be an integer")
    return max(_MIN_TTL_MS, min(raw_ttl, _MAX_TTL_MS))


def _extract_elicitation_update(params: Mapping[str, Any]) -> tuple[str, Any]:
    nested = params.get("elicitationResponse")
    if not isinstance(nested, Mapping):
        nested = params.get("response")
    source = nested if isinstance(nested, Mapping) else params
    action = source.get("action")
    if not isinstance(action, str):
        raise _RpcError(-32602, "tasks/update requires string 'action' (accept, decline, or cancel)")
    return action, source.get("content")


class McpProtocolEngine:
    """Stateless-per-request JSON-RPC 2.0 MCP engine backed by TaskManager and ToolContext."""

    def __init__(
        self,
        tool_ctx: ToolContext,
        *,
        task_manager: TaskManager | None = None,
        elicitation_callback: ElicitationCallback | None = None,
    ) -> None:
        self._tool_ctx = tool_ctx
        self._tasks = task_manager or TaskManager()
        self._elicitation_callback = elicitation_callback
        self._default_session = SessionState()

    @property
    def tasks(self) -> TaskManager:
        return self._tasks

    def close(self) -> None:
        self._tasks.close()

    def handle_message(
        self,
        msg: Any,
        *,
        session: SessionState | None = None,
    ) -> dict[str, Any] | None:
        """Dispatch a decoded JSON-RPC 2.0 message; return None for notifications."""
        if not isinstance(msg, Mapping):
            return make_error(None, -32600, "Invalid Request: expected JSON object")
        has_id = "id" in msg
        req_id = msg.get("id") if has_id else None
        if has_id and not _valid_request_id(req_id):
            return make_error(None, -32600, "Invalid Request: unsupported JSON-RPC id")
        if msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str) or not msg["method"]:
            return make_error(req_id, -32600, "Invalid Request: missing jsonrpc '2.0' or method")

        method = msg["method"]
        raw_params = msg.get("params")
        if raw_params is None:
            params: Mapping[str, Any] = {}
        elif isinstance(raw_params, Mapping):
            params = raw_params
        else:
            return None if not has_id else make_error(req_id, -32602, "Invalid params: expected JSON object")

        active_session = session if session is not None else self._default_session
        if not has_id:
            if method == "notifications/initialized":
                active_session.initialized = True
            return None

        try:
            return make_result(req_id, self._dispatch(method, params, active_session))
        except _RpcError as exc:
            return make_error(req_id, exc.code, exc.message, exc.data)
        except (ToolInputError, TaskNotFoundError, TaskStateError, TaskError) as exc:
            return make_error(req_id, -32602, str(exc))
        except _INTERNAL_ERRORS as exc:
            return make_error(req_id, -32603, f"Internal error: {exc}")

    def _dispatch(
        self,
        method: str,
        params: Mapping[str, Any],
        session: SessionState,
    ) -> dict[str, Any]:
        if method == "initialize":
            return self._handle_initialize(params, session)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": list_tool_definitions()}
        if method == "tools/call":
            return self._handle_tools_call(params, session)
        if method == "resources/list":
            return {"resources": list_resources()}
        if method == "resources/read":
            return self._handle_resources_read(params)
        if method == "tasks/get":
            return self._tasks.get_task(_require_task_id(params))
        if method == "tasks/result":
            return self._handle_tasks_result(params)
        if method == "tasks/list":
            return {"tasks": self._tasks.list_tasks()}
        if method == "tasks/cancel":
            return self._tasks.cancel_task(_require_task_id(params))
        if method == "tasks/update":
            return self._handle_tasks_update(params)
        raise _RpcError(-32601, f"Method not found: {method}")

    def _handle_initialize(self, params: Mapping[str, Any], session: SessionState) -> dict[str, Any]:
        requested = params.get("protocolVersion")
        negotiated = (
            requested
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        caps = params.get("capabilities")
        session.protocol_version = negotiated
        session.client_supports_elicitation = bool(
            isinstance(caps, Mapping) and isinstance(caps.get("elicitation"), Mapping)
        )
        return {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "tasks": {
                    "list": {},
                    "cancel": {},
                    "requests": {"tools": {"call": {}}},
                },
                "extensions": {
                    "io.modelcontextprotocol/ui": {"mimeTypes": [MCP_APP_MIME]},
                    "io.modelcontextprotocol/tasks": {},
                },
            },
            "serverInfo": {
                "name": "herdr-sdd-mcp",
                "version": __version__,
            },
        }

    def _handle_tools_call(self, params: Mapping[str, Any], session: SessionState) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOL_NAMES:
            raise _RpcError(-32602, f"Unknown tool: {name!r}")
        raw_args = params.get("arguments")
        if raw_args is None:
            arguments: Mapping[str, Any] = {}
        elif isinstance(raw_args, Mapping):
            arguments = raw_args
        else:
            raise _RpcError(-32602, "tools/call arguments must be a JSON object")

        task_spec = params.get("task")
        ttl_ms = _parse_task_ttl(task_spec) if task_spec is not None else DEFAULT_TTL_MS

        if name == "sdd_request_approval":
            return self._handle_approval_call(arguments, session, ttl_ms=ttl_ms)
        if task_spec is not None:
            meta = self._tasks.submit_async(
                name,
                lambda: execute_tool(self._tool_ctx, name, dict(arguments)),
                ttl_ms=ttl_ms,
            )
            return {"task": meta}
        return execute_tool(self._tool_ctx, name, arguments)

    def _handle_approval_call(
        self,
        arguments: Mapping[str, Any],
        session: SessionState,
        *,
        ttl_ms: int,
    ) -> dict[str, Any]:
        try:
            elicitation = build_approval_elicitation(arguments)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ToolInputError(str(exc)) from exc
        if session.client_supports_elicitation and self._elicitation_callback is not None:
            reply = self._elicitation_callback(dict(elicitation))
            if not isinstance(reply, Mapping):
                raise _RpcError(-32603, "Interactive elicitation callback must return a mapping")
            action = str(reply.get("action") or "")
            if action == "accept":
                try:
                    validated = validate_against_schema(reply.get("content"), elicitation["requestedSchema"])
                except (ValueError, TypeError, OverflowError) as exc:
                    raise _RpcError(-32602, str(exc)) from exc
                return build_elicitation_result(elicitation, action="accept", content=validated)
            if action in ("decline", "cancel"):
                return build_elicitation_result(elicitation, action=action, content=None)
            raise _RpcError(-32602, f"Invalid elicitation response action: {action!r}")

        task_detail = self._tasks.create_input_required("sdd_request_approval", elicitation, ttl_ms=ttl_ms)
        structured = {"status": "input_required", "taskId": task_detail["taskId"], "elicitation": elicitation}
        return {
            "task": task_detail,
            "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
            "structuredContent": structured,
            "isError": False,
        }

    def _handle_resources_read(self, params: Mapping[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri.strip():
            raise _RpcError(-32602, "resources/read requires non-empty string 'uri'")
        try:
            content = read_resource(uri.strip())
        except KeyError as exc:
            raise _RpcError(-32002, f"Resource not found: {uri}") from exc
        return {"contents": [content]}

    def _handle_tasks_result(self, params: Mapping[str, Any]) -> dict[str, Any]:
        task_id = _require_task_id(params)
        raw_timeout = params.get("timeoutMs")
        timeout_sec = MAX_WAIT_SEC
        if raw_timeout is not None:
            if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)):
                raise _RpcError(-32602, "timeoutMs must be a finite number")
            try:
                timeout_ms = float(raw_timeout)
            except (ValueError, TypeError, OverflowError) as exc:
                raise _RpcError(-32602, "timeoutMs must be a finite number") from exc
            if not math.isfinite(timeout_ms):
                raise _RpcError(-32602, "timeoutMs must be a finite number")
            timeout_sec = max(0.0, min(timeout_ms / 1000.0, MAX_WAIT_SEC))
        return self._tasks.get_result(task_id, timeout_sec=timeout_sec)

    def _handle_tasks_update(self, params: Mapping[str, Any]) -> dict[str, Any]:
        task_id = _require_task_id(params)
        action, content = _extract_elicitation_update(params)
        return self._tasks.update_task(task_id, action=action, content=content)
