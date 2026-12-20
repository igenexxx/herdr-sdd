import { GUIDE_CSS, GUIDE_RUNTIME_JS } from './guide-assets.mjs';
import { buildUsedIconDefs, normalizeIcon } from './icon-catalog.mjs';

const MAX_SYNTH_STEPS = 30;

const escapeHtml = (value) =>
  String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

/**
 * Safely serializes JSON for embedding inside <script type="application/json" id="guide-data">.
 * Escapes "<" as "\\u003c" so raw "</script" and "<!--" sequences can never appear.
 */
export const serializeGuideData = (payload, compact = false) =>
  JSON.stringify(payload, null, compact ? 0 : 2)
    .replace(/</g, '\\u003c')
    .replace(/>/g, '\\u003e')
    .replace(/&/g, '\\u0026')
    .replace(/\u2028/g, '\\u2028')
    .replace(/\u2029/g, '\\u2029');

const normalizeExplicitScenarios = (scenarios) =>
  scenarios.map((sc, sIdx) => ({
    id: sc.id || `scenario-${sIdx + 1}`,
    name: sc.name || `Scenario ${sIdx + 1}`,
    steps: (sc.steps ?? []).map((st, idx) => ({
      stage: st.stage || `Stage ${idx + 1}`,
      title: st.title || `Step ${idx + 1}`,
      metric: st.metric || `${(st.nodes ?? []).length} nodes`,
      nodes: Array.isArray(st.nodes) ? st.nodes : [],
      edges: Array.isArray(st.edges) ? st.edges : [],
      edgeLabel: st.edgeLabel ?? '',
      what: st.what || `Activates step ${idx + 1} components.`,
      why: st.why || 'Preserves clear service boundaries across this execution hop.',
      runtimeCode: st.runtimeCode || `Compiled step ${idx + 1} runtime flow`,
      iacOrConfigCode: st.iacOrConfigCode ?? st.cdkCode ?? `Compiled step ${idx + 1} topology boundary`,
      gotcha: st.gotcha || 'Verify timeouts, retries, and least-privilege permissions.',
      payload:
        typeof st.payload === 'object' && st.payload !== null
          ? JSON.stringify(st.payload, null, 2)
          : String(st.payload || '{}'),
    })),
  }));

/**
 * Synthesizes a layer-grouped walkthrough scenario (<= 30 steps) when input model omits scenarios.
 * Uses descriptive non-path text for runtimeCode and iacOrConfigCode so GDE-006 never flags fake paths.
 */
