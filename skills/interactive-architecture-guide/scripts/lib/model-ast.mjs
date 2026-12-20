import { LayoutModelError } from './errors.mjs';
import { defaultColorForIcon, normalizeIcon } from './icon-catalog.mjs';

export const MAX_INPUT_BYTES = 512 * 1024;
export const MAX_NODES = 200;
export const MAX_GROUPS = 200;
export const MAX_EDGES = 1000;
export const MAX_NESTING_DEPTH = 16;

export const VALID_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;
const VALID_SEGMENT_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
export const VALID_LANG_RE = /^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$/;
const SAFE_HEX_COLOR_RE = /^#[0-9a-fA-F]{3,8}$/;

const sanitizeColor = (rawColor, fallback) =>
  typeof rawColor === 'string' && SAFE_HEX_COLOR_RE.test(rawColor.trim()) ? rawColor.trim() : fallback;

export const assertInputWithinLimits = (rawText) => {
  if (typeof rawText !== 'string') {
    throw new LayoutModelError('Model input must be a UTF-8 string.');
  }
  const bytes = Buffer.byteLength(rawText, 'utf8');
  if (bytes > MAX_INPUT_BYTES) {
    throw new LayoutModelError(`Model input exceeds ${MAX_INPUT_BYTES} byte limit (${bytes} bytes).`);
  }
};

export const assertValidId = (id, label = 'ID') => {
  if (typeof id !== 'string' || !VALID_ID_RE.test(id)) {
    throw new LayoutModelError(`Invalid ${label} "${String(id)}": must match ${VALID_ID_RE}.`);
  }
  if (!id.split('.').every((seg) => VALID_SEGMENT_RE.test(seg))) {
    throw new LayoutModelError(`Invalid ${label} "${id}": dot-separated segments must be non-empty alphanumeric identifiers.`);
  }
};

export const unquote = (raw) => {
  const s = String(raw ?? '').trim();
  if (s.length >= 2 && ((s[0] === '"' && s[s.length - 1] === '"') || (s[0] === "'" && s[s.length - 1] === "'"))) {
    const q = s[0];
    let out = '';
    for (let i = 1; i < s.length - 1; i++) {
      if (s[i] === '\\' && i + 1 < s.length - 1) {
        const next = s[++i];
        out += next === 'n' ? '\n' : next === 't' ? '\t' : next === q || next === '\\' ? next : `\\${next}`;
      } else {
        out += s[i];
      }
    }
    return out;
  }
  return s;
};

const skipBlockComment = (rawText, startIdx, startLine) => {
  let line = startLine;
  for (let i = startIdx + 2; i < rawText.length; i++) {
    if (rawText[i] === '\n') line++;
    if (rawText[i] === '*' && rawText[i + 1] === '/') return { nextIdx: i + 1, line };
  }
  throw new LayoutModelError(`Unclosed block comment starting at line ${startLine}.`);
};

/**
 * Character-level brace/quote/comment block AST scanner for D2 and LikeC4 subsets.
 * Fails closed on unclosed strings, unclosed block comments, unclosed/mismatched braces, and excess depth.
 */
