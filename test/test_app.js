// End-to-end test of the real Python app against a local sshd.
const { chromium } = require('playwright');
const { execSync } = require('child_process');
const URL = process.argv[2] || 'http://127.0.0.1:5055/';
const results = [];
function check(name, ok, info) { results.push({ name, ok: !!ok, info: info || '' }); console.log((ok ? 'PASS ' : 'FAIL ') + name + (info ? '  -- ' + String(info).slice(0, 300) : '')); }
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1300, height: 850 } });
  const errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto(URL);
  const modal = page.locator('[data-r="modal"]');
  await modal.waitFor({ state: 'visible', timeout: 5000 });
  const techOpts = await page.$$eval('[data-r="mselect"] option', os => os.map(o => o.value));
  check('Technician picks their name from a list (no typing)', JSON.stringify(techOpts) === '["Alaa","Sam"]' && await page.isHidden('[data-r="minput"]'), techOpts);
  await page.selectOption('[data-r="mselect"]', 'Sam'); await page.click('[data-r="mok"]');
  await page.waitForFunction(() => !/Who is/.test(document.querySelector('[data-r="mtitle"]').textContent) && !document.querySelector('[data-r="modal"]').hidden, null, { timeout: 8000 });
  check('Password asked at launch (nothing saved in config)', await modal.isVisible());

  await page.fill('[data-r="minput"]', 'wrongpass'); await page.click('[data-r="mok"]');
  await page.waitForFunction(() => /Wrong/.test(document.querySelector('[data-r="mtext"]').textContent) && !document.querySelector('[data-r="modal"]').hidden, null, { timeout: 15000 }).catch(() => {});
  check('Wrong password is rejected and asked again', /Wrong/.test(await page.textContent('[data-r="mtext"]')));

  await page.fill('[data-r="minput"]', 'test123'); await page.click('[data-r="mok"]');
  await page.waitForFunction(() => document.querySelector('[data-r="dot"]').classList.contains('connected'), null, { timeout: 15000 });
  check('Correct password connects (green dot)', true, await page.textContent('[data-r="stxt"]'));
  await page.screenshot({ path: 'shot_connected.png' });

  async function runBtn(label, fill) {
    await page.click(`.sc-btn:text-is("${label}")`);
    if (fill) { for (const [k, v] of Object.entries(fill)) { const el = page.locator(`[data-in="${k}"]`); if (await el.evaluate(e => e.tagName) === 'SELECT') await el.selectOption(v); else await el.fill(v); } await page.click('[data-r2="run"]'); }
  }
  async function waitDone(ms = 20000) { await page.waitForFunction(() => document.querySelector('[data-r="stop"]').disabled && !/Running/.test(document.querySelector('[data-r="runinfo"]').textContent), null, { timeout: ms }); }
  const out = () => page.textContent('[data-r="out"]');
  const clear = () => page.click('[data-r="clear"]');

  await runBtn('Uptime'); await waitDone(); let o = await out();
  check('Uptime runs on click and streams output', /load average/.test(o) && /exit code 0/.test(o), o.slice(-120));

  await clear(); await runBtn('Disk usage'); await waitDone(); o = await out();
  check('Disk usage', /Filesystem/.test(o), o.slice(0, 120));

  await clear(); await runBtn('Rack log size', { rack: '*rack*' }); await waitDone(); o = await out();
  const all = o; check('Rack log size, all racks', /total/.test(o), o);
  await clear(); await runBtn('Rack log size', { rack: 'rack03' }); await waitDone(); o = await out();
  check('Rack log size, one rack', /total/.test(o) && o !== all, o);

  await clear(); await runBtn('Newest log files', { rack: '*rack*', count: '5' }); await waitDone(); o = await out();
  const lines = o.split('\n').filter(l => /\/exports\//.test(l) && !l.startsWith('$'));
  check('Newest log files honours "How many" = 5', lines.length === 5, lines.join(' | '));

  await clear(); await runBtn('Search rack logs', { rack: 'rack05', term: 'FAIL' }); await waitDone(); o = await out();
  check('Search rack logs finds FAIL', /rack05.*FAIL/.test(o), o.slice(0, 200));

  // injection attempts in the UI
  await clear(); await runBtn('Echo text', { txt: 'FAIL;id' }); await sleep(300);
  let err = await page.textContent('.sc-errors'); o = await out();
  check('UI blocks "FAIL;id"', /only letters/.test(err) && !/uid=/.test(o), err);
  await runBtn('Echo text', { txt: '$(id)' }); err = await page.textContent('.sc-errors');
  check('UI blocks "$(id)"', /only letters/.test(err), err);
  await runBtn('Echo text', { txt: '-f/etc/passwd' }); err = await page.textContent('.sc-errors');
  check('UI blocks option injection "-f/etc/passwd"', /dash/.test(err), err);

  // injection straight at the API (bypassing the UI)
  const api = await page.evaluate(async () => {
    const tok = TOKEN, post = (b) => fetch('/api/run', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Token': tok }, body: JSON.stringify(b) }).then(async r => ({ s: r.status, t: await r.text() }));
    // Look buttons up by what they are, not by position (v2.3 put category buttons first).
    const cfg = await fetch('/api/config', { headers: { 'X-Token': tok } }).then(r => r.json());
    const find = pred => { for (const g of cfg.groups) for (const b of g.buttons) if (pred(b)) return b.id; return 'missing'; };
    const TXT = find(b => (b.inputs || []).some(i => i.name === 'txt')), RACK = find(b => b.label === 'Rack log size'), UP = find(b => b.label === 'Uptime');
    return {
      semi: await post({ button: TXT, values: { txt: 'a; id' }, technician: 'Sam' }),
      backtick: await post({ button: TXT, values: { txt: 'a`id`' }, technician: 'Sam' }),
      newline: await post({ button: TXT, values: { txt: 'abc\nid' }, technician: 'Sam' }),
      badselect: await post({ button: RACK, values: { rack: '*; id #' }, technician: 'Sam' }),
      notech: await post({ button: UP, values: {}, technician: 'Mallory' }),
      nobutton: await post({ button: 'g99b0', values: {} }),
      notoken: await fetch('/api/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ button: UP }) }).then(r => r.status),
      formpost: await fetch('/api/run', { method: 'POST', headers: { 'X-Token': tok, 'Content-Type': 'text/plain' }, body: JSON.stringify({ button: UP }) }).then(r => r.status),
    };
  });
  check('API rejects ";" injection', api.semi.s === 400, api.semi.t);
  check('API rejects backtick injection', api.backtick.s === 400);
  check('API rejects newline injection', api.newline.s === 400);
  check('API rejects a dropdown value that is not in the list', api.badselect.s === 400, api.badselect.t);
  check('API rejects unknown button', api.nobutton.s === 400);
  check('API rejects a technician name not in the list', api.notech.s === 400, api.notech.t);
  check('API rejects requests without the page token', api.notoken === 403);
  check('API rejects non-JSON (cross-site form) posts', api.formpost === 400);

  // live + stop
  await clear(); await page.click('[data-r="clear"]');
  await runBtn('Live syslog');
  await sleep(1500);
  execSync('echo "LIVE-LINE-$(date +%s)" >> /var/log/syslog');
  await page.waitForFunction(() => /LIVE-LINE/.test(document.querySelector('[data-r="out"]').textContent), null, { timeout: 8000 }).catch(() => {});
  check('Live syslog streams new lines', /LIVE-LINE/.test(await out()));
  const t0 = Date.now(); await page.click('[data-r="stop"]'); await waitDone(8000); const took = Date.now() - t0; o = await out();
  check('Stop (Ctrl+C) ends tail -f quickly', took < 4000 && /Stopped/.test(o), took + 'ms ' + o.slice(-100));

  // ping streaming
  await clear(); await runBtn('Ping a device', { host: '127.0.0.1', count: '4' });
  await page.waitForFunction(() => /icmp_seq=1/.test(document.querySelector('[data-r="out"]').textContent), null, { timeout: 8000 });
  const midRun = await page.evaluate(() => !document.querySelector('[data-r="stop"]').disabled);
  await waitDone(); o = await out();
  check('Ping streams line by line while running', midRun && /4 packets transmitted/.test(o), o.slice(-150));

  // timeout
  await clear(); await runBtn('Slow'); await waitDone(10000); o = await out();
  check('Per-button timeout stops a long command', /start/.test(o) && !/\nend\n/.test(o) && /time limit/.test(o), o);

  // confirm modal
  await clear(); await page.click('.sc-btn:text-is("Restart log service")');
  await modal.waitFor({ state: 'visible' });
  const mcmd = await page.textContent('[data-r="mcmd"]');
  await page.click('[data-r="mcancel"]'); await sleep(500);
  check('Risky button asks for confirmation; Cancel runs nothing', /systemctl restart rsyslog/.test(mcmd) && !(await out()).includes('$ sudo'), mcmd);

  // Copy button
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  await runBtn('Uptime'); await waitDone(); await page.click('[data-r="copy"]');
  const clip = await page.evaluate(() => navigator.clipboard.readText());
  check('Copy puts output on clipboard', /load average/.test(clip));
  await page.screenshot({ path: 'shot_output.png' });

  // drop connection -> auto reconnect
  execSync("pkill -u tech || true");
  await page.waitForFunction(() => /reconnect|lost/i.test(document.querySelector('[data-r="stxt"]').textContent), null, { timeout: 10000 }).catch(() => {});
  const sawDrop = await page.textContent('[data-r="stxt"]');
  await page.waitForFunction(() => document.querySelector('[data-r="dot"]').classList.contains('connected'), null, { timeout: 20000 });
  await clear(); await runBtn('Uptime'); await waitDone(); o = await out();
  check('Auto-reconnects after the connection drops', /load average/.test(o), 'status seen: ' + sawDrop);

  // history
  await page.click('[data-r="tabHistory"]');
  await page.waitForFunction(() => document.querySelectorAll('[data-r="hRows"] tr').length > 5, null, { timeout: 5000 });
  const rows = await page.$$eval('[data-r="hRows"] tr', trs => trs.map(t => t.textContent));
  check('History lists runs with technician', rows.length > 5 && rows.every(r => r.includes('Sam')), rows.length + ' rows; ' + rows[0]);
  await page.selectOption('[data-r="hBtn"]', 'Newest log files'); await page.click('[data-r="hApply"]'); await sleep(400);
  await page.click('[data-r="hRows"] tr'); await page.waitForSelector('[data-r2="hout"]');
  const det = await page.textContent('[data-r="hDetail"]');
  check('History detail shows inputs chosen, command and full output', /How many=5/.test(det) && /head -n 5/.test(det) && /\/exports\/rack/.test(det), det.slice(0, 250));
  await page.selectOption('[data-r="hBtn"]', ''); await page.selectOption('[data-r="hStatus"]', 'rejected'); await page.click('[data-r="hApply"]'); await sleep(400);
  const rej = await page.$$eval('[data-r="hRows"] tr', trs => trs.length);
  check('History records blocked attempts too', rej >= 4, rej + ' blocked');
  await page.selectOption('[data-r="hStatus"]', ''); await page.fill('[data-r="hQ"]', 'LIVE-LINE'); await page.click('[data-r="hApply"]'); await sleep(400);
  const q = await page.$$eval('[data-r="hRows"] tr', trs => trs.map(t => t.textContent));
  check('History search finds text inside output', q.length === 1 && /Live syslog/.test(q[0]), q.join(' | '));
  await page.click('[data-r="hReset"]'); await sleep(400);
  await page.screenshot({ path: 'shot_history.png' });
  const [dl] = await Promise.all([page.waitForEvent('download'), page.click('[data-r="hCsv"]')]);
  const csvPath = await dl.path(); const csv = require('fs').readFileSync(csvPath, 'utf8');
  check('Export CSV downloads all runs with output', /^\ufeffRun,Started/.test(csv) && /load average/.test(csv) && /Sam/.test(csv), dl.suggestedFilename() + ' ' + csv.length + ' bytes');

  check('No JavaScript errors in the page', errors.length === 0, errors.join('; '));
  await browser.close();
  const failed = results.filter(r => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} passed`);
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
