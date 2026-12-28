// The research journey in the local app: real worker processes, SCRIPTED agents (no AI).
const fs = require('fs');
const os = require('os');
const path = require('path');
const {spawn} = require('child_process');
const {ROOT, checker, launch, download} = require('./helpers');
const {check, finish} = checker();

(async () => {
  const runs = fs.mkdtempSync(path.join(os.tmpdir(), 'asof-journey-'));
  const child = spawn(process.env.PYTHON || 'python3', ['-u', path.join(ROOT, 'app.py'), '--port', '0', '--runs-dir', runs,
    '--projects-file', path.join(runs, 'projects.json'),
    '--fixture-agents', '--fixture-fail-once', 'proposer'], {cwd: ROOT});
  const base = await new Promise((resolve, reject) => {
    child.stdout.on('data', d => { const m = String(d).match(/http:\/\/127\.0\.0\.1:\d+/); if (m) resolve(m[0]); });
    child.on('exit', code => reject(Error('server exited ' + code)));
  });
  const browser = await launch();
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}, acceptDownloads: true});
    const errors = [], posts = [], external = [];
    page.on('console', m => { if (['error', 'warning'].includes(m.type())) errors.push(m.text()); });
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => {
      if (r.method() === 'POST') posts.push(r.postData());
      if (!r.url().startsWith(base) && !/^(data|blob):/.test(r.url())) external.push(r.url());
    });
    const text = s => page.locator(s).innerText();
    const disabled = action => page.locator(`#research-${action}`).isDisabled();
    const job = async (action, status) => page.waitForFunction(([a, s]) => document.querySelector('#research-job').textContent.startsWith(`${a}: ${s}`), [action, status], {timeout: 30000});
    await page.goto(base);
    await page.click('#nav-research');
    await page.locator('#research-project option').nth(1).waitFor({state: 'attached'});
    check('bundled projects are listed and nothing can start without one', await page.locator('#research-project option').count() === 7 && await disabled('check'));

    await page.selectOption('#research-project', 'example-flawed-stock');
    check('before a check only the check can start', !(await disabled('check')) && await disabled('experiment') && await disabled('review') && await disabled('finalize'));
    await page.click('#research-check');
    await job('check', 'completed');
    await page.locator('#research-run').waitFor();
    check('flawed: findings shown', (await text('#research-panel')).includes('potential future-data dependency') && (await text('#research-panel')).includes('shifted_return'));
    check('flawed: experiment blocked with a reason', await disabled('experiment') && await disabled('finalize') && (await text('#research-hint')).includes('blocked'));
    await page.click('#step-export');
    check('flawed: evidence downloads', (await download(page, '#research-report')).body.includes('Potential future-data dependency') && JSON.parse((await download(page, '#research-json')).body).check.findings_total > 0);

    await page.selectOption('#research-project', 'example-clean-stock');
    await page.waitForFunction(() => document.querySelector('#research-run').hidden);
    check('another project does not keep the old findings', await disabled('experiment'));
    const before = posts.length;
    await page.locator('#research-check').dblclick();
    await job('check', 'completed');
    check('a double click starts one job', posts.length === before + 1);
    await page.locator('#research-run').waitFor();
    check('clean: no change detected', (await text('#research-panel')).includes('no change detected'));
    await page.click('#research-experiment');
    await job('experiment', 'completed');
    await page.locator('#research-panel', {hasText: 'Holdout not scored'}).waitFor();
    check('clean: experiment result shown', (await text('#research-panel')).includes('ridge-strong'));

    check('scripted agents are labelled on the button', (await text('#research-review')).includes('scripted, no AI') && !(await page.isVisible('#research-consent-row')));
    await page.click('#research-review');
    await job('review', 'running');
    check('running state shows activity and blocks other actions', await disabled('check') && await disabled('finalize') && await page.locator('#research-project').isEnabled());
    await page.click('#nav-workspace');
    await page.waitForTimeout(400);
    await page.click('#nav-research');
    await job('review', 'failed');
    check('failed agent is reported with what to do', (await text('#research-job')).includes('Research proposer') && (await text('#research-job')).includes('Request the review again'));
    await page.click('#research-review');
    await job('review', 'completed');
    await page.locator('#research-panel', {hasText: 'SCRIPTED stand-ins'}).waitFor();
    check('the finished step opens by itself', await page.locator('#step-review').getAttribute('aria-selected') === 'true');
    check('retry completes and the result says scripted', (await text('#research-panel')).includes('SCRIPTED stand-ins, no AI'));

    await page.click('#research-finalize');
    await job('finalize', 'completed');
    await page.locator('#research-panel', {hasText: 'Holdout, scored once'}).waitFor();
    check('holdout scored and the configuration frozen', await disabled('experiment') && await disabled('review') && await disabled('finalize') && (await text('#research-hint')).includes('frozen'));
    await page.click('#step-export');
    check('clean: report downloads with the holdout', (await download(page, '#research-report')).body.includes('**Holdout** (scored once'));
    await page.click('#nav-reports');
    await page.click('#nav-research');
    check('results survive navigation', await page.isVisible('#research-report') && await page.locator('#research-project').inputValue() === 'example-clean-stock');
    await page.reload();
    await page.click('#nav-research');
    await page.locator('#research-project option').nth(1).waitFor({state: 'attached'});
    await page.selectOption('#research-project', 'example-clean-stock');
    await page.locator('#research-run').waitFor();
    check('results survive a reload', (await text('#step-experiment')).includes('holdout scored'));

    await page.click('#research-sample-flawed');
    await page.locator('#research-title', {hasText: 'flawed ·'}).waitFor();
    check('a sample is not tied to the selected project', await page.locator('#research-project').inputValue() === '' && await disabled('check'));
    await page.setViewportSize({width: 375, height: 780});
    await page.selectOption('#research-project', 'example-flawed-stock');
    await page.locator('#research-run').waitFor();
    check('mobile has no page overflow', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    check('the browser sends only project, action and consent', posts.every(p => Object.keys(JSON.parse(p)).sort().join() === 'action,consent,project'), posts.join());
    check('no console errors or warnings', errors.length === 0, errors.join(' | '));
    check('no external requests', external.length === 0, external.join());
  } finally {
    await browser.close();
    child.kill();
    fs.rmSync(runs, {recursive: true, force: true});
  }
  finish();
})().catch(e => { console.error(e.message); process.exit(1); });