export const scanBlockAst = (rawText, { hashComments = false, slashComments = false } = {}) => {
  assertInputWithinLimits(rawText);
  const root = [];
  const stack = [{ items: root, openLine: 0 }];
  let buf = '';
  let line = 1;
  let stmtLine = 1;
  let quote = null;
  let quoteLine = 0;

  const flushStmt = () => {
    const trimmed = buf.trim();
    if (trimmed) stack[stack.length - 1].items.push({ header: trimmed, line: stmtLine, children: null });
    buf = '';
    stmtLine = line;
  };

  for (let i = 0; i < rawText.length; i++) {
    const ch = rawText[i];
    const next = rawText[i + 1];
    if (quote) {
      buf += ch;
      if (ch === '\\' && i + 1 < rawText.length) {
        buf += rawText[++i];
        if (rawText[i] === '\n') line++;
        continue;
      }
      if (ch === '\n') line++;
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      if (!buf.trim()) stmtLine = line;
      quote = ch;
      quoteLine = line;
      buf += ch;
      continue;
    }
    if ((hashComments && ch === '#') || (slashComments && ch === '/' && next === '/')) {
      while (i + 1 < rawText.length && rawText[i + 1] !== '\n') i++;
      continue;
    }
    if (slashComments && ch === '/' && next === '*') {
      const skipped = skipBlockComment(rawText, i, line);
      i = skipped.nextIdx;
      line = skipped.line;
      continue;
    }
    if (ch === '\r') continue;
    if (ch === '\n' || ch === ';') {
      flushStmt();
      if (ch === '\n') {
        line++;
        stmtLine = line;
      }
      continue;
    }
    if (ch === '{') {
      if (stack.length >= MAX_NESTING_DEPTH) {
        throw new LayoutModelError(`Maximum nesting depth (${MAX_NESTING_DEPTH}) exceeded at line ${line}.`);
      }
      const children = [];
      stack[stack.length - 1].items.push({ header: buf.trim(), line: stmtLine, children });
      stack.push({ items: children, openLine: line });
      buf = '';
      stmtLine = line;
      continue;
    }
    if (ch === '}') {
      flushStmt();
      if (stack.length <= 1) throw new LayoutModelError(`Mismatched closing brace "}" at line ${line}.`);
      stack.pop();
      stmtLine = line;
      continue;
    }
    if (!buf.trim() && !/\s/.test(ch)) stmtLine = line;
    buf += ch;
  }

  if (quote) throw new LayoutModelError(`Unclosed string literal starting at line ${quoteLine}.`);
  flushStmt();
  if (stack.length > 1) {
    throw new LayoutModelError(`Unclosed brace "{" opened at line ${stack[stack.length - 1].openLine}.`);
  }
  return root;
};

const assertAcyclicGroups = (groupMap) => {
  for (const group of groupMap.values()) {
    const seen = new Set([group.id]);
    let cur = group.parentId;
    while (cur !== null) {
      if (!groupMap.has(cur)) throw new LayoutModelError(`Group "${group.id}" references undeclared parent group "${cur}".`);
      if (seen.has(cur)) throw new LayoutModelError(`Cyclic group hierarchy detected involving "${group.id}" and "${cur}".`);
      seen.add(cur);
      cur = groupMap.get(cur).parentId;
    }
  }
};

const validateScenarios = (rawScenarios, nodeMap, edgeIds) => {
  for (const sc of rawScenarios) {
    if (!sc || typeof sc !== 'object' || Array.isArray(sc) || typeof sc.id !== 'string' || !Array.isArray(sc.steps)) {
      throw new LayoutModelError('Each scenario must be an object with string "id" and array "steps".');
    }
    if (sc.steps.length === 0) {
      throw new LayoutModelError(`Scenario "${sc.id}" must declare at least one step.`);
    }
    for (const [idx, step] of sc.steps.entries()) {
      if (!step || typeof step !== 'object' || Array.isArray(step)) {
        throw new LayoutModelError(`Scenario "${sc.id}" step #${idx + 1} must be an object.`);
      }
      for (const nid of step?.nodes ?? []) {
        if (!nodeMap.has(nid)) throw new LayoutModelError(`Scenario "${sc.id}" step #${idx + 1} references undeclared node "${nid}".`);
      }
      for (const eid of step?.edges ?? []) {
        if (!edgeIds.has(eid)) throw new LayoutModelError(`Scenario "${sc.id}" step #${idx + 1} references undeclared edge "${eid}".`);
      }
    }
  }
};

/**
 * Validates and normalizes any parsed input into the canonical intermediate graph model.
 */
