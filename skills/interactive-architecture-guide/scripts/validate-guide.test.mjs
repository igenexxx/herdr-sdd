import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { loadValidatorConfig } from './lib/config-loader.mjs';
import { GuideConfigError } from './lib/errors.mjs';
import { scanGuide } from './lib/parser.mjs';
import { extractRepoPaths } from './lib/rules.mjs';
import { validateGuide } from './validate-guide.mjs';

const SKILL_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REPO_ROOT = path.resolve(SKILL_ROOT, '..', '..');
const STARTER_HTML = path.join(SKILL_ROOT, 'templates', 'single-file-starter.html');
const PARSER_PATH = path.join(SKILL_ROOT, 'scripts', 'lib', 'parser.mjs');
const CONFIG_PATH = path.join(SKILL_ROOT, 'config', 'validator-rules.json');

const withTempDir = (fn) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'iag-test-'));
  try {
    return fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
};

const buildMinimalSingleFileHtml = (
  guideDataJson,
  { scriptTag = '<script type="application/json" id="guide-data">', extraHead = '', extraScripts = '' } = {},
) => `<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8" />${extraHead}</head>
<body>
  <svg viewBox="0 0 800 300">
    <defs>
      <g id="icon-spa"><rect width="64" height="64" /></g>
      <g id="icon-lambda"><rect width="64" height="64" /></g>
    </defs>
    <text font-size="12">Diagram</text>
  </svg>
  ${guideDataJson === null ? '' : `${scriptTag}\n${guideDataJson}\n</script>`}
  ${extraScripts}
  <script>
    const el = document.getElementById('guide-data');
    if (el) JSON.parse(el.textContent);
  </script>
</body>
</html>`;

const makeValidGraphData = (stepOverrides = {}, nodeOverrides = {}) => ({
  nodes: [
    { id: 'spa', icon: 'icon-spa', code: 'skills/interactive-architecture-guide/scripts/lib/parser.mjs', ...nodeOverrides },
    { id: 'api', icon: 'icon-lambda', iacOrConfig: 'install.sh' },
  ],
  edges: [{ id: 'e1', from: 'spa', to: 'api' }],
  scenarios: [
    {
      id: 's1',
      name: 'Flow',
      steps: [
        {
          stage: 'Stage 1',
          title: 'Dispatch request',
          metric: '10 ms',
          nodes: ['spa', 'api'],
          edges: ['e1'],
          what: 'Browser submits JSON request.',
          why: 'Validates payload early.',
          runtimeCode: 'skills/interactive-architecture-guide/scripts/lib/parser.mjs',
          iacOrConfigCode: 'install.sh',
          gotcha: 'Check auth token.',
          payload: '{"ok":true}',
          ...stepOverrides,
        },
      ],
    },
  ],
});

test('default English starter passes with 0 errors and 0 warnings and uses #guide-data + iacOrConfigCode', () => {
  const report = validateGuide(STARTER_HTML);
  assert.equal(report.expectedLang, 'en');
  assert.equal(report.mode, 'single-file');
  assert.equal(report.errors, 0, JSON.stringify(report.issues));
  assert.equal(report.warnings, 0, JSON.stringify(report.issues));

  const starterSrc = fs.readFileSync(STARTER_HTML, 'utf8');
  assert.match(starterSrc, /<script type="application\/json" id="guide-data">/);
  assert.match(starterSrc, /step\.iacOrConfigCode\s*\?\?\s*step\.cdkCode/);
  const snapshot = scanGuide(STARTER_HTML, 'single-file');
  assert.equal(snapshot.graphExtract.ok, true);
  assert.ok(snapshot.graphExtract.data.scenarios[0].steps.every((st) => Boolean(st.iacOrConfigCode)));

  withTempDir((dir) => {
    for (const rel of [
      'src/client/app.ts',
      'src/api/handler.ts',
      'src/db/repository.ts',
      'infra/api.construct.ts',
      'infra/db.construct.ts',
    ]) {
      const full = path.join(dir, rel);
      fs.mkdirSync(path.dirname(full), { recursive: true });
      fs.writeFileSync(full, '// stub');
    }
    const repoReport = validateGuide(STARTER_HTML, { repo: dir });
    assert.equal(repoReport.errors, 0, JSON.stringify(repoReport.issues));
    assert.equal(repoReport.warnings, 0, JSON.stringify(repoReport.issues));
  });
});