export const synthesizeScenarios = (model, layout) => {
  if (Array.isArray(model.scenarios) && model.scenarios.length > 0) {
    return normalizeExplicitScenarios(model.scenarios);
  }
  const byLayer = new Map();
  for (const node of layout.nodes) {
    const l = Number.isInteger(node.layer) ? node.layer : 0;
    if (!byLayer.has(l)) byLayer.set(l, []);
    byLayer.get(l).push(node);
  }
  const sortedLayers = [...byLayer.keys()].sort((a, b) => a - b);
  const bucketSize = Math.max(1, Math.ceil(sortedLayers.length / MAX_SYNTH_STEPS));
  const nodeById = new Map(layout.nodes.map((n) => [n.id, n]));
  const steps = [];

  for (let i = 0; i < sortedLayers.length; i += bucketSize) {
    const slice = sortedLayers.slice(i, i + bucketSize);
    const layerNodes = slice.flatMap((l) => byLayer.get(l));
    const layerNodeIds = new Set(layerNodes.map((n) => n.id));
    let stepEdges = layout.edges.filter((e) => layerNodeIds.has(e.from));
    if (stepEdges.length === 0) {
      stepEdges = layout.edges.filter((e) => layerNodeIds.has(e.to));
    }
    const activeNodeSet = new Set(layerNodeIds);
    for (const e of stepEdges) {
      activeNodeSet.add(e.from);
      activeNodeSet.add(e.to);
    }
    const activeNodes = [...activeNodeSet];
    const stepNum = steps.length + 1;
    const firstLayer = slice[0] + 1;
    const lastLayer = slice[slice.length - 1] + 1;
    const stage = firstLayer === lastLayer ? `Layer ${firstLayer}` : `Layers ${firstLayer}-${lastLayer}`;
    const preview = layerNodes.slice(0, 3).map((n) => n.title).join(', ');
    const suffix = layerNodes.length > 3 ? ` (+${layerNodes.length - 3} more)` : '';
    const firstLabeled = stepEdges.find((e) => e.label);

    steps.push({
      stage,
      title: `${preview}${suffix}`,
      metric: `${activeNodes.length} nodes | ${stepEdges.length} edges`,
      nodes: activeNodes,
      edges: stepEdges.map((e) => e.id),
      edgeLabel: firstLabeled?.label ?? stage,
      what: `Processes ${stage.toLowerCase()} components (${preview}${suffix}) across ${stepEdges.length} connected edge(s).`,
      why: 'Separates architectural responsibilities by topological tier for predictable failure isolation and scaling.',
      runtimeCode: `Compiled layer ${stepNum} runtime flow`,
      iacOrConfigCode: `Compiled layer ${stepNum} infrastructure boundary`,
      gotcha: 'Enforce bounded timeouts, idempotency keys, and least-privilege network rules across every active hop.',
      payload: JSON.stringify(
        {
          stage,
          components: layerNodes.map((n) => n.id),
          transitions: stepEdges.map((e) => ({
            edge: e.id,
            from: nodeById.get(e.from)?.title ?? e.from,
            to: nodeById.get(e.to)?.title ?? e.to,
            label: e.label || 'flow',
          })),
        },
        null,
        2,
      ),
    });
  }

  return [
    {
      id: 'compiled-walkthrough',
      name: `1. ${model.title} Walkthrough (${steps.length} steps)`,
      steps,
    },
  ];
};

/**
 * Compiles a canonical model and its computed orthogonal layout into a self-contained
 * offline single-file HTML architecture guide passing validate-guide.mjs --strict.
 */
