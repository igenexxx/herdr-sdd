import path from 'node:path';
import { LayoutModelError } from './errors.mjs';
import {
  assertInputWithinLimits,
  assertValidId,
  scanBlockAst,
  unquote,
  validateCanonicalModel,
} from './model-ast.mjs';
import {
  D2_META_KEYS,
  LIKEC4_META_KEYS,
  ensureParentGroups,
  extractD2Meta,
  extractLikeC4Meta,
  findEdgeArrows,
  registerGroup,
  registerNode,
  resolveParsedEdges,
  splitFirstUnquoted,
  tokenizeArgs,
} from './model-syntax.mjs';

export { LayoutModelError };

const LIKEC4_SKIP_BLOCKS = new Set(['specification', 'views', 'deployment', 'global']);

const isD2MetaItem = (item) => {
  if (findEdgeArrows(item.header).length > 0) return false;
  const [lhs] = splitFirstUnquoted(item.header, ':');
  return D2_META_KEYS.has(lhs.split('.')[0].trim().toLowerCase());
};

const isD2Container = (item) =>
  Array.isArray(item.children) && item.children.some((child) => !isD2MetaItem(child));

const parseD2EdgeItem = (item, scopePath, rawEdges) => {
  const arrows = findEdgeArrows(item.header);
  const lastArrow = arrows[arrows.length - 1];
  const [lastTarget, labelPart] = splitFirstUnquoted(item.header.slice(lastArrow.end), ':');
  const endpoints = [];
  let cursor = 0;
  for (const arrow of arrows) {
    endpoints.push(item.header.slice(cursor, arrow.start).trim());
    cursor = arrow.end;
  }
  endpoints.push(lastTarget.trim());
  const edgeMeta = extractD2Meta(item.children);
  const label = labelPart !== null ? unquote(labelPart) : edgeMeta.title ?? '';

  for (let i = 0; i < arrows.length; i++) {
    const left = endpoints[i];
    const right = endpoints[i + 1];
    if (!left || !right) {
      throw new LayoutModelError(`Malformed D2 edge "${item.header}" at line ${item.line}.`);
    }
    const op = arrows[i].op;
    const pairs = op === '<-' ? [[right, left]] : op === '<->' ? [[left, right], [right, left]] : [[left, right]];
    for (const [fromRaw, toRaw] of pairs) {
      rawEdges.push({ fromRaw, toRaw, scopePath: [...scopePath], label, isRetry: Boolean(edgeMeta.isRetry), color: edgeMeta.color });
    }
  }
};

/**
 * Parses a D2 subset (.d2) document into the canonical intermediate graph model.
 */
export const parseD2 = (rawText) => {
  const ast = scanBlockAst(rawText, { hashComments: true });
  const groupsMap = new Map();
  const nodesMap = new Map();
  const rawEdges = [];
  let title = 'Architecture Guide';
  let lang = 'en';
  let direction = null;

  const walk = (items, scopePath) => {
    for (const item of items) {
      if (!item.header) throw new LayoutModelError(`Unexpected block without declaration header at line ${item.line}.`);
      if (findEdgeArrows(item.header).length > 0) {
        parseD2EdgeItem(item, scopePath, rawEdges);
        continue;
      }
      if (scopePath.length > 0 && isD2MetaItem(item)) {
        const meta = extractD2Meta([item]);
        const grp = groupsMap.get(scopePath.join('.'));
        if (grp && meta.title) grp.label = meta.title;
        continue;
      }
      const [lhs, rhs] = splitFirstUnquoted(item.header, ':');
      if (scopePath.length === 0 && !item.children && rhs !== null) {
        const keyLower = lhs.toLowerCase();
        if (keyLower === 'direction') {
          direction = unquote(rhs).toUpperCase() === 'DOWN' ? 'DOWN' : 'RIGHT';
          continue;
        }
        if (keyLower === 'title') {
          title = unquote(rhs);
          continue;
        }
        if (keyLower === 'lang') {
          lang = unquote(rhs);
          continue;
        }
      }
      const qualifiedId = scopePath.length > 0 ? `${scopePath.join('.')}.${lhs}` : lhs;
      const container = isD2Container(item);
      assertValidId(qualifiedId, container ? 'group ID' : 'node ID');
      const label = rhs !== null ? unquote(rhs) : lhs.split('.').pop();
      const parentId = ensureParentGroups(qualifiedId, groupsMap, nodesMap);
      if (container) {
        registerGroup(groupsMap, nodesMap, qualifiedId, label, parentId, item.line);
        walk(item.children, qualifiedId.split('.'));
        continue;
      }
      const meta = extractD2Meta(item.children);
      registerNode(
        groupsMap,
        nodesMap,
        {
          id: qualifiedId,
          title: meta.title || label,
          subtitle: meta.subtitle ?? '',
          icon: meta.icon ?? '',
          color: meta.color ?? '',
          groupId: parentId,
          why: meta.why ?? '',
          code: meta.code ?? '',
          iacOrConfig: meta.iacOrConfig ?? '',
          sec: meta.sec ?? '',
        },
        item.line,
      );
    }
  };

  walk(ast, []);
  return validateCanonicalModel({
    title, lang, direction,
    groups: [...groupsMap.values()],
    nodes: [...nodesMap.values()],
    edges: resolveParsedEdges(rawEdges, new Set(nodesMap.keys())),
    scenarios: [],
  });
};

