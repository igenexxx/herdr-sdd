import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { loadValidatorConfig } from './lib/config-loader.mjs';
import { ContextConfigError } from './lib/errors.mjs';
import { parseMarkdownDocument } from './lib/frontmatter.mjs';
import { globsOverlap } from './lib/glob-overlap.mjs';
import { validateRepo } from './validate-context.mjs';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const SKILL_ROOT = path.resolve(SCRIPT_DIR, '..');

const writeFiles = (root, files) => {
  Object.entries(files).forEach(([rel, content]) => {
    const abs = path.join(root, rel);
    fs.mkdirSync(path.dirname(abs), { recursive: true });
    fs.writeFileSync(abs, content, 'utf8');
  });
};

const makeCleanFiles = (status = 'active') => ({
  'AGENTS.md': '# Demo\n\nSee [context/index.md](context/index.md).\n',
  'src/index.ts': 'export const ok = true;\n',
  'context/index.md': [
    '---',
    'id: index',
    'kind: index',
    `status: ${status}`,
    'owns: [context-map]',
    'code_refs: []',
    'updated_at: "2026-12-02"',
    '---',
    '# Demo Index',
    'See [architecture](architecture/guardrails-and-nfr.md).',
  ].join('\n'),
  'context/architecture/guardrails-and-nfr.md': [
    '---',
    'id: architecture/guardrails-and-nfr',
    'kind: canonical',
    `status: ${status}`,
    'owns: [security-guardrails]',
    'code_refs: [src/index.ts]',
    'updated_at: "2026-12-02"',
    '---',
    '# Guardrails',
    '## AuthN / AuthZ & Tenant Isolation',
    '## Data Residency & PII',
    '## Secrets & Blast Radius',
    '## Edge Security (CSP / WAF / SSRF)',
    '## State, DB Partitioning & DLQ',
    '## FinOps Cost Model & Budgets',
  ].join('\n'),
  'context/discussion/open-questions.md': [
    '---',
    'id: discussion/open-questions',
    'kind: canonical',
    `status: ${status}`,
    'owns: [owner-defaults]',
    'updated_at: "2026-12-02"',
    '---',
    '| # | Question | Default |',
    '|---|---|---|',
    '| Q1 | Region? | eu-central-1 |',
    '',
    '| # | Check | Why | If it fails |',
    '|---|---|---|---|',
    '| T1 | CORS | SSE | Proxy via API Gateway |',
  ].join('\n'),
});

const withTempRepo = (t, files, fn) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'repo-ctx-test-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  writeFiles(dir, files);
  return fn(dir);
};

test('clean init and active repositories pass with zero errors and warnings', (t) => {
  withTempRepo(t, makeCleanFiles('draft'), (dir) => {
    const initReport = validateRepo(dir, { mode: 'init' });
    assert.equal(initReport.errors, 0);
    assert.equal(initReport.warnings, 0);
  });
  withTempRepo(t, makeCleanFiles('active'), (dir) => {
    const activeReport = validateRepo(dir, { mode: 'active' });
    assert.equal(activeReport.errors, 0);
    assert.equal(activeReport.warnings, 0);
  });
});

test('CTX-001..CTX-006 detect structural violations', (t) => {
  withTempRepo(
    t,
    {
      ...makeCleanFiles('draft'),
      'context2/index.md': '---\nid: c2\nkind: index\nstatus: active\nupdated_at: "2026-12-02"\n---\n',
      'context/index.md': [
        '---',
        'id: index',
        'kind: index',
        'status: draft',
        'updated_at: "2026-12-02"',
        '---',
        'There is no application code yet. [broken](missing.md) `/Users/alice/work`',
      ].join('\n'),
      'context/no-fm.md': '# No Frontmatter\n',
      'context/architecture/dup.md': [
        '---',
        'id: architecture/dup',
        'kind: canonical',
        'status: active',
        'owns: [security-guardrails]',
        'updated_at: "2026-12-02"',
        '---',
        '# Dup',
      ].join('\n'),
    },
    (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      const codes = new Set(report.issues.map((i) => i.ruleId));
      ['CTX-001', 'CTX-002', 'CTX-003', 'CTX-004', 'CTX-005', 'CTX-006'].forEach((code) => {
        assert.ok(codes.has(code), `Expected ${code} in ${Array.from(codes).join(',')}`);
      });
    },
  );
});

