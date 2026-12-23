// The page (ui_core.html, SC.tsReport/tsTrim/tsSignature/tsClassify) must read a test log exactly like the server
// (server_console.py: ts_report/ts_trim/ts_signature/ts_classify). Runs both on the logs in test/logs/, on changed copies of
// them (CRLF, BOM, emoji, cut off, very long) and on made-up logs for every feature of log_formats, and compares. Needs Node and Python:
//   node test/test_log_parity.js          (Python: SC_PYTHON, else the app's bundled python, else "python")
const fs = require("fs"), path = require("path"), { spawnSync } = require("child_process");
const ROOT = path.join(__dirname, ".."), SRC = path.join(ROOT, "src"), LOGS = path.join(__dirname, "logs");
const script = f => { const t = fs.readFileSync(f, "utf8"); return t.slice(t.indexOf("<script>") + 8, t.lastIndexOf("</script>")); };
const SC = new Function(script(path.join(SRC, "ui_core.html")) + "\nreturn SC;")();
const CFG = JSON.parse(fs.readFileSync(path.join(SRC, "config.json"), "utf8")).troubleshooting;
const BUNDLED = path.join(ROOT, "..", "ServerConsole_Server_v3.4", "ServerConsole_Server", "python", "python.exe");
const PY = process.env.SC_PYTHON || (fs.existsSync(BUNDLED) ? BUNDLED : "python");

let passed = 0; const failures = [];
function check(name, ok, info) {     // info: a text, or a function that makes it (only called on a failure)
  if (ok) { passed++; return; }
  failures.push(name); if (typeof info === "function") info = info(); console.log("FAIL " + name + (info === undefined ? "" : "  -- " + String(info).slice(0, 1500)));
}
const J = x => JSON.stringify(x === undefined ? null : x);

/* ---------- the logs ---------- */
const files = fs.readdirSync(LOGS).sort(), fixture = {};
files.forEach(f => { fixture[f] = fs.readFileSync(path.join(LOGS, f), "utf8"); });
const pick = re => fixture[files.find(f => re.test(f))];
const ANC_FAIL = pick(/anc-gpu.*_FAIL_/), ANC_PASS = pick(/anc-gpu.*_PASS_/), HR_FAIL = pick(/outband_2026-01-01_100000/), HM_FAIL = pick(/Helios-M.*080000/), ZC_FAIL = pick(/ZC_Report.*_FAIL_/);
function pad(log, n, line) {     // a very long log: n ordinary lines in the middle
  const l = log.split("\n"), at = Math.floor(l.length / 2), extra = [];
  for (let i = 0; i < n; i++) extra.push(line.replace("#", i));
  return l.slice(0, at).concat(extra, l.slice(at)).join("\n");
}
function validation(fails, n, crlf) {      // a validation log (built-in reader), like the Test Lab's
  const L = []; for (let i = 0; i < 2600; i++) L.push("SUCCESS: EAM_" + i % 4 + " SENSOR " + i + " Error Count value [OK] matches expected [OK]");
  const F = fails.map(x => "FAILED: " + x + " value [1.2] does not match expected [1.3|1.4]");
  const t = [L[0]].concat(F, L, F, ["2026-12-15 10:00:0" + n % 10 + " [ERROR] Something " + n, "Total: " + (2601 + F.length) + " Success: 2601 Failed: " + F.length, "--- Final Results ---",
    "VALIDATION Result   : " + (F.length ? "FAIL" : "PASS"), "Overall Result   : " + (F.length ? "FAIL" : "PASS"), "---------------------", "INFO: Total of " + n + " seconds elapsed"]).join("\n") + "\n";
  return crlf ? t.replace(/\n/g, "\r\n") : t;
}
const GENERIC = "Dec 15 10:00:01 host kernel: mlx5 0000:3b:00.0 eth2: link error, MAC 02:00:00:00:00:0a\n2026-12-15 10:00:02 ERROR rack03 memtest FAIL: DIMM_A2 uncorrectable ECC error count=17 at <Foo object at 0x7f00aa11>\n" +
  "INFO ok 20261215_100003\nWARN timeout talking to 0x7fffaaaabbbbcccc pid=4411\n\u00b5ctl: Fehler \u2028 failed on n\u00f8de7\n";
