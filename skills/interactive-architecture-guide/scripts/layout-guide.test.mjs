import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { compileGuideFile, compileGuideModel } from './layout-guide.mjs';
import { LayoutEngineError, LayoutModelError } from './lib/errors.mjs';
import {
  CANVAS_PAD,
  GROUP_PAD,
  NODE_H,
  NODE_W,
  ROOT_CONTAINER_ID,
  computeLcaContainer,
  findNodeOverlaps,
  layoutBuiltin,
  layoutModel,
} from './lib/layout-engine.mjs';
import { GUIDE_RUNTIME_JS } from './lib/guide-assets.mjs';
import { VALID_ID_RE } from './lib/model-ast.mjs';
import { detectModelFormat, parseD2, parseJsonModel, parseLikeC4, parseModel } from './lib/model-parsers.mjs';
import { scanGuide } from './lib/parser.mjs';
import { validateGuide } from './validate-guide.mjs';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(SCRIPT_DIR, '..', '..', '..');
const CLI_PATH = path.join(SCRIPT_DIR, 'layout-guide.mjs');

const withTempDir = async (fn) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'iag-layout-test-'));
  try {
    return await fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
};

const SAMPLE_D2 = `
# Production Order Architecture
title: "Order Processing Platform"
direction: right

client: "Web SPA #1" { icon: spa; subtitle: "React Client"; color: "#232F3E" }

vpc: "AWS VPC" {
  public: "Public Tier" {
    api: "API Gateway" { icon: apigw; subtitle: "REST Edge" }
  }
  private: "Private Tier" {
    worker: "Order Lambda" { icon: lambda; subtitle: "Node 20" }
    db: "DynamoDB" { icon: dynamodb; subtitle: "Orders Table" }
    worker -> db: "PutItem"
  }
  public.api -> private.worker: "Invoke"
}

client -> vpc.public.api: "HTTPS"
`;

const SAMPLE_LIKEC4 = `
// LikeC4 Architecture Model
/* Multi-line
   block comment */
specification {
  element webapp
  element service
  element database
}

model {
  title 'Payments Platform'
  spa = webapp 'Checkout SPA' 'Browser UI'
  cloud = system 'Payments Cloud' {
    api = service 'Payments API' {
      icon 'apigw'
      subtitle 'REST Gateway'
    }
    ledger = database 'Ledger DB' {
      subtitle 'PostgreSQL'
    }
    queue = queue 'Settlement SQS'
    api -> ledger 'writes'
    api -[retry]-> queue 'enqueues'
  }
  spa -> cloud.api 'HTTPS JSON'
}

views {
  view index { include * }
}
`;

const buildSixteenNodeModel = () => ({
  title: '16-Node Multi-Group Cloud Platform',
  lang: 'en',
  groups: [
    { id: 'edge', label: 'Edge Clients', parentId: null },
    { id: 'aws', label: 'AWS Production VPC', parentId: null },
    { id: 'ingress', label: 'Ingress Tier', parentId: 'aws' },
    { id: 'compute', label: 'Compute Services', parentId: 'aws' },
    { id: 'data', label: 'Data & Events', parentId: 'aws' },
  ],
  nodes: [
    { id: 'spa', title: 'Web SPA', subtitle: 'Browser', icon: 'spa', groupId: 'edge' },
    { id: 'cli', title: 'Operator CLI', subtitle: 'Terminal', icon: 'ide', groupId: 'edge' },
    { id: 'partner', title: 'Partner Peer', subtitle: 'Webhook', icon: 'a2a', groupId: 'edge' },
    { id: 'cdn', title: 'Edge Router', subtitle: 'TLS', icon: 'privatelink', groupId: 'ingress' },
    { id: 'auth', title: 'Cognito Auth', subtitle: 'JWT', icon: 'cognito', groupId: 'ingress' },
    { id: 'apigw', title: 'API Gateway', subtitle: 'REST', icon: 'apigw', groupId: 'ingress' },
    { id: 'orders', title: 'Orders Service', subtitle: 'Lambda', icon: 'lambda', groupId: 'compute' },
    { id: 'billing', title: 'Billing Service', subtitle: 'Lambda', icon: 'lambda', groupId: 'compute' },
    { id: 'search', title: 'AI Search', subtitle: 'Bedrock', icon: 'bedrock', groupId: 'compute' },
    { id: 'worker', title: 'Async Worker', subtitle: 'ECS Task', icon: 'runtime', groupId: 'compute' },
    { id: 'kms', title: 'KMS Keys', subtitle: 'Envelope', icon: 'kms', groupId: 'compute' },
    { id: 'ddb', title: 'Orders DB', subtitle: 'DynamoDB', icon: 'dynamodb', groupId: 'data' },
    { id: 'cache', title: 'Session Cache', subtitle: 'Memory', icon: 'memory', groupId: 'data' },
    { id: 'bus', title: 'EventBridge', subtitle: 'Domain Bus', icon: 'eventbridge', groupId: 'data' },
    { id: 'queue', title: 'Retry SQS', subtitle: 'DLQ', icon: 'sqs', groupId: 'data' },
    { id: 's3', title: 'Audit Bucket', subtitle: 'S3', icon: 's3', groupId: 'data' },
  ],
  edges: [
    { id: 'e1', from: 'spa', to: 'cdn', label: 'HTTPS' },
    { id: 'e2', from: 'cli', to: 'apigw', label: 'mTLS' },
    { id: 'e3', from: 'partner', to: 'cdn', label: 'Webhook' },
    { id: 'e4', from: 'cdn', to: 'auth', label: 'Verify' },
    { id: 'e5', from: 'cdn', to: 'apigw', label: 'Route' },
    { id: 'e6', from: 'auth', to: 'apigw', label: 'Claims' },
    { id: 'e7', from: 'apigw', to: 'orders', label: 'POST' },
    { id: 'e8', from: 'apigw', to: 'billing', label: 'Charge' },
    { id: 'e9', from: 'apigw', to: 'search', label: 'Query' },
    { id: 'e10', from: 'orders', to: 'ddb', label: 'PutItem' },
    { id: 'e11', from: 'orders', to: 'bus', label: 'OrderCreated' },
    { id: 'e12', from: 'billing', to: 'kms', label: 'Sign' },
    { id: 'e13', from: 'billing', to: 'ddb', label: 'Update' },
    { id: 'e14', from: 'search', to: 'cache', label: 'Lookup' },
    { id: 'e15', from: 'bus', to: 'queue', label: 'Fanout' },
    { id: 'e16', from: 'queue', to: 'worker', label: 'Consume', isRetry: true },
    { id: 'e17', from: 'worker', to: 's3', label: 'Archive' },
    { id: 'e18', from: 'worker', to: 'ddb', label: 'Sync' },
  ],
});

