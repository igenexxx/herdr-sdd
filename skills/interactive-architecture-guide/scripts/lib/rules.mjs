import fs from 'node:fs';
import path from 'node:path';
import { isExternalUri, isInsideDir } from './parser.mjs';
import { extractRepoPaths } from './path-extractor.mjs';

export { extractRepoPaths };

const DEFAULT_FIELD_ALIASES = { iacOrConfigCode: ['cdkCode'] };

const issue = (id, severity, message) => ({ id, severity, message });

const localScriptIssues = (ruleId, snapshot) =>
  (snapshot.localScriptErrors ?? []).map((e) =>
    issue(ruleId, 'error', `Local <script src="${e.src}"> rejected: ${e.error}.`),
  );

const collectGraphData = (snapshot) => {
  if (snapshot.mode === 'multi-file' && snapshot.multiFile.manifest) {
    const manifest = snapshot.multiFile.manifest;
    const scenarios = snapshot.multiFile.scenarioFiles
      .filter((f) => f.data)
      .map((f) => f.data);
    return {
      nodes: Array.isArray(manifest.nodes) ? manifest.nodes : [],
      edges: Array.isArray(manifest.edges) ? manifest.edges : [],
      scenarios,
    };
  }
  const d = snapshot.graphExtract?.data;
  if (!d) return null;
  return {
    nodes: d.nodes ?? d.NODES ?? [],
    edges: d.edges ?? d.EDGES ?? [],
    scenarios: d.scenarios ?? d.SCENARIOS ?? [],
  };
};

const resolveFieldAliases = (config) => config.fieldAliases ?? DEFAULT_FIELD_ALIASES;

const hasStepFieldValue = (step, field, fieldAliases) => {
  const keys = [field, ...(fieldAliases[field] ?? [])];
  return keys.some((key) => {
    const value = step?.[key];
    return value !== undefined && value !== null && value !== '';
  });
};

