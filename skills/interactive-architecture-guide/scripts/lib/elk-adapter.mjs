import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { LayoutEngineError } from './errors.mjs';
import {
  CANVAS_PAD,
  GROUP_PAD,
  ICON_SIZE,
  LAYER_GAP,
  MIN_GROUP_W,
  NODE_GAP,
  NODE_H,
  NODE_W,
  ROOT_CONTAINER_ID,
  buildRoundedOrthoPath,
  computeGroupDepths,
  computeLcaContainer,
  computeTopologicalLayers,
  polylineMidpoint,
  roundCoord,
} from './layout-geometry.mjs';

const resolveCandidateElkFile = (candidatePath) => {
  if (typeof candidatePath !== 'string' || !candidatePath.trim()) return null;
  const resolved = path.resolve(candidatePath.trim());
  const candidates = [
    resolved,
    path.join(resolved, 'lib', 'elk.bundled.js'),
    path.join(resolved, 'elkjs', 'lib', 'elk.bundled.js'),
  ];
  for (const file of candidates) {
    try {
      if (fs.statSync(file).isFile()) return file;
    } catch {
      // continue checking candidates
    }
  }
  return null;
};

/**
 * Resolves an external elkjs bundle path via explicit flag, HERDR_ELK_MODULE,
 * or externally installed node_modules/elkjs. Returns null when unavailable.
 */
export const resolveElkModulePath = (explicitPath = null) => {
  const fromArg = resolveCandidateElkFile(explicitPath);
  if (fromArg) return fromArg;
  if (explicitPath) return null;

  const fromEnv = resolveCandidateElkFile(process.env.HERDR_ELK_MODULE);
  if (fromEnv) return fromEnv;

  const resolvers = [
    () => createRequire(import.meta.url).resolve('elkjs/lib/elk.bundled.js'),
    () => createRequire(path.join(process.cwd(), 'package.json')).resolve('elkjs/lib/elk.bundled.js'),
    () => path.resolve(process.cwd(), 'node_modules', 'elkjs', 'lib', 'elk.bundled.js'),
  ];
  for (const tryResolve of resolvers) {
    try {
      const hit = resolveCandidateElkFile(tryResolve());
      if (hit) return hit;
    } catch {
      // ignore missing external elkjs
    }
  }
  return null;
};

const instantiateElk = async (elkPath) => {
  const mod = await import(pathToFileURL(elkPath).href);
  const Ctor = mod.default?.default ?? mod.default ?? mod.ELK ?? mod;
  if (typeof Ctor === 'function') return new Ctor();
  if (Ctor && typeof Ctor.layout === 'function') return Ctor;
  throw new LayoutEngineError(`Loaded module "${elkPath}" does not export an ELK constructor or layout() method.`);
};

const buildElkGraph = (model, direction) => {
  const groupMap = new Map(model.groups.map((g) => [g.id, g]));
  const nodeMap = new Map(model.nodes.map((n) => [n.id, n]));
  const elkContainers = new Map();

  const root = {
    id: ROOT_CONTAINER_ID,
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': direction,
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
      'elk.spacing.nodeNode': String(NODE_GAP),
      'elk.layered.spacing.nodeNodeBetweenLayers': String(LAYER_GAP),
      'elk.spacing.edgeNode': '28',
      'elk.spacing.edgeEdge': '18',
      'elk.padding': `[top=${CANVAS_PAD},left=${CANVAS_PAD},bottom=${CANVAS_PAD},right=${CANVAS_PAD}]`,
    },
    children: [],
    edges: [],
  };
  elkContainers.set(ROOT_CONTAINER_ID, root);

  for (const g of model.groups) {
    const minW = Math.max(MIN_GROUP_W, Math.ceil(g.label.length * 8.5 + 56));
    elkContainers.set(g.id, {
      id: g.id,
      layoutOptions: {
        'elk.padding': `[top=${GROUP_PAD.top},left=${GROUP_PAD.left},bottom=${GROUP_PAD.bottom},right=${GROUP_PAD.right}]`,
        'elk.nodeSize.constraints': 'MINIMUM_SIZE',
        'elk.nodeSize.minimum': `(${minW},${NODE_H + GROUP_PAD.top + GROUP_PAD.bottom})`,
      },
      children: [],
      edges: [],
    });
  }

  for (const g of model.groups) {
    const parent = elkContainers.get(g.parentId ?? ROOT_CONTAINER_ID);
    parent.children.push(elkContainers.get(g.id));
  }
  for (const n of model.nodes) {
    const parent = elkContainers.get(n.groupId ?? ROOT_CONTAINER_ID);
    parent.children.push({ id: n.id, width: NODE_W, height: NODE_H });
  }
  for (const e of model.edges) {
    const fromNode = nodeMap.get(e.from);
    const toNode = nodeMap.get(e.to);
    const lcaId = computeLcaContainer(fromNode.groupId, toNode.groupId, groupMap);
    const container = elkContainers.get(lcaId) ?? elkContainers.get(ROOT_CONTAINER_ID);
    container.edges.push({ id: e.id, sources: [e.from], targets: [e.to] });
  }
  return root;
};

