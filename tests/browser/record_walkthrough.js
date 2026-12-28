// Records the research journey against a running local app. With agent review configured it makes
// REAL model calls within the app's --agent-budget.
//   python3 app.py --port 8799 --runs-dir /tmp/asof-walkthrough      then
//   node record_walkthrough.js http://127.0.0.1:8799
const fs = require('fs');
const os = require('os');
const path = require('path');
const {ROOT, launch} = require('./helpers');

(async () => {
  const base = process.argv[2];
  if (!base) throw Error('Give the address of a running quant app.');
  const browser = await launch();
  const videos = fs.mkdtempSync(path.join(os.tmpdir(), 'asof-video-'));
  const size = {width: 1280, height: 720};
  const context = await browser.newContext({viewport: size, recordVideo: {dir: videos, size}});
  const page = await context.newPage();
  const pause = () => page.waitForTimeout(1500);
  const done = action => page.waitForFunction(a => /: (completed|failed)/.test(document.querySelector('#research-job').textContent)
    && document.querySelector('#research-job').textContent.startsWith(a), action, {timeout: 400000});
  const run = async action => { await page.click(`#research-${action}`); await done(action); await pause(); };
  const shot = name => page.screenshot({path: path.join(ROOT, 'docs', name)});
  await page.goto(base);
  await page.click('#nav-research');
  await page.locator('#research-project option').nth(1).waitFor({state: 'attached'});
  await page.selectOption('#research-project', 'example-flawed-stock');
  await pause();
  await run('check');
  await shot('research.png');
  await page.selectOption('#research-project', 'example-clean-stock');
  await run('check');
  await run('experiment');
  await page.check('#research-consent');
  await run('review');
  console.log(await page.locator('#research-job').innerText());
  await page.locator('#research-panel tbody tr', {hasText: 'Independent reviewer'}).locator('button').click();
  await shot('research-review.png');
  await pause();
  await run('finalize');
  await page.click('#step-export');
  await pause();
  const video = page.video();
  await context.close();
  await video.saveAs(path.join(ROOT, 'docs', 'walkthrough.webm'));
  await browser.close();
  fs.rmSync(videos, {recursive: true, force: true});
})().catch(e => { console.error(e.message); process.exit(1); });
