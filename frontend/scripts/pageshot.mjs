/**
 * Dev helper: screenshot a page of the app.
 *
 *   node scripts/pageshot.mjs /backtests ../.freepi/screenshots/light-backtests.png
 */
import puppeteer from 'puppeteer-core';
import fs from 'node:fs';
import path from 'node:path';

const url = process.argv[2] || '/';
const out = process.argv[3] || 'page.png';
const wait = Number(process.argv[4] || 7000);
const full = process.argv[5] === 'full';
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

await page.goto(`http://127.0.0.1:3100${url}`, { waitUntil: 'networkidle2', timeout: 60000 });
await new Promise((r) => setTimeout(r, wait));
fs.mkdirSync(path.dirname(out), { recursive: true });
await page.screenshot({ path: out, fullPage: full });
console.log(logs.slice(0, 10).join('\n') || 'no error');
console.log(`saved ${out}`);
await browser.close();
