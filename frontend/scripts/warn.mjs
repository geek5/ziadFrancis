import puppeteer from 'puppeteer-core';
const b = await puppeteer.launch({executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless:'new',args:['--no-sandbox']});
const p = await b.newPage();
p.on('console', async (m) => {
  if (m.type() !== 'error') return;
  const args = await Promise.all(m.args().map(a => a.jsonValue().catch(()=>'?')));
  console.log('ERR', args.map(a => typeof a === 'string' ? a.slice(0,120) : JSON.stringify(a)).join(' || '));
});
await p.goto(process.argv[2] || 'http://127.0.0.1:3100/backtests', {waitUntil:'networkidle2'});
await new Promise(r=>setTimeout(r,4000));
await b.close();
