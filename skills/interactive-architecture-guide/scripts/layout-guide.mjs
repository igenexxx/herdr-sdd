#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { GuideCliUsageError, LayoutEngineError, LayoutModelError } from './lib/errors.mjs';
import { renderGuideHtml, synthesizeScenarios } from './lib/guide-html.mjs';
import { layoutModel } from './lib/layout-engine.mjs';
import { MAX_INPUT_BYTES, VALID_LANG_RE } from './lib/model-ast.mjs';
import { parseModel } from './lib/model-parsers.mjs';

const VALID_FORMATS = new Set(['auto', 'd2', 'likec4', 'json']);
const VALID_ENGINES = new Set(['auto', 'builtin', 'elk']);
const VALID_DIRECTIONS = new Set(['RIGHT', 'DOWN']);

const CLI_OPTIONS = {
  input: { type: 'string' },
  format: { type: 'string', default: 'auto' },
  engine: { type: 'string', default: 'auto' },
  'elk-module': { type: 'string' },
  direction: { type: 'string' },
  lang: { type: 'string' },
  out: { type: 'string' },
  'emit-json': { type: 'string' },
  help: { type: 'boolean', short: 'h', default: false },
};

const HELP_TEXT = [
  'Usage: layout-guide.mjs --input <model.{d2,c4,likec4,json}> [options]',
  '',
  'Compile a D2, LikeC4, or JSON architecture model into an offline single-file interactive SVG guide.',
  '',
  'Options:',
  '  --input <path>             Path to D2 (.d2), LikeC4 (.c4/.likec4), or JSON (.json) model (required)',
  '  --format <mode>            Input format: auto (default), d2, likec4, or json',
  '  --engine <engine>          Layout engine: auto (default), builtin, or elk',
  '  --elk-module <path>        Optional path to external elkjs/lib/elk.bundled.js (or set HERDR_ELK_MODULE)',
  '  --direction <dir>          Flow direction: RIGHT (default) or DOWN',
  '  --lang <bcp47>             Guide HTML language (default: model lang or "en")',
  '  --out <guide/index.html>   Output path for self-contained single-file HTML guide',
  '  --emit-json <layout.json>  Optional output path for compiled layout JSON',
  '  -h, --help                 Show this help text',
].join('\n');

const normalizeDirection = (raw) => {
  if (raw === undefined || raw === null || raw === '') return undefined;
  const upper = String(raw).trim().toUpperCase();
  if (!VALID_DIRECTIONS.has(upper)) {
    throw new GuideCliUsageError(`Invalid --direction "${raw}". Expected RIGHT or DOWN.`);
  }
  return upper;
};

/**
 * Compiles a raw D2, LikeC4, or JSON model string into layout coordinates and single-file HTML.
 */
export const compileGuideModel = async (
  rawText,
  { format = 'auto', filePath = '', engine = 'auto', elkModule = null, direction, lang } = {},
) => {
  if (!VALID_FORMATS.has(format)) {
    throw new GuideCliUsageError(`Invalid --format "${format}". Expected auto, d2, likec4, or json.`);
  }
  if (!VALID_ENGINES.has(engine)) {
    throw new GuideCliUsageError(`Invalid --engine "${engine}". Expected auto, builtin, or elk.`);
  }
  const normalizedDir = normalizeDirection(direction);
  if (lang !== undefined && !VALID_LANG_RE.test(String(lang).trim())) {
    throw new GuideCliUsageError(`Invalid --lang "${lang}". Expected a BCP-47 language tag (e.g. en, ru, en-US).`);
  }

  const model = parseModel(rawText, { format, filePath });
  const effectiveLang = lang ? String(lang).trim().toLowerCase() : model.lang || 'en';
  const layout = await layoutModel(model, { engine, direction: normalizedDir, elkModule });
  const scenarios = synthesizeScenarios(model, layout);
  const html = renderGuideHtml(model, layout, { lang: effectiveLang });

  return {
    model,
    layout,
    html,
    jsonReport: {
      title: model.title,
      lang: effectiveLang,
      engineUsed: layout.engineUsed,
      direction: layout.direction,
      width: layout.width,
      height: layout.height,
      groups: layout.groups,
      nodes: layout.nodes,
      edges: layout.edges,
      scenarios,
    },
  };
};

/**
 * Reads an input model file, compiles it, and writes optional --out HTML and --emit-json files.
 */
export const compileGuideFile = async (options) => {
  if (!options?.input) {
    throw new GuideCliUsageError('Missing required --input <path> argument.');
  }
  const inputPath = path.resolve(options.input);
  let stat;
  try {
    stat = fs.statSync(inputPath);
  } catch {
    throw new GuideCliUsageError(`Input model file not found: "${inputPath}".`);
  }
  if (!stat.isFile()) {
    throw new GuideCliUsageError(`Input model path is not a file: "${inputPath}".`);
  }
  if (stat.size > MAX_INPUT_BYTES) {
    throw new LayoutModelError(`Model input exceeds ${MAX_INPUT_BYTES} byte limit (${stat.size} bytes).`);
  }
  const rawText = fs.readFileSync(inputPath, 'utf8');
  const result = await compileGuideModel(rawText, {
    format: options.format ?? 'auto',
    filePath: inputPath,
    engine: options.engine ?? 'auto',
    elkModule: options.elkModule ?? null,
    direction: options.direction,
    lang: options.lang,
  });

  if (options.out) {
    const outPath = path.resolve(options.out);
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, result.html, 'utf8');
  }
  if (options.emitJson) {
    const jsonPath = path.resolve(options.emitJson);
    fs.mkdirSync(path.dirname(jsonPath), { recursive: true });
    fs.writeFileSync(jsonPath, `${JSON.stringify(result.jsonReport, null, 2)}\n`, 'utf8');
  }
  return result;
};

const runCli = async () => {
  const { values } = parseArgs({ options: CLI_OPTIONS, strict: true });
  if (values.help) {
    console.log(HELP_TEXT);
    return 0;
  }
  const result = await compileGuideFile({
    input: values.input,
    format: values.format,
    engine: values.engine,
    elkModule: values['elk-module'] ?? null,
    direction: values.direction,
    lang: values.lang,
    out: values.out,
    emitJson: values['emit-json'],
  });
  if (!values.out && !values['emit-json']) {
    process.stdout.write(result.html);
  }
  return 0;
};

const isMainEntry = () => {
  if (!process.argv[1]) return false;
  try {
    return fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
  }
};

if (isMainEntry()) {
  runCli()
    .then((code) => {
      process.exitCode = code;
    })
    .catch((err) => {
      const known =
        err instanceof GuideCliUsageError ||
        err instanceof LayoutModelError ||
        err instanceof LayoutEngineError ||
        err?.code === 'ERR_PARSE_ARGS_UNKNOWN_OPTION' ||
        err?.code === 'ERR_PARSE_ARGS_INVALID_OPTION_VALUE';
      console.error(known ? `[${err.code ?? 'CLI_ERROR'}] ${err.message}` : err.stack ?? String(err));
      process.exitCode = 2;
    });
}
