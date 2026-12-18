import fs from 'node:fs';
import path from 'node:path';
import { extractRelativeLinks, parseMarkdownTables } from './frontmatter.mjs';
import { makeIssue } from './issue.mjs';

const EMPTY_CELL_VALUES = new Set(['', '-', '–', '—', 'tbd', 'todo', 'n/a', '?']);

const isRequiredQuestionCol = (header) => {
  const lower = header.trim().toLowerCase();
  return lower === 'default' || lower.startsWith('default ') || lower === 'if it fails';
};

const ctx007 = {
  id: 'CTX-007',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) =>
    ctx.snapshot.activeDocs
      .filter((doc) => doc.frontmatter?.status === 'active' && Array.isArray(doc.frontmatter?.code_refs))
      .flatMap((doc) =>
        doc.frontmatter.code_refs
          .filter((refPath) => !fs.existsSync(path.resolve(ctx.snapshot.repoRoot, refPath)))
          .map((refPath) =>
            makeIssue(ctx, 'CTX-007', doc.displayPath, `Missing code_refs target "${refPath}"`),
          ),
      ),
};

const COMPLETED_CHANGE_STATUSES = new Set(['completed', 'archived']);

const ctx008 = {
  id: 'CTX-008',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    const docsById = Object.fromEntries(
      [...ctx.snapshot.allContextDocs, ...ctx.snapshot.activeDocs]
        .filter((doc) => typeof doc.frontmatter?.id === 'string')
        .map((doc) => [doc.frontmatter.id, doc]),
    );
    const completedChanges = [...ctx.snapshot.activeDocs, ...ctx.snapshot.archivedChangeDocs].filter(
      (doc) =>
        doc.relPath.startsWith(`${ctx.config.changesSubdir}/`) &&
        doc.relPath.endsWith('/README.md') &&
        COMPLETED_CHANGE_STATUSES.has(doc.frontmatter?.status) &&
        Array.isArray(doc.frontmatter?.touches_canonical),
    );
    return completedChanges.flatMap((changeDoc) =>
      changeDoc.frontmatter.touches_canonical.flatMap((targetId) => {
        const target = docsById[targetId];
        if (!target) {
          return [makeIssue(ctx, 'CTX-008', changeDoc.displayPath, `Completed change references unknown canonical id "${targetId}"`)];
        }
        const targetDate = String(target.frontmatter?.updated_at ?? '');
        const changeDate = String(changeDoc.frontmatter?.updated_at ?? '');
        return targetDate < changeDate
          ? [makeIssue(ctx, 'CTX-008', changeDoc.displayPath, `Canonical doc "${targetId}" (updated_at: ${targetDate}) was not folded after change (${changeDate})`)]
          : [];
      }),
    );
  },
};

const ctx009 = {
  id: 'CTX-009',
  canHandle: (ctx) => Boolean(ctx.openQuestionsDoc),
  evaluate: (ctx) =>
    parseMarkdownTables(ctx.openQuestionsDoc.proseWithoutCode).flatMap((table) => {
      const checkedCols = table.headers.filter(isRequiredQuestionCol);
      return table.rows.flatMap((row, rowIndex) =>
        checkedCols
          .filter((col) => EMPTY_CELL_VALUES.has(String(row[col] ?? '').trim().toLowerCase()))
          .map((col) =>
            makeIssue(
              ctx,
              'CTX-009',
              ctx.openQuestionsDoc.displayPath,
              `Empty or placeholder value in "${col}" column (table row ${rowIndex + 1})`,
            ),
          ),
      );
    }),
};

const classifyAssetIssue = (ctx, asset) => {
  const { forbiddenBinaryExtensions, allowedDiagramExtensions, budgets } = ctx.config;
  if (forbiddenBinaryExtensions.includes(asset.ext)) {
    return [makeIssue(ctx, 'CTX-010', asset.displayPath, `Forbidden binary asset "${asset.ext}" in context/. Move evidence to .evidence/`)];
  }
  if (asset.ext === '.svg' && asset.byteSize > budgets.maxSvgBytes) {
    return [makeIssue(ctx, 'CTX-010', asset.displayPath, `SVG exceeds ${budgets.maxSvgBytes} bytes (${asset.byteSize} bytes)`)];
  }
  if (!allowedDiagramExtensions.includes(asset.ext) && asset.byteSize > budgets.maxNonMarkdownBytes) {
    return [makeIssue(ctx, 'CTX-010', asset.displayPath, `Non-markdown file exceeds ${budgets.maxNonMarkdownBytes} bytes (${asset.byteSize} bytes)`)];
  }
  return [];
};

const ctx010 = {
  id: 'CTX-010',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => ctx.snapshot.activeAssets.flatMap((asset) => classifyAssetIssue(ctx, asset)),
};

const ctx011 = {
  id: 'CTX-011',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    const { maxLinesWarn, maxLinesError, maxTotalCanonicalMarkdownBytes } = ctx.config.budgets;
    const perFileIssues = ctx.snapshot.activeDocs.flatMap((doc) => {
      if (doc.lineCount > maxLinesError) {
        return [makeIssue(ctx, 'CTX-011', doc.displayPath, `File has ${doc.lineCount} lines (hard limit ${maxLinesError})`, 'error')];
      }
      if (doc.lineCount > maxLinesWarn) {
        return [makeIssue(ctx, 'CTX-011', doc.displayPath, `File has ${doc.lineCount} lines (recommended <= ${maxLinesWarn})`, 'warn')];
      }
      return [];
    });
    const totalIssues =
      ctx.snapshot.totalActiveCanonicalBytes > maxTotalCanonicalMarkdownBytes
        ? [
            makeIssue(
              ctx,
              'CTX-011',
              'context/',
              `Active canonical markdown size ${ctx.snapshot.totalActiveCanonicalBytes} bytes exceeds ${maxTotalCanonicalMarkdownBytes} bytes`,
              'error',
            ),
          ]
        : [];
    return [...perFileIssues, ...totalIssues];
  },
};

const ctx012 = {
  id: 'CTX-012',
  canHandle: () => true,
  evaluate: (ctx) => {
    const { rootAgentsDoc } = ctx.snapshot;
    if (!rootAgentsDoc) {
      return [makeIssue(ctx, 'CTX-012', ctx.config.rootAgentsFile, `Missing root ${ctx.config.rootAgentsFile}`)];
    }
    const linksToIndex = extractRelativeLinks(rootAgentsDoc.proseWithoutCode).some(
      (target) => target === 'context/index.md' || target === './context/index.md',
    );
    return linksToIndex
      ? []
      : [makeIssue(ctx, 'CTX-012', rootAgentsDoc.displayPath, `Root ${ctx.config.rootAgentsFile} does not link to context/index.md`)];
  },
};

const ctx013 = {
  id: 'CTX-013',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    if (!ctx.guardrailsDoc) {
      return [makeIssue(ctx, 'CTX-013', `context/${ctx.config.guardrailsDocRelPath}`, `Missing ${ctx.config.guardrailsDocRelPath}`)];
    }
    return ctx.config.requiredGuardrailPatterns
      .filter(({ pattern }) => !new RegExp(pattern, 'i').test(ctx.guardrailsDoc.rawContent))
      .map(({ slug }) =>
        makeIssue(ctx, 'CTX-013', ctx.guardrailsDoc.displayPath, `Missing required guardrail pillar "${slug}"`),
      );
  },
};

export const INTEGRITY_RULES = [ctx007, ctx008, ctx009, ctx010, ctx011, ctx012, ctx013];
