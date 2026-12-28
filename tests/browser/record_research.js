// Screenshot and short recording of the Research view, from the static demo built by the real engine.
const fs = require('fs');
const path = require('path');
const {pathToFileURL} = require('url');
const {ROOT, launch} = require('./helpers');

(async () => {
  const browser = await launch();
  const videos = fs.mkdtempSync(path.join(require('os').tmpdir(), 'asof-video-'));
  const size = {width: 1280, height: 720};
  const context = await browser.newContext({viewport: size, recordVideo: {dir: videos, size}});
  const page = await context.newPage();
  const pause = () => page.waitForTimeout(1800);
  await page.goto(pathToFileURL(path.join(ROOT, 'site', 'index.html')).href);
  await page.click('#nav-research');
  await page.click('#research-sample-flawed');
  await page.locator('#research-run').waitFor();
  await page.screenshot({path: path.join(ROOT, 'docs', 'research.png')});
  await pause();
  await page.locator('#research-panel tbody tr').nth(1).locator('button').click();
  await pause();
  await page.click('#research-sample-reviewed');
  await page.click('#step-experiment');
  await pause();
  await page.click('#step-review');
  await page.locator('#research-panel tbody tr', {hasText: 'Independent reviewer'}).locator('button').click();
  await pause();
  await page.screenshot({path: path.join(ROOT, 'docs', 'research-review.png')});
  const video = page.video();
  await context.close();
  await video.saveAs(path.join(ROOT, 'docs', 'research.webm'));
  await browser.close();
  fs.rmSync(videos, {recursive: true, force: true});
})().catch(e => { console.error(e.message); process.exit(1); });
