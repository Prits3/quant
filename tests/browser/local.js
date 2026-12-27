// Browser checks for the local app. Starts app.py itself on a free port.
const fs = require('fs');
const os = require('os');
const path = require('path');
const {spawn} = require('child_process');
const {ROOT, read, checker, launch, download: save} = require('./helpers');

const {check, finish} = checker();
const shots = process.env.SHOTS || fs.mkdtempSync(path.join(os.tmpdir(), 'asof-shots-'));
function startServer(...extra) {
  const child = spawn(process.env.PYTHON || 'python3', ['-u', path.join(ROOT, 'app.py'), '--port', '0', ...extra],
    {env: {...process.env, PYTHONDONTWRITEBYTECODE: '1'}});
  return new Promise((resolve, reject) => {
    child.stdout.on('data', data => { const m = String(data).match(/http:\/\/127\.0\.0\.1:\d+/); if (m) resolve({child, base: m[0]}); });
    child.on('exit', code => reject(Error(`server exited ${code}`)));
  });
}
(async () => {
  const {child, base} = await startServer('--fixture-agents', '--fixture-fail-once', 'leakage');  // scripted agents, no model calls
  process.on('exit', () => child.kill());
  const browser = await launch();
  console.log('Browser', browser.version());
  const page = await browser.newPage({viewport: {width: 1366, height: 900}, acceptDownloads: true});
  const consoleErrors = [], badResponses = [], external = [];
  page.on('console', m => { if (m.type()==='error' || m.type()==='warning') consoleErrors.push(m.text()); });
  page.on('pageerror', e => consoleErrors.push('pageerror ' + e.message));
  page.on('request', r => { if (!r.url().startsWith(base) && !/^(data|blob):/.test(r.url())) external.push(r.url()); });
  await page.goto(base);
  const text = s => page.locator(s).innerText();
  const visible = s => page.locator(s).isVisible();
  const run = async () => { await page.click('#run'); await page.waitForFunction(() => !document.querySelector('#status').textContent.startsWith('Running')); };
  const download = selector => save(page, selector);

  check('walkthrough is visible first', await visible('.guide') && await page.locator('.case').count() === 2);
  const stages = async () => (await page.locator('.stage').evaluateAll(n => n.map(x => ['not_started','running','complete','review','failed','skipped'].find(c => x.classList.contains(c))))).join();
  check('workflow starts not started', await stages() === 'not_started,not_started,not_started,not_started,not_started' && (await text('#stage-detail')).includes('load a sample'));
  check('AI involvement stated', (await text('main')).includes('AI is used only if you start the agent review'));
  check('agent review waits for an audit', await page.isDisabled('#swarm-start') && (await text('#swarm-state')).includes('Run the audit first'));
  await page.click('#evidence-button'); await page.waitForSelector('#evidence tr');
  check('workflow after audit: findings need review', await stages() === 'complete,complete,complete,review,not_started', await stages());
  check('review stage is current with first evidence', (await text('[aria-current=step]')).includes('Review findings') && (await text('#stage-detail')).includes('Start here: CSV row 3'));
  await page.click('#stage-check');
  check('check stage lists checks actually run', (await text('#stage-detail')).includes('Arrived after the decision: 1') && (await text('#stage-detail')).includes('off (buffer is 0)') && (await text('#stage-detail')).includes('7 of 8 rows'));
  await page.click('#stage-load');
  check('load stage shows file, size, source', (await text('#stage-detail')).includes('energy_features.csv') && (await text('#stage-detail')).includes('Size:') && (await text('#stage-detail')).includes('synthetic'));
  const activity = await text('#activity');
  check('activity records real events without values', ['Sample dataset selected', 'Audit started', 'Required columns verified', 'Audit completed: 4 rows require review'].every(x => activity.includes(x)) && !activity.includes('DE_POWER'), activity);
  check('walkthrough button shows the evidence', (await text('#detail-sentence')) === 'Available 2 hours after decision.');
  check('explanation has why, verify and unknown', (await text('#detail-why')).includes('information it did not have') && (await text('#detail-verify')).includes('ingestion') && (await text('#detail-unknown')).length > 20);
  await page.reload();
  await run();
  check('no dataset shows file error', (await text('#file-error')).includes('Choose a CSV'));
  await page.screenshot({path: `${shots}/desktop-start.png`});

  await page.click('#demo'); await page.waitForFunction(() => document.querySelector('#filename').textContent.includes('energy'));
  check('demo labelled synthetic', await visible('#synthetic'));
  await run();
  check('demo outcome', await text('#outcome-title') === 'Issues detected');
  check('demo rows parsed', (await text('#parsed')) === '8 rows parsed');
  check('demo 4 findings', await page.locator('#evidence tr').count() === 4);
  check('first finding auto-explained', (await text('#detail-sentence')) === 'Available 2 hours after decision.');
  check('showing count', (await text('#showing')).startsWith('Showing 4 of 4 findings on 4 rows.'));
  await page.screenshot({path: `${shots}/desktop-demo.png`, fullPage: true});

  let json = await download('#download-json');
  check('json download', json.name === 'asof-report.json' && JSON.stringify(JSON.parse(json.body)) === JSON.stringify(JSON.parse(read('examples/expected-report.json'))));
  let csv = await download('#download-csv');
  check('csv download', csv.name === 'asof-findings.csv' && csv.body === read('examples/expected-findings.csv'));
  const tpl = await download('#template');
  check('template download', tpl.body.trim() === 'decision_id,asset,feature,decision_time,available_time');

  await page.fill('#search', 'load_fore');
  check('search', await page.locator('#evidence tr').count() === 1 && (await text('#showing')).includes('1 match'));
  check('filtered export is complete', (await download('#download-csv')).body === csv.body);
  await page.fill('#search', 'zzz');
  check('no-match empty state', (await text('#empty')).startsWith('No matching findings'));
  await page.fill('#search', '');
  await page.selectOption('#type', 'DUPLICATE_SELECTION');
  check('type filter', await page.locator('#evidence tr').count() === 1 && (await text('#detail-sentence')).includes('CSV row 7'));
  await page.selectOption('#type', '');

  // keyboard selection
  await page.locator('#evidence tr').nth(1).locator('button').focus(); await page.keyboard.press('Enter');
  check('keyboard selects finding', (await text('#detail-sentence')).startsWith('Cannot verify'));

  // Agent review with scripted agents: run, failure, retry, assessments, export, cancel, outdated.
  check('fixture is labelled', (await text('#swarm-state')).includes('SCRIPTED FIXTURE mode: canned agent text, no AI'));
  await page.click('#swarm-start');
  await page.waitForSelector('[data-agent=inspector].running');
  check('specialists run together while reviewer waits', await page.locator('.agent.running').count() === 4 && await page.locator('[data-agent=reviewer].waiting').count() === 1 && !(await page.isDisabled('#swarm-cancel')));
  await page.waitForSelector('#final:not([hidden])', {timeout: 30000});
  check('failed agent is shown and run is incomplete', await page.locator('[data-agent=leakage].failed').count() === 1 && (await text('#swarm-state')).includes('Incomplete') && (await text('#final-headline')).includes('incomplete'));
  await page.click('#swarm-retry');
  await page.waitForFunction(() => document.querySelector('#swarm-state').textContent.includes('Completed'), null, {timeout: 30000});
  check('retry completes every agent', await page.locator('.agent.completed').count() === 5);
  check('final report lists engine results', (await page.locator('#final-rows tr').count()) === 4 && (await text('#final-rows')).includes('Confirmed violation'));
  await page.locator('#final-rows button').first().click();
  check('finding shows each reviewer assessment', (await text('#assessments')).includes('SCRIPTED FIXTURE') && (await text('#assessments')).includes('Independent reviewer: supported'));
  check('markdown report export', (await download('#export-md')).body.includes('SCRIPTED FIXTURE - no AI was used'));
  check('json report export', JSON.parse((await download('#export-run')).body).engine_report.rows === 8);
  await page.click('#swarm-start');
  await page.waitForSelector('[data-agent=inspector].running');
  await page.click('#swarm-cancel');
  await page.waitForFunction(() => document.querySelector('#swarm-state').textContent.includes('Cancelled'));
  check('cancel stops the agents', await page.locator('.agent.cancelled').count() === 4 && !(await page.isDisabled('#swarm-retry')));

  await page.fill('#buffer', '5');
  check('settings change clears the agent review', (await text('#swarm-state')).includes('cleared') && !(await visible('#final')) && await page.isDisabled('#swarm-start'));
  check('settings change marks outdated', await visible('#outdated') && await page.isDisabled('#download-json') && await page.isDisabled('#download-csv'));
  check('settings change resets dependent stages only', await stages() === 'complete,complete,not_started,not_started,not_started' && (await text('#stage-detail')).includes('outdated'), await stages());
  await run();
  check('rerun uses new buffer', (await text('#run-meta')).includes('Availability buffer: 5 s') && await page.locator('#evidence tr').count() === 5 && !(await visible('#outdated')));
  check('rerun export settings', JSON.parse((await download('#download-json')).body).settings.safety_seconds === 5);

  await page.fill('#buffer', '');
  await run();
  check('empty buffer is an error, not zero', (await text('#buffer-error')).length > 0 && await visible('#outdated'));
  await page.fill('#buffer', '0'); await page.fill('#age', 'abc'); await run();
  check('bad age error beside control, input kept', (await text('#age-error')).length > 0 && await page.inputValue('#age') === 'abc');
  await page.fill('#age', '24');

  await page.click('#clean'); await page.waitForFunction(() => document.querySelector('#filename').textContent.includes('clean'));
  check('dataset change marks outdated', await visible('#outdated'));
  check('dataset change resets validation too', await stages() === 'complete,not_started,not_started,not_started,not_started', await stages());
  await run();
  check('clean outcome', await text('#outcome-title') === 'No listed issue detected' && (await text('#empty')) === 'No findings detected by these checks.' && !(await visible('#detail')));
  await page.screenshot({path: `${shots}/desktop-clean.png`, fullPage: true});

  const up = async (name, buffer) => { await page.setInputFiles('#file', {name, mimeType: 'text/csv', buffer: Buffer.from(buffer)}); await page.waitForFunction(() => !document.querySelector('#run').disabled); };
  const H = 'decision_id,asset,feature,decision_time,available_time\n';
  await up('unknown.csv', H + 'd1,A,f,2026-01-02T10:00:00Z,\n'); await run();
  check('unknown metadata stage is not a pass', await stages() === 'complete,complete,complete,review,not_started' && (await page.getAttribute('#stage-review', 'class')).includes('unknown'), await stages());
  await download('#download-csv'); await page.waitForFunction(() => document.querySelector('#stage-export').classList.contains('complete'));
  check('export is logged and completes the stage', (await text('#activity')).includes('CSV download started'));
  check('unknown-only outcome', await text('#outcome-title') === 'Insufficient metadata to assess' && !(await visible('#synthetic')));
  const xss = '<img src=x onerror="window.pwned=1">';
  await up(xss.replace(/"/g, "'") + '.csv', H + `"=1+1","${xss.replace(/"/g,'""')}",<script>window.pwned=2</script>,2026-01-02T10:00:00Z,2026-01-02T12:00:00Z\n`); await run();
  check('uploaded text renders as text', await page.evaluate(() => window.pwned) === undefined && await page.locator('main img, main script').count() === 0 && (await text('#evidence')).includes('<img src=x'));
  check('upload csv formula escaped', (await download('#download-csv')).body.includes(`"'=1+1"`));

  await up('empty.csv', ''); await run();
  check('empty file error', (await text('#file-error')).includes('Missing columns'));
  check('failed validation stops dependent stages', await stages() === 'complete,failed,skipped,skipped,skipped' && (await text('#stage-detail')).includes('No rows were audited') && !(await visible('#results')), await stages());
  await up('header.csv', H); await run();
  check('header-only error', (await text('#file-error')).includes('no data rows'));
  await up('quote.csv', H + 'd1,A,"f,2026-01-02T10:00:00Z,\n'); await run();
  check('broken quoting error', (await text('#file-error')).includes('unbalanced quotes'));
  await up('latin.csv', Buffer.from([0x61, 0xff, 0x62]));
  check('non-UTF-8 error', (await text('#file-error')).includes('UTF-8'));
  check('unreadable file fails the load stage', await stages() === 'failed,skipped,skipped,skipped,skipped', await stages());

  let many = H; for (let i = 0; i < 700; i++) many += `d${i},A,feature_with_a_long_name_${i},2026-01-02T10:00:00Z,2026-01-02T12:00:00Z\n`;
  await up('many.csv', many); await run();
  check('display limit', await page.locator('#evidence tr').count() === 500 && (await text('#showing')).includes('Showing 500 of 700'));
  check('all findings exported', JSON.parse((await download('#download-json')).body).findings.length === 700 && (await download('#download-csv')).body.trim().split('\r\n').length === 701);
  const sticky = await page.evaluate(() => { const w = document.querySelector('#table-wrap'); w.scrollTop = 2000; return Math.abs(document.querySelector('#table-wrap th').getBoundingClientRect().top - w.getBoundingClientRect().top); });
  check('sticky header', sticky < 3, sticky);

  await page.setViewportSize({width: 375, height: 780});
  await page.click('#demo'); await page.waitForFunction(() => document.querySelector('#filename').textContent.includes('energy')); await run();
  const m = await page.evaluate(() => ({page: document.documentElement.scrollWidth, view: innerWidth, sw: document.querySelector('#table-wrap').scrollWidth, cw: document.querySelector('#table-wrap').clientWidth}));
  check('mobile: no page overflow', m.page <= m.view, JSON.stringify(m));
  check('mobile: table scrolls', m.sw > m.cw, JSON.stringify(m));
  await page.screenshot({path: `${shots}/mobile-demo.png`, fullPage: true});
  check('no console errors or warnings (excluding expected 400s)', consoleErrors.filter(e => !/status of 400/.test(e)).length === 0, consoleErrors.join(' | '));
  check('no external requests', external.length === 0, external.join());
  await browser.close();
  finish();
  child.kill();
})().catch(e => { console.error(e.message); process.exit(1); });
