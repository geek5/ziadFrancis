/**
 * Dev helper: open a page in headless Chrome, wait for the app to settle and
 * report console errors.  Used to verify the UI while developing.
 *
 *   node scripts/shot.mjs http://127.0.0.1:3100/ .freepi/screenshots/viewer.png 2000
 */
import puppeteer from 'puppeteer-core';
import fs from 'node:fs';
import path from 'node:path';

const url = process.argv[2] || 'http://127.0.0.1:3100/';
const out = process.argv[3] || 'shot.png';
const wait = Number(process.argv[4] || 4000);
const clickText = process.argv[5]; // "button::label|button::label2" (several clicks, | separated)

const chromePath =
  process.env.CHROME_PATH ||
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

const browser = await puppeteer.launch({
  executablePath: chromePath,
  headless: 'new',
  args: ['--no-sandbox', '--window-size=1600,1000'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1600, height: 1000, deviceScaleFactor: 1 });

const logs = [];
page.on('console', (msg) => logs.push(`[${msg.type()}] ${msg.text()}`));
page.on('pageerror', (err) => logs.push(`[pageerror] ${err.message}`));
page.on('requestfailed', (req) => logs.push(`[requestfailed] ${req.url()} ${req.failure()?.errorText}`));

await page.goto(url, { waitUntil: 'networkidle2', timeout: 60000 }).catch((e) => logs.push(`[goto] ${e.message}`));
await new Promise((r) => setTimeout(r, wait));

for (const step of clickText ? clickText.split('|') : []) {
  const [sel, ...rest] = step.split('::');
  try {
    const buttons = await page.$$(sel || 'button');
    for (const b of buttons) {
      const text = await page.evaluate((el) => el.textContent || '', b);
      if (text.trim().toLowerCase().includes(rest.join('::').toLowerCase())) {
        await b.click();
        break;
      }
    }
    await new Promise((r) => setTimeout(r, 1500));
  } catch (e) {
    logs.push(`[click ${step}] ${e.message}`);
  }
}

fs.mkdirSync(path.dirname(out), { recursive: true });
await page.screenshot({ path: out, fullPage: false });
console.log(logs.slice(0, 40).join('\n') || 'no console output');
console.log(`saved ${out}`);
await browser.close();