const fallbackEdgePoints = (src, dst, direction) => {
  if (direction === 'DOWN') {
    const x1 = roundCoord(src.x + src.width / 2);
    const y1 = roundCoord(src.y + src.height);
    const x2 = roundCoord(dst.x + dst.width / 2);
    const y2 = roundCoord(dst.y);
    const midY = roundCoord((y1 + y2) / 2);
    return [[x1, y1], [x1, midY], [x2, midY], [x2, y2]];
  }
  const x1 = roundCoord(src.x + src.width);
  const y1 = roundCoord(src.y + src.height / 2);
  const x2 = roundCoord(dst.x);
  const y2 = roundCoord(dst.y + dst.height / 2);
  const midX = roundCoord((x1 + x2) / 2);
  return [[x1, y1], [midX, y1], [midX, y2], [x2, y2]];
};

const collectElkResults = (laidOut, groupIds, nodeIds) => {
  const absContainerPos = new Map();
  const groupBoxes = new Map();
  const nodeBoxes = new Map();
  const elkEdges = new Map();

  const walk = (item, parentAbsX, parentAbsY, isRoot) => {
    const absX = parentAbsX + (Number.isFinite(item.x) ? item.x : 0);
    const absY = parentAbsY + (Number.isFinite(item.y) ? item.y : 0);
    if (isRoot) {
      absContainerPos.set(ROOT_CONTAINER_ID, { x: absX, y: absY });
    } else if (groupIds.has(item.id)) {
      absContainerPos.set(item.id, { x: absX, y: absY });
      groupBoxes.set(item.id, {
        x: absX,
        y: absY,
        width: Number.isFinite(item.width) ? item.width : MIN_GROUP_W,
        height: Number.isFinite(item.height) ? item.height : NODE_H + GROUP_PAD.top + GROUP_PAD.bottom,
      });
    } else if (nodeIds.has(item.id)) {
      nodeBoxes.set(item.id, {
        x: absX,
        y: absY,
        width: Number.isFinite(item.width) ? item.width : NODE_W,
        height: Number.isFinite(item.height) ? item.height : NODE_H,
      });
    }
    for (const edge of item.edges ?? []) {
      elkEdges.set(edge.id, edge);
    }
    for (const child of item.children ?? []) {
      walk(child, absX, absY, false);
    }
  };

  walk(laidOut, 0, 0, true);
  return { absContainerPos, groupBoxes, nodeBoxes, elkEdges };
};

const extractSectionPoints = (elkEdge, offset) => {
  const pts = [];
  for (const sec of elkEdge?.sections ?? []) {
    if (sec.startPoint) pts.push([sec.startPoint.x + offset.x, sec.startPoint.y + offset.y]);
    for (const bp of sec.bendPoints ?? []) {
      pts.push([bp.x + offset.x, bp.y + offset.y]);
    }
    if (sec.endPoint) pts.push([sec.endPoint.x + offset.x, sec.endPoint.y + offset.y]);
  }
  return pts;
};

/**
 * Runs optional compile-time ELK.js orthogonal layered layout and translates all nested
 * groups, nodes, and edges into exact root SVG coordinates using true LCA container offsets.
 */
