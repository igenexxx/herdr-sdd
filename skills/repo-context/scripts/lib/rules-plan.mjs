import fs from 'node:fs';
import path from 'node:path';
import { globsOverlap } from './glob-overlap.mjs';
import { makeIssue } from './issue.mjs';

const UNIT_ID_RE = /^[a-z][a-z0-9_-]{0,31}$/;
const MACHINE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const REMOTE_CWD_RE = /^(?:~\/|[A-Za-z0-9_])[A-Za-z0-9_./-]{0,255}$/;
const BOOLEAN_ROOT_FIELDS = ['allowTestSkips', 'allowLintSuppressions', 'allowTestDeletions'];
const INT_ROOT_RANGES = [
  ['maxLiveWorkers', 1, 32],
  ['maxGlobalAgents', 1, 64],
  ['minAvailableMemMb', 128, 65536],
  ['reapMergedAfterSec', 10, 3600],
];

const isNonEmptyStr = (v) => typeof v === 'string' && v.trim().length > 0;
const isPositiveNum = (v) => typeof v === 'number' && Number.isFinite(v) && v > 0;
const isIntInRange = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
const isStrArray = (v) => Array.isArray(v) && v.every(isNonEmptyStr);
const isNonEmptyStrArray = (v) => Array.isArray(v) && v.length > 0 && v.every(isNonEmptyStr);
const isStringMap = (v) => Boolean(v) && typeof v === 'object' && !Array.isArray(v) && Object.values(v).every(isNonEmptyStr);
const isValidMachine = (v) => typeof v === 'string' && MACHINE_RE.test(v) && !v.includes('..');
const hasHomeDotdir = (v) => {
  const rel = v.startsWith('~/') ? v.slice(2).split('/').filter((p) => p.length > 0 && p !== '.') : [];
  return rel.length > 0 && rel[0].startsWith('.');
};
const isValidRemoteCwd = (v) =>
  typeof v === 'string' &&
  v.length <= 257 &&
  REMOTE_CWD_RE.test(v) &&
  !v.split('/').some((part) => part === '..') &&
  !hasHomeDotdir(v);

const readPlanJson = (absPath) => {
  try {
    const raw = fs.readFileSync(absPath, 'utf8');
    return { ok: true, raw, data: JSON.parse(raw) };
  } catch (err) {
    return { ok: false, error: err.message };
  }
};

const extractExpectedSlug = (relPath, changesSubdir, planFileName) => {
  const prefix = `${changesSubdir}/`;
  const suffix = `/${planFileName}`;
  return relPath.slice(prefix.length, relPath.length - suffix.length);
};

const canReach = (adj, start, target, visited = new Set()) =>
  (adj[start] ?? []).some(
    (next) => next === target || (!visited.has(next) && canReach(adj, next, target, new Set([...visited, next]))),
  );

const validateRootFields = (ctx, plan, expectedSlug) => [
  ...(plan.schemaVersion !== '1.0' ? ['plan.json must declare "schemaVersion": "1.0"'] : []),
  ...(plan.changeSlug !== expectedSlug
    ? [`plan.json changeSlug "${plan.changeSlug ?? ''}" must match folder "${expectedSlug}"`]
    : []),
  ...(!ctx.config.validPlanTiers.includes(plan.tier)
    ? [`Invalid plan tier "${plan.tier ?? ''}" (expected ${ctx.config.validPlanTiers.join('|')})`]
    : []),
  ...(!isNonEmptyStr(plan.baseBranch) ? ['plan.json must declare non-empty "baseBranch"'] : []),
  ...(!isNonEmptyStrArray(plan.immutablePaths) ? ['plan.json must declare non-empty "immutablePaths" string[]'] : []),
  ...(!Array.isArray(plan.units) || plan.units.length === 0 ? ['plan.json must declare non-empty "units" array'] : []),
  ...(plan.defaultKind !== undefined && !isNonEmptyStr(plan.defaultKind) ? ['plan.json "defaultKind" must be a non-empty string'] : []),
  ...(plan.budgetUsd !== undefined && !isPositiveNum(plan.budgetUsd) ? ['plan.json "budgetUsd" must be a finite number > 0'] : []),
  ...(plan.fallbackKinds !== undefined && !isNonEmptyStrArray(plan.fallbackKinds)
    ? ['plan.json "fallbackKinds" must be a non-empty string[]']
    : []),
  ...(plan.vcsMode !== undefined && !ctx.config.validVcsModes.includes(plan.vcsMode)
    ? [`Invalid plan vcsMode "${plan.vcsMode}" (expected ${ctx.config.validVcsModes.join('|')})`]
    : []),
  ...BOOLEAN_ROOT_FIELDS.filter((key) => plan[key] !== undefined && typeof plan[key] !== 'boolean').map(
    (key) => `plan.json "${key}" must be a boolean`,
  ),
  ...INT_ROOT_RANGES.filter(([key, lo, hi]) => plan[key] !== undefined && !isIntInRange(plan[key], lo, hi)).map(
    ([key, lo, hi]) => `plan.json "${key}" must be an integer in [${lo}, ${hi}]`,
  ),
  ...(plan.workerMcpProfile !== undefined && !ctx.config.validWorkerMcpProfiles.includes(plan.workerMcpProfile)
    ? [`Invalid plan workerMcpProfile "${plan.workerMcpProfile}" (expected ${ctx.config.validWorkerMcpProfiles.join('|')})`]
    : []),
];

