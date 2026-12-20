import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { loadValidatorConfig } from './lib/config-loader.mjs';
import { GuideConfigError } from './lib/errors.mjs';
import { isExternalUri, isInsideDir, scanGuide } from './lib/parser.mjs';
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

test('ReDoS guard: single and repeated unclosed <script>/<link> tags scan in linear time (< 250ms)', () => {
  withTempDir((dir) => {
    const payloads = [
      ['multi-script', '<script a'.repeat(10000)],
      ['single-unclosed-script', `<script ${'a'.repeat(100000)}`],
      ['multi-link', '<link a'.repeat(10000)],
    ];
    for (const [name, payload] of payloads) {
      const filePath = path.join(dir, `${name}.html`);
      fs.writeFileSync(filePath, `<!DOCTYPE html><html lang="en"><body>${payload}</body></html>`);
      const t0 = performance.now();
      const snapshot = scanGuide(filePath, 'single-file');
      const elapsedMs = performance.now() - t0;
      assert.equal(snapshot.exists, true);
      assert.ok(elapsedMs < 250, `${name} took ${elapsedMs.toFixed(1)}ms (expected < 250ms)`);
    }
  });
});

test('HTML5 slash-delimited <script/...> and <link/...> differentials are caught in single-file and multi-file modes', () => {
  withTempDir((dir) => {
    const validJson = JSON.stringify(makeValidGraphData());
    const singleFile = path.join(dir, 'single.html');
    fs.writeFileSync(
      singleFile,
      buildMinimalSingleFileHtml(validJson, {
        extraHead:
          '<script/src="https://evil.com/x.js"></script><link/rel="stylesheet"/href="https://evil.com/x.css"><scripted src="https://benign.example/x.js"></scripted>',
      }),
    );
    const singleReport = validateGuide(singleFile, { mode: 'single-file' });
    const gde003 = singleReport.issues.filter((i) => i.id === 'GDE-003' && i.severity === 'error');
    assert.ok(gde003.some((i) => i.message.includes('https://evil.com/x.js')), JSON.stringify(gde003));
    assert.ok(gde003.some((i) => i.message.includes('https://evil.com/x.css')), JSON.stringify(gde003));
    assert.ok(!gde003.some((i) => i.message.includes('benign.example')), JSON.stringify(gde003));
  });
});

test('#guide-data rejects raw <!-- sequences under GDE-005 while allowing escaped \\u003c!--', () => {
  withTempDir((dir) => {
    const rawCommentJson = JSON.stringify(makeValidGraphData({ payload: '<!-- injected -->' }));
    const badFile = path.join(dir, 'bad-comment.html');
    fs.writeFileSync(badFile, buildMinimalSingleFileHtml(rawCommentJson));
    const badReport = validateGuide(badFile);
    assert.ok(
      badReport.issues.some((i) => i.id === 'GDE-005' && i.message.includes('<!--')),
      JSON.stringify(badReport.issues),
    );

    const escapedJson = JSON.stringify(makeValidGraphData({ payload: '__COMMENT__' })).replace(
      '__COMMENT__',
      '\\u003c!-- safe -->',
    );
    const okFile = path.join(dir, 'ok-comment.html');
    fs.writeFileSync(okFile, buildMinimalSingleFileHtml(escapedJson));
    const okReport = validateGuide(okFile);
    assert.equal(okReport.errors, 0, JSON.stringify(okReport.issues));
  });
});