test('D2 parser handles comments, nested groups, node attrs, dotted qualified paths, and scoped edges', () => {
  const model = parseD2(SAMPLE_D2);
  assert.equal(model.title, 'Order Processing Platform');
  assert.equal(model.direction, 'RIGHT');
  assert.deepEqual(
    model.groups.map((g) => ({ id: g.id, parentId: g.parentId })),
    [
      { id: 'vpc', parentId: null },
      { id: 'vpc.public', parentId: 'vpc' },
      { id: 'vpc.private', parentId: 'vpc' },
    ],
  );
  assert.equal(model.nodes.length, 4);
  const client = model.nodes.find((n) => n.id === 'client');
  assert.equal(client.title, 'Web SPA #1');
  assert.equal(client.color, '#232F3E');
  assert.equal(client.icon, 'icon-spa');

  const api = model.nodes.find((n) => n.id === 'vpc.public.api');
  assert.equal(api.groupId, 'vpc.public');
  assert.equal(api.icon, 'icon-gateway');
  assert.equal(api.subtitle, 'REST Edge');

  assert.deepEqual(
    model.edges.map((e) => [e.from, e.to, e.label]),
    [
      ['vpc.private.worker', 'vpc.private.db', 'PutItem'],
      ['vpc.public.api', 'vpc.private.worker', 'Invoke'],
      ['client', 'vpc.public.api', 'HTTPS'],
    ],
  );
});

test('LikeC4 parser handles comments, specification/views skipping, typed elements, nested containers, and edges', () => {
  const model = parseLikeC4(SAMPLE_LIKEC4);
  assert.equal(model.title, 'Payments Platform');
  assert.deepEqual(model.groups, [{ id: 'cloud', label: 'Payments Cloud', parentId: null }]);
  assert.equal(model.nodes.length, 4);
  const spa = model.nodes.find((n) => n.id === 'spa');
  assert.equal(spa.icon, 'icon-spa');
  assert.equal(spa.subtitle, 'Browser UI');
  const ledger = model.nodes.find((n) => n.id === 'cloud.ledger');
  assert.equal(ledger.icon, 'icon-dynamodb');
  assert.equal(ledger.groupId, 'cloud');
  const queue = model.nodes.find((n) => n.id === 'cloud.queue');
  assert.equal(queue.icon, 'icon-sqs');
  const retryEdge = model.edges.find((e) => e.to === 'cloud.queue');
  assert.equal(retryEdge.isRetry, true);
  assert.equal(retryEdge.label, 'enqueues');
});

test('JSON parser validates schema, maps unknown icons to icon-service, and auto-detects formats', () => {
  assert.equal(detectModelFormat('a: "A"', 'arch.d2'), 'd2');
  assert.equal(detectModelFormat('model {}', 'arch.c4'), 'likec4');
  assert.equal(detectModelFormat('model {}', 'arch.likec4'), 'likec4');
  assert.equal(detectModelFormat('{}', 'arch.json'), 'json');
  assert.equal(detectModelFormat('{"nodes":[]}'), 'json');
  assert.equal(detectModelFormat('model {\n a = service "A"\n}'), 'likec4');

  const model = parseJsonModel(
    JSON.stringify({
      title: 'Custom JSON Graph',
      nodes: [
        { id: 'n1', title: 'Custom Widget', icon: 'completely-unknown-icon' },
        { id: 'n2', label: 'Store', icon: 'dynamodb' },
      ],
      edges: [{ source: 'n1', target: 'n2', label: 'writes' }],
    }),
  );
  assert.equal(model.nodes[0].icon, 'icon-service');
  assert.equal(model.nodes[1].icon, 'icon-dynamodb');
  assert.equal(model.edges[0].from, 'n1');
  assert.equal(model.edges[0].to, 'n2');
});

