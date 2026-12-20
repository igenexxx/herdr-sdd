import fs from 'node:fs';
import path from 'node:path';

const SCRIPT_OPEN_RE = /<script(?=[/\s>])((?:[^<>"']|"[^"]*"|'[^']*')*)>/gi;
const LINK_OPEN_RE = /<link(?=[/\s>])((?:[^<>"']|"[^"]*"|'[^']*')*)>/gi;
const ATTR_RE = /([a-zA-Z_:][a-zA-Z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
const RAW_SCRIPT_CLOSE_RE = /<\/script/i;
const RAW_HTML_COMMENT_OPEN_RE = /<!--/;
const NAMED_HTML_REFS = { colon: ':', sol: '/', bsol: '\\', tab: '\t', newline: '\n' };
const EXTERNAL_URI_RE = /^(?:[a-z][a-z0-9+.-]*:|[\\/]{2})/i;

const GUIDE_DATA_TAG = '<script type="application/json" id="guide-data">';

const decodeHtmlRefs = (str) =>
  str
    .replace(/&#x([0-9a-f]+);?/gi, (m, hex) => {
      const cp = Number.parseInt(hex, 16);
      return cp <= 0x10ffff ? String.fromCodePoint(cp) : m;
    })
    .replace(/&#([0-9]+);?/g, (m, dec) => {
      const cp = Number.parseInt(dec, 10);
      return cp <= 0x10ffff ? String.fromCodePoint(cp) : m;
    })
    .replace(/&(colon|sol|bsol|tab|newline);/gi, (_, name) => NAMED_HTML_REFS[name.toLowerCase()]);

/**
 * Returns true if raw URI uses any explicit scheme (http:, data:, file:,
 * javascript:, etc.) or protocol-relative prefix (// or \\), after decoding
 * HTML character references and stripping ASCII control/whitespace characters.
 * @param {string} raw
 * @returns {boolean}
 */
export const isExternalUri = (raw) => {
  if (typeof raw !== 'string') return false;
  const normalized = decodeHtmlRefs(raw).replace(/[\u0000-\u0020\u007f]+/g, '');
  return EXTERNAL_URI_RE.test(normalized);
};

/**
 * Verifies targetPath stays inside baseDir after resolving symlinks on the
 * deepest existing ancestor (macOS /private/var-safe, rejects broken symlinks).
 * @param {string} baseDir
 * @param {string} targetPath
 * @returns {boolean}
 */
export const isInsideDir = (baseDir, targetPath) => {
  if (typeof baseDir !== 'string' || typeof targetPath !== 'string') return false;
  let realBase;
  try {
    realBase = fs.realpathSync(baseDir);
  } catch {
    return false;
  }
  let cursor = path.resolve(baseDir, targetPath);
  const trailing = [];
  while (true) {
    try {
      fs.lstatSync(cursor);
      break;
    } catch (err) {
      if (err.code !== 'ENOENT' && err.code !== 'ENOTDIR') return false;
      const parent = path.dirname(cursor);
      if (parent === cursor) return false;
      trailing.push(path.basename(cursor));
      cursor = parent;
    }
  }
  let realAncestor;
  try {
    realAncestor = fs.realpathSync(cursor);
  } catch {
    return false;
  }
  const canonicalTarget = trailing.length > 0 ? path.join(realAncestor, ...trailing.reverse()) : realAncestor;
  const rel = path.relative(realBase, canonicalTarget);
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
};

const parseAttributes = (attrText = '') => {
  const attrs = new Map();
  for (const match of attrText.matchAll(ATTR_RE)) {
    const name = match[1].toLowerCase();
    const value = match[2] ?? match[3] ?? match[4] ?? '';
    if (!attrs.has(name)) {
      attrs.set(name, value);
    }
  }
  return attrs;
};

const isJsonScriptType = (attrMap) => {
  const mime = (attrMap.get('type') ?? '').split(';')[0].trim().toLowerCase();
  return mime === 'application/json';
};

const extractScriptBlocks = (html) => {
  const inlineScripts = [];
  const jsonScripts = [];
  const unclosedScripts = [];
  const openRe = new RegExp(SCRIPT_OPEN_RE.source, 'gi');
  const closeRe = /<\/script(?=[/\t\n\f >])((?:[^>"']|"[^"]*"|'[^']*')*)>/gi;

  let openMatch;
  while ((openMatch = openRe.exec(html)) !== null) {
    const attrs = openMatch[1] ?? '';
    const attrMap = parseAttributes(attrs);
    const contentStart = openRe.lastIndex;
    closeRe.lastIndex = contentStart;
    const closeMatch = closeRe.exec(html);
    if (!closeMatch) {
      unclosedScripts.push({ index: openMatch.index, message: `Unclosed <script> tag at offset ${openMatch.index}.` });
      break;
    }
    const body = html.slice(contentStart, closeMatch.index).trim();
    openRe.lastIndex = closeRe.lastIndex;
    if (attrMap.has('src')) continue;
    if (isJsonScriptType(attrMap)) {
      jsonScripts.push({ attrs, attrMap, body });
    } else if (body.length > 0) {
      inlineScripts.push({ attrs, attrMap, body });
    }
  }
  return { inlineScripts, jsonScripts, unclosedScripts };
};

const extractExternalScripts = (html) => {
  const results = [];
  for (const match of html.matchAll(SCRIPT_OPEN_RE)) {
    const attrs = match[1] ?? '';
    const attrMap = parseAttributes(attrs);
    const src = attrMap.get('src');
    if (src) {
      results.push({ attrs, src });
    }
  }
  return results;
};

const extractExternalStyles = (html) => {
  const results = [];
  for (const match of html.matchAll(LINK_OPEN_RE)) {
    const attrMap = parseAttributes(match[1] ?? '');
    const rel = (attrMap.get('rel') ?? '').toLowerCase();
    const href = attrMap.get('href');
    if (rel.includes('stylesheet') && href) {
      results.push(href);
    }
  }
  return results;
};

const normalizeGuideData = (parsed) => {
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return {
      ok: false,
      found: true,
      data: null,
      error: `${GUIDE_DATA_TAG} must contain a JSON object with "nodes", "edges", and "scenarios" arrays.`,
    };
  }
  const nodes = parsed.nodes ?? parsed.NODES;
  const edges = parsed.edges ?? parsed.EDGES;
  const scenarios = parsed.scenarios ?? parsed.SCENARIOS;
  const invalidKeys = [
    ['nodes', nodes],
    ['edges', edges],
    ['scenarios', scenarios],
  ]
    .filter(([, value]) => !Array.isArray(value))
    .map(([key]) => key);
  if (invalidKeys.length > 0) {
    return {
      ok: false,
      found: true,
      data: null,
      error: `${GUIDE_DATA_TAG} missing or non-array key(s): ${invalidKeys.join(', ')}.`,
    };
  }
  return { ok: true, found: true, data: { nodes, edges, scenarios }, error: null };
};

const parseGuideDataIsland = (jsonScripts) => {
  const matches = jsonScripts.filter((s) => s.attrMap.get('id') === 'guide-data');
  if (matches.length === 0) {
    return {
      ok: false,
      found: false,
      data: null,
      error: `Missing ${GUIDE_DATA_TAG} JSON data island. Embed {"nodes":[],"edges":[],"scenarios":[]} inside ${GUIDE_DATA_TAG}.`,
    };
  }
  if (matches.length > 1) {
    return { ok: false, found: true, data: null, error: `Multiple ${GUIDE_DATA_TAG} blocks found; provide exactly one.` };
  }
  const rawBody = matches[0].body;
  if (rawBody.length === 0) {
    return { ok: false, found: true, data: null, error: `Empty ${GUIDE_DATA_TAG} block; expected JSON object with nodes, edges, and scenarios.` };
  }
  if (RAW_SCRIPT_CLOSE_RE.test(rawBody)) {
    return {
      ok: false,
      found: true,
      data: null,
      error: `Raw "</script" sequence is forbidden inside ${GUIDE_DATA_TAG}; escape as "<\\/script" or "\\u003c/script".`,
    };
  }
  if (RAW_HTML_COMMENT_OPEN_RE.test(rawBody)) {
    return {
      ok: false,
      found: true,
      data: null,
      error: `Raw "<!--" sequence is forbidden inside ${GUIDE_DATA_TAG}; escape as "\\u003c!--".`,
    };
  }
  try {
    return normalizeGuideData(JSON.parse(rawBody));
  } catch (err) {
    return { ok: false, found: true, data: null, error: `Invalid JSON in ${GUIDE_DATA_TAG}: ${err.message}` };
  }
};

const loadMultiFileData = (entryDir) => {
  const manifestPath = path.join(entryDir, 'data', 'manifest.json');
  if (!fs.existsSync(manifestPath)) {
    return { manifestExists: false, manifestPath, manifest: null, scenarioFiles: [], parseError: null };
  }
  if (!isInsideDir(entryDir, manifestPath)) {
    return { manifestExists: true, manifestPath, manifest: null, scenarioFiles: [], parseError: 'path escapes guide directory' };
  }
  try {
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    const scenarioFiles = (manifest.scenarios ?? []).map((entry) => {
      const fileRef = typeof entry.file === 'string' ? entry.file : '';
      if (!fileRef) return { id: entry.id, file: entry.file, exists: false, data: null, error: 'missing' };
      if (!isInsideDir(entryDir, fileRef)) {
        return { id: entry.id, file: entry.file, exists: false, data: null, error: 'path escapes guide directory' };
      }
      const fullPath = path.resolve(entryDir, fileRef);
      if (!fs.existsSync(fullPath)) return { id: entry.id, file: entry.file, exists: false, data: null, error: 'missing' };
      try {
        return { id: entry.id, file: entry.file, exists: true, data: JSON.parse(fs.readFileSync(fullPath, 'utf8')), error: null };
      } catch (err) {
        return { id: entry.id, file: entry.file, exists: true, data: null, error: err.message };
      }
    });
    return { manifestExists: true, manifestPath, manifest, scenarioFiles, parseError: null };
  } catch (err) {
    return { manifestExists: true, manifestPath, manifest: null, scenarioFiles: [], parseError: err.message };
  }
};

const readLocalModuleSources = (entryDir, externalScripts) => {
  const sources = [];
  const errors = [];
  for (const s of externalScripts) {
    const rawSrc = typeof s.src === 'string' ? s.src : '';
    if (isExternalUri(rawSrc)) continue;
    const cleanSrc = rawSrc.trim().split(/[?#]/)[0].trim();
    if (!cleanSrc) {
      if (rawSrc.length > 0) errors.push({ src: rawSrc, error: 'invalid local script path' });
      continue;
    }
    if (!isInsideDir(entryDir, cleanSrc)) {
      errors.push({ src: rawSrc, error: 'path escapes guide directory' });
      continue;
    }
    const fullPath = path.resolve(entryDir, cleanSrc);
    if (!fs.existsSync(fullPath) || !fs.statSync(fullPath).isFile()) {
      errors.push({ src: rawSrc, error: 'file not found' });
      continue;
    }
    sources.push(fs.readFileSync(fullPath, 'utf8'));
  }
  return { code: sources.join('\n'), errors };
};

/**
 * Scans an architecture guide entrypoint into an immutable inspection snapshot.
 * @param {string} entryPath
 * @param {'auto'|'single-file'|'multi-file'} requestedMode
 */
export const scanGuide = (entryPath, requestedMode = 'auto') => {
  const resolvedEntry = path.resolve(entryPath);
  const exists = fs.existsSync(resolvedEntry);
  if (!exists) {
    return { exists: false, resolvedEntry, mode: requestedMode };
  }
  const html = fs.readFileSync(resolvedEntry, 'utf8');
  const entryDir = path.dirname(resolvedEntry);
  const langMatch = html.match(/<html\b[^>]*\blang=["']([^"']+)["']/i);
  const { inlineScripts, jsonScripts, unclosedScripts } = extractScriptBlocks(html);
  const externalScripts = extractExternalScripts(html);
  const externalStyles = extractExternalStyles(html);
  const multiFile = loadMultiFileData(entryDir);
  const detectedMode =
    requestedMode !== 'auto'
      ? requestedMode
      : multiFile.manifestExists || externalScripts.some((s) => /\btype=["']module["']/i.test(s.attrs))
        ? 'multi-file'
        : 'single-file';

  const inlineSyntaxErrors = inlineScripts.flatMap((s, idx) => {
    try {
      new Function(s.body);
      return [];
    } catch (err) {
      return [{ index: idx, message: err.message }];
    }
  });

  const graphExtract =
    detectedMode === 'single-file'
      ? parseGuideDataIsland(jsonScripts)
      : { ok: true, found: false, data: null, error: null };

  const svgFontSizes = [...html.matchAll(/font-size=["'](\d+(?:\.\d+)?)["']/gi)].map((m) => Number(m[1]));
  const svgIconIds = new Set([...html.matchAll(/<g\b[^>]*\bid=["']([^"']+)["']/gi)].map((m) => m[1]));
  const { code: localModuleCode, errors: localScriptErrors } = readLocalModuleSources(entryDir, externalScripts);

  return {
    exists: true,
    resolvedEntry,
    entryDir,
    mode: detectedMode,
    bytes: Buffer.byteLength(html, 'utf8'),
    html,
    htmlLang: langMatch ? langMatch[1].toLowerCase() : null,
    inlineScripts,
    jsonScripts,
    unclosedScripts,
    externalScripts,
    externalStyles,
    inlineSyntaxErrors,
    graphExtract,
    multiFile,
    localModuleCode,
    localScriptErrors,
    svgFontSizes,
    svgIconIds,
  };
};