test('isInsideDir handles symlinked baseDir (macOS /private/var pattern), traversal, symlinks, and broken symlinks', () => {
  withTempDir((dir) => {
    const realBase = path.join(dir, 'real-base');
    const linkBase = path.join(dir, 'link-base');
    const outsideDir = path.join(dir, 'outside');
    fs.mkdirSync(path.join(realBase, 'sub'), { recursive: true });
    fs.mkdirSync(outsideDir, { recursive: true });
    fs.writeFileSync(path.join(outsideDir, 'secret.txt'), 'secret');
    fs.writeFileSync(path.join(realBase, 'sub', 'ok.json'), '{}');

    fs.symlinkSync(realBase, linkBase);
    fs.symlinkSync(path.join(outsideDir, 'secret.txt'), path.join(realBase, 'escape-file.json'));
    fs.symlinkSync(outsideDir, path.join(realBase, 'escape-dir'));
    fs.symlinkSync(path.join(realBase, 'sub'), path.join(realBase, 'safe-link'));
    fs.symlinkSync(path.join(outsideDir, 'does-not-exist.json'), path.join(realBase, 'broken-link.json'));

    assert.equal(isInsideDir(linkBase, '.'), true);
    assert.equal(isInsideDir(linkBase, './sub/ok.json'), true);
    assert.equal(isInsideDir(linkBase, './sub/new-dir/future.json'), true);
    assert.equal(isInsideDir(linkBase, './safe-link/ok.json'), true);

    assert.equal(isInsideDir(linkBase, '../outside/secret.txt'), false);
    assert.equal(isInsideDir(linkBase, '../outside/nonexistent.json'), false);
    assert.equal(isInsideDir(linkBase, '/etc/passwd'), false);
    assert.equal(isInsideDir(linkBase, './escape-file.json'), false);
    assert.equal(isInsideDir(linkBase, './escape-dir/nonexistent.json'), false);
    assert.equal(isInsideDir(linkBase, './broken-link.json'), false);
    assert.equal(isInsideDir(linkBase, './broken-link.json/child.json'), false);
    assert.equal(isInsideDir(path.join(dir, 'nonexistent-base'), './a.json'), false);
    assert.equal(isInsideDir(linkBase, null), false);
  });
});

test('manifest.json and <script src> block ../ and symlink traversal and report containment errors before missing', () => {
  withTempDir((dir) => {
    const guideDir = path.join(dir, 'guide');
    const outsideDir = path.join(dir, 'outside');
    fs.mkdirSync(path.join(guideDir, 'data', 'scenarios'), { recursive: true });
    fs.mkdirSync(outsideDir, { recursive: true });
    fs.writeFileSync(path.join(outsideDir, 'outside.json'), JSON.stringify({ id: 'ext', steps: [] }));
    fs.writeFileSync(path.join(outsideDir, 'evil.js'), 'window.location.protocol === "file:";');
    fs.symlinkSync(path.join(outsideDir, 'outside.json'), path.join(guideDir, 'data', 'scenarios', 'sym.json'));
    fs.symlinkSync(path.join(outsideDir, 'missing.json'), path.join(guideDir, 'data', 'scenarios', 'broken.json'));
    fs.symlinkSync(path.join(outsideDir, 'evil.js'), path.join(guideDir, 'sym-evil.js'));
    fs.writeFileSync(
      path.join(guideDir, 'app.mjs'),
      `if (window.location.protocol === 'file:') { console.log('npx -y http-server'); }`,
    );

    fs.writeFileSync(
      path.join(guideDir, 'index.html'),
      `<!DOCTYPE html><html lang="en"><head></head><body><svg><defs><g id="icon-spa"></g></defs><text font-size="12">Hi</text></svg><script type="module" src="./app.mjs?v=2#init"></script><script src="../outside/evil.js"></script><script src="./sym-evil.js"></script></body></html>`,
    );
    fs.writeFileSync(
      path.join(guideDir, 'data', 'manifest.json'),
      JSON.stringify({
        nodes: [{ id: 'spa', icon: 'icon-spa' }],
        edges: [],
        scenarios: [
          { id: 's1', file: '../outside/outside.json' },
          { id: 's2', file: '../outside/nonexistent.json' },
          { id: 's3', file: './data/scenarios/sym.json' },
          { id: 's4', file: './data/scenarios/broken.json' },
        ],
      }),
    );

    const report = validateGuide(path.join(guideDir, 'index.html'), { mode: 'multi-file' });
    const gde004 = report.issues.filter((i) => i.id === 'GDE-004' && i.severity === 'error');
    for (const ref of [
      '../outside/outside.json',
      '../outside/nonexistent.json',
      './data/scenarios/sym.json',
      './data/scenarios/broken.json',
    ]) {
      const match = gde004.find((i) => i.message.includes(ref));
      assert.ok(match, `expected GDE-004 containment error for ${ref}, got ${JSON.stringify(gde004)}`);
      assert.match(match.message, /path escapes guide directory/);
      assert.doesNotMatch(match.message, /^Missing scenario JSON file/);
    }
    assert.ok(
      gde004.some((i) => i.message.includes('../outside/evil.js') && i.message.includes('path escapes guide directory')),
      JSON.stringify(gde004),
    );
    assert.ok(
      gde004.some((i) => i.message.includes('./sym-evil.js') && i.message.includes('path escapes guide directory')),
      JSON.stringify(gde004),
    );
    // ./app.mjs?v=2#init was stripped and loaded cleanly, so file:// guard is satisfied
    assert.ok(!gde004.some((i) => i.message.includes("window.location.protocol === 'file:'")), JSON.stringify(gde004));

    // Also verify local <script src="../outside/evil.js"> is surfaced in single-file mode (GDE-003)
    const singlePath = path.join(guideDir, 'single.html');
    fs.writeFileSync(
      singlePath,
      buildMinimalSingleFileHtml(JSON.stringify(makeValidGraphData()), {
        extraHead: '<script src="../outside/evil.js"></script>',
      }),
    );
    const singleReport = validateGuide(singlePath, { mode: 'single-file' });
    assert.ok(
      singleReport.issues.some(
        (i) => i.id === 'GDE-003' && i.message.includes('../outside/evil.js') && i.message.includes('path escapes guide directory'),
      ),
      JSON.stringify(singleReport.issues),
    );
  });
});

