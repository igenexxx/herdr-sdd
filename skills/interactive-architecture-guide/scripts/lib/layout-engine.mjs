import { routeBuiltinEdges } from './edge-router.mjs';
import { LayoutEngineError } from './errors.mjs';
import { layoutWithElk, resolveElkModulePath } from './elk-adapter.mjs';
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
  buildAncestryChain,
  buildRoundedOrthoPath,
  computeGroupDepths,
  computeLcaContainer,
  computeTopologicalLayers,
  findNodeOverlaps,
  polylineMidpoint,
  roundCoord,
} from './layout-geometry.mjs';

export {
  CANVAS_PAD,
  GROUP_PAD,
  LAYER_GAP,
  NODE_GAP,
  NODE_H,
  NODE_W,
  ROOT_CONTAINER_ID,
  buildRoundedOrthoPath,
  computeLcaContainer,
  computeTopologicalLayers,
  findNodeOverlaps,
  layoutWithElk,
  polylineMidpoint,
  resolveElkModulePath,
};

const VALID_ENGINES = new Set(['auto', 'builtin', 'elk']);
const VALID_DIRECTIONS = new Set(['RIGHT', 'DOWN']);

const packLayers = (layers, sizeMap, direction) => {
  const positions = new Map();
  const isRight = direction === 'RIGHT';
  const bandExtents = layers.map((layer) => {
    let primary = 0;
    let secondary = 0;
    for (const id of layer) {
      const sz = sizeMap.get(id);
      primary = Math.max(primary, isRight ? sz.width : sz.height);
      secondary += isRight ? sz.height : sz.width;
    }
    secondary += Math.max(0, layer.length - 1) * NODE_GAP;
    return { primary, secondary };
  });

  const maxSecondary = Math.max(0, ...bandExtents.map((b) => b.secondary));
  let primaryCursor = 0;
  for (let l = 0; l < layers.length; l++) {
    const layer = layers[l];
    const { primary, secondary } = bandExtents[l];
    let secondaryCursor = (maxSecondary - secondary) / 2;
    for (const id of layer) {
      const sz = sizeMap.get(id);
      if (isRight) {
        positions.set(id, { x: primaryCursor + (primary - sz.width) / 2, y: secondaryCursor });
        secondaryCursor += sz.height + NODE_GAP;
      } else {
        positions.set(id, { x: secondaryCursor, y: primaryCursor + (primary - sz.height) / 2 });
        secondaryCursor += sz.width + NODE_GAP;
      }
    }
    primaryCursor += primary + (l < layers.length - 1 ? LAYER_GAP : 0);
  }
  return {
    positions,
    contentWidth: isRight ? primaryCursor : maxSecondary,
    contentHeight: isRight ? maxSecondary : primaryCursor,
  };
};

const buildNodeToDirectChildMap = (childGroups, directNodes, model, groupMap) => {
  const directChildOfNode = new Map();
  const childGroupSet = new Set(childGroups.map((g) => g.id));
  for (const n of directNodes) directChildOfNode.set(n.id, n.id);
  for (const n of model.nodes) {
    if (directChildOfNode.has(n.id) || n.groupId === null) continue;
    for (const gid of buildAncestryChain(n.groupId, groupMap)) {
      if (childGroupSet.has(gid)) {
        directChildOfNode.set(n.id, gid);
        break;
      }
    }
  }
  return directChildOfNode;
};

/**
 * Deterministic zero-dependency compound layered orthogonal layout engine.
 * Guarantees zero overlapping node bounding boxes and nested group containment.
 */
