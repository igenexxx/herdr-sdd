import fs from 'node:fs';
import path from 'node:path';

const SCRIPT_TAG_RE = /<script(?:\s+((?:[^>"']|"[^"]*"|'[^']*')*))?>([\s\S]*?)<\/script\s*>/gi;
const SCRIPT_OPEN_RE = /<script\s+((?:[^>"']|"[^"]*"|'[^']*')*)>/gi;
const LINK_OPEN_RE = /<link\s+((?:[^>"']|"[^"]*"|'[^']*')*)>/gi;
const ATTR_RE = /([a-zA-Z_:][a-zA-Z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
const RAW_SCRIPT_CLOSE_RE = /<\/script/i;

const GUIDE_DATA_TAG = '<script type="application/json" id="guide-data">';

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
  for (const match of html.matchAll(SCRIPT_TAG_RE)) {
    const attrs = match[1] ?? '';
    const attrMap = parseAttributes(attrs);
    if (attrMap.has('src')) continue;
    const body = (match[2] ?? '').trim();
    if (isJsonScriptType(attrMap)) {
      jsonScripts.push({ attrs, attrMap, body });
    } else if (body.length > 0) {
      inlineScripts.push({ attrs, attrMap, body });
    }
  }
  return { inlineScripts, jsonScripts };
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
  try {
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    const scenarioFiles = (manifest.scenarios ?? []).map((entry) => {
      const fullPath = path.resolve(entryDir, entry.file ?? '');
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

const readLocalModuleSources = (entryDir, externalScripts) =>
  externalScripts
    .filter((s) => !/^https?:/i.test(s.src))
    .map((s) => path.resolve(entryDir, s.src))
    .filter((p) => fs.existsSync(p))
    .map((p) => fs.readFileSync(p, 'utf8'))
    .join('\n');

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
  const { inlineScripts, jsonScripts } = extractScriptBlocks(html);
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
  const localModuleCode = readLocalModuleSources(entryDir, externalScripts);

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
    externalScripts,
    externalStyles,
    inlineSyntaxErrors,
    graphExtract,
    multiFile,
    localModuleCode,
    svgFontSizes,
    svgIconIds,
  };
};