export const validateCanonicalModel = (model) => {
  const title = typeof model.title === 'string' && model.title.trim() ? model.title.trim() : 'Architecture Guide';
  const lang = typeof model.lang === 'string' && model.lang.trim() ? model.lang.trim().toLowerCase() : 'en';
  if (!VALID_LANG_RE.test(lang)) throw new LayoutModelError(`Invalid language code "${lang}".`);

  const rawGroups = Array.isArray(model.groups) ? model.groups : [];
  const rawNodes = Array.isArray(model.nodes) ? model.nodes : [];
  const rawEdges = Array.isArray(model.edges) ? model.edges : [];
  const rawScenarios = Array.isArray(model.scenarios) ? model.scenarios : [];

  if (rawGroups.length > MAX_GROUPS) throw new LayoutModelError(`Group count (${rawGroups.length}) exceeds limit (${MAX_GROUPS}).`);
  if (rawNodes.length === 0) throw new LayoutModelError('Model must declare at least one node.');
  if (rawNodes.length > MAX_NODES) throw new LayoutModelError(`Node count (${rawNodes.length}) exceeds limit (${MAX_NODES}).`);
  if (rawEdges.length > MAX_EDGES) throw new LayoutModelError(`Edge count (${rawEdges.length}) exceeds limit (${MAX_EDGES}).`);

  const groupMap = new Map();
  const groups = rawGroups.map((g) => {
    assertValidId(g.id, 'group ID');
    if (groupMap.has(g.id)) throw new LayoutModelError(`Duplicate group ID "${g.id}".`);
    const entry = {
      id: g.id,
      label: typeof g.label === 'string' && g.label.trim() ? g.label.trim() : g.id,
      parentId: g.parentId ?? null,
    };
    groupMap.set(entry.id, entry);
    return entry;
  });
  assertAcyclicGroups(groupMap);

  const nodeMap = new Map();
  const nodes = rawNodes.map((n) => {
    assertValidId(n.id, 'node ID');
    if (nodeMap.has(n.id)) throw new LayoutModelError(`Duplicate node ID "${n.id}".`);
    if (groupMap.has(n.id)) throw new LayoutModelError(`ID "${n.id}" cannot be declared as both a group and a node.`);
    const groupId = n.groupId ?? null;
    if (groupId !== null && !groupMap.has(groupId)) {
      throw new LayoutModelError(`Node "${n.id}" references undeclared group "${groupId}".`);
    }
    const icon = normalizeIcon(n.icon, n.kind);
    const entry = {
      id: n.id,
      title: typeof n.title === 'string' && n.title.trim() ? n.title.trim() : n.id,
      subtitle: typeof n.subtitle === 'string' ? n.subtitle.trim() : '',
      icon,
      color: sanitizeColor(n.color, defaultColorForIcon(icon)),
      groupId,
      why: typeof n.why === 'string' ? n.why.trim() : '',
      code: typeof n.code === 'string' ? n.code.trim() : '',
      iacOrConfig: typeof n.iacOrConfig === 'string' ? n.iacOrConfig.trim() : '',
      sec: typeof n.sec === 'string' ? n.sec.trim() : '',
    };
    nodeMap.set(entry.id, entry);
    return entry;
  });

  const edgeIds = new Set();
  const edges = rawEdges.map((e, idx) => {
    const id = typeof e.id === 'string' && e.id.trim() ? e.id.trim() : `e_${idx + 1}`;
    assertValidId(id, 'edge ID');
    if (edgeIds.has(id)) throw new LayoutModelError(`Duplicate edge ID "${id}".`);
    if (typeof e.from !== 'string' || !nodeMap.has(e.from)) {
      throw new LayoutModelError(`Dangling edge "${id}" source "${String(e.from)}" references an undeclared node.`);
    }
    if (typeof e.to !== 'string' || !nodeMap.has(e.to)) {
      throw new LayoutModelError(`Dangling edge "${id}" target "${String(e.to)}" references an undeclared node.`);
    }
    edgeIds.add(id);
    return {
      id,
      from: e.from,
      to: e.to,
      label: typeof e.label === 'string' ? e.label.trim() : '',
      isRetry: Boolean(e.isRetry),
      color: sanitizeColor(e.color, nodeMap.get(e.to).color),
    };
  });

  validateScenarios(rawScenarios, nodeMap, edgeIds);
  return {
    title,
    lang,
    direction: model.direction === 'DOWN' ? 'DOWN' : model.direction === 'RIGHT' ? 'RIGHT' : null,
    groups,
    nodes,
    edges,
    scenarios: rawScenarios,
  };
};
