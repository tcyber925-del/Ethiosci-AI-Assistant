import { pathToFileURL } from 'node:url';

const BASE_ARGS = ['--disable-dev-shm-usage', '--hide-scrollbars'];

/**
 * Launch headless Chrome with detect-and-retry:
 *   1. system Chrome (channel: 'chrome')
 *   2. system Chrome with --no-sandbox (container/sandbox failures)
 *   3. Playwright's bundled Chromium
 *   4. bundled Chromium with --no-sandbox
 * Throws an aggregated error only if every attempt fails.
 */
export async function launchBrowser({ headless = true } = {}) {
  const { chromium } = await import('playwright');
  const attempts = [
    { label: 'system chrome', options: { channel: 'chrome', args: BASE_ARGS } },
    { label: 'system chrome --no-sandbox', options: { channel: 'chrome', args: [...BASE_ARGS, '--no-sandbox'] } },
    { label: 'playwright chromium', options: { args: BASE_ARGS } },
    { label: 'playwright chromium --no-sandbox', options: { args: [...BASE_ARGS, '--no-sandbox'] } },
  ];
  const errors = [];
  for (const { label, options } of attempts) {
    try {
      return await chromium.launch({ headless, ...options });
    } catch (err) {
      errors.push(`${label}: ${err.message}`);
    }
  }
  throw new Error(`all browser launch attempts failed:\n${errors.join('\n')}`);
}

/** Open a production page and verify its seek contract. */
export async function openVideoPage(browser, cfg) {
  const page = await browser.newPage({
    viewport: { width: cfg.width, height: cfg.height },
    deviceScaleFactor: 1,
  });
  await page.goto(pathToFileURL(cfg.htmlPath).href, { waitUntil: 'load' });
  await page.waitForFunction(() => typeof window.seek === 'function', null, { timeout: 10_000 });
  const duration = await page.evaluate(() => window.DURATION);
  await page.evaluate(async () => {
    // Force-load every declared face: canvas rasterizes at fillText time and
    // `document.fonts.ready` alone resolves without triggering lazy loads.
    await Promise.all([...document.fonts].map((f) => f.load().catch(() => {})));
    await document.fonts.ready;
  });
  // Hide preview chrome (Play/Replay/time readout) for every headless consumer —
  // renders, QA stills, and tests. Human browser previews of index.html are
  // unaffected (this style is injected only into the Playwright page); keeping
  // the rule here means productions ship the template's #controls untouched.
  await page.addStyleTag({ content: '#controls { display: none !important; }' });
  return { page, duration };
}

export async function seekTo(page, t) {
  await page.evaluate((seconds) => window.seek(seconds), t);
}

export async function screenshotPNG(page) {
  return page.screenshot({ type: 'png' });
}