const SHIPPED = [];      // [name, log, keep]
files.forEach(f => {
  const t = fixture[f], lf = t.replace(/\r\n/g, "\n");
  SHIPPED.push([f, t], [f + " LF", lf], [f + " CRLF", lf.replace(/\n/g, "\r\n")], [f + " BOM", "\ufeff" + t], [f + " keep 3000", t, 3000], [f + " keep 1200", t, 1200],
    [f + " cut 60%", t.slice(0, Math.floor(t.length * 0.6))], [f + " cut 85%", t.slice(0, Math.floor(t.length * 0.85))],
    [f + " emoji", lf.replace(/(gpu2|GPU_IFWI|Primary BMC|P0_CHANNEL_C|Running script)/g, "$1 \u{1F525}\u00b5"), 2500]);
});
SHIPPED.push(["anc FAIL long", pad(ANC_FAIL, 2500, "[2026-01-01 09:00:00] [INFO] heartbeat # all good"), 0],
  ["anc FAIL long, a 6000-char line", pad(ANC_FAIL, 1500, "x".repeat(6000) + " #"), 0],
  ["anc FAIL with a kept-line marker", ANC_FAIL.replace("Summary:", "[... 123 characters left out here, the complete output is in History ...]\nSummary:")],
  ["helios-r FAIL long", pad(HR_FAIL, 2200, "2026-01-01 10:05:00.000 +00:00 | INFO     | _helper_functions:run_cmd:197 - [INFO] poll # waiting"), 0],
  ["helios-m FAIL long", pad(HM_FAIL, 2500, "[2026-01-01 08:06:00] Progress # %"), 0],
  ["ZC FAIL long", pad(ZC_FAIL, 2000, "SUCCESS,,Pad check #,1,1,prezc,1,1"), 0],
  ["ZC quotes and a bad row", "status,optional,key,gold,config\nFAILED,,\"Quoted, key\",\"a \"\"b\"\"\",c\nFAILED,,odd\"quote,1,2\nFAILED,,short\nSUCCESS,,x,1,1\n"],
  ["ZC header only, cut", "\ufeffstatus,optional,key,gold,config\nSUCCESS,,x,1"],
  ...[4999, 5000, 5001].map(n => { const row = "  FAILED      i008 oblex_trad                            MI455X           ANC_ITEM_STATE_FAIL"; return ["anc row of " + n, ANC_FAIL.replace(row, row + " ".repeat(n - row.length))]; }),
  ["anc row of 5000 chars with an emoji", ANC_FAIL.replace("  FAILED      i008 oblex_trad                            MI455X           ANC_ITEM_STATE_FAIL", "  FAILED      i008 oblex_trad\u{1F525}                          MI455X           ANC_ITEM_STATE_FAIL".padEnd(5001, " "))],
  ["helios-m odd spaces", HM_FAIL.replace("Starting   : PRIMARY BMC", "Starting   : PRIMARY BMC\ufeff").replace("SCRIPT FAILED: Primary BMC", "SCRIPT FAILED: Primary\u0085\u00a0\u3000BMC")],
  ["anc unicode digits", ANC_FAIL.replace("Items: 10 Total | 7 PASSED", "Items: \u0661\u0660 Total | \u0667 PASSED")],
  ["anc list of devices", ANC_FAIL.replace("XGMI Link status test failed on: gpu1.", "XGMI Link status test failed on: gpu1, gpu3 ,GPU5; gpu7.")],
  ["validation", validation(["Redfish EROT_FW Version"], 875)], ["validation CRLF", validation(["P0 CHANNEL C", "lsusb Count"], 3, true)],
  ["validation pass", validation([], 12)], ["validation long line", validation(["A"], 4).replace("SUCCESS: EAM_1 SENSOR 1 ", "SUCCESS: EAM_1 SENSOR 1 " + "y".repeat(5200) + " ")],
  ["validation \\u2028", validation(["B"], 5).replace("Total:", "x\u2028Total:")],
  ["generic", GENERIC], ["generic CRLF", GENERIC.replace(/\n/g, "\r\n")], ["generic long", pad(GENERIC, 9000, "ERROR step # failed"), 0], ["empty", ""], ["blank lines", "\n\n \n"]);

/* ---------- the logs the Test Lab serves for its log_find tests (src/sim.js labRun): the server must read them the same way ---------- */
const SIM = new Function("SC", fs.readFileSync(path.join(SRC, "sim.js"), "utf8") + "\nreturn { labRun, LAB_LOG_UNITS };")(SC), LAB = [];
Object.keys(SIM.LAB_LOG_UNITS).forEach(sn => Object.entries(SIM.LAB_LOG_UNITS[sn]).forEach(([kind, steps]) => steps.forEach((step, n) => { if (step[0] === "SAME") return;     // no new run
  SIM.labRun(kind, sn, step, new Date(Date.UTC(2026, 11, 20, 6 + n))).forEach(([p, text]) => LAB.push([p, text, step]));
})));
LAB.forEach(([p, text, step]) => SHIPPED.push(["Test Lab " + p.split("/").pop(), text]));