test('protocol-relative URLs (//etc/passwd, //cdn.example.com/lib.js) are rejected in both single-file and multi-file modes without reading filesystem', () => {
  withTempDir((dir) => {
    const validJson = JSON.stringify(makeValidGraphData());
    const singleFile = path.join(dir, 'single.html');
    fs.writeFileSync(
      singleFile,
      buildMinimalSingleFileHtml(validJson, {
        extraHead:
          '<script src="//etc/passwd"></script><script src=" //cdn.example.com/lib.js "></script><link rel="stylesheet" href="//cdn.example.com/style.css">',
      }),
    );
    const singleSnap = scanGuide(singleFile, 'single-file');
    assert.equal(singleSnap.localModuleCode, '');
    assert.deepEqual(singleSnap.localScriptErrors, []);
    const singleReport = validateGuide(singleFile, { mode: 'single-file' });
    const gde003 = singleReport.issues.filter((i) => i.id === 'GDE-003' && i.severity === 'error');
    assert.ok(gde003.some((i) => i.message.includes('//etc/passwd')), JSON.stringify(gde003));
    assert.ok(gde003.some((i) => i.message.includes('//cdn.example.com/lib.js')), JSON.stringify(gde003));
    assert.ok(gde003.some((i) => i.message.includes('//cdn.example.com/style.css')), JSON.stringify(gde003));

    const multiDir = path.join(dir, 'multi');
    fs.mkdirSync(path.join(multiDir, 'data', 'scenarios'), { recursive: true });
    fs.writeFileSync(path.join(multiDir, 'app.mjs'), `if (window.location.protocol === 'file:') {}`);
    fs.writeFileSync(
      path.join(multiDir, 'index.html'),
      `<!DOCTYPE html><html lang="en"><head><script src="//etc/passwd"></script><script src="//cdn.example.com/lib.js"></script><link rel="stylesheet" href="//cdn.example.com/style.css"></head><body><svg><defs><g id="icon-spa"></g></defs><text font-size="12">Hi</text></svg><script type="module" src="./app.mjs"></script></body></html>`,
    );
    fs.writeFileSync(
      path.join(multiDir, 'data', 'manifest.json'),
      JSON.stringify({ nodes: [{ id: 'spa', icon: 'icon-spa' }], edges: [], scenarios: [] }),
    );
    const multiSnap = scanGuide(path.join(multiDir, 'index.html'), 'multi-file');
    assert.ok(!multiSnap.localModuleCode.includes('root:'));
    const multiReport = validateGuide(path.join(multiDir, 'index.html'), { mode: 'multi-file' });
    const gde004 = multiReport.issues.filter((i) => i.id === 'GDE-004' && i.severity === 'error');
    assert.ok(gde004.some((i) => i.message.includes('//etc/passwd')), JSON.stringify(gde004));
    assert.ok(gde004.some((i) => i.message.includes('//cdn.example.com/lib.js')), JSON.stringify(gde004));
    assert.ok(gde004.some((i) => i.message.includes('//cdn.example.com/style.css')), JSON.stringify(gde004));
  });
});

