import fs from 'node:fs';
import path from 'node:path';
import { extractRelativeLinks } from './frontmatter.mjs';
import { makeIssue } from './issue.mjs';

const validateDocFrontmatter = (ctx, doc) => {
  if (!doc.hasFrontmatter || !doc.frontmatter) {
    return [makeIssue(ctx, 'CTX-002', doc.displayPath, 'Missing YAML frontmatter block')];
  }
  const fm = doc.frontmatter;
  const { config } = ctx;
  const dateRe = new RegExp(config.datePattern);
  const checks = [
    () =>
      config.requiredFrontmatterFields
        .filter((field) => !fm[field] || String(fm[field]).trim().length === 0)
        .map((field) => `Missing required frontmatter field "${field}"`),
    () => (fm.kind && !config.validKinds.includes(fm.kind) ? [`Invalid frontmatter kind "${fm.kind}"`] : []),
    () => (fm.status && !config.validStatuses.includes(fm.status) ? [`Invalid frontmatter status "${fm.status}"`] : []),
    () =>
      fm.design_backend && !config.validDesignBackends.includes(fm.design_backend)
        ? [`Invalid frontmatter design_backend "${fm.design_backend}"`]
        : [],
    () =>
      fm.change_backend && !config.validChangeBackends.includes(fm.change_backend)
        ? [`Invalid frontmatter change_backend "${fm.change_backend}"`]
        : [],
    () => (fm.updated_at && !dateRe.test(String(fm.updated_at)) ? [`Invalid updated_at "${fm.updated_at}" (expected YYYY-MM-DD)`] : []),
    () =>
      fm.kind === 'change' &&
      doc.relPath.endsWith('/README.md') &&
      (!Array.isArray(fm.touches_canonical) || fm.touches_canonical.length === 0)
        ? ['Change README.md must declare non-empty touches_canonical list']
        : [],
  ];
  return checks.flatMap((check) => check()).map((msg) => makeIssue(ctx, 'CTX-002', doc.displayPath, msg));
};

const safeResolveLink = (doc, target, repoRoot) =>
  target.startsWith('/')
    ? path.join(repoRoot, target)
    : path.resolve(path.dirname(doc.absPath), target);

const linkExists = (resolvedPath) => {
  if (fs.existsSync(resolvedPath)) {
    return true;
  }
  try {
    return fs.existsSync(decodeURIComponent(resolvedPath));
  } catch {
    return false;
  }
};

const ctx001 = {
  id: 'CTX-001',
  canHandle: () => true,
  evaluate: (ctx) => [
    ...ctx.snapshot.extraContextDirs.map((dir) =>
      makeIssue(ctx, 'CTX-001', dir, `Forbidden numbered context directory "${dir}". Use context/changes/<slug>/ instead.`),
    ),
    ...(ctx.snapshot.hasContextDir
      ? []
      : [makeIssue(ctx, 'CTX-001', 'context/', 'Missing context/ directory in repository root.')]),
  ],
};

const ctx002 = {
  id: 'CTX-002',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => ctx.snapshot.activeDocs.flatMap((doc) => validateDocFrontmatter(ctx, doc)),
};

const ctx003 = {
  id: 'CTX-003',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    const ownersByTopic = ctx.snapshot.activeDocs
      .filter((doc) => doc.frontmatter?.kind === 'canonical' && doc.frontmatter?.status !== 'superseded' && doc.frontmatter?.status !== 'archived')
      .flatMap((doc) => (Array.isArray(doc.frontmatter?.owns) ? doc.frontmatter.owns.map((topic) => [topic, doc.displayPath]) : []))
      .reduce((acc, [topic, file]) => ({ ...acc, [topic]: [...(acc[topic] ?? []), file] }), {});

    return Object.entries(ownersByTopic)
      .filter(([, files]) => files.length > 1)
      .map(([topic, files]) =>
        makeIssue(ctx, 'CTX-003', files[0], `Topic "${topic}" is owned by multiple canonical docs: ${files.join(', ')}`),
      );
  },
};

const ctx004 = {
  id: 'CTX-004',
  canHandle: () => true,
  evaluate: (ctx) =>
    ctx.linkCheckDocs.flatMap((doc) =>
      extractRelativeLinks(doc.proseWithoutCode)
        .filter((target) => !linkExists(safeResolveLink(doc, target, ctx.snapshot.repoRoot)))
        .map((target) => makeIssue(ctx, 'CTX-004', doc.displayPath, `Broken relative link "${target}"`)),
    ),
};

const ctx005 = {
  id: 'CTX-005',
  canHandle: () => true,
  evaluate: (ctx) => {
    const patterns = ctx.config.localPathPatterns.map((raw) => new RegExp(raw, 'g'));
    return ctx.linkCheckDocs.flatMap((doc) => {
      const hits = Array.from(
        new Set(patterns.flatMap((re) => Array.from(doc.rawContent.matchAll(re)).map((m) => m[0]))),
      );
      return hits.map((hit) =>
        makeIssue(ctx, 'CTX-005', doc.displayPath, `Hardcoded machine-local path "${hit}" found`),
      );
    });
  },
};

const ctx006 = {
  id: 'CTX-006',
  canHandle: (ctx) => ctx.mode === 'active' && ctx.snapshot.hasCode && ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    if (!ctx.indexDoc) {
      return [];
    }
    const lower = ctx.indexDoc.rawContent.toLowerCase();
    const matchedPhrases = ctx.config.zombiePlanningPhrases.filter((phrase) => lower.includes(phrase.toLowerCase()));
    return [
      ...(ctx.indexDoc.frontmatter?.status === 'draft'
        ? [makeIssue(ctx, 'CTX-006', ctx.indexDoc.displayPath, 'Code exists in repository but context/index.md still has status: draft')]
        : []),
      ...matchedPhrases.map((phrase) =>
        makeIssue(ctx, 'CTX-006', ctx.indexDoc.displayPath, `Zombie planning phrase "${phrase}" found while codebase exists`),
      ),
    ];
  },
};

export const STRUCTURAL_RULES = [ctx001, ctx002, ctx003, ctx004, ctx005, ctx006];