/* ---------- made-up formats: every feature of log_formats that the shipped config does not use ---------- */
const CUSTOM = { failure_rules: [], signature: {}, log_formats: [
  { id: "t-table", label: "tables, ignore, normalize, complete", detect: "(?x) ^ \\s* TABLE \\s+ TEST \\s* $   # verbose, with a comment",
    strip: ["^\\d\\d:\\d\\d:\\d\\d "], ignore: ["^DEBUG"], normalize: ["\\s*\\(retry \\d+\\)"], complete: "^END OF RUN$",
    verdict: ["^Result: (PASS|FAIL|ABORT)", "^Fallback: (?P<result>\\w*)"],
    tables: [{ start: "^== Failures ==", end: "^== end ==", skip: "^Name\\s*\\|", row: "^(?P<check>[^|]+?)\\s*\\|\\s*(?P<found>[^|]*?)\\s*\\|\\s*(?P<expected>.*)$", expected_sep: ";" },
      { start: "^== Second ==", row: { pattern: "^- (?P<item>\\S+) (?P<v>\\S+)$", found: "v={v}", expected: "" } }],
    failures: [{ pattern: "(?i)^error in (?P<check>\\w+)(?: \\(retry \\d+\\))?: (?P<found>.*)$" }],
    where: "^Step (?P<where>\\S+)", total: "^Checked (?P<total>\\d+), bad (?P<failed>\\d+)" },
  { id: "t-csv", detect: "\\A\\W?Result,Name", csv: { header: "^\\W?Result,Name", status: "Result", fail: ["NG", 0], check: "Name", found: "Got", expected: "Want", expected_sep: "/" } },
  { id: "t-derive", detect: "^derive me$", derive_verdict: true, ignore_case: true, pass_words: "yn",
    failures: ["^bad: (?P<item>[\\w.]+)", { pattern: "^devs: (?P<devs>.+)$", split: "devs", key: "dev {devs}", found: "{devs}" }] },
  { id: "t-bad", detect: "^NEVER(", verdict: [] },
  { id: "t-unicode", detect: "^\u00dcNICODE", verdict: ["^R\u00e9sultat\\s*:\\s*(?P<result>\\w+)"], failures: ["^\\b(?P<check>\\w+)\\b \u2717"],
    where: "^\u00c9tape (?P<where>.+?)\\s*$", total: "^\u03a3 (?P<passed>\\d+)/(?P<total>\\d+)" },
  { id: "t-flags", detect: "^FLAGS", verdict: ["(?s)^verdict=(?P<result>pass|fail)(?#a comment)"], fail_words: ["fail"],
    failures: [{ pattern: "^x{,2}y{2,}(?i:Z+)\\x41\\101(?P<check>[^\\S\\n]*\\w+)\\Z" }, { pattern: "^(a)()(?:b)$", key: "two groups" },
      { pattern: "^nested ((?P<check>\\w+)(\\d))\\s*[\\W\\d]?$" }] },
  { id: "t-last", detect: "^LASTINDEX", verdict: ["^v (x)?((a)b)?c(d)?", "^u (a)()$", "^w (?P<other>z)"], pass_words: ["ab", "v c", ""] },     // the word is Python's m.group(m.lastindex)
] };
const C = [];
C.push(["table fail", "  TABLE TEST\n10:00:00 Step one\n10:00:01 DEBUG error in x: ignored\n10:00:02 ERROR in Fan3 (retry 2): stuck at 0 rpm\n== Failures ==\nName | Got | Want\nPSU1 | 0 W | 800 W; 900 W\n == ok\n== end ==\n" +
  "== Second ==\n- DIMM_A2 17\n-----\nChecked 12, bad 3\nResult: FAIL\nEND OF RUN\n"],
  ["table pass", "TABLE TEST\nStep two\nChecked 12, bad 0\nResult: PASS\nEND OF RUN\n"], ["table cut", "TABLE TEST\nStep three\nERROR in Fan3: x\n"],
  ["table fallback", "TABLE TEST\nFallback: \nResult: ABORT\n"], ["table empty verdict", "TABLE TEST\nFallback: \n"],
  ["csv", "\ufeffResult,Name,Got,Want\nOK,a,1,1\nNG,b,2,3/4\n0,c,x, y / z \nng,d,1,1\nOK,e\n"], ["csv clean", "Result,Name,Got,Want\nOK,a,1,1\n"], ["csv cut", "Result,Name,Got,Want\nOK,a,1,1\nOK,b"],
  ["derive fail", "DERIVE ME\nbad: x.1\nDEVS: gpu1, gpu2;gpu1 . \n"], ["derive pass", "derive me\nall fine\n"],
  ["unicode", "\u00dcNICODE\n\u00c9tape d\u00e9marrage  \nna\u00efve\u00b5 \u2717\n\u03a3 \u0663/\u0664\nR\u00e9sultat : \u00e9chec\n"],
  ["flags", "FLAGS\nxyyZzAA  check7\nnested ab1 %\n(a)\nab\nverdict=fail\n"], ["flags pass", "FLAGS\nverdict=pass\n"],
  ["lastindex", "LASTINDEX\nv abcd\nw z\n"], ["lastindex 2", "LASTINDEX\nv c\n"], ["lastindex 3", "LASTINDEX\nv xabc\n"], ["lastindex 4", "LASTINDEX\nu a\n"], ["lastindex 5", "LASTINDEX\nw z\n"],
  ["custom: validation still works", validation(["C"], 9)], ["custom: generic", GENERIC]);
