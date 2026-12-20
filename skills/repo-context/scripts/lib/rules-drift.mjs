import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { makeIssue } from './issue.mjs';

const HEX_SHA_RE = /^[0-9a-f]{7,40}$/;
const GIT_EXEC_OPTS = {
  encoding: 'utf8',
  timeout: 5000,
  maxBuffer: 4 * 1024 * 1024,
  stdio: ['ignore', 'pipe', 'ignore'],
};

const buildGitEnv = () => ({
  ...process.env,
  GIT_OPTIONAL_LOCKS: '0',
  GIT_TERMINAL_PROMPT: '0',
});

const runGit = (repoRoot, args) => {
  try {
    return {
      ok: true,
      stdout: execFileSync('git', ['-C', repoRoot, ...args], { ...GIT_EXEC_OPTS, env: buildGitEnv() }),
    };
  } catch {
    return { ok: false, stdout: '' };
  }
};

const resolveRealRoot = (repoRoot) => {
  try {
    return fs.realpathSync(repoRoot);
  } catch {
    return null;
  }
};

const isInsideRealRoot = (realRoot, realTarget) => {
  const rel = path.relative(realRoot, realTarget);
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
};

const toSafeRepoRef = (repoRoot, realRoot, rawRef) => {
  if (typeof rawRef !== 'string') {
    return null;
  }
  const trimmed = rawRef.trim();
  if (trimmed.length === 0 || trimmed.startsWith('-') || trimmed.includes('\0') || path.isAbsolute(trimmed)) {
    return null;
  }
  try {
    const realTarget = fs.realpathSync(path.resolve(repoRoot, trimmed));
    if (!isInsideRealRoot(realRoot, realTarget)) {
      return null;
    }
    const relPosix = path.relative(realRoot, realTarget).split(path.sep).join('/');
    if (relPosix.startsWith('-')) {
      return null;
    }
    return relPosix.length > 0 ? relPosix : '.';
  } catch {
    return null;
  }
};

const collectExemptCanonicalIds = (ctx) => {
  const prefix = `${ctx.config.changesSubdir}/`;
  return new Set(
    ctx.snapshot.activeDocs
      .filter(
        (doc) =>
          doc.relPath.startsWith(prefix) &&
          (doc.relPath.endsWith('/README.md') || doc.relPath.endsWith('/spec.md')) &&
          doc.frontmatter?.status === 'active' &&
          Array.isArray(doc.frontmatter?.touches_canonical),
      )
      .flatMap((doc) => doc.frontmatter.touches_canonical),
  );
};

const parseNumstat = (stdout) =>
  stdout
    .split('\n')
    .map((line) => line.trimEnd())
    .filter((line) => line.length > 0)
    .map((line) => line.split('\t'))
    .filter((parts) => parts.length >= 3)
    .map(([addedRaw, deletedRaw, ...rest]) => ({
      added: addedRaw === '-' ? 0 : Number.parseInt(addedRaw, 10) || 0,
      deleted: deletedRaw === '-' ? 0 : Number.parseInt(deletedRaw, 10) || 0,
      file: rest.join('\t'),
    }));

const checkCommitExists = (repoRoot, sha, cache) => {
  if (cache.has(sha)) {
    return cache.get(sha);
  }
  const exists = runGit(repoRoot, ['cat-file', '-e', `${sha}^{commit}`]).ok;
  cache.set(sha, exists);
  return exists;
};

const evaluateDocDrift = (ctx, doc, realRoot, commitCache) => {
  const sha = doc.frontmatter.verified_commit.trim();
  if (!checkCommitExists(ctx.snapshot.repoRoot, sha, commitCache)) {
    return [];
  }
  const safeRefs = Array.from(
    new Set(
      doc.frontmatter.code_refs
        .map((ref) => toSafeRepoRef(ctx.snapshot.repoRoot, realRoot, ref))
        .filter((ref) => ref !== null),
    ),
  );
  if (safeRefs.length === 0) {
    return [];
  }
  const diffRes = runGit(ctx.snapshot.repoRoot, [
    '--literal-pathspecs',
    'diff',
    '--no-ext-diff',
    '--numstat',
    `${sha}..HEAD`,
    '--',
    ...safeRefs,
  ]);
  if (!diffRes.ok) {
    return [];
  }
  const entries = parseNumstat(diffRes.stdout);
  const totalChurn = entries.reduce((sum, entry) => sum + entry.added + entry.deleted, 0);
  const { minChangedCodeRefsForWarn, maxDiffLinesBeforeWarn } = ctx.config.drift;
  if (entries.length < minChangedCodeRefsForWarn || totalChurn < maxDiffLinesBeforeWarn) {
    return [];
  }
  const sample = entries.slice(0, 3).map((e) => e.file).join(', ');
  const suffix = entries.length > 3 ? ', ...' : '';
  return [
    makeIssue(
      ctx,
      'CTX-017',
      doc.displayPath,
      `Semantic drift suspected: ${entries.length} code_refs file(s) changed (${totalChurn} diff lines) since verified_commit ${sha} (${sample}${suffix}). Re-verify doc and update verified_commit or pass --no-git-drift.`,
    ),
  ];
};

const ctx017 = {
  id: 'CTX-017',
  canHandle: (ctx) => ctx.snapshot.hasContextDir && !ctx.noGitDrift,
  evaluate: (ctx) => {
    const realRoot = resolveRealRoot(ctx.snapshot.repoRoot);
    if (!realRoot || !runGit(ctx.snapshot.repoRoot, ['rev-parse', '--verify', '--quiet', 'HEAD^{commit}']).ok) {
      return [];
    }
    const exemptIds = collectExemptCanonicalIds(ctx);
    const commitCache = new Map();
    return ctx.snapshot.activeDocs
      .filter(
        (doc) =>
          doc.frontmatter?.kind === 'canonical' &&
          doc.frontmatter?.status === 'active' &&
          !exemptIds.has(doc.frontmatter?.id) &&
          typeof doc.frontmatter?.verified_commit === 'string' &&
          HEX_SHA_RE.test(doc.frontmatter.verified_commit.trim()) &&
          Array.isArray(doc.frontmatter?.code_refs) &&
          doc.frontmatter.code_refs.length > 0,
      )
      .flatMap((doc) => evaluateDocDrift(ctx, doc, realRoot, commitCache));
  },
};

export const DRIFT_RULES = [ctx017];