const validateSingleUnit = (ctx, unit, index) => {
  if (!unit || typeof unit !== 'object' || Array.isArray(unit)) {
    return [`units[${index}] must be an object`];
  }
  const label = isNonEmptyStr(unit.id) ? `unit "${unit.id}"` : `units[${index}]`;
  const missingRoutes = isStrArray(unit.readRoute)
    ? unit.readRoute
        .filter((rel) => !fs.existsSync(path.resolve(ctx.snapshot.repoRoot, rel)))
        .map((rel) => `${label} readRoute target "${rel}" does not exist`)
    : [];
  return [
    ...(!isNonEmptyStr(unit.id) || !UNIT_ID_RE.test(unit.id)
      ? [`${label} has invalid id (expected /^[a-z][a-z0-9_-]{0,31}$/)`]
      : []),
    ...(!isNonEmptyStr(unit.title) ? [`${label} missing non-empty "title"`] : []),
    ...(!isNonEmptyStr(unit.role) ? [`${label} missing non-empty "role"`] : []),
    ...(!ctx.config.validUnitModes.includes(unit.mode)
      ? [`${label} invalid mode "${unit.mode ?? ''}" (expected ${ctx.config.validUnitModes.join('|')})`]
      : []),
    ...(!isStrArray(unit.dependsOn) ? [`${label} "dependsOn" must be a string[]`] : []),
    ...(!isNonEmptyStrArray(unit.readRoute) ? [`${label} must declare non-empty "readRoute" string[]`] : []),
    ...missingRoutes,
    ...(unit.mode === 'write' && !isNonEmptyStrArray(unit.ownedPaths)
      ? [`write ${label} must declare non-empty "ownedPaths" string[]`]
      : []),
    ...(unit.mode === 'write' && !isNonEmptyStrArray(unit.verifyCmds)
      ? [`write ${label} must declare non-empty "verifyCmds" string[]`]
      : []),
    ...(unit.kind !== undefined && !isNonEmptyStr(unit.kind) ? [`${label} "kind" must be a non-empty string`] : []),
    ...(unit.model !== undefined && !isNonEmptyStr(unit.model) ? [`${label} "model" must be a non-empty string`] : []),
    ...(unit.modelTier !== undefined && !ctx.config.validModelTiers.includes(unit.modelTier)
      ? [`${label} invalid modelTier "${unit.modelTier}" (expected ${ctx.config.validModelTiers.join('|')})`]
      : []),
    ...(unit.effort !== undefined && !ctx.config.validEffortLevels.includes(unit.effort)
      ? [`${label} invalid effort "${unit.effort}" (expected ${ctx.config.validEffortLevels.join('|')})`]
      : []),
    ...(unit.subagentPolicy !== undefined && !isStringMap(unit.subagentPolicy)
      ? [`${label} "subagentPolicy" must be a map of non-empty strings`]
      : []),
    ...(unit.allowImmutableEdits !== undefined && typeof unit.allowImmutableEdits !== 'boolean'
      ? [`${label} "allowImmutableEdits" must be a boolean`]
      : []),
    ...(unit.budgetUsd !== undefined && !isPositiveNum(unit.budgetUsd)
      ? [`${label} "budgetUsd" must be a finite number > 0`]
      : []),
    ...(unit.fallbackKinds !== undefined && !isNonEmptyStrArray(unit.fallbackKinds)
      ? [`${label} "fallbackKinds" must be a non-empty string[]`]
      : []),
    ...(unit.machine !== undefined && !isValidMachine(unit.machine)
      ? [`${label} "machine" must match /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/ without ".."`]
      : []),
    ...(unit.remoteCwd !== undefined && !isValidRemoteCwd(unit.remoteCwd)
      ? [`${label} "remoteCwd" must be a safe ~/ or relative path without ".." or dot-config prefixes`]
      : []),
    ...(unit.workerMcpProfile !== undefined && !ctx.config.validWorkerMcpProfiles.includes(unit.workerMcpProfile)
      ? [`${label} invalid workerMcpProfile "${unit.workerMcpProfile}" (expected ${ctx.config.validWorkerMcpProfiles.join('|')})`]
      : []),
    ...(unit.slotWeight !== undefined && !isIntInRange(unit.slotWeight, 1, 4)
      ? [`${label} "slotWeight" must be an integer in [1, 4]`]
      : []),
  ];
};

