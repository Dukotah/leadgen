/*
 * Regenerates the GUI screenshots in docs/img/ from the offline demo, so they never
 * contain real business data.
 *
 *   leadgen-gui --serve --port 5057 --data-dir /tmp/leadgen-shots &
 *   npm install playwright && npx playwright install chromium     # once
 *   node scripts/capture_screenshots.js
 *
 * Environment: BASE (default http://127.0.0.1:5057), OUT (default docs/img),
 * PLAYWRIGHT_PATH (default "playwright"). Compress the PNGs afterwards with any
 * optimizer; they are committed, so keep them small.
 */
const { chromium } = require(process.env.PLAYWRIGHT_PATH || 'playwright');
const path = require('path');

const BASE = process.env.BASE || 'http://127.0.0.1:5057';
const OUT = process.env.OUT || path.join(__dirname, '..', 'docs', 'img');

const pageY = (page, sel) =>
  page.evaluate((s) => {
    const r = document.querySelector(s).getBoundingClientRect();
    return { top: r.top + window.scrollY, bottom: r.bottom + window.scrollY };
  }, sel);

(async () => {
  const browser = await chromium.launch();

  async function session(theme) {
    const ctx = await browser.newContext({ viewport: { width: 1100, height: 900 }, deviceScaleFactor: 2 });
    const page = await ctx.newPage();
    await page.goto(BASE + '/');
    await page.evaluate((t) => {
      localStorage.setItem('leadgen_tour_done', '1');
      localStorage.setItem('leadgen_theme', t);
    }, theme);
    await page.reload();
    await page.evaluate(() => document.querySelector('.firsttime').remove());
    return { ctx, page };
  }

  // 1. The search form
  let { ctx, page } = await session('light');
  await page.fill('#market', 'Austin, Texas');
  await page.locator('#catchips .chipbtn', { hasText: /^plumber$/ }).click();
  await page.locator('#catchips .chipbtn', { hasText: /^electrician$/ }).click();
  const step2 = await pageY(page, '#form>fieldset:nth-of-type(2)');
  await page.screenshot({
    path: path.join(OUT, 'gui-form.png'),
    fullPage: true,
    clip: { x: 0, y: 0, width: 1100, height: Math.ceil(step2.bottom + 14) },
  });
  await ctx.close();

  // 2. A finished (demo) run, light and dark
  for (const theme of ['light', 'dark']) {
    ({ ctx, page } = await session(theme));
    await page.click('#demo');
    await page.waitForSelector('#dls a.dl', { timeout: 30000 });
    await page.waitForSelector('#preview tbody tr');
    await page.evaluate(() => {
      // show a representative path rather than this machine's real one
      document.getElementById('savedto').textContent = 'Saved to ~/Documents/Lead Engine/exports';
      for (const id of ['logwrap', 'runmeter', 'recentwrap']) {
        const e = document.getElementById(id);
        if (e) e.style.display = 'none';
      }
    });
    const top = await pageY(page, '#summary');
    const tbl = await pageY(page, '#tablewrap');
    await page.screenshot({
      path: path.join(OUT, `gui-results${theme === 'dark' ? '-dark' : ''}.png`),
      fullPage: true,
      clip: { x: 0, y: Math.floor(top.top - 14), width: 1100, height: Math.ceil(tbl.bottom - top.top + 28) },
    });
    await ctx.close();
  }
  await browser.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