test('CTX-007..CTX-013 detect integrity, bloat, and guardrail violations', (t) => {
  const longText = Array.from({ length: 510 }, (_, idx) => `Line ${idx}`).join('\n');
  const files = makeCleanFiles('active');
  delete files['AGENTS.md'];
  files['context/architecture/guardrails-and-nfr.md'] = [
    '---',
    'id: architecture/guardrails-and-nfr',
    'kind: canonical',
    'status: active',
    'code_refs: [src/missing.ts]',
    'updated_at: "2026-12-01"',
    '---',
    '# Guardrails\nOnly AuthN here.',
    longText,
  ].join('\n');
  files['context/changes/2026-12-02-feat/README.md'] = [
    '---',
    'id: changes/2026-12-02-feat/README',
    'kind: change',
    'status: completed',
    'touches_canonical: [architecture/guardrails-and-nfr]',
    'updated_at: "2026-12-02"',
    '---',
    '# Completed without fold',
  ].join('\n');
  files['context/discussion/open-questions.md'] = [
    '---',
    'id: discussion/open-questions',
    'kind: canonical',
    'status: active',
    'updated_at: "2026-12-02"',
    '---',
    '| # | Question | Default |',
    '|---|---|---|',
    '| Q1 | Region? | TBD |',
  ].join('\n');
  files['context/shot.png'] = 'fake-png';

  withTempRepo(t, files, (dir) => {
    const report = validateRepo(dir, { mode: 'active' });
    const codes = new Set(report.issues.map((i) => i.ruleId));
    ['CTX-007', 'CTX-008', 'CTX-009', 'CTX-010', 'CTX-011', 'CTX-012', 'CTX-013'].forEach((code) => {
      assert.ok(codes.has(code), `Expected ${code} in ${Array.from(codes).join(',')}`);
    });
  });
});

test('design_backend validates allowed backends and rejects unknown values in CTX-002', (t) => {
  ['claude-design', 'google-stitch'].forEach((backend) => {
    const files = makeCleanFiles('active');
    files['context/design/ui-spec.md'] = [
      '---',
      'id: design/ui-spec',
      'kind: canonical',
      'status: active',
      `design_backend: "${backend}"`,
      'owns: [ui-screens]',
      'updated_at: "2026-12-02"',
      '---',
      '# UI Spec',
    ].join('\n');
    withTempRepo(t, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.errors, 0, `Unexpected errors for ${backend}`);
    });
  });

  const invalidFiles = makeCleanFiles('active');
  invalidFiles['context/design/ui-spec.md'] = [
    '---',
    'id: design/ui-spec',
    'kind: canonical',
    'status: active',
    'design_backend: "figma-raw"',
    'owns: [ui-screens]',
    'updated_at: "2026-12-02"',
    '---',
    '# UI Spec',
  ].join('\n');
  withTempRepo(t, invalidFiles, (dir) => {
    const report = validateRepo(dir, { mode: 'active' });
    assert.ok(report.issues.some((i) => i.ruleId === 'CTX-002' && i.message.includes('design_backend')));
  });
});

