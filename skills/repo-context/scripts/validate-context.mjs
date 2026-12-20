#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { loadValidatorConfig } from './lib/config-loader.mjs';
import { CliUsageError, ContextConfigError } from './lib/errors.mjs';
import { CHANGE_RULES } from './lib/rules-changes.mjs';
import { DRIFT_RULES } from './lib/rules-drift.mjs';
import { INTEGRITY_RULES } from './lib/rules-integrity.mjs';
import { PLAN_RULES } from './lib/rules-plan.mjs';
import { STRUCTURAL_RULES } from './lib/rules-structural.mjs';
import { discoverWorkspaceRepos, scanRepository } from './lib/scanner.mjs';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_CONFIG_PATH = path.resolve(SCRIPT_DIR, '../config/validator-rules.json');
const ALL_RULES = [...STRUCTURAL_RULES, ...INTEGRITY_RULES, ...CHANGE_RULES, ...PLAN_RULES, ...DRIFT_RULES];
const VALID_MODES = new Set(['init', 'active']);

const CLI_OPTIONS = {
  repo: { type: 'string' },
  workspace: { type: 'string' },
  mode: { type: 'string', default: 'active' },
  config: { type: 'string' },
  'no-git-drift': { type: 'boolean', default: false },
  strict: { type: 'boolean', default: false },
  json: { type: 'boolean', default: false },
  help: { type: 'boolean', short: 'h', default: false },
};

const HELP_TEXT = [
  'Usage: validate-context.mjs [--repo <path> | --workspace <path>] [--mode init|active] [--config <path>] [--no-git-drift] [--strict] [--json]',
  '',
  'Options:',
  '  --repo <path>       Validate a single repository (defaults to cwd if --workspace is omitted)',
  '  --workspace <path>  Audit all repositories inside a parent directory',
  '  --mode <mode>       "init" (allows draft index with code) or "active" (default)',
  '  --config <path>     Path to validator-rules.json',
  '  --no-git-drift      Skip CTX-017 git-aware semantic drift checks',
  '  --strict            Treat warnings as non-zero exit failures',
  '  --json              Emit machine-readable JSON report',
  '  -h, --help          Show this help text',
].join('\n');

const buildContext = (snapshot, config, mode, noGitDrift) => ({
  snapshot,
  config,
  mode,
  noGitDrift: Boolean(noGitDrift),
  indexDoc: snapshot.activeDocs.find((d) => d.relPath === config.indexDocRelPath) ?? null,
  guardrailsDoc: snapshot.activeDocs.find((d) => d.relPath === config.guardrailsDocRelPath) ?? null,
  openQuestionsDoc: snapshot.activeDocs.find((d) => d.relPath === config.openQuestionsDocRelPath) ?? null,
  linkCheckDocs: [...(snapshot.rootAgentsDoc ? [snapshot.rootAgentsDoc] : []), ...snapshot.activeDocs],
});

/**
 * Validates a single repository and returns structured summary + issues.
 * @param {string} repoRoot
 * @param {{ mode?: string, configPath?: string, config?: Record<string, any>, noGitDrift?: boolean }} [options]
 */
export const validateRepo = (repoRoot, options = {}) => {
  const mode = options.mode ?? 'active';
  if (!VALID_MODES.has(mode)) {
    throw new CliUsageError(`Invalid --mode "${mode}". Expected "init" or "active".`);
  }
  const config = options.config ?? loadValidatorConfig(options.configPath ?? DEFAULT_CONFIG_PATH);
  const snapshot = scanRepository(repoRoot, config);
  const ctx = buildContext(snapshot, config, mode, options.noGitDrift);
  const issues = ALL_RULES.filter((rule) => rule.canHandle(ctx)).flatMap((rule) => rule.evaluate(ctx));
  const errors = issues.filter((i) => i.severity === 'error').length;
  const warnings = issues.filter((i) => i.severity === 'warn').length;
  return {
    repo: snapshot.repoName,
    repoRoot: snapshot.repoRoot,
    hasContextDir: snapshot.hasContextDir,
    hasCode: snapshot.hasCode,
    hasOpenspecDir: snapshot.hasOpenspecDir,
    activeDocsCount: snapshot.activeDocs.length,
    totalActiveCanonicalBytes: snapshot.totalActiveCanonicalBytes,
    errors,
    warnings,
    issues,
  };
};

/**
 * Validates every discovered repository inside a workspace folder.
 * @param {string} workspaceRoot
 * @param {{ mode?: string, configPath?: string, noGitDrift?: boolean }} [options]
 */
export const validateWorkspace = (workspaceRoot, options = {}) => {
  const config = loadValidatorConfig(options.configPath ?? DEFAULT_CONFIG_PATH);
  const repoPaths = discoverWorkspaceRepos(workspaceRoot);
  const repos = repoPaths.map((repoPath) =>
    validateRepo(repoPath, { ...options, config, noGitDrift: Boolean(options.noGitDrift) }),
  );
  return {
    workspaceRoot: path.resolve(workspaceRoot),
    repoCount: repos.length,
    totalErrors: repos.reduce((sum, r) => sum + r.errors, 0),
    totalWarnings: repos.reduce((sum, r) => sum + r.warnings, 0),
    repos,
  };
};

const formatTextReport = (report) => {
  const repos = 'repos' in report ? report.repos : [report];
  return repos
    .map((r) => {
      const header = `=== ${r.repo} (errors=${r.errors}, warnings=${r.warnings}, docs=${r.activeDocsCount}, bytes=${r.totalActiveCanonicalBytes}) ===`;
      const lines = r.issues.map((i) => `  [${i.severity.toUpperCase()}] ${i.ruleId} ${i.file}: ${i.message}`);
      return [header, ...lines].join('\n');
    })
    .join('\n\n');
};

const FORMATTERS = {
  json: (report) => JSON.stringify(report, null, 2),
  text: formatTextReport,
};

const parseCliArgs = (argv) => {
  try {
    return parseArgs({ args: argv, options: CLI_OPTIONS, strict: true }).values;
  } catch (err) {
    throw new CliUsageError(err.message);
  }
};

const runCli = (argv) => {
  const values = parseCliArgs(argv);
  if (values.help) {
    process.stdout.write(`${HELP_TEXT}\n`);
    return 0;
  }
  if (values.repo && values.workspace) {
    throw new CliUsageError('Pass either --repo or --workspace, not both.');
  }
  const target = values.workspace ?? values.repo ?? process.cwd();
  if (!fs.existsSync(target)) {
    throw new CliUsageError(`Target path does not exist: ${target}`);
  }
  const options = {
    mode: values.mode,
    configPath: values.config ?? DEFAULT_CONFIG_PATH,
    noGitDrift: values['no-git-drift'],
  };
  const report = values.workspace ? validateWorkspace(target, options) : validateRepo(target, options);
  process.stdout.write(`${FORMATTERS[values.json ? 'json' : 'text'](report)}\n`);
  const errors = 'totalErrors' in report ? report.totalErrors : report.errors;
  const warnings = 'totalWarnings' in report ? report.totalWarnings : report.warnings;
  return errors > 0 || (values.strict && warnings > 0) ? 1 : 0;
};

const isMainEntry = () => {
  if (!process.argv[1]) {
    return false;
  }
  try {
    return fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
  }
};

if (isMainEntry()) {
  try {
    process.exitCode = runCli(process.argv.slice(2));
  } catch (err) {
    const isKnown = err instanceof ContextConfigError || err instanceof CliUsageError;
    process.stderr.write(`${err.name}: ${err.message}\n`);
    process.exitCode = isKnown ? err.exitCode : 2;
  }
}
