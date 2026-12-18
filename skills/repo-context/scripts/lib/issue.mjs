/**
 * Creates a standardized validator issue object using configured default severity.
 * @param {Record<string, any>} ctx
 * @param {string} ruleId
 * @param {string} file
 * @param {string} message
 * @param {'error' | 'warn'} [overrideSeverity]
 */
export const makeIssue = (ctx, ruleId, file, message, overrideSeverity) => ({
  ruleId,
  severity: overrideSeverity ?? ctx.config.severities[ruleId] ?? 'error',
  file,
  message,
});
