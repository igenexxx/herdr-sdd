"""Modular MCP Apps registry and shared postMessage JSON-RPC bridge."""

from __future__ import annotations

import json
from typing import Any

from . import __version__
from .ui_guide import render_guide_app_html
from .ui_hud import render_hud_app_html

__all__ = [
    "ARCHITECTURE_GUIDE_URI",
    "HUD_DASHBOARD_URI",
    "MCP_APP_META",
    "MCP_APP_MIME",
    "build_bridge_script",
    "list_resources",
    "read_resource",
]

MCP_APP_MIME = "text/html;profile=mcp-app"
HUD_DASHBOARD_URI = "ui://herdr-sdd/hud-dashboard"
ARCHITECTURE_GUIDE_URI = "ui://herdr-sdd/architecture-guide"

MCP_APP_META: dict[str, Any] = {
    "ui": {
        "csp": {
            "connectDomains": [],
            "resourceDomains": [],
        }
    }
}


def build_bridge_script(app_name: str, app_version: str, default_tool: str) -> str:
    """Build strict zero-CDN postMessage JSON-RPC 2.0 MCP Apps host bridge JS."""
    cfg = json.dumps(
        {"name": app_name, "version": app_version, "defaultTool": default_tool},
        ensure_ascii=False,
    ).replace("<", "\\u003c")
    return f"""(function () {{
  "use strict";
  const CFG = {cfg};
  const pending = new Map();
  let nextId = 1;
  let initId = null;
  let ready = false;
  let resultHandler = null;
  let hostHandler = null;

  function postRpc(payload) {{
    if (window.parent && window.parent !== window) {{
      window.parent.postMessage(payload, "*");
    }}
  }}

  function sendNotification(method, params) {{
    postRpc({{ jsonrpc: "2.0", method: method, params: params || {{}} }});
  }}

  function sendRequest(method, params) {{
    const id = nextId++;
    return new Promise(function (resolve, reject) {{
      pending.set(id, {{ resolve: resolve, reject: reject }});
      postRpc({{ jsonrpc: "2.0", id: id, method: method, params: params || {{}} }});
    }});
  }}

  function extractPayload(result) {{
    if (!result || typeof result !== "object") {{ return null; }}
    if (result.structuredContent && typeof result.structuredContent === "object") {{
      return result.structuredContent;
    }}
    if (Array.isArray(result.content)) {{
      for (const item of result.content) {{
        if (item && item.type === "text" && typeof item.text === "string") {{
          try {{ return JSON.parse(item.text); }} catch (_e) {{ return {{ rawText: item.text }}; }}
        }}
      }}
    }}
    return result;
  }}

  function applyHostContext(ctx) {{
    if (!ctx || typeof ctx !== "object") {{ return; }}
    if (ctx.theme === "dark" || ctx.theme === "light") {{
      document.documentElement.dataset.theme = ctx.theme;
    }}
    if (typeof hostHandler === "function") {{
      hostHandler(ctx);
    }}
  }}

  function reportSize() {{
    const el = document.documentElement;
    const width = Math.ceil(el.scrollWidth || window.innerWidth || 0);
    const height = Math.ceil(document.body ? document.body.scrollHeight : el.scrollHeight || 0);
    sendNotification("ui/notifications/size-changed", {{ width: width, height: height }});
  }}

  window.addEventListener("message", function (event) {{
    if (event.source !== window.parent) {{ return; }}
    const msg = event.data;
    if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0") {{ return; }}
    if (typeof msg.id !== "undefined" && msg.id !== null && pending.has(msg.id)) {{
      const waiter = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) {{
        waiter.reject(msg.error);
        return;
      }}
      if (msg.id === initId) {{
        ready = true;
        sendNotification("ui/notifications/initialized", {{}});
        if (msg.result && msg.result.hostContext) {{
          applyHostContext(msg.result.hostContext);
        }}
        reportSize();
      }}
      waiter.resolve(msg.result);
      return;
    }}
    if (msg.method === "ui/notifications/tool-result" && typeof resultHandler === "function") {{
      resultHandler(extractPayload(msg.params));
      reportSize();
      return;
    }}
    if (msg.method === "ui/notifications/host-context-changed") {{
      applyHostContext(msg.params);
      reportSize();
    }}
  }});

  window.HERDR_MCP_BRIDGE = {{
    onToolResult: function (fn) {{ resultHandler = fn; }},
    onHostContext: function (fn) {{ hostHandler = fn; }},
    reportSize: reportSize,
    isReady: function () {{ return ready; }},
    callTool: function (name, args) {{
      return sendRequest("tools/call", {{ name: name || CFG.defaultTool, arguments: args || {{}} }})
        .then(function (res) {{
          const data = extractPayload(res);
          if (typeof resultHandler === "function" && data) {{
            resultHandler(data);
          }}
          reportSize();
          return data;
        }});
    }},
    init: function () {{
      initId = nextId;
      sendRequest("ui/initialize", {{
        protocolVersion: "2026-01-26",
        appInfo: {{ name: CFG.name, version: CFG.version }},
        appCapabilities: {{}}
      }}).catch(function () {{}});
      if (typeof ResizeObserver !== "undefined" && document.body) {{
        const ro = new ResizeObserver(function () {{ reportSize(); }});
        ro.observe(document.body);
      }}
    }}
  }};
}})();"""


def _copy_meta() -> dict[str, Any]:
    return {"ui": {"csp": {"connectDomains": [], "resourceDomains": []}}}


def list_resources() -> list[dict[str, Any]]:
    """Return MCP resources/list entries for all built-in MCP Apps."""
    return [
        {
            "uri": HUD_DASHBOARD_URI,
            "name": "Herdr SDD HUD Dashboard",
            "description": "Live read-only SDD wave progress, unit statuses, and FinOps dashboard.",
            "mimeType": MCP_APP_MIME,
            "_meta": _copy_meta(),
        },
        {
            "uri": ARCHITECTURE_GUIDE_URI,
            "name": "Herdr SDD Architecture Guide Viewer",
            "description": "Offline interactive SVG architecture graph and step-by-step walkthrough viewer.",
            "mimeType": MCP_APP_MIME,
            "_meta": _copy_meta(),
        },
    ]


def read_resource(uri: str) -> dict[str, Any]:
    """Return MCP resources/read content item for a known ui://herdr-sdd/* resource."""
    if uri == HUD_DASHBOARD_URI:
        bridge = build_bridge_script("herdr-sdd-hud-dashboard", __version__, "sdd_hud_dashboard")
        return {
            "uri": HUD_DASHBOARD_URI,
            "mimeType": MCP_APP_MIME,
            "text": render_hud_app_html(bridge),
            "_meta": _copy_meta(),
        }
    if uri == ARCHITECTURE_GUIDE_URI:
        bridge = build_bridge_script("herdr-sdd-architecture-guide", __version__, "sdd_architecture_guide")
        return {
            "uri": ARCHITECTURE_GUIDE_URI,
            "mimeType": MCP_APP_MIME,
            "text": render_guide_app_html(bridge),
            "_meta": _copy_meta(),
        }
    raise KeyError(f"Unknown MCP resource URI: {uri!r}")
