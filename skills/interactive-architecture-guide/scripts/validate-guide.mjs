#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { loadValidatorConfig } from './lib/config-loader.mjs';
import { GuideCliUsageError, GuideConfigError } from './lib/errors.mjs';
import { scanGuide } from './lib/parser.mjs';
import { GUIDE_RULES } from './lib/rules.mjs';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_CONFIG_PATH = path.resolve(SCRIPT_DIR, '../config/validator-rules.json');
const VALID_MODES = new Set(['auto', 'single-file', 'multi-file']);

const CLI_OPTIONS = {
  entry: { type: 'string' },
  lang: { type: 'string' },
  mode: { type: 'string', default: 'auto' },
  repo: { type: 'string' },
  config: { type: 'string' },
  strict: { type: 'boolean', default: false },
  json: { type: 'boolean', default: false },
  help: { type: 'boolean', short: 'h', default: false },
};

const HELP_TEXT = [
  'Usage: validate-guide.mjs --entry <path/to/index.html> [--lang <bcp47>] [--mode auto|single-file|multi-file] [--repo <dir>] [--strict] [--json]',
  '',
  'Options:',
  '  --entry <path>   Path to the guide entrypoint HTML file (required)',
  '  --lang <bcp47>   Expected guide language (defaults to config defaultLang = "en")',
  '  --mode <mode>    Delivery mode: auto (default), single-file, or multi-file',
  '  --repo <dir>     Optional repository root to verify all cited code paths exist',
  '  --config <path>  Optional path to validator-rules.json',
  '  --strict         Treat warnings as non-zero exit failures',
  '  --json           Emit machine-readable JSON report',
  '  -h, --help       Show this help text',
].join('\n');

/**
 * Validates an interactive architecture guide and returns structured summary + issues.
 * @param {string} entryPath
 * @param {{ lang?: string, mode?: 'auto'|'single-file'|'multi-file', repo?: string, configPath?: string, config?: Record<string, any> }} [options]
 */
export const validateGuide = (entryPath, options = {}) => {
  if (!entryPath) {
    throw new GuideCliUsageError('Missing required --entry <path/to/index.html> argument.');
  }
  const mode = options.mode ?? 'auto';
  if (!VALID_MODES.has(mode)) {
    throw new GuideCliUsageError(`Invalid --mode "${mode}". Expected auto, single-file, or multi-file.`);
  }
  const config = options.config ?? loadValidatorConfig(options.configPath ?? DEFAULT_CONFIG_PATH);
  const expectedLang = options.lang ?? config.defaultLang;
  const snapshot = scanGuide(entryPath, mode);
  const missingEntryIssues = snapshot.exists
    ? []
    : [{ id: 'GDE-001', severity: 'error', message: `Guide entrypoint not found: "${snapshot.resolvedEntry}".` }];
  const ctx = {
    snapshot,
    config,
    expectedLang,
    repoRoot: options.repo ? path.resolve(options.repo) : null,
  };
  const issues = [
    ...missingEntryIssues,
    ...GUIDE_RULES.filter((rule) => rule.canHandle(ctx)).flatMap((rule) => rule.evaluate(ctx)),
  ];
  return {
    entry: snapshot.resolvedEntry,
    mode: snapshot.mode,
    expectedLang,
    actualLang: snapshot.htmlLang ?? null,
    bytes: snapshot.bytes ?? 0,
    errors: issues.filter((i) => i.severity === 'error').length,
    warnings: issues.filter((i) => i.severity === 'warn').length,
    issues,
  };
};

const formatHuman = (report) => {
  const header = `Guide: ${report.entry} | mode=${report.mode} | lang=${report.actualLang ?? 'missing'} (expected ${report.expectedLang}) | ${report.bytes}B | errors=${report.errors} warnings=${report.warnings}`;
  const lines = report.issues.map((i) => `  [${i.severity.toUpperCase()}] ${i.id}: ${i.message}`);
  return [header, ...lines].join('\n');
};

const runCli = () => {
  const { values } = parseArgs({ options: CLI_OPTIONS, strict: true });
  if (values.help) {
    console.log(HELP_TEXT);
    return 0;
  }
  const report = validateGuide(values.entry, {
    lang: values.lang,
    mode: values.mode,
    repo: values.repo,
    configPath: values.config,
  });
  console.log(values.json ? JSON.stringify(report, null, 2) : formatHuman(report));
  const failed = report.errors > 0 || (values.strict && report.warnings > 0);
  return failed ? 1 : 0;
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
  try {
    process.exitCode = runCli();
  } catch (err) {
    const known = err instanceof GuideCliUsageError || err instanceof GuideConfigError;
    console.error(known ? `[${err.code}] ${err.message}` : err.stack ?? String(err));
    process.exitCode = 2;
  }
}
