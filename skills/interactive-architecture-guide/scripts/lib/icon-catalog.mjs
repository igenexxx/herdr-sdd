import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const SCRIPT_LIB_DIR = path.dirname(fileURLToPath(import.meta.url));
const AWS_DEFS_PATH = path.resolve(SCRIPT_LIB_DIR, '../../templates/svg-aws-icons-defs.svg');

export const KNOWN_ICON_IDS = new Set([
  'icon-service', 'icon-spa', 'icon-ide', 'icon-a2a', 'icon-cognito', 'icon-kms',
  'icon-lambda', 'icon-bedrock', 'icon-gateway', 'icon-identity', 'icon-runtime',
  'icon-memory', 'icon-kb', 'icon-bda', 'icon-privatelink', 'icon-dynamodb',
  'icon-s3vectors', 'icon-s3', 'icon-eventbridge', 'icon-sqs', 'icon-cloudwatch', 'icon-ssm',
]);

const ICON_ALIASES = {
  apigw: 'icon-gateway', api: 'icon-gateway', 'api-gateway': 'icon-gateway', gateway: 'icon-gateway',
  ingress: 'icon-gateway', proxy: 'icon-gateway', edge: 'icon-gateway', cdn: 'icon-gateway',
  spa: 'icon-spa', web: 'icon-spa', webapp: 'icon-spa', browser: 'icon-spa', client: 'icon-spa',
  frontend: 'icon-spa', ui: 'icon-spa', mobile: 'icon-spa',
  ide: 'icon-ide', cli: 'icon-ide', terminal: 'icon-ide',
  a2a: 'icon-a2a', mcp: 'icon-a2a', peer: 'icon-a2a', external: 'icon-a2a',
  cognito: 'icon-cognito', auth: 'icon-cognito', iam: 'icon-cognito', idp: 'icon-cognito',
  kms: 'icon-kms', secrets: 'icon-kms', vault: 'icon-kms',
  lambda: 'icon-lambda', fn: 'icon-lambda', function: 'icon-lambda', compute: 'icon-lambda', worker: 'icon-lambda',
  bedrock: 'icon-bedrock', ai: 'icon-bedrock', llm: 'icon-bedrock', ml: 'icon-bedrock', agent: 'icon-bedrock',
  identity: 'icon-identity', oauth: 'icon-identity', jwt: 'icon-identity',
  runtime: 'icon-runtime', container: 'icon-runtime', ecs: 'icon-runtime', eks: 'icon-runtime', k8s: 'icon-runtime', pod: 'icon-runtime',
  memory: 'icon-memory', cache: 'icon-memory', redis: 'icon-memory',
  kb: 'icon-kb', docs: 'icon-kb', wiki: 'icon-kb',
  bda: 'icon-bda', pipeline: 'icon-bda',
  privatelink: 'icon-privatelink', vpc: 'icon-privatelink', network: 'icon-privatelink', alb: 'icon-privatelink', lb: 'icon-privatelink',
  dynamodb: 'icon-dynamodb', ddb: 'icon-dynamodb', db: 'icon-dynamodb', database: 'icon-dynamodb',
  postgres: 'icon-dynamodb', mysql: 'icon-dynamodb', sql: 'icon-dynamodb', store: 'icon-dynamodb',
  s3vectors: 'icon-s3vectors', vectors: 'icon-s3vectors', vectordb: 'icon-s3vectors',
  s3: 'icon-s3', bucket: 'icon-s3', storage: 'icon-s3', blob: 'icon-s3',
  eventbridge: 'icon-eventbridge', events: 'icon-eventbridge', bus: 'icon-eventbridge', pubsub: 'icon-eventbridge', sns: 'icon-eventbridge',
  sqs: 'icon-sqs', queue: 'icon-sqs', mq: 'icon-sqs', kafka: 'icon-sqs',
  cloudwatch: 'icon-cloudwatch', metrics: 'icon-cloudwatch', logs: 'icon-cloudwatch',
  monitor: 'icon-cloudwatch', observability: 'icon-cloudwatch', otel: 'icon-cloudwatch',
  ssm: 'icon-ssm', config: 'icon-ssm', params: 'icon-ssm',
  service: 'icon-service',
};

