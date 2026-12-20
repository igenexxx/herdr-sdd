import { NODE_H, NODE_W, buildRoundedOrthoPath, polylineMidpoint, roundCoord } from './layout-geometry.mjs';

const buildPortOffsets = (edges, nodeMap, direction) => {
  const outByNode = new Map();
  const inByNode = new Map();
  for (const e of edges) {
    if (!outByNode.has(e.from)) outByNode.set(e.from, []);
    if (!inByNode.has(e.to)) inByNode.set(e.to, []);
    outByNode.get(e.from).push(e);
    inByNode.get(e.to).push(e);
  }
  const isRight = direction === 'RIGHT';
  const span = (isRight ? NODE_H : NODE_W) * 0.56;
  const assign = (bucketMap, otherKey) => {
    const offsets = new Map();
    for (const list of bucketMap.values()) {
      list.sort((a, b) => {
        const na = nodeMap.get(a[otherKey]);
        const nb = nodeMap.get(b[otherKey]);
        const ca = isRight ? na.y + na.height / 2 : na.x + na.width / 2;
        const cb = isRight ? nb.y + nb.height / 2 : nb.x + nb.width / 2;
        return ca - cb || a.id.localeCompare(b.id);
      });
      list.forEach((e, idx) => {
        const frac = list.length === 1 ? 0 : idx / (list.length - 1) - 0.5;
        offsets.set(e.id, frac * span);
      });
    }
    return offsets;
  };
  return { outOffset: assign(outByNode, 'to'), inOffset: assign(inByNode, 'from') };
};

const findBlockingNodes = (x1, y1, x2, y2, allNodes, ignoreIds) => {
  const minX = Math.min(x1, x2);
  const maxX = Math.max(x1, x2);
  const minY = Math.min(y1, y2);
  const maxY = Math.max(y1, y2);
  return allNodes.filter(
    (n) =>
      !ignoreIds.has(n.id) &&
      n.x - 6 < maxX &&
      n.x + n.width + 6 > minX &&
      n.y - 6 < maxY &&
      n.y + n.height + 6 > minY,
  );
};

const routeSingleEdgeRight = (src, dst, allNodes, outOff, inOff, laneIndex) => {
  const ignore = new Set([src.id, dst.id]);
  if (src.id === dst.id) {
    const sx = src.x + src.width;
    const sy = src.y + src.height * 0.45;
    const bx = src.x + src.width / 2;
    const by = src.y + src.height;
    return [[sx, sy], [sx + 26, sy], [sx + 26, by + 22], [bx, by + 22], [bx, by]];
  }
  const sy = src.y + src.height / 2 + outOff;
  const ty = dst.y + dst.height / 2 + inOff;

  if (src.x + src.width + 8 <= dst.x) {
    const sx = src.x + src.width;
    const tx = dst.x;
    const midX = (sx + tx) / 2 + ((laneIndex % 5) - 2) * 8;
    const blockers = [
      ...findBlockingNodes(sx, sy, midX, sy, allNodes, ignore),
      ...findBlockingNodes(midX, ty, tx, ty, allNodes, ignore),
    ];
    if (blockers.length === 0) {
      return Math.abs(sy - ty) < 1 ? [[sx, sy], [tx, ty]] : [[sx, sy], [midX, sy], [midX, ty], [tx, ty]];
    }
    const detourY = Math.max(...blockers.map((b) => b.y + b.height)) + 20 + (laneIndex % 6) * 10;
    return [[sx, sy], [sx + 22, sy], [sx + 22, detourY], [tx - 22, detourY], [tx - 22, ty], [tx, ty]];
  }
  if (Math.abs(src.x - dst.x) < NODE_W * 0.5) {
    const upper = src.y < dst.y;
    const sx = src.x + src.width / 2 + outOff * 0.4;
    const tx = dst.x + dst.width / 2 + inOff * 0.4;
    const yStart = upper ? src.y + src.height : src.y;
    const yEnd = upper ? dst.y : dst.y + dst.height;
    if (findBlockingNodes(sx, yStart, tx, yEnd, allNodes, ignore).length === 0) {
      const midY = (yStart + yEnd) / 2;
      return Math.abs(sx - tx) < 1 ? [[sx, yStart], [tx, yEnd]] : [[sx, yStart], [sx, midY], [tx, midY], [tx, yEnd]];
    }
    const sideX = Math.max(src.x + src.width, dst.x + dst.width) + 24 + (laneIndex % 5) * 10;
    return [[src.x + src.width, sy], [sideX, sy], [sideX, ty], [dst.x + dst.width, ty]];
  }
  const spanMinX = Math.min(src.x, dst.x) - 10;
  const spanMaxX = Math.max(src.x + src.width, dst.x + dst.width) + 10;
  const spanNodes = allNodes.filter((n) => n.x + n.width >= spanMinX && n.x <= spanMaxX);
  const channelY = Math.max(...spanNodes.map((n) => n.y + n.height)) + 24 + (laneIndex % 6) * 12;
  const sx = src.x + src.width / 2 + outOff * 0.35;
  const tx = dst.x + dst.width / 2 + inOff * 0.35;
  return [[sx, src.y + src.height], [sx, channelY], [tx, channelY], [tx, dst.y + dst.height]];
};