test('parser.mjs contains zero node:vm import or vm execution calls', () => {
  const parserSource = fs.readFileSync(PARSER_PATH, 'utf8');
  assert.doesNotMatch(parserSource, /node:vm/);
  assert.doesNotMatch(parserSource, /\bvm\s*\.\s*runIn/);
});

test('default English mode rejects Cyrillic text and wrong html lang (GDE-001, GDE-002)', () => {
  withTempDir((dir) => {
    const starter = fs.readFileSync(STARTER_HTML, 'utf8');
    const ruHtml = starter.replace('<html lang="en"', '<html lang="ru"').replace('Web SPA', 'Веб-портал');
    const filePath = path.join(dir, 'index.html');
    fs.writeFileSync(filePath, ruHtml);

    const enReport = validateGuide(filePath);
    const ids = new Set(enReport.issues.map((i) => i.id));
    assert.ok(ids.has('GDE-001'));
    assert.ok(ids.has('GDE-002'));

    const ruReport = validateGuide(filePath, { lang: 'ru' });
    assert.equal(ruReport.errors, 0, JSON.stringify(ruReport.issues));
  });
});

test('single-file mode rejects external CDN scripts, fetch(), and html-in-canvas with portability rationale (GDE-003)', () => {
  withTempDir((dir) => {
    const broken = fs
      .readFileSync(STARTER_HTML, 'utf8')
      .replace('</head>', '<script src="https://cdn.example.com/lib.js"></script></head>')
      .replace('render();', 'fetch("./data.json"); /* drawElementImage */ render();');
    const filePath = path.join(dir, 'index.html');
    fs.writeFileSync(filePath, broken);

    const report = validateGuide(filePath);
    const gde003 = report.issues.filter((i) => i.id === 'GDE-003' && i.severity === 'error');
    assert.ok(gde003.length >= 3, JSON.stringify(gde003));

    const canvasIssue = gde003.find((i) => i.message.includes('drawElementImage'));
    assert.ok(canvasIssue, JSON.stringify(gde003));
    assert.match(canvasIssue.message, /Safari\/Firefox/i);
    assert.match(canvasIssue.message, /file:\/\//i);
    assert.doesNotMatch(canvasIssue.message, /\bexperimental\b/i);
  });
});

test('JSON narratives in #guide-data or other application/json blocks mentioning fetch() do NOT false-trigger GDE-003', () => {
  withTempDir((dir) => {
    const data = makeValidGraphData({
      what: 'The client calls fetch("/api/orders") and parses application/json.',
      gotcha: 'Do not confuse browser fetch() calls inside narrative prose with offline single-file loaders.',
      payload: 'fetch("/api/orders", { method: "POST" })',
    });
    const html = buildMinimalSingleFileHtml(JSON.stringify(data), {
      extraScripts: '<script type="application/json" id="extra-meta">{"note": "fetch() example"}</script>',
    });
    const filePath = path.join(dir, 'index.html');
    fs.writeFileSync(filePath, html);

    const report = validateGuide(filePath);
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.equal(report.warnings, 0, JSON.stringify(report.issues));
  });
});

test('#guide-data supports any attribute order, quotes, charset, and uppercase NODES/EDGES/SCENARIOS normalization', () => {
  withTempDir((dir) => {
    const base = makeValidGraphData();
    const uppercaseData = { NODES: base.nodes, EDGES: base.edges, SCENARIOS: base.scenarios };
    const html = buildMinimalSingleFileHtml(JSON.stringify(uppercaseData), {
      scriptTag: `<script\n    data-version="1"\n    id='guide-data'\n    TYPE="Application/JSON; charset=utf-8"\n  >`,
    });
    const filePath = path.join(dir, 'index.html');
    fs.writeFileSync(filePath, html);

    const report = validateGuide(filePath);
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
  });
});

test('missing #guide-data fails closed under GDE-005 even if legacy inline JS defines NODES/EDGES/SCENARIOS', () => {
  withTempDir((dir) => {
    const html = buildMinimalSingleFileHtml(null, {
      extraScripts: `<script>
        const NODES = [{ id: 'spa', icon: 'icon-spa' }];
        const EDGES = [];
        const SCENARIOS = [];
      </script>`,
    });
    const filePath = path.join(dir, 'index.html');
    fs.writeFileSync(filePath, html);

    const report = validateGuide(filePath);
    const gde005 = report.issues.filter((i) => i.id === 'GDE-005' && i.severity === 'error');
    assert.ok(gde005.length >= 1, JSON.stringify(report.issues));
    assert.ok(
      gde005.some((i) => i.message.includes('<script type="application/json" id="guide-data">')),
      JSON.stringify(gde005),
    );
  });
});

test('#guide-data rejects raw </script sequences and malformed JSON payloads under GDE-005, while allowing escaped <\\/script', () => {
  const cases = [
    { name: 'raw lowercase </script without >', raw: '{"nodes":[],"edges":[],"scenarios":[{"id":"s1","steps":[{"payload":"</script"}]}]}' },
    { name: 'raw uppercase </SCRIPT', raw: '{"nodes":[],"edges":[],"scenarios":[{"id":"s1","steps":[{"payload":"</SCRIPT"}]}]}' },
    { name: 'raw closing </script> injection', raw: '{"nodes":[],"edges":[],"scenarios":[{"id":"s1","steps":[{"payload":"</script><script>alert(1)</script>"}]}]}' },
    { name: 'invalid JSON syntax', raw: '{ "nodes": [ }' },
    { name: 'empty JSON island', raw: '   ' },
    { name: 'non-object JSON array', raw: '[]' },
    { name: 'non-array nodes field', raw: '{"nodes":"oops","edges":[],"scenarios":[]}' },
  ];

  withTempDir((dir) => {
    for (const [idx, tc] of cases.entries()) {
      const filePath = path.join(dir, `bad-${idx}.html`);
      fs.writeFileSync(filePath, buildMinimalSingleFileHtml(tc.raw));
      const report = validateGuide(filePath);
      const gde005 = report.issues.filter((i) => i.id === 'GDE-005' && i.severity === 'error');
      assert.ok(gde005.length >= 1, `${tc.name}: expected GDE-005 error, got ${JSON.stringify(report.issues)}`);
    }

    const dupPath = path.join(dir, 'dup.html');
    const validJson = JSON.stringify(makeValidGraphData());
    fs.writeFileSync(
      dupPath,
      buildMinimalSingleFileHtml(validJson, {
        extraScripts: `<script type="application/json" id="guide-data">${validJson}</script>`,
      }),
    );
    const dupReport = validateGuide(dupPath);
    assert.ok(
      dupReport.issues.some((i) => i.id === 'GDE-005' && i.message.includes('Multiple')),
      JSON.stringify(dupReport.issues),
    );

    const escapedJson = JSON.stringify(makeValidGraphData({ payload: '__S1__ and __S2__' }))
      .replace('__S1__', '<\\/script>')
      .replace('__S2__', '\\u003c/script>');
    const okPath = path.join(dir, 'escaped.html');
    fs.writeFileSync(okPath, buildMinimalSingleFileHtml(escapedJson));
    const okReport = validateGuide(okPath);
    assert.equal(okReport.errors, 0, JSON.stringify(okReport.issues));
    const okSnapshot = scanGuide(okPath, 'single-file');
    assert.equal(okSnapshot.graphExtract.data.scenarios[0].steps[0].payload, '</script> and </script>');
  });
});

test('both iacOrConfigCode and legacy cdkCode pass GDE-005 & GDE-006, while missing both fails GDE-005 and missing path fails GDE-006', () => {
  withTempDir((dir) => {
    const repoDir = path.join(dir, 'repo');
    fs.mkdirSync(path.join(repoDir, 'src'), { recursive: true });
    fs.mkdirSync(path.join(repoDir, 'terraform'), { recursive: true });
    fs.mkdirSync(path.join(repoDir, 'infra'), { recursive: true });
    fs.writeFileSync(path.join(repoDir, 'src', 'app.ts'), 'export {};');
    fs.writeFileSync(path.join(repoDir, 'terraform', 'main.tf'), 'resource {}');
    fs.writeFileSync(path.join(repoDir, 'infra', 'api.ts'), 'export {};');

    const baseNode = { code: 'src/app.ts' };
    const canonicalData = makeValidGraphData(
      { runtimeCode: 'src/app.ts', iacOrConfigCode: 'terraform/main.tf' },
      baseNode,
    );
    canonicalData.nodes[1].iacOrConfig = 'terraform/main.tf';
    const canonicalFile = path.join(dir, 'canonical.html');
    fs.writeFileSync(canonicalFile, buildMinimalSingleFileHtml(JSON.stringify(canonicalData)));
    const canonicalReport = validateGuide(canonicalFile, { repo: repoDir });
    assert.equal(canonicalReport.errors, 0, JSON.stringify(canonicalReport.issues));

    const legacyData = makeValidGraphData({ runtimeCode: 'src/app.ts', cdkCode: 'infra/api.ts' }, baseNode);
    delete legacyData.scenarios[0].steps[0].iacOrConfigCode;
    legacyData.nodes[1].iacOrConfig = 'infra/api.ts';
    const legacyFile = path.join(dir, 'legacy.html');
    fs.writeFileSync(legacyFile, buildMinimalSingleFileHtml(JSON.stringify(legacyData)));
    const legacyReport = validateGuide(legacyFile, { repo: repoDir });
    assert.equal(legacyReport.errors, 0, JSON.stringify(legacyReport.issues));

    const legacyMissingPathData = makeValidGraphData({ runtimeCode: 'src/app.ts', cdkCode: 'infra/ghost.ts' }, baseNode);
    delete legacyMissingPathData.scenarios[0].steps[0].iacOrConfigCode;
    legacyMissingPathData.nodes[1].iacOrConfig = 'infra/api.ts';
    const legacyBadPathFile = path.join(dir, 'legacy-bad-path.html');
    fs.writeFileSync(legacyBadPathFile, buildMinimalSingleFileHtml(JSON.stringify(legacyMissingPathData)));
    const legacyBadPathReport = validateGuide(legacyBadPathFile, { repo: repoDir });
    assert.ok(
      legacyBadPathReport.issues.some((i) => i.id === 'GDE-006' && i.message.includes('infra/ghost.ts')),
      JSON.stringify(legacyBadPathReport.issues),
    );

    const missingBothData = makeValidGraphData({ runtimeCode: 'src/app.ts' }, baseNode);
    delete missingBothData.scenarios[0].steps[0].iacOrConfigCode;
    const missingBothFile = path.join(dir, 'missing-both.html');
    fs.writeFileSync(missingBothFile, buildMinimalSingleFileHtml(JSON.stringify(missingBothData)));
    const missingBothReport = validateGuide(missingBothFile);
    assert.ok(
      missingBothReport.issues.some((i) => i.id === 'GDE-005' && i.message.includes('iacOrConfigCode')),
      JSON.stringify(missingBothReport.issues),
    );
  });
});

test('extractRepoPaths handles dot-dirs, root files, polyglot layouts, hallucinations, and ignores URLs/MIMEs/wildcards/ignored prefixes', () => {
  withTempDir((dir) => {
    fs.mkdirSync(path.join(dir, '.github', 'workflows'), { recursive: true });
    fs.mkdirSync(path.join(dir, 'skills', 'interactive-architecture-guide', 'scripts', 'lib'), { recursive: true });
    fs.writeFileSync(path.join(dir, '.github', 'workflows', 'ci.yml'), 'name: ci');
    fs.writeFileSync(path.join(dir, 'skills', 'interactive-architecture-guide', 'scripts', 'lib', 'parser.mjs'), '');
    fs.writeFileSync(path.join(dir, 'install.sh'), '#!/bin/sh');
    fs.writeFileSync(path.join(dir, 'AGENTS.md'), '# Agents');

    const sample = [
      'CI: .github/workflows/ci.yml, parser: skills/interactive-architecture-guide/scripts/lib/parser.mjs:10-40',
      'Root: install.sh and `AGENTS.md` (not Static bundle or app.listen)',
      'Polyglot: cmd/server/main.go, internal/auth/jwt.go, pkg/http/client.go, crates/core/src/lib.rs::run',
      'More: docs/guide.md#setup, tests/test_cli.py, terraform/vpc.tf, backend/does-not-exist.py, src/missing.ts',
      'URLs: https://example.com/a.js http://localhost:8080/app.mjs file:///tmp/index.html s3://bucket/data.json',
      'MIME: application/json text/html image/svg+xml text/plain text/css text/javascript application/octet-stream application/vnd.api+json',
      'Wildcards & abs: src/*.ts skills/**/*.mjs src/.../index.ts /etc/hosts /api/v1/items.json ../outside/secret.py',
      'Ignored: .git/config node_modules/pkg/index.js .orchestrator/state.json .evidence/g1.json IaC/CDK Safari/Firefox',
    ].join('\n');

    const extracted = extractRepoPaths(sample, dir);
    const expectedPresent = [
      '.github/workflows/ci.yml',
      'skills/interactive-architecture-guide/scripts/lib/parser.mjs',
      'install.sh',
      'AGENTS.md',
      'cmd/server/main.go',
      'internal/auth/jwt.go',
      'pkg/http/client.go',
      'crates/core/src/lib.rs',
      'docs/guide.md',
      'tests/test_cli.py',
      'terraform/vpc.tf',
      'backend/does-not-exist.py',
      'src/missing.ts',
    ];
    for (const p of expectedPresent) {
      assert.ok(extracted.includes(p), `expected "${p}" in ${JSON.stringify(extracted)}`);
    }

    const expectedAbsent = [
      'https://example.com/a.js',
      'example.com/a.js',
      'application/json',
      'text/html',
      'image/svg+xml',
      'text/plain',
      'text/css',
      'text/javascript',
      'application/octet-stream',
      'application/vnd.api+json',
      'src/*.ts',
      'skills/**/*.mjs',
      'src/.../index.ts',
      '/etc/hosts',
      '/api/v1/items.json',
      '../outside/secret.py',
      '.git/config',
      'node_modules/pkg/index.js',
      '.orchestrator/state.json',
      '.evidence/g1.json',
      'IaC/CDK',
      'Safari/Firefox',
      'Static',
      'app.listen',
    ];
    for (const bad of expectedAbsent) {
      assert.ok(!extracted.includes(bad), `unexpected "${bad}" in ${JSON.stringify(extracted)}`);
    }

    const guideData = makeValidGraphData(
      {
        runtimeCode: 'skills/interactive-architecture-guide/scripts/lib/parser.mjs and backend/does-not-exist.py',
        iacOrConfigCode: '.github/workflows/ci.yml, install.sh, https://example.com/a.js, application/json',
      },
      { code: 'AGENTS.md' },
    );
    const guideFile = path.join(dir, 'index.html');
    fs.writeFileSync(guideFile, buildMinimalSingleFileHtml(JSON.stringify(guideData)));

    const report = validateGuide(guideFile, { repo: dir });
    const gde006 = report.issues.filter((i) => i.id === 'GDE-006');
    assert.equal(gde006.length, 1, JSON.stringify(gde006));
    assert.match(gde006[0].message, /backend\/does-not-exist\.py/);
  });
});

test('GDE-006 validates real root files and skills paths directly against the repository root', () => {
  withTempDir((dir) => {
    const data = makeValidGraphData({
      runtimeCode: 'skills/interactive-architecture-guide/scripts/lib/parser.mjs',
      iacOrConfigCode: 'install.sh and AGENTS.md',
    });
    const filePath = path.join(dir, 'index.html');
    fs.writeFileSync(filePath, buildMinimalSingleFileHtml(JSON.stringify(data)));

    const report = validateGuide(filePath, { repo: REPO_ROOT });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
  });
});

test('multi-file mode validates file:// guard banner and manifest + scenario JSON (GDE-004)', () => {
  withTempDir((dir) => {
    fs.mkdirSync(path.join(dir, 'data', 'scenarios'), { recursive: true });
    fs.writeFileSync(
      path.join(dir, 'app.mjs'),
      `if (window.location.protocol === 'file:') { console.log('npx -y http-server'); }`,
    );
    fs.writeFileSync(
      path.join(dir, 'index.html'),
      `<!DOCTYPE html><html lang="en"><head></head><body><svg><defs><g id="icon-spa"></g><g id="icon-lambda"></g></defs><text font-size="12">Hi</text></svg><script type="module" src="./app.mjs"></script></body></html>`,
    );
    fs.writeFileSync(
      path.join(dir, 'data', 'manifest.json'),
      JSON.stringify({
        nodes: [
          { id: 'spa', icon: 'icon-spa' },
          { id: 'api', icon: 'icon-lambda' },
        ],
        edges: [{ id: 'e1', from: 'spa', to: 'api' }],
        scenarios: [{ id: 's1', file: './data/scenarios/s1.json' }],
      }),
    );
    fs.writeFileSync(
      path.join(dir, 'data', 'scenarios', 's1.json'),
      JSON.stringify({
        id: 's1',
        steps: [
          {
            stage: 'Stage 1',
            title: 'Call API',
            metric: '10 ms',
            nodes: ['spa', 'api'],
            edges: ['e1'],
            what: 'Sends POST',
            why: 'Auth check',
            runtimeCode: 'src/api.ts',
            cdkCode: 'infra/api.ts',
            gotcha: 'Check JWT',
            payload: '{}',
          },
        ],
      }),
    );

    const report = validateGuide(path.join(dir, 'index.html'), { mode: 'multi-file' });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
  });
});

test('catches broken SVG icons, broken edge refs, and nonexistent --repo paths (GDE-005, GDE-006)', () => {
  withTempDir((dir) => {
    const repoDir = path.join(dir, 'repo');
    fs.mkdirSync(path.join(repoDir, 'src', 'api'), { recursive: true });
    fs.writeFileSync(path.join(repoDir, 'src', 'api', 'handler.ts'), 'export {};');

    const html = fs
      .readFileSync(STARTER_HTML, 'utf8')
      .replace('"icon": "icon-dynamodb"', '"icon": "icon-missing"')
      .replace('"to": "ddb"', '"to": "ghost_node"');
    const entry = path.join(dir, 'index.html');
    fs.writeFileSync(entry, html);

    const report = validateGuide(entry, { repo: repoDir });
    const ids = new Set(report.issues.map((i) => i.id));
    assert.ok(ids.has('GDE-005'), JSON.stringify(report.issues));
    assert.ok(ids.has('GDE-006'), JSON.stringify(report.issues));
  });
});

test('loadValidatorConfig fails closed on invalid fieldAliases shape', () => {
  withTempDir((dir) => {
    const baseConfig = JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
    const badConfigPath = path.join(dir, 'bad-config.json');
    fs.writeFileSync(badConfigPath, JSON.stringify({ ...baseConfig, fieldAliases: ['cdkCode'] }));
    assert.throws(() => loadValidatorConfig(badConfigPath), GuideConfigError);
  });
});

test('extractRepoPaths handles null/empty inputs, key=path pairs, dotfiles, and dirs sharing MIME prefixes', () => {
  assert.deepEqual(extractRepoPaths(null), []);
  assert.deepEqual(extractRepoPaths(undefined), []);
  assert.deepEqual(extractRepoPaths('   '), []);

  const extracted = extractRepoPaths(
    'url=https://example.com/a.js entry=application/service.ts model/user.py skills/interactive-architecture-guide/.gitignore docker/Dockerfile ./missing-root.sh',
  );
  assert.deepEqual(extracted, [
    'application/service.ts',
    'model/user.py',
    'skills/interactive-architecture-guide/.gitignore',
    'docker/Dockerfile',
    'missing-root.sh',
  ]);
});
