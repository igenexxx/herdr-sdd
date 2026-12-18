/**
 * Multi-file interactive guide loader with mandatory `file://` protocol guard.
 * Use when a guide exceeds single-file thresholds (> 220 KB or > 35 steps).
 */

const DEFAULT_SERVE_CMD = 'npx -y http-server guide -p 8080 -c-1 -o';

export const isOpenedFromDisk = () => window.location.protocol === 'file:';

/**
 * Renders a clear local-server instruction banner when opened directly via file://.
 * @param {HTMLElement} bannerEl
 * @param {{ command?: string, message?: string }} [options]
 */
export const showFileProtocolGuard = (bannerEl, options = {}) => {
  const command = options.command ?? DEFAULT_SERVE_CMD;
  const message =
    options.message ??
    'This multi-file guide loads JSON datasets via fetch(), which browsers block on file://. Start a local static server with:';
  bannerEl.hidden = false;
  bannerEl.innerHTML = `
    <div style="padding:14px 16px;border-radius:10px;border:2px solid var(--warning);background:var(--content);font-size:13px;">
      <strong>Local HTTP Server Required</strong>
      <p style="margin:6px 0 8px;color:var(--muted-foreground);">${message}</p>
      <pre style="margin:0;padding:10px 12px;border-radius:8px;background:var(--card);border:1px solid var(--border);overflow-x:auto;"><code>${command}</code></pre>
    </div>
  `;
};

/**
 * Loads manifest.json and returns a lazy cached scenario fetcher.
 * @param {string} [manifestUrl]
 */
export const createGuideDataLoader = async (manifestUrl = './data/manifest.json') => {
  const res = await fetch(manifestUrl);
  if (!res.ok) {
    throw new Error(`Failed to load guide manifest (${res.status}): ${manifestUrl}`);
  }
  const manifest = await res.json();
  const cache = new Map();

  const loadScenario = async (scenarioId) => {
    if (cache.has(scenarioId)) return cache.get(scenarioId);
    const entry = manifest.scenarios.find((s) => s.id === scenarioId);
    if (!entry) throw new Error(`Unknown scenario "${scenarioId}" in manifest.`);
    const scRes = await fetch(entry.file);
    if (!scRes.ok) throw new Error(`Failed to load scenario (${scRes.status}): ${entry.file}`);
    const data = await scRes.json();
    cache.set(scenarioId, data);
    return data;
  };

  return { manifest, loadScenario };
};