test('changes/archive/ and completed changes stay out of active canonical budget while preserving CTX-008', (t) => {
  const bigBody = `${'x'.repeat(200)}\n`.repeat(1400); // > 280 KB
  const cleanArchived = makeCleanFiles('active');
  cleanArchived['context/changes/archive/2026-12-01-big/README.md'] = [
    '---',
    'id: changes/2026-12-01-big/README',
    'kind: change',
    'status: completed',
    'touches_canonical: [architecture/guardrails-and-nfr, architecture/old-doc]',
    'code_refs: [src/deleted-long-ago.ts]',
    'updated_at: "2026-12-01"',
    '---',
    '# Archived change with [stale-link](gone.md)',
    bigBody,
  ].join('\n');
  cleanArchived['context/archive/old-doc.md'] = [
    '---',
    'id: architecture/old-doc',
    'kind: archived',
    'status: superseded',
    'updated_at: "2026-12-02"',
    '---',
    '# Superseded canonical doc',
  ].join('\n');

  withTempRepo(t, cleanArchived, (dir) => {
    const report = validateRepo(dir, { mode: 'active' });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.equal(report.warnings, 0, JSON.stringify(report.issues));
    assert.ok(report.totalActiveCanonicalBytes < 10000);
  });

  const unfoldedArchived = makeCleanFiles('active');
  unfoldedArchived['context/changes/archive/2026-12-05-unfolded/README.md'] = [
    '---',
    'id: changes/2026-12-05-unfolded/README',
    'kind: change',
    'status: completed',
    'touches_canonical: [architecture/guardrails-and-nfr]',
    'updated_at: "2026-12-05"',
    '---',
    '# Archived without updating canonical doc',
  ].join('\n');

  withTempRepo(t, unfoldedArchived, (dir) => {
    const report = validateRepo(dir, { mode: 'active' });
    assert.ok(report.issues.some((i) => i.ruleId === 'CTX-008' && i.severity === 'error'));
  });

  const legacyCompleted = makeCleanFiles('active');
  legacyCompleted['context/changes/2026-12-02-legacy/README.md'] = [
    '---',
    'id: changes/2026-12-02-legacy/README',
    'kind: change',
    'status: completed',
    'touches_canonical: [architecture/guardrails-and-nfr]',
    'updated_at: "2026-12-02"',
    '---',
    '# Legacy completed change not yet archived',
    'x'.repeat(270000),
  ].join('\n');

  withTempRepo(t, legacyCompleted, (dir) => {
    const report = validateRepo(dir, { mode: 'active' });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.ok(report.totalActiveCanonicalBytes < 10000);
    assert.ok(report.issues.some((i) => i.ruleId === 'CTX-014' && i.severity === 'warn' && i.message.includes('changes/archive')));
  });
});

test('CTX-014 enforces Delta Spec headings on active change spec.md outside code fences', async (t) => {
  const cases = [
    { name: 'missing delta heading warns', body: '## 1. Plan\nUpdate handler.', expectWarn: true },
    { name: 'fenced delta heading does not satisfy rule', body: '```md\n### ADDED\n- fake\n```\n', expectWarn: true },
    { name: 'ADDED heading passes', body: '## 1. Deltas\n### ADDED\n- New endpoint.', expectWarn: false },
    { name: 'MODIFIED heading passes', body: '## MODIFIED\n- Updated contract.', expectWarn: false },
    { name: 'REMOVED heading passes', body: '### REMOVED\n- Legacy endpoint.', expectWarn: false },
  ];

  for (const tc of cases) {
    await t.test(tc.name, (subT) => {
      const files = makeCleanFiles('active');
      files['context/changes/2026-12-04-feat/README.md'] = [
        '---',
        'id: changes/2026-12-04-feat/README',
        'kind: change',
        'status: active',
        'touches_canonical: [architecture/guardrails-and-nfr]',
        'updated_at: "2026-12-04"',
        '---',
        '# Change',
      ].join('\n');
      files['context/changes/2026-12-04-feat/spec.md'] = [
        '---',
        'id: changes/2026-12-04-feat/spec',
        'kind: change',
        'status: active',
        'updated_at: "2026-12-04"',
        '---',
        tc.body,
      ].join('\n');

      withTempRepo(subT, files, (dir) => {
        const report = validateRepo(dir, { mode: 'active' });
        const hasCtx014 = report.issues.some((i) => i.ruleId === 'CTX-014' && i.severity === 'warn');
        assert.equal(hasCtx014, tc.expectWarn, JSON.stringify(report.issues));
      });
    });
  }
});