test('parsers fail closed with LayoutModelError on oversized inputs, >200 nodes, bad braces, invalid/dup IDs, cycles, and dangling edges', () => {
  const bigD2 = `a: "A"\n# ${'x'.repeat(512 * 1024 + 64)}`;
  assert.throws(() => parseD2(bigD2), LayoutModelError);
  assert.throws(() => parseLikeC4(`model { a = service 'A' } // ${'x'.repeat(512 * 1024 + 64)}`), LayoutModelError);
  assert.throws(() => parseJsonModel(`{"nodes":[{"id":"a"}],"pad":"${'x'.repeat(512 * 1024 + 64)}"}`), LayoutModelError);

  const over200Nodes = Array.from({ length: 201 }, (_, i) => `n${i}: "Node ${i}"`).join('\n');
  assert.throws(() => parseD2(over200Nodes), LayoutModelError);
  assert.throws(
    () => parseJsonModel(JSON.stringify({ nodes: Array.from({ length: 201 }, (_, i) => ({ id: `n${i}` })) })),
    LayoutModelError,
  );

  // Unclosed / mismatched braces & quotes
  assert.throws(() => parseD2('vpc: "VPC" {\n  api: "API"\n'), LayoutModelError);
  assert.throws(() => parseD2('api: "API"\n}'), LayoutModelError);
  assert.throws(() => parseD2('api: "unclosed'), LayoutModelError);
  assert.throws(() => parseLikeC4('model { a = service "A"'), LayoutModelError);
  assert.throws(() => parseLikeC4('model { a = service "A" } }'), LayoutModelError);
  assert.throws(() => parseLikeC4('/* unclosed comment\nmodel { a = service "A" }'), LayoutModelError);

  // Invalid IDs
  assert.throws(() => parseD2('-bad: "Bad"'), LayoutModelError);
  assert.throws(() => parseD2('bad id: "Bad"'), LayoutModelError);
  assert.throws(() => parseD2(`${'a'.repeat(65)}: "TooLong"`), LayoutModelError);
  assert.throws(() => parseD2('vpc..api: "EmptySeg"'), LayoutModelError);
  assert.throws(() => parseJsonModel(JSON.stringify({ nodes: [{ id: 'bad/path' }] })), LayoutModelError);

  // Duplicate IDs & group-node collisions
  assert.throws(() => parseD2('api: "A"\napi: "B"'), LayoutModelError);
  assert.throws(() => parseLikeC4('model { a = service "A"\n a = service "B" }'), LayoutModelError);
  assert.throws(
    () => parseJsonModel(JSON.stringify({ groups: [{ id: 'g1' }], nodes: [{ id: 'g1' }] })),
    LayoutModelError,
  );

  // Cyclic group hierarchy
  assert.throws(
    () =>
      parseJsonModel(
        JSON.stringify({
          groups: [
            { id: 'g1', parentId: 'g2' },
            { id: 'g2', parentId: 'g1' },
          ],
          nodes: [{ id: 'n1', groupId: 'g1' }],
        }),
      ),
    LayoutModelError,
  );

  // Dangling edge endpoints (and edge pointing to a group ID instead of node)
  assert.throws(() => parseD2('a: "A"\na -> ghost: "fail"'), LayoutModelError);
  assert.throws(() => parseLikeC4('model { a = service "A"\n a -> ghost "fail" }'), LayoutModelError);
  assert.throws(() => parseD2('vpc: "VPC" { api: "API" }\nvpc.api -> vpc: "group-ref"'), LayoutModelError);
  assert.throws(
    () => parseJsonModel(JSON.stringify({ nodes: [{ id: 'a' }], edges: [{ from: 'a', to: 'missing' }] })),
    LayoutModelError,
  );
  assert.throws(() => parseJsonModel(JSON.stringify({ nodes: [], edges: [] })), LayoutModelError);
});

test('builtin layout satisfies strict zero-overlap and nested group containment invariants on a 16-node multi-group graph (RIGHT & DOWN)', () => {
  const model = parseJsonModel(JSON.stringify(buildSixteenNodeModel()));
  for (const direction of ['RIGHT', 'DOWN']) {
    const layout = layoutBuiltin(model, { direction });
    assert.equal(layout.engineUsed, 'builtin');
    assert.equal(layout.nodes.length, 16);
    assert.equal(layout.groups.length, 5);

    // Zero overlaps across all 16 nodes
    assert.deepEqual(findNodeOverlaps(layout.nodes), [], `overlaps detected in ${direction} layout`);

    // Minimum dimensions & positive viewBox bounds
    for (const n of layout.nodes) {
      assert.ok(n.width >= 156, `node ${n.id} width ${n.width} < 156`);
      assert.ok(n.height >= 104, `node ${n.id} height ${n.height} < 104`);
      assert.ok(n.x >= 0 && n.y >= 0 && n.x + n.width <= layout.width && n.y + n.height <= layout.height);
    }

    // Strict parent group containment with padding clearance
    const groupMap = new Map(layout.groups.map((g) => [g.id, g]));
    for (const n of layout.nodes) {
      if (!n.groupId) continue;
      const g = groupMap.get(n.groupId);
      assert.ok(n.x >= g.x + GROUP_PAD.left - 0.5, `${n.id} left outside ${g.id}`);
      assert.ok(n.y >= g.y + GROUP_PAD.top - 0.5, `${n.id} top overlaps header of ${g.id}`);
      assert.ok(n.x + n.width <= g.x + g.width - GROUP_PAD.right + 0.5, `${n.id} right outside ${g.id}`);
      assert.ok(n.y + n.height <= g.y + g.height - GROUP_PAD.bottom + 0.5, `${n.id} bottom outside ${g.id}`);
    }
    for (const g of layout.groups) {
      if (!g.parentId) continue;
      const parent = groupMap.get(g.parentId);
      assert.ok(g.x >= parent.x + GROUP_PAD.left - 0.5 && g.y >= parent.y + GROUP_PAD.top - 0.5);
      assert.ok(g.x + g.width <= parent.x + parent.width - GROUP_PAD.right + 0.5);
      assert.ok(g.y + g.height <= parent.y + parent.height - GROUP_PAD.bottom + 0.5);
    }

    // Valid rounded orthogonal paths & finite midpoints
    for (const e of layout.edges) {
      assert.ok(e.points.length >= 2);
      assert.match(e.d, /^M /);
      assert.ok(Number.isFinite(e.labelPos.x) && Number.isFinite(e.labelPos.y));
    }

    // Deterministic output
    const second = layoutBuiltin(model, { direction });
    assert.deepEqual(layout, second);
  }
});

test('builtin layout handles cycles, self-loops, and disconnected nodes with zero overlaps', () => {
  const model = parseD2(`
    a: "Alpha" { icon: lambda }
    b: "Beta" { icon: sqs }
    c: "Gamma" { icon: dynamodb }
    orphan: "Standalone" { icon: s3 }
    a -> b: "forward"
    b -> c: "next"
    c -> a: "cycle-back"
    b -> b: "self-retry"
  `);
  const layout = layoutBuiltin(model, { direction: 'RIGHT' });
  assert.deepEqual(findNodeOverlaps(layout.nodes), []);
  assert.equal(layout.edges.length, 4);
  for (const e of layout.edges) {
    assert.ok(e.points.length >= 2);
    assert.match(e.d, /^M /);
  }
});

