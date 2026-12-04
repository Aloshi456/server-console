const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1300, height: 850 } });
  const errs = []; p.on('pageerror', e => errs.push(e.message)); p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  await p.goto('file://' + require('path').resolve(__dirname, '../out') + '/ServerConsole_TestLab.html');
  await p.waitForTimeout(500);
  await p.click('[data-p="selftest"]');
  const r = await p.evaluate(() => runSelfTests());
  r.state.forEach((s, i) => console.log((s.s === 'pass' ? 'PASS ' : 'FAIL ') + (i + 1) + ' ' + s.d.slice(0, 220)));
  console.log(r.pass + '/' + r.total, 'errors:', errs);
  await p.screenshot({ path: require('path').join(__dirname, 'lab_selftest.png'), fullPage: false });
  await b.close();
})().catch(e => { console.error(e); process.exit(2); });
