import { makeIssue } from './issue.mjs';

const COMPLETED_STATUSES = new Set(['completed', 'archived']);

const isChangeDoc = (doc, changesSubdir, suffix) =>
  doc.relPath.startsWith(`${changesSubdir}/`) && doc.relPath.endsWith(suffix);

const ctx014 = {
  id: 'CTX-014',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    const { changesSubdir, changesArchiveSubdir, deltaSectionPattern } = ctx.config;
    const deltaRe = new RegExp(deltaSectionPattern, 'im');

    const deltaIssues = ctx.snapshot.activeDocs
      .filter((doc) => isChangeDoc(doc, changesSubdir, '/spec.md') && doc.frontmatter?.status === 'active')
      .filter((doc) => !deltaRe.test(doc.proseWithoutCode))
      .map((doc) =>
        makeIssue(
          ctx,
          'CTX-014',
          doc.displayPath,
          'Active change spec.md should declare at least one Delta Spec heading (##/### ADDED, MODIFIED, or REMOVED)',
        ),
      );

    const archiveIssues = ctx.snapshot.activeDocs
      .filter((doc) => isChangeDoc(doc, changesSubdir, '/README.md') && COMPLETED_STATUSES.has(doc.frontmatter?.status))
      .map((doc) =>
        makeIssue(
          ctx,
          'CTX-014',
          doc.displayPath,
          `Completed change pack still resides in context/${changesSubdir}/. Move it to context/${changesArchiveSubdir}/ during fold.`,
        ),
      );

    return [...deltaIssues, ...archiveIssues];
  },
};

const ctx015 = {
  id: 'CTX-015',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    const { changesSubdir, openspecDir } = ctx.config;
    const { hasOpenspecDir, activeOpenspecChangeDirs, rootAgentsDoc } = ctx.snapshot;
    const declaredBackend = ctx.indexDoc?.frontmatter?.change_backend ?? null;
    const indexDisplay = ctx.indexDoc?.displayPath ?? `context/${ctx.config.indexDocRelPath}`;

    const activeRepoChanges = ctx.snapshot.activeDocs.filter(
      (doc) => isChangeDoc(doc, changesSubdir, '/README.md') && doc.frontmatter?.status === 'active',
    );
    const hasActiveRepoChanges = activeRepoChanges.length > 0;
    const hasActiveOpenspecChanges = activeOpenspecChangeDirs.length > 0;

    return [
      ...(hasActiveRepoChanges && hasActiveOpenspecChanges
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              `context/${changesSubdir}/`,
              `Dual active change trackers detected (context/${changesSubdir}/ and ${openspecDir}/changes/). Use a single change backend to preserve SSOT.`,
              'error',
            ),
          ]
        : []),
      ...(declaredBackend === 'openspec' && hasActiveRepoChanges && !hasActiveOpenspecChanges
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              activeRepoChanges[0].displayPath,
              `Active change pack found in context/${changesSubdir}/ while change_backend: openspec is declared. Track feature changes in ${openspecDir}/changes/.`,
              'error',
            ),
          ]
        : []),
      ...(hasOpenspecDir && declaredBackend !== 'openspec'
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              indexDisplay,
              `Detected ${openspecDir}/ directory without "change_backend: openspec" in ${indexDisplay}. Declare change_backend: openspec or remove unused ${openspecDir}/.`,
            ),
          ]
        : []),
      ...(declaredBackend === 'openspec' && !hasOpenspecDir
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              indexDisplay,
              `Declared "change_backend: openspec" in ${indexDisplay}, but ${openspecDir}/ directory does not exist.`,
            ),
          ]
        : []),
      ...(declaredBackend === 'openspec' && rootAgentsDoc && !rootAgentsDoc.rawContent.includes(openspecDir)
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              rootAgentsDoc.displayPath,
              `Root ${ctx.config.rootAgentsFile} should reference ${openspecDir}/ when change_backend: openspec is enabled.`,
            ),
          ]
        : []),
    ];
  },
};

export const CHANGE_RULES = [ctx014, ctx015];