test('ELK adapter accumulates recursive container offsets and translates nested-group edges by true LCA container offset', async () => {
  await withTempDir(async (dir) => {
    // Mock ELK ESM module simulating INCLUDE_CHILDREN with 3 hierarchy levels:
    // root -> vpc (100, 80) -> public (30, 50) & private (300, 50)
    // Edges returned in their exact LCA container local frames:
    //   e_root: root -> vpc.public.api (LCA = root, offset 0, 0)
    //   e_sib:  vpc.public.api -> vpc.private.worker (LCA = vpc, offset 100, 80)
    //   e_deep: vpc.private.worker -> vpc.private.db (LCA = vpc.private, offset 400, 130)
    const mockElkPath = path.join(dir, 'mock-elk.mjs');
    fs.writeFileSync(
      mockElkPath,
      `export default class MockELK {
        async layout(graph) {
          if (graph.id !== '${ROOT_CONTAINER_ID}') {
            throw new Error('expected synthetic root ID ${ROOT_CONTAINER_ID}, got ' + graph.id);
          }
          if (graph.layoutOptions?.['elk.hierarchyHandling'] !== 'INCLUDE_CHILDREN') {
            throw new Error('missing INCLUDE_CHILDREN');
          }
          return {
            id: graph.id, x: 0, y: 0, width: 1280, height: 480,
            children: [
              { id: 'client', x: 40, y: 180, width: ${NODE_W}, height: ${NODE_H} },
              {
                id: 'vpc', x: 280, y: 80, width: 920, height: 320,
                children: [
                  {
                    id: 'vpc.public', x: 30, y: 50, width: 220, height: 220,
                    children: [
                      { id: 'vpc.public.api', x: 30, y: 50, width: ${NODE_W}, height: ${NODE_H} }
                    ],
                    edges: []
                  },
                  {
                    id: 'vpc.private', x: 300, y: 50, width: 580, height: 220,
                    children: [
                      { id: 'vpc.private.worker', x: 30, y: 50, width: ${NODE_W}, height: ${NODE_H} },
                      { id: 'vpc.private.db', x: 320, y: 50, width: ${NODE_W}, height: ${NODE_H} }
                    ],
                    edges: [
                      {
                        id: 'e_1',
                        sections: [{
                          startPoint: { x: 190, y: 104 },
                          bendPoints: [{ x: 255, y: 104 }, { x: 255, y: 104 }],
                          endPoint: { x: 320, y: 104 }
                        }]
                      }
                    ]
                  }
                ],
                edges: [
                  {
                    id: 'e_2',
                    sections: [{
                      startPoint: { x: 220, y: 154 },
                      bendPoints: [{ x: 275, y: 154 }, { x: 275, y: 154 }],
                      endPoint: { x: 330, y: 154 }
                    }]
                  }
                ]
              }
            ],
            edges: [
              {
                id: 'e_3',
                sections: [{
                  startPoint: { x: 200, y: 234 },
                  endPoint: { x: 340, y: 234 }
                }]
              }
            ]
          };
        }
      }\n`,
    );

    const model = parseD2(SAMPLE_D2);
    const groupMap = new Map(model.groups.map((g) => [g.id, g]));
    assert.equal(computeLcaContainer('vpc.private', 'vpc.private', groupMap), 'vpc.private');
    assert.equal(computeLcaContainer('vpc.public', 'vpc.private', groupMap), 'vpc');
    assert.equal(computeLcaContainer(null, 'vpc.public', groupMap), ROOT_CONTAINER_ID);

    const layout = await layoutModel(model, { engine: 'elk', elkModule: mockElkPath });
    assert.equal(layout.engineUsed, 'elk');
    assert.deepEqual(findNodeOverlaps(layout.nodes), []);

    // Check recursively accumulated absolute positions
    const byNode = new Map(layout.nodes.map((n) => [n.id, n]));
    const byGroup = new Map(layout.groups.map((g) => [g.id, g]));
    assert.deepEqual([byGroup.get('vpc').x, byGroup.get('vpc').y], [280, 80]);
    assert.deepEqual([byGroup.get('vpc.public').x, byGroup.get('vpc.public').y], [310, 130]);
    assert.deepEqual([byGroup.get('vpc.private').x, byGroup.get('vpc.private').y], [580, 130]);
    assert.deepEqual([byNode.get('vpc.public.api').x, byNode.get('vpc.public.api').y], [340, 180]);
    assert.deepEqual([byNode.get('vpc.private.worker').x, byNode.get('vpc.private.worker').y], [610, 180]);
    assert.deepEqual([byNode.get('vpc.private.db').x, byNode.get('vpc.private.db').y], [900, 180]);

    // Verify exact LCA-translated edge coordinates
    const byEdge = new Map(layout.edges.map((e) => [e.id, e]));
    // e_1: worker -> db inside vpc.private (+580, +130): start (770, 234) == worker right face (610+160), end (900, 234) == db left face
    assert.deepEqual(byEdge.get('e_1').points[0], [770, 234]);
    assert.deepEqual(byEdge.get('e_1').points[byEdge.get('e_1').points.length - 1], [900, 234]);
    // e_2: public.api -> private.worker across siblings inside vpc (+280, +80): start (500, 234) == api right face (340+160), end (610, 234) == worker left face
    assert.deepEqual(byEdge.get('e_2').points[0], [500, 234]);
    assert.deepEqual(byEdge.get('e_2').points[byEdge.get('e_2').points.length - 1], [610, 234]);
    // e_3: client -> vpc.public.api (root LCA, offset 0, 0): start (200, 234) == client right face, end (340, 234) == api left face
    assert.deepEqual(byEdge.get('e_3').points[0], [200, 234]);
    assert.deepEqual(byEdge.get('e_3').points[1], [340, 234]);

    // Also test auto mode picking up HERDR_ELK_MODULE env var
    const prevEnv = process.env.HERDR_ELK_MODULE;
    try {
      process.env.HERDR_ELK_MODULE = mockElkPath;
      const autoEnvLayout = await layoutModel(model, { engine: 'auto' });
      assert.equal(autoEnvLayout.engineUsed, 'elk');
    } finally {
      if (prevEnv === undefined) delete process.env.HERDR_ELK_MODULE;
      else process.env.HERDR_ELK_MODULE = prevEnv;
    }

    // auto mode falls back cleanly to builtin when ELK is unavailable
    const fallback = await layoutModel(model, { engine: 'auto', elkModule: path.join(dir, 'missing-elk.js') });
    assert.equal(fallback.engineUsed, 'builtin');

    // elk mode fails closed with actionable LayoutEngineError when ELK is unavailable
    await assert.rejects(
      () => layoutModel(model, { engine: 'elk', elkModule: path.join(dir, 'missing-elk.js') }),
      LayoutEngineError,
    );
  });
});