export const layoutBuiltin = (model, { direction = 'RIGHT' } = {}) => {
  const groupMap = new Map(model.groups.map((g) => [g.id, g]));
  const depths = computeGroupDepths(model.groups);
  const globalTopo = computeTopologicalLayers(model.nodes.map((n) => n.id), model.edges);

  const childGroupsByParent = new Map();
  const directNodesByParent = new Map();
  for (const key of [ROOT_CONTAINER_ID, ...groupMap.keys()]) {
    childGroupsByParent.set(key, []);
    directNodesByParent.set(key, []);
  }
  for (const g of model.groups) childGroupsByParent.get(g.parentId ?? ROOT_CONTAINER_ID).push(g);
  for (const n of model.nodes) directNodesByParent.get(n.groupId ?? ROOT_CONTAINER_ID).push(n);

  const localBox = new Map();
  const localChildrenPos = new Map();

  const layoutContainer = (containerId) => {
    const childGroups = childGroupsByParent.get(containerId) ?? [];
    const directNodes = directNodesByParent.get(containerId) ?? [];
    for (const cg of childGroups) layoutContainer(cg.id);

    const itemIds = [...directNodes.map((n) => n.id), ...childGroups.map((g) => g.id)];
    const sizeMap = new Map();
    for (const n of directNodes) sizeMap.set(n.id, { width: NODE_W, height: NODE_H });
    for (const g of childGroups) sizeMap.set(g.id, localBox.get(g.id));

    const directChildOfNode = buildNodeToDirectChildMap(childGroups, directNodes, model, groupMap);
    const localEdges = [];
    for (const e of model.edges) {
      const a = directChildOfNode.get(e.from);
      const b = directChildOfNode.get(e.to);
      if (a && b && a !== b) localEdges.push({ from: a, to: b });
    }

    const itemMinLayer = new Map(itemIds.map((id) => [id, Infinity]));
    for (const [nid, cid] of directChildOfNode.entries()) {
      const score = (globalTopo.layerMap.get(nid) ?? 0) * 1000 + (globalTopo.orderMap.get(nid) ?? 0);
      if (score < itemMinLayer.get(cid)) itemMinLayer.set(cid, score);
    }

    const { layers } = computeTopologicalLayers(itemIds, localEdges, (id) => itemMinLayer.get(id));
    const { positions, contentWidth, contentHeight } = packLayers(layers, sizeMap, direction);
    const pad =
      containerId === ROOT_CONTAINER_ID
        ? { top: CANVAS_PAD, left: CANVAS_PAD, bottom: CANVAS_PAD, right: CANVAS_PAD }
        : GROUP_PAD;

    const shifted = new Map();
    for (const [id, pos] of positions.entries()) {
      shifted.set(id, { x: pos.x + pad.left, y: pos.y + pad.top });
    }
    localChildrenPos.set(containerId, shifted);

    const groupObj = groupMap.get(containerId);
    const minW = groupObj ? Math.max(MIN_GROUP_W, Math.ceil(groupObj.label.length * 8.5 + 56)) : 0;
    const width = Math.max(minW, contentWidth + pad.left + pad.right);
    const height = Math.max(groupObj ? NODE_H + pad.top + pad.bottom : 0, contentHeight + pad.top + pad.bottom);
    localBox.set(containerId, { width, height });
  };

  layoutContainer(ROOT_CONTAINER_ID);

  const absGroupPos = new Map();
  const absNodePos = new Map();
  const applyAbsolute = (containerId, originX, originY) => {
    const childPos = localChildrenPos.get(containerId) ?? new Map();
    for (const n of directNodesByParent.get(containerId) ?? []) {
      const p = childPos.get(n.id) ?? { x: 0, y: 0 };
      absNodePos.set(n.id, { x: roundCoord(originX + p.x), y: roundCoord(originY + p.y) });
    }
    for (const g of childGroupsByParent.get(containerId) ?? []) {
      const p = childPos.get(g.id) ?? { x: 0, y: 0 };
      const gx = roundCoord(originX + p.x);
      const gy = roundCoord(originY + p.y);
      absGroupPos.set(g.id, { x: gx, y: gy });
      applyAbsolute(g.id, gx, gy);
    }
  };
  applyAbsolute(ROOT_CONTAINER_ID, 0, 0);

  const groups = model.groups
    .map((g) => {
      const pos = absGroupPos.get(g.id);
      const sz = localBox.get(g.id);
      return {
        ...g,
        depth: depths.get(g.id) ?? 1,
        x: pos.x,
        y: pos.y,
        width: roundCoord(sz.width),
        height: roundCoord(sz.height),
      };
    })
    .sort((a, b) => a.depth - b.depth);

  const nodes = model.nodes.map((n) => {
    const pos = absNodePos.get(n.id);
    return {
      ...n,
      layer: globalTopo.layerMap.get(n.id) ?? 0,
      x: pos.x,
      y: pos.y,
      width: NODE_W,
      height: NODE_H,
      iconX: roundCoord(pos.x + (NODE_W - ICON_SIZE) / 2),
      iconY: roundCoord(pos.y + 4),
    };
  });

  const rootBox = localBox.get(ROOT_CONTAINER_ID);
  const { edges, maxX, maxY } = routeBuiltinEdges(
    model.edges,
    nodes,
    direction,
    rootBox.width - CANVAS_PAD,
    rootBox.height - CANVAS_PAD,
  );

  return {
    engineUsed: 'builtin',
    direction,
    width: Math.max(640, Math.ceil(maxX + CANVAS_PAD)),
    height: Math.max(320, Math.ceil(maxY + CANVAS_PAD)),
    groups,
    nodes,
    edges,
  };
};

/**
 * Unified layout dispatcher supporting "auto" (ELK if available, else builtin),
 * "builtin" (zero external deps), and "elk" (strict compile-time ELK.js).
 */
export const layoutModel = async (model, { engine = 'auto', direction, elkModule = null } = {}) => {
  if (!VALID_ENGINES.has(engine)) {
    throw new LayoutEngineError(`Invalid layout engine "${engine}". Expected auto, builtin, or elk.`);
  }
  const resolvedDir = (direction ?? model.direction ?? 'RIGHT').toUpperCase();
  if (!VALID_DIRECTIONS.has(resolvedDir)) {
    throw new LayoutEngineError(`Invalid layout direction "${resolvedDir}". Expected RIGHT or DOWN.`);
  }
  if (engine === 'builtin') return layoutBuiltin(model, { direction: resolvedDir });

  const elkPath = resolveElkModulePath(elkModule);
  if (engine === 'elk') return layoutWithElk(model, { direction: resolvedDir, elkPath });
  if (elkPath) {
    try {
      return await layoutWithElk(model, { direction: resolvedDir, elkPath });
    } catch {
      return layoutBuiltin(model, { direction: resolvedDir });
    }
  }
  return layoutBuiltin(model, { direction: resolvedDir });
};