test('GDE-006 rejects cited repository paths whose symlink escapes repoRoot', () => {
  withTempDir((dir) => {
    const repoDir = path.join(dir, 'repo');
    const outsideDir = path.join(dir, 'outside');
    fs.mkdirSync(path.join(repoDir, 'src'), { recursive: true });
    fs.mkdirSync(outsideDir, { recursive: true });
    fs.writeFileSync(path.join(outsideDir, 'secret.ts'), 'export const s = 1;');
    fs.writeFileSync(path.join(repoDir, 'install.sh'), '#!/bin/sh');
    fs.symlinkSync(path.join(outsideDir, 'secret.ts'), path.join(repoDir, 'src', 'leaked.ts'));

    const data = makeValidGraphData(
      { runtimeCode: 'src/leaked.ts', iacOrConfigCode: 'install.sh' },
      { code: 'src/leaked.ts' },
    );
    const guideFile = path.join(dir, 'index.html');
    fs.writeFileSync(guideFile, buildMinimalSingleFileHtml(JSON.stringify(data)));

    const report = validateGuide(guideFile, { repo: repoDir });
    const gde006 = report.issues.filter((i) => i.id === 'GDE-006' && i.severity === 'error');
    assert.ok(
      gde006.some((i) => i.message.includes('src/leaked.ts') && i.message.includes('escapes repository root')),
      JSON.stringify(gde006),
    );
  });
});

test('single-file-starter.html sanitizes SVG coordinates, escapes single quotes, and guards getTotalLength()', () => {
  const starterSrc = fs.readFileSync(STARTER_HTML, 'utf8');
  assert.match(starterSrc, /\.replace\(\/'\/g,\s*'&#39;'\)/);
  assert.match(starterSrc, /const num = \(v\) => \(Number\.isFinite\(Number\(v\)\) \? Number\(v\) : 0\);/);
  assert.match(starterSrc, /transform="translate\(\$\{num\(n\.x\)\}, \$\{num\(n\.y\)\}\)"/);
  assert.match(starterSrc, /Array\.isArray\(pts\)/);
  assert.match(starterSrc, /Array\.isArray\(pt\)/);
  assert.match(starterSrc, /const len = x\.el\.getTotalLength\(\);\s*if \(!Number\.isFinite\(len\) \|\| len <= 0\) return;/);

  const escapeMatch = starterSrc.match(/const escapeHtml = [\s\S]*?\);\n/);
  const numMatch = starterSrc.match(/const num = [^\n]+;/);
  const orthoMatch = starterSrc.match(/const buildRoundedOrthoPath = [\s\S]*?\n    \};/);
  assert.ok(escapeMatch && numMatch && orthoMatch, 'expected helper functions in starter template');

  const helpers = new Function(`${escapeMatch[0]}\n${numMatch[0]}\n${orthoMatch[0]}\nreturn { escapeHtml, num, buildRoundedOrthoPath };`)();
  assert.equal(helpers.escapeHtml(`a'b"c<d>&`), 'a&#39;b&quot;c&lt;d&gt;&amp;');
  assert.equal(helpers.num('42.5'), 42.5);
  assert.equal(helpers.num('10) onload=alert(1)'), 0);
  assert.equal(helpers.num(Infinity), 0);
  assert.equal(helpers.num(NaN), 0);
  assert.equal(helpers.buildRoundedOrthoPath(null), '');
  assert.equal(helpers.buildRoundedOrthoPath(['bad', [1, 2]]), '');
  assert.equal(
    helpers.buildRoundedOrthoPath([
      ['10', '20" onclick="alert(1)'],
      [Infinity, 30],
    ]),
    'M 10 0 L 0 30',
  );
});