C.push(["table fail long", pad(C[0][1], 9000, "10:00:03 Step pad#"), 0], ["table fail keep", C[0][1], 300]);
const SIG = { signature: { pattern: "(?i)\\b(error|fail\\w*)\\b", ignore: "pid=\\d+|0x[0-9a-f]+" } };

/* ---------- pairs for Option 1 / 2 / 3 ---------- */
const later = t => t.replace(/(\d\d):(\d\d):(\d\d)/g, (m, h, mi, s) => h + ":" + mi + ":" + String((+s + 7) % 60).padStart(2, "0")).replace(/2026-01-01/g, "2026-01-02").replace(/20260101/g, "20260102");
const PAIRS = [[false, ANC_FAIL, later(ANC_FAIL)], [false, ANC_FAIL, ANC_FAIL.replace("failed on: gpu2", "failed on: gpu3")], [true, ANC_FAIL, ANC_PASS], [false, ANC_FAIL, ANC_PASS],
  [false, HR_FAIL, later(HR_FAIL)], [false, HR_FAIL, pick(/outband_2026-01-01_110000/)], [false, HM_FAIL, later(HM_FAIL)], [false, HM_FAIL, pick(/Helios-M.*090000/)],
  [false, ZC_FAIL, later(ZC_FAIL)], [false, ZC_FAIL, ZC_FAIL.replace(/^FAILED,,Pensando.*$/m, "")],
  [false, pad(ANC_FAIL, 2500, "[x] beat #"), pad(later(ANC_FAIL), 2600, "[y] beat #")], [false, pad(ANC_FAIL, 2500, "[x] beat #"), pad(ANC_FAIL.replace("gpu1.", "gpu4."), 2500, "[x] beat #")],
  [false, validation(["A"], 1), validation(["A"], 2)], [false, validation(["A"], 1), validation(["B"], 1, true)], [true, validation(["A"], 1), validation([], 1)],
  [false, GENERIC, later(GENERIC).replace("count=17", "count=4")], [false, GENERIC, GENERIC.replace("DIMM_A2", "DIMM_B1")], [false, "no errors here 10:00:01", "no errors here 10:09:09"], [false, "a", "b"]];

/* ---------- run both sides ---------- */
const runs = [[CFG, SHIPPED, PAIRS, "shipped config"], [CUSTOM, C, [[false, C[0][1], later(C[0][1])], [false, C[0][1], C[0][1].replace("PSU1", "PSU2")]], "made-up formats"],
  [Object.assign({}, CFG, SIG), SHIPPED.filter(x => /generic|validation|anc-gpu_stress_summary_result_FAIL_[^ ]*$/.test(x[0])), PAIRS.slice(-4), "signature pattern"]];
