/**
 * Open the Trade Explorer on a given backtest, select a trade by uid and
 * optionally enable an indicator, then report which visuals the API returned
 * and save a screenshot.
 *
 *   node scripts/tradecheck.mjs <backtestId> <uid> <indicatorId|-> <out.png>
 */
import puppeteer from 'puppeteer-core';

const [backtestId, uid, indicatorId, out] = process.argv.slice(2);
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
page.on('console', (m) => m.type() === 'error' && logs.push(`[console.error] ${m.text()}`));
const reqs = [];
page.on('response', async (r) => {
  if (r.url().includes('/api/indicators/calculate')) {
    try {
      const j = await r.json();
      const v = j.visuals || [];
      const byType = {};
      for (const x of v) byType[x.type] = (byType[x.type] || 0) + 1;
      const choch = v.filter((x) => JSON.stringify(x).toLowerCase().includes('choch'));
      reqs.push({ count: v.length, byType, choch: choch.map((c) => ({ id: c.id, start: c.startTime, label: c.label || c.text })) });
    } catch (e) {
      reqs.push({ error: String(e) });
    }
  }
});

await page.goto(`http://127.0.0.1:3100/trades?backtest=${backtestId}`, {
  waitUntil: 'networkidle2',
  timeout: 60000,
});
await new Promise((r) => setTimeout(r, 4000));

if (uid) {
  await page.evaluate((id) => {
    const b = [...document.querySelectorAll('button')].find((x) => x.title === id);
    b?.click();
  }, uid);
  await new Promise((r) => setTimeout(r, 3000));
}

if (indicatorId && indicatorId !== '-') {
  await page.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) => (x.textContent || '').includes('Indicators'));
    b?.click();
  });
  await new Promise((r) => setTimeout(r, 400));
  const clicked = await page.evaluate((wanted) => {
    const spans = [...document.querySelectorAll('span')];
    const name = spans.find((s) => (s.textContent || '').trim() === wanted);
    const box = name?.parentElement?.querySelector('input[type=checkbox]');
    if (!box) return 'not found';
    box.click();
    return box.checked;
  }, indicatorId === 'market_structure' ? 'Market Structure' : indicatorId);
  console.log('indicator clicked:', clicked);
  await new Promise((r) => setTimeout(r, 4000));
}

await page.screenshot({ path: out });
console.log(JSON.stringify(reqs.slice(-3), null, 1));
console.log(logs.slice(0, 5).join('\n'));
await browser.close();
