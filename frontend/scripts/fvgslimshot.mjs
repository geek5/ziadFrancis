/**
 * Dev helper: open the Viewer with the Fair Value Gap indicator only (MNQ 1m,
 * zoomed in enough to see individual candles) and screenshot it.
 *
 *   node scripts/fvgslimshot.mjs ../.freepi/screenshots/fvg-slim.png
 */
import puppeteer from 'puppeteer-core';
import fs from 'node:fs';
import path from 'node:path';

const out = process.argv[2] || 'fvg-slim.png';
const chromePath =
  process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

const browser = await puppeteer.launch({
  executablePath: chromePath,
  headless: 'new',
  args: ['--no-sandbox', '--window-size=1600,1000'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1600, height: 1000, deviceScaleFactor: 1 });
const logs = [];
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));

await page.goto('http://127.0.0.1:3100/', { waitUntil: 'networkidle2', timeout: 60000 });
await new Promise((r) => setTimeout(r, 2500));

await page.evaluate(() => {
  for (const s of Array.from(document.querySelectorAll('select'))) {
    if (Array.from(s.options).some((o) => o.value === '1m')) {
      s.value = '1m';
      s.dispatchEvent(new Event('change', { bubbles: true }));
      return;
    }
  }
});
await new Promise((r) => setTimeout(r, 3500));

await page.evaluate(() => {
  for (const row of Array.from(document.querySelectorAll('div'))) {
    const name = row.querySelector(':scope > span');
    const box = row.querySelector(':scope > input[type="checkbox"]');
    if (!name || !box) continue;
    const text = (name.textContent || '').trim();
    if (!/Sessions|Market Structure|Fair Value Gap/.test(text)) continue;
    const want = text === 'Fair Value Gap';
    if (box.checked !== want) box.click();
  }
});
await new Promise((r) => setTimeout(r, 6000));

// zoom in so the 3-candle boxes are actually visible
await page.mouse.move(900, 400);
for (let i = 0; i < 6; i += 1) {
  await page.mouse.wheel({ deltaY: -240 });
  await new Promise((r) => setTimeout(r, 350));
}
await new Promise((r) => setTimeout(r, 2500));

fs.mkdirSync(path.dirname(out), { recursive: true });
await page.screenshot({ path: out, fullPage: false });
console.log(logs.slice(0, 10).join('\n') || 'no error');
console.log(`saved ${out}`);
await browser.close();