const validateDagAndOwnership = (units) => {
  const validUnits = units.filter((u) => u && typeof u === 'object' && isNonEmptyStr(u.id));
  const idCounts = validUnits.reduce((acc, u) => ({ ...acc, [u.id]: (acc[u.id] ?? 0) + 1 }), {});
  const dupIssues = Object.entries(idCounts)
    .filter(([, count]) => count > 1)
    .map(([id]) => `Duplicate unit id "${id}" in plan.json`);

  const idSet = new Set(Object.keys(idCounts));
  const unknownDepIssues = validUnits.flatMap((u) =>
    (Array.isArray(u.dependsOn) ? u.dependsOn : [])
      .filter((dep) => !idSet.has(dep))
      .map((dep) => `unit "${u.id}" dependsOn unknown unit "${dep}"`),
  );

  const adj = Object.fromEntries(
    validUnits.map((u) => [u.id, (Array.isArray(u.dependsOn) ? u.dependsOn : []).filter((d) => idSet.has(d))]),
  );
  const cyclicIds = validUnits.filter((u) => canReach(adj, u.id, u.id)).map((u) => u.id);
  const cycleIssues = cyclicIds.length > 0 ? [`Dependency cycle detected involving unit(s): ${cyclicIds.join(', ')}`] : [];

  const writeUnits = validUnits.filter((u) => u.mode === 'write' && isNonEmptyStrArray(u.ownedPaths));
  const overlapIssues =
    cyclicIds.length > 0
      ? []
      : writeUnits.flatMap((uA, idxA) =>
          writeUnits.slice(idxA + 1).flatMap((uB) => {
            const ordered = canReach(adj, uA.id, uB.id) || canReach(adj, uB.id, uA.id);
            if (ordered) {
              return [];
            }
            const collisions = uA.ownedPaths.flatMap((pA) =>
              uB.ownedPaths
                .filter((pB) => globsOverlap(pA, pB))
                .map((pB) => `Concurrent write units "${uA.id}" and "${uB.id}" have overlapping ownedPaths ("${pA}" vs "${pB}"). Add a dependsOn edge or narrow ownedPaths.`),
            );
            return collisions.slice(0, 1);
          }),
        );

  return [...dupIssues, ...unknownDepIssues, ...cycleIssues, ...overlapIssues];
};

const evaluatePlanAsset = (ctx, asset) => {
  const loaded = readPlanJson(asset.absPath);
  if (!loaded.ok) {
    return [makeIssue(ctx, 'CTX-016', asset.displayPath, `Invalid JSON in plan.json: ${loaded.error}`, 'error')];
  }
  const { raw, data: plan } = loaded;
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) {
    return [makeIssue(ctx, 'CTX-016', asset.displayPath, 'plan.json root must be a JSON object', 'error')];
  }
  const expectedSlug = extractExpectedSlug(asset.relPath, ctx.config.changesSubdir, ctx.config.planFileName);
  const localPathHits = Array.from(
    new Set(
      ctx.config.localPathPatterns
        .map((pat) => new RegExp(pat, 'g'))
        .flatMap((re) => Array.from(raw.matchAll(re)).map((m) => m[0])),
    ),
  ).map((hit) => `Hardcoded machine-local path "${hit}" found in plan.json`);

  const units = Array.isArray(plan.units) ? plan.units : [];
  const messages = [
    ...localPathHits,
    ...validateRootFields(ctx, plan, expectedSlug),
    ...units.flatMap((u, idx) => validateSingleUnit(ctx, u, idx)),
    ...validateDagAndOwnership(units),
  ];
  return messages.map((msg) => makeIssue(ctx, 'CTX-016', asset.displayPath, msg, 'error'));
};

const ctx016 = {
  id: 'CTX-016',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    const prefix = `${ctx.config.changesSubdir}/`;
    const suffix = `/${ctx.config.planFileName}`;
    return ctx.snapshot.activeAssets
      .filter((asset) => asset.relPath.startsWith(prefix) && asset.relPath.endsWith(suffix))
      .flatMap((asset) => evaluatePlanAsset(ctx, asset));
  },
};

export const PLAN_RULES = [ctx016];
