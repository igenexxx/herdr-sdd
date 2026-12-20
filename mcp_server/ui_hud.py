"""Zero-CDN interactive SDD HUD Dashboard MCP App (text/html;profile=mcp-app)."""

from __future__ import annotations

__all__ = ["render_hud_app_html"]


def render_hud_app_html(bridge_js: str) -> str:
    """Render self-contained offline HTML for ui://herdr-sdd/hud-dashboard."""
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="auto">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="color-scheme" content="light dark" />
  <title>Herdr SDD HUD Dashboard</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #f8fafc; --card: #ffffff; --surface: #f1f5f9; --fg: #0f172a;
      --muted: #475569; --border: #cbd5e1; --accent: #2563eb;
      --ok: #15803d; --warn: #b45309; --err: #b91c1c;
    }}
    @media (prefers-color-scheme: dark) {{
      :root[data-theme="auto"] {{
        --bg: #0b1120; --card: #111827; --surface: #1e293b; --fg: #f8fafc;
        --muted: #94a3b8; --border: #334155; --accent: #3b82f6;
        --ok: #22c55e; --warn: #f59e0b; --err: #f87171;
      }}
    }}
    :root[data-theme="dark"] {{
      color-scheme: dark;
      --bg: #0b1120; --card: #111827; --surface: #1e293b; --fg: #f8fafc;
      --muted: #94a3b8; --border: #334155; --accent: #3b82f6;
      --ok: #22c55e; --warn: #f59e0b; --err: #f87171;
    }}
    :root[data-theme="light"] {{ color-scheme: light; }}
    *, *::before, *::after {{ box-sizing: border-box; }}
    body {{ margin: 0; padding: 14px; background: var(--bg); color: var(--fg); font: 13px/1.45 system-ui, -apple-system, sans-serif; }}
    .wrap {{ max-width: 1120px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }}
    .row {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }}
    .meta {{ display: flex; flex-wrap: wrap; gap: 8px; color: var(--muted); font-size: 12px; }}
    .pill {{ display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface); font-size: 11px; font-weight: 600; }}
    .pill.ok {{ color: var(--ok); border-color: var(--ok); }}
    .pill.warn {{ color: var(--warn); border-color: var(--warn); }}
    .pill.err {{ color: var(--err); border-color: var(--err); }}
    .pill.run {{ color: var(--accent); border-color: var(--accent); }}
    button {{ font: inherit; font-size: 12px; padding: 5px 10px; border-radius: 7px; border: 1px solid var(--border); background: var(--surface); color: var(--fg); cursor: pointer; }}
    button:hover {{ border-color: var(--accent); }}
    .bar-track {{ width: 100%; height: 8px; border-radius: 999px; background: var(--surface); overflow: hidden; margin-top: 8px; }}
    .bar-fill {{ height: 100%; background: var(--accent); transition: width 0.2s ease; width: 0%; }}
    @media (prefers-reduced-motion: reduce) {{ .bar-fill {{ transition: none; }} }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 10px; }}
    .unit-title {{ font-weight: 600; margin: 4px 0 6px; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; color: var(--muted); }}
    .empty {{ color: var(--muted); text-align: center; padding: 18px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="card">
      <div class="row">
        <div>
          <strong id="slugTitle" style="font-size:15px">Herdr SDD HUD Dashboard</strong>
          <div id="headerMeta" class="meta">Waiting for sdd_hud_dashboard tool result...</div>
        </div>
        <div class="row">
          <span id="finopsBadge" class="pill">FinOps: n/a</span>
          <button type="button" id="btnRefresh">Refresh</button>
        </div>
      </div>
      <div class="bar-track" role="progressbar" aria-label="Slice completion"><div id="barFill" class="bar-fill"></div></div>
    </header>
    <section id="unitsGrid" class="grid" aria-live="polite"></section>
  </div>
  <script>{bridge_js}</script>
  <script>
    (function () {{
      "use strict";
      const slugTitle = document.getElementById("slugTitle");
      const headerMeta = document.getElementById("headerMeta");
      const finopsBadge = document.getElementById("finopsBadge");
      const barFill = document.getElementById("barFill");
      const unitsGrid = document.getElementById("unitsGrid");
      const btnRefresh = document.getElementById("btnRefresh");

      function clearNode(el) {{
        while (el.firstChild) {{ el.removeChild(el.firstChild); }}
      }}

      function statusClass(status) {{
        const s = String(status || "pending").toLowerCase();
        if (s === "merged" || s === "done") {{ return "ok"; }}
        if (s === "running" || s === "briefed") {{ return "run"; }}
        if (s === "review" || s === "stale") {{ return "warn"; }}
        if (s === "blocked" || s === "failed") {{ return "err"; }}
        return "";
      }}

      function makeEl(tag, cls, text) {{
        const el = document.createElement(tag);
        if (cls) {{ el.className = cls; }}
        if (typeof text === "string") {{ el.textContent = text; }}
        return el;
      }}

      function fmtTokens(n) {{
        if (typeof n !== "number" || !Number.isFinite(n) || n <= 0) {{ return ""; }}
        if (n >= 1000000) {{ return (n / 1000000).toFixed(1) + "M"; }}
        if (n >= 1000) {{ return (n / 1000).toFixed(1) + "k"; }}
        return String(Math.round(n));
      }}

      function fmtDuration(sec) {{
        if (typeof sec !== "number" || !Number.isFinite(sec) || sec < 0) {{ return ""; }}
        const total = Math.floor(sec);
        if (total < 60) {{ return total + "s"; }}
        const mins = Math.floor(total / 60);
        const remSec = total % 60;
        if (mins < 60) {{ return mins + "m" + String(remSec).padStart(2, "0") + "s"; }}
        const hrs = Math.floor(mins / 60);
        const remMin = mins % 60;
        return hrs + "h" + String(remMin).padStart(2, "0") + "m";
      }}

      function renderDashboard(data) {{
        if (!data || typeof data !== "object") {{ return; }}
        const slug = String(data.changeSlug || "Active Workspace");
        const tier = data.tier ? ("Tier " + String(data.tier)) : "Tier ?";
        const shift = data.leadShift ? ("Shift #" + String(data.leadShift)) : "";
        const sum = data.summary && typeof data.summary === "object" ? data.summary : {{}};
        const done = Number(sum.done || 0);
        const total = Number(sum.total || 0);
        const pct = Math.max(0, Math.min(100, Number(sum.progressPct || 0)));

        slugTitle.textContent = "SDD Slice: " + slug;
        headerMeta.textContent = [tier, shift, done + "/" + total + " done (" + pct + "%)"].filter(Boolean).join(" | ");
        barFill.style.width = pct + "%";

        const fin = data.finops && typeof data.finops === "object" ? data.finops : null;
        if (fin && typeof fin.total_usd === "number" && Number.isFinite(fin.total_usd)) {{
          const cachePct = typeof fin.cache_hit_ratio === "number" ? Math.round(fin.cache_hit_ratio * 100) + "% cache" : "n/a";
          const totTok = typeof fin.total_tokens === "number" && Number.isFinite(fin.total_tokens)
            ? fin.total_tokens
            : (Number(fin.total_input_tokens || 0) + Number(fin.total_output_tokens || 0)
              + Number(fin.total_cache_read_tokens || 0) + Number(fin.total_cache_creation_tokens || 0));
          const tokStr = fmtTokens(totTok);
          finopsBadge.textContent = (tokStr ? ("Σ " + tokStr + " tok · ") : "") + "$" + fin.total_usd.toFixed(2) + " (" + cachePct + ")";
        }} else {{
          finopsBadge.textContent = "FinOps: $0.00";
        }}

        clearNode(unitsGrid);
        const units = Array.isArray(data.units) ? data.units : [];
        if (units.length === 0) {{
          unitsGrid.appendChild(makeEl("div", "card empty", "No SDD units found in plan.json or .orchestrator/state.json."));
          return;
        }}
        for (const u of units) {{
          if (!u || typeof u !== "object") {{ continue; }}
          const card = makeEl("article", "card");
          const top = makeEl("div", "row");
          top.appendChild(makeEl("strong", "", String(u.id || "?")));
          const st = String(u.status || "pending");
          top.appendChild(makeEl("span", "pill " + statusClass(st), st));
          card.appendChild(top);
          card.appendChild(makeEl("div", "unit-title", String(u.title || "")));
          const durText = (typeof u.durationSec === "number" && Number.isFinite(u.durationSec) && u.durationSec >= 0)
            ? fmtDuration(u.durationSec)
            : "";
          let finText = "";
          const uFin = fin && fin.by_unit && typeof fin.by_unit === "object" ? fin.by_unit[String(u.id || "")] : null;
          if (uFin && typeof uFin === "object") {{
            const uTok = typeof uFin.total_tokens === "number" && Number.isFinite(uFin.total_tokens)
              ? uFin.total_tokens
              : (Number(uFin.input_tokens || 0) + Number(uFin.output_tokens || 0)
                + Number(uFin.cache_read_tokens || 0) + Number(uFin.cache_creation_tokens || 0));
            const uTokStr = fmtTokens(uTok);
            const uUsdStr = (typeof uFin.cost_usd === "number" && Number.isFinite(uFin.cost_usd) && uFin.cost_usd > 0)
              ? ("$" + uFin.cost_usd.toFixed(2))
              : "";
            if (uTokStr && uUsdStr) {{ finText = uTokStr + "/" + uUsdStr; }}
            else {{ finText = uTokStr || uUsdStr; }}
          }}
          const info = [
            u.role ? ("role=" + String(u.role)) : "",
            u.modelTier ? ("tier=" + String(u.modelTier)) : "",
            u.machine ? ("@" + String(u.machine)) : "",
            durText,
            finText
          ].filter(Boolean).join(" | ");
          if (info) {{ card.appendChild(makeEl("div", "mono", info)); }}
          unitsGrid.appendChild(card);
        }}
      }}

      btnRefresh.addEventListener("click", function () {{
        btnRefresh.disabled = true;
        window.HERDR_MCP_BRIDGE.callTool("sdd_hud_dashboard", {{}}).finally(function () {{
          btnRefresh.disabled = false;
        }});
      }});

      window.HERDR_MCP_BRIDGE.onToolResult(renderDashboard);
      window.HERDR_MCP_BRIDGE.init();
    }})();
  </script>
</body>
</html>
"""
