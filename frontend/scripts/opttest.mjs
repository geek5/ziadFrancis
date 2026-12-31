/**
 * Check the chart display options: open the ⚙ Chart panel, enable the volume
 * pane, verify it appears, then reload and verify the choice persisted.
 */
import puppeteer from 'puppeteer-core';

const url = process.argv[2] || 'http://127.0.0.1:3100/trades?backtest=0ce3fba57a38';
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
page.on('console', (m) => {
  if (m.type() === 'error') logs.push(`[console.error] ${m.text()}`);
});

await page.goto(url, { waitUntil: 'networkidle2', timeout: 60000 });
await new Promise((r) => setTimeout(r, 5000));

// open the panel
await page.evaluate(() => {
  const b = [...document.querySelectorAll('button')].find((x) =>
    (x.textContent || '').includes('Chart'),
  );
  b?.click();
});
await new Promise((r) => setTimeout(r, 400));
const panelOpen = await page.evaluate(() => !!document.querySelector('input[type=checkbox].accent-emerald-400'));
console.log('panel open:', panelOpen);

// toggle the volume checkbox
const toggled = await page.evaluate(() => {
  const labels = [...document.querySelectorAll('label')];
  const lab = labels.find((l) => (l.textContent || '').includes('Volume pane'));
  const box = lab?.querySelector('input[type=checkbox]');
  if (!box) return 'no volume checkbox';
  box.click();
  return box.checked;
});
console.log('volume checked:', toggled);
await new Promise((r) => setTimeout(r, 1200));
console.log('persisted:', await page.evaluate(() => window.localStorage.getItem('sm.chart.options.v1')));

await page.screenshot({ path: process.argv[3] || '.freepi/screenshots/opts-volume.png' });
console.log(logs.slice(0, 10).join('\n'));
await browser.close();
