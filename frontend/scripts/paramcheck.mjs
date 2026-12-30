/**
 * Dev helper: verify that toggling an indicator and editing its parameters in
 * the Trade Explorer really re-queries /api/indicators/calculate with the new
 * values, and that the number of visuals changes accordingly.
 */
import puppeteer from 'puppeteer-core';

const browser = await puppeteer.launch({
  executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  headless: 'new',
  args: ['--no-sandbox', '--window-size=1600,1000'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1600, height: 1000 });

const calls = [];
page.on('response', async (r) => {
  if (!r.url().includes('/api/indicators/calculate')) return;
  try {
    const body = await r.json();
    calls.push({
      indicators: (r.request().postData() || '').slice(0, 400),
      visuals: (body.visuals || []).length,
      colors: (body.candleColors || []).length,
    });
  } catch {}
});

await page.goto('http://127.0.0.1:3100/trades', { waitUntil: 'networkidle2' });
await new Promise((r) => setTimeout(r, 5000));

// open the indicator panel
await page.evaluate(() => {
  for (const b of document.querySelectorAll('button')) {
    if ((b.textContent || '').toLowerCase().includes('indicators')) b.click();
  }
});
await new Promise((r) => setTimeout(r, 800));

const toggle = async (name) =>
  page.evaluate((n) => {
    for (const d of document.querySelectorAll('div')) {
      const txt = d.textContent || '';
      if (txt.trim().startsWith(n) && txt.length < 400) {
        const cb = d.querySelector('input[type=checkbox]');
        if (cb) {
          cb.click();
          return true;
        }
      }
    }
    return false;
  }, name);

console.log('toggle Market Structure:', await toggle('Market Structure'));
await new Promise((r) => setTimeout(r, 4000));

// open its parameters and change swing_length
await page.evaluate(() => {
  for (const b of document.querySelectorAll('button')) {
    if ((b.textContent || '').trim() === 'Market Structure') b.click();
  }
});
await new Promise((r) => setTimeout(r, 500));

const changed = await page.evaluate(() => {
  const inputs = [...document.querySelectorAll('input[type=number]')];
  const inp = inputs.find(
    (i) => i.closest('div')?.textContent?.toLowerCase().includes('swing'),
  );
  if (!inp) return 'no swing input';
  // React tracks the value internally: use the native setter so onChange fires
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    'value',
  ).set;
  setter.call(inp, '12');
  inp.dispatchEvent(new Event('input', { bubbles: true }));
  return 'set 12';
});
console.log('param edit:', changed);
await new Promise((r) => setTimeout(r, 4000));

calls.forEach((c, i) => console.log(i, 'visuals=', c.visuals, 'colors=', c.colors, c.indicators.slice(0, 200)));
await browser.close();