const routeSingleEdgeDown = (src, dst, allNodes, outOff, inOff, laneIndex) => {
  const ignore = new Set([src.id, dst.id]);
  if (src.id === dst.id) {
    const sx = src.x + src.width;
    const sy = src.y + src.height / 2;
    const bx = src.x + src.width / 2;
    const by = src.y + src.height;
    return [[sx, sy], [sx + 26, sy], [sx + 26, by + 22], [bx, by + 22], [bx, by]];
  }
  const sx = src.x + src.width / 2 + outOff;
  const tx = dst.x + dst.width / 2 + inOff;

  if (src.y + src.height + 8 <= dst.y) {
    const sy = src.y + src.height;
    const ty = dst.y;
    const midY = (sy + ty) / 2 + ((laneIndex % 5) - 2) * 8;
    const blockers = [
      ...findBlockingNodes(sx, sy, sx, midY, allNodes, ignore),
      ...findBlockingNodes(tx, midY, tx, ty, allNodes, ignore),
    ];
    if (blockers.length === 0) {
      return Math.abs(sx - tx) < 1 ? [[sx, sy], [tx, ty]] : [[sx, sy], [sx, midY], [tx, midY], [tx, ty]];
    }
    const detourX = Math.max(...blockers.map((b) => b.x + b.width)) + 22 + (laneIndex % 6) * 10;
    return [[sx, sy], [sx, sy + 20], [detourX, sy + 20], [detourX, ty - 20], [tx, ty - 20], [tx, ty]];
  }
  const spanMinY = Math.min(src.y, dst.y) - 10;
  const spanMaxY = Math.max(src.y + src.height, dst.y + dst.height) + 10;
  const spanNodes = allNodes.filter((n) => n.y + n.height >= spanMinY && n.y <= spanMaxY);
  const channelX = Math.max(...spanNodes.map((n) => n.x + n.width)) + 26 + (laneIndex % 6) * 12;
  const sy = src.y + src.height / 2 + outOff * 0.35;
  const ty = dst.y + dst.height / 2 + inOff * 0.35;
  return [[src.x + src.width, sy], [channelX, sy], [channelX, ty], [dst.x + dst.width, ty]];
};

/**
 * Routes collision-aware rounded orthogonal polylines for all edges in the built-in engine.
 */
export const routeBuiltinEdges = (modelEdges, positionedNodes, direction, initialMaxX, initialMaxY) => {
  const nodeMap = new Map(positionedNodes.map((n) => [n.id, n]));
  const { outOffset, inOffset } = buildPortOffsets(modelEdges, nodeMap, direction);
  const routeFn = direction === 'DOWN' ? routeSingleEdgeDown : routeSingleEdgeRight;
  let maxX = initialMaxX;
  let maxY = initialMaxY;

  const edges = modelEdges.map((e, idx) => {
    const rawPts = routeFn(
      nodeMap.get(e.from),
      nodeMap.get(e.to),
      positionedNodes,
      outOffset.get(e.id) ?? 0,
      inOffset.get(e.id) ?? 0,
      idx,
    );
    const points = rawPts.map(([px, py]) => {
      const rx = roundCoord(px);
      const ry = roundCoord(py);
      maxX = Math.max(maxX, rx);
      maxY = Math.max(maxY, ry);
      return [rx, ry];
    });
    return { ...e, points, d: buildRoundedOrthoPath(points), labelPos: polylineMidpoint(points) };
  });

  return { edges, maxX, maxY };
};