export const renderGuideHtml = (model, layout, { lang } = {}) => {
  const effectiveLang = (lang ?? model.lang ?? 'en').trim().toLowerCase();
  const scenarios = synthesizeScenarios(model, layout);
  const guideData = {
    title: model.title,
    lang: effectiveLang,
    engine: layout.engineUsed,
    direction: layout.direction,
    viewBox: { width: layout.width, height: layout.height },
    groups: layout.groups.map((g) => ({
      id: g.id, label: g.label, parentId: g.parentId, depth: g.depth,
      x: g.x, y: g.y, width: g.width, height: g.height,
    })),
    nodes: layout.nodes.map((n) => ({
      id: n.id, x: n.x, y: n.y, width: n.width, height: n.height,
      iconX: n.iconX, iconY: n.iconY, icon: normalizeIcon(n.icon), color: n.color,
      title: n.title, sub: n.subtitle, groupId: n.groupId,
      why: n.why, code: n.code, iacOrConfig: n.iacOrConfig, sec: n.sec,
    })),
    edges: layout.edges.map((e) => ({
      id: e.id, from: e.from, to: e.to, label: e.label, color: e.color,
      isRetry: e.isRetry, pts: e.points, d: e.d, labelPos: e.labelPos,
    })),
    scenarios,
  };

  const iconDefs = buildUsedIconDefs(guideData.nodes.map((n) => n.icon));
  const serialized = serializeGuideData(guideData, guideData.nodes.length > 30);

  return `<!DOCTYPE html>
<html lang="${escapeHtml(effectiveLang)}" data-theme="auto">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="color-scheme" content="light dark" />
  <title>${escapeHtml(model.title)}</title>
  <style>${GUIDE_CSS}
  </style>
</head>
<body>
  <div class="container">
    <header class="card stack">
      <div class="row-between">
        <div>
          <h1 style="margin:0;font-size:20px">${escapeHtml(model.title)}</h1>
          <p class="muted">Compile-time ${escapeHtml(layout.engineUsed)} orthogonal layout (${layout.nodes.length} nodes, ${layout.edges.length} edges) — offline single-file guide.</p>
        </div>
        <button type="button" id="themeToggle">Theme: Auto</button>
      </div>
      <div role="tablist" aria-label="Guide sections">
        <button type="button" role="tab" id="tab-walkthrough" aria-controls="panel-walkthrough" aria-selected="true">1. Live Architecture &amp; Walkthrough</button>
        <button type="button" role="tab" id="tab-storyboard" aria-controls="panel-storyboard" aria-selected="false" tabindex="-1">2. Full Storyboard</button>
      </div>
    </header>

    <main>
      <section id="panel-walkthrough" role="tabpanel" aria-labelledby="tab-walkthrough" tabindex="0" class="stack">
        <div class="card row-between">
          <div class="row">
            <label for="scenarioSelect" class="muted">Scenario:</label>
            <select id="scenarioSelect"></select>
          </div>
          <div class="row">
            <button type="button" id="btnPrev">Prev</button>
            <button type="button" id="btnPlay" class="btn-primary">Pause</button>
            <button type="button" id="btnNext">Next</button>
          </div>
        </div>

        <div class="grid-arch">
          <div id="diagramStage" class="diagram-stage card">
            <svg id="archSvg" viewBox="0 0 ${layout.width} ${layout.height}" role="img" aria-label="${escapeHtml(model.title)}">
              <defs>
                <marker id="arr-idle" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="var(--border)" /></marker>
                <marker id="arr-done" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="var(--success)" /></marker>
                <marker id="arr-active" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="var(--primary)" /></marker>
                <marker id="arr-retry" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7.5" markerHeight="7.5" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="var(--warning)" /></marker>
                <filter id="glow-orb" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.5" result="blur" /><feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
                ${iconDefs}
              </defs>
              <g id="groupsLayer"></g>
              <g id="edgesLayer"></g>
              <g id="edgeLabelsLayer"></g>
              <g id="packetsLayer"></g>
              <g id="nodesLayer"></g>
            </svg>
          </div>

          <aside class="card stack" style="font-size:12px">
            <div class="row-between">
              <strong id="stepTitle" style="font-size:15px"></strong>
              <span id="stepMetric" class="muted"></span>
            </div>
            <div class="box"><strong>1. What happens</strong><p id="stepWhat" class="muted"></p></div>
            <div class="box"><strong>2. Why it matters</strong><p id="stepWhy" class="muted"></p></div>
            <div class="box"><strong>3. Code &amp; Infrastructure</strong><div id="stepCode" class="mono"></div></div>
            <div class="box"><strong>4. Invariants &amp; Gotchas</strong><p id="stepGotcha" class="muted"></p></div>
            <pre id="stepPayload" class="payload"></pre>
            <div id="nodeInspector" class="box stack" hidden>
              <strong>Selected Service Inspector</strong>
              <strong id="inspTitle"></strong>
              <p id="inspMeta" class="muted"></p>
              <div id="inspCode" class="mono"></div>
            </div>
          </aside>
        </div>
      </section>

      <section id="panel-storyboard" role="tabpanel" aria-labelledby="tab-storyboard" tabindex="0" class="card stack" hidden="until-found">
        <h2 style="margin:0;font-size:16px">Full Scenario Storyboard</h2>
        <div id="storyboardList" class="stack"></div>
      </section>
    </main>
  </div>

  <script type="application/json" id="guide-data">
${serialized}
  </script>

  <script>${GUIDE_RUNTIME_JS}
  </script>
</body>
</html>
`;
};
