// Records a LIVE agent run and takes its screenshots. Costs money: start the app with a
// working credential first, then: node record_agents.js http://127.0.0.1:8765
const fs = require('fs');
const os = require('os');
const path = require('path');
const {ROOT, launch} = require('./helpers');

const base = process.argv[2] || 'http://127.0.0.1:8765';
const out = path.join(ROOT, 'launch');   // video (not committed)
const docs = path.join(ROOT, 'docs');    // README screenshots
fs.mkdirSync(out, {recursive: true});

(async () => {
  const browser = await launch();
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'asof-video-'));
  const size = {width: 1440, height: 900};
  const context = await browser.newContext({viewport: size, recordVideo: {dir: temp, size}});
  const page = await context.newPage();
  const started = Date.now();
  await page.goto(base);
  if (!(await (await fetch(`${base}/agents/config`)).json()).live) throw Error('The server has no live provider.');
  const wait = seconds => page.waitForTimeout(seconds * 1000);

  await wait(3);
  await page.click('#demo');
  await page.waitForSelector('#evidence tr');
  await wait(4);
  await page.screenshot({path: path.join(docs, 'workflow.png')});
  await page.click('#nav-agents');
  await page.click('#disclosure summary');
  await wait(5);
  await page.click('#disclosure summary');
  await page.check('#consent');
  await page.click('#swarm-start');
  await page.waitForSelector('[data-agent=inspector].running');
  await wait(6);
  await page.screenshot({path: path.join(docs, 'agents-running.png')});
  await page.waitForSelector('#report-node:not(:disabled)', {timeout: 240000});
  await page.click('[data-agent=availability]');
  await wait(6);
  await page.screenshot({path: path.join(docs, 'agents.png')});
  await page.click('#drawer-close');
  await page.click('#report-node');
  await wait(6);
  await page.screenshot({path: path.join(out, 'report.png'), fullPage: true});
  await page.locator('#final-rows button').first().click();
  await page.locator('#assessments').scrollIntoViewIfNeeded();
  await wait(6);
  await page.screenshot({path: path.join(out, 'assessments.png')});
  const seconds = Math.round((Date.now() - started) / 1000);
  const state = await page.locator('#swarm-state').textContent();
  const headline = await page.locator('#final-headline').textContent();
  const nodes = await page.locator('.node .state').allTextContents();
  const video = page.video();
  await context.close();
  await video.saveAs(path.join(out, 'agents-walkthrough.webm'));
  console.log(`recorded about ${seconds} s | ${state}\n${headline}\n${nodes.join(' | ')}`);
  await browser.close();
})().catch(e => { console.error(e.message); process.exit(1); });
