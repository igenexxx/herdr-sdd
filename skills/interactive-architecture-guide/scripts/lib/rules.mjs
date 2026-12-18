import fs from 'node:fs';
import path from 'node:path';

const issue = (id, severity, message) => ({ id, severity, message });

const collectGraphData = (snapshot) => {
  if (snapshot.mode === 'multi-file' && snapshot.multiFile.manifest) {
    const manifest = snapshot.multiFile.manifest;
    const scenarios = snapshot.multiFile.scenarioFiles
      .filter((f) => f.data)
      .map((f) => f.data);
    return {
      nodes: manifest.nodes ?? [],
      edges: manifest.edges ?? [],
      scenarios,
    };
  }
  const d = snapshot.graphExtract?.data;
  return d ? { nodes: d.NODES ?? [], edges: d.EDGES ?? [], scenarios: d.SCENARIOS ?? [] } : null;
};

const extractRepoPaths = (text) =>
  [...String(text ?? '').matchAll(/\b(?:apps|packages|infra|src|services|libs|scripts)\/[A-Za-z0-9._/-]+\.[a-z0-9]{1,6}\b/g)]
    .map((m) => m[0])
    .filter((p) => !p.includes('*') && !p.includes('...'));

const htmlLangMatchRule = {
  id: 'GDE-001',
  canHandle: ({ snapshot }) => snapshot.exists,
  evaluate: ({ snapshot, expectedLang }) => {
    if (!snapshot.htmlLang) {
      return [issue('GDE-001', 'error', `Missing <html lang="..."> attribute (expected "${expectedLang}").`)];
    }
    const baseActual = snapshot.htmlLang.split('-')[0];
    const baseExpected = expectedLang.toLowerCase().split('-')[0];
    return baseActual === baseExpected
      ? []
      : [issue('GDE-001', 'error', `<html lang="${snapshot.htmlLang}"> does not match expected language "${expectedLang}".`)];
  },
};

const defaultEnglishGuardRule = {
  id: 'GDE-002',
  canHandle: ({ snapshot, expectedLang }) => snapshot.exists && expectedLang.toLowerCase().startsWith('en'),
  evaluate: ({ snapshot }) => {
    const combined = `${snapshot.html}\n${snapshot.multiFile.scenarioFiles.map((f) => JSON.stringify(f.data ?? '')).join('\n')}`;
    return /[\u0400-\u04FF]/.test(combined)
      ? [issue('GDE-002', 'error', 'Guide targets English (default) but contains Cyrillic characters. Specify --lang ru explicitly or translate to English.')]
      : [];
  },
};