test('CTX-015 and CTX-002 enforce OpenSpec interop and block dual active change trackers', async (t) => {
  const withIndexBackend = (files, backend) => ({
    ...files,
    'context/index.md': files['context/index.md'].replace('status: active', `status: active\nchange_backend: ${backend}`),
  });

  const activeChangeReadme = [
    '---',
    'id: changes/2026-12-04-x/README',
    'kind: change',
    'status: active',
    'touches_canonical: [architecture/guardrails-and-nfr]',
    'updated_at: "2026-12-04"',
    '---',
    '# Active change',
  ].join('\n');

  await t.test('clean openspec interop passes with zero errors and warnings', (subT) => {
    const files = withIndexBackend(makeCleanFiles('active'), 'openspec');
    files['AGENTS.md'] = '# Demo\n\nSee [context/index.md](context/index.md) and `openspec/`.\n';
    files['openspec/changes/add-auth/proposal.md'] = '# Add Auth\n';
    withTempRepo(subT, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.hasOpenspecDir, true);
      assert.equal(report.errors, 0, JSON.stringify(report.issues));
      assert.equal(report.warnings, 0, JSON.stringify(report.issues));
    });
  });

  await t.test('dual active trackers in context/changes and openspec/changes fail with CTX-015 error', (subT) => {
    const files = withIndexBackend(makeCleanFiles('active'), 'openspec');
    files['AGENTS.md'] = '# Demo\n\nSee [context/index.md](context/index.md) and `openspec/`.\n';
    files['context/changes/2026-12-04-x/README.md'] = activeChangeReadme;
    files['openspec/changes/add-auth/proposal.md'] = '# Add Auth\n';
    withTempRepo(subT, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-015' && i.severity === 'error'));
    });
  });

  await t.test('active context/changes pack with change_backend: openspec fails with CTX-015 error', (subT) => {
    const files = withIndexBackend(makeCleanFiles('active'), 'openspec');
    files['AGENTS.md'] = '# Demo\n\nSee [context/index.md](context/index.md) and `openspec/`.\n';
    files['openspec/config.yaml'] = 'schema: spec-driven\n';
    files['context/changes/2026-12-04-x/README.md'] = activeChangeReadme;
    withTempRepo(subT, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-015' && i.severity === 'error'));
    });
  });

  await t.test('undeclared openspec/ directory warns, archived openspec changes do not trigger dual-tracker error', (subT) => {
    const files = makeCleanFiles('active');
    files['context/changes/2026-12-04-x/README.md'] = activeChangeReadme;
    files['openspec/changes/archive/2026-11-28-old/proposal.md'] = '# Old\n';
    withTempRepo(subT, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.errors, 0, JSON.stringify(report.issues));
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-015' && i.severity === 'warn'));
    });
  });

  await t.test('change_backend: openspec missing openspec/ dir and AGENTS.md mention emits CTX-015 warnings', (subT) => {
    const files = withIndexBackend(makeCleanFiles('active'), 'openspec');
    withTempRepo(subT, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      const ctx015Warns = report.issues.filter((i) => i.ruleId === 'CTX-015' && i.severity === 'warn');
      assert.equal(ctx015Warns.length, 2, JSON.stringify(ctx015Warns));
    });
  });

  await t.test('invalid change_backend value is rejected by CTX-002', (subT) => {
    const files = withIndexBackend(makeCleanFiles('active'), 'jira');
    withTempRepo(subT, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-002' && i.message.includes('change_backend')));
    });
  });
});

test('missing or corrupt config fails closed with ContextConfigError', (t) => {
  assert.throws(() => loadValidatorConfig('/nonexistent/rules.json'), ContextConfigError);
  withTempRepo(t, { 'bad.json': '{"extraContextDirPattern": ""}' }, (dir) => {
    assert.throws(() => loadValidatorConfig(path.join(dir, 'bad.json')), ContextConfigError);
  });
  const baseCfg = JSON.parse(fs.readFileSync(path.join(SKILL_ROOT, 'config/validator-rules.json'), 'utf8'));
  ['changesArchiveSubdir', 'openspecDir', 'planFileName', 'validChangeBackends', 'validPlanTiers', 'validUnitModes', 'validModelTiers', 'validEffortLevels', 'deltaSectionPattern'].forEach((field) => {
    const broken = { ...baseCfg };
    delete broken[field];
    withTempRepo(t, { [`missing-${field}.json`]: JSON.stringify(broken) }, (dir) => {
      assert.throws(() => loadValidatorConfig(path.join(dir, `missing-${field}.json`)), ContextConfigError);
    });
  });
});

