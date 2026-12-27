const {chromium} = require('playwright');
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const read = file => fs.readFileSync(path.join(ROOT, file), 'utf8');

function checker() {
  const results = [];
  return {
    check(name, ok, extra = '') { results.push(!!ok); console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok ? '' : ' :: ' + extra}`); },
    finish() {
      const failed = results.filter(x => !x).length;
      console.log(`${results.length - failed}/${results.length} passed`);
      if (failed) process.exitCode = 1;
    }
  };
}
// Set BROWSER_CHANNEL=chrome to use an installed Chrome instead of Playwright's Chromium.
const launch = () => chromium.launch(process.env.BROWSER_CHANNEL ? {channel: process.env.BROWSER_CHANNEL} : {});
async function download(page, selector) {
  const [d] = await Promise.all([page.waitForEvent('download'), page.click(selector)]);
  return {name: d.suggestedFilename(), body: fs.readFileSync(await d.path(), 'utf8')};
}
module.exports = {ROOT, read, checker, launch, download};
