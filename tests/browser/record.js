// Regenerates launch screenshots and the captioned walkthrough from the static demo.
const {spawn} = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const {pathToFileURL} = require('url');
const {ROOT, launch} = require('./helpers');

const out = path.join(ROOT, 'launch');   // video (not committed)
const docs = path.join(ROOT, 'docs');    // README screenshots
fs.mkdirSync(out, {recursive: true});
const url = pathToFileURL(path.join(ROOT, 'site', 'index.html')).href;

(async () => {
  const browser = await launch();
  for (const [name, width, height] of [['desktop', 1280, 800], ['narrow', 390, 844]]) {
    const page = await browser.newPage({viewport: {width, height}});
    await page.goto(url);
    await page.screenshot({path: path.join(docs, `${name}.png`)});
    await page.close();
  }

  // The completed workflow in the real local app, so the activity entries are real audit events.
  const server = spawn('python3', ['-u', path.join(ROOT, 'app.py'), '--port', '0'], {env: {...process.env, PYTHONDONTWRITEBYTECODE: '1'}});
  const base = await new Promise(resolve => server.stdout.on('data', d => resolve(String(d).match(/http:\/\/127\.0\.0\.1:\d+/)[0])));
  const app = await browser.newPage({viewport: {width: 1280, height: 900}});
  await app.goto(base);
  await app.locator('#walkthrough summary').click();
  await app.click('#demo');
  await app.locator('#run:not([disabled])').click();
  await app.waitForSelector('#evidence tr');
  await Promise.all([app.waitForEvent('download'), app.click('#download-json')]);
  await app.screenshot({path: path.join(docs, 'workflow.png'), fullPage: true});
  await app.close();
  server.kill();

  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'asof-video-'));
  const size = {width: 1280, height: 720};
  const context = await browser.newContext({viewport: size, recordVideo: {dir: temp, size}});
  const page = await context.newPage();
  const started = Date.now();
  await page.goto(url);
  const caption = async (text, target, seconds) => {
    await page.evaluate(([text, target]) => {
      let box = document.getElementById('caption');
      if (!box) {
        box = document.body.appendChild(document.createElement('div'));
        box.id = 'caption';
        box.style.cssText = 'position:fixed;left:50%;bottom:18px;transform:translateX(-50%);width:min(900px,92vw);background:#04101f;border:1px solid #4fc3a8;border-radius:6px;padding:12px 18px;font-size:20px;text-align:center;z-index:9';
        document.body.style.paddingBottom = '160px';
      }
      box.textContent = text;
      if (target) document.querySelector(target).scrollIntoView({behavior: 'smooth', block: 'start'});
    }, [text, target]);
    await page.waitForTimeout(seconds * 1000);
  };
  await caption('Could your model actually have known this at the time? This demo uses synthetic data.', null, 6);
  await caption('A decision is made at 10:00, but the revised figure only arrives at 12:00.', '#walkthrough', 7);
  await caption('A forecast about 16:00 that arrived at 09:00 is fine. The future target time is not leakage.', null, 7);
  await page.click('#evidence-button');
  await caption('AsOf points to the exact CSV row, with both timestamps.', '#detail', 7);
  await caption('It says why this matters, what record to check, and what is still unknown.', '#detail-why', 7);
  await caption('Missing availability is reported as unknown, never as a pass.', '#results', 3);
  await page.locator('#evidence tr').nth(1).click();
  await caption('Missing availability is reported as unknown, never as a pass.', '#detail', 5);
  await page.click('#clean');
  await caption('The clean sample: no listed issue detected. That is not a certification.', '#results', 6);
  await caption('To audit your own CSV, run AsOf locally: python3 app.py', '#run-locally', 6);
  const seconds = Math.round((Date.now() - started) / 1000);
  const video = page.video();
  await context.close();
  await video.saveAs(path.join(out, 'walkthrough.webm'));
  console.log(`recorded about ${seconds} s`);
  await browser.close();
})().catch(e => { console.error(e.message); process.exit(1); });