test('CTX-016 validates change plan.json DAG, disjoint ownedPaths, and readRoute targets', async (t) => {
  const makeChangePack = (planObj) => {
    const slug = '2026-12-16-oauth';
    const files = makeCleanFiles('active');
    files[`context/changes/${slug}/README.md`] = [
      '---',
      `id: changes/${slug}/README`,
      'kind: change',
      'status: active',
      'touches_canonical: [architecture/guardrails-and-nfr]',
      'updated_at: "2026-12-16"',
      '---',
      '# OAuth Change',
    ].join('\n');
    files[`context/changes/${slug}/spec.md`] = [
      '---',
      `id: changes/${slug}/spec`,
      'kind: change',
      'status: active',
      'updated_at: "2026-12-16"',
      '---',
      '### ADDED\n- PKCE auth.',
    ].join('\n');
    files[`context/changes/${slug}/plan.json`] = JSON.stringify(planObj, null, 2);
    return files;
  };

  const basePlan = () => ({
    schemaVersion: '1.0',
    changeSlug: '2026-12-16-oauth',
    tier: 'M',
    baseBranch: 'main',
    immutablePaths: ['context/changes/2026-12-16-oauth/spec.md'],
    units: [
      {
        id: 'u01',
        title: 'Auth core',
        role: 'dev-back',
        mode: 'write',
        dependsOn: [],
        ownedPaths: ['src/auth/**'],
        readRoute: ['context/index.md', 'context/changes/2026-12-16-oauth/spec.md'],
        verifyCmds: ['npm test'],
      },
      {
        id: 'u02',
        title: 'Billing hooks',
        role: 'dev-back',
        mode: 'write',
        dependsOn: [],
        ownedPaths: ['src/billing/**'],
        readRoute: ['context/index.md'],
        verifyCmds: ['npm test'],
      },
    ],
  });

  await t.test('valid plan.json with disjoint parallel ownedPaths passes cleanly', (subT) => {
    withTempRepo(subT, makeChangePack(basePlan()), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.errors, 0, JSON.stringify(report.issues));
      assert.equal(report.warnings, 0, JSON.stringify(report.issues));
    });
  });

  await t.test('overlapping ownedPaths on concurrent write units fail CTX-016, sequential dependsOn passes', (subT) => {
    const overlapping = basePlan();
    overlapping.units[1].ownedPaths = ['src/**'];
    withTempRepo(subT, makeChangePack(overlapping), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes('overlapping ownedPaths')));
    });

    const sequential = basePlan();
    sequential.units[1].ownedPaths = ['src/**'];
    sequential.units[1].dependsOn = ['u01'];
    withTempRepo(subT, makeChangePack(sequential), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.errors, 0, JSON.stringify(report.issues));
    });
  });

  await t.test('dependency cycle and missing readRoute target fail CTX-016', (subT) => {
    const cyclic = basePlan();
    cyclic.units[0].dependsOn = ['u02'];
    cyclic.units[1].dependsOn = ['u01'];
    cyclic.units[0].readRoute = ['context/missing.md'];
    withTempRepo(subT, makeChangePack(cyclic), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes('cycle')));
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes('readRoute')));
    });
  });

  await t.test('optional model routing hints validate modelTier, effort, and subagentPolicy in CTX-016', (subT) => {
    const valid = basePlan();
    valid.defaultKind = 'agy';
    valid.units[0].modelTier = 'paired';
    valid.units[0].effort = 'high';
    valid.units[0].kind = 'claude';
    valid.units[0].model = 'opus';
    valid.units[0].subagentPolicy = { explore: 'haiku', verifier: 'opus' };
    valid.units[0].allowImmutableEdits = true;
    withTempRepo(subT, makeChangePack(valid), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.errors, 0, JSON.stringify(report.issues));
    });

    const invalid = basePlan();
    invalid.units[0].modelTier = 'ultra';
    invalid.units[0].effort = 'extreme';
    invalid.units[0].allowImmutableEdits = 'yes';
    withTempRepo(subT, makeChangePack(invalid), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes('modelTier')));
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes('effort')));
      assert.ok(report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes('allowImmutableEdits')));
    });
  });

  await t.test('root boolean guards (allowTestSkips, allowLintSuppressions, allowTestDeletions) validate in CTX-016 and schema', (subT) => {
    const schema = JSON.parse(fs.readFileSync(path.join(SKILL_ROOT, 'schemas/change-plan.schema.json'), 'utf8'));
    assert.equal(schema.additionalProperties, false);
    ['allowTestSkips', 'allowLintSuppressions', 'allowTestDeletions'].forEach((prop) => {
      assert.deepEqual(schema.properties[prop], { type: 'boolean' }, `Schema missing boolean "${prop}"`);
    });

    const validFlags = basePlan();
    validFlags.allowTestSkips = false;
    validFlags.allowLintSuppressions = true;
    validFlags.allowTestDeletions = false;
    withTempRepo(subT, makeChangePack(validFlags), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.errors, 0, JSON.stringify(report.issues));
    });

    const invalidFlags = basePlan();
    invalidFlags.allowTestSkips = 'false';
    invalidFlags.allowLintSuppressions = 1;
    invalidFlags.allowTestDeletions = null;
    withTempRepo(subT, makeChangePack(invalidFlags), (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      ['allowTestSkips', 'allowLintSuppressions', 'allowTestDeletions'].forEach((prop) => {
        assert.ok(
          report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes(`"${prop}" must be a boolean`)),
          `Expected CTX-016 boolean error for ${prop}: ${JSON.stringify(report.issues)}`,
        );
      });
    });
  });

  await t.test('exact glob intersection in CTX-016 distinguishes disjoint and overlapping parallel ownedPaths', (subT) => {
    const disjointCases = [
      ['src/*.ts', 'src/*.css'],
      ['src/*/auth/**', 'src/*/billing/**'],
      ['src/**/auth/*.ts', 'src/**/billing/*.css'],
      ['src/[a-z].ts', 'src/a.ts'],
    ];
    disjointCases.forEach(([patA, patB]) => {
      const plan = basePlan();
      plan.units[0].ownedPaths = [patA];
      plan.units[1].ownedPaths = [patB];
      withTempRepo(subT, makeChangePack(plan), (dir) => {
        const report = validateRepo(dir, { mode: 'active' });
        assert.equal(report.errors, 0, `Expected disjoint (${patA} vs ${patB}), got: ${JSON.stringify(report.issues)}`);
      });
    });

    const overlapCases = [
      ['src/**/auth/**', 'src/**/billing/**'],
      ['src/*.ts', 'src/a.ts'],
      ['src/?oo.ts', 'src/foo.ts'],
      ['src/**/a.ts', 'src/a.ts'],
      ['src/[a-z].ts', 'src/*.ts'],
    ];
    overlapCases.forEach(([patA, patB]) => {
      const plan = basePlan();
      plan.units[0].ownedPaths = [patA];
      plan.units[1].ownedPaths = [patB];
      withTempRepo(subT, makeChangePack(plan), (dir) => {
        const report = validateRepo(dir, { mode: 'active' });
        assert.ok(
          report.issues.some((i) => i.ruleId === 'CTX-016' && i.message.includes('overlapping ownedPaths')),
          `Expected overlap (${patA} vs ${patB}), got: ${JSON.stringify(report.issues)}`,
        );
      });
    });
  });
});