const req = { runs: runs.map(([cfg, logs, pairs]) => ({ cfg, logs: logs.map(([, log, keep]) => ({ log, keep: keep || null })), pairs: pairs.map(([p, b, a]) => ({ passed: p, before: b, after: a })) })) };
const py = spawnSync(PY, ["-B", path.join(__dirname, "log_parity.py")], { input: JSON.stringify(req), maxBuffer: 1 << 30, encoding: "utf8" });
if (py.status !== 0) { console.log("Python did not run (" + PY + "):\n" + (py.error || py.stderr)); process.exit(2); }
const PYOUT = JSON.parse(py.stdout);
runs.forEach(([cfg, logs, pairs, what], r) => {
  logs.forEach(([name, log, keep], i) => {
    const want = PYOUT[r].logs[i], n = what + " / " + name;
    if (want.crash) { check(n + ": Python crashed", false, want.crash); return; }
    let rep, trim, sig;
    try { rep = SC.tsReport(log, cfg); trim = SC.tsTrim(cfg, log, keep || undefined); sig = SC.tsSignature(cfg, log); } catch (e) { check(n + ": JS crashed", false, e.stack); return; }
    const w = want.report;
    check(n + ": report", J(rep) === J(w), "\n  JS: " + J(rep) + "\n  PY: " + J(w));
    if (w && w.format) check(n + ": shape", ["verdict", "interrupted", "where", "failed", "total", "keep"].every(k => k in rep), J(Object.keys(rep)));
    check(n + ": trimmed", trim === want.trim, () => "JS " + trim.length + " chars, PY " + want.trim.length + "; first difference at " + [...trim].findIndex((c, k, a) => c !== [...want.trim][k]));
    check(n + ": signature", J(sig) === J(want.signature), "\n  JS: " + J(sig) + "\n  PY: " + J(want.signature));
  });
  pairs.forEach(([p, b, a], i) => {
    const got = SC.tsClassify(cfg, p, b, a), want = PYOUT[r].pairs[i];
    check(what + " / pair " + (i + 1) + ": classify", J(got) === J(want), "\n  JS: " + J(got) + "\n  PY: " + J(want));
  });
});

/* ---------- things that must hold whatever Python says ---------- */
const R = n => PYOUT[0].logs[SHIPPED.findIndex(x => x[0] === n)].report;
check("fixtures: every shipped format read", files.every(f => (R(f) || {}).format), J(files.map(f => (R(f) || {}).format)));
const WANT = { "outband_2026-01-01_100000": "FAIL", "outband_2026-01-01_110000": null, "Update_20260101_080000": "FAIL", "Update_20260101_090000": null, "TID1_2026": null,
  "TID1_FAIL": "FAIL", "TID1_PASS": "PASS", "result_2026": null, "result_FAIL": "FAIL", "result_PASS": "PASS" };
check("fixtures: the verdicts they were made for (null = interrupted)", files.every(f => { const k = Object.keys(WANT).find(x => f.includes(x)); return k && R(f).verdict === WANT[k] && R(f).interrupted === (WANT[k] === null); }), J(files.map(f => R(f).verdict)));
check("long logs were really cut", SHIPPED.filter(x => x[2] === 0).every(x => SC.tsTrim(CFG, x[1]).length < x[1].length && x[1].length > 60000), "");
check("a cut log reads the same", ["anc FAIL long", "helios-r FAIL long", "ZC FAIL long"].every(n => { const x = SHIPPED.find(y => y[0] === n)[1], c = SC.tsTrim(CFG, x); return J(SC.tsReport(c, CFG).failed) === J(SC.tsReport(x, CFG).failed) && SC.tsTrim(CFG, c) === c; }), "");
check("bad format skipped on both sides", !SC.logFormats(CUSTOM).some(f => f.id === "t-bad") && SC.logFormats(CUSTOM).length === CUSTOM.log_formats.length - 1, J(SC.logFormats(CUSTOM).map(f => f.id)));
check("config check finds the bad format", SC.validateConfig({ troubleshooting: CUSTOM, groups: [] }).some(e => /Log format 4 "t-bad": a regular expression is not valid/.test(e)), J(SC.validateConfig({ troubleshooting: CUSTOM, groups: [] })));
check("Test Lab logs: every one read by a format, with the verdict it was made for", LAB.length > 30 && LAB.every(([p, text, step]) => {
  const r = SC.tsReport(text, CFG), want = step[0] === "CUT" ? null : step[0] === "P" ? "PASS" : "FAIL";
  return r && r.format && r.verdict === want && r.failed.length === (step[0] === "P" || step[0] === "CUT" ? 0 : step.length - 1 + (r.format === "helios-r-fwprep" ? 1 : 0));
}), J(LAB.map(([p, t, s]) => [p.split("/").pop(), s, (SC.tsReport(t, CFG) || {}).verdict, ((SC.tsReport(t, CFG) || {}).failed || []).length])));
check("serial targets", SC.pyFull("^[0-9]{12}$").test("123456789012") && !SC.pyFull("^[0-9]{12}$").test("12345678901") && !SC.pyFull("[0-9]{3}").test("1234"), "");

console.log(failures.length ? "\n" + failures.length + " FAILED, " + passed + " passed" : "Log reader parity checks passed: " + passed);
process.exit(failures.length ? 1 : 0);
