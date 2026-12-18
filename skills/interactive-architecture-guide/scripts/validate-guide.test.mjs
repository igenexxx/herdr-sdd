import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { validateGuide } from './validate-guide.mjs';

const SKILL_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const STARTER_HTML = path.join(SKILL_ROOT, 'templates', 'single-file-starter.html');

const withTempDir = (fn) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'iag-test-'));
  try {
    return fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
};

test('default English starter passes with 0 errors and 0 warnings', () => {
  const report = validateGuide(STARTER_HTML);
  assert.equal(report.expectedLang, 'en');
  assert.equal(report.mode, 'single-file');
  assert.equal(report.errors, 0, JSON.stringify(report.issues));
  assert.equal(report.warnings, 0, JSON.stringify(report.issues));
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

test('single-file mode rejects external CDN scripts, fetch(), and html-in-canvas (GDE-003)', () => {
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
      .replace("icon: 'icon-dynamodb'", "icon: 'icon-missing'")
      .replace("to: 'ddb'", "to: 'ghost_node'");
    const entry = path.join(dir, 'index.html');
    fs.writeFileSync(entry, html);

    const report = validateGuide(entry, { repo: repoDir });
    const ids = new Set(report.issues.map((i) => i.id));
    assert.ok(ids.has('GDE-005'), JSON.stringify(report.issues));
    assert.ok(ids.has('GDE-006'), JSON.stringify(report.issues));
  });
});
