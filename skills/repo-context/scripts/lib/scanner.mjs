import fs from 'node:fs';
import path from 'node:path';
import { parseMarkdownDocument } from './frontmatter.mjs';

const EXCLUDED_WALK_DIRS = new Set(['.git', 'node_modules', 'dist', 'target', '.evidence', '.angular']);
const EXCLUDED_BUDGET_STATUSES = new Set(['completed', 'superseded', 'archived']);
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

const detectOpenspecState = (repoRoot, openspecDir) => {
  const openspecRoot = path.join(repoRoot, openspecDir);
  const hasOpenspecDir = fs.existsSync(openspecRoot) && fs.statSync(openspecRoot).isDirectory();
  if (!hasOpenspecDir) {
    return { hasOpenspecDir: false, activeOpenspecChangeDirs: [] };
  }
  const changesDir = path.join(openspecRoot, 'changes');
  if (!fs.existsSync(changesDir) || !fs.statSync(changesDir).isDirectory()) {
    return { hasOpenspecDir: true, activeOpenspecChangeDirs: [] };
  }
  const activeOpenspecChangeDirs = fs
    .readdirSync(changesDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && entry.name !== 'archive' && !entry.name.startsWith('.'))
    .map((entry) => entry.name)
    .sort();
  return { hasOpenspecDir: true, activeOpenspecChangeDirs };
};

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

  const { hasOpenspecDir, activeOpenspecChangeDirs } = detectOpenspecState(resolvedRoot, config.openspecDir);

  return {
    repoRoot: resolvedRoot,
    repoName: path.basename(resolvedRoot),
    hasContextDir,
    hasCode: detectCodePresence(resolvedRoot, config.codeDirectoryNames),
    hasOpenspecDir,
    activeOpenspecChangeDirs,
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