const isLikeC4ChildElement = (item) => {
  if (findEdgeArrows(item.header).length > 0) return true;
  const [lhs, rhs] = splitFirstUnquoted(item.header, '=');
  return rhs !== null && !LIKEC4_META_KEYS.has(lhs.trim().toLowerCase());
};

const parseLikeC4Edge = (item, scopePath, rawEdges) => {
  const arrows = findEdgeArrows(item.header);
  if (arrows.length !== 1) throw new LayoutModelError(`Malformed LikeC4 edge "${item.header}" at line ${item.line}.`);
  const arrow = arrows[0];
  const fromRaw = item.header.slice(0, arrow.start).trim();
  const rhsTokens = tokenizeArgs(item.header.slice(arrow.end).trim());
  const toRaw = rhsTokens[0] ?? '';
  if (!fromRaw || !toRaw) throw new LayoutModelError(`Malformed LikeC4 edge "${item.header}" at line ${item.line}.`);
  const edgeMeta = extractLikeC4Meta(item.children);
  const label = rhsTokens[1] ?? edgeMeta.title ?? arrow.tag ?? '';
  const isRetry = Boolean(edgeMeta.isRetry) || /retry/i.test(arrow.tag);
  const pairs = arrow.op === '<-' ? [[toRaw, fromRaw]] : arrow.op === '<->' ? [[fromRaw, toRaw], [toRaw, fromRaw]] : [[fromRaw, toRaw]];
  for (const [f, t] of pairs) {
    rawEdges.push({ fromRaw: f, toRaw: t, scopePath: [...scopePath], label, isRetry, color: edgeMeta.color });
  }
};

/**
 * Parses a LikeC4 subset (.c4 / .likec4) document into the canonical intermediate graph model.
 */
export const parseLikeC4 = (rawText) => {
  const ast = scanBlockAst(rawText, { slashComments: true });
  const groupsMap = new Map();
  const nodesMap = new Map();
  const rawEdges = [];
  let title = 'Architecture Guide';

  const walk = (items, scopePath) => {
    for (const item of items) {
      const h = item.header.trim();
      if (!h) throw new LayoutModelError(`Unexpected block without declaration header at line ${item.line}.`);
      const lower = h.toLowerCase();
      if (scopePath.length === 0 && Array.isArray(item.children)) {
        if (lower === 'model') {
          walk(item.children, []);
          continue;
        }
        if (LIKEC4_SKIP_BLOCKS.has(lower.split(/\s+/)[0])) continue;
      }
      if (scopePath.length === 0 && !item.children && lower.startsWith('title ')) {
        title = tokenizeArgs(h.slice(6))[0] ?? title;
        continue;
      }
      if (findEdgeArrows(h).length > 0) {
        parseLikeC4Edge(item, scopePath, rawEdges);
        continue;
      }
      const [lhs, rhs] = splitFirstUnquoted(h, '=');
      if (rhs === null) {
        const headKey = tokenizeArgs(h)[0]?.replace(/:$/, '').toLowerCase() ?? '';
        if (scopePath.length > 0 && LIKEC4_META_KEYS.has(headKey)) {
          const meta = extractLikeC4Meta([item]);
          const grp = groupsMap.get(scopePath.join('.'));
          if (grp && meta.title) grp.label = meta.title;
          continue;
        }
        throw new LayoutModelError(`Unsupported LikeC4 statement "${h}" at line ${item.line}.`);
      }
      const args = tokenizeArgs(rhs);
      const kind = args[0] ?? 'service';
      const label = args[1] ?? lhs;
      const inlineDesc = args[2] ?? '';
      const qualifiedId = scopePath.length > 0 ? `${scopePath.join('.')}.${lhs}` : lhs;
      const isContainer = Array.isArray(item.children) && item.children.some(isLikeC4ChildElement);
      assertValidId(qualifiedId, isContainer ? 'group ID' : 'node ID');
      const parentId = ensureParentGroups(qualifiedId, groupsMap, nodesMap);
      if (isContainer) {
        registerGroup(groupsMap, nodesMap, qualifiedId, label, parentId, item.line);
        walk(item.children, qualifiedId.split('.'));
        continue;
      }
      const meta = extractLikeC4Meta(item.children);
      registerNode(
        groupsMap,
        nodesMap,
        {
          id: qualifiedId,
          title: meta.title || label,
          subtitle: meta.subtitle || inlineDesc || kind,
          icon: meta.icon ?? '',
          kind,
          color: meta.color ?? '',
          groupId: parentId,
          why: meta.why ?? '',
          code: meta.code ?? '',
          iacOrConfig: meta.iacOrConfig ?? '',
          sec: meta.sec ?? '',
        },
        item.line,
      );
    }
  };

  walk(ast, []);
  return validateCanonicalModel({
    title, lang: 'en', direction: null,
    groups: [...groupsMap.values()],
    nodes: [...nodesMap.values()],
    edges: resolveParsedEdges(rawEdges, new Set(nodesMap.keys())),
    scenarios: [],
  });
};

