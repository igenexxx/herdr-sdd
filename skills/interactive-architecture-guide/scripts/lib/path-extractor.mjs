import fs from 'node:fs';
import path from 'node:path';

const IGNORED_PATH_SEGMENTS = new Set(['.git', 'node_modules', '.orchestrator', '.evidence']);
const KNOWN_EXTENSIONLESS_FILES = new Set(['Dockerfile', 'Makefile', 'Jenkinsfile', 'Procfile', 'Vagrantfile', 'LICENSE']);
const MIME_PREFIXES = new Set(['application', 'text', 'image', 'audio', 'video', 'font', 'multipart', 'message', 'model']);
const MIME_EXACT = new Set([
  'application/json',
  'application/xml',
  'application/octet-stream',
  'application/javascript',
  'application/pdf',
  'application/zip',
  'application/graphql',
  'application/x-www-form-urlencoded',
  'text/html',
  'text/plain',
  'text/css',
  'text/javascript',
  'text/csv',
  'text/xml',
  'text/markdown',
  'image/svg+xml',
  'image/png',
  'image/jpeg',
  'image/webp',
  'image/gif',
  'multipart/form-data',
  'audio/mpeg',
  'video/mp4',
  'font/woff2',
]);
const TOKEN_SPLIT_RE = /[\s,;|()[\]{}<>"'`]+/;
const VALID_SEGMENT_RE = /^[A-Za-z0-9._@-]+$/;
const FILE_EXT_RE = /\.[A-Za-z0-9]{1,10}$/;
const EXT_HAS_LETTER_RE = /\.[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*$/;
const DOTFILE_RE = /^\.[A-Za-z][A-Za-z0-9._-]*$/;
const WINDOWS_DRIVE_RE = /^[A-Za-z]:[\\/]/;
const LOCATION_SUFFIX_RE = /(?:::\w+|:\d+(?:[:-]\d+)*|:[A-Za-z_][A-Za-z0-9_]*|#[A-Za-z0-9._-]+)$/;

const isMimeType = (value) => {
  const lower = value.toLowerCase();
  if (MIME_EXACT.has(lower)) return true;
  const parts = lower.split('/');
  if (parts.length !== 2 || !MIME_PREFIXES.has(parts[0])) return false;
  const subtype = parts[1];
  return subtype.startsWith('vnd.') || subtype.startsWith('x-') || subtype.includes('+') || !subtype.includes('.');
};

const hasFileExtension = (basename) =>
  !basename.startsWith('.') && FILE_EXT_RE.test(basename) && EXT_HAS_LETTER_RE.test(basename);

const isExistingRepoFile = (repoRoot, relPath) => {
  if (!repoRoot) return false;
  try {
    return fs.statSync(path.resolve(repoRoot, relPath)).isFile();
  } catch {
    return false;
  }
};

const readRootFiles = (repoRoot) => {
  if (!repoRoot) return new Set();
  try {
    const files = new Set();
    for (const entry of fs.readdirSync(repoRoot, { withFileTypes: true })) {
      if (IGNORED_PATH_SEGMENTS.has(entry.name)) continue;
      if (entry.isFile() || (entry.isSymbolicLink() && isExistingRepoFile(repoRoot, entry.name))) {
        files.add(entry.name);
      }
    }
    return files;
  } catch {
    return new Set();
  }
};

const isValidSlashPath = (candidate, repoRoot) => {
  if (candidate.endsWith('/') || isMimeType(candidate)) return false;
  const segments = candidate.split('/');
  const invalid = segments.some(
    (seg) => !seg || seg === '.' || seg === '..' || IGNORED_PATH_SEGMENTS.has(seg) || !VALID_SEGMENT_RE.test(seg),
  );
  if (invalid) return false;
  const basename = segments[segments.length - 1];
  return (
    hasFileExtension(basename) ||
    DOTFILE_RE.test(basename) ||
    KNOWN_EXTENSIONLESS_FILES.has(basename) ||
    isExistingRepoFile(repoRoot, candidate)
  );
};

const normalizePathCandidate = (rawToken) => {
  if (!rawToken || rawToken.includes('://') || rawToken.includes('*') || rawToken.includes('...') || rawToken.includes('?')) {
    return null;
  }
  const trimmed = rawToken.replace(/^[:,;!]+/, '').replace(/[.,:;!?]+$/, '').replace(LOCATION_SUFFIX_RE, '');
  if (!trimmed || trimmed.startsWith('/') || trimmed.startsWith('~/') || trimmed.startsWith('\\') || WINDOWS_DRIVE_RE.test(trimmed)) {
    return null;
  }
  const hadDotSlash = /^(?:\.\/)+/.test(trimmed);
  const candidate = trimmed.replace(/^(?:\.\/)+/, '');
  return candidate ? { candidate, hadDotSlash } : null;
};

/**
 * Extracts repo-relative file path citations from narrative or code-reference text.
 * @param {string} text
 * @param {string | null} [repoRoot]
 */
export const extractRepoPaths = (text, repoRoot = null) => {
  if (typeof text !== 'string' || text.trim().length === 0) return [];
  const found = new Set();
  let rootFiles = null;

  for (const chunk of text.split(TOKEN_SPLIT_RE)) {
    if (!chunk || chunk.includes('://')) continue;
    for (const part of chunk.split('=')) {
      const normalized = normalizePathCandidate(part);
      if (!normalized) continue;
      const { candidate, hadDotSlash } = normalized;
      if (candidate.includes('/')) {
        if (isValidSlashPath(candidate, repoRoot)) found.add(candidate);
        continue;
      }
      if (!VALID_SEGMENT_RE.test(candidate) || IGNORED_PATH_SEGMENTS.has(candidate)) continue;
      if (hadDotSlash && (hasFileExtension(candidate) || KNOWN_EXTENSIONLESS_FILES.has(candidate))) {
        found.add(candidate);
        continue;
      }
      if (repoRoot) {
        rootFiles ??= readRootFiles(repoRoot);
        if (rootFiles.has(candidate)) found.add(candidate);
      }
    }
  }
  return [...found];
};
