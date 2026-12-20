import fs from 'node:fs';
import { GuideConfigError } from './errors.mjs';

const isValidFieldAliases = (value) => {
  if (value === undefined) return true;
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  return Object.values(value).every(
    (aliases) => Array.isArray(aliases) && aliases.every((alias) => typeof alias === 'string' && alias.length > 0),
  );
};

const REQUIRED_FIELDS = [
  ['defaultLang', (v) => typeof v === 'string' && v.length >= 2],
  ['maxSingleFileBytes', (v) => typeof v === 'number' && v > 0],
  ['maxSingleFileSteps', (v) => typeof v === 'number' && v > 0],
  ['minSvgFontSize', (v) => typeof v === 'number' && v >= 10],
  ['requiredStepFields', (v) => Array.isArray(v) && v.length > 0],
  ['fieldAliases', isValidFieldAliases],
  ['forbiddenExperimentalPatterns', (v) => Array.isArray(v)],
  ['npxServerCommand', (v) => typeof v === 'string' && v.length > 0],
];

/**
 * Loads and validates external validator configuration; fails closed on error.
 * @param {string} configPath
 */
export const loadValidatorConfig = (configPath) => {
  if (!fs.existsSync(configPath)) {
    throw new GuideConfigError(`Validator config not found at "${configPath}".`);
  }
  let parsed;
  try {
    parsed = JSON.parse(fs.readFileSync(configPath, 'utf8'));
  } catch (err) {
    throw new GuideConfigError(`Invalid JSON in validator config "${configPath}": ${err.message}`);
  }
  const invalid = REQUIRED_FIELDS.filter(([key, check]) => !check(parsed[key])).map(([key]) => key);
  if (invalid.length > 0) {
    throw new GuideConfigError(`Validator config missing/invalid keys: ${invalid.join(', ')}`);
  }
  return Object.freeze(parsed);
};
