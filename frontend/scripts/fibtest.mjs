import puppeteer from 'puppeteer-core';
const b = await puppeteer.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:'new',args:['--no-sandbox','--window-size=1600,1000']});
const p = await b.newPage();
await p.setViewport({width:1600,height:1000});
const errs=[];
p.on('pageerror', e=>errs.push(e.message));
p.on('console', m=>{ if(m.type()==='error') errs.push(m.text()); });
await p.goto('http://127.0.0.1:3100/trades', {waitUntil:'networkidle2'});
await new Promise(r=>setTimeout(r,7000));
const clickText = async (t) => {
  const done = await p.evaluate((txt) => {
    for (const el of document.querySelectorAll('button')) {
      if ((el.textContent||'').trim().toLowerCase().includes(txt.toLowerCase())) { el.click(); return true; }
    }
    return false;
  }, t);
  await new Promise(r=>setTimeout(r,600));
  return done;
};
console.log('tools', await clickText('Tools'));
console.log('fib', await clickText('Fibonacci'));
await p.mouse.click(700, 520);
await new Promise(r=>setTimeout(r,400));
await p.mouse.click(950, 380);
await new Promise(r=>setTimeout(r,1200));
console.log('chips', await p.evaluate(() => [...document.querySelectorAll('span')].map(e=>e.textContent).filter(t=>t && t.startsWith('Fib '))));
await p.screenshot({path:'../.freepi/screenshots/fib1.png'});
console.log('errors:', errs.slice(0,5));
await b.close();
