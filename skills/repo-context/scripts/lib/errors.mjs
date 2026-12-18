/**
 * Typed error raised when external validator configuration is missing or invalid.
 */
export class ContextConfigError extends Error {
  /**
   * @param {string} message
   * @param {string} [details]
   */
  constructor(message, details = '') {
    super(details ? `${message}: ${details}` : message);
    this.name = 'ContextConfigError';
    this.code = 'ERR_INVALID_VALIDATOR_CONFIG';
    this.exitCode = 2;
  }
}

/**
 * Typed error raised when CLI arguments fail validation.
 */
export class CliUsageError extends Error {
  /**
   * @param {string} message
   */
  constructor(message) {
    super(message);
    this.name = 'CliUsageError';
    this.code = 'ERR_INVALID_CLI_ARGS';
    this.exitCode = 2;
  }
}
