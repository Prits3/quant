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
  const page = await browser.newPage({viewport: {width: 1440, height: 900}, acceptDownloads: true});
  const consoleErrors = [], badResponses = [], external = [];
  page.on('console', m => { if (m.type()==='error' || m.type()==='warning') consoleErrors.push(m.text()); });
  page.on('pageerror', e => consoleErrors.push('pageerror ' + e.message));
  page.on('request', r => { if (!r.url().startsWith(base) && !/^(data|blob):/.test(r.url())) external.push(r.url()); });
  await page.goto(base);
  const text = s => page.locator(s).innerText();
  const visible = s => page.locator(s).isVisible();
  const idle = () => page.waitForFunction(() => !['running…', 'reading…'].includes(document.querySelector('#run-status').textContent));
  const run = async () => { await page.click('#run'); await idle(); };
  const EXPORTS = ['#download-json', '#download-csv', '#export-md', '#export-run'];
  const download = async selector => {
    if (EXPORTS.includes(selector)) await page.click('#export-button');
    return save(page, selector);
  };
  const setting = async (id, value) => {
    if (!(await visible('#settings'))) await page.click('#settings-button');
    await page.fill(id, value);
  };
  const sample = async () => {
    if (!(await visible('#upload'))) await page.click('#change');
    await page.click('#demo');
    await page.waitForSelector('#evidence tr'); await idle();
  };

  check('initial screen is one upload area', await visible('#upload') && await visible('#choose') && await visible('#demo') && !(await visible('#toolbar')) && !(await visible('#results')) && !(await visible('#drawer')));
  check('one-line intro', (await text('#upload')).includes('Check whether your model’s inputs arrived before its decisions.'));
  check('format help is collapsed until opened', !(await visible('#template')));
  await page.click('#upload summary');
  const tpl = await download('#template');
  check('template download', tpl.body.trim() === 'decision_id,asset,feature,decision_time,available_time');
  await page.screenshot({path: `${shots}/desktop-start.png`});
  await page.click('#help-button');
  check('help holds examples, limits and AI statement', await page.locator('#help .case').count() === 2 && (await text('#help')).includes('AI is used only if you start the agent review') && (await text('#help')).includes('cannot show that they are true'));
  await page.keyboard.press('Escape');
  check('help closes', !(await visible('#help')));

  await page.click('#demo'); await page.waitForSelector('#evidence tr'); await idle();
  check('explore sample loads and audits in one action', await text('#outcome-title') === 'Issues detected' && !(await visible('#upload')) && (await text('#rowcount')) === '8 rows');
  check('no drawer until a finding is selected', !(await visible('#drawer')));
  const fold = await page.evaluate(() => ({bottom: document.querySelector('#evidence tr:last-child').getBoundingClientRect().bottom, height: innerHeight, page: document.documentElement.scrollHeight}));
  check('1440x900: all sample findings are above the fold', fold.bottom < fold.height - 30 && fold.page <= fold.height, JSON.stringify(fold));
  check('agents are not started by the sample', (await (await fetch(`${base}/agents/config`)).json()).available && (await text('#nav-badge')) === '');
  await page.click('#activity-drawer > summary');
  const activity = await text('#activity');
  check('activity records real events without values', ['Sample dataset selected', 'Audit started', 'Required columns verified', 'Audit completed: 4 rows require review'].every(x => activity.includes(x)) && !activity.includes('DE_POWER'), activity);
  await page.click('#activity-drawer > summary');
  await page.locator('#evidence tr').first().click();
  check('selecting a finding opens the drawer', await visible('#drawer') && (await text('#detail-sentence')) === 'Available 2 hours after decision.' && (await text('#drawer-title')) === 'row 3');
  check('drawer has timestamps, explanation and source row', (await text('#detail-list')).includes('2026-01-02T12:00:00Z') && (await text('#detail-list')).includes('+02:00:00') && (await text('#detail-why')).includes('information it did not have') && (await text('#detail-verify')).includes('ingestion') && (await text('#detail-unknown')).length > 20 && (await text('#detail-list')).includes('d1'));
  await page.screenshot({path: `${shots}/desktop-evidence.png`});
  await page.click('#drawer-close');
  check('drawer closes', !(await visible('#drawer')) && await page.locator('#evidence tr.selected').count() === 0);
  await page.locator('#evidence tr').first().click();
  await page.keyboard.press('Escape');
  check('escape closes the drawer', !(await visible('#drawer')));
  await page.click('#help-button'); await page.keyboard.press('Escape');

  await page.reload();
  check('reload returns to the upload screen', await visible('#upload'));
  await sample();
  check('demo labelled synthetic', await visible('#synthetic'));
  await run();
  check('rerun keeps the outcome', await text('#outcome-title') === 'Issues detected');
  check('demo 4 findings', await page.locator('#evidence tr').count() === 4);
  check('showing count', (await text('#showing')) === '4/4 findings');
  await page.screenshot({path: `${shots}/desktop-demo.png`});

  const memo = await save(page, '#memo');
  check('evidence memo downloads from the running app', memo.name === 'asof-evidence-memo.html' && memo.body.includes('Do not rely on this historical result yet.') && memo.body.includes('href="#row-3"'));
  let json = await download('#download-json');
  check('json download', json.name === 'asof-report.json' && JSON.stringify(JSON.parse(json.body)) === JSON.stringify(JSON.parse(read('examples/expected-report.json'))));
  let csv = await download('#download-csv');
  check('csv download', csv.name === 'asof-findings.csv' && csv.body === read('examples/expected-findings.csv'));

  await page.fill('#search', 'load_fore');
  check('search', await page.locator('#evidence tr').count() === 1 && (await text('#showing')).includes('1 match'));
  check('filtered export is complete', (await download('#download-csv')).body === csv.body);
  await page.fill('#search', 'zzz');
  check('no-match empty state', (await text('#empty')).startsWith('No matching findings'));
  await page.fill('#search', '');
  await page.selectOption('#type', 'DUPLICATE_SELECTION');
  await page.locator('#evidence tr').first().click();
  check('type filter', await page.locator('#evidence tr').count() === 1 && (await text('#detail-sentence')).includes('CSV row 7'));
  await page.selectOption('#type', '');

  // keyboard selection
  await page.locator('#evidence tr').nth(1).locator('button').focus(); await page.keyboard.press('Enter');
  check('keyboard selects finding', (await text('#detail-sentence')).startsWith('Cannot verify'));

  // Agent review with scripted agents: run, failure, retry, assessments, export, cancel, outdated.
  await page.click('#nav-agents');
  check('fixture is labelled', (await text('#swarm-state')).includes('SCRIPTED FIXTURE mode: canned agent text, no AI'));
  check('dependency map: coordinator, three specialists, reviewer, report', await page.locator('.node').count() === 6 && await page.locator('.level.three .node').count() === 3);
  await page.click('#swarm-start');
  await page.waitForSelector('[data-agent=inspector].running');
  check('specialists run together while reviewer waits', await page.locator('.node.running').count() === 4 && await page.locator('[data-agent=reviewer].waiting').count() === 1 && !(await page.isDisabled('#swarm-cancel')));
  check('current action is shown', (await text('#current-action')).includes('specialists reviewing 4 flagged rows'), await text('#current-action'));
  await page.screenshot({path: `${shots}/desktop-agents-running.png`});
  await page.waitForFunction(() => document.querySelector('#swarm-state').textContent && document.querySelector('#report-node:not(:disabled)'), null, {timeout: 30000});
  check('failed agent is shown and run is incomplete', await page.locator('[data-agent=leakage].failed').count() === 1 && (await text('#current-action')).includes('incomplete'));
  await page.click('#swarm-retry');
  await page.waitForFunction(() => document.querySelector('#current-action').textContent.startsWith('Review completed'), null, {timeout: 30000});
  check('retry completes every agent', await page.locator('.node[data-agent].completed').count() === 5);
  check('nodes show elapsed time', /Complete.* s$/.test(await text('[data-agent=inspector] .state')), await text('[data-agent=inspector] .state'));
  await page.click('[data-agent=availability]');
  check('agent node opens output and cited findings', await visible('#drawer') && (await text('#agent-detail')).includes('Scripted availability summary.') && (await text('#agent-detail')).includes('Cited findings') && (await text('#agent-detail')).includes('Events'));
  await page.screenshot({path: `${shots}/desktop-agents-done.png`});
  await page.locator('#agent-detail button.link').first().click();
  check('cited finding opens its evidence', await visible('#results') && await visible('#drawer') && (await text('#drawer-title')).startsWith('row '));
  await page.click('#nav-reports');
  check('final report lists engine results', (await page.locator('#final-rows tr').count()) === 4 && (await text('#final-rows')).includes('Confirmed violation'));
  check('reports view shows the audit record', (await text('#audit-report')).includes('energy_features.csv') && await page.locator('#checks-rows tr').count() > 5);
  await page.screenshot({path: `${shots}/desktop-reports.png`, fullPage: true});
  await page.locator('#final-rows button').first().click();
  check('finding shows each reviewer assessment', (await text('#assessments')).includes('SCRIPTED FIXTURE') && (await text('#assessments')).includes('Independent reviewer: supported'));
  check('markdown report export', (await download('#export-md')).body.includes('SCRIPTED FIXTURE - no AI was used'));
  check('json report export', JSON.parse((await download('#export-run')).body).engine_report.rows === 8);
  await page.click('#nav-agents');
  await page.click('#swarm-start');
  await page.waitForSelector('[data-agent=inspector].running');
  await page.click('#swarm-cancel');
  await page.waitForFunction(() => document.querySelector('#current-action').textContent.startsWith('Review cancelled'));
  check('cancel stops the agents', await page.locator('.node.cancelled').count() === 4 && !(await page.isDisabled('#swarm-retry')));

  await setting('#buffer', '5');
  check('settings change clears the agent review', (await text('#swarm-state')).includes('cleared') && await page.isDisabled('#swarm-start') && await page.locator('#report-node:disabled').count() === 1);
  await page.click('#nav-workspace');
  check('settings change marks outdated', await visible('#outdated') && await page.isDisabled('#export-button') && await page.isDisabled('#download-json') && await page.isDisabled('#download-csv'));
  check('settings change is shown in the header', (await text('#run-status')) === 'outdated');
  await run();
  check('rerun uses new buffer', (await text('#run-meta')).includes('buffer=5s') && await page.locator('#evidence tr').count() === 5 && !(await visible('#outdated')));
  check('rerun export settings', JSON.parse((await download('#download-json')).body).settings.safety_seconds === 5);

  await setting('#buffer', '');
  await run();
  check('empty buffer is an error, not zero', await visible('#buffer-error') && await visible('#outdated'));
  await setting('#buffer', '0'); await setting('#age', 'abc'); await run();
  check('bad age error beside control, input kept', await visible('#age-error') && await page.inputValue('#age') === 'abc');
  await setting('#age', '24');
  await page.keyboard.press('Escape');

  await page.click('#change');
  check('change dataset shows the upload area with a way back', await visible('#upload') && await visible('#upload-back'));
  await page.click('#upload-back');
  check('back keeps the current results', await visible('#results'));
  await page.click('#help-button'); await page.click('#clean');
  await page.waitForFunction(() => document.querySelector('#outcome-title').textContent.startsWith('No listed')); await idle();
  check('clean outcome', (await text('#empty')) === 'No findings detected by these checks.' && !(await visible('#drawer')));
  await page.screenshot({path: `${shots}/desktop-clean.png`});

  const up = async (name, buffer) => {
    if (!(await visible('#upload'))) await page.click('#change');
    await page.setInputFiles('#file', {name, mimeType: 'text/csv', buffer: Buffer.from(buffer)});
    await page.waitForFunction(() => document.querySelector('#run-status').textContent !== 'reading…' && !document.querySelector('#file').value);
  };
  const H = 'decision_id,asset,feature,decision_time,available_time\n';
  await page.evaluate(() => { document.querySelector('#consent').checked = true; });
  await up('new.csv', H + 'd1,A,f,2026-01-02T10:00:00Z,\n');
  check('a new dataset clears the approval to send data', !(await page.isChecked('#consent')));
  check('new dataset clears old results and waits for Run audit', !(await visible('#results')) && await visible('#ready') && await page.isDisabled('#export-button'));
  await up('unknown.csv', H + 'd1,A,f,2026-01-02T10:00:00Z,\n'); await run();
  check('unknown metadata is not a pass', (await text('#outcome-title')) === 'Insufficient metadata to assess');
  await download('#download-csv'); await page.waitForFunction(() => document.querySelector('#activity').textContent.includes('CSV download started'));
  check('export is logged', (await page.textContent('#activity')).includes('CSV download started'));
  check('unknown-only outcome', await text('#outcome-title') === 'Insufficient metadata to assess' && !(await visible('#synthetic')));
  const xss = '<img src=x onerror="window.pwned=1">';
  await up(xss.replace(/"/g, "'") + '.csv', H + `"=1+1","${xss.replace(/"/g,'""')}",<script>window.pwned=2</script>,2026-01-02T10:00:00Z,2026-01-02T12:00:00Z\n`); await run();
  await page.locator('#evidence tr').first().click();
  check('uploaded text renders as text', await page.evaluate(() => window.pwned) === undefined && await page.locator('main img, main script, #drawer img, #drawer script, .topbar img').count() === 0 && (await text('#evidence')).includes('<img src=x'));
  check('upload csv formula escaped', (await download('#download-csv')).body.includes(`"'=1+1"`));

  await up('empty.csv', ''); await run();
  check('empty file error', (await text('#file-error')).includes('Missing columns'));
  check('failed validation shows no results', !(await visible('#results')) && (await text('#run-status')) === 'failed');
  await up('header.csv', H); await run();
  check('header-only error', (await text('#file-error')).includes('no data rows'));
  await up('quote.csv', H + 'd1,A,"f,2026-01-02T10:00:00Z,\n'); await run();
  check('broken quoting error', (await text('#file-error')).includes('unbalanced quotes'));
  await up('latin.csv', Buffer.from([0x61, 0xff, 0x62]));
  check('non-UTF-8 error', (await text('#file-error')).includes('UTF-8'));
  check('unreadable file keeps the previous dataset', await visible('#upload') && (await page.textContent('#filename')) === 'quote.csv');

  let many = H; for (let i = 0; i < 700; i++) many += `d${i},A,feature_with_a_long_name_${i},2026-01-02T10:00:00Z,2026-01-02T12:00:00Z\n`;
  await up('many.csv', many); await run();
  check('display limit', await page.locator('#evidence tr').count() === 500 && (await text('#showing')).includes('500/700 findings'));
  check('all findings exported', JSON.parse((await download('#download-json')).body).findings.length === 700 && (await download('#download-csv')).body.trim().split('\r\n').length === 701);
  const sticky = await page.evaluate(() => { const w = document.querySelector('#table-wrap'); w.scrollTop = 2000; return Math.abs(document.querySelector('#table-wrap th').getBoundingClientRect().top - w.getBoundingClientRect().top); });
  check('sticky header', sticky < 3, sticky);

  await page.setViewportSize({width: 375, height: 780});
  await sample();
  const m = await page.evaluate(() => ({page: document.documentElement.scrollWidth, view: innerWidth, sw: document.querySelector('#table-wrap').scrollWidth, cw: document.querySelector('#table-wrap').clientWidth}));
  check('mobile: no page overflow', m.page <= m.view, JSON.stringify(m));
  check('mobile: table scrolls', m.sw > m.cw, JSON.stringify(m));
  check('mobile: navigation reachable', await visible('#nav-agents'));
  await page.screenshot({path: `${shots}/mobile-demo.png`});
  await page.locator('#evidence tr').first().click();
  const sheet = await page.locator('#drawer').boundingBox();
  check('mobile: evidence opens as a sheet', sheet.width === 375 && sheet.y > 100 && sheet.y + sheet.height <= 781, JSON.stringify(sheet));
  await page.screenshot({path: `${shots}/mobile-evidence.png`});
  await page.click('#drawer-close');
  await page.click('#nav-agents');
  check('mobile: agent view fits', await visible('#board') && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  // ---- generic pipeline exports: optional provenance on screen and in exports (synthetic fixtures) ----
  await page.setViewportSize({width: 1440, height: 900});
  await page.click('#nav-workspace');
  for (const name of ['crypto_inference', 'equity_training', 'fx_backtest', 'energy_forecast']) {
    if (!(await visible('#upload'))) await page.click('#change');
    await page.locator('#file').setInputFiles({name: name + '.csv', mimeType: 'text/csv', buffer: Buffer.from(read('examples/pipelines/' + name + '.csv'))});
    await page.waitForFunction(n => document.querySelector('#filename').textContent === n, name + '.csv'); await idle();
    await setting('#age', '2880'); await run();
    const meta = await text('#run-meta');
    check(name + ': pipeline, run and stage are shown', ['pipeline=synthetic', 'run=', 'stage='].every(x => meta.includes(x)), meta);
    check(name + ': one late and one unknown row', await page.locator('#evidence tr').count() === 2);
  }
  await page.locator('#evidence tr').first().click();
  const list = await text('#detail-list');
  check('evidence shows pipeline, run, stage, source, version and event time', ['pipeline', 'run', 'stage', 'source', 'version', 'event_time', 'da-0412'].every(x => list.includes(x)), list);
  await page.click('#drawer-close');
  await page.fill('#search', 'da-0412');
  check('search covers run identifiers', await page.locator('#evidence tr').count() === 2);
  await page.fill('#search', '');
  const full = JSON.parse((await download('#download-json')).body);
  check('JSON export states provenance and what was not assessed', full.provenance.runs[0] === 'da-0412' && full.not_assessed.length >= 5);
  check('CSV export carries the optional columns', (await download('#download-csv')).body.split('\r\n')[0].includes('"pipeline_id","run_id","stage"'));
  await page.click('#nav-reports');
  check('report lists what this audit did not assess', (await text('#not-assessed')).includes('Preprocessing fitted only on training data'));
  await page.click('#nav-workspace');
  await page.click('#nav-research');
  await page.click('#research-sample-flawed');
  await page.locator('#research-run').waitFor();
  check('research sample loads from the local server', (await text('#research-panel')).includes('potential future-data dependency'));
  const open = async (name, body) => { await page.setInputFiles('#research-file', {name, mimeType: 'application/json', buffer: Buffer.from(body)}); };
  await open('bad.json', '{"format": "other"}');
  await page.locator('#research-error:not(:empty)').waitFor();
  check('a file that is not a run is refused', (await text('#research-error')).includes('not a run.json') && !(await page.isVisible('#research-run')));
  await open('broken.json', '{"format": "asof-research/1"}');
  check('a damaged run is refused without page errors', (await text('#research-error')).includes('incomplete or damaged'));
  const stored = JSON.parse(read('examples/research/sample-flawed-run.json'));
  stored.name = '<img src=x onerror=alert(1)>';
  await open('run.json', JSON.stringify(stored));
  await page.locator('#research-run').waitFor();
  check('text from a run file is never treated as HTML', (await text('#research-title')).includes('<img') && await page.locator('#research img').count() === 0);
  check('no console errors or warnings (excluding expected 400s)', consoleErrors.filter(e => !/status of 400/.test(e)).length === 0, consoleErrors.join(' | '));
  check('no external requests', external.length === 0, external.join());
  await browser.close();
  finish();
  child.kill();
})().catch(e => { console.error(e.message); process.exit(1); });