/**
 * Parses and strictly validates a native JSON architecture graph model.
 */
export const parseJsonModel = (rawText) => {
  assertInputWithinLimits(rawText);
  let parsed;
  try {
    parsed = JSON.parse(rawText);
  } catch (err) {
    throw new LayoutModelError(`Invalid JSON model: ${err.message}`);
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new LayoutModelError('JSON model root must be an object.');
  }
  if (!Array.isArray(parsed.nodes)) throw new LayoutModelError('JSON model requires a "nodes" array.');
  if (parsed.groups !== undefined && !Array.isArray(parsed.groups)) throw new LayoutModelError('JSON model "groups" must be an array.');
  if (parsed.edges !== undefined && !Array.isArray(parsed.edges)) throw new LayoutModelError('JSON model "edges" must be an array.');
  if (parsed.scenarios !== undefined && !Array.isArray(parsed.scenarios)) throw new LayoutModelError('JSON model "scenarios" must be an array.');

  const groups = (parsed.groups ?? []).map((g) => {
    if (!g || typeof g !== 'object' || Array.isArray(g)) throw new LayoutModelError('Each group must be an object.');
    return { id: g.id, label: g.label ?? g.title ?? g.id, parentId: g.parentId ?? g.parent ?? null };
  });
  const nodes = parsed.nodes.map((n) => {
    if (!n || typeof n !== 'object' || Array.isArray(n)) throw new LayoutModelError('Each node must be an object.');
    return {
      id: n.id,
      title: n.title ?? n.label ?? n.id,
      subtitle: n.subtitle ?? n.sub ?? '',
      icon: n.icon ?? '',
      kind: n.kind ?? '',
      color: n.color ?? '',
      groupId: n.groupId ?? n.group ?? n.parentId ?? n.parent ?? null,
      why: n.why ?? '',
      code: n.code ?? '',
      iacOrConfig: n.iacOrConfig ?? n.cdk ?? '',
      sec: n.sec ?? '',
    };
  });
  const edges = (parsed.edges ?? []).map((e, idx) => {
    if (!e || typeof e !== 'object' || Array.isArray(e)) throw new LayoutModelError('Each edge must be an object.');
    return {
      id: e.id ?? `e_${idx + 1}`,
      from: e.from ?? e.source,
      to: e.to ?? e.target,
      label: e.label ?? e.edgeLabel ?? '',
      isRetry: Boolean(e.isRetry),
      color: e.color ?? '',
    };
  });
  return validateCanonicalModel({
    title: parsed.title,
    lang: parsed.lang,
    direction: typeof parsed.direction === 'string' ? parsed.direction.toUpperCase() : null,
    groups,
    nodes,
    edges,
    scenarios: parsed.scenarios ?? [],
  });
};

export const detectModelFormat = (rawText, filePath = '') => {
  const ext = path.extname(filePath).toLowerCase();
  if (ext === '.d2') return 'd2';
  if (ext === '.c4' || ext === '.likec4') return 'likec4';
  if (ext === '.json') return 'json';
  const trimmed = typeof rawText === 'string' ? rawText.trim() : '';
  if (trimmed.startsWith('{')) return 'json';
  if (/\bmodel\s*\{/.test(trimmed) || /^\s*[A-Za-z0-9_-]+\s*=\s*[A-Za-z0-9_-]+\s+['"]/m.test(trimmed)) return 'likec4';
  return 'd2';
};

export const parseModel = (rawText, { format = 'auto', filePath = '' } = {}) => {
  const fmt = format === 'auto' ? detectModelFormat(rawText, filePath) : format;
  if (fmt === 'd2') return parseD2(rawText);
  if (fmt === 'likec4') return parseLikeC4(rawText);
  if (fmt === 'json') return parseJsonModel(rawText);
  throw new LayoutModelError(`Unsupported model format "${format}". Expected auto, d2, likec4, or json.`);
};
