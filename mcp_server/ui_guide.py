"""Zero-CDN interactive Architecture Guide MCP App (text/html;profile=mcp-app)."""

from __future__ import annotations

__all__ = ["render_guide_app_html"]


def render_guide_app_html(bridge_js: str) -> str:
    """Render self-contained offline HTML for ui://herdr-sdd/architecture-guide."""
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="auto">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="color-scheme" content="light dark" />
  <title>Herdr SDD Architecture Guide</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #f8fafc; --card: #ffffff; --surface: #f1f5f9; --fg: #0f172a;
      --muted: #475569; --border: #cbd5e1; --accent: #2563eb; --ok: #15803d;
    }}
    @media (prefers-color-scheme: dark) {{
      :root[data-theme="auto"] {{
        --bg: #0b1120; --card: #111827; --surface: #1e293b; --fg: #f8fafc;
        --muted: #94a3b8; --border: #334155; --accent: #3b82f6; --ok: #22c55e;
      }}
    }}
    :root[data-theme="dark"] {{
      color-scheme: dark;
      --bg: #0b1120; --card: #111827; --surface: #1e293b; --fg: #f8fafc;
      --muted: #94a3b8; --border: #334155; --accent: #3b82f6; --ok: #22c55e;
    }}
    :root[data-theme="light"] {{ color-scheme: light; }}
    *, *::before, *::after {{ box-sizing: border-box; }}
    body {{ margin: 0; padding: 14px; background: var(--bg); color: var(--fg); font: 13px/1.45 system-ui, -apple-system, sans-serif; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }}
    .row {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }}
    .controls {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
    button, select {{ font: inherit; font-size: 12px; padding: 5px 10px; border-radius: 7px; border: 1px solid var(--border); background: var(--surface); color: var(--fg); cursor: pointer; }}
    .layout {{ display: grid; grid-template-columns: 1fr; gap: 12px; }}
    @media (min-width: 860px) {{ .layout {{ grid-template-columns: 7fr 5fr; }} }}
    svg {{ width: 100%; height: auto; display: block; background: var(--surface); border-radius: 8px; border: 1px solid var(--border); }}
    .box {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; margin-top: 8px; }}
    .muted {{ color: var(--muted); font-size: 12px; margin: 4px 0 0; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; white-space: pre-wrap; word-break: break-word; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="card row">
      <div>
        <strong id="guideTitle" style="font-size:15px">Interactive Architecture Guide</strong>
        <div id="guideMeta" class="muted">Waiting for sdd_architecture_guide tool result...</div>
      </div>
      <div class="controls">
        <select id="scenarioSelect" aria-label="Scenario"></select>
        <button type="button" id="btnPrev">Prev</button>
        <button type="button" id="btnNext">Next</button>
        <button type="button" id="btnRefresh">Refresh</button>
      </div>
    </header>
    <div class="layout">
      <div class="card">
        <svg id="graphSvg" viewBox="0 0 960 400" role="img" aria-label="Architecture graph"></svg>
      </div>
      <aside class="card">
        <strong id="stepTitle">No step selected</strong>
        <div id="stepStage" class="muted"></div>
        <div class="box"><strong>What happens</strong><p id="stepWhat" class="muted"></p></div>
        <div class="box"><strong>Why it matters</strong><p id="stepWhy" class="muted"></p></div>
        <div class="box"><strong>Code &amp; Config</strong><div id="stepCode" class="mono"></div></div>
        <div class="box"><strong>Gotcha</strong><p id="stepGotcha" class="muted"></p></div>
      </aside>
    </div>
  </div>
  <script>{bridge_js}</script>
  <script>
    (function () {{
      "use strict";
      const guideTitle = document.getElementById("guideTitle");
      const guideMeta = document.getElementById("guideMeta");
      const scenarioSelect = document.getElementById("scenarioSelect");
      const btnPrev = document.getElementById("btnPrev");
      const btnNext = document.getElementById("btnNext");
      const btnRefresh = document.getElementById("btnRefresh");
      const graphSvg = document.getElementById("graphSvg");
      const stepTitle = document.getElementById("stepTitle");
      const stepStage = document.getElementById("stepStage");
      const stepWhat = document.getElementById("stepWhat");
      const stepWhy = document.getElementById("stepWhy");
      const stepCode = document.getElementById("stepCode");
      const stepGotcha = document.getElementById("stepGotcha");

      let model = {{ entry: "", title: "Architecture Guide", nodes: [], edges: [], scenarios: [] }};
      let scenarioIdx = 0;
      let stepIdx = 0;

      function num(v, fallback) {{
        const n = Number(v);
        return Number.isFinite(n) ? n : (fallback || 0);
      }}

      function clearNode(el) {{
        while (el.firstChild) {{ el.removeChild(el.firstChild); }}
      }}

      function svgEl(tag, attrs) {{
        const el = document.createElementNS(graphSvg.namespaceURI, tag);
        for (const key of Object.keys(attrs || {{}})) {{
          el.setAttribute(key, String(attrs[key]));
        }}
        return el;
      }}

      function currentStep() {{
        const sc = model.scenarios[scenarioIdx];
        if (!sc || !Array.isArray(sc.steps) || sc.steps.length === 0) {{ return null; }}
        return sc.steps[Math.max(0, Math.min(stepIdx, sc.steps.length - 1))];
      }}

      function renderGraph(step) {{
        clearNode(graphSvg);
        const activeNodes = new Set(step && Array.isArray(step.nodes) ? step.nodes : []);
        const activeEdges = new Set(step && Array.isArray(step.edges) ? step.edges : []);
        const nodePos = new Map();
        let maxX = 900;
        let maxY = 360;

        for (let i = 0; i < model.nodes.length; i++) {{
          const n = model.nodes[i] || {{}};
          const x = num(n.x, 40 + (i % 4) * 220);
          const y = num(n.y, 60 + Math.floor(i / 4) * 140);
          nodePos.set(String(n.id || i), {{ x: x, y: y }});
          if (x + 180 > maxX) {{ maxX = x + 180; }}
          if (y + 110 > maxY) {{ maxY = y + 110; }}
        }}
        graphSvg.setAttribute("viewBox", "0 0 " + Math.ceil(maxX) + " " + Math.ceil(maxY));

        for (const e of model.edges) {{
          if (!e || typeof e !== "object") {{ continue; }}
          const isAct = activeEdges.has(e.id);
          const stroke = isAct ? "var(--accent)" : "var(--border)";
          const width = isAct ? "3" : "1.8";
          if (Array.isArray(e.pts) && e.pts.length >= 2) {{
            const d = e.pts.map(function (pt, idx) {{
              return (idx === 0 ? "M " : " L ") + num(pt[0], 0) + " " + num(pt[1], 0);
            }}).join("");
            graphSvg.appendChild(svgEl("path", {{ d: d, fill: "none", stroke: stroke, "stroke-width": width }}));
          }} else if (nodePos.has(e.from) && nodePos.has(e.to)) {{
            const a = nodePos.get(e.from);
            const b = nodePos.get(e.to);
            graphSvg.appendChild(svgEl("line", {{
              x1: a.x + 70, y1: a.y + 32, x2: b.x + 70, y2: b.y + 32,
              stroke: stroke, "stroke-width": width
            }}));
          }}
        }}

        for (let i = 0; i < model.nodes.length; i++) {{
          const n = model.nodes[i] || {{}};
          const id = String(n.id || i);
          const pos = nodePos.get(id);
          const isAct = activeNodes.size === 0 || activeNodes.has(id);
          const g = svgEl("g", {{ opacity: isAct ? "1" : "0.42" }});
          g.appendChild(svgEl("rect", {{
            x: pos.x, y: pos.y, width: 148, height: 64, rx: 10,
            fill: "var(--card)", stroke: activeNodes.has(id) ? "var(--accent)" : "var(--border)",
            "stroke-width": activeNodes.has(id) ? "2.6" : "1.4"
          }}));
          const titleEl = svgEl("text", {{ x: pos.x + 12, y: pos.y + 26, fill: "var(--fg)", "font-size": "13", "font-weight": "600" }});
          titleEl.textContent = String(n.title || id).slice(0, 22);
          const subEl = svgEl("text", {{ x: pos.x + 12, y: pos.y + 46, fill: "var(--muted)", "font-size": "12" }});
          subEl.textContent = String(n.sub || "").slice(0, 24);
          g.appendChild(titleEl);
          g.appendChild(subEl);
          graphSvg.appendChild(g);
        }}
      }}

      function renderStep() {{
        const step = currentStep();
        renderGraph(step);
        if (!step) {{
          stepTitle.textContent = "No walkthrough steps available";
          stepStage.textContent = "";
          stepWhat.textContent = "";
          stepWhy.textContent = "";
          stepCode.textContent = "";
          stepGotcha.textContent = "";
          return;
        }}
        const sc = model.scenarios[scenarioIdx];
        stepTitle.textContent = String(step.title || "Step " + (stepIdx + 1));
        stepStage.textContent = [
          String(step.stage || ""),
          "Step " + (stepIdx + 1) + "/" + sc.steps.length,
          step.metric ? String(step.metric) : ""
        ].filter(Boolean).join(" | ");
        stepWhat.textContent = String(step.what || "");
        stepWhy.textContent = String(step.why || "");
        const iac = step.iacOrConfigCode || step.cdkCode || "";
        stepCode.textContent = [
          step.runtimeCode ? ("Runtime: " + String(step.runtimeCode)) : "",
          iac ? ("IaC/Config: " + String(iac)) : ""
        ].filter(Boolean).join("\\n");
        stepGotcha.textContent = String(step.gotcha || "");
      }}

      function renderGuide(data) {{
        if (!data || typeof data !== "object") {{ return; }}
        model = {{
          entry: String(data.entry || ""),
          title: String(data.title || "Architecture Guide"),
          nodes: Array.isArray(data.nodes) ? data.nodes : [],
          edges: Array.isArray(data.edges) ? data.edges : [],
          scenarios: Array.isArray(data.scenarios) ? data.scenarios : []
        }};
        scenarioIdx = 0;
        stepIdx = 0;
        guideTitle.textContent = model.title;
        guideMeta.textContent = [
          model.entry,
          model.nodes.length + " nodes",
          model.edges.length + " edges",
          model.scenarios.length + " scenarios"
        ].filter(Boolean).join(" | ");

        clearNode(scenarioSelect);
        for (let i = 0; i < model.scenarios.length; i++) {{
          const opt = document.createElement("option");
          opt.value = String(i);
          opt.textContent = String((model.scenarios[i] && model.scenarios[i].name) || ("Scenario " + (i + 1)));
          scenarioSelect.appendChild(opt);
        }}
        renderStep();
      }}

      scenarioSelect.addEventListener("change", function () {{
        scenarioIdx = Number(scenarioSelect.value) || 0;
        stepIdx = 0;
        renderStep();
      }});
      btnPrev.addEventListener("click", function () {{
        const sc = model.scenarios[scenarioIdx];
        if (!sc || !Array.isArray(sc.steps) || sc.steps.length === 0) {{ return; }}
        stepIdx = (stepIdx - 1 + sc.steps.length) % sc.steps.length;
        renderStep();
      }});
      btnNext.addEventListener("click", function () {{
        const sc = model.scenarios[scenarioIdx];
        if (!sc || !Array.isArray(sc.steps) || sc.steps.length === 0) {{ return; }}
        stepIdx = (stepIdx + 1) % sc.steps.length;
        renderStep();
      }});
      btnRefresh.addEventListener("click", function () {{
        if (!model.entry) {{ return; }}
        btnRefresh.disabled = true;
        window.HERDR_MCP_BRIDGE.callTool("sdd_architecture_guide", {{ entry: model.entry }}).finally(function () {{
          btnRefresh.disabled = false;
        }});
      }});

      window.HERDR_MCP_BRIDGE.onToolResult(renderGuide);
      window.HERDR_MCP_BRIDGE.init();
    }})();
  </script>
</body>
</html>
"""
