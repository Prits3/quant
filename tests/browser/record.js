// Regenerates launch screenshots and the captioned walkthrough from the static demo.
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
  for (const [name, width, height] of [['desktop', 1440, 900], ['narrow', 390, 844]]) {
    const page = await browser.newPage({viewport: {width, height}});
    await page.goto(url);
    if (name === 'desktop') await page.locator('#evidence tr').first().click();
    await page.screenshot({path: path.join(docs, `${name}.png`)});
    await page.close();
  }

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
  await caption('Did your model\u2019s inputs arrive before its decisions? This demo uses synthetic data.', null, 7);
  await caption('Each finding is one row where the answer is no, unknown, or worth checking.', '#table-wrap', 7);
  await page.locator('#evidence tr').first().click();
  await caption('Decision at 10:00, revised figure available at 12:00. The exact CSV row, with both timestamps.', null, 9);
  await caption('It says why this matters, what record to check, and what is still unknown.', '#detail-why', 8);
  await page.locator('#evidence tr').nth(1).click();
  await caption('Missing availability is reported as unknown, never as a pass.', null, 8);
  await page.click('#drawer-close');
  await page.click('#change'); await page.click('#clean-pick');
  await caption('The clean sample: no listed issue detected. That is not a certification.', null, 7);
  await page.click('#help-button');
  await caption('Help has the limits, and how to run quant on your own CSV.', null, 6);
  const seconds = Math.round((Date.now() - started) / 1000);
  const video = page.video();
  await context.close();
  await video.saveAs(path.join(out, 'walkthrough.webm'));
  console.log(`recorded about ${seconds} s`);
  await browser.close();
})().catch(e => { console.error(e.message); process.exit(1); });