test('compiled single-file HTML from D2, LikeC4, and 50-node chain passes validate-guide --strict and repo GDE-006 with 0 errors and 0 warnings', async () => {
  await withTempDir(async (dir) => {
    // 1. D2 end-to-end
    const d2Res = await compileGuideModel(SAMPLE_D2, { format: 'd2', engine: 'builtin' });
    const d2HtmlPath = path.join(dir, 'd2-guide.html');
    fs.writeFileSync(d2HtmlPath, d2Res.html, 'utf8');
    const d2Report = validateGuide(d2HtmlPath, { lang: 'en', mode: 'single-file', repo: REPO_ROOT });
    assert.equal(d2Report.errors, 0, JSON.stringify(d2Report.issues));
    assert.equal(d2Report.warnings, 0, JSON.stringify(d2Report.issues));
    assert.ok(d2Report.bytes < 220000);
    assert.doesNotMatch(d2Res.html, /https?:\/\//i);
    assert.match(d2Res.html, /<meta name="color-scheme" content="light dark"/);
    assert.match(d2Res.html, /prefers-reduced-motion:\s*reduce/);
    assert.match(d2Res.html, /content-visibility:\s*auto/);
    assert.match(d2Res.html, /contentvisibilityautostatechange/);
    assert.match(d2Res.html, /role="tablist"/);
    assert.match(d2Res.html, /hidden="until-found"/);
    assert.match(d2Res.html, /getTotalLength\(\)/);

    // 2. LikeC4 end-to-end
    const c4Res = await compileGuideModel(SAMPLE_LIKEC4, { format: 'likec4', engine: 'builtin' });
    const c4HtmlPath = path.join(dir, 'c4-guide.html');
    fs.writeFileSync(c4HtmlPath, c4Res.html, 'utf8');
    const c4Report = validateGuide(c4HtmlPath, { lang: 'en', mode: 'single-file', repo: REPO_ROOT });
    assert.equal(c4Report.errors, 0, JSON.stringify(c4Report.issues));
    assert.equal(c4Report.warnings, 0, JSON.stringify(c4Report.issues));

    // 3. 50-node linear chain -> synthesized walkthrough stays <= 35 steps (0 GDE-005 warnings) and < 220 KB
    const chainNodes = Array.from({ length: 50 }, (_, i) => ({ id: `s${i}`, title: `Stage ${i}`, icon: 'unknown-icon' }));
    const chainEdges = Array.from({ length: 49 }, (_, i) => ({ from: `s${i}`, to: `s${i + 1}`, label: `hop ${i}` }));
    const chainRes = await compileGuideModel(JSON.stringify({ title: 'Deep Pipeline', nodes: chainNodes, edges: chainEdges }), {
      format: 'json',
      engine: 'builtin',
    });
    assert.ok(chainRes.jsonReport.scenarios[0].steps.length <= 35);
    const chainPath = path.join(dir, 'chain.html');
    fs.writeFileSync(chainPath, chainRes.html, 'utf8');
    const chainReport = validateGuide(chainPath, { lang: 'en', mode: 'single-file', repo: REPO_ROOT });
    assert.equal(chainReport.errors, 0, JSON.stringify(chainReport.issues));
    assert.equal(chainReport.warnings, 0, JSON.stringify(chainReport.issues));
  });
});

test('HTML compiler escapes </script and <!-- inside #guide-data as \\u003c and supports explicit --lang ru', async () => {
  await withTempDir(async (dir) => {
    const xssModel = JSON.stringify({
      title: 'Safe </script><script>alert(1)</script> <!-- comment -->',
      nodes: [
        { id: 'a', title: 'Node </script>', subtitle: '<!-- trick -->', icon: 'not-real' },
        { id: 'b', title: `Quote ' " <tag>`, icon: 'lambda' },
      ],
      edges: [{ from: 'a', to: 'b', label: '</script>' }],
    });
    const xssRes = await compileGuideModel(xssModel, { format: 'json', engine: 'builtin' });
    const dataBlockMatch = xssRes.html.match(/<script type="application\/json" id="guide-data">([\s\S]*?)<\/script>/);
    assert.ok(dataBlockMatch);
    assert.doesNotMatch(dataBlockMatch[1], /<\/script/i);
    assert.doesNotMatch(dataBlockMatch[1], /<!--/);
    assert.match(dataBlockMatch[1], /\\u003c/);

    const xssPath = path.join(dir, 'xss.html');
    fs.writeFileSync(xssPath, xssRes.html, 'utf8');
    const report = validateGuide(xssPath, { lang: 'en', mode: 'single-file' });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    const snap = scanGuide(xssPath, 'single-file');
    assert.equal(snap.graphExtract.data.nodes[0].title, 'Node </script>');
    assert.equal(snap.graphExtract.data.nodes[0].sub, '<!-- trick -->');

    // Explicit Russian guide
    const ruRes = await compileGuideModel(
      JSON.stringify({
        title: 'Архитектура сервисов',
        nodes: [{ id: 'web', title: 'Веб-клиент', icon: 'spa' }],
        edges: [],
      }),
      { format: 'json', engine: 'builtin', lang: 'ru' },
    );
    const ruPath = path.join(dir, 'ru.html');
    fs.writeFileSync(ruPath, ruRes.html, 'utf8');
    const ruReport = validateGuide(ruPath, { lang: 'ru', mode: 'single-file' });
    assert.equal(ruReport.errors, 0, JSON.stringify(ruReport.issues));
    assert.equal(ruReport.warnings, 0, JSON.stringify(ruReport.issues));
  });
});

test('layout-guide.mjs CLI supports --help, --out, --emit-json, --direction DOWN, and fails closed on errors', async () => {
  await withTempDir(async (dir) => {
    const helpOut = execFileSync(process.execPath, [CLI_PATH, '--help'], { encoding: 'utf8' });
    assert.match(helpOut, /Usage: layout-guide\.mjs/);

    const d2File = path.join(dir, 'arch.d2');
    const outHtml = path.join(dir, 'out', 'index.html');
    const outJson = path.join(dir, 'out', 'layout.json');
    fs.writeFileSync(d2File, SAMPLE_D2, 'utf8');

    execFileSync(
      process.execPath,
      [CLI_PATH, '--input', d2File, '--engine', 'builtin', '--direction', 'DOWN', '--out', outHtml, '--emit-json', outJson],
      { encoding: 'utf8' },
    );
    assert.equal(fs.existsSync(outHtml), true);
    assert.equal(fs.existsSync(outJson), true);

    const emitted = JSON.parse(fs.readFileSync(outJson, 'utf8'));
    assert.equal(emitted.engineUsed, 'builtin');
    assert.equal(emitted.direction, 'DOWN');
    assert.equal(emitted.nodes.length, 4);

    const report = validateGuide(outHtml, { lang: 'en', mode: 'single-file', repo: REPO_ROOT });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.equal(report.warnings, 0, JSON.stringify(report.issues));

    // Also test programmatic compileGuideFile
    const progHtml = path.join(dir, 'prog.html');
    await compileGuideFile({ input: d2File, out: progHtml, engine: 'builtin' });
    assert.equal(fs.existsSync(progHtml), true);

    // Nonexistent ELK module in strict --engine elk mode fails with exit code 2
    assert.throws(
      () =>
        execFileSync(
          process.execPath,
          [CLI_PATH, '--input', d2File, '--engine', 'elk', '--elk-module', path.join(dir, 'no-elk.js')],
          { stdio: 'pipe' },
        ),
      (err) => err.status === 2,
    );
  });
});

test('adversarial: prototype-property icon names, malicious CSS colors, and explicit JSON scenarios with real repo refs', async () => {
  await withTempDir(async (dir) => {
    const modelJson = JSON.stringify({
      title: 'Prototype & Color Safety',
      nodes: [
        { id: 'constructor', title: 'Proto Safe', icon: 'constructor', color: 'url(https://evil.com/x.png)' },
        { id: 'toString', title: 'ToString Safe', icon: '__proto__', color: '#ED7100; onload=alert(1)' },
      ],
      edges: [{ id: 'e_proto', from: 'constructor', to: 'toString', label: 'calls', color: 'javascript:alert(1)' }],
      scenarios: [
        {
          id: 'real-refs',
          name: 'Verified Repo Flow',
          steps: [
            {
              stage: 'Stage 1',
              title: 'Validate Guide',
              metric: '5 ms',
              nodes: ['constructor', 'toString'],
              edges: ['e_proto'],
              what: 'Runs deterministic validator.',
              why: 'Ensures offline portability.',
              runtimeCode: 'skills/interactive-architecture-guide/scripts/validate-guide.mjs',
              iacOrConfigCode: 'install.sh',
              gotcha: 'Avoid remote URLs.',
              payload: '{"ok":true}',
            },
          ],
        },
      ],
    });
    const res = await compileGuideModel(modelJson, { format: 'json', engine: 'builtin' });
    assert.equal(res.model.nodes[0].icon, 'icon-service');
    assert.equal(res.model.nodes[1].icon, 'icon-service');
    assert.equal(res.model.nodes[0].color, '#2563EB');
    assert.equal(res.model.nodes[1].color, '#2563EB');
    assert.equal(res.model.edges[0].color, '#2563EB');
    assert.doesNotMatch(res.html, /https?:\/\//i);
    assert.doesNotMatch(res.html, /javascript:/i);

    const outPath = path.join(dir, 'safe.html');
    fs.writeFileSync(outPath, res.html, 'utf8');
    const report = validateGuide(outPath, { lang: 'en', mode: 'single-file', repo: REPO_ROOT });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.equal(report.warnings, 0, JSON.stringify(report.issues));
  });
});

const writeStrictMockElk = (dir, filename = 'strict-mock-elk.mjs') => {
  const mockPath = path.join(dir, filename);
  fs.writeFileSync(
    mockPath,
    `const assertUniqueIds = (item, seen) => {
      if (seen.has(item.id)) throw new Error('Duplicate ELK ID: ' + item.id);
      seen.add(item.id);
      for (const e of item.edges ?? []) {
        if (seen.has(e.id)) throw new Error('Duplicate ELK edge ID: ' + e.id);
        seen.add(e.id);
      }
      for (const child of item.children ?? []) {
        if (child === item) throw new Error('Self-referential container: ' + item.id);
        assertUniqueIds(child, seen);
      }
    };
    const placeRecursive = (container, isRoot) => {
      const padLeft = isRoot ? ${CANVAS_PAD} : ${GROUP_PAD.left};
      const padTop = isRoot ? ${CANVAS_PAD} : ${GROUP_PAD.top};
      const padRight = isRoot ? ${CANVAS_PAD} : ${GROUP_PAD.right};
      const padBottom = isRoot ? ${CANVAS_PAD} : ${GROUP_PAD.bottom};
      let cursorX = padLeft;
      let maxH = 0;
      const children = [];
      const childById = new Map();
      for (const ch of container.children ?? []) {
        const laid = Array.isArray(ch.children)
          ? placeRecursive(ch, false)
          : { id: ch.id, width: ch.width ?? ${NODE_W}, height: ch.height ?? ${NODE_H} };
        laid.x = cursorX;
        laid.y = padTop;
        cursorX += laid.width + 64;
        maxH = Math.max(maxH, laid.height);
        children.push(laid);
        childById.set(laid.id, laid);
      }
      const edges = (container.edges ?? []).map((e, idx) => ({
        id: e.id,
        container: container.id,
        sections: [{
          startPoint: { x: padLeft + 10 + idx * 10, y: padTop + 50 },
          endPoint: { x: Math.max(padLeft + 180, cursorX - 64), y: padTop + 50 },
        }],
      }));
      return {
        id: container.id,
        x: 0,
        y: 0,
        width: Math.max(260, cursorX - 64 + padRight),
        height: Math.max(${NODE_H} + padTop + padBottom, maxH + padTop + padBottom),
        children,
        edges,
      };
    };
    export default class StrictMockELK {
      async layout(graph) {
        if (graph.id !== '${ROOT_CONTAINER_ID}') {
          throw new Error('Expected synthetic ELK root id ${ROOT_CONTAINER_ID}, got ' + graph.id);
        }
        assertUniqueIds(graph, new Set());
        return placeRecursive(graph, true);
      }
    }\n`,
  );
  return mockPath;
};

test('M-01 regression: group named "root" lays out cleanly with zero overlaps or detached boxes in builtin and ELK', async () => {
  assert.equal(ROOT_CONTAINER_ID, '$root');
  assert.equal(VALID_ID_RE.test(ROOT_CONTAINER_ID), false);

  await withTempDir(async (dir) => {
    const strictElk = writeStrictMockElk(dir);

    // 1. Minimal D2 diagram with top-level group named "root"
    const minimalD2 = parseD2('root: "AWS Root Account" { api: "API" }');
    for (const engine of ['builtin', 'elk']) {
      const layout = await layoutModel(minimalD2, { engine, elkModule: strictElk });
      assert.equal(layout.engineUsed, engine);
      assert.deepEqual(findNodeOverlaps(layout.nodes), []);
      const rootGroup = layout.groups.find((g) => g.id === 'root');
      const apiNode = layout.nodes.find((n) => n.id === 'root.api');
      assert.ok(rootGroup && apiNode);
      assert.equal(rootGroup.depth, 1);
      assert.ok(rootGroup.x >= CANVAS_PAD && rootGroup.y >= CANVAS_PAD, `${engine}: root group detached at (${rootGroup.x},${rootGroup.y})`);
      assert.ok(apiNode.x >= rootGroup.x + GROUP_PAD.left - 0.5 && apiNode.y >= rootGroup.y + GROUP_PAD.top - 0.5);
      assert.ok(apiNode.x + apiNode.width <= rootGroup.x + rootGroup.width - GROUP_PAD.right + 0.5);
      assert.ok(apiNode.y + apiNode.height <= rootGroup.y + rootGroup.height - GROUP_PAD.bottom + 0.5);
    }

    // 2. Complex D2 diagram mixing top-level node, group "root", nested subgroup, and intra/cross-boundary edges
    const complexD2 = parseD2(`
      client: "External Client" { icon: spa }
      root: "AWS Root Account" {
        api: "API Gateway" { icon: apigw }
        nested: "Nested OU" {
          db: "Ledger DB" { icon: dynamodb }
        }
        api -> nested.db: "Query"
      }
      client -> root.api: "HTTPS"
    `);
    const groupMap = new Map(complexD2.groups.map((g) => [g.id, g]));
    assert.equal(computeLcaContainer('root', 'root', groupMap), 'root');
    assert.equal(computeLcaContainer('root', 'root.nested', groupMap), 'root');
    assert.equal(computeLcaContainer(null, 'root', groupMap), ROOT_CONTAINER_ID);

    for (const engine of ['builtin', 'elk']) {
      for (const direction of ['RIGHT', 'DOWN']) {
        const layout = await layoutModel(complexD2, { engine, direction, elkModule: strictElk });
        assert.equal(layout.engineUsed, engine);
        assert.deepEqual(findNodeOverlaps(layout.nodes), [], `${engine}/${direction} overlaps`);
        const gRoot = layout.groups.find((g) => g.id === 'root');
        const gNested = layout.groups.find((g) => g.id === 'root.nested');
        const nApi = layout.nodes.find((n) => n.id === 'root.api');
        const nDb = layout.nodes.find((n) => n.id === 'root.nested.db');
        assert.equal(gRoot.depth, 1);
        assert.equal(gNested.depth, 2);
        assert.ok(gRoot.x >= CANVAS_PAD && gRoot.y >= CANVAS_PAD);
        assert.ok(nApi.x >= gRoot.x + GROUP_PAD.left - 0.5 && nApi.y >= gRoot.y + GROUP_PAD.top - 0.5);
        assert.ok(nDb.x >= gNested.x + GROUP_PAD.left - 0.5 && nDb.y >= gNested.y + GROUP_PAD.top - 0.5);
        assert.ok(gNested.x >= gRoot.x + GROUP_PAD.left - 0.5 && gNested.y >= gRoot.y + GROUP_PAD.top - 0.5);
        if (engine === 'elk') {
          const eIntra = layout.edges.find((e) => e.from === 'root.api' && e.to === 'root.nested.db');
          const eCross = layout.edges.find((e) => e.from === 'client' && e.to === 'root.api');
          assert.equal(eIntra.lcaContainer, 'root');
          assert.equal(eCross.lcaContainer, ROOT_CONTAINER_ID);
          // Intra-root edge must be shifted by root group's non-zero absolute offset (not synthetic root 0,0)
          assert.ok(eIntra.points[0][0] >= gRoot.x, `intra edge x=${eIntra.points[0][0]} not shifted by gRoot.x=${gRoot.x}`);
        }
      }
    }

    // 3. JSON model with group named "root" compiles into a valid single-file HTML guide
    const jsonRes = await compileGuideModel(
      JSON.stringify({
        title: 'Root Account Group Test',
        groups: [{ id: 'root', label: 'AWS Root Account', parentId: null }],
        nodes: [
          { id: 'client', title: 'Client', groupId: null },
          { id: 'api', title: 'API', groupId: 'root' },
        ],
        edges: [{ id: 'e1', from: 'client', to: 'api', label: 'HTTPS' }],
      }),
      { format: 'json', engine: 'builtin' },
    );
    assert.deepEqual(findNodeOverlaps(jsonRes.layout.nodes), []);
    const htmlPath = path.join(dir, 'root-group.html');
    fs.writeFileSync(htmlPath, jsonRes.html, 'utf8');
    const report = validateGuide(htmlPath, { lang: 'en', mode: 'single-file' });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.equal(report.warnings, 0, JSON.stringify(report.issues));
  });
});

test('M-01 regression: node named "root" lays out cleanly with zero duplicate IDs or overlaps in builtin and ELK', async () => {
  await withTempDir(async (dir) => {
    const strictElk = writeStrictMockElk(dir);
    const d2Text = 'root: "Root CA"\napi: "API"\nroot -> api';
    const model = parseD2(d2Text);

    for (const engine of ['builtin', 'elk']) {
      const layout = await layoutModel(model, { engine, elkModule: strictElk });
      assert.equal(layout.engineUsed, engine);
      assert.deepEqual(findNodeOverlaps(layout.nodes), []);
      const rootNode = layout.nodes.find((n) => n.id === 'root');
      const apiNode = layout.nodes.find((n) => n.id === 'api');
      assert.ok(rootNode && apiNode);
      assert.ok(rootNode.x >= CANVAS_PAD && rootNode.y >= CANVAS_PAD, `${engine}: root node detached at (${rootNode.x},${rootNode.y})`);
      assert.ok(apiNode.x >= CANVAS_PAD && apiNode.y >= CANVAS_PAD);
      assert.notDeepEqual([rootNode.x, rootNode.y], [apiNode.x, apiNode.y]);
      assert.equal(layout.edges.length, 1);
      if (engine === 'elk') {
        assert.equal(layout.edges[0].lcaContainer, ROOT_CONTAINER_ID);
      }
    }

    const res = await compileGuideModel(d2Text, { format: 'd2', engine: 'elk', elkModule: strictElk });
    const htmlPath = path.join(dir, 'root-node.html');
    fs.writeFileSync(htmlPath, res.html, 'utf8');
    const report = validateGuide(htmlPath, { lang: 'en', mode: 'single-file' });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.equal(report.warnings, 0, JSON.stringify(report.issues));
  });
});

test('m-01 regression: rejects empty scenario steps, serializes object payloads as JSON, and guards prev/next against empty steps', async () => {
  // 1. Empty steps: [] fails closed with LayoutModelError
  assert.throws(
    () =>
      parseJsonModel(
        JSON.stringify({
          nodes: [{ id: 'a', title: 'Alpha' }],
          scenarios: [{ id: 'empty-sc', name: 'Empty', steps: [] }],
        }),
      ),
    (err) => err instanceof LayoutModelError && /Scenario "empty-sc" must declare at least one step\./.test(err.message),
  );

  // Non-object step entry fails closed with LayoutModelError
  assert.throws(
    () =>
      parseJsonModel(
        JSON.stringify({
          nodes: [{ id: 'a', title: 'Alpha' }],
          scenarios: [{ id: 'bad-step', name: 'Bad Step', steps: [null] }],
        }),
      ),
    LayoutModelError,
  );

  // 2. Object, array, null, omitted, and string payloads serialize cleanly without "[object Object]"
  await withTempDir(async (dir) => {
    const objPayload = { status: 200, trace: { ok: true, tags: ['edge', 'prod'] }, tricky: '</script><!--' };
    const arrPayload = ['hop-1', 'hop-2'];
    const res = await compileGuideModel(
      JSON.stringify({
        title: 'Scenario Payload Formatting',
        nodes: [
          { id: 'a', title: 'Alpha' },
          { id: 'b', title: 'Beta' },
        ],
        edges: [{ id: 'e1', from: 'a', to: 'b', label: 'calls' }],
        scenarios: [
          {
            id: 'payload-types',
            name: 'Payload Serialization',
            steps: [
              { stage: 'S1', title: 'Object Payload', nodes: ['a'], edges: ['e1'], payload: objPayload },
              { stage: 'S2', title: 'Array Payload', nodes: ['b'], edges: [], payload: arrPayload },
              { stage: 'S3', title: 'Null Payload', nodes: ['a'], edges: [], payload: null },
              { stage: 'S4', title: 'String Payload', nodes: ['b'], edges: [], payload: '{"raw":true}' },
            ],
          },
        ],
      }),
      { format: 'json', engine: 'builtin' },
    );

    const steps = res.jsonReport.scenarios[0].steps;
    assert.equal(steps[0].payload, JSON.stringify(objPayload, null, 2));
    assert.deepEqual(JSON.parse(steps[0].payload), objPayload);
    assert.equal(steps[1].payload, JSON.stringify(arrPayload, null, 2));
    assert.equal(steps[2].payload, '{}');
    assert.equal(steps[3].payload, '{"raw":true}');
    assert.doesNotMatch(res.html, /\[object Object\]/);

    // Compiled HTML passes strict validation and preserves parsed JSON payload inside #guide-data
    const htmlPath = path.join(dir, 'payloads.html');
    fs.writeFileSync(htmlPath, res.html, 'utf8');
    const report = validateGuide(htmlPath, { lang: 'en', mode: 'single-file' });
    assert.equal(report.errors, 0, JSON.stringify(report.issues));
    assert.equal(report.warnings, 0, JSON.stringify(report.issues));
    const snap = scanGuide(htmlPath, 'single-file');
    assert.equal(snap.graphExtract.data.scenarios[0].steps[0].payload, JSON.stringify(objPayload, null, 2));
  });

  // 3. Runtime #btnPrev and #btnNext handlers guard against empty/missing steps to prevent NaN modulo
  const prevGuardMatches = GUIDE_RUNTIME_JS.match(/const n = SCENARIOS\[state\.scenarioIdx\]\?\.steps\?\.length \?\? 0;\s*if \(!n\) return;/g);
  assert.equal(prevGuardMatches?.length, 2, 'both #btnPrev and #btnNext must guard empty steps before modulo');
});
