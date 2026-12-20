export const NODE_W = 160;
export const NODE_H = 108;
export const NODE_GAP = 48;
export const LAYER_GAP = 96;
export const GROUP_PAD = Object.freeze({ top: 44, left: 28, bottom: 28, right: 28 });
export const CANVAS_PAD = 40;
export const MIN_GROUP_W = 216;
export const ICON_SIZE = 64;
export const ROOT_CONTAINER_ID = '$root';

export const roundCoord = (v) => (Number.isFinite(Number(v)) ? Math.round(Number(v) * 10) / 10 : 0);

export const simplifyOrthoPoints = (rawPoints) => {
  if (!Array.isArray(rawPoints)) return [];
  const deduped = [];
  for (const pt of rawPoints) {
    if (!Array.isArray(pt) || pt.length < 2) continue;
    const x = roundCoord(pt[0]);
    const y = roundCoord(pt[1]);
    const prev = deduped[deduped.length - 1];
    if (!prev || Math.abs(prev[0] - x) > 0.1 || Math.abs(prev[1] - y) > 0.1) {
      deduped.push([x, y]);
    }
  }
  if (deduped.length <= 2) return deduped;
  const out = [deduped[0]];
  for (let i = 1; i < deduped.length - 1; i++) {
    const a = out[out.length - 1];
    const b = deduped[i];
    const c = deduped[i + 1];
    const collinearX = Math.abs(a[0] - b[0]) < 0.1 && Math.abs(b[0] - c[0]) < 0.1;
    const collinearY = Math.abs(a[1] - b[1]) < 0.1 && Math.abs(b[1] - c[1]) < 0.1;
    if (!collinearX && !collinearY) out.push(b);
  }
  out.push(deduped[deduped.length - 1]);
  return out;
};

/**
 * Builds a rounded orthogonal SVG path string (M ... L ... Q ... L ...) from waypoints.
 */
export const buildRoundedOrthoPath = (rawPoints, radius = 10) => {
  const pts = simplifyOrthoPoints(rawPoints);
  if (pts.length < 2) return '';
  if (pts.length === 2) return `M ${pts[0][0]} ${pts[0][1]} L ${pts[1][0]} ${pts[1][1]}`;

  const parts = [`M ${pts[0][0]} ${pts[0][1]}`];
  for (let i = 1; i < pts.length - 1; i++) {
    const prev = pts[i - 1];
    const curr = pts[i];
    const next = pts[i + 1];
    const dx1 = curr[0] - prev[0];
    const dy1 = curr[1] - prev[1];
    const dx2 = next[0] - curr[0];
    const dy2 = next[1] - curr[1];
    const len1 = Math.hypot(dx1, dy1);
    const len2 = Math.hypot(dx2, dy2);
    const r = Math.min(radius, len1 / 2, len2 / 2);
    if (r < 0.5) {
      parts.push(`L ${curr[0]} ${curr[1]}`);
      continue;
    }
    const sx = roundCoord(curr[0] - (dx1 / len1) * r);
    const sy = roundCoord(curr[1] - (dy1 / len1) * r);
    const ex = roundCoord(curr[0] + (dx2 / len2) * r);
    const ey = roundCoord(curr[1] + (dy2 / len2) * r);
    parts.push(`L ${sx} ${sy} Q ${curr[0]} ${curr[1]} ${ex} ${ey}`);
  }
  const last = pts[pts.length - 1];
  parts.push(`L ${last[0]} ${last[1]}`);
  return parts.join(' ');
};

/**
 * Computes exact arc-length midpoint { x, y } along a polyline.
 */
export const polylineMidpoint = (rawPoints) => {
  const pts = simplifyOrthoPoints(rawPoints);
  if (pts.length === 0) return { x: 0, y: 0 };
  if (pts.length === 1) return { x: pts[0][0], y: pts[0][1] };
  const segLengths = [];
  let total = 0;
  for (let i = 0; i < pts.length - 1; i++) {
    const len = Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
    segLengths.push(len);
    total += len;
  }
  if (total <= 0) return { x: pts[0][0], y: pts[0][1] };
  let remaining = total / 2;
  for (let i = 0; i < segLengths.length; i++) {
    if (remaining <= segLengths[i] && segLengths[i] > 0) {
      const t = remaining / segLengths[i];
      return {
        x: roundCoord(pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t),
        y: roundCoord(pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t),
      };
    }
    remaining -= segLengths[i];
  }
  const last = pts[pts.length - 1];
  return { x: last[0], y: last[1] };
};

export const boxesOverlap = (a, b, margin = 0) =>
  a.x < b.x + b.width + margin &&
  a.x + a.width + margin > b.x &&
  a.y < b.y + b.height + margin &&
  a.y + a.height + margin > b.y;

export const findNodeOverlaps = (nodes) => {
  const pairs = [];
  for (let i = 0; i < nodes.length; i++) {
    for (let j = i + 1; j < nodes.length; j++) {
      if (boxesOverlap(nodes[i], nodes[j], 0)) pairs.push([nodes[i].id, nodes[j].id]);
    }
  }
  return pairs;
};

export const buildAncestryChain = (groupId, groupMap) => {
  const chain = [];
  let cur = groupId ?? null;
  const seen = new Set();
  while (cur !== null && groupMap.has(cur) && !seen.has(cur)) {
    seen.add(cur);
    chain.push(cur);
    cur = groupMap.get(cur).parentId ?? null;
  }
  chain.reverse();
  return [ROOT_CONTAINER_ID, ...chain];
};

