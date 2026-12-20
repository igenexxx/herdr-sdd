import fs from 'node:fs';
import path from 'node:path';
import { parseMarkdownDocument } from './frontmatter.mjs';

const EXCLUDED_WALK_DIRS = new Set(['.git', 'node_modules', 'dist', 'target', '.evidence', '.angular']);
const EXCLUDED_BUDGET_STATUSES = new Set(['completed', 'superseded', 'archived']);
const CLOSED_BEADS_STATUSES = new Set(['closed', 'done', 'completed', 'archived', 'tombstone', 'cancelled', 'canceled']);
const REPO_MARKERS = ['.git', 'context', 'package.json', 'Cargo.toml'];

const walkFiles = (dirPath) => {
  if (!fs.existsSync(dirPath)) {
    return [];
  }
  return fs
    .readdirSync(dirPath, { withFileTypes: true })
    .filter((entry) => !EXCLUDED_WALK_DIRS.has(entry.name))
    .flatMap((entry) => {
      const fullPath = path.join(dirPath, entry.name);
      if (entry.isDirectory()) {
        return walkFiles(fullPath);
      }
      return entry.isFile() ? [fullPath] : [];
    });
};

const readDocRecord = (absPath, baseDir, displayPrefix) => {
  const raw = fs.readFileSync(absPath, 'utf8');
  const parsed = parseMarkdownDocument(raw);
  const relPath = path.relative(baseDir, absPath).split(path.sep).join('/');
  return {
    absPath,
    relPath,
    displayPath: displayPrefix ? `${displayPrefix}/${relPath}` : relPath,
    byteSize: Buffer.byteLength(raw, 'utf8'),
    ...parsed,
  };
};

const isUnderSubdir = (relPath, subdir) =>
  relPath === subdir || relPath.startsWith(`${subdir}/`);

const isIgnoredTrackerEntry = (name) => {
  const lower = name.toLowerCase();
  return name.startsWith('.') || lower === 'archive' || lower === 'readme.md';
};

const listActiveDirItems = (repoRoot, relDir) => {
  const absDir = path.join(repoRoot, relDir);
  if (!fs.existsSync(absDir) || !fs.statSync(absDir).isDirectory()) {
    return [];
  }
  return fs
    .readdirSync(absDir, { withFileTypes: true })
    .filter((entry) => (entry.isDirectory() || entry.isFile()) && !isIgnoredTrackerEntry(entry.name))
    .map((entry) => entry.name);
};

const parseJsonlLine = (line) => {
  try {
    return JSON.parse(line);
  } catch {
    return null;
  }
};

const isOpenBeadsIssue = (item) => {
  if (item.closed === true) {
    return false;
  }
  const status = typeof item.status === 'string' ? item.status.trim().toLowerCase() : 'open';
  return !CLOSED_BEADS_STATUSES.has(status);
};

const listActiveJsonlItems = (repoRoot, relFile) => {
  const absFile = path.join(repoRoot, relFile);
  if (!fs.existsSync(absFile) || !fs.statSync(absFile).isFile()) {
    return [];
  }
  const latestByKey = new Map();
  fs.readFileSync(absFile, 'utf8')
    .replace(/^\uFEFF/, '')
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .map((line, idx) => ({ item: parseJsonlLine(line), idx }))
    .filter(({ item }) => item && typeof item === 'object' && !Array.isArray(item))
    .forEach(({ item, idx }) => {
      const key = typeof item.id === 'string' && item.id.trim().length > 0 ? item.id.trim() : `${relFile}:${idx + 1}`;
      latestByKey.set(key, item);
    });
  return Array.from(latestByKey.entries())
    .filter(([, item]) => isOpenBeadsIssue(item))
    .map(([key]) => key);
};

const scanExternalBackend = (repoRoot, name, spec) => {
  const rootAbs = path.join(repoRoot, spec.rootDir);
  const exists = fs.existsSync(rootAbs) && fs.statSync(rootAbs).isDirectory();
  if (!exists) {
    return { name, rootDir: spec.rootDir, exists: false, activeItems: [] };
  }
  const dirItems = (spec.activeDirs ?? []).flatMap((relDir) => listActiveDirItems(repoRoot, relDir));
  const jsonlItems = (spec.activeJsonlFiles ?? []).flatMap((relFile) => listActiveJsonlItems(repoRoot, relFile));
  const activeItems = Array.from(new Set([...dirItems, ...jsonlItems])).sort();
  return { name, rootDir: spec.rootDir, exists: true, activeItems };
};

