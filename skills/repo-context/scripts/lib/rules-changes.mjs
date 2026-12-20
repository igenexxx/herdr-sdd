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

const formatBackendSummary = (backends) =>
  backends.map((b) => `${b.name} (${b.rootDir}/)`).join(', ');

const ctx015 = {
  id: 'CTX-015',
  canHandle: (ctx) => ctx.snapshot.hasContextDir,
  evaluate: (ctx) => {
    const { changesSubdir, rootAgentsFile } = ctx.config;
    const { externalBackends, rootAgentsDoc } = ctx.snapshot;
    const allExternal = Object.values(externalBackends ?? {});
    const declaredBackend = ctx.indexDoc?.frontmatter?.change_backend ?? null;
    const declaredExternal =
      declaredBackend && declaredBackend !== 'repo-context'
        ? (externalBackends?.[declaredBackend] ?? null)
        : null;
    const indexDisplay = ctx.indexDoc?.displayPath ?? `context/${ctx.config.indexDocRelPath}`;

    const activeRepoChanges = ctx.snapshot.activeDocs.filter(
      (doc) => isChangeDoc(doc, changesSubdir, '/README.md') && doc.frontmatter?.status === 'active',
    );
    const hasActiveRepoChanges = activeRepoChanges.length > 0;
    const activeExternals = allExternal.filter((b) => b.activeItems.length > 0);
    const presentExternals = allExternal.filter((b) => b.exists);

    const dualTrackerIssues =
      hasActiveRepoChanges && activeExternals.length > 0
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              `context/${changesSubdir}/`,
              `Dual active change trackers detected (context/${changesSubdir}/ and ${formatBackendSummary(activeExternals)}). Use a single change backend to preserve SSOT.`,
              'error',
            ),
          ]
        : [];

    const multiExternalIssues =
      !hasActiveRepoChanges && activeExternals.length >= 2
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              indexDisplay,
              `Multiple concurrent active external change trackers detected (${formatBackendSummary(activeExternals)}). Use a single change backend to preserve SSOT.`,
              'error',
            ),
          ]
        : [];

    const declaredConflictIssues =
      declaredExternal && hasActiveRepoChanges && activeExternals.length === 0
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              activeRepoChanges[0].displayPath,
              `Active change pack found in context/${changesSubdir}/ while change_backend: ${declaredExternal.name} is declared. Track feature changes in ${declaredExternal.rootDir}/.`,
              'error',
            ),
          ]
        : [];

    const undeclaredDirIssues = presentExternals
      .filter((b) => b.name !== declaredBackend)
      .map((b) =>
        makeIssue(
          ctx,
          'CTX-015',
          indexDisplay,
          `Detected ${b.rootDir}/ directory without "change_backend: ${b.name}" in ${indexDisplay}. Declare change_backend: ${b.name} or remove unused ${b.rootDir}/.`,
        ),
      );

    const missingDeclaredDirIssues =
      declaredExternal && !declaredExternal.exists
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              indexDisplay,
              `Declared "change_backend: ${declaredExternal.name}" in ${indexDisplay}, but ${declaredExternal.rootDir}/ directory does not exist.`,
            ),
          ]
        : [];

    const missingAgentsRefIssues =
      declaredExternal && rootAgentsDoc && !rootAgentsDoc.rawContent.includes(declaredExternal.rootDir)
        ? [
            makeIssue(
              ctx,
              'CTX-015',
              rootAgentsDoc.displayPath,
              `Root ${rootAgentsFile} should reference ${declaredExternal.rootDir}/ when change_backend: ${declaredExternal.name} is enabled.`,
            ),
          ]
        : [];

    return [
      ...dualTrackerIssues,
      ...multiExternalIssues,
      ...declaredConflictIssues,
      ...undeclaredDirIssues,
      ...missingDeclaredDirIssues,
      ...missingAgentsRefIssues,
    ];
  },
};

export const CHANGE_RULES = [ctx014, ctx015];
