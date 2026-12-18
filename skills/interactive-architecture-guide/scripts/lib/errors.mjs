export class GuideCliUsageError extends Error {
  constructor(message) {
    super(message);
    this.name = 'GuideCliUsageError';
    this.code = 'GUIDE_CLI_USAGE_ERROR';
  }
}

export class GuideConfigError extends Error {
  constructor(message) {
    super(message);
    this.name = 'GuideConfigError';
    this.code = 'GUIDE_CONFIG_ERROR';
  }
}