const scanAllExternalBackends = (repoRoot, config) =>
  Object.fromEntries(
    Object.entries(config.externalChangeBackends).map(([name, spec]) => [
      name,
      scanExternalBackend(repoRoot, name, spec),
    ]),
  );

const detectCodePresence = (repoRoot, codeDirNames) =>
  codeDirNames.some((dirName) => {
    const candidate = path.join(repoRoot, dirName);
    return fs.existsSync(candidate) && fs.statSync(candidate).isDirectory();
  });

const listExtraContextDirs = (repoRoot, pattern) => {
  const re = new RegExp(pattern);
  return fs
    .readdirSync(repoRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && re.test(entry.name))
    .map((entry) => entry.name)
    .sort();
};

/**
 * Scans a repository into an immutable snapshot for rule evaluation.
 * @param {string} repoRoot
 * @param {Record<string, unknown>} config
 */
export const scanRepository = (repoRoot, config) => {
  const resolvedRoot = path.resolve(repoRoot);
  const contextDir = path.join(resolvedRoot, 'context');
  const hasContextDir = fs.existsSync(contextDir) && fs.statSync(contextDir).isDirectory();
  const allContextFiles = hasContextDir ? walkFiles(contextDir).sort() : [];
  const allContextDocs = allContextFiles
    .filter((filePath) => path.extname(filePath).toLowerCase() === '.md')
    .map((filePath) => readDocRecord(filePath, contextDir, 'context'));

  const isInactivePath = (relPath) =>
    isUnderSubdir(relPath, config.archiveSubdir) || isUnderSubdir(relPath, config.changesArchiveSubdir);

  const activeDocs = allContextDocs.filter((doc) => !isInactivePath(doc.relPath));
  const archivedChangeDocs = allContextDocs.filter((doc) => isUnderSubdir(doc.relPath, config.changesArchiveSubdir));
  const activeAssets = allContextFiles
    .filter((filePath) => path.extname(filePath).toLowerCase() !== '.md')
    .map((filePath) => {
      const relPath = path.relative(contextDir, filePath).split(path.sep).join('/');
      return {
        absPath: filePath,
        relPath,
        displayPath: `context/${relPath}`,
        ext: path.extname(filePath).toLowerCase(),
        byteSize: fs.statSync(filePath).size,
      };
    })
    .filter((asset) => !isInactivePath(asset.relPath));

  const agentsPath = path.join(resolvedRoot, config.rootAgentsFile);
  const rootAgentsDoc = fs.existsSync(agentsPath) && fs.statSync(agentsPath).isFile()
    ? readDocRecord(agentsPath, resolvedRoot, '')
    : null;

  const totalActiveCanonicalBytes = activeDocs
    .filter((doc) => !EXCLUDED_BUDGET_STATUSES.has(doc.frontmatter?.status))
    .reduce((sum, doc) => sum + doc.byteSize, 0);

  const externalBackends = scanAllExternalBackends(resolvedRoot, config);
  const openspecState = externalBackends.openspec ?? {
    name: 'openspec',
    rootDir: config.openspecDir,
    exists: false,
    activeItems: [],
  };

  return {
    repoRoot: resolvedRoot,
    repoName: path.basename(resolvedRoot),
    hasContextDir,
    hasCode: detectCodePresence(resolvedRoot, config.codeDirectoryNames),
    hasOpenspecDir: openspecState.exists,
    activeOpenspecChangeDirs: openspecState.activeItems,
    externalBackends,
    extraContextDirs: listExtraContextDirs(resolvedRoot, config.extraContextDirPattern),
    rootAgentsDoc,
    allContextDocs,
    activeDocs,
    archivedChangeDocs,
    activeAssets,
    totalActiveCanonicalBytes,
  };
};

/**
 * Discovers repository directories under a workspace root.
 * @param {string} workspaceRoot
 * @returns {string[]}
 */
export const discoverWorkspaceRepos = (workspaceRoot) => {
  const resolved = path.resolve(workspaceRoot);
  return fs
    .readdirSync(resolved, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.'))
    .map((entry) => path.join(resolved, entry.name))
    .filter((dirPath) => REPO_MARKERS.some((marker) => fs.existsSync(path.join(dirPath, marker))))
    .sort();
};
