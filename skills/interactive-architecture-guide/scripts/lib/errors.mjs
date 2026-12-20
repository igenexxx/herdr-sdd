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

export class LayoutModelError extends Error {
  constructor(message) {
    super(message);
    this.name = 'LayoutModelError';
    this.code = 'LAYOUT_MODEL_ERROR';
  }
}

export class LayoutEngineError extends Error {
  constructor(message) {
    super(message);
    this.name = 'LayoutEngineError';
    this.code = 'LAYOUT_ENGINE_ERROR';
  }
}
