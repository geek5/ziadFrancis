/**
 * Dev helper: verify indicator selection/parameters survive a reload and a
 * backtest switch (localStorage persistence).
 */
import puppeteer from 'puppeteer-core';

const b = await puppeteer.launch({
  executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  headless: 'new',
  args: ['--no-sandbox', '--window-size=1600,1000'],
});
const p = await b.newPage();
await p.setViewport({ width: 1600, height: 1000 });
const errs = [];
p.on('pageerror', (e) => errs.push(e.message));
p.on('console', (m) => {
  if (m.type() === 'error') errs.push(m.text());
});

await p.goto('http://127.0.0.1:3100/trades', { waitUntil: 'networkidle2' });
await new Promise((r) => setTimeout(r, 7000));

const clickText = async (t) => {
  const ok = await p.evaluate((txt) => {
    for (const el of document.querySelectorAll('button')) {
      if ((el.textContent || '').trim().toLowerCase().includes(txt.toLowerCase())) {
        el.click();
        return true;
      }
    }
    return false;
  }, t);
  await new Promise((r) => setTimeout(r, 700));
  return ok;
};

await clickText('indicators');
// toggle "Market Structure" on
const toggled = await p.evaluate(() => {
  for (const d of document.querySelectorAll('div')) {
    const span = d.querySelector('span');
    if (span && (span.textContent || '').trim() === 'Market Structure') {
      const cb = d.querySelector('input[type=checkbox]');
      if (cb && !cb.checked) {
        cb.click();
        return true;
      }
    }
  }
  return false;
});
console.log('toggled market_structure:', toggled);
await new Promise((r) => setTimeout(r, 1500));

// edit a parameter through the modal
await p.evaluate(() => {
  for (const el of document.querySelectorAll('button')) {
    if ((el.textContent || '').trim() === '⚙ Params') el.click();
  }
});
await new Promise((r) => setTimeout(r, 800));
const edited = await p.evaluate(() => {
  const inp = [...document.querySelectorAll('input[type=number]')][0];
  if (!inp) return 'no input';
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(inp, '9');
  inp.dispatchEvent(new Event('input', { bubbles: true }));
  return inp.value;
});
console.log('param set to:', edited);
await new Promise((r) => setTimeout(r, 1000));
await p.keyboard.press('Escape');

const stored = await p.evaluate(() => window.localStorage.getItem('sm.tradeExplorer.indicators.v1'));
console.log('stored:', stored);

// reload: the state must come back
await p.reload({ waitUntil: 'networkidle2' });
await new Promise((r) => setTimeout(r, 6000));
await clickText('indicators');
const afterReload = await p.evaluate(() => {
  for (const d of document.querySelectorAll('div')) {
    const span = d.querySelector('span');
    if (span && (span.textContent || '').trim() === 'Market Structure') {
      const cb = d.querySelector('input[type=checkbox]');
      return cb ? cb.checked : 'no cb';
    }
  }
  return 'row not found';
});
console.log('market_structure enabled after reload:', afterReload);

// switch backtest: state must stay
await p.evaluate(() => {
  const cards = [...document.querySelectorAll('button')].filter((x) =>
    (x.textContent || '').includes('trades'),
  );
  if (cards[1]) cards[1].click();
});
await new Promise((r) => setTimeout(r, 4000));
await clickText('indicators');
const afterSwitch = await p.evaluate(() => {
  for (const d of document.querySelectorAll('div')) {
    const span = d.querySelector('span');
    if (span && (span.textContent || '').trim() === 'Market Structure') {
      const cb = d.querySelector('input[type=checkbox]');
      return cb ? cb.checked : 'no cb';
    }
  }
  return 'row not found';
});
console.log('market_structure enabled after switching backtest:', afterSwitch);
console.log('errors:', errs.slice(0, 4));
await p.screenshot({ path: '../.freepi/screenshots/persist1.png' });
await b.close();
