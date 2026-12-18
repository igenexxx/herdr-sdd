import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const extractInlineScripts = (html) =>
  [...html.matchAll(/<script(?:\s+([^>]*))?>([\s\S]*?)<\/script>/gi)]
    .map((m) => ({ attrs: m[1] ?? '', body: (m[2] ?? '').trim() }))
    .filter((s) => !/\bsrc=/i.test(s.attrs) && s.body.length > 0);

const extractExternalScripts = (html) =>
  [...html.matchAll(/<script\s+([^>]*\bsrc=["']([^"']+)["'][^>]*)>/gi)].map((m) => ({
    attrs: m[1],
    src: m[2],
  }));

const extractExternalStyles = (html) =>
  [...html.matchAll(/<link\s+([^>]*\bhref=["']([^"']+)["'][^>]*)>/gi)]
    .filter((m) => /stylesheet/i.test(m[1]))
    .map((m) => m[2]);

const parseInlineGraphData = (scriptBody) => {
  const splitIdx = scriptBody.search(/\bconst\s+prefersReducedMotion\b|\bconst\s+state\b|\bdocument\./);
  const declSlice = splitIdx > 0 ? scriptBody.slice(0, splitIdx) : scriptBody;
  try {
    const res = vm.runInNewContext(
      `${declSlice}\n({ NODES: typeof NODES !== 'undefined' ? NODES : null, EDGES: typeof EDGES !== 'undefined' ? EDGES : null, SCENARIOS: typeof SCENARIOS !== 'undefined' ? SCENARIOS : null });`,
      {},
      { timeout: 500 },
    );
    return { ok: true, data: res, error: null };
  } catch (err) {
    return { ok: false, data: null, error: err.message };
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
  const inlineScripts = extractInlineScripts(html);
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
    detectedMode === 'single-file' && inlineScripts.length > 0 && inlineSyntaxErrors.length === 0
      ? parseInlineGraphData(inlineScripts[0].body)
      : { ok: true, data: null, error: null };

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
