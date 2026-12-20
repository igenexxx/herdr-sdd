export const GUIDE_CSS = `
    :root {
      color-scheme: light dark;
      --background: #f8fafc; --card: #ffffff; --content: #f1f5f9;
      --foreground: #0f172a; --muted-foreground: #475569; --border: #cbd5e1;
      --primary: #2563eb; --primary-foreground: #ffffff;
      --success: #15803d; --warning: #b45309; --code-foreground: #1e293b;
    }
    @media (prefers-color-scheme: dark) {
      :root[data-theme="auto"] {
        --background: #0b1120; --card: #111827; --content: #1e293b;
        --foreground: #f8fafc; --muted-foreground: #94a3b8; --border: #334155;
        --primary: #3b82f6; --primary-foreground: #ffffff;
        --success: #22c55e; --warning: #f59e0b; --code-foreground: #e2e8f0;
      }
    }
    :root[data-theme="dark"] {
      color-scheme: dark;
      --background: #0b1120; --card: #111827; --content: #1e293b;
      --foreground: #f8fafc; --muted-foreground: #94a3b8; --border: #334155;
      --primary: #3b82f6; --primary-foreground: #ffffff;
      --success: #22c55e; --warning: #f59e0b; --code-foreground: #e2e8f0;
    }
    :root[data-theme="light"] { color-scheme: light; }
    *, *::before, *::after { box-sizing: border-box; }
    body { margin: 0; background: var(--background); color: var(--foreground); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; font-size: 14px; line-height: 1.5; }
    code, pre, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
    .container { max-width: 1480px; margin: 0 auto; padding: 20px 16px; display: flex; flex-direction: column; gap: 16px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
    .box { background: var(--content); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
    .row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .row-between { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }
    .stack { display: flex; flex-direction: column; gap: 10px; }
    .grid-arch { display: grid; grid-template-columns: 1fr; gap: 16px; align-items: start; }
    @media (min-width: 1120px) { .grid-arch { grid-template-columns: 8fr 4fr; } }
    button, select { font: inherit; font-size: 12px; border-radius: 8px; border: 1px solid var(--border); background: var(--content); color: var(--foreground); padding: 6px 12px; cursor: pointer; }
    .btn-primary { background: var(--primary); border-color: var(--primary); color: var(--primary-foreground); font-weight: 600; }
    .muted { color: var(--muted-foreground); font-size: 12px; margin: 4px 0 0; }
    pre.payload { margin: 0; padding: 10px 12px; border-radius: 8px; background: var(--content); border: 1px solid var(--border); font-size: 12px; color: var(--code-foreground); overflow-x: auto; white-space: pre-wrap; }
    [role="tablist"] { display: flex; gap: 4px; overflow-x: auto; border-top: 1px solid var(--border); padding-top: 6px; }
    [role="tab"] { position: relative; flex: none; padding: 9px 14px; font-size: 13px; background: transparent; border: none; color: var(--muted-foreground); }
    [role="tab"][aria-selected="true"] { color: var(--foreground); font-weight: 600; }
    [role="tab"][aria-selected="true"]::after { content: ""; position: absolute; inset: auto 0 0; border-block-end: 3px solid var(--primary); }
    .diagram-stage { content-visibility: auto; contain-intrinsic-size: auto none auto 540px; overflow-x: auto; }
    #archSvg { width: 100%; min-width: 640px; height: auto; display: block; user-select: none; }
    .arch-node { cursor: pointer; transition: opacity 0.2s ease; }
    .arch-node.dimmed { opacity: 0.34; }
    .arch-halo { fill: none; stroke: var(--primary); stroke-width: 3; opacity: 0; pointer-events: none; }
    .arch-node.active-node .arch-halo { opacity: 0.9; animation: haloPulse 1.5s ease-in-out infinite; }
    @keyframes haloPulse { 0%, 100% { stroke-width: 3; opacity: 0.9; } 50% { stroke-width: 6; opacity: 0.45; } }
    .arch-edge { fill: none; stroke-linecap: round; stroke-linejoin: round; }
    .arch-edge.idle-edge { stroke: var(--border); stroke-width: 1.8; opacity: 0.65; }
    .arch-edge.active-edge { stroke: var(--primary); stroke-width: 3.4; stroke-dasharray: 10 7; animation: edgeFlow 0.75s linear infinite; }
    .arch-edge.retry-edge.active-edge { stroke: var(--warning); }
    @keyframes edgeFlow { to { stroke-dashoffset: -34; } }
    @media (prefers-reduced-motion: reduce) {
      .arch-edge.active-edge, .arch-node.active-node .arch-halo { animation: none; }
    }
    .storyboard-item { border: 1px solid var(--border); border-radius: 8px; padding: 12px; background: var(--content); }`;

