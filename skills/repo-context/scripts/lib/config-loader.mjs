import fs from 'node:fs';
import { ContextConfigError } from './errors.mjs';

const isNonEmptyString = (val) => typeof val === 'string' && val.trim().length > 0;
const isStringArray = (val) => Array.isArray(val) && val.length > 0 && val.every(isNonEmptyString);
const isOptionalStringArray = (val) => val === undefined || (Array.isArray(val) && val.every(isNonEmptyString));
const isPlainObject = (val) => Boolean(val) && typeof val === 'object' && !Array.isArray(val);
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
  'validVcsModes',
  'validPlanTiers',
  'validUnitModes',
  'validModelTiers',
  'validEffortLevels',
  'validWorkerMcpProfiles',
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

const DRIFT_FIELDS = ['minChangedCodeRefsForWarn', 'maxDiffLinesBeforeWarn'];

const validateExternalBackends = (backends) => {
  if (!isPlainObject(backends) || Object.keys(backends).length === 0) {
    return ['missing/invalid object "externalChangeBackends"'];
  }
  return Object.entries(backends).flatMap(([name, spec]) => {
    if (!isNonEmptyString(name) || !isPlainObject(spec)) {
      return [`invalid externalChangeBackends entry "${name}"`];
    }
    return [
      ...(!isNonEmptyString(spec.rootDir) ? [`invalid string "externalChangeBackends.${name}.rootDir"`] : []),
      ...(!isStringArray(spec.activeDirs) ? [`invalid string[] "externalChangeBackends.${name}.activeDirs"`] : []),
      ...(!isOptionalStringArray(spec.activeJsonlFiles)
        ? [`invalid string[] "externalChangeBackends.${name}.activeJsonlFiles"`]
        : []),
    ];
  });
};

const collectValidationFailures = (cfg) => [
  ...STRING_FIELDS.filter((k) => !isNonEmptyString(cfg[k])).map((k) => `missing/invalid string "${k}"`),
  ...ARRAY_FIELDS.filter((k) => !isStringArray(cfg[k])).map((k) => `missing/invalid string[] "${k}"`),
  ...validateExternalBackends(cfg.externalChangeBackends),
  ...(!isPlainObject(cfg.budgets)
    ? ['missing object "budgets"']
    : BUDGET_FIELDS.filter((k) => !isPositiveInt(cfg.budgets[k])).map((k) => `invalid integer "budgets.${k}"`)),
  ...(!isPlainObject(cfg.drift)
    ? ['missing object "drift"']
    : DRIFT_FIELDS.filter((k) => !isPositiveInt(cfg.drift[k])).map((k) => `invalid integer "drift.${k}"`)),
  ...(!Array.isArray(cfg.requiredGuardrailPatterns) ||
  cfg.requiredGuardrailPatterns.some((item) => !item || !isNonEmptyString(item.slug) || !isNonEmptyString(item.pattern))
    ? ['invalid array "requiredGuardrailPatterns"']
    : []),
  ...(!isPlainObject(cfg.severities) ||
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