export const layoutWithElk = async (model, { direction = 'RIGHT', elkPath } = {}) => {
  if (!elkPath) {
    throw new LayoutEngineError(
      'ELK.js module not found. Provide --elk-module <path/to/elk.bundled.js>, set HERDR_ELK_MODULE, or use --engine builtin.',
    );
  }
  const elk = await instantiateElk(elkPath);
  const inputGraph = buildElkGraph(model, direction);
  const laidOut = await elk.layout(inputGraph);

  const groupMap = new Map(model.groups.map((g) => [g.id, g]));
  const nodeMap = new Map(model.nodes.map((n) => [n.id, n]));
  const depths = computeGroupDepths(model.groups);
  const { layerMap } = computeTopologicalLayers(model.nodes.map((n) => n.id), model.edges);
  const { absContainerPos, groupBoxes, nodeBoxes, elkEdges } = collectElkResults(
    laidOut,
    new Set(groupMap.keys()),
    new Set(nodeMap.keys()),
  );

  const rawGroups = model.groups.map((g) => {
    const box = groupBoxes.get(g.id) ?? { x: 0, y: 0, width: MIN_GROUP_W, height: NODE_H + GROUP_PAD.top + GROUP_PAD.bottom };
    return { ...g, depth: depths.get(g.id) ?? 1, ...box };
  });
  const rawNodes = model.nodes.map((n) => {
    const box = nodeBoxes.get(n.id) ?? { x: 0, y: 0, width: NODE_W, height: NODE_H };
    return { ...n, layer: layerMap.get(n.id) ?? 0, ...box };
  });
  const positionedNodeMap = new Map(rawNodes.map((n) => [n.id, n]));

  const rawEdges = model.edges.map((e) => {
    const src = positionedNodeMap.get(e.from);
    const dst = positionedNodeMap.get(e.to);
    const elkEdge = elkEdges.get(e.id);
    const lcaId = computeLcaContainer(src.groupId, dst.groupId, groupMap);
    const frameId = elkEdge?.container && absContainerPos.has(elkEdge.container) ? elkEdge.container : lcaId;
    const offset = absContainerPos.get(frameId) ?? absContainerPos.get(ROOT_CONTAINER_ID) ?? { x: 0, y: 0 };
    const sectionPts = extractSectionPoints(elkEdge, offset);
    const points = sectionPts.length >= 2 ? sectionPts : fallbackEdgePoints(src, dst, direction);
    return { ...e, lcaContainer: frameId, points };
  });

  let minX = Infinity;
  let minY = Infinity;
  for (const item of [...rawGroups, ...rawNodes]) {
    minX = Math.min(minX, item.x);
    minY = Math.min(minY, item.y);
  }
  for (const edge of rawEdges) {
    for (const [px, py] of edge.points) {
      minX = Math.min(minX, px);
      minY = Math.min(minY, py);
    }
  }
  const shiftX = Number.isFinite(minX) && minX < CANVAS_PAD ? CANVAS_PAD - minX : 0;
  const shiftY = Number.isFinite(minY) && minY < CANVAS_PAD ? CANVAS_PAD - minY : 0;

  let maxX = 0;
  let maxY = 0;
  const groups = rawGroups
    .map((g) => {
      const x = roundCoord(g.x + shiftX);
      const y = roundCoord(g.y + shiftY);
      const width = roundCoord(g.width);
      const height = roundCoord(g.height);
      maxX = Math.max(maxX, x + width);
      maxY = Math.max(maxY, y + height);
      return { ...g, x, y, width, height };
    })
    .sort((a, b) => a.depth - b.depth);

  const nodes = rawNodes.map((n) => {
    const x = roundCoord(n.x + shiftX);
    const y = roundCoord(n.y + shiftY);
    const width = roundCoord(n.width);
    const height = roundCoord(n.height);
    maxX = Math.max(maxX, x + width);
    maxY = Math.max(maxY, y + height);
    return {
      ...n,
      x,
      y,
      width,
      height,
      iconX: roundCoord(x + (width - ICON_SIZE) / 2),
      iconY: roundCoord(y + 4),
    };
  });

  const edges = rawEdges.map((e) => {
    const points = e.points.map(([px, py]) => {
      const rx = roundCoord(px + shiftX);
      const ry = roundCoord(py + shiftY);
      maxX = Math.max(maxX, rx);
      maxY = Math.max(maxY, ry);
      return [rx, ry];
    });
    return {
      ...e,
      points,
      d: buildRoundedOrthoPath(points),
      labelPos: polylineMidpoint(points),
    };
  });

  return {
    engineUsed: 'elk',
    direction,
    width: Math.max(640, Math.ceil(maxX + CANVAS_PAD)),
    height: Math.max(320, Math.ceil(maxY + CANVAS_PAD)),
    groups,
    nodes,
    edges,
  };
};