const ICON_COLORS = {
  'icon-spa': '#232F3E', 'icon-ide': '#232F3E', 'icon-a2a': '#232F3E',
  'icon-cognito': '#DD344C', 'icon-kms': '#DD344C',
  'icon-lambda': '#ED7100',
  'icon-bedrock': '#01A88D', 'icon-gateway': '#01A88D', 'icon-identity': '#01A88D',
  'icon-runtime': '#01A88D', 'icon-memory': '#01A88D', 'icon-kb': '#01A88D', 'icon-bda': '#01A88D',
  'icon-privatelink': '#8C4FFF',
  'icon-dynamodb': '#C925D1',
  'icon-s3vectors': '#7AA116', 'icon-s3': '#7AA116',
  'icon-eventbridge': '#E7157B', 'icon-sqs': '#E7157B', 'icon-cloudwatch': '#E7157B', 'icon-ssm': '#E7157B',
  'icon-service': '#2563EB',
};

export const FALLBACK_SERVICE_ICON_SVG = [
  '<g id="icon-service">',
  '  <rect width="64" height="64" rx="10" fill="#2563EB" />',
  '  <rect x="14" y="16" width="36" height="32" rx="5" fill="none" stroke="#FFFFFF" stroke-width="2.4" />',
  '  <circle cx="24" cy="32" r="3.2" fill="#FFFFFF" />',
  '  <line x1="31" y1="27" x2="43" y2="27" stroke="#FFFFFF" stroke-width="2.4" stroke-linecap="round" />',
  '  <line x1="31" y1="37" x2="43" y2="37" stroke="#FFFFFF" stroke-width="2.4" stroke-linecap="round" />',
  '</g>',
].join('\n');

let cachedIconDefsMap = null;

const loadAwsIconDefsMap = () => {
  if (cachedIconDefsMap) return cachedIconDefsMap;
  const map = new Map([['icon-service', FALLBACK_SERVICE_ICON_SVG]]);
  try {
    const raw = fs.readFileSync(AWS_DEFS_PATH, 'utf8');
    const re = /<g\s+id="(icon-[a-z0-9-]+)"\s*>[\s\S]*?<\/g>/gi;
    let match;
    while ((match = re.exec(raw)) !== null) {
      map.set(match[1], match[0]);
    }
  } catch {
    // Fallback icon-service remains always available
  }
  cachedIconDefsMap = map;
  return map;
};

/**
 * Normalizes a raw icon name or LikeC4 element kind to a valid SVG <defs> icon ID.
 * Unknown icon names map deterministically to "icon-service".
 */
export const normalizeIcon = (rawIcon, fallbackHint = '') => {
  for (const candidate of [rawIcon, fallbackHint]) {
    if (typeof candidate !== 'string') continue;
    const key = candidate.trim().toLowerCase().replace(/^#/, '');
    if (!key) continue;
    if (KNOWN_ICON_IDS.has(key)) return key;
    if (KNOWN_ICON_IDS.has(`icon-${key}`)) return `icon-${key}`;
    if (Object.hasOwn(ICON_ALIASES, key)) return ICON_ALIASES[key];
  }
  return 'icon-service';
};

export const defaultColorForIcon = (iconId) => (Object.hasOwn(ICON_COLORS, iconId) ? ICON_COLORS[iconId] : '#2563EB');

/**
 * Returns inline SVG <g id="icon-..."> definitions for every icon used in nodes
 * (always including #icon-service as the guaranteed fallback tile).
 * @param {Iterable<string>} iconIds
 */
export const buildUsedIconDefs = (iconIds) => {
  const catalog = loadAwsIconDefsMap();
  const wanted = new Set(['icon-service']);
  for (const raw of iconIds) {
    wanted.add(normalizeIcon(raw));
  }
  return [...wanted].map((id) => catalog.get(id) ?? FALLBACK_SERVICE_ICON_SVG).join('\n');
};