test('package.json engines parity specifies Node >=20.0.0 for both JS skills and version 1.0.0 for interactive-architecture-guide', () => {
  const iagPkg = JSON.parse(fs.readFileSync(path.join(SKILL_ROOT, 'package.json'), 'utf8'));
  const rcPkg = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'skills', 'repo-context', 'package.json'), 'utf8'));
  assert.equal(iagPkg.engines?.node, '>=20.0.0');
  assert.equal(rcPkg.engines?.node, '>=20.0.0');
  assert.equal(iagPkg.version, '1.0.0');
});

test('isExternalUri and GDE-003/GDE-004 reject data:, file:, javascript:, blob:, ftp:, HTML-entity URIs, and backslash-relative URLs', () => {
  const badUris = [
    'data:text/javascript,alert(1)',
    'file:///etc/passwd',
    'javascript:alert(1)',
    'blob:https://example.com/abc',
    'ftp://files.example.com/lib.js',
    'https&#58;//evil.com/x.js',
    'https&#x3a;//evil.com/x.js',
    'java&Tab;script&colon;alert(1)',
    '&sol;&sol;evil.com/x.js',
    '&bsol;&bsol;evil.com/x.js',
    '\\\\evil.com/share/x.js',
    '\t\n https://evil.com/x.js',
  ];
  for (const uri of badUris) {
    assert.equal(isExternalUri(uri), true, `expected isExternalUri(${JSON.stringify(uri)}) === true`);
  }
  for (const local of ['./app.mjs', 'js/app.mjs', '../outside/evil.js', '', null, undefined]) {
    assert.equal(isExternalUri(local), false, `expected isExternalUri(${JSON.stringify(local)}) === false`);
  }

  withTempDir((dir) => {
    const scriptTags = badUris.map((u) => `<script src="${u}"></script>`).join('');
    const styleTags = '<link rel="stylesheet" href="data:text/css,body{}"><link rel="stylesheet" href="https&#58;//evil.com/a.css"><link rel="stylesheet" href="\\\\evil.com/a.css">';
    const validJson = JSON.stringify(makeValidGraphData());

    const singlePath = path.join(dir, 'single.html');
    fs.writeFileSync(singlePath, buildMinimalSingleFileHtml(validJson, { extraHead: `${scriptTags}${styleTags}` }));
    const singleReport = validateGuide(singlePath, { mode: 'single-file' });
    const gde003 = singleReport.issues.filter((i) => i.id === 'GDE-003' && i.severity === 'error');
    for (const uri of badUris) {
      assert.ok(gde003.some((i) => i.message.includes(uri)), `single-file GDE-003 missing ${uri}: ${JSON.stringify(gde003)}`);
    }
    assert.ok(gde003.some((i) => i.message.includes('data:text/css,body{}')), JSON.stringify(gde003));
    assert.ok(gde003.some((i) => i.message.includes('https&#58;//evil.com/a.css')), JSON.stringify(gde003));
    assert.ok(gde003.some((i) => i.message.includes('\\\\evil.com/a.css')), JSON.stringify(gde003));

    const multiDir = path.join(dir, 'multi');
    fs.mkdirSync(path.join(multiDir, 'data'), { recursive: true });
    fs.writeFileSync(path.join(multiDir, 'app.mjs'), `if (window.location.protocol === 'file:') {}`);
    fs.writeFileSync(
      path.join(multiDir, 'data', 'manifest.json'),
      JSON.stringify({ nodes: [{ id: 'spa', icon: 'icon-spa' }], edges: [], scenarios: [] }),
    );
    fs.writeFileSync(
      path.join(multiDir, 'index.html'),
      `<!DOCTYPE html><html lang="en"><head>${scriptTags}${styleTags}</head><body><svg><defs><g id="icon-spa"></g></defs><text font-size="12">Hi</text></svg><script type="module" src="./app.mjs"></script></body></html>`,
    );
    const multiReport = validateGuide(path.join(multiDir, 'index.html'), { mode: 'multi-file' });
    const gde004 = multiReport.issues.filter((i) => i.id === 'GDE-004' && i.severity === 'error');
    for (const uri of badUris) {
      assert.ok(gde004.some((i) => i.message.includes(uri)), `multi-file GDE-004 missing ${uri}: ${JSON.stringify(gde004)}`);
    }
  });
});

