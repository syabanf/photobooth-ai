// doc.html -> PDF A4 lanskap. Pakai: node print.js ../ui-ux-we-photobooth.pdf
const { chromium } = require('playwright-core');
(async () => {
  const b = await chromium.launch({ channel: 'chrome' });
  const p = await b.newPage();
  await p.goto('file://' + __dirname + '/doc.html', { waitUntil: 'networkidle' });
  await p.evaluate(() => document.fonts.ready);
  await p.pdf({ path: process.argv[2] || '../ui-ux-we-photobooth.pdf', preferCSSPageSize: true, printBackground: true });
  await b.close();
})();
