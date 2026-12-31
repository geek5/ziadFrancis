import puppeteer from 'puppeteer-core';
const browser = await puppeteer.launch({
  executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  headless: 'new', args: ['--no-sandbox', '--window-size=1600,1000'],
});
const page = await browser.newPage();
await page.setViewport({ width: 1600, height: 1000, deviceScaleFactor: 1 });
const errs = [];
page.on('pageerror', (e) => errs.push(e.message));
await page.goto('http://127.0.0.1:3100/', { waitUntil: 'networkidle2', timeout: 60000 });
await new Promise((r) => setTimeout(r, 4000));
const ok = await page.evaluate(() => {
  const rows = [...document.querySelectorAll('label, div')];
  const row = rows.find((r) => (r.textContent || '').startsWith('BigBeluga'));
  const box = row?.querySelector('input[type=checkbox]');
  if (!box) return 'not found';
  box.click();
  return box.checked;
});
console.log('bigbeluga checkbox:', ok);
await new Promise((r) => setTimeout(r, 6000));
await page.screenshot({ path: process.argv[2] || 'swings.png' });
console.log(errs.slice(0, 5).join('\n'));
await browser.close();