export const GUIDE_RUNTIME_JS = `
    const GUIDE_DATA = JSON.parse(document.getElementById('guide-data').textContent);
    const GROUPS = GUIDE_DATA.groups ?? [];
    const NODES = GUIDE_DATA.nodes ?? [];
    const EDGES = GUIDE_DATA.edges ?? [];
    const SCENARIOS = GUIDE_DATA.scenarios ?? [];
    const NODE_MAP = new Map(NODES.map((n) => [n.id, n]));

    const escapeHtml = (v) =>
      String(v ?? '')
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);

    const buildRoundedOrthoPath = (pts) => {
      if (!Array.isArray(pts) || pts.length < 2) return '';
      const safe = pts.filter((pt) => Array.isArray(pt) && pt.length >= 2);
      if (safe.length < 2) return '';
      return safe.reduce((acc, pt, i) => (i === 0 ? \`M \${num(pt[0])} \${num(pt[1])}\` : \`\${acc} L \${num(pt[0])} \${num(pt[1])}\`), '');
    };

    const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const state = { scenarioIdx: 0, stepIdx: 0, playing: !prefersReducedMotion, progress: 0, elapsed: 0, lastTs: 0, visible: true, rafId: null, theme: 'auto', selectedNodeId: null };
    let activePathEls = [];

    const renderGroups = () => {
      document.getElementById('groupsLayer').innerHTML = GROUPS.map((g) => {
        const pillW = Math.max(96, Math.min(num(g.width) - 16, String(g.label ?? g.id).length * 8 + 24));
        const dash = num(g.depth) > 1 ? ' stroke-dasharray="6 4"' : '';
        return \`<g class="arch-group">
          <rect x="\${num(g.x)}" y="\${num(g.y)}" width="\${num(g.width)}" height="\${num(g.height)}" rx="14" fill="var(--content)" fill-opacity="0.35" stroke="var(--border)" stroke-width="2"\${dash} />
          <rect x="\${num(g.x)}" y="\${num(g.y)}" width="\${pillW}" height="28" rx="8" fill="#232F3E" />
          <text x="\${num(g.x) + pillW / 2}" y="\${num(g.y) + 19}" text-anchor="middle" font-size="12" font-weight="700" fill="#FFFFFF">\${escapeHtml(g.label ?? g.id)}</text>
        </g>\`;
      }).join('');
    };

    const renderInspector = (nodeId) => {
      const box = document.getElementById('nodeInspector');
      const node = NODE_MAP.get(nodeId);
      if (!node) { box.hidden = true; return; }
      box.hidden = false;
      document.getElementById('inspTitle').textContent = \`\${node.title}\${node.sub ? ' — ' + node.sub : ''}\`;
      document.getElementById('inspMeta').textContent = \`ID: \${node.id} | Group: \${node.groupId ?? 'root'}\${node.why ? ' | ' + node.why : ''}\`;
      document.getElementById('inspCode').textContent = \`Code: \${node.code || 'n/a'} | IaC: \${node.iacOrConfig || 'n/a'} | Sec: \${node.sec || 'least-privilege'}\`;
    };

    const renderStoryboard = () => {
      const sc = SCENARIOS[state.scenarioIdx];
      const host = document.getElementById('storyboardList');
      host.textContent = '';
      for (const [idx, st] of (sc?.steps ?? []).entries()) {
        const item = document.createElement('article');
        item.className = 'storyboard-item stack';
        const heading = document.createElement('strong');
        heading.textContent = \`\${idx + 1}. \${st.stage} — \${st.title} (\${st.metric})\`;
        const what = document.createElement('p');
        what.className = 'muted';
        what.textContent = st.what;
        const code = document.createElement('div');
        code.className = 'mono';
        code.style.fontSize = '12px';
        code.textContent = \`Runtime: \${st.runtimeCode} | IaC: \${st.iacOrConfigCode ?? st.cdkCode ?? ''}\`;
        item.append(heading, what, code);
        host.appendChild(item);
      }
    };

    const render = () => {
      const sc = SCENARIOS[state.scenarioIdx] ?? { steps: [] };
      const step = sc.steps[state.stepIdx];
      if (!step) return;
      const activeNodes = new Set(step.nodes ?? []);
      const activeEdges = new Set(step.edges ?? []);

      document.getElementById('edgesLayer').innerHTML = EDGES.map((e) => {
        const active = activeEdges.has(e.id);
        const retryCls = e.isRetry ? 'retry-edge' : '';
        const marker = active ? (e.isRetry ? 'url(#arr-retry)' : 'url(#arr-active)') : 'url(#arr-idle)';
        const d = e.d || buildRoundedOrthoPath(e.pts);
        return \`<path id="p-\${escapeHtml(e.id)}" d="\${escapeHtml(d)}" class="arch-edge \${retryCls} \${active ? 'active-edge' : 'idle-edge'}" marker-end="\${marker}" />\`;
      }).join('');

      document.getElementById('edgeLabelsLayer').innerHTML = EDGES.filter((e) => e.label && e.labelPos).map((e) => {
        const active = activeEdges.has(e.id);
        const w = Math.max(44, Math.min(180, e.label.length * 7.2 + 16));
        const lx = num(e.labelPos.x);
        const ly = num(e.labelPos.y);
        return \`<g opacity="\${active ? '1' : '0.78'}">
          <rect x="\${lx - w / 2}" y="\${ly - 11}" width="\${w}" height="22" rx="6" fill="var(--card)" stroke="\${active ? 'var(--primary)' : 'var(--border)'}" stroke-width="1.2" />
          <text x="\${lx}" y="\${ly + 4}" text-anchor="middle" font-size="12" fill="var(--foreground)">\${escapeHtml(e.label)}</text>
        </g>\`;
      }).join('');

      activePathEls = (step.edges ?? []).map((id) => ({ id, el: document.getElementById(\`p-\${id}\`) })).filter((x) => x.el);
      document.getElementById('packetsLayer').innerHTML = activePathEls
        .map((x) => \`<circle id="orb-\${escapeHtml(x.id)}" r="6" fill="var(--primary)" filter="url(#glow-orb)" />\`)
        .join('');

      document.getElementById('nodesLayer').innerHTML = NODES.map((n) => {
        const w = num(n.width) || 160;
        const iconDx = (w - 64) / 2;
        return \`<g class="arch-node \${activeNodes.has(n.id) ? 'active-node' : 'dimmed'}" data-node-id="\${escapeHtml(n.id)}" transform="translate(\${num(n.x)}, \${num(n.y)})">
          <rect class="arch-halo" x="\${iconDx - 6}" y="-2" width="76" height="76" rx="14" />
          <g transform="translate(\${iconDx}, 4)"><use href="#\${escapeHtml(n.icon)}" /></g>
          <text x="\${w / 2}" y="84" text-anchor="middle" font-size="13" font-weight="700" fill="var(--foreground)">\${escapeHtml(n.title)}</text>
          <text x="\${w / 2}" y="101" text-anchor="middle" font-size="12" fill="var(--muted-foreground)">\${escapeHtml(n.sub)}</text>
        </g>\`;
      }).join('');

      document.getElementById('stepTitle').textContent = \`\${step.stage} — \${step.title}\`;
      document.getElementById('stepMetric').textContent = step.metric ?? '';
      document.getElementById('stepWhat').textContent = step.what;
      document.getElementById('stepWhy').textContent = step.why;
      document.getElementById('stepCode').textContent = \`Runtime: \${step.runtimeCode} | IaC: \${step.iacOrConfigCode ?? step.cdkCode ?? ''}\`;
      document.getElementById('stepGotcha').textContent = step.gotcha;
      document.getElementById('stepPayload').textContent = step.payload;
      renderStoryboard();
    };

    const tick = (ts) => {
      if (!state.visible || document.hidden || prefersReducedMotion) { state.rafId = null; return; }
      const dt = state.lastTs ? Math.min(80, ts - state.lastTs) : 0;
      state.lastTs = ts;
      state.progress = (state.progress + dt / 1500) % 1;
      activePathEls.forEach((x) => {
        const len = x.el.getTotalLength();
        if (!Number.isFinite(len) || len <= 0) return;
        const pt = x.el.getPointAtLength(state.progress * len);
        const orb = document.getElementById(\`orb-\${x.id}\`);
        if (orb) { orb.setAttribute('cx', pt.x.toFixed(1)); orb.setAttribute('cy', pt.y.toFixed(1)); }
      });
      if (state.playing && SCENARIOS[state.scenarioIdx]?.steps?.length > 1) {
        state.elapsed += dt;
        if (state.elapsed > 3800) {
          state.elapsed = 0;
          state.stepIdx = (state.stepIdx + 1) % SCENARIOS[state.scenarioIdx].steps.length;
          render();
        }
      }
      state.rafId = requestAnimationFrame(tick);
    };

    const ensureLoop = () => {
      if (state.visible && !document.hidden && !prefersReducedMotion && !state.rafId) {
        state.lastTs = 0;
        state.rafId = requestAnimationFrame(tick);
      }
    };

    const tabs = [...document.querySelectorAll('[role="tab"]')];
    const activateTab = (tabId, focusTab = false) => {
      tabs.forEach((tab) => {
        const selected = tab.id === tabId;
        tab.setAttribute('aria-selected', String(selected));
        tab.tabIndex = selected ? 0 : -1;
        const panel = document.getElementById(tab.getAttribute('aria-controls'));
        if (panel) {
          if (selected) panel.removeAttribute('hidden');
          else panel.setAttribute('hidden', 'until-found');
        }
        if (selected && focusTab) tab.focus();
      });
    };

    tabs.forEach((tab, idx) => {
      tab.addEventListener('click', () => activateTab(tab.id));
      tab.addEventListener('keydown', (ev) => {
        if (ev.key === 'ArrowRight') activateTab(tabs[(idx + 1) % tabs.length].id, true);
        else if (ev.key === 'ArrowLeft') activateTab(tabs[(idx - 1 + tabs.length) % tabs.length].id, true);
        else if (ev.key === 'Home') activateTab(tabs[0].id, true);
        else if (ev.key === 'End') activateTab(tabs[tabs.length - 1].id, true);
      });
    });
    document.querySelectorAll('[role="tabpanel"]').forEach((panel) => {
      panel.addEventListener('beforematch', () => activateTab(panel.getAttribute('aria-labelledby')));
    });

    document.getElementById('nodesLayer').addEventListener('click', (ev) => {
      const target = ev.target.closest('[data-node-id]');
      if (target) {
        state.selectedNodeId = target.getAttribute('data-node-id');
        renderInspector(state.selectedNodeId);
      }
    });

    const stage = document.getElementById('diagramStage');
    if ('contentVisibility' in document.documentElement.style) {
      stage.addEventListener('contentvisibilityautostatechange', (ev) => { state.visible = !ev.skipped; if (state.visible) ensureLoop(); });
    }
    document.addEventListener('visibilitychange', () => { if (!document.hidden) ensureLoop(); });

    const sel = document.getElementById('scenarioSelect');
    sel.innerHTML = SCENARIOS.map((s, i) => \`<option value="\${i}">\${escapeHtml(s.name)}</option>\`).join('');
    sel.addEventListener('change', () => { state.scenarioIdx = Number(sel.value) || 0; state.stepIdx = 0; state.elapsed = 0; render(); });
    document.getElementById('btnPrev').addEventListener('click', () => {
      const n = SCENARIOS[state.scenarioIdx]?.steps?.length ?? 0;
      if (!n) return;
      state.stepIdx = (state.stepIdx - 1 + n) % n;
      render();
    });
    document.getElementById('btnNext').addEventListener('click', () => {
      const n = SCENARIOS[state.scenarioIdx]?.steps?.length ?? 0;
      if (!n) return;
      state.stepIdx = (state.stepIdx + 1) % n;
      render();
    });
    document.getElementById('btnPlay').addEventListener('click', () => { state.playing = !state.playing; document.getElementById('btnPlay').textContent = state.playing ? 'Pause' : 'Play'; ensureLoop(); });
    document.getElementById('themeToggle').addEventListener('click', () => {
      const next = { auto: 'light', light: 'dark', dark: 'auto' }[state.theme];
      state.theme = next;
      document.documentElement.setAttribute('data-theme', next);
      document.getElementById('themeToggle').textContent = \`Theme: \${next[0].toUpperCase()}\${next.slice(1)}\`;
    });

    renderGroups();
    render();
    ensureLoop();`;