/**
 * Computes the true Lowest Common Ancestor container ID (ROOT_CONTAINER_ID or group ID)
 * for an edge connecting nodes in fromGroupId and toGroupId.
 */
export const computeLcaContainer = (fromGroupId, toGroupId, groupMap) => {
  const chainA = buildAncestryChain(fromGroupId, groupMap);
  const chainB = buildAncestryChain(toGroupId, groupMap);
  let lca = ROOT_CONTAINER_ID;
  const maxLen = Math.min(chainA.length, chainB.length);
  for (let i = 0; i < maxLen; i++) {
    if (chainA[i] !== chainB[i]) break;
    lca = chainA[i];
  }
  return lca;
};

export const computeGroupDepths = (groups) => {
  const groupMap = new Map(groups.map((g) => [g.id, g]));
  const depths = new Map();
  for (const g of groups) {
    depths.set(g.id, buildAncestryChain(g.id, groupMap).length - 1);
  }
  return depths;
};

/**
 * Runs deterministic cycle-breaking DFS, longest-path topological layer assignment,
 * and 4-pass barycenter crossing reduction over a directed graph of item IDs.
 */
export const computeTopologicalLayers = (itemIds, directedEdges, tieBreakScore = null) => {
  const ids = [...itemIds];
  const indexMap = new Map(ids.map((id, i) => [id, i]));
  const rawAdj = new Map(ids.map((id) => [id, []]));
  for (const e of directedEdges) {
    if (e.from !== e.to && rawAdj.has(e.from) && rawAdj.has(e.to)) {
      rawAdj.get(e.from).push(e.to);
    }
  }

  // 1. Cycle-breaking DFS: classify back-edges
  const state = new Map(); // 0=unvisited, 1=visiting, 2=visited
  const dagEdges = [];
  const dfs = (u) => {
    state.set(u, 1);
    for (const v of rawAdj.get(u)) {
      const st = state.get(v) ?? 0;
      if (st === 1) {
        dagEdges.push({ from: v, to: u }); // reverse back-edge virtually
      } else {
        dagEdges.push({ from: u, to: v });
        if (st === 0) dfs(v);
      }
    }
    state.set(u, 2);
  };
  for (const id of ids) {
    if ((state.get(id) ?? 0) === 0) dfs(id);
  }

  // Deduplicate virtual DAG edges and prevent self-reversals creating 2-cycles
  const preds = new Map(ids.map((id) => [id, new Set()]));
  const succs = new Map(ids.map((id) => [id, new Set()]));
  const reachable = (start, target) => {
    const seen = new Set([start]);
    const queue = [start];
    while (queue.length > 0) {
      const cur = queue.shift();
      if (cur === target) return true;
      for (const nxt of succs.get(cur)) {
        if (!seen.has(nxt)) {
          seen.add(nxt);
          queue.push(nxt);
        }
      }
    }
    return false;
  };
  for (const e of dagEdges) {
    if (e.from === e.to || succs.get(e.from).has(e.to)) continue;
    if (reachable(e.to, e.from)) continue;
    succs.get(e.from).add(e.to);
    preds.get(e.to).add(e.from);
  }

  // 2. Longest-path topological layering via Kahn's algorithm
  const inDeg = new Map(ids.map((id) => [id, preds.get(id).size]));
  const layerMap = new Map(ids.map((id) => [id, 0]));
  const queue = ids.filter((id) => inDeg.get(id) === 0);
  while (queue.length > 0) {
    const u = queue.shift();
    const uLayer = layerMap.get(u);
    for (const v of succs.get(u)) {
      if (uLayer + 1 > layerMap.get(v)) layerMap.set(v, uLayer + 1);
      inDeg.set(v, inDeg.get(v) - 1);
      if (inDeg.get(v) === 0) queue.push(v);
    }
  }

  const maxLayer = Math.max(0, ...layerMap.values());
  const layers = Array.from({ length: maxLayer + 1 }, () => []);
  for (const id of ids) layers[layerMap.get(id)].push(id);
  const scoreOf = (id) => (tieBreakScore ? tieBreakScore(id) : indexMap.get(id));
  for (const layer of layers) layer.sort((a, b) => scoreOf(a) - scoreOf(b) || indexMap.get(a) - indexMap.get(b));

  // 3. Barycenter crossing reduction (4 forward/backward sweeps)
  const posOf = new Map();
  const refreshPos = () => {
    for (const layer of layers) layer.forEach((id, idx) => posOf.set(id, idx));
  };
  const sortByNeighbors = (layer, neighborMap) => {
    layer.sort((a, b) => {
      const na = [...neighborMap.get(a)];
      const nb = [...neighborMap.get(b)];
      const ba = na.length > 0 ? na.reduce((s, x) => s + posOf.get(x), 0) / na.length : posOf.get(a);
      const bb = nb.length > 0 ? nb.reduce((s, x) => s + posOf.get(x), 0) / nb.length : posOf.get(b);
      return ba - bb || posOf.get(a) - posOf.get(b);
    });
  };
  refreshPos();
  for (let pass = 0; pass < 4; pass++) {
    for (let l = 1; l < layers.length; l++) {
      sortByNeighbors(layers[l], preds);
      refreshPos();
    }
    for (let l = layers.length - 2; l >= 0; l--) {
      sortByNeighbors(layers[l], succs);
      refreshPos();
    }
  }

  const orderMap = new Map();
  let flatOrder = 0;
  for (const layer of layers) {
    for (const id of layer) orderMap.set(id, flatOrder++);
  }
  return { layers, layerMap, orderMap };
};
