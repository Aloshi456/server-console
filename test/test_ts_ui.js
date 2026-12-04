const { chromium } = require('playwright');
const URL = process.argv[2] || 'http://127.0.0.1:5077/', TARGET = process.argv[3] || 'rack06', SHOT = process.argv[4] || 'ts';
const res = []; const check = (n, ok, i) => { res.push(!!ok); console.log((ok ? 'PASS ' : 'FAIL ') + n + (i ? '  -- ' + String(i).slice(0, 160) : '')); };
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1360, height: 900 } });
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.goto(URL);
  await p.waitForSelector('[data-r="mselect"]:visible'); await p.selectOption('[data-r="mselect"]', { index: 1 }); await p.click('[data-r="mok"]');
  if (process.argv[5]) { await p.waitForFunction(() => /Connect/.test(document.querySelector('[data-r="mtitle"]').textContent) && !document.querySelector('[data-r="modal"]').hidden); await p.fill('[data-r="minput"]', process.argv[5]); await p.click('[data-r="mok"]'); }
  await p.waitForFunction(() => document.querySelector('[data-r="dot"]').classList.contains('connected'), null, { timeout: 10000 });
  check('Troubleshoot tab visible', await p.isVisible('[data-r="tabTrouble"]'));
  await p.click('[data-r="tabTrouble"]'); await p.selectOption('[data-r="tsTarget"]', TARGET); await p.waitForTimeout(400);
  const runEnabled = () => p.evaluate(() => !document.querySelector('[data-r="tsRun"]').disabled);
  check('Run test enabled with no case', await runEnabled());
  await p.click('[data-r="tsRun"]');
  await p.waitForFunction(() => /FAILED/.test(document.querySelector('[data-r="tsInfo"]').textContent), null, { timeout: 20000 });
  check('Failed test opens attempt 1', /Attempt 1/.test(await p.textContent('[data-r="tsTitle"]')), await p.textContent('[data-r="tsTitle"]'));
  check('Run test locked while steps open', !(await runEnabled()), await p.textContent('[data-r="tsLock"]'));
  await p.screenshot({ path: SHOT + '_attempt1.png' });
  for (let i = 0; i < 3; i++) {
    await p.click(`[data-r="tsSteps"] button[data-step="${i}"]`);
    await p.waitForFunction(i => document.querySelectorAll('[data-r="tsSteps"] li.done').length > i, i, { timeout: 15000 });
  }
  check('All steps done unlocks the test', await runEnabled(), await p.textContent('[data-r="tsLock"]'));
  await p.screenshot({ path: SHOT + '_ready.png' });
  await p.click('[data-r="tsRun"]');
  await p.waitForFunction(() => /attempt 2/.test(document.querySelector('[data-r="tsInfo"]').textContent), null, { timeout: 20000 });
  check('Second failure moves to attempt 2', /Attempt 2/.test(await p.textContent('[data-r="tsTitle"]')));
  const chips = await p.textContent('[data-r="tsOpen"]'); check('Open cases list shows it', chips.includes(TARGET), chips);
  await p.screenshot({ path: SHOT + '_attempt2.png' });
  check('No JS errors', !errs.length, errs.join(';'));
  console.log(res.filter(Boolean).length + '/' + res.length); await b.close();
})().catch(e => { console.error(e); process.exit(2); });
