import { LayoutModelError } from './errors.mjs';
import { assertValidId, unquote } from './model-ast.mjs';

export const D2_META_KEYS = new Set([
  'icon', 'subtitle', 'sub', 'shape', 'color', 'why', 'code', 'iacorconfig',
  'iac', 'cdk', 'sec', 'description', 'label', 'tooltip', 'link', 'class',
  'near', 'width', 'height', 'style', 'isretry',
]);

export const LIKEC4_META_KEYS = new Set([
  'icon', 'subtitle', 'sub', 'technology', 'description', 'title', 'label',
  'color', 'why', 'code', 'iacorconfig', 'iac', 'cdk', 'sec', 'style', 'isretry',
]);

export const splitFirstUnquoted = (text, targetChar) => {
  let quote = null;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === '\\') i++;
      else if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === targetChar) {
      return [text.slice(0, i).trim(), text.slice(i + 1).trim()];
    }
  }
  return [text.trim(), null];
};

export const findEdgeArrows = (text) => {
  const hits = [];
  let quote = null;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === '\\') i++;
      else if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (text.startsWith('<->', i)) {
      hits.push({ start: i, end: i + 3, op: '<->', tag: '' });
      i += 2;
    } else if (text.startsWith('->', i)) {
      hits.push({ start: i, end: i + 2, op: '->', tag: '' });
      i += 1;
    } else if (text.startsWith('<-', i)) {
      hits.push({ start: i, end: i + 2, op: '<-', tag: '' });
      i += 1;
    } else if (text.startsWith('-[', i)) {
      const close = text.indexOf(']->', i + 2);
      if (close !== -1) {
        hits.push({ start: i, end: close + 3, op: '->', tag: text.slice(i + 2, close).trim() });
        i = close + 2;
      }
    }
  }
  return hits;
};

export const tokenizeArgs = (text) => {
  const tokens = [];
  let i = 0;
  while (i < text.length) {
    while (i < text.length && /\s/.test(text[i])) i++;
    if (i >= text.length) break;
    if (text[i] === '"' || text[i] === "'") {
      const q = text[i];
      let j = i + 1;
      while (j < text.length && text[j] !== q) {
        if (text[j] === '\\') j++;
        j++;
      }
      tokens.push(unquote(text.slice(i, j + 1)));
      i = j + 1;
    } else {
      let j = i;
      while (j < text.length && !/\s/.test(text[j])) j++;
      tokens.push(text.slice(i, j));
      i = j;
    }
  }
  return tokens;
};

export const applyMetaProp = (meta, rawKey, rawVal) => {
  const key = rawKey.trim().toLowerCase();
  const val = unquote(rawVal ?? '');
  if (key === 'icon') meta.icon = val;
  else if (key === 'subtitle' || key === 'sub' || key === 'technology' || key === 'description') {
    if (!meta.subtitle) meta.subtitle = val;
  } else if (key === 'color' || key === 'fill' || key === 'stroke') meta.color = val;
  else if (key === 'why') meta.why = val;
  else if (key === 'code') meta.code = val;
  else if (key === 'iacorconfig' || key === 'iac' || key === 'cdk') meta.iacOrConfig = val;
  else if (key === 'sec') meta.sec = val;
  else if (key === 'label' || key === 'title') meta.title = val;
  else if (key === 'isretry') meta.isRetry = val.toLowerCase() === 'true';
  else if (key === 'shape' && !meta.icon) meta.icon = val;
};

export const extractD2Meta = (children) => {
  const meta = {};
  for (const child of children ?? []) {
    const [lhs, rhs] = splitFirstUnquoted(child.header, ':');
    const rootKey = lhs.split('.')[0].trim().toLowerCase();
    if (rootKey === 'style' && Array.isArray(child.children)) {
      Object.assign(meta, extractD2Meta(child.children));
    } else if (lhs.toLowerCase().startsWith('style.')) {
      applyMetaProp(meta, lhs.slice(6), rhs ?? '');
    } else if (rhs !== null) {
      applyMetaProp(meta, lhs, rhs);
    }
  }
  return meta;
};

export const extractLikeC4Meta = (children) => {
  const meta = {};
  for (const child of children ?? []) {
    const trimmed = child.header.trim();
    if (/^style\b/i.test(trimmed) && Array.isArray(child.children)) {
      Object.assign(meta, extractLikeC4Meta(child.children));
      continue;
    }
    const [colonKey, colonVal] = splitFirstUnquoted(trimmed, ':');
    if (colonVal !== null) {
      applyMetaProp(meta, colonKey, colonVal);
      continue;
    }
    const [eqKey, eqVal] = splitFirstUnquoted(trimmed, '=');
    if (eqVal !== null) {
      applyMetaProp(meta, eqKey, eqVal);
      continue;
    }
    const toks = tokenizeArgs(trimmed);
    if (toks.length >= 2) applyMetaProp(meta, toks[0], toks.slice(1).join(' '));
  }
  return meta;
};

export const registerGroup = (groupsMap, nodesMap, id, label, parentId, line) => {
  if (groupsMap.has(id)) throw new LayoutModelError(`Duplicate group ID "${id}" at line ${line}.`);
  if (nodesMap.has(id)) throw new LayoutModelError(`ID "${id}" already declared as a node.`);
  groupsMap.set(id, { id, label, parentId });
};

export const registerNode = (groupsMap, nodesMap, entry, line) => {
  if (nodesMap.has(entry.id)) throw new LayoutModelError(`Duplicate node ID "${entry.id}" at line ${line}.`);
  if (groupsMap.has(entry.id)) throw new LayoutModelError(`ID "${entry.id}" already declared as a group.`);
  nodesMap.set(entry.id, entry);
};

export const resolveParsedEdges = (rawEdges, nodeIds) =>
  rawEdges.map((e, idx) => ({
    id: `e_${idx + 1}`,
    from: resolveScopedEndpoint(e.fromRaw, e.scopePath, nodeIds),
    to: resolveScopedEndpoint(e.toRaw, e.scopePath, nodeIds),
    label: e.label,
    isRetry: e.isRetry,
    color: e.color,
  }));

export const resolveScopedEndpoint = (rawRef, scopePath, nodeIds) => {
  const ref = rawRef.trim();
  assertValidId(ref, 'edge endpoint');
  for (let depth = scopePath.length; depth >= 0; depth--) {
    const candidate = depth > 0 ? `${scopePath.slice(0, depth).join('.')}.${ref}` : ref;
    if (nodeIds.has(candidate)) return candidate;
  }
  throw new LayoutModelError(`Dangling edge endpoint "${ref}" references an undeclared node.`);
};

export const ensureParentGroups = (qualifiedId, groupsMap, nodesMap) => {
  const parts = qualifiedId.split('.');
  let parentId = null;
  for (let i = 0; i < parts.length - 1; i++) {
    const gid = parts.slice(0, i + 1).join('.');
    assertValidId(gid, 'group ID');
    if (nodesMap.has(gid)) {
      const promoted = nodesMap.get(gid);
      nodesMap.delete(gid);
      groupsMap.set(gid, { id: gid, label: promoted.title, parentId: promoted.groupId });
    } else if (!groupsMap.has(gid)) {
      groupsMap.set(gid, { id: gid, label: parts[i], parentId });
    }
    parentId = gid;
  }
  return parentId;
};