test('missing local <script src> emits localScriptErrors under GDE-003 and GDE-004', () => {
  withTempDir((dir) => {
    const singlePath = path.join(dir, 'single.html');
    fs.writeFileSync(
      singlePath,
      buildMinimalSingleFileHtml(JSON.stringify(makeValidGraphData()), {
        extraHead: '<script src="./does-not-exist.js"></script>',
      }),
    );
    const singleReport = validateGuide(singlePath, { mode: 'single-file' });
    assert.ok(
      singleReport.issues.some((i) => i.id === 'GDE-003' && i.message.includes('./does-not-exist.js') && i.message.includes('file not found')),
      JSON.stringify(singleReport.issues),
    );

    const multiDir = path.join(dir, 'multi');
    fs.mkdirSync(path.join(multiDir, 'data'), { recursive: true });
    fs.writeFileSync(path.join(multiDir, 'app.mjs'), `if (window.location.protocol === 'file:') {}`);
    fs.writeFileSync(
      path.join(multiDir, 'data', 'manifest.json'),
      JSON.stringify({ nodes: [{ id: 'spa', icon: 'icon-spa' }], edges: [], scenarios: [] }),
    );
    fs.writeFileSync(
      path.join(multiDir, 'index.html'),
      `<!DOCTYPE html><html lang="en"><head></head><body><svg><defs><g id="icon-spa"></g></defs><text font-size="12">Hi</text></svg><script type="module" src="./app.mjs"></script><script src="./ghost.js"></script></body></html>`,
    );
    const multiReport = validateGuide(path.join(multiDir, 'index.html'), { mode: 'multi-file' });
    assert.ok(
      multiReport.issues.some((i) => i.id === 'GDE-004' && i.message.includes('./ghost.js') && i.message.includes('file not found')),
      JSON.stringify(multiReport.issues),
    );
  });
});