const singleFileZeroServerRule = {
  id: 'GDE-003',
  canHandle: ({ snapshot }) => snapshot.exists && snapshot.mode === 'single-file',
  evaluate: ({ snapshot, config }) => {
    const httpScripts = snapshot.externalScripts
      .filter((s) => /^https?:/i.test(s.src))
      .map((s) => issue('GDE-003', 'error', `Single-file guide must not load external script "${s.src}" (breaks offline/file://).`));
    const httpStyles = snapshot.externalStyles
      .filter((href) => /^https?:/i.test(href))
      .map((href) => issue('GDE-003', 'error', `Single-file guide must not load external stylesheet "${href}".`));
    const moduleSrc = snapshot.externalScripts
      .filter((s) => /\btype=["']module["']/i.test(s.attrs))
      .map((s) => issue('GDE-003', 'error', `Local <script type="module" src="${s.src}"> fails on file:// CORS. Inline script or switch to --mode multi-file.`));
    const fetchCalls = snapshot.inlineScripts.some((s) => /\bfetch\s*\(/.test(s.body))
      ? [issue('GDE-003', 'error', 'Single-file guide uses fetch(), which breaks on file://. Inline data or switch to multi-file mode with npx http-server.')]
      : [];
    const forbidden = config.forbiddenExperimentalPatterns
      .filter((pat) => snapshot.html.includes(pat))
      .map((pat) => issue('GDE-003', 'error', `Forbidden experimental HTML-in-Canvas token "${pat}" detected. Use standard animated vector SVG.`));
    const sizeWarn =
      snapshot.bytes > config.maxSingleFileBytes
        ? [issue('GDE-003', 'warn', `Single-file guide is ${snapshot.bytes} bytes (> ${config.maxSingleFileBytes}). Consider splitting into multi-file mode served via "${config.npxServerCommand}".`)]
        : [];
    return [...httpScripts, ...httpStyles, ...moduleSrc, ...fetchCalls, ...forbidden, ...sizeWarn];
  },
};

const multiFileServerGuardRule = {
  id: 'GDE-004',
  canHandle: ({ snapshot }) => snapshot.exists && snapshot.mode === 'multi-file',
  evaluate: ({ snapshot, config }) => {
    const combinedCode = `${snapshot.html}\n${snapshot.localModuleCode}`;
    const guardMissing = !/location\.protocol\s*===\s*['"]file:['"]/.test(combinedCode)
      ? [issue('GDE-004', 'error', `Multi-file guide must include a window.location.protocol === 'file:' guard banner showing "${config.npxServerCommand}".`)]
      : [];
    const manifestIssues = !snapshot.multiFile.manifestExists
      ? [issue('GDE-004', 'error', `Missing multi-file manifest at "${snapshot.multiFile.manifestPath}".`)]
      : snapshot.multiFile.parseError
        ? [issue('GDE-004', 'error', `Invalid JSON in manifest.json: ${snapshot.multiFile.parseError}`)]
        : [];
    const scenarioIssues = snapshot.multiFile.scenarioFiles.flatMap((sf) =>
      !sf.exists
        ? [issue('GDE-004', 'error', `Missing scenario JSON file "${sf.file}" referenced in manifest.json.`)]
        : sf.error
          ? [issue('GDE-004', 'error', `Invalid JSON in scenario "${sf.file}": ${sf.error}`)]
          : [],
    );
    return [...guardMissing, ...manifestIssues, ...scenarioIssues];
  },
};

const svgAndGraphIntegrityRule = {
  id: 'GDE-005',
  canHandle: ({ snapshot }) => snapshot.exists,
  evaluate: ({ snapshot, config }) => {
    const syntaxIssues = snapshot.inlineSyntaxErrors.map((e) =>
      issue('GDE-005', 'error', `Inline <script> #${e.index} JS syntax error: ${e.message}`),
    );
    const tinyFonts = snapshot.svgFontSizes
      .filter((sz) => sz < config.minSvgFontSize)
      .map((sz) => issue('GDE-005', 'error', `SVG font-size="${sz}" is below minimum ${config.minSvgFontSize}px.`));
    const graph = collectGraphData(snapshot);
    if (!graph) {
      return [...syntaxIssues, ...tinyFonts, issue('GDE-005', 'error', 'Could not extract NODES/EDGES/SCENARIOS graph data from guide.')];
    }
    const nodeIds = new Set(graph.nodes.map((n) => n.id));
    const edgeIds = new Set(graph.edges.map((e) => e.id));
    const missingIcons = graph.nodes
      .filter((n) => n.icon && !snapshot.svgIconIds.has(n.icon))
      .map((n) => issue('GDE-005', 'error', `Node "${n.id}" references missing SVG <defs> icon "#${n.icon}".`));
    const badEdges = graph.edges.flatMap((e) => [
      ...(!nodeIds.has(e.from) ? [issue('GDE-005', 'error', `Edge "${e.id}" has unknown source node "${e.from}".`)] : []),
      ...(!nodeIds.has(e.to) ? [issue('GDE-005', 'error', `Edge "${e.id}" has unknown target node "${e.to}".`)] : []),
    ]);
    const stepIssues = graph.scenarios.flatMap((sc) =>
      (sc.steps ?? []).flatMap((st, idx) => {
        const missingFields = config.requiredStepFields
          .filter((f) => st[f] === undefined || st[f] === null || st[f] === '')
          .map((f) => issue('GDE-005', 'error', `Scenario "${sc.id}" step #${idx + 1} missing required field "${f}".`));
        const badStepNodes = (st.nodes ?? [])
          .filter((nid) => !nodeIds.has(nid))
          .map((nid) => issue('GDE-005', 'error', `Scenario "${sc.id}" step #${idx + 1} references unknown node "${nid}".`));
        const badStepEdges = (st.edges ?? [])
          .filter((eid) => !edgeIds.has(eid))
          .map((eid) => issue('GDE-005', 'error', `Scenario "${sc.id}" step #${idx + 1} references unknown edge "${eid}".`));
        return [...missingFields, ...badStepNodes, ...badStepEdges];
      }),
    );
    const totalSteps = graph.scenarios.reduce((acc, sc) => acc + (sc.steps?.length ?? 0), 0);
    const stepCountWarn =
      snapshot.mode === 'single-file' && totalSteps > config.maxSingleFileSteps
        ? [issue('GDE-005', 'warn', `Single-file guide has ${totalSteps} steps (> ${config.maxSingleFileSteps}). Consider multi-file mode.`)]
        : [];
    return [...syntaxIssues, ...tinyFonts, ...missingIcons, ...badEdges, ...stepIssues, ...stepCountWarn];
  },
};

const verifiedRepoCodeRefsRule = {
  id: 'GDE-006',
  canHandle: ({ snapshot, repoRoot }) => snapshot.exists && Boolean(repoRoot),
  evaluate: ({ snapshot, repoRoot }) => {
    const graph = collectGraphData(snapshot);
    if (!graph) return [];
    const cited = new Set([
      ...graph.nodes.flatMap((n) => [...extractRepoPaths(n.code), ...extractRepoPaths(n.cdk)]),
      ...graph.scenarios.flatMap((sc) =>
        (sc.steps ?? []).flatMap((st) => [...extractRepoPaths(st.runtimeCode), ...extractRepoPaths(st.cdkCode)]),
      ),
    ]);
    return [...cited]
      .filter((relPath) => !fs.existsSync(path.resolve(repoRoot, relPath)))
      .map((relPath) => issue('GDE-006', 'error', `Cited repository file path does not exist: "${relPath}" (checked under "${repoRoot}").`));
  },
};

export const GUIDE_RULES = [
  htmlLangMatchRule,
  defaultEnglishGuardRule,
  singleFileZeroServerRule,
  multiFileServerGuardRule,
  svgAndGraphIntegrityRule,
  verifiedRepoCodeRefsRule,
];