test('globsOverlap implements exact memoized {**, **/, *, ?} intersection with literal [', () => {
  const globToRegex = (pattern) => {
    const norm = pattern.trim().replace(/\\/g, '/').replace(/^(?:\.\/)+/, '').replace(/^\/+/, '').replace(/\/+/g, '/');
    let out = '^';
    for (let i = 0; i < norm.length; ) {
      if (norm.startsWith('**/', i)) {
        out += '(?:.*/)?';
        i += 3;
      } else if (norm.startsWith('**', i)) {
        out += '.*';
        i += 2;
      } else if (norm[i] === '*') {
        out += '[^/]*';
        i += 1;
      } else if (norm[i] === '?') {
        out += '[^/]';
        i += 1;
      } else {
        out += norm[i].replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        i += 1;
      }
    }
    return new RegExp(`${out}$`);
  };

  const disjointPairs = [
    ['src/*.ts', 'src/*.css'],
    ['src/*/auth/**', 'src/*/billing/**'],
    ['src/**/auth/*.ts', 'src/**/billing/*.css'],
    ['src/**/auth/*.ts', 'src/**/billing/*.ts'],
    ['skills/herdr-hud/**', 'skills/repo-context/**'],
    ['src/[a-z].ts', 'src/a.ts'],
    ['src/*', 'src/a/b'],
    ['src/a/**', 'src/a'],
    ['src/*/**', 'src/a.ts'],
    ['src/?oo.ts', 'src/oo.ts'],
    ['src/?oo.ts', 'src/ffoo.ts'],
    ['src/a/**/b', 'src/a/xb'],
    ['src/**.ts', 'src/a/b.css'],
    ['.github/**', 'github/**'],
    ['src/a+b.ts', 'src/aab.ts'],
    ['', 'src/**'],
    ['src/auth/', 'src/auth/**'],
    ['src/*', 'src/**/'],
  ];

  disjointPairs.forEach(([a, b]) => {
    assert.equal(globsOverlap(a, b), false, `Expected disjoint: "${a}" vs "${b}"`);
    assert.equal(globsOverlap(b, a), false, `Expected symmetric disjoint: "${b}" vs "${a}"`);
  });

  const overlappingPairsWithWitness = [
    ['src/**/auth/**', 'src/**/billing/**', 'src/auth/billing/index.ts'],
    ['src/**', 'src/api/**', 'src/api/index.ts'],
    ['src/*.ts', 'src/a.ts', 'src/a.ts'],
    ['src/?oo.ts', 'src/foo.ts', 'src/foo.ts'],
    ['src/**/a.ts', 'src/a.ts', 'src/a.ts'],
    ['**/a.ts', 'a.ts', 'a.ts'],
    ['**/a.ts', 'x/y/a.ts', 'x/y/a.ts'],
    ['src/[a-z].ts', 'src/*.ts', 'src/[a-z].ts'],
    ['src/[a-z].ts', 'src/[a-z].ts', 'src/[a-z].ts'],
    ['src/*a', 'src/b*', 'src/ba'],
    ['src/**/x/**', 'src/**/y/*', 'src/x/y/z.ts'],
    ['src/**.ts', 'src/a/b.ts', 'src/a/b.ts'],
    ['./src/a.ts', 'src/a.ts', 'src/a.ts'],
    ['src\\*.ts', 'src/a.ts', 'src/a.ts'],
    ['.github/**', '.github/workflows/ci.yml', '.github/workflows/ci.yml'],
    ['**', 'install.sh', 'install.sh'],
  ];

  overlappingPairsWithWitness.forEach(([a, b, witness]) => {
    assert.equal(globToRegex(a).test(witness), true, `Witness "${witness}" must match "${a}"`);
    assert.equal(globToRegex(b).test(witness), true, `Witness "${witness}" must match "${b}"`);
    assert.equal(globsOverlap(a, b), true, `Expected overlap: "${a}" vs "${b}" (witness: ${witness})`);
    assert.equal(globsOverlap(b, a), true, `Expected symmetric overlap: "${b}" vs "${a}"`);
  });

  const startedAt = Date.now();
  assert.equal(
    globsOverlap('a*a*a*a*a*a*a*a*a*a*a*a*b', 'a*a*a*a*a*a*a*a*a*a*a*a*c'),
    false,
  );
  assert.equal(
    globsOverlap('**/**/**/**/**/**/**/x.ts', '**/**/**/**/**/**/**/y.ts'),
    false,
  );
  assert.ok(Date.now() - startedAt < 500, 'Memoized glob intersection should finish well under 500ms');
});

