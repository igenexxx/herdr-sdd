const FRONTMATTER_RE = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n([\s\S]*))?$/;
const FENCED_CODE_RE = /```[\s\S]*?```|~~~[\s\S]*?~~~/g;
const INLINE_CODE_RE = /`[^`\n]*`/g;
const LINK_RE = /!?\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g;
const EXTERNAL_PROTO_RE = /^(?:[a-z][a-z0-9+.-]*:|\/\/|#)/i;
const TABLE_ROW_RE = /^\s*\|.*\|\s*$/;
const TABLE_SEP_RE = /^\s*\|(?:\s*:?-+:?\s*\|)+\s*$/;

const stripQuotes = (raw) => {
  const trimmed = raw.trim();
  const quoted = (trimmed.startsWith('"') && trimmed.endsWith('"')) || (trimmed.startsWith("'") && trimmed.endsWith("'"));
  return quoted && trimmed.length >= 2 ? trimmed.slice(1, -1) : trimmed;
};

const parseInlineArray = (raw) =>
  raw
    .slice(1, -1)
    .split(',')
    .map((item) => stripQuotes(item))
    .filter((item) => item.length > 0);

const reduceYamlLine = (state, rawLine) => {
  const trimmed = rawLine.trim();
  if (trimmed.length === 0 || trimmed.startsWith('#')) {
    return state;
  }
  const listItemMatch = rawLine.match(/^\s*-\s+(.+)$/);
  if (listItemMatch && state.currentKey) {
    const prev = Array.isArray(state.entries[state.currentKey]) ? state.entries[state.currentKey] : [];
    return {
      currentKey: state.currentKey,
      entries: { ...state.entries, [state.currentKey]: [...prev, stripQuotes(listItemMatch[1])] },
    };
  }
  const keyMatch = rawLine.match(/^([A-Za-z0-9_]+):\s*(.*)$/);
  if (!keyMatch) {
    return state;
  }
  const [, key, rawValue] = keyMatch;
  const val = rawValue.trim();
  if (val.length === 0) {
    return { currentKey: key, entries: { ...state.entries, [key]: [] } };
  }
  const parsedValue = val.startsWith('[') && val.endsWith(']') ? parseInlineArray(val) : stripQuotes(val);
  return { currentKey: null, entries: { ...state.entries, [key]: parsedValue } };
};

/**
 * Parses YAML frontmatter, prose without code spans/blocks, and line metrics.
 * @param {string} rawContent
 */
export const parseMarkdownDocument = (rawContent) => {
  const normalized = rawContent.replace(/\r\n/g, '\n');
  const match = normalized.match(FRONTMATTER_RE);
  const hasFrontmatter = Boolean(match);
  const frontmatter = match
    ? match[1].split('\n').reduce(reduceYamlLine, { currentKey: null, entries: {} }).entries
    : null;
  const body = match ? (match[2] ?? '') : normalized;
  const proseWithoutCode = body.replace(FENCED_CODE_RE, '').replace(INLINE_CODE_RE, '');
  const lineCount = normalized.length === 0 ? 0 : normalized.split('\n').length;
  return { hasFrontmatter, frontmatter, body, proseWithoutCode, rawContent: normalized, lineCount };
};

/**
 * Extracts relative file/directory targets from markdown links outside code blocks.
 * @param {string} proseWithoutCode
 * @returns {string[]}
 */
export const extractRelativeLinks = (proseWithoutCode) =>
  Array.from(proseWithoutCode.matchAll(LINK_RE))
    .map((m) => m[1].replace(/^<|>$/g, ''))
    .filter((target) => target.length > 0 && !EXTERNAL_PROTO_RE.test(target))
    .map((target) => target.split('#')[0].split('?')[0])
    .filter((target) => target.length > 0);

const splitPipeCells = (line) => {
  const trimmed = line.trim();
  return trimmed.slice(1, -1).split('|').map((cell) => cell.trim());
};

const reduceTableBlocks = (state, line) => {
  if (TABLE_ROW_RE.test(line)) {
    return { ...state, current: [...state.current, line] };
  }
  if (state.current.length === 0) {
    return state;
  }
  return { blocks: [...state.blocks, state.current], current: [] };
};

/**
 * Parses GitHub-Flavored Markdown tables from prose into header/row objects.
 * @param {string} proseWithoutCode
 */
export const parseMarkdownTables = (proseWithoutCode) => {
  const reduced = [...proseWithoutCode.split('\n'), ''].reduce(reduceTableBlocks, { blocks: [], current: [] });
  return reduced.blocks
    .filter((lines) => lines.length >= 2 && TABLE_SEP_RE.test(lines[1]))
    .map((lines) => {
      const headers = splitPipeCells(lines[0]);
      const rows = lines.slice(2).map((rowLine) => {
        const cells = splitPipeCells(rowLine);
        return Object.fromEntries(headers.map((header, idx) => [header, cells[idx] ?? '']));
      });
      return { headers, rows };
    });
};
