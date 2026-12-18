import fs from 'node:fs';
import { ContextConfigError } from './errors.mjs';

const isNonEmptyString = (val) => typeof val === 'string' && val.trim().length > 0;
const isStringArray = (val) => Array.isArray(val) && val.length > 0 && val.every(isNonEmptyString);
const isPositiveInt = (val) => Number.isInteger(val) && val > 0;

const STRING_FIELDS = [
  'extraContextDirPattern',
  'archiveSubdir',
  'changesSubdir',
  'changesArchiveSubdir',
  'openspecDir',
  'planFileName',
  'guardrailsDocRelPath',
  'openQuestionsDocRelPath',
  'indexDocRelPath',
  'rootAgentsFile',
  'datePattern',
  'deltaSectionPattern',
];

const ARRAY_FIELDS = [
  'codeDirectoryNames',
  'validKinds',
  'validStatuses',
  'validDesignBackends',
  'validChangeBackends',
  'validPlanTiers',
  'validUnitModes',
  'validModelTiers',
  'validEffortLevels',
  'requiredFrontmatterFields',
  'localPathPatterns',
  'zombiePlanningPhrases',
  'forbiddenBinaryExtensions',
  'allowedDiagramExtensions',
];

const BUDGET_FIELDS = [
  'maxLinesWarn',
  'maxLinesError',
  'maxTotalCanonicalMarkdownBytes',
  'maxNonMarkdownBytes',
  'maxSvgBytes',
];

const collectValidationFailures = (cfg) => [
  ...STRING_FIELDS.filter((k) => !isNonEmptyString(cfg[k])).map((k) => `missing/invalid string "${k}"`),
  ...ARRAY_FIELDS.filter((k) => !isStringArray(cfg[k])).map((k) => `missing/invalid string[] "${k}"`),
  ...(!cfg.budgets || typeof cfg.budgets !== 'object'
    ? ['missing object "budgets"']
    : BUDGET_FIELDS.filter((k) => !isPositiveInt(cfg.budgets[k])).map((k) => `invalid integer "budgets.${k}"`)),
  ...(!Array.isArray(cfg.requiredGuardrailPatterns) ||
  cfg.requiredGuardrailPatterns.some((item) => !item || !isNonEmptyString(item.slug) || !isNonEmptyString(item.pattern))
    ? ['invalid array "requiredGuardrailPatterns"']
    : []),
  ...(!cfg.severities ||
  typeof cfg.severities !== 'object' ||
  Object.values(cfg.severities).some((v) => v !== 'error' && v !== 'warn')
    ? ['invalid map "severities"']
    : []),
];

/**
 * Loads and strictly validates external validator rules JSON (fail-closed).
 * @param {string} configPath
 * @returns {Record<string, unknown>}
 */
export const loadValidatorConfig = (configPath) => {
  if (!isNonEmptyString(configPath) || !fs.existsSync(configPath)) {
    throw new ContextConfigError('Validator config file not found', configPath);
  }
  const parsed = readJsonStrict(configPath);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new ContextConfigError('Validator config must be a JSON object', configPath);
  }
  const failures = collectValidationFailures(parsed);
  if (failures.length > 0) {
    throw new ContextConfigError('Validator config schema violation', failures.join('; '));
  }
  return parsed;
};

const readJsonStrict = (configPath) => {
  try {
    return JSON.parse(fs.readFileSync(configPath, 'utf8'));
  } catch (err) {
    throw new ContextConfigError('Failed to parse validator config JSON', err.message);
  }
};
