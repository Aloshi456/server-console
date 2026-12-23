const { chromium } = require('playwright');
const res = []; const check = (n, ok, i) => { res.push(ok); console.log((ok ? 'PASS ' : 'FAIL ') + n + (i ? '  -- ' + String(i).slice(0, 200) : '')); };
(async () => {
  const b = await chromium.launch(); const p = await (await b.newContext({ viewport: { width: 1300, height: 850 }, acceptDownloads: true })).newPage();      // its own context: page.close() then asks like a person closing the tab
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.goto('file://' + require('path').resolve(__dirname, '../out/ServerConsole_TestLab.html'));
  await p.waitForSelector('[data-r="mselect"]:visible');
  await p.selectOption('[data-r="mselect"]', 'Technician 2'); await p.click('[data-r="mok"]');
  await p.waitForFunction(() => /Connect/.test(document.querySelector('[data-r="mtitle"]').textContent));
  await p.fill('[data-r="minput"]', 'test123'); await p.click('[data-r="mok"]');
  await p.waitForFunction(() => document.querySelector('[data-r="dot"]').classList.contains('connected'));
  check('Lab: pick name + password connects', true);
  const done = () => p.waitForFunction(() => document.querySelector('[data-r="stop"]').disabled && !/Running/.test(document.querySelector('[data-r="runinfo"]').textContent), null, { timeout: 15000 });
  await p.click('.sc-btn:text-is("Uptime")'); await done();
  await p.click('.sc-btn:text-is("Search rack logs")'); await p.selectOption('[data-in="rack"]', 'rack02'); await p.selectOption('[data-in="term"]', 'WARN'); await p.click('[data-r2="run"]'); await done();
  const o = await p.textContent('[data-r="out"]'); check('Lab: search output', /rack02.*WARN/.test(o), o.slice(-200));
  await p.click('.sc-btn:text-is("Ping a device")'); await p.selectOption('[data-in="host"]', '10.0.0.1'); await p.click('[data-r2="run"]');
  await p.waitForTimeout(2500); await p.click('[data-r="stop"]'); await done();
  const o2 = await p.textContent('[data-r="out"]'); check('Lab: ping stop prints statistics', /ping statistics/.test(o2) && /Stopped/.test(o2), o2.slice(-160));
  await p.screenshot({ path: 'lab_console.png' });
  await p.click('[data-r="tabHistory"]'); await p.waitForSelector('[data-r="hRows"] tr');
  await p.click('[data-r="hRows"] tr:nth-child(2)'); await p.waitForSelector('[data-r2="hout"]');
  const det = await p.textContent('[data-r="hDetail"]'); check('Lab: History detail', /Technician 2/.test(det) && /Look for=WARN/.test(det), det.slice(0, 200));
  await p.screenshot({ path: 'lab_history.png' });
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('[data-r="hCsv"]')]); check('Lab: CSV download', /\.csv$/.test(dl.suggestedFilename()));
  // a risky question: Enter (a barcode scanner ends with it) must not answer it
  await p.click('[data-r="tabConsole"]');
  await p.click('.sc-btn:has-text("Power & resets")');
  await p.selectOption('[data-r2="action"]', await p.$eval('[data-r2="action"]', s => [...s.options].find(o => /AC cycle/.test(o.textContent)).value));
  const ran = () => p.evaluate(() => document.querySelector('[data-r="out"]').textContent.length);
  const open = () => p.isVisible('[data-r="modal"]'), before = await ran();
  await p.fill('[data-in="server"]', ''); await p.click('[data-in="server"]');
  await p.keyboard.type('ZT25A104'); await p.keyboard.press('Enter'); await p.keyboard.press('Enter');      // scanner: text, then CR + LF
  await p.waitForTimeout(150); await p.keyboard.press('Enter'); await p.keyboard.type('ZT25A104'); await p.keyboard.press('Enter'); await p.waitForTimeout(200);
  check('Lab: Enter does not confirm a risky action', await open() && await ran() === before && await p.evaluate(() => document.querySelector('[data-r="stop"]').disabled), await p.textContent('[data-r="mtitle"]'));
  await p.keyboard.press('Tab'); check('Lab: Tab goes to Cancel first', await p.evaluate(() => document.activeElement.dataset.r) === 'mcancel');
  await p.keyboard.press('Escape'); check('Lab: Escape cancels', !await open() && await ran() === before);
  await p.click('[data-r2="run"]'); await p.waitForTimeout(100); await p.click('[data-r="mok"]'); await p.waitForFunction(n => document.querySelector('[data-r="out"]').textContent.length > n, before);
  check('Lab: a click on the button runs it', !await open());
  // closing or reloading the page: asks only while something runs
  const asked = []; let stay = true; p.on('dialog', d => { asked.push(d.type()); return stay ? d.dismiss() : d.accept(); });
  if (await p.isEnabled('[data-r="stop"]')) await p.click('[data-r="stop"]'); await done();
  await p.click('.sc-btn:text-is("Ping a device")'); await p.selectOption('[data-in="host"]', '10.0.0.1'); await p.click('[data-r2="run"]'); await p.waitForFunction(() => !document.querySelector('[data-r="stop"]').disabled);
  await p.close({ runBeforeUnload: true }); await p.waitForTimeout(500);
  check('Lab: closing the page while a command runs asks first', asked.join() === 'beforeunload' && !p.isClosed() && await p.isEnabled('[data-r="stop"]'), asked.join());
  await p.click('[data-r="stop"]'); await done(); await p.evaluate(() => { window.stillHere = 1; dispatchEvent(new Event('beforeunload', { cancelable: true })) || (window.stillHere = 'asked'); });
  check('Lab: no question when nothing runs', await p.evaluate(() => window.stillHere) === 1 && asked.length === 1, asked.join());
  // config tab: add a button and apply
  await p.click('[data-p="config"]');
  await p.fill('#abGroup', 'System'); await p.fill('#abLabel', 'Kernel version'); await p.fill('#abCmd', 'uname -a'); await p.click('#abAdd'); await p.click('#cfgApply');
  const m = await p.textContent('#cfgMsg'); check('Lab: add button + apply', /Applied/.test(m), m);
  await p.fill('#cfgText', '{ "server": {}, }'); await p.click('#cfgCheck'); const m2 = await p.textContent('#cfgMsg'); check('Lab: bad JSON explained', /Not valid JSON/.test(m2), m2);
  await p.click('#cfgUndo');
  const [dl2] = await Promise.all([p.waitForEvent('download'), p.click('#cfgDownload')]); const txt = require('fs').readFileSync(await dl2.path(), 'utf8');
  check('Lab: download config.json', /Kernel version/.test(txt) && /"password": ""/.test(txt));
  await p.click('[data-p="console"]'); await p.click('[data-r="tabConsole"]'); await p.click('.sc-btn:text-is("Kernel version")'); await done();
  check('Lab: new button works', /Linux testserver01/.test(await p.textContent('[data-r="out"]')));
  // sim: drop connection
  await p.click('[data-p="sim"]'); await p.click('#smDrop'); await p.click('[data-p="console"]');
  await p.waitForFunction(() => document.querySelector('[data-r="dot"]').classList.contains('connected'), null, { timeout: 10000 });
  check('Lab: reconnects after drop', true);
  await p.click('[data-p="audit"]'); const n = await p.$$eval('#auRows tr', t => t.length); check('Lab: audit log rows', n >= 5, n);
  const ev = await p.textContent('#auRows'); check('Lab: audit has RECONNECT + STOPPED', /RECONNECT/.test(ev) && /STOPPED/.test(ev));
  await p.screenshot({ path: 'lab_audit.png' });
  await p.click('[data-p="sim"]'); await p.screenshot({ path: 'lab_sim.png' });
  check('Lab: no JS errors', !errs.length, errs.join(';'));
  console.log(res.filter(Boolean).length + '/' + res.length);
  await b.close();
})().catch(e => { console.error(e); process.exit(2); });