test('extractScriptBlocks sequential cursor handles 6000 unclosed <script> tags and nested <script> string literals in linear time (< 100ms)', () => {
  withTempDir((dir) => {
    // 1. 6000 unclosed <script>x blocks + external script in <head>
    const unclosedPath = path.join(dir, 'unclosed.html');
    fs.writeFileSync(
      unclosedPath,
      `<!DOCTYPE html><html lang="en"><head><script src="https://evil.com/x.js"></script></head><body>${'<script>x'.repeat(6000)}</body></html>`,
    );
    const t0 = performance.now();
    const unclosedReport = validateGuide(unclosedPath, { mode: 'single-file' });
    const elapsed1 = performance.now() - t0;
    assert.ok(elapsed1 < 100, `unclosed 6000 <script> scan took ${elapsed1.toFixed(1)}ms (expected < 100ms)`);
    assert.ok(
      unclosedReport.issues.some((i) => i.id === 'GDE-005' && /unclosed <script>/i.test(i.message)),
      JSON.stringify(unclosedReport.issues),
    );
    assert.ok(
      unclosedReport.issues.some((i) => i.id === 'GDE-003' && i.message.includes('https://evil.com/x.js')),
      JSON.stringify(unclosedReport.issues),
    );

    // 2. Single closed <script> containing 6000 literal "<script>" tokens inside a JS string
    const nestedPath = path.join(dir, 'nested.html');
    const nestedScript = `<script>const s='${'<script>'.repeat(6000)}';</script>`;
    fs.writeFileSync(
      nestedPath,
      buildMinimalSingleFileHtml(JSON.stringify(makeValidGraphData()), { extraScripts: nestedScript }),
    );
    const t1 = performance.now();
    const nestedSnap = scanGuide(nestedPath, 'single-file');
    const nestedReport = validateGuide(nestedPath, { mode: 'single-file' });
    const elapsed2 = performance.now() - t1;
    assert.ok(elapsed2 < 100, `nested <script> literal scan took ${elapsed2.toFixed(1)}ms (expected < 100ms)`);
    assert.deepEqual(nestedSnap.inlineSyntaxErrors, []);
    assert.deepEqual(nestedSnap.unclosedScripts, []);
    assert.equal(nestedReport.errors, 0, JSON.stringify(nestedReport.issues));
  });
});

test('N-03: query-only, hash-only, and whitespace-only local <script src> emit invalid local script path errors', () => {
  const badSrcs = ['?query', '#hash', '   ', ' ?v=1#top ', '\t#frag'];
  withTempDir((dir) => {
    const scriptTags = badSrcs.map((src) => `<script src="${src}"></script>`).join('');
    const singlePath = path.join(dir, 'single.html');
    fs.writeFileSync(
      singlePath,
      buildMinimalSingleFileHtml(JSON.stringify(makeValidGraphData()), { extraHead: scriptTags }),
    );
    const singleReport = validateGuide(singlePath, { mode: 'single-file' });
    const gde003 = singleReport.issues.filter((i) => i.id === 'GDE-003' && i.severity === 'error');
    for (const src of badSrcs) {
      assert.ok(
        gde003.some((i) => i.message.includes(`src="${src}"`) && i.message.includes('invalid local script path')),
        `single-file GDE-003 missing invalid local script path for ${JSON.stringify(src)}: ${JSON.stringify(gde003)}`,
      );
    }

    const multiDir = path.join(dir, 'multi');
    fs.mkdirSync(path.join(multiDir, 'data'), { recursive: true });
    fs.writeFileSync(path.join(multiDir, 'app.mjs'), `if (window.location.protocol === 'file:') {}`);
    fs.writeFileSync(
      path.join(multiDir, 'data', 'manifest.json'),
      JSON.stringify({ nodes: [{ id: 'spa', icon: 'icon-spa' }], edges: [], scenarios: [] }),
    );
    fs.writeFileSync(
      path.join(multiDir, 'index.html'),
      `<!DOCTYPE html><html lang="en"><head>${scriptTags}</head><body><svg><defs><g id="icon-spa"></g></defs><text font-size="12">Hi</text></svg><script type="module" src=" ./app.mjs ?v=2#init "></script></body></html>`,
    );
    const multiReport = validateGuide(path.join(multiDir, 'index.html'), { mode: 'multi-file' });
    const gde004 = multiReport.issues.filter((i) => i.id === 'GDE-004' && i.severity === 'error');
    for (const src of badSrcs) {
      assert.ok(
        gde004.some((i) => i.message.includes(`src="${src}"`) && i.message.includes('invalid local script path')),
        `multi-file GDE-004 missing invalid local script path for ${JSON.stringify(src)}: ${JSON.stringify(gde004)}`,
      );
    }
    // Trimmed space before ?v=2#init still resolves ./app.mjs and satisfies the file:// guard
    assert.ok(!gde004.some((i) => i.message.includes("window.location.protocol === 'file:'")), JSON.stringify(gde004));
  });
});