const formatMissingFieldMessage = (scenarioId, stepNum, field, fieldAliases) => {
  const aliases = fieldAliases[field] ?? [];
  const suffix = aliases.length > 0 ? ` (or alias ${aliases.map((a) => `"${a}"`).join(', ')})` : '';
  return `Scenario "${scenarioId}" step #${stepNum} missing required field "${field}"${suffix}.`;
};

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
      .filter((s) => isExternalUri(s.src))
      .map((s) => issue('GDE-003', 'error', `Single-file guide must not load external script "${s.src}" (breaks offline/file://).`));
    const httpStyles = snapshot.externalStyles
      .filter((href) => isExternalUri(href))
      .map((href) => issue('GDE-003', 'error', `Single-file guide must not load external stylesheet "${href}".`));
    const localErrors = localScriptIssues('GDE-003', snapshot);
    const moduleSrc = snapshot.externalScripts
      .filter((s) => /\btype=["']module["']/i.test(s.attrs))
      .map((s) => issue('GDE-003', 'error', `Local <script type="module" src="${s.src}"> fails on file:// CORS. Inline script or switch to --mode multi-file.`));
    const fetchCalls = snapshot.inlineScripts.some((s) => /\bfetch\s*\(/.test(s.body))
      ? [issue('GDE-003', 'error', 'Single-file guide uses fetch(), which breaks on file://. Inline data or switch to multi-file mode with npx http-server.')]
      : [];
    const forbidden = config.forbiddenExperimentalPatterns
      .filter((pat) => snapshot.html.includes(pat))
      .map((pat) =>
        issue(
          'GDE-003',
          'error',
          `Forbidden HTML-in-Canvas token "${pat}" detected. Avoid HTML-in-Canvas to preserve cross-browser (Safari/Firefox) and offline file:// portability; use standard animated vector SVG.`,
        ),
      );
    const sizeWarn =
      snapshot.bytes > config.maxSingleFileBytes
        ? [issue('GDE-003', 'warn', `Single-file guide is ${snapshot.bytes} bytes (> ${config.maxSingleFileBytes}). Consider splitting into multi-file mode served via "${config.npxServerCommand}".`)]
        : [];
    return [...httpScripts, ...httpStyles, ...localErrors, ...moduleSrc, ...fetchCalls, ...forbidden, ...sizeWarn];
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
    const httpScripts = snapshot.externalScripts
      .filter((s) => isExternalUri(s.src))
      .map((s) => issue('GDE-004', 'error', `Multi-file guide must not load external script "${s.src}".`));
    const httpStyles = snapshot.externalStyles
      .filter((href) => isExternalUri(href))
      .map((href) => issue('GDE-004', 'error', `Multi-file guide must not load external stylesheet "${href}".`));
    const localErrors = localScriptIssues('GDE-004', snapshot);
    const manifestIssues = !snapshot.multiFile.manifestExists
      ? [issue('GDE-004', 'error', `Missing multi-file manifest at "${snapshot.multiFile.manifestPath}".`)]
      : snapshot.multiFile.parseError
        ? [issue('GDE-004', 'error', `Invalid JSON in manifest.json: ${snapshot.multiFile.parseError}`)]
        : [];
    const scenarioIssues = snapshot.multiFile.scenarioFiles.flatMap((sf) => {
      if (sf.error && sf.error !== 'missing') {
        const prefix = sf.exists ? 'Invalid JSON in scenario' : 'Invalid scenario path';
        return [issue('GDE-004', 'error', `${prefix} "${sf.file}": ${sf.error}`)];
      }
      if (!sf.exists) {
        return [issue('GDE-004', 'error', `Missing scenario JSON file "${sf.file}" referenced in manifest.json.`)];
      }
      return [];
    });
    return [...guardMissing, ...httpScripts, ...httpStyles, ...localErrors, ...manifestIssues, ...scenarioIssues];
  },
};

const evaluateScenarioSteps = (graph, nodeIds, edgeIds, config) => {
  const fieldAliases = resolveFieldAliases(config);
  return graph.scenarios.flatMap((sc) =>
    (sc.steps ?? []).flatMap((st, idx) => {
      const missingFields = config.requiredStepFields
        .filter((f) => !hasStepFieldValue(st, f, fieldAliases))
        .map((f) => issue('GDE-005', 'error', formatMissingFieldMessage(sc.id, idx + 1, f, fieldAliases)));
      const badStepNodes = (st?.nodes ?? [])
        .filter((nid) => !nodeIds.has(nid))
        .map((nid) => issue('GDE-005', 'error', `Scenario "${sc.id}" step #${idx + 1} references unknown node "${nid}".`));
      const badStepEdges = (st?.edges ?? [])
        .filter((eid) => !edgeIds.has(eid))
        .map((eid) => issue('GDE-005', 'error', `Scenario "${sc.id}" step #${idx + 1} references unknown edge "${eid}".`));
      return [...missingFields, ...badStepNodes, ...badStepEdges];
    }),
  );
};

const svgAndGraphIntegrityRule = {
  id: 'GDE-005',
  canHandle: ({ snapshot }) => snapshot.exists,
  evaluate: ({ snapshot, config }) => {
    const unclosedIssues = (snapshot.unclosedScripts ?? []).map((e) => issue('GDE-005', 'error', e.message));
    const syntaxIssues = snapshot.inlineSyntaxErrors.map((e) =>
      issue('GDE-005', 'error', `Inline <script> #${e.index} JS syntax error: ${e.message}`),
    );
    const tinyFonts = snapshot.svgFontSizes
      .filter((sz) => sz < config.minSvgFontSize)
      .map((sz) => issue('GDE-005', 'error', `SVG font-size="${sz}" is below minimum ${config.minSvgFontSize}px.`));
    const graph = collectGraphData(snapshot);
    if (!graph) {
      const msg =
        snapshot.mode === 'single-file'
          ? (snapshot.graphExtract?.error ?? 'Missing <script type="application/json" id="guide-data"> JSON data island.')
          : 'Could not extract nodes/edges/scenarios graph data from guide.';
      return [...unclosedIssues, ...syntaxIssues, ...tinyFonts, issue('GDE-005', 'error', msg)];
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
    const stepIssues = evaluateScenarioSteps(graph, nodeIds, edgeIds, config);
    const totalSteps = graph.scenarios.reduce((acc, sc) => acc + (sc.steps?.length ?? 0), 0);
    const stepCountWarn =
      snapshot.mode === 'single-file' && totalSteps > config.maxSingleFileSteps
        ? [issue('GDE-005', 'warn', `Single-file guide has ${totalSteps} steps (> ${config.maxSingleFileSteps}). Consider multi-file mode.`)]
        : [];
    return [...unclosedIssues, ...syntaxIssues, ...tinyFonts, ...missingIcons, ...badEdges, ...stepIssues, ...stepCountWarn];
  },
};

const verifiedRepoCodeRefsRule = {
  id: 'GDE-006',
  canHandle: ({ snapshot, repoRoot }) => snapshot.exists && Boolean(repoRoot),
  evaluate: ({ snapshot, config, repoRoot }) => {
    const graph = collectGraphData(snapshot);
    if (!graph) return [];
    const fieldAliases = resolveFieldAliases(config);
    const iacKeys = ['iacOrConfigCode', ...(fieldAliases.iacOrConfigCode ?? [])];
    const cited = new Set([
      ...graph.nodes.flatMap((n) => [
        ...extractRepoPaths(n.code, repoRoot),
        ...extractRepoPaths(n.iacOrConfig, repoRoot),
        ...extractRepoPaths(n.cdk, repoRoot),
      ]),
      ...graph.scenarios.flatMap((sc) =>
        (sc.steps ?? []).flatMap((st) => [
          ...extractRepoPaths(st?.runtimeCode, repoRoot),
          ...iacKeys.flatMap((key) => extractRepoPaths(st?.[key], repoRoot)),
        ]),
      ),
    ]);
    return [...cited].flatMap((relPath) => {
      if (!isInsideDir(repoRoot, relPath)) {
        return [issue('GDE-006', 'error', `Cited repository file path escapes repository root: "${relPath}" (checked under "${repoRoot}").`)];
      }
      if (!fs.existsSync(path.resolve(repoRoot, relPath))) {
        return [issue('GDE-006', 'error', `Cited repository file path does not exist: "${relPath}" (checked under "${repoRoot}").`)];
      }
      return [];
    });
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
