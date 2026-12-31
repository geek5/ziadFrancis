/**
 * Dev helper: open the Trade Explorer of a backtest with the FVG indicator on
 * and screenshot the trade chart.
 *
 *   node scripts/trade-fvgshot.mjs <backtestId> <out.png>
 */
import puppeteer from 'puppeteer-core';
import fs from 'node:fs';
import path from 'node:path';

const bt = process.argv[2] || '2fddcade67fb';
const out = process.argv[3] || 'trade-fvg.png';
const chromePath =
  process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

const browser = await puppeteer.launch({
  executablePath: chromePath,
  headless: 'new',
  args: ['--no-sandbox', '--window-size=1700,1100'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1700, height: 1100, deviceScaleFactor: 1 });
const logs = [];
page.on('pageerror', (e) => logs.push(`[pageerror] ${e.message}`));
page.on('requestfailed', (r) => logs.push(`[failed] ${r.url()}`));
page.on('response', async (res) => {
  const url = res.url();
  if (url.includes('/api/indicators/calculate')) {
    try {
      const b = await res.json();
      const rects = (b.visuals || []).filter((v) => v.type === 'rectangle');
      const ends = rects.map((v) => v.endTime);
      logs.push(`calc: ${rects.length} rects, nullEnd=${ends.filter((e) => e == null).length}, maxEnd=${Math.max(...ends)}, extendRight=${rects.filter((v) => v.extendRight).length}`);
    } catch (e) { logs.push(`calc parse: ${e.message}`); }
  }
  if (url.includes('/api/candles')) {
    try {
      const b = await res.json();
      const c = b.candles || [];
      if (c.length) logs.push(`candles: ${c.length} last=${c[c.length - 1].time}`);
    } catch (e) { logs.push(`candles parse: ${e.message}`); }
  }
});

// the Trade Explorer indicator state lives in localStorage
await page.evaluateOnNewDocument(() => {
  window.localStorage.setItem(
    'sm.tradeExplorer.indicators.v1',
    JSON.stringify({ fvg: { enabled: true, params: {} }, sessions: { enabled: false, params: {} }, market_structure: { enabled: false, params: {} } }),
  );
});

await page.goto(`http://127.0.0.1:3100/trades?backtest=${bt}`, { waitUntil: 'networkidle2', timeout: 60000 });
await new Promise((r) => setTimeout(r, 9000));

// scope = Around trade (the usual view after clicking a trade)
if (process.argv[4] === 'around') {
  await page.evaluate(() => {
    const s = Array.from(document.querySelectorAll('select')).find((el) =>
      Array.from(el.options).some((o) => o.value === 'around'),
    );
    if (s) {
      s.value = 'around';
      s.dispatchEvent(new Event('change', { bubbles: true }));
    }
  });
  await new Promise((r) => setTimeout(r, 7000));
}

// scroll down to the trade chart and clip on it
const box = await page.evaluate(() => {
  const canvases = Array.from(document.querySelectorAll('canvas'));
  const c = canvases.sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
  if (!c) return null;
  const host = c.closest('div[class*="panel"]') || c.parentElement || c;
  host.scrollIntoView({ block: 'center' });
  const r = host.getBoundingClientRect();
  return { x: r.x, y: r.y, width: r.width, height: r.height };
});
await new Promise((r) => setTimeout(r, 1500));
fs.mkdirSync(path.dirname(out), { recursive: true });
await page.screenshot({ path: out, fullPage: false });
console.log('chart box', JSON.stringify(box));
console.log(logs.slice(0, 20).join('\n') || 'no error');
console.log(`saved ${out}`);
await browser.close();
