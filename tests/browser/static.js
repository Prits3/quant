// Browser checks for the static sample demo in site/, over HTTP and from disk.
const fs = require('fs');
const http = require('http');
const path = require('path');
const {pathToFileURL} = require('url');
const {ROOT, read, checker, launch, download} = require('./helpers');
const {check, finish} = checker();

const server = http.createServer((req, res) => {
  const name = {'/asof/': 'index.html', '/asof/demo-data.js': 'demo-data.js'}[req.url];
  if (!name) { res.writeHead(404); return res.end(); }
  res.writeHead(200, {'Content-Type': name.endsWith('.js') ? 'text/javascript' : 'text/html; charset=utf-8'});
  res.end(fs.readFileSync(path.join(ROOT, 'site', name)));
});

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await launch();
  const targets = [`http://127.0.0.1:${server.address().port}/asof/`, pathToFileURL(path.join(ROOT, 'site', 'index.html')).href];
  for (const url of targets) {
    const label = url.startsWith('file') ? 'file' : 'http';
    const page = await browser.newPage({viewport: {width: 1440, height: 900}});
    const errors = [], requests = [];
    page.on('console', m => { if (['error', 'warning'].includes(m.type())) errors.push(m.text()); });
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => requests.push(`${r.method()} ${r.url()}`));
    await page.goto(url);
    const text = s => page.locator(s).innerText();
    check(`${label}: labelled as sample demo`, (await text('.banner')).includes('Interactive sample demo') && (await text('.banner')).includes('does not audit uploads'));
    check(`${label}: no upload, run or settings controls`, !(await page.isVisible('#choose')) && !(await page.isVisible('#run')) && !(await page.isVisible('#settings-button')) && !(await page.isVisible('#nav-agents')));
    check(`${label}: flawed sample preloaded`, await page.locator('#evidence tr').count() === 4 && (await text('#run-meta')).includes('synthetic data'));
    check(`${label}: workflow and sample activity`, (await page.locator('.stage.complete').count()) === 3 && (await page.locator('.stage.review').count()) === 1 && (await page.textContent('#activity')).includes('precomputed report shown') && !(await page.textContent('#activity')).includes('Audit started'));
    await page.click('#help-button');
    check(`${label}: run instructions present`, (await text('#help')).includes('python3 app.py'));
    await page.click('#help-close');
    const exported = async id => { await page.click('#export-button'); return download(page, id); };
    await page.locator('#evidence tr').first().click();
    check(`${label}: evidence and explanation`, (await text('#detail-sentence')) === 'Available 2 hours after decision.' && (await text('#detail-why')).length > 20);
    check(`${label}: report download is the engine output`, (await exported('#download-json')).body === read('examples/expected-report.json'));
    check(`${label}: findings download is the engine output`, (await exported('#download-csv')).body === read('examples/expected-findings.csv'));
    const memo = await download(page, '#memo');
    check(`${label}: evidence memo is the engine output`, memo.body === read('examples/evidence-memo.html'));
    const input = await exported('#download-input');
    check(`${label}: sample input download`, input.name === 'energy_features.csv' && input.body === read('examples/energy_features.csv'));
    await page.click('#change');
    check(`${label}: sample picker offers both samples only`, await page.isVisible('#demo') && await page.isVisible('#clean-pick') && !(await page.isVisible('#choose')) && !(await page.isVisible('#template')));
    await page.click('#upload-back');
    await page.fill('#search', 'solar');
    check(`${label}: search`, await page.locator('#evidence tr').count() === 1);
    await page.fill('#search', '');
    await page.selectOption('#type', 'STALE_DATA');
    check(`${label}: filter`, await page.locator('#evidence tr').count() === 1);
    await page.click('#change'); await page.click('#clean-pick');
    check(`${label}: clean sample`, (await text('#outcome-title')) === 'No listed issue detected' && !(await page.isVisible('#outdated')));
    await page.click('#change'); await page.click('#demo');
    check(`${label}: switch back to flawed`, (await text('#outcome-title')) === 'Issues detected');
    await page.setViewportSize({width: 375, height: 780});
    check(`${label}: mobile has no page overflow`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    check(`${label}: no console errors`, errors.length === 0, errors.join(' | '));
    check(`${label}: only static GETs`, requests.every(r => r.startsWith('GET ') && (r.includes(url.slice(0, url.lastIndexOf('/'))) || /GET (data|blob):/.test(r))), requests.join(' '));
    await page.close();
  }
  await browser.close();
  server.close();
  finish();
})().catch(e => { console.error(e.message); process.exit(1); });
