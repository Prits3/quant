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
  const size = {width: 1280, height: 720};
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'asof-video-'));
  const context = await browser.newContext({viewport: size, recordVideo: {dir: temp, size}});
  const page = await context.newPage();
  const started = Date.now();
  await page.goto(base);
  if (!(await (await fetch(`${base}/agents/config`)).json()).live) throw Error('The server has no live provider.');

  const caption = async (text, target, seconds) => {
    await page.evaluate(([text, target]) => {
      let box = document.getElementById('caption');
      if (!box) {
        box = document.body.appendChild(document.createElement('div'));
        box.id = 'caption';
        box.style.cssText = 'position:fixed;left:50%;bottom:14px;transform:translateX(-50%);width:min(940px,94vw);background:#04101f;border:1px solid #4fc3a8;border-radius:6px;padding:10px 16px;font-size:19px;text-align:center;z-index:9';
        document.body.style.paddingBottom = '140px';
      }
      box.textContent = text;
      if (target) document.querySelector(target).scrollIntoView({behavior: 'smooth', block: 'start'});
    }, [text, target]);
    await page.waitForTimeout(seconds * 1000);
  };

  await caption('AsOf: were the inputs available when the model decided? This run uses synthetic sample data.', null, 5);
  await page.click('#evidence-button');
  await page.waitForSelector('#evidence tr');
  await caption('A deterministic engine audits the file first. It decides the facts.', '#workflow-title', 6);
  await caption('The agent review is optional. Excerpts are sent only after this consent, under a cost cap.', '#swarm', 5);
  await page.check('#consent');
  await page.click('#swarm-start');
  await caption('Live run: three Claude specialists work in parallel.', '#board', 7);
  await caption('The independent reviewer waits for all three.', '[data-agent=reviewer]', 3);
  await page.waitForSelector('#final:not([hidden])', {timeout: 240000});
  await caption('Every cited cell was compared with the file by code, not by another model.', '#board', 7);
  await caption('Real execution events, with no private reasoning.', '#run-log', 6);
  await caption('The final report keeps confirmed violations, possible issues and unknowns apart.', '#final', 8);
  await page.locator('#final-rows button').first().click();
  await caption('Select a finding: the engine evidence, then what each agent and the reviewer said.', '#detail', 5);
  await caption('Agreement between agents never upgrades a finding.', '#assessments', 8);
  const seconds = Math.round((Date.now() - started) / 1000);
  const state = await page.locator('#swarm-state').innerText();

  await page.evaluate(() => {
    document.getElementById('caption').remove();
    document.body.style.paddingBottom = '';
    document.querySelector('#walkthrough').open = false;
  });
  await page.setViewportSize({width: 1280, height: 900});
  await page.screenshot({path: path.join(docs, 'workflow.png'), fullPage: true});
  await page.locator('#swarm').screenshot({path: path.join(docs, 'agents.png')});
  const video = page.video();
  await context.close();
  await video.saveAs(path.join(out, 'agents-walkthrough.webm'));
  console.log(`recorded about ${seconds} s | ${state}`);
  await browser.close();
})().catch(e => { console.error(e.message); process.exit(1); });