test('codeDirectoryNames detects skills and standard top-level code directories', (t) => {
  const newDirs = ['skills', 'internal', 'pkg', 'services', 'apps', 'plugins', 'api', 'web'];
  newDirs.forEach((dirName) => {
    const files = makeCleanFiles('draft');
    delete files['src/index.ts'];
    files['context/architecture/guardrails-and-nfr.md'] = files['context/architecture/guardrails-and-nfr.md'].replace(
      'code_refs: [src/index.ts]',
      `code_refs: [${dirName}/mod.js]`,
    );
    files[`${dirName}/mod.js`] = 'export const v = 1;\n';

    withTempRepo(t, files, (dir) => {
      const report = validateRepo(dir, { mode: 'active' });
      assert.equal(report.hasCode, true, `Expected hasCode=true for "${dirName}/"`);
      assert.ok(
        report.issues.some((i) => i.ruleId === 'CTX-006'),
        `Expected CTX-006 draft-with-code error when "${dirName}/" exists`,
      );
    });
  });

  const docsOnly = makeCleanFiles('draft');
  delete docsOnly['src/index.ts'];
  docsOnly['context/architecture/guardrails-and-nfr.md'] = docsOnly['context/architecture/guardrails-and-nfr.md'].replace(
    'code_refs: [src/index.ts]',
    'code_refs: []',
  );
  docsOnly['docs/guide.md'] = '# Guide\n';
  withTempRepo(t, docsOnly, (dir) => {
    const report = validateRepo(dir, { mode: 'active' });
    assert.equal(report.hasCode, false);
  });
});

test('frontmatter parser supports hyphenated keys, quoted commas in inline arrays, and empty-value keys', () => {
  const doc = [
    '---',
    'id: sample',
    'kind: canonical',
    'status: active',
    'updated_at: "2026-12-20"',
    'schema-version: "1.0"',
    'custom-tags: ["a, b", \'c, d\', plain, "say \\"hi, there\\"", \'it\'\'s, fine\', "a, \'b\'", \'c, "d"\']',
    'apostrophe-unquoted: [don\'t, plain]',
    'empty-inline: []',
    'empty-before-key:',
    'block-list-key:',
    '  - "first, item"',
    '  - second',
    'trailing-empty:',
    '---',
    '# Body',
  ].join('\n');

  const parsed = parseMarkdownDocument(doc);
  assert.equal(parsed.hasFrontmatter, true);
  assert.equal(parsed.frontmatter['schema-version'], '1.0');
  assert.deepEqual(parsed.frontmatter['custom-tags'], [
    'a, b',
    'c, d',
    'plain',
    'say "hi, there"',
    "it's, fine",
    "a, 'b'",
    'c, "d"',
  ]);
  assert.deepEqual(parsed.frontmatter['apostrophe-unquoted'], ["don't", 'plain']);
  assert.deepEqual(parsed.frontmatter['empty-inline'], []);
  assert.deepEqual(parsed.frontmatter['empty-before-key'], []);
  assert.deepEqual(parsed.frontmatter['block-list-key'], ['first, item', 'second']);
  assert.deepEqual(parsed.frontmatter['trailing-empty'], []);
});

test('CLI executes properly when invoked through a symlinked skill directory', (t) => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'repo-ctx-sym-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const linkDir = path.join(tmpDir, 'repo-context-link');
  fs.symlinkSync(SKILL_ROOT, linkDir);
  const out = execFileSync(process.execPath, [path.join(linkDir, 'scripts/validate-context.mjs'), '--help'], {
    encoding: 'utf8',
  });
  assert.ok(out.includes('Usage: validate-context.mjs'));
});

test('skill scripts and SKILL.md respect architectural and size guardrails', () => {
  const skillLines = fs.readFileSync(path.join(SKILL_ROOT, 'SKILL.md'), 'utf8').split('\n').length;
  assert.ok(skillLines <= 220, `SKILL.md is ${skillLines} lines (limit 220)`);

  const scriptFiles = [
    path.join(SCRIPT_DIR, 'validate-context.mjs'),
    ...fs.readdirSync(path.join(SCRIPT_DIR, 'lib')).map((name) => path.join(SCRIPT_DIR, 'lib', name)),
  ];
  scriptFiles.forEach((filePath) => {
    const content = fs.readFileSync(filePath, 'utf8');
    const lines = content.split('\n').length;
    assert.ok(lines <= 250, `${path.basename(filePath)} has ${lines} lines (limit 250)`);
    assert.equal(/\bswitch\s*\(/.test(content), false, `Forbidden switch() in ${path.basename(filePath)}`);
    assert.equal(/\belse\s+if\b/.test(content), false, `Forbidden else if in ${path.basename(filePath)}`);
    assert.equal(/\blet\s+\w+\s*=\s*(?:false|true)\b/.test(content), false, `Forbidden mutable boolean flag in ${path.basename(filePath)}`);
  });
});
