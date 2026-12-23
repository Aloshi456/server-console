/* ======================= Simulated Linux server ======================= */
class Interrupt extends Error { constructor() { super("interrupt"); } }
class NotSimulated extends Error { constructor(what) { super(what); this.what = what; } }

function mulberry(seed) { return () => { seed |= 0; seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
const pad2 = n => String(n).padStart(2, "0");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function fmtStamp(d) { return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()); }
function fmtSyslog(d) { return MONTHS[d.getMonth()] + " " + String(d.getDate()).padStart(2, " ") + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()); }
function globToRe(g, slashSafe) { let r = ""; for (const c of g) { if (c === "*") r += slashSafe ? "[^/]*" : ".*"; else if (c === "?") r += slashSafe ? "[^/]" : "."; else r += c.replace(/[.+^${}()|[\]\\]/g, "\\$&"); } return new RegExp("^" + r + "$"); }
function humanKB(kb) { if (kb === 0) return "0"; const u = ["K", "M", "G", "T"]; let v = kb, i = 0; while (v >= 1024 && i < 3) { v /= 1024; i++; } return v < 10 ? (Math.ceil(v * 10) / 10).toFixed(1) + u[i] : Math.ceil(v) + u[i]; }
function humanB(b) { if (b < 1024) return String(b); return humanKB(Math.ceil(b / 1024)); }

const FAULT_SCRIPTS = { pass: [], once: ["A"], partial: ["A", "B"], same2: ["A", "A"], always: ["A*"] };
const FAULT_LABELS = [["pass", "Pass"], ["once", "Fail once (same log), then pass"], ["partial", "Fail, then a different failure, then pass"], ["same2", "Same failure twice, then pass"], ["always", "Always the same failure (escalates)"]];
// Test logs on the servers' OS, for the log_find tests of the Troubleshoot tab ("sctl logs SERVER list|cat PATH").
// Made-up serials and values, written like the real logs (see test/logs/). Every unit has a script per kind of log: the first
// run is in its folder from the start, each later test of the unit is a new run at the station that writes the next step.
// F = fail (what failed), P = pass, CUT = the run stopped before its result (interrupted), SAME = no new run,
// LIE = the file name says PASS but the log inside says FAIL. The last step repeats.
const LAB_LOG_DIRS = ["/root/anc-gpu-stress/logs", "/root/anc-cpu-stress/logs", "/root/anc-dimm-stress/logs", "/EXAMPLE"];
const LAB_LOG_UNITS = {
  "100000000001": { anc: [["F", "gpu1 i001", "gpu2 i004"], ["F", "gpu1 i001", "gpu2 i004"], ["P"]], hr: [["F", "GPU_IFWI", "PLDM_BUNDLE"], ["F", "GPU_IFWI"], ["P"]], hm: [["F", "Primary BMC"], ["F", "Secondary BMC"], ["P"]], zc: [["F", "dimm", "pcie"], ["F", "dimm", "pcie"], ["P"]] },
  "100000000002": { anc: [["F", "gpu1 i001"], ["CUT"], ["F", "gpu3 i003"], ["P"]], hr: [["CUT"], ["F", "PLDM_BUNDLE"], ["P"]], hm: [["F", "Primary BMC"], ["CUT"], ["P"]], zc: [["F", "pcie"], ["CUT"], ["P"]] },
  "100000000003": { anc: [["LIE", "gpu2 i004"], ["P"]], zc: [["LIE", "dimm"], ["P"]], hr: [["P"]], hm: [["P"]] },
  "100000000004": { anc: [["F", "gpu5 i002"], ["SAME"], ["P"]], hr: [["F", "GPU_IFWI"], ["SAME"], ["P"]], hm: [["F", "Secondary BMC"], ["SAME"], ["P"]], zc: [["F", "dimm"], ["SAME"], ["P"]] },
  "100000000005": { anc: [["P"]], hr: [["P"]], hm: [["P"]], zc: [["P"]] },
};
const LAB_LOG_HELP = "Serials with test logs (Server FW Prep, Pre ZConform, NC GPU): 100000000001 fails, fails again (same or different), then passes · "
  + "100000000002 fails, then a run that stopped (interrupted), then a different failure · 100000000003 the file name says PASS but the log says FAIL · "
  + "100000000004 no new run after the first fail · 100000000005 passes. Any other 12-digit serial has no logs.";
const LAB_LOG_KINDS = { anc: "_anc-gpu_stress_summary_result_", hr: "_linux_firmware_update_outband_", hm: "_Helios-M_OOB_Update_", zc: "_ZC_Report_prezc_" };
const utc = d => d.toISOString().slice(0, 19).replace("T", " ");     // 2026-12-20 08:00:00
const ANC_ITEMS = { i001: ["xgmi_link_status", "XGMI link status"], i002: ["memrocker_2_2", "MemROCker 2.2"], i003: ["pcie_link_status", "PCIe link status"], i004: ["oblex_trad", "HBM exerciser"], i005: ["gemm_bf16_trig", "RVS GEMM BF16 Trig"] };
// One run of a unit: [[path, text], ...] (a finished ANC run leaves its log twice: as it was written, then copied to a _PASS_/_FAIL_ name)
function labRun(kind, sn, step, d) {
  const t = utc(d), st = t.replace(" ", "_").replace(/:/g, ""), fails = step.slice(1), cut = step[0] === "CUT", bad = step[0] === "F" || step[0] === "LIE";
  const res = step[0] === "LIE" ? "PASS" : bad ? "FAIL" : "PASS", later = s => utc(new Date(d.getTime() + s * 1000));
  if (kind === "anc") {
    const p = "/root/anc-gpu-stress/logs/" + sn + "_anc-gpu_stress_summary_result_", ts = l => "[" + t + "] [" + l + "] ", eq = "=".repeat(80), failed = {};
    fails.forEach(f => { const [dev, inst] = f.split(" "); failed[inst] = dev; });
    const L = [ts("INFO") + eq, ts("INFO") + "ANC-GPU TEST SUITE", ts("INFO") + eq, ts("INFO") + "Serial Number      : " + sn, ts("INFO") + "Log Directory      : /root/anc-gpu-stress/logs",
      ts("INFO") + "Main Log           : " + p + st + ".log", "", "Executing items:", "State       Inst Item                                         Elapsed Time"];
    for (const inst of Object.keys(ANC_ITEMS)) {
      L.push(("RUNNING     " + inst + " " + ANC_ITEMS[inst][0]).padEnd(59) + "[00:00:00/00:10:00]");
      if (cut && inst === "i004") return [[p + st + ".log", L.join("\n") + "\n"]];        // the host rebooted here
      L.push(((failed[inst] ? "FAILED" : "PASSED").padEnd(12) + inst + " " + ANC_ITEMS[inst][0]).padEnd(59) + "[00:10:00/00:10:00]");
      if (failed[inst]) L.push("            -> ANC_ITEM_STATE_FAIL");
    }
    const n = fails.length;
    L.push("Summary:", "  Items: 5 Total | " + (5 - n) + " PASSED, 0 COMPLETED, " + n + " FAILED, 0 NOT_RUN", "  Results Details:", "  -----------", "  State       Inst Item                                     Device           Return Code", "  Summary", "  -----------");
    Object.keys(failed).forEach(inst => L.push(("  FAILED      " + inst + " " + ANC_ITEMS[inst][0]).padEnd(57) + "MI455X           ANC_ITEM_STATE_FAIL", "  " + ANC_ITEMS[inst][1] + " test failed on: " + failed[inst] + ".", "  -----------"));
    L.push("Program exiting with return code " + (n ? "ANC_PROG_FAIL_IN_ITEM [19]" : "ANC_PROG_PASS [0]"), "[" + later(50) + "] [" + (n ? "ERROR" : "INFO") + "] TEST [GPU ANC GPU MFG L10 Stress] => " + (n ? "FAILED rc=19" : "PASSED rc=0"),
      "", "+--- FINAL TEST RESULTS ---+", "-----------------------", "- Test Result : " + (n ? "FAILED" : "PASSED"), "-----------------------", "[" + later(51) + "] [INFO] cp -f " + p + st + ".log " + p + res + "_" + st + ".log");
    const text = L.join("\n") + "\n"; return [[p + st + ".log", text], [p + res + "_" + st + ".log", text]];
  }
  if (kind === "hr") {
    const ts = l => "[" + t + "] [" + l + "] ", lg = (s, l, w) => later(s) + ".000 +00:00 | " + l.padEnd(8) + " | " + w + " - ", run = lg(60, "INFO", "_server_updates:run_json:201"), done = lg(61, "INFO", "_script_handler:master_script_handler:144");
    const eq = "=".repeat(80), L = [eq, "                         Outband Firmware Update", "                                  Wrapper", eq, ts("INFO") + "Starting linux_update.sh", ts("INFO") + "SN:       " + sn, "",
      eq, "RUN PACKAGE outband_updates/run.sh", eq, "", run + "Running script bmc.sh.", lg(60, "INFO", "_helper_functions:run_cmd:197") + "[INFO] RF Password: [********]", done + "Script bmc.sh returned with exit code 0.", run + "Running script amc.sh."];
    if (cut) return [["/EXAMPLE/fwprep/logs/" + sn + "_linux_firmware_update_outband_" + st + ".log", L.join("\n") + "\n" + lg(90, "INFO", "_helper_functions:run_cmd:197") + "[INFO] [AMC Update] AMC update attempt [1/3]"]];
    const ep = { GPU_IFWI: ["N/A", "7.7.100,7.7.101"], PLDM_BUNDLE: ["5.5.5.90", "5.5.5.11"] }, v = lg(300, fails.length ? "ERROR" : "SUCCESS", "_helper_functions:run_cmd:194"), row = lg(300, "INFO", "_helper_functions:run_cmd:197");
    L.push(done + "Script amc.sh returned with exit code 0.", run + "Running script validate_fw_inventory.sh.", v + "[AUTOMATION] VALIDATION: " + (fails.length ? "FAIL Pass: [" + (6 - fails.length) + "], Fail: [" + fails.length + "], Missing: [0]" : "ALL PASS Pass: [6]"));
    if (fails.length) {
      L.push(row + "--- FAILURE SUMMARY ---", row + "BMC IP          | Endpoint                            | Actual               | Expected");
      fails.forEach(f => L.push(row + "10.0.0.11       | " + f.padEnd(35) + " | " + ep[f][0].padEnd(20) + " | " + ep[f][1])); L.push(row + "-----------------------");
    }
    L.push((fails.length ? lg(301, "ERROR", "_script_handler:master_script_handler:140") : done) + "Script validate_fw_inventory.sh returned with exit code " + (fails.length ? 1 : 0) + ".", "", eq, "FINAL RESULT", eq,
      fails.length ? ts("ERROR") + "Outband firmware update failed for SN [" + sn + "]" : ts("SUCCESS") + "Outband firmware update completed successfully for SN [" + sn + "]", ts(fails.length ? "ERROR" : "SUCCESS") + "Final Status [" + (fails.length ? "FAIL" : "PASS") + "]");
    return [["/EXAMPLE/fwprep/logs/" + sn + "_linux_firmware_update_outband_" + st + ".log", L.join("\n") + "\n"]];
  }
  if (kind === "hm") {
    const ts = s => "[" + later(s) + "] ", eq = "=".repeat(100), name = "/EXAMPLE/fwprep/logs/" + sn + "_Helios-M_OOB_Update_" + st.replace(/-/g, "") + ".log";
    const err = { "Primary BMC": "(SSHError('Unable to establish connection to [10.0.0.2]'), <traceback object at 0x7f0000000001>)", "Secondary BMC": "(TimeoutError('The BMC did not come back after 600 seconds'),)" };
    const L = [ts(0) + eq, ts(0) + "Script Name    : Helios-M OOB Updates via RSCM", ts(0) + "Script Version : 9.9.99", ts(0) + "Server SN      : " + sn, ts(0) + eq, "Final Execution List: ['Primary BMC', 'Secondary BMC', 'BIOS']"];
    let s = 10;
    for (const part of ["Primary BMC", "Secondary BMC", "BIOS"]) {
      L.push(ts(s) + "-".repeat(80), ts(s) + "Starting   : " + part.toUpperCase(), ts(s) + "-".repeat(80), ts(s) + "=== Starting " + part + " Update ===");
      if (cut && part === "Secondary BMC") return [[name, L.join("\n") + "\n"]];
      s += 120;
      if (fails.includes(part)) { L.push(ts(s) + "ERROR during " + part + " phase: " + err[part], ts(s) + "SCRIPT FAILED: " + part + " update failed: " + err[part]); break; }
      L.push(ts(s) + part + " update completed successfully.");
    }
    L.push(ts(s + 1) + eq, ts(s + 1) + "Update Status : " + (fails.length ? "FAIL" : "PASS"), ts(s + 1) + "Duration      : 0:0" + Math.floor(s / 60) + ":00", ts(s + 1) + eq);
    return [[name, L.join("\n") + "\n"]];
  }
  if (kind === "zc") {
    const rows = ["status,optional,key,gold,config,module,gold_duplicate_count,config_duplicate_count", "SUCCESS,,CPU Found,1,1,prezc,1,1", "SUCCESS,,CPU Speed,3000 MHz,3000 MHz,prezc,1,1",
      "SUCCESS,,Redfish FRU ID 0 Board Part Number,PN-1000-02|PN-1000-01,PN-1000-01,prezc,1,1", "SUCCESS,,Overall Drive Quantity,5,5,prezc,1,1",
      (fails.includes("dimm") ? "FAILED,,Redfish DIMM P0_CHANNEL_C Status Health,OK,Critical" : "SUCCESS,,Redfish DIMM P0_CHANNEL_C Status Health,OK,OK") + ",prezc,1,1",
      "SUCCESS,,AMD GPU Count,4,4,prezc,1,1", '"SUCCESS",,AMD GPU Link Speed,"Speed 32GT/s, Width x16","Speed 32GT/s, Width x16",prezc,1,1',
      (fails.includes("pcie") ? 'FAILED,,BDF Device Speed/Width 0009.11.00.0,"Speed 64GT/s, Width x8","Speed 64GT/s, Width x2 (downgraded)"' : 'SUCCESS,,BDF Device Speed/Width 0009.11.00.0,"Speed 64GT/s, Width x8","Speed 64GT/s, Width x8"') + ",prezc,1,1",
      "SUCCESS,,Redfish BMC Firmware Version,9.9.9,9.9.9,prezc,1,1", "SUCCESS,,nicctl [0] firmware_version,1.0.0-E-1,1.0.0-E-1,prezc,1,1"];
    const p = "/EXAMPLE/zc/reports/" + sn + "_ZC_Report_prezc_TID1_", text = rows.join("\r\n") + "\r\n";
    return cut ? [[p + st + ".csv", text.slice(0, text.length - 60)]] : [[p + res + "_" + st + ".csv", text]];
  }
  return [];
}
class SimServer {
  constructor() {
    this.settings = { latency: 120, password: "test123", rejectLogins: false, networkDown: false, speed: 1, faults: { rack03: "once", rack05: "partial", rack06: "always" }, siteConfigured: false, gatewayPassword: "gw123", gatewayDown: false, gatewayNoRoute: false };
    this.hostname = "testserver01"; this.user = "tech";
    this.reset();
  }
  reset() {
    this.fwJobs = [];
    const rnd = mulberry(42), now = Date.now(), fs = new Map();
    const dir = p => fs.set(p, { dir: true, mtime: now - 86400000 * 3 });
    ["/", "/exports", "/var", "/var/log", "/etc", "/home", "/home/tech", "/tmp"].forEach(dir);
    const comps = { test: ["fw-check", "memtest", "stress", "nic-test", "disk-burnin"], boot: ["bios", "post", "kernel", "bmc"], fan: ["fan1", "fan2", "fan3", "fan4"], psu: ["psu1", "psu2"] };
    for (let r = 1; r <= 8; r++) {
      const rack = "rack" + pad2(r), base = "/exports/" + rack; dir(base); dir(base + "/logs"); dir(base + "/results");
      Object.keys(comps).forEach((f, fi) => {
        const n = 40 + Math.floor(rnd() * 260); const lines = []; const end = now - Math.floor(rnd() * 20) * 86400000 - Math.floor(rnd() * 36e5 * 8);
        for (let i = 0; i < n; i++) {
          const t = new Date(end - (n - i) * 61000), c = comps[f][Math.floor(rnd() * comps[f].length)], x = rnd();
          let lvl = "INFO", msg = c + " step " + (i + 1) + " ok";
          if (x < 0.04) { lvl = "ERROR"; msg = c + " FAIL code=0x" + Math.floor(rnd() * 255).toString(16) + " SN=SN" + (10000 + r * 111); }
          else if (x < 0.1) { lvl = "WARN"; msg = c + " reading high: " + (60 + Math.floor(rnd() * 30)) + "C"; }
          else if (x < 0.13) { lvl = "WARN"; msg = c + " TIMEOUT after 30s, retrying"; }
          else if (x < 0.25) { msg = c + " PASS"; }
          lines.push(fmtStamp(t) + " " + lvl.padEnd(5) + " " + rack + " " + msg);
        }
        this.writeFile(fs, base + "/logs/" + f + ".log", lines.join("\n") + "\n", end + fi * 1000);
      });
      this.writeFile(fs, base + "/results/summary.txt", "rack " + rack + "\nresult: PASS\n", now - 86400000 * (1 + Math.floor(rnd() * 5)));
    }
    const sys = []; for (let i = 60; i > 0; i--) sys.push(this.syslogLine(new Date(now - i * 47000), rnd));
    this.writeFile(fs, "/var/log/syslog", sys.join("\n") + "\n", now - 47000);
    this.writeFile(fs, "/etc/hostname", this.hostname + "\n", now - 86400000 * 200);
    this.writeFile(fs, "/etc/os-release", 'NAME="Ubuntu"\nVERSION="22.04.4 LTS (Jammy Jellyfish)"\n', now - 86400000 * 200);
    this.fs = fs; this.hw = new Map(); this.faultPos = {}; this.rnd = rnd; this.bootTime = now - (12 * 86400 + 3 * 3600 + 41 * 60) * 1000;
    this.unitLogs = new Map(); this.logRuns = {}; this.logTested = {}; this.logClock = now - 86400000;
    Object.keys(LAB_LOG_UNITS).forEach(sn => Object.keys(LAB_LOG_UNITS[sn]).forEach(k => this.stationRun(k, sn)));
  }
  // A run of a test at the station: the unit's next log (LAB_LOG_UNITS) appears in its folder on the server OS.
  stationRun(kind, sn) {
    const scr = (LAB_LOG_UNITS[sn] || {})[kind]; if (!scr) return;
    const n = this.logRuns[kind + sn] = (this.logRuns[kind + sn] === undefined ? -1 : this.logRuns[kind + sn]) + 1, step = scr[Math.min(n, scr.length - 1)];
    if (step[0] === "SAME") return;
    if (!this.unitLogs.has(sn)) this.unitLogs.set(sn, new Map());
    const d = new Date(Date.UTC(2026, 11, 20, 6 + 2 * n, 7 * Number(sn.slice(-1)), 0));
    labRun(kind, sn, step, d).forEach(([path, text]) => { this.logClock = Math.max(this.logClock + 1000, Date.now()); this.unitLogs.get(sn).set(path, { content: text, mtime: this.logClock }); });
  }
  // Troubleshoot ran a log_find test: the first time it reads the run already there; after that each test is a new run.
  // A test that writes its own log (new_file) makes a new one every time.
  stationTest(listCmd, sn, always) {
    const kind = Object.keys(LAB_LOG_KINDS).find(k => String(listCmd).includes(LAB_LOG_KINDS[k])); if (!kind) return;
    if (always || this.logTested[kind + sn]) this.stationRun(kind, sn);
    this.logTested[kind + sn] = true;
  }
  // Troubleshooting demo. faults[unit] = a script name (FAULT_SCRIPTS): each test run takes the next step.
  // "A" = memory ECC failure, "B" = a different failure (PCIe link), "pass" = passes. A step ending in * repeats forever.
  applyFault(unit) {
    const path = "/exports/" + unit + "/results/summary.txt"; if (!this.fs.has(path)) return;
    this.faultPos = this.faultPos || {};
    const scr = FAULT_SCRIPTS[this.settings.faults[unit] || "pass"] || [], pos = this.faultPos[unit] || 0;
    let step = pos < scr.length ? scr[pos] : (scr.length && scr[scr.length - 1].endsWith("*") ? scr[scr.length - 1] : null);
    this.faultPos[unit] = pos + 1;
    if (step) step = step.replace("*", "");
    const t = fmtStamp(new Date()), lines = [t + " INFO  " + unit + " test start", t + " INFO  " + unit + " fw-check PASS"];
    if (step === "A") lines.push(t + " ERROR " + unit + " memtest FAIL: DIMM_A2 uncorrectable ECC error count=" + (3 + Math.floor(this.rnd() * 40)));
    else lines.push(t + " INFO  " + unit + " memtest PASS");
    if (step === "B") lines.push(t + " ERROR " + unit + " nic-test FAIL: PCIe link degraded on slot 3 (x8, expected x16)");
    else lines.push(t + " INFO  " + unit + " nic-test PASS");
    lines.push(t + " INFO  " + unit + " test end: " + (step ? "FAIL" : "PASS"));
    this.writeFile(null, "/exports/" + unit + "/logs/last_run.log", lines.join("\n") + "\n");
    this.appendFile("/exports/" + unit + "/logs/test.log", lines.join("\n") + "\n");
    this.writeFile(null, path, "rack " + unit + "\nresult: " + (step ? "FAIL" : "PASS") + "\n");
  }
  writeFile(fs, path, content, mtime) { (fs || this.fs).set(path, { dir: false, content, size: content.length, mtime: mtime || Date.now() }); }
  appendFile(path, text) { const f = this.fs.get(path); if (f && !f.dir) { f.content += text; f.size = f.content.length; f.mtime = Date.now(); } }
  syslogLine(d, rnd) { rnd = rnd || this.rnd; const m = [["systemd[1]", "Started Session " + Math.floor(rnd() * 900) + " of user tech."], ["CRON[" + (2000 + Math.floor(rnd() * 900)) + "]", "(root) CMD (/usr/local/bin/collect-rack-stats)"], ["kernel", "ixgbe 0000:3b:00.0 eth2: NIC Link is Up 10 Gbps"], ["sshd[" + (1000 + Math.floor(rnd() * 900)) + "]", "Accepted password for tech from 10.0.0.23 port " + (50000 + Math.floor(rnd() * 9999)) + " ssh2"], ["rack-monitor", "rack0" + (1 + Math.floor(rnd() * 8)) + " temperature " + (30 + Math.floor(rnd() * 25)) + "C"]][Math.floor(rnd() * 5)]; return fmtSyslog(d) + " " + this.hostname + " " + m[0] + ": " + m[1]; }
  exists(p) { return this.fs.has(p); }
  children(p) { const pre = p === "/" ? "/" : p + "/"; const out = []; for (const k of this.fs.keys()) if (k !== p && k.startsWith(pre) && !k.slice(pre.length).includes("/")) out.push(k); return out.sort(); }
  walk(p) { const out = [p]; const n = this.fs.get(p); if (n && n.dir) this.children(p).forEach(c => out.push(...this.walk(c))); return out; }
  norm(p) { if (!p.startsWith("/")) p = "/home/tech/" + p; const parts = []; p.split("/").forEach(x => { if (!x || x === ".") return; if (x === "..") parts.pop(); else parts.push(x); }); return "/" + parts.join("/"); }
  expandGlob(word) {
    const abs = word.startsWith("/"), segs = this.norm(word).split("/").filter(Boolean);
    let cur = ["/"];
    for (const s of segs) {
      const next = [];
      for (const c of cur) {
        if (/[*?]/.test(s)) { const re = globToRe(s, true); this.children(c).forEach(ch => { const name = ch.split("/").pop(); if (re.test(name) && !name.startsWith(".")) next.push(ch); }); }
        else { const p = (c === "/" ? "" : c) + "/" + s; if (this.fs.has(p)) next.push(p); }
      }
      cur = next;
    }
    if (!abs) cur = cur.map(p => p.replace(/^\/home\/tech\//, ""));
    return cur.sort();
  }

  /* ---- shell parsing ---- */
  tokenize(line) {
    const toks = []; let i = 0, w = null;
    const push = () => { if (w) toks.push(w); w = null; };
    const word = () => (w = w || { t: "w", v: "", glob: false, quoted: false });
    while (i < line.length) {
      const c = line[i];
      if (c === " " || c === "\t") { push(); i++; continue; }
      if (c === "\n") { push(); toks.push({ t: "op", v: ";" }); i++; continue; }
      if (c === "'") { const j = line.indexOf("'", i + 1); if (j < 0) throw new NotSimulated("unclosed quote"); word().v += line.slice(i + 1, j); w.quoted = true; i = j + 1; continue; }
      if (c === '"') { word(); w.quoted = true; i++; while (i < line.length && line[i] !== '"') { if (line[i] === "\\" && '"\\$`'.includes(line[i + 1])) { w.v += line[i + 1]; i += 2; continue; } if (line[i] === "$" || line[i] === "`") throw new NotSimulated("variables / $(...)"); w.v += line[i++]; } i++; continue; }
      if (c === "\\") { word().v += line[i + 1] || ""; i += 2; continue; }
      if (c === "$" || c === "`") throw new NotSimulated("variables / $(...)");
      const two = line.slice(i, i + 2), four = line.slice(i, i + 4);
      if (four === "2>&1") { push(); toks.push({ t: "redir", v: "2>&1" }); i += 4; continue; }
      if (two === "||" || two === "&&" || two === "2>" || two === ">>") { push(); toks.push(two === "2>" || two === ">>" ? { t: "redir", v: two } : { t: "op", v: two }); i += 2; continue; }
      if (c === "|" || c === ";" || c === "&") { push(); toks.push({ t: "op", v: c === "&" ? ";" : c }); i++; continue; }
      if (c === ">" || c === "<") { push(); toks.push({ t: "redir", v: c }); i++; continue; }
      if (c === "(" || c === ")") throw new NotSimulated("sub-shells ( )");
      word().v += c; if (c === "*" || c === "?") w.glob = true; i++;
    }
    push(); return toks;
  }
  parse(line) {
    const toks = this.tokenize(line), seq = []; let pipe = [], cmd = { argv: [], errNull: false, outNull: false, errToOut: false }, nextOp = ";";
    const endCmd = () => { if (cmd.argv.length) pipe.push(cmd); else if (pipe.length) throw new NotSimulated("empty command in pipe"); cmd = { argv: [], errNull: false, outNull: false, errToOut: false }; };
    const endPipe = op => { endCmd(); if (pipe.length) seq.push({ op: nextOp, pipe }); pipe = []; nextOp = op; };
    for (let i = 0; i < toks.length; i++) {
      const t = toks[i];
      if (t.t === "w") cmd.argv.push(t);
      else if (t.t === "redir") {
        if (t.v === "2>&1") { cmd.errToOut = true; continue; }
        const target = toks[++i];
        if (!target || target.t !== "w") throw new NotSimulated("redirection");
        if (target.v !== "/dev/null") throw new NotSimulated("writing to files (" + t.v + " " + target.v + ")");
        if (t.v === "2>") cmd.errNull = true; else if (t.v === ">" || t.v === ">>") cmd.outNull = true; else throw new NotSimulated("input redirection");
      } else if (t.v === "|") endCmd(); else endPipe(t.v);
    }
    endPipe(";");
    return seq;
  }
  expandArgs(argv) {
    const out = [];
    argv.forEach(t => { if (t.glob && !t.quoted) { const m = this.expandGlob(t.v); if (m.length) out.push(...m); else out.push(t.v); } else out.push(t.v); });
    return out;
  }

  /* ---- execution ---- */
  async execute(line, emit, job) {
    let seq;
    try { seq = this.parse(line); } catch (e) { if (e instanceof NotSimulated) { this.notSim(e.what, line, emit); return 127; } throw e; }
    let code = 0;
    for (const step of seq) {
      if (step.op === "&&" && code !== 0) continue;
      if (step.op === "||" && code === 0) continue;
      if (job.aborted) break;
      try { code = await this.runPipe(step.pipe, emit, job); }
      catch (e) {
        if (e instanceof NotSimulated) { this.notSim(e.what, line, emit); return 127; }
        if (e instanceof Interrupt) return job.exitOverride !== undefined ? job.exitOverride : 130;
        throw e;
      }
    }
    return job.aborted ? (job.exitOverride !== undefined ? job.exitOverride : 130) : code;
  }
  notSim(what, line, emit) {
    emit('[Test Lab] "' + what + '" is not simulated here, so nothing was run.\nOn the real server the app would send exactly this command:\n\n    ' + line + "\n\n");
  }
  async runPipe(pipe, emit, job) {
    const ctxs = []; let input = null;
    pipe.forEach((c, idx) => {
      const argv = this.expandArgs(c.argv), last = idx === pipe.length - 1;
      const ctx = this.ctx(job, c.errNull ? () => {} : (c.errToOut && !last ? null : emit));
      const gen = this.runCmd(argv, input, ctx);
      if (c.errToOut && !last) { const g = gen, buf = []; ctx.errBuf = buf; input = (async function* () { for await (const x of g) { while (buf.length) yield buf.shift(); yield x; } while (buf.length) yield buf.shift(); })(); }
      else input = c.outNull ? (async function* () { for await (const _ of gen) { } })() : gen;
      ctxs.push(ctx);
    });
    for await (const chunk of input) { if (job.aborted && job.abortReason !== "user") break; emit(chunk); }
    if (job.aborted && job.abortReason === "connlost") return null;
    if (job.aborted) throw new Interrupt();
    return ctxs[ctxs.length - 1].code;
  }
  ctx(job, emitErr) {
    const sim = this;
    const ctx = {
      code: 0, sim, job,
      err(t) { if (ctx.errBuf) ctx.errBuf.push(t); else if (emitErr) emitErr(t); },
      sleep(ms) {
        ms = ms / (sim.settings.speed || 1);
        return new Promise((res, rej) => { const t0 = Date.now(); const tick = () => { if (job.aborted) return rej(new Interrupt()); if (Date.now() - t0 >= ms) return res(); setTimeout(tick, Math.min(40, ms)); }; tick(); });
      },
      check() { if (job.aborted) throw new Interrupt(); }
    };
    return ctx;
  }
  async *runCmd(argv, stdin, ctx) {
    const name = argv[0], args = argv.slice(1);
    const fn = CMDS[name];
    if (!fn) throw new NotSimulated(name);
    yield* fn.call(this, args, stdin, ctx);
  }
}

async function readAll(stdin) { let s = ""; if (stdin) for await (const c of stdin) s += c; return s; }
function splitLines(s) { const l = s.split("\n"); if (l[l.length - 1] === "") l.pop(); return l; }
function parseFlags(args, withValue) {
  // returns {flags:Set, vals:{}, rest:[]}; supports -abc, -n 5, -n5, --, long opts ignored
  const flags = new Set(), vals = {}, rest = []; let i = 0, ended = false;
  while (i < args.length) {
    const a = args[i];
    if (!ended && a === "--") { ended = true; i++; continue; }
    if (!ended && /^-[0-9]+$/.test(a) && withValue.includes("NUM")) { vals.n = a.slice(1); i++; continue; }
    if (!ended && a.startsWith("-") && a.length > 1) {
      for (let k = 1; k < a.length; k++) {
        const f = a[k];
        if (withValue.includes(f)) { vals[f] = a.slice(k + 1) || args[++i]; break; }
        flags.add(f);
      }
      i++; continue;
    }
    rest.push(a); i++;
  }
  return { flags, vals, rest };
}

const CMDS = {
  async *echo(args) { const nl = args[0] === "-n" ? (args.shift(), "") : "\n"; if (args[0] === "-e") args.shift(); yield args.join(" ") + nl; },
  async *true() { },
  async *false(_, __, ctx) { ctx.code = 1; },
  async *whoami() { yield this.user + "\n"; },
  async *hostname() { yield this.hostname + "\n"; },
  async *pwd() { yield "/home/tech\n"; },
  async *id() { yield "uid=1001(tech) gid=1001(tech) groups=1001(tech),27(sudo)\n"; },
  async *uname(args) { yield (args.includes("-a") ? "Linux " + this.hostname + " 5.15.0-105-generic #115-Ubuntu SMP x86_64 GNU/Linux" : "Linux") + "\n"; },
  async *date() { yield new Date().toString().replace(/ GMT.*/, "") + "\n"; },
  async *uptime() {
    const d = new Date(), up = Math.floor((Date.now() - this.bootTime) / 60000), days = Math.floor(up / 1440), h = Math.floor((up % 1440) / 60), m = up % 60, r = this.rnd;
    yield " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()) + " up " + days + " days, " + String(h).padStart(2) + ":" + pad2(m) + ",  2 users,  load average: " + (0.2 + r() * 0.3).toFixed(2) + ", " + (0.2 + r() * 0.2).toFixed(2) + ", " + (0.2 + r() * 0.1).toFixed(2) + "\n";
  },
  async *df(args) {
    const h = args.some(a => a.includes("h"));
    const rows = [["udev", 32 * 1048576, 0], ["tmpfs", 6.3 * 1048576, 2.1 * 1024], ["/dev/sda2", 98 * 1048576, 41 * 1048576], ["/dev/sdb1", 3.6 * 1073741824, 2.9 * 1073741824], ["tmpfs", 32 * 1048576, 0]];
    const mounts = ["/dev", "/run", "/", "/exports", "/dev/shm"];
    let out = (h ? "Filesystem      Size  Used Avail Use% Mounted on\n" : "Filesystem     1K-blocks       Used  Available Use% Mounted on\n");
    rows.forEach(([fsn, size, used], i) => {
      const pct = Math.ceil(used / size * 100) + "%";
      out += h ? fsn.padEnd(15) + " " + humanKB(Math.round(size)).padStart(4) + " " + humanKB(Math.round(used)).padStart(5) + " " + humanKB(Math.round(size - used)).padStart(5) + " " + pct.padStart(4) + " " + mounts[i] + "\n"
               : fsn.padEnd(14) + " " + String(Math.round(size)).padStart(10) + " " + String(Math.round(used)).padStart(10) + " " + String(Math.round(size - used)).padStart(10) + " " + pct.padStart(4) + " " + mounts[i] + "\n";
    });
    yield out;
  },
  async *free(args) {
    if (args.includes("-h")) yield "               total        used        free      shared  buff/cache   available\nMem:            62Gi        14Gi        31Gi       1.2Gi        16Gi        46Gi\nSwap:          8.0Gi       256Mi       7.7Gi\n";
    else yield "               total        used        free      shared  buff/cache   available\nMem:        65758232    14843120    32941572     1258292    17973540    48271392\nSwap:        8388604      262144     8126460\n";
  },
  async *who() { const d = new Date(Date.now() - 3 * 3600e3); const s = d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()); yield "tech     pts/0        " + s + " (10.0.0.23)\nadmin    pts/1        " + s + " (10.0.0.11)\n"; },
  async *sleep(args, _, ctx) { const n = parseFloat(args[0]); if (isNaN(n)) { ctx.err("sleep: invalid time interval\n"); ctx.code = 1; return; } await ctx.sleep(n * 1000); },
  async *cat(args, stdin, ctx) {
    if (!args.length) { yield await readAll(stdin); return; }
    for (const a of args) { const p = this.norm(a), f = this.fs.get(p); if (!f) { ctx.err("cat: " + a + ": No such file or directory\n"); ctx.code = 1; } else if (f.dir) { ctx.err("cat: " + a + ": Is a directory\n"); ctx.code = 1; } else yield f.content; }
  },
  async *ls(args, stdin, ctx) {
    const { flags, rest } = parseFlags(args, []); const paths = rest.length ? rest : ["/home/tech"];
    const L = flags.has("l"), H = flags.has("h"), T = flags.has("t"), R = flags.has("r");
    const line = (p, name) => { const n = this.fs.get(p), d = new Date(n.mtime), size = n.dir ? 4096 : n.size; if (!L) return name; return (n.dir ? "drwxr-xr-x 2" : "-rw-r--r-- 1") + " tech tech " + (H ? humanB(size) : String(size)).padStart(H ? 5 : 8) + " " + MONTHS[d.getMonth()] + " " + String(d.getDate()).padStart(2) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + " " + name; };
    const sortL = list => { list.sort(); if (T) list.sort((a, b) => this.fs.get(b).mtime - this.fs.get(a).mtime); if (R) list.reverse(); return list; };
    let out = "", first = true;
    const files = [], dirs = [];
    for (const a of paths) { const p = this.norm(a), n = this.fs.get(p); if (!n) { ctx.err("ls: cannot access '" + a + "': No such file or directory\n"); ctx.code = 2; continue; } (n.dir && !flags.has("d") ? dirs : files).push([a, p]); }
    files.forEach(([a, p]) => (out += line(p, a) + "\n"));
    dirs.forEach(([a, p]) => {
      if (paths.length > 1) out += (first && !files.length ? "" : "\n") + a + ":\n"; first = false;
      const kids = sortL(this.children(p)); if (L) out += "total " + kids.reduce((s, k) => s + Math.ceil((this.fs.get(k).size || 4096) / 4096) * 4, 0) + "\n";
      kids.forEach(k => (out += line(k, k.split("/").pop()) + "\n"));
    });
    yield out;
  },
  async *find(args, stdin, ctx) {
    let i = 0; const starts = [];
    while (i < args.length && !/^[-(!]/.test(args[i])) starts.push(args[i++]);
    if (!starts.length) starts.push(".");
    const tests = []; let printf = null, del = false, maxd = Infinity, mind = 0;
    for (; i < args.length; i++) {
      const a = args[i], v = args[i + 1];
      if (a === "-type") { tests.push(p => (v === "d") === !!this.fs.get(p).dir); i++; }
      else if (a === "-name" || a === "-iname") { const re = globToRe(a === "-iname" ? v.toLowerCase() : v, false); tests.push(p => re.test(a === "-iname" ? p.split("/").pop().toLowerCase() : p.split("/").pop())); i++; }
      else if (a === "-path" || a === "-wholename") { const re = globToRe(v, false); tests.push((p, shown) => re.test(shown)); i++; }
      else if (a === "-mtime" || a === "-mmin") { const unit = a === "-mtime" ? 86400000 : 60000, m = /^([+-]?)(\d+)$/.exec(v); if (!m) throw new NotSimulated("find " + a + " " + v); const n = +m[2]; tests.push(p => { const age = Math.floor((Date.now() - this.fs.get(p).mtime) / unit); return m[1] === "+" ? age > n : m[1] === "-" ? age < n : age === n; }); i++; }
      else if (a === "-maxdepth") { maxd = +v; i++; } else if (a === "-mindepth") { mind = +v; i++; }
      else if (a === "-printf") { printf = v; i++; } else if (a === "-print") { } else if (a === "-delete") del = true;
      else throw new NotSimulated("find " + a);
    }
    for (const s of starts) {
      const root = this.norm(s);
      if (!this.fs.has(root)) { ctx.err("find: '" + s + "': No such file or directory\n"); ctx.code = 1; continue; }
      let out = "";
      for (const p of this.walk(root)) {
        const depth = p === root ? 0 : p.slice(root.length).split("/").filter(Boolean).length;
        if (depth > maxd || depth < mind) continue;
        const shown = s.startsWith("/") ? p : (s.replace(/\/$/, "") + p.slice(root.length));
        if (!tests.every(t => t(p, shown))) continue;
        if (del) { if (!this.fs.get(p).dir) this.fs.delete(p); continue; }
        out += printf !== null ? this.printf(printf, p, shown) : shown + "\n";
      }
      ctx.check(); yield out;
    }
  },
  async *xargs(args, stdin, ctx) {
    let i = 0, noRun = false; while (args[i] && args[i].startsWith("-")) { if (args[i] === "-r" || args[i] === "--no-run-if-empty") noRun = true; else throw new NotSimulated("xargs " + args[i]); i++; }
    const cmd = args.slice(i); if (!cmd.length) cmd.push("echo");
    const items = (await readAll(stdin)).split(/\s+/).filter(Boolean);
    if (!items.length && noRun) return;
    const fn = CMDS[cmd[0]]; if (!fn) throw new NotSimulated(cmd[0]);
    const sub = this.ctx(ctx.job, t => ctx.err(t)); sub.err = t => ctx.err(t);
    yield* fn.call(this, cmd.slice(1).concat(items), null, sub); ctx.code = sub.code ? 123 : 0;
  },
  async *du(args, stdin, ctx) {
    const { flags, rest } = parseFlags(args, []); const paths = rest.length ? rest : ["."];
    const kb = p => { const n = this.fs.get(p); return n.dir ? 4 + this.children(p).reduce((s, c) => s + kb(c), 0) : Math.ceil(n.size / 4096) * 4; };
    const fmt = k => flags.has("h") ? humanKB(k) : String(k); let total = 0, out = "";
    for (const a of paths) {
      const p = this.norm(a), n = this.fs.get(p);
      if (!n) { ctx.err("du: cannot access '" + a + "': No such file or directory\n"); ctx.code = 1; continue; }
      const k = kb(p); total += k;
      if (n.dir && !flags.has("s")) { const sub = d => { this.children(d).filter(c => this.fs.get(c).dir).forEach(sub); out += fmt(kb(d)) + "\t" + (a.startsWith("/") ? d : a + d.slice(p.length)) + "\n"; }; sub(p); }
      else out += fmt(k) + "\t" + a + "\n";
    }
    if (flags.has("c")) out += fmt(total) + "\ttotal\n";
    yield out;
  },
  async *head(args, stdin, ctx) {
    const { vals, rest } = parseFlags(args, ["n", "NUM"]); const n = parseInt(vals.n || "10", 10);
    const text = rest.length ? (this.fs.get(this.norm(rest[0])) || {}).content : null;
    if (rest.length && text === undefined) { ctx.err("head: cannot open '" + rest[0] + "' for reading: No such file or directory\n"); ctx.code = 1; return; }
    if (text !== null) { yield splitLines(text).slice(0, n).map(l => l + "\n").join(""); return; }
    let buf = "", count = 0;
    if (stdin) for await (const c of stdin) { buf += c; let k; while ((k = buf.indexOf("\n")) >= 0 && count < n) { yield buf.slice(0, k + 1); buf = buf.slice(k + 1); count++; } if (count >= n) return; }
    if (buf && count < n) yield buf;
  },
  async *tail(args, stdin, ctx) {
    const { flags, vals, rest } = parseFlags(args, ["n", "NUM"]); const nv = vals.n || "10";
    const take = lines => (nv.startsWith("+") ? lines.slice(parseInt(nv, 10) - 1) : lines.slice(-parseInt(nv, 10) || lines.length));
    if (!rest.length) { const l = splitLines(await readAll(stdin)); if (parseInt(nv, 10) === 0) return; yield take(l).map(x => x + "\n").join(""); return; }
    const p = this.norm(rest[0]), f = this.fs.get(p);
    if (!f || f.dir) { ctx.err("tail: cannot open '" + rest[0] + "' for reading: " + (f ? "Is a directory" : "No such file or directory") + "\n"); ctx.code = 1; return; }
    yield take(splitLines(f.content)).map(x => x + "\n").join("");
    if (!flags.has("f") && !flags.has("F")) return;
    const rack = (p.match(/rack\d\d/) || [])[0];
    for (;;) {
      await ctx.sleep(500 + this.rnd() * 900);
      const line = p === "/var/log/syslog" ? this.syslogLine(new Date()) : fmtStamp(new Date()) + " " + (this.rnd() < 0.15 ? "WARN " : "INFO ") + " " + (rack || "rack00") + " " + ["memtest", "stress", "nic-test"][Math.floor(this.rnd() * 3)] + " step " + Math.floor(this.rnd() * 999) + (this.rnd() < 0.2 ? " PASS" : " ok");
      this.appendFile(p, line + "\n"); yield line + "\n";
    }
  },
  async *journalctl(args, stdin, ctx) {
    const { flags, vals } = parseFlags(args, ["n", "u"]); const n = parseInt(vals.n || "10", 10);
    yield splitLines(this.fs.get("/var/log/syslog").content).slice(-n).map(x => x + "\n").join("");
    if (!flags.has("f")) return;
    for (;;) { await ctx.sleep(600 + this.rnd() * 900); yield this.syslogLine(new Date()) + "\n"; }
  },
  async *sort(args, stdin) {
    const { flags } = parseFlags(args, []); let l = splitLines(await readAll(stdin));
    l.sort(flags.has("n") ? (a, b) => parseFloat(a) - parseFloat(b) : (a, b) => (a < b ? -1 : a > b ? 1 : 0));
    if (flags.has("r")) l.reverse(); if (flags.has("u")) l = l.filter((x, i) => x !== l[i - 1]);
    yield l.map(x => x + "\n").join("");
  },
  async *uniq(args, stdin) { const c = args.includes("-c"); const l = splitLines(await readAll(stdin)), out = []; l.forEach(x => { if (out.length && out[out.length - 1][0] === x) out[out.length - 1][1]++; else out.push([x, 1]); }); yield out.map(([x, n]) => (c ? String(n).padStart(7) + " " : "") + x + "\n").join(""); },
  async *wc(args, stdin, ctx) {
    const { flags, rest } = parseFlags(args, []); const txt = rest.length ? ((this.fs.get(this.norm(rest[0])) || {}).content || "") : await readAll(stdin);
    const l = (txt.match(/\n/g) || []).length, w = txt.split(/\s+/).filter(Boolean).length, c = txt.length, nm = rest[0] ? " " + rest[0] : "";
    yield (flags.has("l") ? l : flags.has("w") ? w : flags.has("c") ? c : String(l).padStart(7) + String(w).padStart(8) + String(c).padStart(8)) + nm + "\n";
  },
  async *grep(args, stdin, ctx) {
    const { flags, vals, rest } = parseFlags(args, ["e"]);
    let pat = vals.e !== undefined ? vals.e : rest.shift();
    if (pat === undefined) { ctx.err("Usage: grep [OPTION]... PATTERNS [FILE]...\n"); ctx.code = 2; return; }
    let re; const fl = flags.has("i") ? "i" : "";
    try { re = flags.has("F") ? null : new RegExp(flags.has("w") ? "\\b(?:" + pat + ")\\b" : pat, fl); } catch (e) { re = null; }
    const match = s => (re ? re.test(s) : (fl ? s.toLowerCase().includes(pat.toLowerCase()) : s.includes(pat))) !== flags.has("v");
    const recursive = flags.has("r") || flags.has("R");
    let files = [];
    for (const a of rest) { const p = this.norm(a), n = this.fs.get(p); if (!n) { ctx.err("grep: " + a + ": No such file or directory\n"); ctx.code = 2; continue; } if (n.dir) { if (!recursive) { ctx.err("grep: " + a + ": Is a directory\n"); continue; } this.walk(p).filter(x => !this.fs.get(x).dir).forEach(x => files.push([a.startsWith("/") ? x : a + x.slice(p.length), x])); } else files.push([a, p]); }
    const prefix = files.length > 1 || recursive; let found = false;
    const doLines = (name, text) => { let out = "", cnt = 0; splitLines(text).forEach((l, i) => { if (match(l)) { cnt++; if (!flags.has("c") && !flags.has("l")) out += (prefix && !flags.has("h") ? name + ":" : "") + (flags.has("n") ? (i + 1) + ":" : "") + l + "\n"; } }); if (flags.has("c")) out = (prefix ? name + ":" : "") + cnt + "\n"; if (flags.has("l") && cnt) out = name + "\n"; if (cnt) found = true; return out; };
    const quiet = flags.has("q");
    if (!rest.length) { const o = doLines("(standard input)", await readAll(stdin)); if (!quiet) yield o; }
    else for (const [name, p] of files) { ctx.check(); const o = doLines(name, this.fs.get(p).content); if (!quiet) yield o; }
    if (ctx.code !== 2) ctx.code = found ? 0 : 1;
  },
  async *ping(args, stdin, ctx) {
    const { vals, rest } = parseFlags(args, ["c", "i", "W", "w"]); const host = rest[0];
    if (!host) { ctx.err("ping: usage error: Destination address required\n"); ctx.code = 2; return; }
    const names = { localhost: "127.0.0.1", gateway: "10.0.0.1", fileserver: "10.0.0.20", testserver01: "10.0.0.50" };
    let ip = /^\d{1,3}(\.\d{1,3}){3}$/.test(host) ? host : names[host] || ((/^rack0([1-8])-bmc$/.exec(host) || [])[1] ? "10.0.1." + /^rack0([1-8])-bmc$/.exec(host)[1] : null);
    if (!ip) { ctx.err("ping: " + host + ": Name or service not known\n"); ctx.code = 2; return; }
    const dead = ip === "10.0.0.99" || ip.startsWith("192.0.2.") || (this.settings.offline || []).some(r => host === r + "-bmc");
    const count = vals.c ? parseInt(vals.c, 10) : Infinity, t0 = Date.now(); let sent = 0, recv = 0; const times = [];
    yield "PING " + host + " (" + ip + ") 56(84) bytes of data.\n";
    const stats = () => { const loss = sent ? Math.round((sent - recv) / sent * 100) : 0; let s = "\n--- " + host + " ping statistics ---\n" + sent + " packets transmitted, " + recv + " received, " + (dead ? "+" + sent + " errors, " : "") + loss + "% packet loss, time " + Math.max(0, (sent - 1) * 1000 + 3) + "ms\n"; if (times.length) { const mn = Math.min(...times), mx = Math.max(...times), av = times.reduce((a, b) => a + b, 0) / times.length; s += "rtt min/avg/max/mdev = " + mn.toFixed(3) + "/" + av.toFixed(3) + "/" + mx.toFixed(3) + "/" + ((mx - mn) / 2).toFixed(3) + " ms\n"; } return s; };
    try {
      while (sent < count) {
        if (sent) await ctx.sleep(1000);
        sent++;
        if (dead) { if (sent % 3 === 0) yield "From 10.0.0.50 icmp_seq=" + sent + " Destination Host Unreachable\n"; }
        else { const t = ip === "127.0.0.1" ? 0.03 + this.rnd() * 0.05 : 0.25 + this.rnd() * 0.6; times.push(t); recv++; yield "64 bytes from " + ip + ": icmp_seq=" + sent + " ttl=64 time=" + t.toFixed(3) + " ms\n"; }
      }
    } catch (e) { if (!(e instanceof Interrupt)) throw e; ctx.job.exitOverride = recv ? 0 : 1; yield stats(); throw e; }
    yield stats(); ctx.code = recv ? 0 : 1;
  },
  async *sudo(args, stdin, ctx) {
    while (args[0] && args[0].startsWith("-")) args = args.slice(1);
    const fn = CMDS[args[0]]; if (!fn) throw new NotSimulated(args[0] || "sudo");
    yield* fn.call(this, args.slice(1), stdin, ctx);
  },
  async *systemctl(args, stdin, ctx) {
    const [verb, svc] = args.filter(a => !a.startsWith("-"));
    if (!svc) throw new NotSimulated("systemctl " + (verb || ""));
    if (!/^(rsyslog|sshd?|cron|rack-monitor|nfs-server)(\.service)?$/.test(svc)) { ctx.err("Failed to " + verb + " " + svc + ".service: Unit " + svc + ".service not found.\n"); ctx.code = 5; return; }
    if (verb === "restart" || verb === "start" || verb === "stop" || verb === "reload") { await ctx.sleep(900); this.appendFile("/var/log/syslog", this.syslogLine(new Date()) + "\n"); return; }
    if (verb === "is-active") { yield "active\n"; return; }
    if (verb === "status") { yield "● " + svc + ".service\n     Loaded: loaded (/lib/systemd/system/" + svc + ".service; enabled)\n     Active: active (running) since " + new Date(this.bootTime).toString().replace(/ GMT.*/, "") + "\n"; return; }
    throw new NotSimulated("systemctl " + verb);
  },
};
SimServer.prototype.printf = function (fmt, p, shown) {
  const n = this.fs.get(p), d = new Date(n.mtime);
  const T = { Y: d.getFullYear(), m: pad2(d.getMonth() + 1), d: pad2(d.getDate()), H: pad2(d.getHours()), M: pad2(d.getMinutes()), S: pad2(d.getSeconds()) + ".0000000000", T: pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds()), "+": "", D: pad2(d.getMonth() + 1) + "/" + pad2(d.getDate()) + "/" + String(d.getFullYear()).slice(2) };
  return fmt.replace(/\\n/g, "\n").replace(/\\t/g, "\t").replace(/%(-?)(\d*)(T.|[a-zA-Z%])/g, (m, left, w, c) => {
    let v;
    if (c === "%") return "%";
    if (c[0] === "T" && c.length === 2) v = T[c[1]] !== undefined ? String(T[c[1]]) : m;
    else if (c === "p") v = shown; else if (c === "f") v = p.split("/").pop(); else if (c === "s") v = String(n.dir ? 4096 : n.size);
    else if (c === "h") v = shown.split("/").slice(0, -1).join("/") || "/"; else if (c === "u" || c === "g") v = "tech"; else if (c === "y") v = n.dir ? "d" : "f";
    else if (c === "t") v = d.toString().replace(/ GMT.*/, ""); else if (c === "k") v = String(Math.ceil((n.size || 4096) / 4096) * 4);
    else return m;
    return w ? (left ? v.padEnd(+w) : v.padStart(+w)) : v;
  });
};

/* ======================= Simulated jump-host helper: ~/sctl/sctl =======================
   A fake site with 2 racks so every Server Console action can be tried. Output follows the real
   sctl script's format. Faults on purpose: ZT25A105 BMC offline · ZT25A107 old BMC firmware ·
   ZT25A112 leak on the manifold · ZT25A203 stuck at POST 0xB2 (XGMI hang) · ZT25A109 one NVMe missing. */
const SITE = (() => {
  const rows = [];
  ["RK25A01", "RK25A02"].forEach((rack, ri) => {
    const r = ri + 1;
    for (let s = 1; s <= 18; s++) rows.push({ rack, slot: s, type: "compute", sn: "ZT25A" + r + pad2(s), bmc: "10.10." + r + "." + (10 + s), os: "10.20." + r + "." + (10 + s), mac: "aa:bb:cc:0" + r + ":00:" + pad2(s) });
    [19, 20].forEach((s, k) => rows.push({ rack, slot: s, type: "switch", sn: "ZTSW" + r + pad2(k + 1), bmc: "10.10." + r + "." + (10 + s), os: "10.20." + r + "." + (10 + s), mac: "aa:bb:cc:0" + r + ":01:" + pad2(k + 1) }));
    rows.push({ rack, slot: 21, type: "pmc", sn: "ZTPMC" + r, bmc: "10.10." + r + ".250", os: "", mac: "aa:bb:cc:0" + r + ":02:01" });
    if (r === 1) rows.push({ rack, slot: 22, type: "pmc", sn: "ZTPMC1B", bmc: "10.10.1.251", os: "", mac: "aa:bb:cc:01:02:02" });      // a rack with two power shelves
  });
  return rows;
})();
const SCTL_HELP = [["ips", "SERVER", "BMC, OS and USB-drive IPs [1]"], ["logs", "SERVER list|cat PATH", "Test logs on the server OS (Troubleshoot tab)"], ["fru", "SERVER ipmi|redfish|both", "FRU data [8]"], ["fru85", "SERVER", "FRU 85 Board Extra [56]"], ["cpu-rev", "SERVER", "CPU revision / stepping [22]"], ["cfgowner", "SERVER", "CFGOWNER BIOS attribute [34]"], ["rf-discover", "SERVER", "Redfish resources [31]"], ["scan", "assembly|offline SERVER", "Assembly / offline scan [6][7]"], ["sensors", "SERVER ipmi|redfish|both", "Sensors [5]"], ["leak", "SERVER", "Leak detection [23]"], ["leak-watch", "SECONDS SERVERS...", "Leak monitoring [30]"], ["eam-state", "SERVER", "EAM state [24]"], ["eam-thermal", "SERVER", "EAM thermal [25]"], ["amc", "SERVER", "AMC status [26]"], ["power", "SERVER status|on|off|soft|dc-cycle|ac-cycle", "Power [13]"], ["power-multi", "OP SERVERS...", "Power many servers [47][48]"], ["bmc-reset", "SERVER", "BMC cold reset [19]"], ["amc-reset", "SERVER", "AMC reset [20]"], ["boot-show", "SERVER", "Boot options [12]"], ["boot-set", "SERVER TARGET Once|Continuous", "Change boot device [12]"], ["boot-bios", "SERVER next|now", "Boot to BIOS setup [55]"], ["nopost", "SERVER", "No-POST diagnostics [9]"], ["postcodes", "SERVER COUNT", "POST codes / XGMI hang [28]"], ["ztsa701", "check|apply SERVERS...", "OCI BIOS setting ZTSA-701 [57][58][59]"], ["fw-list", "SERVER", "Firmware versions [4]"], ["fw-update", "SERVER COMPONENT/IMAGE", "Firmware update BMC/BIOS/CPLD/AMC [15][16]"], ["rack-fw-update", "RACK pmc|psu/IMAGE [all|SHELF]", "PMC / PSU update, every power shelf one at a time [17][18]"], ["fw-follow", "[SERVER|RACK]", "Firmware updates: list, and follow the running one"], ["rack-fw-stop", "RACK", "PMC / PSU update: do not start on the next shelf"], ["fw-inband", "SERVER", "In-band update commands [32]"], ["cpld-dump", "SERVER", "CPLD dump [14]"], ["cpld-compare", "SERVER [SERVER2]", "Compare CPLD dumps [33]"], ["asiccc", "SERVERS...", "asiccc FW/driver check [60]"], ["console", "SERVER LINES once|follow", "Server STDOUT (host console) [2]"], ["bmc-journal", "SERVER boot|errors|latest LINES", "BMC journal [10]"], ["amc-journal", "SERVER LINES", "AMC journal [11]"], ["cper-get", "SERVER", "Download AMC CPER files [35]"], ["cper-decode", "SERVER", "Decode CPER files [36]"], ["eam-logs", "SERVER", "Collect EAM logs [37]"], ["ainic", "SERVER", "AINIC (Vulcano) cards [27]"], ["ainic-diag", "SERVER", "AINIC full diagnostics [38]"], ["i2c", "SERVER list|BUS", "I2C devices [21]"], ["autorun", "SERVER", "Start autorun [3]"], ["autorun-log", "SERVER LINES", "Follow autorun log [3]"], ["test-route", "SERVER", "Test route [29]"], ["rackscan", "RACK", "Rack scan [40]"], ["rack-trays", "RACK", "Node / switch trays [45]"], ["rack-power", "RACK [all|SHELF]", "Rack PMC / PSU, every power shelf [41]"], ["rack-switches", "RACK", "Rack switch trays [42]"], ["arc-json", "RACK", "Create ARC json [43]"], ["rack-nvme", "RACK", "NVMe of all servers in rack [44]"], ["rack-ac-cycle", "RACK", "AC cycle whole rack [46]"], ["switch-ac-cycle", "OS_IPS...", "AC cycle switch trays [49]"], ["status", "SERVERS...", "Latest status of servers [39]"], ["ips-multi", "SERVERS...", "Server IPs [52]"], ["fw-multi", "SERVERS...", "Server firmware, mismatches marked [53]"], ["drivers-multi", "SERVERS...", "Server drivers, mismatches marked [54]"], ["selftest", "", "Check this helper's setup"], ["help", "", "This list [61]"]];
const SITE_ENV = { ZTSA701_ATTRS: '{"SmtMode":"Disabled","XgmiSpeed":"32G"} (example)', XGMI_HANG_CODES: "0xB2 0xB3 (example)", AMC_JOURNAL_CMD: "ssh root@amc journalctl --no-pager -n {N}", CPLD_DUMP_CMD: "cpldtool dump (example)", EAM_LOG_CMD: "eamtool logs (example)", AINIC_DIAG_CMD: "nicctl show card (example)", AUTORUN_CMD: "/opt/autorun/run.sh (example)", TEST_ROUTE_CMD: "mes-route {SN} (example)", ASICCC_CMD: "/opt/asiccc/asiccc --bmc {BMC} (example)", INBAND_UPDATE_CMDS: "sudo amd-fwupd --all (example)", SCAN_DIR: "/data/scans (example)" };

function simHw(sim, sn) {
  sim.hw = sim.hw || new Map();
  if (!sim.hw.has(sn)) {
    const odd = sn === "ZT25A107";
    sim.hw.set(sn, { power: "on", boot: sn === "ZT25A203" ? "PCIResourceConfigStarted" : "OSRunning", override: ["None", "Disabled"],
      fw: { bmc_active: odd ? "2.13.0" : "2.14.0", bios_active: "1.2.0", hpm_cpld: "0x0C", lbb_cpld: "0x04", amc: "0.9.3" },
      bios: { CfgOwner: "OCI", SmtMode: "Enabled", XgmiSpeed: "32G" }, pending: {}, cper: false });
  }
  return sim.hw.get(sn);
}
function sctlErr(ctx, msg, code) { ctx.err("ERROR: " + msg + "\n"); ctx.code = code; }
function sctlResolve(id, asOs) {
  const l = String(id || "").toLowerCase();
  const r = SITE.find(x => x.sn.toLowerCase() === l || x.bmc === id || x.os === id);
  if (r) return Object.assign({}, r);
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(id)) return { rack: "", slot: "", type: "", sn: id, bmc: asOs ? "" : id, os: asOs ? id : "", unknownIp: true };
  return null;
}
function sctlTargets(items) {
  const out = [];
  items.forEach(x => { if (x.startsWith("rack:")) SITE.filter(r => r.rack === x.slice(5) && r.type === "compute").forEach(r => out.push(r.sn)); else out.push(x); });
  return [...new Set(out)];
}
function sctlTable(rows, head) {
  const all = [head].concat(rows.map(r => r.map(String))); const w = head.map((_, i) => Math.max(...all.map(r => (r[i] || "").length)));
  return all.map((r, n) => r.map((c, i) => (c || "").padEnd(w[i])).join("  ").trimEnd() + (n === 0 ? "\n" + w.map(x => "-".repeat(x)).join("  ") : "")).join("\n") + "\n";
}

// A firmware update is its own process on the jump host, as with the real sctl: a page only watches its log. Stop, a closed page or a
// lost connection end the view, not the update. locks = the BMCs (and the rack) that nothing else may flash or restart meanwhile.
function fwStart(sim, what, names, locks, work) {
  const J = { at: "", what, names: names.map(x => String(x).toLowerCase()), locks, log: "", code: null, stop: "" };
  const d = new Date(), p = n => String(n).padStart(2, "0"); J.at = d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  (sim.fwJobs = sim.fwJobs || []).unshift(J);
  const pause = ms => new Promise(r => setTimeout(r, ms / (sim.settings.speed || 1)));
  work(t => { J.log += t; }, pause, J).then(c => { J.code = c; }, e => { J.log += "Simulator error: " + e.message + "\n"; J.code = 3; });
  return J;
}
function fwBusy(sim, locks) { for (const J of sim.fwJobs || []) if (J.code === null) { const n = J.locks.find(x => locks.includes(x)); if (n) return { name: n, J, by: "started by tech at " + J.at.slice(0, 16) }; } return null; }
async function* fwWatch(ctx, J) {
  let n = 0;
  try { for (;;) { const end = J.code !== null; if (J.log.length > n) { const t = J.log.slice(n); n = J.log.length; yield t; } if (end) break; await ctx.sleep(60); } }
  catch (e) { if (e instanceof Interrupt && ctx.job.abortReason !== "connlost") ctx.err("\nThis view has ended. THE UPDATE GOES ON on the jump host - do not power anything off.\nTo see it again: Firmware > Follow a firmware update.\n"); throw e; }
  ctx.code = J.code;
}
CMDS["~/sctl/sctl"] = async function* (args, stdin, ctx) {
  const sim = this, cfgd = !!sim.settings.siteConfigured, act = args[0] || "help", a = args.slice(1);
  const hr = t => "\n== " + t + " ==\n";
  const show = c => "$ " + c + "\n";
  const ipmi = (T, c) => show("ipmitool -I lanplus -H " + T.bmc + " -U root -E " + c);
  const rf = (T, m, p, b) => "[redfish] " + m + " https://" + T.bmc + p + (b ? "  " + b : "") + "\n";
  const who = T => T.sn + "  (rack " + (T.rack || "-") + ", slot " + (T.slot || "-") + ", BMC " + (T.bmc || "-") + ", OS " + (T.os || "-") + ")";
  const bmcDown = T => T.sn === "ZT25A105" || (sim.settings.offline || []).includes(T.rack);
  const notconf = (v, what) => { ctx.code = 4; return "NOT CONFIGURED: " + what + "\nSet " + v + " in /home/tech/sctl/sctl.env (ask the engineer who owns the old menu script for the exact command), then run \"sctl selftest\".\n"; };
  const one = (id, asOs) => { const T = sctlResolve(id, asOs); if (!T) { sctlErr(ctx, "Server '" + id + "' was not found in the rack scans (/home/tech/sctl/rackscans) or inventory. Run Rack operations > Get rack scan, or check the serial.", 2); return null; } if (T.unknownIp) ctx.err("WARNING: " + id + " is not in the rack scans/inventory - using it as the " + (asOs ? "OS" : "BMC") + " IP.\n"); return T; };
  const needBmc = T => { if (bmcDown(T)) { ctx.err("ERROR: no Redfish answer from " + T.bmc + " (timed out)\n"); ctx.code = 3; return false; } return true; };
  const wait = ms => ctx.sleep(ms);
  const rackRows = r => SITE.filter(x => x.rack === r);
  // The power shelves of a rack, in slot order. SEL = all (or empty), a number, a serial or a BMC IP. Returns [shelves] or an error text.
  const shelves = (rack, sel) => {
    const all = rackRows(rack).filter(x => x.type === "pmc").sort((x, y) => x.slot - y.slot); sel = sel || "all";
    if (!all.length) return "Rack " + rack + " has no 'pmc' entry in its rack scan.";
    if (sel === "all") return all;
    const one = /^\d+$/.test(sel) ? all[+sel - 1] : all.find(x => x.sn.toLowerCase() === sel.toLowerCase() || x.bmc === sel);
    return one ? [one] : "Rack " + rack + " has no power shelf '" + sel + "'. Its shelves: " + all.map((x, i) => (i + 1) + " = slot " + x.slot + " " + x.sn + " " + x.bmc).join(", ") + ".";
  };
  const each = async function* (items, fn) {
    const list = sctlTargets(items); let n = 0, bad = 0;
    if (!list.length) { sctlErr(ctx, "No servers given.", 2); return; }
    for (const t of list) { n++; yield "\n### [" + n + "/" + list.length + "] " + t + "\n"; const T = sctlResolve(t); if (!T) { yield "ERROR: Server '" + t + "' was not found in the rack scans.\n"; bad++; continue; } const r = yield* fn(T); if (r === false) bad++; await wait(120); }
    yield "\n" + (n - bad) + " of " + n + " OK, " + bad + " failed\n"; ctx.code = bad ? 1 : 0;
  };
  const S = id => { const T = one(id); return T; };
  // Nothing may cut the power of a server that is being flashed, and no AC cycle runs while the power shelves of its rack are being flashed
  const fwText = (what, b) => "a firmware update is running on " + what + " (" + b.by + "). Wait until it has finished: Firmware > Follow a firmware update.";
  const shelvesOf = r => "the power shelves of rack " + String(r).toLowerCase(), rackBusy = r => r && fwBusy(sim, ["rack-" + String(r).toLowerCase()]);
  const flashing = (X, op) => { const b = X.bmc && fwBusy(sim, [X.bmc]), r = op === "ac-cycle" && !b && rackBusy(X.rack); if (b || r) ctx.err("ERROR: " + (b ? fwText(X.sn, b) : fwText(shelvesOf(X.rack), r)) + "\n"); return !!(b || r); };
  const refuse = (X, op) => { if (!flashing(X, op)) return false; sctlErr(ctx, "NOTHING WAS DONE.", 2); return true; };
  let T;
  switch (act) {
    case "help": yield "Usage: sctl ACTION ARGS   (Server Console calls these for you)\n\n" + SCTL_HELP.map(([n, ar, d]) => "  " + n.padEnd(16) + ar.padEnd(44) + d).join("\n") + "\n"; return;
    case "version": yield "sctl 1.1.0\n"; return;
    case "selftest":
      yield hr("sctl 1.1.0 on " + sim.hostname + " as tech") + "  settings file: /home/tech/sctl/sctl.env (found)\n" + hr("Tools") + ["ipmitool", "python3", "curl", "ssh", "sshpass", "column", "ping", "sha256sum", "setsid", "flock", "nvme"].map(t => "  " + t.padEnd(12) + "/usr/bin/" + t).join("\n") + "\n  cper-convert MISSING\n";
      yield hr("Data") + "  BMC user/password : root / set\n  OS login          : root via key /home/tech/.ssh/id_ed25519\n  rack scans        : /home/tech/sctl/rackscans (2 files)\n  firmware images   : /home/tech/sctl/firmware\n      bmc/obmc-2.15.0.tar\n      bios/bios-1.3.0.bin\n      hpm_cpld/hpm-cpld-0x0D.jed\n      lbb_cpld/lbb-cpld-0x05.jed\n  firmware updates  : /home/tech/sctl/fw-jobs\n";
      yield hr("Site settings still empty (those actions will say NOT CONFIGURED)") + (cfgd ? "  none\n" : Object.keys(SITE_ENV).map(k => "  " + k).join("\n") + "\n"); return;
    case "ips":
      if (!(T = S(a[0]))) return;
      yield hr("Server " + who(T)) + "  BMC " + T.bmc.padEnd(16) + " " + (bmcDown(T) ? "DOWN" : "up") + "\n  OS  " + (T.os || "-").padEnd(16) + " " + (T.os ? (sim.hw && simHw(sim, T.sn).power === "off" ? "DOWN" : "up") : "") + "\n";
      if (bmcDown(T)) { yield hr("BMC network") + ipmi(T, "lan print 1") + "Error: Unable to establish IPMI v2 / RMCP+ session\n"; ctx.code = 3; return; }
      await wait(400); yield hr("BMC network") + ipmi(T, "lan print 1") + "IP Address Source       : DHCP Address\nIP Address              : " + T.bmc + "\nSubnet Mask             : 255.255.0.0\nMAC Address             : " + T.mac + "\nDefault Gateway IP      : 10.10.0.1\n";
      await wait(400); yield hr("OS network and USB drive") + show("ssh root@" + T.os + " 'hostname; ip -br -4 addr show ...; lsblk -d -o NAME,TRAN,SIZE,MODEL,SERIAL ...'") + "node-" + T.sn.toLowerCase() + "\nens1f0np0        UP             " + T.os + "/16\n\nUSB drives:\nNAME TRAN   SIZE MODEL            SERIAL\nsda  usb   28.9G Ultra USB 3.0    4C530001\n\nUSB network (BMC host interface):\n  usb0             UP             169.254.0.2/16\n"; return;
    case "fru":
      if (!(T = S(a[0])) || !needBmc(T)) return; yield hr("FRU of " + who(T));
      if (a[1] !== "redfish") { await wait(300); yield hr("IPMI") + ipmi(T, "fru print") + "FRU Device Description : Builtin FRU Device (ID 0)\n Chassis Type          : Rack Mount Chassis\n Board Mfg             : ZT Systems\n Board Product         : Compute Tray\n Board Serial          : B" + T.sn.slice(2) + "\n Product Serial        : " + T.sn + "\n Product Part Number   : 900-25A-0001\n"; }
      if (a[1] !== "ipmi") { await wait(300); yield hr("Redfish") + rf(T, "GET", "/redfish/v1/Systems/system") + "  Manufacturer   ZT Systems\n  Model          Compute Tray\n  SerialNumber   " + T.sn + "\n  PartNumber     900-25A-0001\n  BiosVersion    " + simHw(sim, T.sn).fw.bios_active + "\n  PowerState     " + (simHw(sim, T.sn).power === "on" ? "On" : "Off") + "\n  Health         OK\n\n" + sctlTable([["chassis", "RackMount", "Compute Tray", T.sn, "900-25A-0001", "OK"], ["ubb", "Module", "GPU Baseboard", "U" + T.sn.slice(2), "900-25A-0100", "OK"]], ["Chassis", "Type", "Model", "Serial", "Part number", "Health"]); }
      return;
    case "fru85":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(300);
      yield hr("FRU 85 of " + who(T)) + ipmi(T, "fru print 85") + "FRU Device Description : FRU_85 (ID 85)\n Board Mfg Date        : Mon Sep  1 08:00:00 2026\n Board Mfg             : ZT Systems\n Board Product         : LBB\n Board Serial          : L" + T.sn.slice(2) + "\n Board Extra           : REV-B\n Board Extra           : PCBA-25A-7701\n" + hr("Board Extra fields") + " Board Extra           : REV-B\n Board Extra           : PCBA-25A-7701\n"; return;
    case "cpu-rev":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(300);
      yield hr("CPU revision of " + who(T)) + rf(T, "GET", "/redfish/v1/Systems/system/Processors") + sctlTable([["cpu0", "CPU", "AMD EPYC 9575F", "0x1A", "0x11", "0x0", "0xb101021", "OK"], ["cpu1", "CPU", "AMD EPYC 9575F", "0x1A", "0x11", "0x0", "0xb101021", "OK"]], ["Id", "Type", "Model", "Family", "Model#", "Stepping", "Microcode", "Health"]);
      yield hr("From the OS") + show("ssh root@" + T.os + " 'lscpu | grep -E ...'") + "Model name:            AMD EPYC 9575F 64-Core Processor\nCPU family:            26\nModel:                 17\nStepping:              0\nSocket(s):             2\nmicrocode\t: 0xb101021\n"; return;
    case "cfgowner":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(300);
      yield hr("CFGOWNER on " + who(T)) + rf(T, "GET", "/redfish/v1/Systems/system/Bios") + "  CfgOwner                                 OCI\n"; return;
    case "rf-discover":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(500);
      yield hr("Redfish service of " + who(T)) + rf(T, "GET", "/redfish/v1") + "  Redfish 1.17.0  vendor=OpenBMC  product=Compute Tray  UUID=" + T.mac.replace(/:/g, "") + "-0000\n  AccountService         /redfish/v1/AccountService\n  Chassis                /redfish/v1/Chassis  [3]\n      /redfish/v1/Chassis/chassis\n      /redfish/v1/Chassis/ubb\n      /redfish/v1/Chassis/eam0\n  Managers               /redfish/v1/Managers  [2]\n      /redfish/v1/Managers/bmc\n      /redfish/v1/Managers/amc0\n  SessionService         /redfish/v1/SessionService\n  Systems                /redfish/v1/Systems  [1]\n      /redfish/v1/Systems/system\n  TaskService            /redfish/v1/TaskService\n  UpdateService          /redfish/v1/UpdateService\n"; return;
    case "scan":
      if (!(T = S(a[1]))) return;
      yield hr(a[0][0].toUpperCase() + a[0].slice(1) + " scan for " + who(T));
      if (!cfgd) { yield notconf("SCAN_CMD_" + a[0] + " or SCAN_DIR", "where the " + a[0] + " scan records come from"); return; }
      yield show("cat /data/scans/" + a[0] + "/" + T.sn + "_20261201.txt") + "serial=" + T.sn + "\nstation=" + (a[0] === "assembly" ? "ASM-03" : "OFL-01") + "\nresult=PASS\nparts=CPU0,CPU1,DIMM x24,AINIC x2,NVMe x8\n(example output - TestLab)\n"; return;
    case "sensors": {
      if (!(T = S(a[0])) || !needBmc(T)) return; yield hr("Sensors of " + who(T));
      const hot = T.sn === "ZT25A112";
      if (a[1] !== "redfish") { await wait(400); yield hr("IPMI (sdr elist)") + ipmi(T, "sdr elist") + "CPU0_Temp        | 31h | ok  |  3.1 | 54 degrees C\nCPU1_Temp        | 32h | ok  |  3.2 | 57 degrees C\nEAM0_Temp        | 33h | ok  |  7.1 | " + (hot ? 88 : 61) + " degrees C\nInlet_Temp       | 34h | ok  |  7.2 | 24 degrees C\nLeak_Manifold    | 40h | " + (hot ? "cr " : "ok ") + " |  7.3 | " + (hot ? "0x01" : "0x00") + "\nPSU0_Power       | 50h | ok  | 10.1 | 812 Watts\n"; }
      if (a[1] !== "ipmi") { await wait(500); const rows = [["chassis", "CPU0 Temp", "54 Cel", "OK", ""], ["chassis", "CPU1 Temp", "57 Cel", "OK", ""], ["eam0", "EAM0 Temp", (hot ? 88 : 61) + " Cel", hot ? "Warning" : "OK", hot ? "<-- CHECK" : ""], ["chassis", "Inlet Temp", "24 Cel", "OK", ""], ["chassis", "PSU0 Power", "812 W", "OK", ""]]; yield hr("Redfish") + rf(T, "GET", "/redfish/v1/Chassis") + sctlTable(rows, ["Chassis", "Sensor", "Reading", "Health", ""]) + "\n  " + rows.length + " sensors, " + (hot ? 1 : 0) + " not OK\n"; ctx.code = hot ? 1 : 0; }
      return; }
    case "leak": {
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(500); const leak = T.sn === "ZT25A112";
      yield hr("Leak detection on " + who(T)) + rf(T, "GET", "/redfish/v1/Chassis") + sctlTable([["chassis", "ColdPlate0", "OK", "OK"], ["chassis", "ColdPlate1", "OK", "OK"], ["chassis", "Manifold", leak ? "Critical" : "OK", leak ? "Critical" : "OK"]], ["Chassis", "Detector", "State", "Health"]) + "\n  " + (leak ? "LEAK DETECTED: chassis:Manifold=Critical" : "No leak: all 3 detectors OK") + "\n";
      yield hr("IPMI leak sensors") + show("ipmitool ... sdr elist | grep -i leak") + "Leak_Manifold    | 40h | " + (leak ? "cr " : "ok ") + " |  7.3 | " + (leak ? "0x01" : "0x00") + "\n"; ctx.code = leak ? 1 : 0; return; }
    case "leak-watch": {
      const iv = +a[0], list = sctlTargets(a.slice(1)); if (!list.length) return sctlErr(ctx, "No servers given.", 2);
      yield "Watching " + list.length + " server(s) every " + iv + "s. Changes are printed; a heartbeat every 10 rounds. Press Stop to end.\n";
      const last = {}; let round = 0;
      for (;;) { round++; for (const t of list) { const X = sctlResolve(t); const r = !X ? "ERROR: Server '" + t + "' was not found in the rack scans." : bmcDown(X) ? "ERROR: no Redfish answer from " + X.bmc + " (timed out)" : X.sn === "ZT25A112" && round >= 2 ? "LEAK chassis:Manifold=Critical" : "OK (3 detectors)"; if (last[t] !== r) { yield new Date().toTimeString().slice(0, 8) + "  " + t.padEnd(22) + " " + r + "\n"; last[t] = r; } }
        if (round % 10 === 0) yield new Date().toTimeString().slice(0, 8) + "  (still watching, round " + round + ")\n"; await wait(Math.min(iv, 3) * 1000); } }
    case "eam-state":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(400);
      yield hr("EAM state on " + who(T)) + sctlTable([["/redfish/v1/Chassis/eam0", "EAM 0", "On", "Enabled", "OK", "3.2.1"], ["/redfish/v1/Chassis/eam1", "EAM 1", "On", "Enabled", "OK", "3.2.1"]], ["Resource", "Name", "Power", "State", "Health", "Firmware"]) + hr("IPMI EAM sensors") + "EAM0_Status      | 41h | ok  |  7.1 | Device Present\nEAM1_Status      | 42h | ok  |  7.2 | Device Present\n"; return;
    case "eam-thermal": {
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(400); const hot = T.sn === "ZT25A112";
      yield hr("EAM temperatures on " + who(T)) + sctlTable([["eam0", "EAM0 Temp", (hot ? 88 : 61) + " Cel", hot ? "Warning" : "OK", hot ? "<-- CHECK" : ""], ["eam1", "EAM1 Temp", "59 Cel", "OK", ""]], ["Chassis", "Sensor", "Reading", "Health", ""]) + "\n  2 sensors, " + (hot ? 1 : 0) + " not OK\n" + hr("IPMI") + "EAM0 Temp        | 33h | ok  |  7.1 | " + (hot ? 88 : 61) + " degrees C\nEAM1 Temp        | 34h | ok  |  7.2 | 59 degrees C\n"; ctx.code = hot ? 1 : 0; return; }
    case "amc":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(300);
      yield hr("AMC on " + who(T)) + rf(T, "GET", "/redfish/v1/Managers/amc0") + "  Id               amc0\n  Name             AMC\n  ManagerType      ManagementController\n  FirmwareVersion  " + simHw(sim, T.sn).fw.amc + "\n  PowerState       On\n  Status           Enabled / OK\n"; return;
    case "power": {
      if (!(T = S(a[0]))) return; const op = a[1], H = simHw(sim, T.sn); if (op !== "status" && refuse(T)) return; yield hr("Power " + op + ": " + who(T));
      if (bmcDown(T)) { yield ipmi(T, "chassis power " + op) + "Error: Unable to establish IPMI v2 / RMCP+ session\n"; ctx.code = 3; return; }
      await wait(400);
      if (op === "status") { yield ipmi(T, "chassis power status") + "Chassis Power is " + H.power + "\n  Health OK, BootProgress " + (H.power === "on" ? H.boot : "None") + "\n"; return; }
      if (op === "ac-cycle") { yield rf(T, "POST", "/redfish/v1/Chassis/chassis/Actions/Chassis.Reset", '{"ResetType": "PowerCycle"}') + "  Chassis.Reset PowerCycle accepted\n"; H.power = "on"; if (!(sim._nowait)) { await wait(1500); yield "Waiting for " + T.bmc + " to answer ping (max 600s)...... - up after 95s\n"; } return; }
      const word = { on: "Up/On", off: "Down/Off", soft: "Soft", "dc-cycle": "Cycle" }[op]; if (!word) return sctlErr(ctx, "unknown power operation '" + op + "'", 2);
      yield ipmi(T, "chassis power " + (op === "dc-cycle" ? "cycle" : op)) + "Chassis Power Control: " + word + "\n"; H.power = op === "off" || op === "soft" ? "off" : "on"; return; }
    case "power-multi": {
      const op = a[0]; sim._nowait = true; let bad = 0, n = 0; const list = sctlTargets(a.slice(1));
      const held = op === "status" ? 0 : list.map(t => sctlResolve(t)).filter(X => X && flashing(X, op)).length;
      if (held) { sim._nowait = false; return sctlErr(ctx, "NOTHING WAS DONE: " + held + " of " + list.length + " server(s) in the list cannot be used (see above). Fix or remove them, then run it again.", 2); }
      try { for (const t of list) { n++; yield "\n### [" + n + "/" + list.length + "] " + t + "\n"; const sub = this.ctx(ctx.job, x => ctx.err(x)); sub.err = x => ctx.err(x); yield* CMDS["~/sctl/sctl"].call(this, ["power", t, op], null, sub); if (sub.code) bad++; await wait(300); } } finally { sim._nowait = false; }
      yield "\n" + (n - bad) + " of " + n + " OK, " + bad + " failed\n";
      if (op === "ac-cycle" || op === "dc-cycle") { yield "\nWaiting 90s, then checking every server once:\n"; await wait(1500); const sub = this.ctx(ctx.job, x => ctx.err(x)); yield* CMDS["~/sctl/sctl"].call(this, ["status"].concat(a.slice(1)), null, sub); }
      ctx.code = bad ? 1 : 0; return; }
    case "bmc-reset":
      if (!(T = S(a[0])) || !needBmc(T) || refuse(T)) return; yield hr("BMC cold reset: " + who(T)) + ipmi(T, "mc reset cold") + "Sent cold reset command to MC\n"; await wait(1500); yield "Waiting for " + T.bmc + " to answer ping (max 600s)........ - up after 140s\n"; return;
    case "amc-reset":
      if (!(T = S(a[0])) || !needBmc(T) || refuse(T)) return; await wait(400); yield hr("AMC reset: " + who(T)) + rf(T, "POST", "/redfish/v1/Managers/amc0/Actions/Manager.Reset", '{"ResetType": "GracefulRestart"}') + "  Reset requested for /redfish/v1/Managers/amc0\n"; return;
    case "boot-show": case "boot-set": case "boot-bios": {
      if (!(T = S(a[0])) || !needBmc(T) || act === "boot-bios" && a[1] === "now" && refuse(T)) return; const H = simHw(sim, T.sn);
      if (act === "boot-set") { H.override = [a[1], a[2]]; yield hr("Set boot " + a[1] + " (" + a[2] + ") on " + who(T)) + rf(T, "PATCH", "/redfish/v1/Systems/system", JSON.stringify({ Boot: { BootSourceOverrideTarget: a[1], BootSourceOverrideEnabled: a[2] } })); }
      else if (act === "boot-bios") { H.override = ["BiosSetup", "Once"]; yield hr("Boot to BIOS setup: " + who(T)) + rf(T, "PATCH", "/redfish/v1/Systems/system", '{"Boot": {"BootSourceOverrideTarget": "BiosSetup", "BootSourceOverrideEnabled": "Once"}}'); }
      else yield hr("Boot options of " + who(T)) + ipmi(T, "chassis bootparam get 5") + "Boot parameter version: 1\nBoot parameter 5 is valid/unlocked\nBoot parameter data: " + (H.override[0] === "None" ? "0000000000" : "a004000000") + "\n\n";
      await wait(300);
      if (act !== "boot-bios" || true) yield rf(T, "GET", "/redfish/v1/Systems/system") + "  BootSourceOverrideTarget       " + H.override[0] + "\n  BootSourceOverrideEnabled      " + H.override[1] + "\n  BootSourceOverrideMode         UEFI\n  BootOrder                      Boot0003, Boot0001, Boot0000\n  Allowed targets                None, Pxe, Hdd, Usb, BiosSetup\n";
      if (act === "boot-bios") { if (a[1] === "now") { yield ipmi(T, "chassis power " + (H.power === "on" ? "cycle" : "on")) + "Chassis Power Control: " + (H.power === "on" ? "Cycle" : "Up/On") + "\n"; H.power = "on"; } else yield "  Takes effect at the next reboot.\n"; }
      return; }
    case "nopost": case "postcodes": {
      if (!(T = S(a[0])) || !needBmc(T)) return; const H = simHw(sim, T.sn), hang = T.sn === "ZT25A203";
      const codes = hang ? ["0x01", "0x19", "0x2B", "0x4F", "0xB0", "0xB2", "0xB2", "0xB2"] : ["0x01", "0x19", "0x2B", "0x4F", "0xB0", "0xB4", "0xE0", "0xAA"];
      const n = act === "postcodes" ? Math.min(+a[1] || 30, codes.length) : codes.length;
      const pc = () => { const hangs = cfgd ? ["0xb2", "0xb3"] : []; let s = rf(T, "GET", "/redfish/v1/Systems/system/LogServices/PostCodes/Entries") + "  Boot cycle 4: " + codes.length + " codes, showing the last " + n + "\n";
        codes.slice(-n).forEach((c, i) => (s += "  2026-12-15T10:0" + i + ":0" + i + "Z       " + c.padEnd(8) + " " + (hangs.includes(c.toLowerCase()) ? "<-- XGMI hang code" : "") + "\n")); const lc = codes[codes.length - 1];
        s += "\n" + (!cfgd ? "  Last POST code: " + lc + ".  XGMI_HANG_CODES is empty in sctl.env, so no verdict.\n" : hangs.includes(lc.toLowerCase()) ? "  VERDICT: stuck at " + lc + " = XGMI hang signature.\n" : "  VERDICT: last POST code " + lc + " is not an XGMI hang code.\n");
        return { s, hung: cfgd && hangs.includes(lc.toLowerCase()) }; };
      if (act === "postcodes") { await wait(500); const r = pc(); yield hr("POST codes of " + who(T)) + r.s; ctx.code = r.hung ? 1 : 0; return; }
      yield hr("No-POST diagnostics: " + who(T)) + "  BMC ping: up\n"; await wait(300);
      yield hr("Chassis status") + ipmi(T, "chassis status") + "System Power         : " + H.power + "\nPower Overload       : false\nMain Power Fault     : false\nLast Power Event     : command\n";
      yield hr("Redfish health / power / boot progress") + "  Health " + (hang ? "Warning" : "OK") + "\n  Power " + (H.power === "on" ? "On" : "Off") + "\n  BootProgress " + H.boot + "\n"; await wait(400);
      yield hr("Last POST codes") + pc().s; await wait(300);
      yield hr("Last 25 SEL entries") + ipmi(T, "sel elist last 25") + "   1 | 12/15/2026 | 09:58:40 | System Event #0x01 | Timestamp Clock Sync | Asserted\n" + (hang ? "   2 | 12/15/2026 | 10:04:12 | Processor CPU0_Status | IERR | Asserted\n" : "");
      yield hr("BMC errors since BMC boot") + show("ssh root@" + T.bmc + " 'journalctl --no-pager -b -p err -n 40'") + (hang ? "Dec 15 10:04:12 bmc host-monitor[812]: Host boot stalled at POST 0xB2 for 300s\n" : "-- No entries --\n");
      yield "\nRead it like this: power off -> try Power on; BootProgress stuck / same POST code -> see POST codes; SEL CPU/memory errors -> reseat/replace that part.\n"; return; }
    case "ztsa701": {
      if (!cfgd) { yield notconf("ZTSA701_ATTRS", "the BIOS attribute(s) and value(s) that ZTSA-701 requires, as JSON"); return; }
      const mode = a[0], want = { SmtMode: "Disabled", XgmiSpeed: "32G" };
      yield* each(a.slice(1), async function* (X) { if (bmcDown(X)) { yield "ERROR: no Redfish answer from " + X.bmc + " (timed out)\n"; return false; } const H = simHw(sim, X.sn);
        if (mode === "apply") { yield rf(X, "PATCH", "/redfish/v1/Systems/system/Bios/Settings", JSON.stringify({ Attributes: want })); Object.assign(H.pending, want); }
        let bad = 0; for (const k of Object.keys(want)) { const c = H.bios[k], p = H.pending[k], st = c === want[k] ? "OK" : p === want[k] ? "PENDING (applies at next reboot)" : "WRONG"; if (st === "WRONG") bad++; yield "  " + k.padEnd(36) + " want=" + want[k].padEnd(12) + " now=" + c.padEnd(12) + " " + st + "\n"; }
        return bad === 0; });
      if (mode === "apply") yield "BIOS settings apply at the next reboot of each server (Power & resets > DC cycle).\n"; return; }
    case "fw-list": {
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(500); const H = simHw(sim, T.sn);
      yield hr("Firmware of " + who(T)) + rf(T, "GET", "/redfish/v1/UpdateService/FirmwareInventory") + sctlTable(Object.entries(H.fw).map(([k, v]) => [k, k, v, "True", "OK"]), ["Id", "Name", "Version", "Updateable", "Health"]) + "\n" + ipmi(T, "mc info") + "Firmware Revision         : " + H.fw.bmc_active.split(".").slice(0, 2).join(".") + "\n"; return; }
    case "fw-update": case "rack-fw-update": {
      const rel = a[1], comp = rel.split("/")[0], rack = act === "rack-fw-update"; let list;
      if (!rack) { if (!(T = S(a[0]))) return; if (T.type === "pmc") return sctlErr(ctx, "NOTHING WAS FLASHED: " + T.sn + " is a power shelf, not a server. Use Firmware > Update PMC or Update PSUs.", 2); list = [T]; } else { list = shelves(a[0], a[2]); if (typeof list === "string") return sctlErr(ctx, list, 2); }
      const have = ["bmc/obmc-2.15.0.tar", "bios/bios-1.3.0.bin", "hpm_cpld/hpm-cpld-0x0D.jed", "lbb_cpld/lbb-cpld-0x05.jed", "amc/amc-1.0.0.tar", "pmc/pmc-1.1.bin", "psu/psu-2.0.hex"];
      if (!have.includes(rel)) return sctlErr(ctx, "Firmware image '" + rel + "' not found in /home/tech/sctl/firmware. Copy it there or fix the image list in config.json.", 2);
      const all = rack ? shelves(a[0], "all") : [], locks = (rack ? ["rack-" + a[0].toLowerCase()] : []).concat(list.map(x => x.bmc)), busy = fwBusy(sim, locks);
      if (busy) return sctlErr(ctx, "NOTHING WAS FLASHED: " + fwText(busy.name.startsWith("rack-") ? shelvesOf(a[0]) : busy.name, busy), 2);
      const above = !rack && rackBusy(T.rack); if (above) return sctlErr(ctx, "NOTHING WAS FLASHED: " + fwText(shelvesOf(T.rack), above), 2);      // the shelves give the servers their power
      for (const x of rack ? rackRows(a[0]).filter(x => x.type !== "pmc") : []) { const b = fwBusy(sim, [x.bmc]); if (b) return sctlErr(ctx, "NOTHING WAS FLASHED: these power shelves give a server its power, and " + fwText(x.sn, b), 2); }
      const names = rack ? [a[0]].concat(...list.map(x => [x.sn, x.bmc])) : [T.sn, T.bmc, T.os, T.rack || ""];
      const J = fwStart(sim, rel + (rack ? " on rack " + a[0] + ", " + list.length + " of " + all.length + " power shelves" : " on " + T.sn), names, locks, async (say, pause, J) => {
        const id = x => "shelf " + (all.findIndex(y => y.sn === x.sn) + 1) + " of " + all.length + ": slot " + x.slot + ", " + x.sn + ", BMC " + x.bmc;
        const versions = f => sctlTable(Object.entries(f).map(([k, v]) => [k, k, v, "True", "OK"]), ["Id", "Name", "Version", "Updateable", "Health"]);
        const [key, ver] = { bmc: ["bmc_active", "2.15.0"], bios: ["bios_active", "1.3.0"], hpm_cpld: ["hpm_cpld", "0x0D"], lbb_cpld: ["lbb_cpld", "0x05"], amc: ["amc", "1.0.0"], pmc: ["pmc_active", "1.1"], psu: ["psu_active", "2.0"] }[comp];
        let rc = 0, sum = "", stop = "";
        say(hr(!rack ? "Update " + comp + " on " + who(list[0]) : list.length > 1 ? "Update " + comp + " on " + list.length + " power shelves of rack " + a[0] + ", one at a time" : "Update " + comp + " through the power shelf controller " + list[0].bmc + " (rack " + a[0] + ")")
          + (list.length > 1 ? "  Each shelf must be back and answering before the next one is touched.\n" : "") + "  Image  /home/tech/sctl/firmware/" + rel + "\n  Size   " + (33554432 + rel.length * 4099) + " bytes\n  SHA256 9f2c41d0a8e7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1\n");
        if (comp === "bios" && simHw(sim, list[0].sn).power === "on") say("WARNING: host is ON - some BMCs only flash a BIOS with the host off. Do NOT switch it off now. If this update fails, switch it off first and run it again.\n");
        for (const [n, x] of list.entries()) {
          if (!stop && J.stop) { stop = "Stopped because " + J.stop + " asked for it"; rc = Math.max(rc, 1); }
          if (stop) { sum += "  " + id(x) + ": NOT touched\n"; continue; }
          if (list.length > 1) say(hr("Power shelf " + (n + 1) + " of " + list.length + ": slot " + x.slot + ", " + x.sn + ", BMC " + x.bmc));
          if (bmcDown(x)) { say("ERROR: no Redfish answer from " + x.bmc + " (timed out)\n  " + x.bmc + " does not answer: nothing was flashed on it.\n"); if (rack) sum += "  " + id(x) + ": FAILED: did not answer, not flashed\n"; else say("\nResult: " + x.sn + ", BMC " + x.bmc + ": FAILED: did not answer, not flashed\n"); rc = 3; stop = "Stopped at the first problem"; continue; }
          const H = simHw(sim, x.sn), f = rack ? (H.shelf = H.shelf || { pmc_active: "1.0", psu_active: "1.9" }) : H.fw;
          if (!rack) say(hr("Before") + versions(f) + hr("Updating"));
          say(rf(x, "GET", "/redfish/v1/UpdateService") + "[redfish] POST https://" + x.bmc + "/redfish/v1/UpdateService/update  multipart UpdateParameters={} UpdateFile=" + rel.split("/")[1] + "\n");
          for (const p of [0, 12, 35, 61, 88, 100]) { await pause(700); say("  " + new Date().toTimeString().slice(0, 8) + "  " + (p < 100 ? "Running " : "Completed ") + p + "%\n"); }
          say("   - Image " + rel.split("/")[1] + " activated\n\n  Update FINISHED\n");
          if (rack || comp === "bmc") { await pause(800); say("Waiting for " + x.bmc + " to answer ping (max 900s)...... - up after 160s\n"); }
          const was = f[key], ok = was !== ver; f[key] = ver;
          say("  Reading the versions back (this can take a few minutes) ...\n  Read back after the update:\n" + (ok ? "  " + key + ": " + was + " -> " + ver + "\n" : "  No version changed: either this image was already installed, or the update did not take effect.\n"));
          if (!ok && /^bios$|_cpld$/.test(comp)) say("  A BIOS or CPLD can keep showing the old version until the server has restarted (BIOS: DC cycle, CPLD: AC cycle).\n  Restart it when it may go down, then use Firmware > Check firmware versions.\n");
          const k = ok ? "updated and confirmed" : "NOT confirmed: the update finished, but no version changed"; if (!ok) rc = Math.max(rc, 1);
          if (rack) sum += "  " + id(x) + ": " + k + "\n"; else say(hr("After") + versions(f) + "\nResult: " + x.sn + ", BMC " + x.bmc + ": " + k + "\n");
        }
        if (rack) say("\nSummary, rack " + a[0] + ":\n" + sum + (stop && list.length > 1 ? stop + ": the shelves not touched keep their old firmware and stay powered.\n" : ""));
        return rc;
      });
      yield "This update runs on the jump host by itself. Closing the page or pressing Stop ends only this view, NOT the update.\nTo see it again: Firmware > Follow a firmware update.\n";
      yield* fwWatch(ctx, J); return; }
    case "fw-follow": {
      const want = (a[0] || "").toLowerCase(), jobs = (sim.fwJobs || []).filter(J => !want || J.names.includes(want)), run = jobs.filter(J => J.code === null);
      yield hr("Firmware updates" + (want ? " of " + a[0] : "") + ", newest first") + (jobs.length ? jobs.slice(0, 10).map(J => "  " + J.at + "  " + (J.code === null ? "RUNNING" : J.code === 0 ? "finished" : "exit " + J.code).padEnd(10) + "  " + "tech".padEnd(12) + "  " + J.what + "\n").join("") : "  none\n");
      if (!jobs.length) { if (want) ctx.code = 2; return; }
      if (run.length === 1) { yield hr("Following the running update (Stop ends only this view)"); yield* fwWatch(ctx, run[0]); return; }
      if (run.length) { yield "\n" + run.length + " updates are running. Enter the server or rack to follow one of them.\n"; return; }
      yield "\nNo update is running" + (want ? " on " + a[0] : "") + ".\n"; if (!want) return;
      yield hr("Output of the last one"); yield* fwWatch(ctx, jobs[0]); return; }
    case "rack-fw-stop": {
      const b = fwBusy(sim, ["rack-" + String(a[0]).toLowerCase()]); if (!b) return sctlErr(ctx, "No power shelf update is running on rack " + a[0] + ".", 2);
      b.J.stop = "tech"; yield "Asked the update of rack " + a[0] + " (" + b.by + ") to stop.\nThe power shelf that is being updated now is finished first; no other shelf is started after it.\nIts result: Firmware > Follow a firmware update.\n"; return; }
    case "fw-inband":
      if (!(T = S(a[0]))) return; yield hr("In-band update commands for " + who(T));
      if (!cfgd) { yield notconf("INBAND_UPDATE_CMDS", "the in-band (from the OS) update commands, ; separated"); return; }
      yield "Run these ON THE SERVER OS (" + T.os + "). Nothing is run by this button:\n\n  sudo amd-fwupd --all (example)\n" + hr("Current OS versions") + "6.8.0-45-generic\n6.4.1\n6.10.5\n"; return;
    case "cpld-dump": case "cpld-compare": {
      if (!(T = S(a[0]))) return; yield hr((act === "cpld-dump" ? "CPLD dump of " : "CPLD compare: ") + who(T));
      if (!cfgd) { yield notconf("CPLD_DUMP_CMD", "the command that dumps the CPLD registers on the BMC"); return; }
      if (!needBmc(T)) return; await wait(500); const dump = sn => "0x00: 0d 05 a1 00 ff 3c 00 00\n0x08: 11 " + (sn === "ZT25A107" ? "40" : "00") + " 00 00 7e 00 00 01\n";
      if (act === "cpld-dump") { yield show("ssh root@" + T.bmc + " 'cpldtool dump (example)'") + dump(T.sn) + "\nSaved: /home/tech/sctl-collect/" + T.sn + "/cpld/20261215-101500.txt\n"; return; }
      const other = a[1] ? sctlResolve(a[1]) : null; if (a[1] && !other) return sctlErr(ctx, "Server '" + a[1] + "' was not found in the rack scans.", 2);
      const lab = other ? other.sn : "golden", A1 = dump(T.sn), B1 = dump(other ? other.sn : "golden");
      yield show("diff -u .../" + T.sn + "/cpld/20261215-101500.txt " + (other ? ".../" + other.sn + "/cpld/20261215-101501.txt" : "/home/tech/sctl/cpld-golden.txt"));
      if (A1 === B1) yield "IDENTICAL to " + lab + "\n"; else { yield "@@ -2 +2 @@\n-" + A1.split("\n")[1] + "\n+" + B1.split("\n")[1] + "\n\nDIFFERENT from " + lab + " (lines with - / + above)\n"; ctx.code = 1; }
      return; }
    case "asiccc":
      if (!cfgd) { yield notconf("ASICCC_CMD", "how the asiccc tool is started (it may use {SN} {BMC} {OS})"); return; }
      yield* each(a, async function* (X) { yield show("/opt/asiccc/asiccc --bmc " + X.bmc + " (example)") + "asiccc: FW  bmc " + simHw(sim, X.sn).fw.bmc_active + "  bios " + simHw(sim, X.sn).fw.bios_active + "  cpld " + simHw(sim, X.sn).fw.hpm_cpld + "/" + simHw(sim, X.sn).fw.lbb_cpld + "   drivers amdgpu 6.10.5 ionic 25.1.0   " + (X.sn === "ZT25A107" ? "MISMATCH bmc" : "PASS") + "\n"; return X.sn !== "ZT25A107"; }); return;
    case "console": {
      if (!(T = S(a[0])) || !needBmc(T)) return; yield hr("Host console (serial) of " + who(T)) + show("ssh root@" + T.bmc + " 'tail -n " + a[1] + (a[2] === "follow" ? " -F " : " ") + "/var/log/obmc-console.log'");
      const hang = T.sn === "ZT25A203"; const lines = ["AMD AGESA v9 Turin PI 1.0.0.4", "Initializing XGMI links ...", hang ? "XGMI: link 3 training timeout, retrying" : "XGMI: all links trained at 32G", hang ? "XGMI: link 3 training timeout, retrying" : "Booting Linux 6.8.0-45-generic", hang ? "" : "Ubuntu 24.04.1 LTS node-" + T.sn.toLowerCase() + " ttyS0", hang ? "" : "node-" + T.sn.toLowerCase() + " login:"].filter(Boolean);
      yield lines.slice(-Math.min(+a[1] || 50, lines.length)).join("\n") + "\n"; if (a[2] !== "follow") return;
      for (let i = 0; ; i++) { await wait(1500); yield hang ? "XGMI: link 3 training timeout, retrying\n" : "[" + (1000 + i * 7) + ".2" + i % 10 + "] autorun: step " + (i + 1) + " ok\n"; } }
    case "bmc-journal":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(400);
      yield hr("BMC journal (" + a[1] + ") of " + who(T)) + show("ssh root@" + T.bmc + " '" + (a[1] === "errors" ? "journalctl --no-pager -b -p warning -n " + a[2] : a[1] === "boot" ? "journalctl --list-boots --no-pager | tail -n 5; journalctl --no-pager -b | head -n " + a[2] : "journalctl --no-pager -n " + a[2]) + "'")
        + (a[1] === "boot" ? " -1 3f2a... Mon 2026-12-14 08:01:10 UTC—Mon 2026-12-14 21:40:02 UTC\n  0 9c1e... Mon 2026-12-14 21:41:30 UTC—Tue 2026-12-15 10:15:00 UTC\nDec 14 21:41:30 bmc kernel: Booting Linux on physical CPU 0x0\n" : "")
        + "Dec 15 09:58:41 bmc phosphor-ipmi-host[611]: Host power state changed to On\nDec 15 10:02:17 bmc kernel: aspeed-i2c 1e78a400.i2c-bus: i2c bus 9 recovered\n" + (T.sn === "ZT25A203" ? "Dec 15 10:04:12 bmc host-monitor[812]: Host boot stalled at POST 0xB2 for 300s\n" : ""); return;
    case "amc-journal":
      if (!(T = S(a[0]))) return; yield hr("AMC journal of " + who(T));
      if (!cfgd) { yield notconf("AMC_JOURNAL_CMD", "how to read the AMC journal from the BMC (e.g. ssh root@<amc> journalctl --no-pager -n {N})"); return; }
      if (!needBmc(T)) return; await wait(400); yield show("ssh root@" + T.bmc + " 'ssh root@amc journalctl --no-pager -n " + a[1] + "'") + "Dec 15 09:58:45 amc amc-mgr[201]: GPU baseboard powered\nDec 15 09:58:47 amc amc-mgr[201]: 8/8 accelerators present\n" + (T.sn === "ZT25A203" ? "Dec 15 10:04:10 amc ras[233]: CPER logged: XGMI link 3 fatal\n" : ""); return;
    case "cper-get": case "cper-decode": {
      if (!(T = S(a[0])) || !needBmc(T)) return; const H = simHw(sim, T.sn), n = T.sn === "ZT25A203" ? 2 : 0, dir = "/home/tech/sctl-collect/" + T.sn + "/cper";
      const get = () => { H.cper = true; let s = rf(T, "GET", "/redfish/v1/Systems/system/LogServices"); for (let i = 1; i <= n; i++) s += "[redfish] GET https://" + T.bmc + "/redfish/v1/Systems/system/LogServices/Crashdump/Entries/" + i + "/attachment -> " + dir + "/Crashdump_" + i + ".cper\n"; return s + (n ? "\n  " + n + " CPER file(s) saved in " + dir + "\n" : "\n  No CPER error records on this BMC (nothing to download).\n"); };
      if (act === "cper-get") { await wait(600); yield hr("Download CPER files from " + who(T)) + get(); return; }
      yield hr("Decode CPER files of " + who(T)); if (!H.cper) yield "No CPER files yet - downloading first.\n" + get();
      if (!n) { yield "Nothing to decode.\n"; return; }
      for (let i = 1; i <= n; i++) { await wait(400); yield hr("Crashdump_" + i + ".cper") + show("cper-convert to-json " + dir + "/Crashdump_" + i + ".cper") + "  severity: Fatal   sections: 1   time: 2026-12-15T10:04:1" + i + "\n   - AMD Processor Specific  (Fatal)\n  full decode: " + dir + "/Crashdump_" + i + ".json\n"; }
      yield "\n" + n + " file(s) decoded into " + dir + "/*.json\n"; return; }
    case "eam-logs":
      if (!(T = S(a[0]))) return; yield hr("Collect EAM logs from " + who(T));
      if (!cfgd) { yield notconf("EAM_LOG_CMD", "the command (run on the BMC) that prints the EAM logs"); return; }
      if (!needBmc(T)) return; await wait(700); yield show("ssh root@" + T.bmc + " 'eamtool logs (example)'") + "EAM0 2026-12-15 09:58:44 power-good\nEAM1 2026-12-15 09:58:44 power-good\n\nSaved on " + sim.hostname + ": /home/tech/sctl-collect/" + T.sn + "/eam/20261215-101500.log\n"; return;
    case "ainic": case "ainic-diag": {
      if (!(T = S(a[0]))) return; await wait(500);
      const card = hr("AINIC cards in " + who(T)) + show("ssh root@" + T.os + " 'lspci -nn -d 1dd8: ; ...'") + "PCI devices:\n41:00.0 Ethernet controller [0200]: Pensando Systems DSC Ethernet Controller [1dd8:1002]\nc1:00.0 Ethernet controller [0200]: Pensando Systems DSC Ethernet Controller [1dd8:1002]\n\nLink speed/width:\n0000:41:00.0 \t\tLnkSta:\tSpeed 32GT/s, Width x16\n0000:c1:00.0 \t\tLnkSta:\tSpeed 32GT/s, Width x16\n\nNetwork ports (ionic driver):\n  enp65s0np0   up     version: 25.1.0 firmware-version: 1.110.0-a-8\n  enp193s0np0  up     version: 25.1.0 firmware-version: 1.110.0-a-8\n\n  2 AINIC PCI function(s) found\n";
      if (act === "ainic") { yield card; return; }
      yield hr("AINIC full diagnostics: " + who(T)) + card + hr("Kernel messages (ionic)") + "[   12.1] ionic 0000:41:00.0: FW: 1.110.0-a-8\n[   12.4] ionic 0000:c1:00.0: FW: 1.110.0-a-8\n";
      if (!cfgd) { yield notconf("AINIC_DIAG_CMD", "the vendor AINIC diagnostic command (run on the OS)"); return; }
      await wait(800); yield hr("Vendor diagnostics") + show("ssh root@" + T.os + " 'nicctl show card (example)'") + "card 0: Vulcano  health=OK  temp=58C  pcie=Gen5x16\ncard 1: Vulcano  health=OK  temp=60C  pcie=Gen5x16\n"; return; }
    case "i2c":
      if (!(T = S(a[0])) || !needBmc(T)) return; await wait(300);
      if (a[1] === "list") { yield hr("I2C on the BMC of " + who(T)) + show("ssh root@" + T.bmc + " 'i2cdetect -l'") + Array.from({ length: 8 }, (_, i) => "i2c-" + i + "\ti2c       \t1e78a" + (0x080 + i * 0x80).toString(16) + ".i2c-bus\tI2C adapter").join("\n") + "\n"; return; }
      yield hr("I2C on the BMC of " + who(T)) + show("ssh root@" + T.bmc + " 'i2cdetect -y " + a[1] + "'") + "     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f\n00:                         -- -- -- -- -- -- -- --\n10: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --\n20: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --\n40: -- -- -- -- -- -- -- -- 48 49 -- -- -- -- -- --\n50: 50 -- -- -- -- -- -- -- -- -- -- -- -- -- -- --\n70: -- -- -- -- -- -- -- --\n"; return;
    case "logs": {     // SERVER list|cat PATH: test log files on the server OS (the unit's logs: LAB_LOG_UNITS)
      const p = a[2] || "", mine = sim.unitLogs.get(a[0] || "");
      if (!(T = mine ? { sn: a[0], os: "10.30.0." + Number(a[0].slice(-3)) } : S(a[0]))) return;
      if (!/^\/[A-Za-z0-9._\/*+-]+$/.test(p) || p.includes("..")) return sctlErr(ctx, "'" + p + "' is not a plain absolute path (letters, digits, . _ - + / and * only).", 2);
      if (!LAB_LOG_DIRS.some(d => p.startsWith(d.replace(/\/$/, "") + "/"))) return sctlErr(ctx, "'" + p + "' is not in one of the LOG_DIRS folders (" + LAB_LOG_DIRS.join(" ") + ").", 2);
      const files = [...(mine || new Map()).entries()];
      if (a[1] === "list") {
        const name = p.split("/").pop();
        if (!name.includes("*") || p.slice(0, -name.length).includes("*")) return sctlErr(ctx, "list needs a file pattern with * in the name only, e.g. /root/logs/SN_*.log", 2);
        const re = globToRe(p, true); await wait(150);
        yield files.filter(([f]) => re.test(f)).sort((x, y) => y[1].mtime - x[1].mtime).map(([f]) => f + "\n").join(""); return;     // ls -1t: newest first
      }
      if (a[1] === "cat") {
        if (p.includes("*")) return sctlErr(ctx, "cat needs one file, not a pattern.", 2);
        const f = (mine || new Map()).get(p); await wait(150);
        if (!f) { ctx.err("cat: " + p + ": No such file or directory\n"); ctx.code = 1; return; }
        yield f.content; return;
      }
      return sctlErr(ctx, "Use: sctl logs SERVER list|cat PATH", 2);
    }
    case "autorun": case "autorun-log": case "test-route": {
      if (!(T = S(a[0]))) return;
      const v = { autorun: ["AUTORUN_CMD", "the autorun command on the server OS"], "autorun-log": null, "test-route": ["TEST_ROUTE_CMD", "the command that shows the server's test route"] }[act];
      yield hr({ autorun: "Autorun on ", "autorun-log": "Autorun log on ", "test-route": "Test route of " }[act] + who(T));
      if (v && !cfgd) { yield notconf(v[0], v[1]); return; }
      if (act === "autorun") { await wait(500); yield show("ssh root@" + T.os + " 'nohup /opt/autorun/run.sh (example) > /var/log/autorun.log 2>&1 < /dev/null & echo ...'") + "started, PID 48211, log /var/log/autorun.log\nFollow it with: Test run > Follow autorun log\n"; return; }
      if (act === "test-route") { await wait(400); yield show("mes-route " + T.sn + " (example)") + "route: L10-RACK  current: RACK-TEST (3/5)  next: OFFLINE-SCAN\n"; return; }
      yield show("ssh root@" + T.os + " 'tail -n " + a[1] + " -F /var/log/autorun.log'") + "[10:15:01] autorun start\n[10:15:03] stage 1/6 inventory: PASS\n";
      for (let i = 2; ; i++) { await wait(1800); yield "[10:" + pad2(15 + i) + ":0" + (i % 10) + "] stage " + Math.min(i, 6) + "/6 " + ["", "", "memtest", "xgmi-bw", "ainic-loopback", "nvme-fio", "stress"][Math.min(i, 6)] + ": " + (i > 6 ? "running" : "PASS") + "\n"; } }
    case "rackscan": {
      const rows = rackRows(a[0]); if (!rows.length) return sctlErr(ctx, "No rack scan for '" + a[0] + "' (looked in /home/tech/sctl/rackscans).", 2);
      yield hr("Rack scan " + a[0]) + sctlTable(rows.map(r => [r.slot, r.type, r.sn, r.bmc, r.os, r.mac]), ["slot", "type", "serial", "bmc_ip", "os_ip", "bmc_mac"]).replace(/\n-[- ]+\n/, "\n");
      const c = {}; rows.forEach(r => (c[r.type] = (c[r.type] || 0) + 1)); yield "\n" + Object.entries(c).map(([t, n]) => "  " + t + ": " + n).join("\n") + "\n"; return; }
    case "rack-trays": case "rack-nvme": case "status": case "ips-multi": case "fw-multi": case "drivers-multi": {
      let list;
      if (act === "rack-trays" || act === "rack-nvme") { const rows = rackRows(a[0]); if (!rows.length) return sctlErr(ctx, "No rack scan for " + a[0], 2); list = rows.filter(r => act === "rack-trays" ? r.type !== "pmc" : r.type === "compute").map(r => r.sn); }
      else list = sctlTargets(a);
      if (!list.length) return sctlErr(ctx, "No servers given.", 2);
      yield hr({ "rack-trays": "Node and switch trays in rack " + a[0], "rack-nvme": "NVMe drives, rack " + a[0], status: "Latest status", "ips-multi": "Server IPs", "fw-multi": "Server firmware (from Redfish FirmwareInventory)", "drivers-multi": "Server drivers" }[act]);
      if (act !== "fw-multi" && act !== "drivers-multi") yield list.length + " servers, 8 at a time\n\n";
      await wait(300 + list.length * 60);
      const rows = list.map(t => { const X = sctlResolve(t); if (!X) return [t, "NOT IN RACK SCAN"]; const H = simHw(sim, X.sn), dn = bmcDown(X);
        switch (act) {
          case "rack-trays": return [X.slot, X.type, X.sn, X.bmc, dn ? "DOWN" : "up", X.os, H.power === "on" ? "up" : "DOWN", X.type === "compute" && !dn ? H.power : "-"];
          case "rack-nvme": { const n = X.sn === "ZT25A109" ? 7 : 8; return [X.sn, X.slot, n, n + "x SAMSUNG", n === 8 ? "" : "<-- expected 8 (example)"]; }
          case "status": return dn ? [X.sn, X.rack + "/" + X.slot, X.bmc, "DOWN", "-", "-", "-", "-"] : [X.sn, X.rack + "/" + X.slot, X.bmc, "up", H.power, X.sn === "ZT25A112" ? "Critical" : X.sn === "ZT25A203" ? "Warning" : "OK", H.power === "on" ? H.boot : "None", X.sn === "ZT25A112" ? "Leak_Manifold | Critical | Asserted" : "Timestamp Clock Sync | Asserted"];
          case "ips-multi": return [X.sn, X.rack + "/" + X.slot, X.type, X.bmc, dn ? "DOWN" : "up", X.os || "-", X.os ? (H.power === "on" ? "up" : "DOWN") : "-"];
          case "fw-multi": return dn ? [X.sn, "-", "-", "-", "-", "-"] : [X.sn, H.fw.amc, H.fw.bios_active, H.fw.bmc_active, H.fw.hpm_cpld, H.fw.lbb_cpld];
          case "drivers-multi": return H.power === "on" ? [X.sn, "6.8.0-45-generic", X.sn === "ZT25A110" ? "6.10.3" : "6.10.5", "6.4.1", "25.1.0", ""] : [X.sn, "OS unreachable", "-", "-", "-", ""];
        } });
      const head = { "rack-trays": ["Slot", "Type", "Serial", "BMC", "BMC ping", "OS", "OS ping", "Power"], "rack-nvme": ["Serial", "Slot", "NVMe count", "Models", ""], status: ["Serial", "Rack/Slot", "BMC", "Ping", "Power", "Health", "Boot progress", "Last SEL entry"], "ips-multi": ["Serial", "Rack/Slot", "Type", "BMC IP", "BMC", "OS IP", "OS"], "fw-multi": ["Serial", "amc", "bios_active", "bmc_active", "hpm_cpld", "lbb_cpld"], "drivers-multi": ["Serial", "Kernel", "amdgpu", "ROCm", "ionic", "Extra"] }[act];
      if (act === "fw-multi" || act === "drivers-multi") {
        const odd = new Set(); for (let i = 1; i < head.length; i++) { const vals = rows.map(r => r[i]).filter(v => v && v !== "-"); const cnt = {}; vals.forEach(v => (cnt[v] = (cnt[v] || 0) + 1)); const top = Object.keys(cnt).sort((x, y) => cnt[y] - cnt[x])[0]; if (Object.keys(cnt).length > 1) rows.forEach((r, n) => { if (r[i] && r[i] !== "-" && r[i] !== top) odd.add(n + ":" + i); }); }
        const shown = rows.map((r, n) => r.map((c, i) => String(c ?? "") + (odd.has(n + ":" + i) ? "*" : "")));
        const w = head.map((h, i) => Math.max(h.length, ...shown.map(r => (r[i] || "").length)) + 1);
        yield head.map((h, i) => h.padEnd(w[i])).join("  ") + "\n" + shown.map(r => r.map((c, i) => c.padEnd(w[i])).join("  ").trimEnd()).join("\n") + "\n" + (odd.size ? "\n* = different from most servers\n" : "\nAll servers match.\n"); ctx.code = odd.size ? 1 : 0; return;
      }
      yield sctlTable(rows, head).replace(/\n-[- ]+\n/, "\n"); return; }
    case "rack-power": {
      const list = shelves(a[0], a[1]); if (typeof list === "string") return sctlErr(ctx, list, 2);
      const bad = a[0] === "RK25A02"; ctx.code = bad ? 1 : 0;
      for (const [n, p] of list.entries()) { await wait(600);
        yield (list.length > 1 ? hr("Power shelf " + (n + 1) + " of " + list.length + ": slot " + p.slot + "  " + p.sn) : "") + hr("Power shelf controller " + p.bmc + " (rack " + p.rack + "): PSUs") + "  PMC ping: up\n\n" + "[redfish] GET https://" + p.bmc + "/redfish/v1/Chassis\n" + sctlTable([0, 1, 2, 3, 4, 5].map(i => ["powershelf", "PSU" + i, "PS-5500", "P" + p.sn.slice(-3) + i, bad && i === 4 ? "1.01" : "1.02", "Enabled", bad && i === 4 ? "Critical" : "OK"]), ["Chassis", "PSU", "Model", "Serial", "Firmware", "State", "Health"]); }
      if (list.length > 1) yield hr("Summary") + "  " + list.length + " power shelves checked" + (bad ? ", a PSU needs attention" : ", all OK") + "\n";
      return; }
    case "rack-switches": {
      const sw = rackRows(a[0]).filter(x => x.type === "switch"); if (!sw.length) return sctlErr(ctx, "Rack " + a[0] + " has no switch trays in its rack scan.", 2);
      yield hr("Switch trays in rack " + a[0]);
      for (const X of sw) { await wait(500); yield hr("Switch tray slot " + X.slot + "  " + X.sn + "  BMC " + X.bmc + " (up)  OS " + X.os + " (up)") + "  Manufacturer   ZT Systems\n  Model          Switch Tray\n  SerialNumber   " + X.sn + "\n  BiosVersion    SW-1.4.2\n  PowerState     On\n  Health         OK\n"; } return; }
    case "arc-json": {
      const rows = rackRows(a[0]); if (!rows.length) return sctlErr(ctx, "No rack scan for '" + a[0] + "'.", 2);
      yield hr("ARC json for rack " + a[0]) + JSON.stringify({ rack_sn: a[0], created: new Date().toISOString().slice(0, 19), created_by: "tech", count: rows.length, nodes: rows.map(r => ({ slot: String(r.slot), type: r.type, serial: r.sn, bmc_ip: r.bmc, os_ip: r.os, bmc_mac: r.mac })) }, null, 2) + "\n\nSaved: /home/tech/sctl-collect/arc/" + a[0] + "_20261215-101500.json   (generic format - set ARC_JSON_CMD if ARC needs a specific layout)\n"; return; }
    case "rack-ac-cycle":
      if (!rackRows(a[0]).length) return sctlErr(ctx, "No rack scan for '" + a[0] + "'.", 2);
      yield hr("AC cycle every server in rack " + a[0] + " (one at a time, 5s apart)"); yield* CMDS["~/sctl/sctl"].call(this, ["power-multi", "ac-cycle", "rack:" + a[0]], null, ctx); return;
    case "switch-ac-cycle": {
      for (const x of a) if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(x)) return sctlErr(ctx, "'" + x + "' is not an IP address (this action takes switch tray OS IPs).", 2);
      const held = a.map(ip => SITE.find(r => r.os === ip)).filter(X => X && flashing(X, "ac-cycle")).length;
      if (held) return sctlErr(ctx, "NOTHING WAS DONE: " + held + " of " + a.length + " server(s) in the list cannot be used (see above). Fix or remove them, then run it again.", 2);
      let n = 0, bad = 0;
      for (const ip of a) { n++; yield "\n### [" + n + "/" + a.length + "] " + ip + "\n"; const X = SITE.find(r => r.os === ip); if (!X) { yield "ERROR: " + ip + " is not in any rack scan, so its BMC is unknown. Add it to the rack scan or set SWITCH_AC_CYCLE_CMD.\n"; bad++; continue; } if (X.type !== "switch") yield "WARNING: " + X.sn + " is listed as '" + X.type + "', not a switch tray.\n"; await wait(500); yield "[redfish] POST https://" + X.bmc + "/redfish/v1/Chassis/chassis/Actions/Chassis.Reset  {\"ResetType\": \"PowerCycle\"}\n  Chassis.Reset PowerCycle accepted\n"; }
      yield "\n" + (n - bad) + " of " + n + " OK, " + bad + " failed\n"; ctx.code = bad ? 1 : 0; return; }
    default: ctx.err("Unknown action '" + act + "'. Run: sctl help\n"); ctx.code = 2;
  }
};

/* ======================= Simulated backend (same interface as the real app) ======================= */
class SimBackend {
  constructor(sim, getConfig) {
    this.sim = sim; this.cfgFn = getConfig; this.state = "disconnected"; this.message = "Not connected yet."; this.secret = null;
    this.jobs = new Map(); this.audit = []; this.runs = []; this.cases = []; this.rounds = []; this.seq = 0; this.pcUser = "testlab-pc\\you"; this.everConnected = false;
    this.onChange = () => {};
    this.init();
    this._wd = setInterval(() => this.watchdog(), 700);
  }
  get cfg() { return this.cfgFn(); }
  // SSH gateway(s), like MobaXterm's Network settings > SSH gateway. A list = a chain, in travel order. Mirrors SSHManager.
  gws() { return SC.gateways(this.cfg.server || {}); }
  gwT(g) { const s = this.cfg.server || {}; return (g.username || s.username || "?") + "@" + g.host + (g.port && g.port !== 22 ? ":" + g.port : ""); }
  gwName(i) { const n = this.gws().length; return n === 1 ? "the gateway " + this.gwT(this.gws()[0]) : "gateway " + (i + 1) + " of " + n + " (" + this.gwT(this.gws()[i]) + ")"; }
  gw() { return this.gws()[0] || null; }
  get srvTarget() { const s = this.cfg.server || {}; return (s.username || "?") + "@" + (s.host || "?") + (s.port && s.port !== 22 ? ":" + s.port : ""); }
  get target() { const gs = this.gws(); return this.srvTarget + (gs.length ? " via " + gs.map(g => this.gwT(g)).join(" → ") : ""); }
  isSame(g) { return g.auth === undefined || g.auth === "same"; }
  needMsg(p, wrong) {
    const sim = this.sim.settings, shared = this.gws().map((g, i) => (this.isSame(g) ? i : -1)).filter(i => i >= 0);
    if (p.kind === "gateway") return (wrong ? "Wrong username or password for " + this.gwName(p.i) + ". Try again." : "Enter the password for " + this.gwName(p.i) + ".") + " (Test Lab gateway password: " + sim.gatewayPassword + ")";
    if (wrong && p.i !== undefined) return "Wrong username or password for " + this.gwName(p.i) + ". Try again. (Test Lab password: " + sim.password + ")";
    return (wrong ? "Wrong username or password for " + this.srvTarget + ". Try again." : "Enter the password for " + this.srvTarget + (shared.length ? " (also used for " + shared.map(i => this.gwName(i)).join(", ") + ")" : "") + ".") + " (Test Lab password: " + sim.password + ")";
  }
  init() { const s = this.cfg.server || {}; this.secret = (s.auth === "key" ? s.key_passphrase : s.password) || null; this.gwSecrets = this.gws().map(g => (g.auth === "password" ? g.password || null : null)); this.pending = null; this.state = "disconnected"; this.everConnected = false;
    const g0 = this.gws()[0], first = g0 ? (g0.auth === "password" ? (this.gwSecrets[0] ? null : { kind: "gateway", i: 0 }) : g0.auth === "key" ? null : (this.secret ? null : { kind: "server" })) : (s.auth !== "key" && !this.secret ? { kind: "server" } : null);
    if (!first) setTimeout(() => this.connect(), 10); else { this.pending = first; this.state = "need_password"; this.message = this.needMsg(first); } }
  now() { return fmtStamp(new Date()); }
  log(event, extra) { const e = Object.assign({ time: this.now(), pc_user: this.pcUser, server: this.target, event }, extra || {}); this.audit.push(e); this.onChange("audit"); }
  auditLine(e) { const p = [e.time, "pc_user=" + e.pc_user]; if (e.tech) p.push('technician="' + e.tech + '"'); p.push("server=" + e.server, e.event); if (e.label) p.push('button="' + e.label + '"'); if (e.exit !== undefined && e.exit !== "") p.push("exit=" + e.exit); if (e.duration !== undefined) p.push("time=" + e.duration.toFixed(1) + "s"); if (e.note) p.push("note=" + e.note); if (e.cmd) p.push("cmd=" + e.cmd); return p.join(" | "); }
  getConfig() { return Promise.resolve(Object.assign(SC.publicConfig(this.cfg, SC.validateConfig(this.cfg)), {})).then(c => { c.app.pc_user = this.pcUser; return c; }); }
  async getStatus() {
    const st = { state: this.state, message: this.message, target: this.target }, gs = this.gws(), p = this.pending;
    if (this.state === "need_password" && p) {
      st.prompt = p.kind === "gateway" ? { for: "gateway", target: this.gwT(gs[p.i]), kind: "password", shared: gs.some(g => this.isSame(g)), index: p.i + 1, count: gs.length }
        : { for: "server", target: this.srvTarget, kind: "password", shared: gs.some(g => this.isSame(g)) };
    }
    return st;
  }
  delay(ms) { return new Promise(r => setTimeout(r, ms)); }
  async connect(secret) {
    if (!this.gwSecrets || this.gwSecrets.length !== this.gws().length) this.gwSecrets = this.gws().map(() => null);
    if (secret !== undefined) { const p = this.pending || { kind: "server" }; if (p.kind === "gateway") this.gwSecrets[p.i] = secret || null; else this.secret = secret || null; this.pending = null; }
    const s = this.cfg.server || {}, isKey = s.auth === "key", gs = this.gws(), set = this.sim.settings;
    const ask = (p, wrong) => { this.pending = p; this.state = "need_password"; this.message = this.needMsg(p, wrong); if (wrong) this.log("LOGIN_FAILED", { note: this.message }); return this.getStatus(); };
    const err = msg => { this.state = "error"; this.message = msg; return this.getStatus(); };
    this.state = "connecting"; this.message = "Connecting to " + gs.map(g => g.host + " (gateway), then ").join("") + s.host + "…";
    // hop by hop, like the real app: each gateway is logged in to before the next password is asked
    for (let i = 0; i < gs.length; i++) {
      const g = gs[i], own = g.auth === "password", same = this.isSame(g);
      if (own && !this.gwSecrets[i]) return ask({ kind: "gateway", i });
      if (same && !isKey && !this.secret) return ask({ kind: "server" });
      await this.delay(set.latency);
      if (i === 0 && (set.networkDown || set.gatewayDown)) return err("Can't reach " + (gs.length === 1 ? "the gateway " : "gateway 1 of " + gs.length + " at ") + g.host + ":" + (g.port || 22) + " (timed out). Retrying automatically.");
      const ok = g.auth === "key" || (own ? this.gwSecrets[i] === set.gatewayPassword : isKey || this.secret === set.password);
      if (set.rejectLogins || !ok) { if (own) { this.gwSecrets[i] = null; return ask({ kind: "gateway", i }, true); } this.secret = null; return ask({ kind: "server", i }, true); }
      if (i === gs.length - 1 && set.gatewayNoRoute) { const nm = this.gwName(i); return err(nm[0].toUpperCase() + nm.slice(1) + " is up, but it could not open a connection to " + s.host + ":" + (s.port || 22) + " (Connect failed). Check that address in config.json, and that the gateway allows forwarding (AllowTcpForwarding). Retrying automatically."); }
    }
    if (!gs.length && set.networkDown) return err("Can't reach " + s.host + ":" + (s.port || 22) + " (timed out). Retrying automatically.");
    if (!isKey && !this.secret) return ask({ kind: "server" });
    await this.delay(set.latency);
    if (set.rejectLogins || (!isKey && this.secret !== set.password)) { this.secret = null; this.pending = { kind: "server" }; this.state = "need_password"; this.message = "Wrong username or password for " + this.srvTarget + ". Try again."; this.log("LOGIN_FAILED", { note: this.message }); return this.getStatus(); }
    this.state = "connected"; this.message = "Connected to " + s.host + (gs.length ? " via " + gs.map(g => g.host).join(" → ") : "") + " (simulated)";
    this.log(this.everConnected ? "RECONNECT" : "CONNECT"); this.everConnected = true; this.nextTry = 0;
    return this.getStatus();
  }
  async reconnect() { return this.connect(); }
  drop() {
    if (this.state !== "connected") return;
    this.state = "reconnecting"; this.message = "Connection lost. Reconnecting…";
    this.jobs.forEach(j => this.abort(j, "connlost"));
    this.nextTry = Date.now() + 1200 / (this.sim.settings.speed || 1);
  }
  watchdog() {
    if (!this.everConnected || this.state === "connected" || this.state === "connecting" || this.state === "need_password") return;
    if (Date.now() < (this.nextTry || 0)) return;
    this.nextTry = Date.now() + 2500 / (this.sim.settings.speed || 1);
    this.connect();
  }
  abort(job, why) { if (job.aborted) return; job.aborted = true; job.abortReason = why; if (why === "user" || why === "timeout") job.emit("^C\n"); }
  async stop(jobId) { const j = this.jobs.get(jobId); if (j) this.abort(j, "user"); return { ok: !!j }; }
  findButton(id) { return SC.findRunnable(this.cfg, id); }
  addHistory(r) { r.id = ++this.seq; r.pc_user = this.pcUser; r.server = this.target; this.runs.push(r); this.onChange("history"); return r; }
  async run(id, values, onData, technician) {
    const btn = this.findButton(id), errs = SC.validateConfig(this.cfg);
    if (!btn || errs.length) throw new Error("Unknown button (or the config has errors).");
    const techs = ((this.cfg.app || {}).technicians || []);
    let tech = String(technician || "").trim();
    if (techs.length && !techs.includes(tech)) throw new Error("Please pick your name first (top right: Technician).");
    if (!techs.length) tech = this.pcUser;
    values = values && typeof values === "object" ? values : {};
    const shown = {}; btn.inputs.forEach(i => { const lb = i.label || i.name; if (i.type === "list") { shown[lb] = SC.splitList(values[i.name]).join(", ").slice(0, 1000); return; } const v = String(values[i.name] ?? "").slice(0, 200); const o = i.options.find(o => o.value === v); shown[lb] = o ? o.label : v; });
    const chk = SC.validateValues(btn, values);
    if (!chk.ok) {
      const msgs = chk.errors.map(e => e.msg);
      this.log("REJECTED", { tech, label: btn.label, note: msgs.join("; ") + " | input=" + JSON.stringify(values).slice(0, 300) });
      this.addHistory({ started: this.now(), finished: this.now(), technician: tech, button: btn.label, inputs: shown, command: "", exit_code: null, duration: null, status: "rejected", output: "Blocked, nothing was sent:\n" + msgs.join("\n") });
      throw new Error(msgs.join(" "));
    }
    const cmd = SC.build(btn, chk.values), started = this.now();
    if (this.state !== "connected") {
      if (this.secret || (this.cfg.server || {}).auth === "key") await this.connect();
      if (this.state !== "connected") {
        this.log("FAILED", { tech, label: btn.label, cmd, note: this.message });
        this.addHistory({ started, finished: this.now(), technician: tech, button: btn.label, inputs: shown, command: cmd, exit_code: null, duration: null, status: "error", output: this.message });
        const e = new Error(this.message); e.state = this.state; throw e;
      }
    }
    const timeout = btn.timeout !== undefined ? btn.timeout : ((this.cfg.app || {}).default_timeout ?? 300);
    return this.execStream(btn.label, cmd, shown, tech, timeout, onData, null, started);
  }
  execStream(label, cmd, shown, tech, timeout, onData, after, started) {
    started = started || this.now();
    const jobId = "job" + Math.random().toString(36).slice(2);
    let out = "";
    const job = { id: jobId, aborted: false, emit: t => { out += t; onData(t); } };
    this.jobs.set(jobId, job);
    const sim = this.sim, t0 = Date.now();
    const done = (async () => {
      await this.delay(sim.settings.latency);
      let timer = null; if (timeout) timer = setTimeout(() => this.abort(job, "timeout"), timeout * 1000);
      let code, error;
      try { code = await sim.execute(cmd, job.emit, job); }
      catch (e) { error = "Simulator error: " + e.message; }
      clearTimeout(timer); this.jobs.delete(jobId);
      const duration = (Date.now() - t0) / 1000;
      const res = { exit: code === undefined ? null : code, duration, stopped: !!job.aborted && job.abortReason !== "connlost", timed_out: job.abortReason === "timeout" };
      res.goes_on = res.stopped && /This update runs on the jump host by itself|Following the running update/.test(out);
      if (job.abortReason === "connlost") { res.exit = null; res.error = "Connection lost while the command was running"; }
      if (error) res.error = error;
      if (after) { const before = out; Object.assign(res, (await after(res, before, job.emit, job)) || {}); }
      const status = res.goes_on ? "view" : res.timed_out ? "timeout" : res.stopped ? "stopped" : res.error ? "error" : res.exit === 0 ? "ok" : "failed";
      this.log(res.goes_on ? "VIEW_ENDED" : res.stopped ? "STOPPED" : "RUN", { tech, label, cmd, exit: res.exit === null ? "" : res.exit, duration, note: res.goes_on ? "view ended by " + job.abortReason + ", the firmware update goes on" : res.stopped ? "stopped by " + job.abortReason : res.error || "" });
      this.addHistory({ started, finished: this.now(), technician: tech, button: label, inputs: shown, command: cmd, exit_code: res.exit, duration: Math.round(duration * 100) / 100, status, output: out });
      return res;
    })();
    return { jobId, done };
  }
  async ensureConnected() {
    if (this.state !== "connected" && (this.secret || (this.cfg.server || {}).auth === "key")) await this.connect();
    if (this.state !== "connected") { const e = new Error(this.message); e.state = this.state; throw e; }
  }
  async runSync(cmd, timeout) {
    await this.ensureConnected();
    let out = ""; const job = { aborted: false, emit: t => (out += t) };
    const timer = setTimeout(() => { job.aborted = true; job.abortReason = "timeout"; }, (timeout || 60) * 1000);
    await this.delay(this.sim.settings.latency);
    let code; try { code = await this.sim.execute(cmd, job.emit, job); } catch (e) { out += e.message; code = null; }
    clearTimeout(timer);
    return { code: job.aborted ? null : code, out };
  }

  /* ---------- guided troubleshooting (mirrors server_console.py) ---------- */
  get tcfg() { const t = this.cfg.troubleshooting; return t && typeof t === "object" ? t : {}; }
  tsTests() { return (this.tcfg.tests || []).filter(x => x && typeof x === "object"); }
  tsTest(id) { return this.tsTests().find(t => t.id === id) || null; }
  tsTarget(test, v) {     // a unit from the list, or typed / scanned when the test has a "pattern" (ts_target)
    const tg = test.target || {}, o = SC.normOptions(tg.options).find(x => x.value === v); if (o) return o;
    if (typeof tg.pattern === "string" && tg.pattern && /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(v || "")) { try { if (SC.pyFull(tg.pattern).test(v)) return { value: v, label: v }; } catch (e) {} }
    return null;
  }
  tsFill(text, target) { return text.split("{target}").join(target.value); }
  tsMax() { const m = this.tcfg.max_rounds; return Number.isInteger(m) && m >= 0 ? m : 3; }
  tsFeedback() { return Object.assign({ required: true, min_length: 10, max_length: 2000, prompt: "What did you do and what did you notice? (e.g. which DIMM you reseated, anything that looked wrong)" }, this.tcfg.feedback && typeof this.tcfg.feedback === "object" ? this.tcfg.feedback : {}); }
  tsLabels(ids, kind) { const m = {}; SC.tsActions(this.tcfg)[kind].forEach(a => (m[a.id] = a.label)); return ids.map(i => m[i] || i); }
  async troubleConfig() {
    return { tests: this.tsTests().filter(x => x.target && typeof x.target === "object" && !Array.isArray(x.target)).map(x => ({ id: x.id, label: x.label, description: x.description || "", target_label: x.target.label || "Unit", targets: SC.normOptions(x.target.options),
        target_pattern: x.target.pattern || "", target_hint: x.target.hint || "", reads_log_file: !!(x.log_find && typeof x.log_find === "object" && !Array.isArray(x.log_find)) })),
      actions: SC.tsActions(this.tcfg), feedback: this.tsFeedback(), max_rounds: this.tsMax(),
      outcomes: { same: "Option 1 - Same fail log, no improvement", different: "Option 2 - Different log, partial improvement", resolved: "Option 3 - Failure mode resolved" },
      engineers: (this.tcfg.engineers || []).map(String), failure_rules: this.tcfg.failure_rules || [] };
  }
  tsActive(testId, target) { return this.cases.filter(c => c.test_id === testId && c.target === target && (c.status === "open" || c.status === "escalated")).pop() || null; }
  tsView(test, target, c) {
    const v = { test: test.id, target: target.value, target_label: target.label, max_rounds: this.tsMax() };
    if (!c) { const last = this.cases.filter(x => x.test_id === test.id && x.target === target.value).pop(); return Object.assign(v, { status: "none", can_test: true, lock_reason: "", last: last ? { id: last.id, status: last.status, round: last.round } : null, rounds: [], fail_log: "" }); }
    const rounds = this.rounds.filter(r => r.case_id === c.id).map(r => ({ round: r.round, technician: r.technician, time: r.finished, software: this.tsLabels(r.software, "software"), hardware: this.tsLabels(r.hardware, "hardware"), feedback: r.feedback, outcome: r.outcome, gone: r.gone, new: r.new }));
    return Object.assign(v, { case_id: c.id, status: c.status, round: c.round, opened: c.opened, opened_by: c.opened_by, fail_log: c.current_log, first_log: c.first_log, rounds,
      can_test: c.status === "open", lock_reason: c.status === "escalated" ? "Escalated to an engineer after " + rounds.length + " rounds without a fix. Only an engineer can close this case." : "",
      report: this.tsReportPublic(c.current_log), log_file: (c.current_file || "").split("/").pop() });
  }
  tsArgs(test, target) { const t = this.tsTest(test); if (!t) throw new Error("Unknown test."); const g = this.tsTarget(t, String(target)); if (!g) throw new Error("Please pick one of the listed units."); return [t, g]; }
  tsTech(tech) { const techs = (this.cfg.app || {}).technicians || []; tech = String(tech || "").trim(); if (techs.length && !techs.includes(tech)) throw new Error("Please pick your name first (top right: Technician)."); return techs.length ? tech : this.pcUser; }
  tsCheckRound(d) {
    const acts = SC.tsActions(this.tcfg), fb = this.tsFeedback(), errs = [], picked = {};
    ["software", "hardware"].forEach(k => { const raw = Array.isArray(d[k]) ? d[k].map(String) : [], valid = new Set(acts[k].map(a => a.id)); const bad = raw.filter(x => !valid.has(x)); if (bad.length) errs.push("Unknown " + k + " action: " + bad.join(", ") + "."); picked[k] = acts[k].map(a => a.id).filter(i => raw.includes(i)); });
    if (!picked.software.length && !picked.hardware.length) errs.push("Tick at least one action you did (software or hardware).");
    const text = String(d.feedback || "").replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "").trim(), min = Math.max(1, fb.min_length);
    if (fb.required && text.length < min) errs.push("Write your feedback first (at least " + min + " characters).");
    if (text.length > fb.max_length) errs.push("Feedback is too long (max " + fb.max_length + " characters).");
    return { software: picked.software, hardware: picked.hardware, feedback: text, errs };
  }
  async troubleCase(test, target) { const [t, g] = this.tsArgs(test, target); return this.tsView(t, g, this.tsActive(t.id, g.value)); }
  async troubleCases() { const c = this.cases.slice().reverse(); c.sort((a, b) => ((a.status === "open" || a.status === "escalated") ? 0 : 1) - ((b.status === "open" || b.status === "escalated") ? 0 : 1)); return { cases: c.map(({ first_log, current_log, current_file, ...x }) => x), max_rounds: this.tsMax() }; }
  // The log files of this unit, newest first: by the time in their names, else in the order the list command printed (ts_log_files)
  async tsLogFiles(t, g) {
    const lf = t.log_find, r = await this.runSync(this.tsFill(lf.list, g), lf.timeout !== undefined ? lf.timeout : 60);
    if (r.code === null) throw new Error("listing the logs did not finish");
    const paths = SC.clean(r.out).split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/).map(p => p.trim()).filter(p => /^[A-Za-z0-9._\/~+-]+$/.test(p) && !p.endsWith("/")), order = new Map();
    paths.forEach((p, n) => order.set(p, n));
    const stamp = p => { const m = SC.LOG_NAME_TIME_RE.exec(p.split("/").pop()); return m ? m.slice(1).join("") : ""; };
    return { files: [...new Set(paths)].sort((a, b) => (stamp(a) !== stamp(b) ? (stamp(a) < stamp(b) ? 1 : -1) : order.get(a) - order.get(b))), code: r.code, out: r.out };
  }
  tsReadLogFile(t, g, path) { const lf = t.log_find; return this.runSync(this.tsFill(lf.read === undefined ? "cat {file}" : lf.read, g).split("{file}").join(SC.quote(path)), lf.timeout !== undefined ? lf.timeout : 60); }
  // What the page shows about a log: read with the log formats of the config, like ts_report_public
  tsReportPublic(log) {
    const rep = log ? SC.tsReport(log, this.tcfg) : null; if (!rep) return null;
    const o = {}; ["failed", "parts", "errors", "total", "verdict", "scan_notes", "format", "format_label", "where"].forEach(k => (o[k] = rep[k] === undefined ? null : rep[k])); return o;
  }
  tsSummary(rep, most) {     // the report as text, for the output (ts_summary)
    most = most || 20; if (!rep.failed.length && !rep.parts.length) return "";
    let out = "\n===== " + (rep.total ? rep.total[2] : rep.failed.length) + (rep.total ? " of " + rep.total[0] : "") + " checks failed =====\n";
    rep.failed.slice(0, most).forEach(x => { out += "  x " + x.check + "\n" + (x.expected ? "      found: " + x.found + "   expected: " + x.expected.split("|").join(" or ") + "\n" : ""); });
    if (rep.failed.length > most) out += "  ... and " + (rep.failed.length - most) + " more\n";
    return out + rep.parts.map(x => "  x " + x + ": FAIL\n").join("");
  }
  async troubleTest(test, target, onData, technician, draft) {
    const [t, g] = this.tsArgs(test, target), tech = this.tsTech(technician);
    const c0 = this.tsActive(t.id, g.value), view = this.tsView(t, g, c0);
    if (!view.can_test) { this.log("CASE_LOCKED", { tech, label: t.label, note: g.value + ": " + view.lock_reason }); throw new Error("Test is locked. " + view.lock_reason); }
    let rnd = { software: [], hardware: [], feedback: "" }; const shown = {}; shown[(t.target || {}).label || "Unit"] = g.label;
    if (c0) { rnd = this.tsCheckRound(draft || {}); if (rnd.errs.length) throw new Error(rnd.errs.join(" ")); Object.assign(shown, { Round: String(c0.round), "Software actions": this.tsLabels(rnd.software, "software").join("; ") || "-", "Hardware actions": this.tsLabels(rnd.hardware, "hardware").join("; ") || "-", Feedback: rnd.feedback }); }
    await this.ensureConnected();
    this.sim.applyFault(g.value);
    const lf = t.log_find && typeof t.log_find === "object" && !Array.isArray(t.log_find) ? t.log_find : null, newFile = !!lf && (lf.new_file === undefined || !!lf.new_file);
    let beforeFile = null;
    if (newFile) { try { beforeFile = (await this.tsLogFiles(t, g)).files[0] || ""; } catch (e) { beforeFile = null; } }    // the log read after the test must be another one
    if (lf) this.sim.stationTest(lf.list, g.value, newFile);
    const started = this.now(), cmd = this.tsFill(t.test_command, g), OUT = (await this.troubleConfig()).outcomes;
    const after = async (res, output, emit, job) => {
      const no = (why, err) => { emit("\n[" + why + " Nothing was recorded. Your ticks and feedback are kept.]\n"); return err ? { error: err } : {}; };
      const stopped = () => !!(job && job.aborted);
      if (res.stopped || res.error || res.exit === null) return no("The test did not finish.");
      if (res.exit === 126 || res.exit === 127) return no("The test did not start: the server did not find the test command, or this login may not run it (exit code " + res.exit + ").", "The test did not start, so nothing was recorded");
      const interrupted = (why, note) => { emit("\n[" + why + " Nothing was recorded. Your ticks and feedback are kept.]\n"); this.log("CASE_INTERRUPTED", { tech, label: t.label, note }); return { error: "The test did not finish, so nothing was recorded", interrupted: true }; };
      // store the result (mirrors record() in server_console.py)
      const record = (passed, log, path) => {
        const c = this.tsActive(t.id, g.value);
        if (!c) {
          if (passed) { emit("\n[PASSED]\n"); return { passed: true, case: this.tsView(t, g, null) }; }
          const nc = { id: this.cases.length + 1, test_id: t.id, test_label: t.label, target: g.value, target_label: g.label, status: "open", round: 1, opened: this.now(), opened_by: tech, closed: null, closed_by: null, first_log: SC.tsTrim(this.tcfg, log), current_log: SC.tsTrim(this.tcfg, log), current_file: path || "" };
          this.cases.push(nc); this.log("CASE_OPENED", { tech, label: t.label, note: "case #" + nc.id + " " + g.value });
          emit("\n[FAILED - case #" + nc.id + " opened. Tick the actions you take, write your feedback, then run the test again.]\n");
          return { passed: false, case: this.tsView(t, g, nc) };
        }
        const k = SC.tsClassify(this.tcfg, passed, c.current_log, log);
        this.rounds.push({ case_id: c.id, round: c.round, technician: tech, started, finished: this.now(), software: rnd.software, hardware: rnd.hardware, feedback: rnd.feedback, outcome: k.outcome, gone: k.gone, new: k.new, before_log: c.current_log, after_log: SC.tsTrim(this.tcfg, log), log_file: path || "" });
        this.log("CASE_ROUND", { tech, label: t.label, note: "case #" + c.id + " round " + c.round + ": " + k.outcome });
        emit("\n[Round " + c.round + ": " + OUT[k.outcome] + "]\n");
        if (k.outcome === "different") { k.gone.slice(0, 8).forEach(x => emit("  gone: " + x + "\n")); k.new.slice(0, 8).forEach(x => emit("  new:  " + x + "\n")); if (k.new.length && !k.gone.length) emit("  CAREFUL: nothing was fixed, and there are new failures.\n"); }
        if (k.outcome === "resolved") { c.status = "resolved"; c.closed = this.now(); c.closed_by = tech; emit("[Case #" + c.id + " resolved in round " + c.round + ".]\n"); }
        else if (this.tsMax() && c.round >= this.tsMax()) { c.status = "escalated"; c.current_log = SC.tsTrim(this.tcfg, log); c.current_file = path || ""; this.log("CASE_ESCALATED", { tech, label: t.label, note: "case #" + c.id + " after " + c.round + " rounds" }); emit("[Not fixed after " + c.round + " rounds. Case #" + c.id + " is escalated: STOP and call an engineer.]\n"); }
        else { c.round++; c.current_log = SC.tsTrim(this.tcfg, log); c.current_file = path || ""; emit("[Round " + c.round + ": this new log is now the fail log. Tick what you do next and add feedback.]\n"); }
        return { passed, outcome: k.outcome, case: this.tsView(t, g, this.tsActive(t.id, g.value)) };
      };
      if (lf) {         // log_find: the newest log file of the unit decides (after_log_file in server_console.py)
        emit("\n----- newest log of " + g.label + " -----\n");
        let lst; try { lst = await this.tsLogFiles(t, g); } catch (e) { return no("Could not list the logs (" + e.message + ").", "The logs could not be listed, so nothing was recorded"); }
        if (stopped()) return no("Stopped.");
        if (!lst.files.length) { emit([...SC.clean(lst.out)].slice(-1500).join("")); return no("No log file was found for " + g.label + ".", "No log file was found, so nothing was recorded"); }
        const path = lst.files[0], base = path.split("/").pop();
        if (beforeFile !== null && path === beforeFile) return no("The test did not write a new log: the newest is still " + base + ".", "The test did not write a new log, so nothing was recorded");
        if (c0 && c0.current_file && path === c0.current_file) return no(base + " is the log already scored in the last round: there is no new run to score.", "There is no new log, so nothing was recorded");
        emit(base + "\n");
        let r; try { r = await this.tsReadLogFile(t, g, path); } catch (e) { r = { code: null, out: e.message }; }
        if (r.code === null || r.code !== 0 && !r.out.trim()) return no("Could not read " + base + " (" + (r.code === null ? "it took too long" : "exit code " + r.code) + ").", "The log could not be read, so nothing was recorded");
        const log = r.out; emit(log.endsWith("\n") ? log : log + "\n");
        if (stopped()) return no("Stopped while the log was being read.");
        const rep = SC.tsReport(log, this.tcfg), named = SC.LOG_NAME_RESULT_RE.exec(base), where = rep && rep.where || "";
        let verdict;
        if (lf.result_in_name) {     // PASS/FAIL in the name; a name without it = the run was interrupted
          verdict = named ? named[1].toUpperCase() : null;
          if (verdict && rep && rep.verdict && rep.verdict !== verdict) {
            emit("\n[CAREFUL: the file name says " + verdict + ", but the log says " + rep.verdict + ". Counted as FAIL.]\n");
            this.log("LOG_DISAGREES", { tech, label: t.label, note: base + ": name " + verdict + ", log " + rep.verdict }); verdict = "FAIL";
          }
        } else if (rep && rep.format) verdict = rep.verdict;
        else {
          verdict = named ? named[1].toUpperCase() : (rep || {}).verdict;
          if (verdict === null || verdict === undefined) return no("No result could be read from " + base + ": no log format in config.json (troubleshooting.log_formats) knows this kind of log, and its name has no PASS or FAIL.", "The result could not be read, so nothing was recorded");
        }
        if (verdict === null) return interrupted(base + " has no final result" + (where ? " (last step: " + where + ")" : "") + ": the test did not finish (interrupted), so this run is not scored. Run it again.", g.value + " " + base);
        const passed = verdict === "PASS";
        if (rep && !passed) emit(this.tsSummary(rep));
        if (stopped()) return no("Stopped.");
        return record(passed, log, path);
      }
      // mirrors after() in server_console.py: the log has the last word, and nothing is recorded when it can't be trusted
      const failed = r => !!(r && (r.verdict === "FAIL" || r.failed.length || r.parts.length || (r.total && r.total[2])));
      let passed = res.exit === 0, log = "";
      if (t.log_command) {
        emit(passed ? "\n----- log -----\n" : c0 ? "\n----- new log -----\n" : "\n----- fail log -----\n");
        let r; try { r = await this.runSync(this.tsFill(t.log_command, g), 60); } catch (e) { return no("Could not read the log (" + e.message + ").", "The log could not be read, so nothing was recorded"); }
        log = r.out; emit(log.endsWith("\n") || !log ? log : log + "\n");
        if (r.code === null) return no("Could not read the log (the connection dropped or it took too long).", "The log could not be read, so nothing was recorded");
        if (r.code && !SC.tsReport(log, this.tcfg)) { if (passed || SC.tsReport(output, this.tcfg)) { emit("\n[There is no log to read (exit code " + r.code + "), so the output of the test itself counts.]\n"); log = ""; } else return no("Could not read the log (exit code " + r.code + ").", "The log could not be read, so nothing was recorded"); }
        if (c0 && log && /\d\d:\d\d:\d\d/.test(log) && SC.tsTrim(this.tcfg, log) === c0.current_log) return no("This is exactly the log of the last run, with the same times: the test did not write a new one.", "The test did not write a new log, so nothing was recorded");
      }
      let rep = SC.tsReport(log || output, this.tcfg);
      if (rep && rep.interrupted) return interrupted("The log stops before its final result" + (rep.where ? " (last step: " + rep.where + ")" : "") + ": the test did not finish, so this run is not scored. Run it again.", g.value);   // a crash, a hang, Stop
      if (passed && failed(SC.tsReport(output, this.tcfg))) { passed = false; log = output; rep = SC.tsReport(output, this.tcfg); emit("\n[The command ended normally, but its output says FAIL. Counted as failed.]\n"); }
      else if (passed && failed(rep)) return no("The test command says it passed, but the log says FAIL. Check that the log command reads the log of this run (" + String(t.log_command || "").slice(0, 120) + ").", "The test and its log disagree, so nothing was recorded");
      else if (passed && log && rep && rep.verdict === null && !rep.total) return no("The command ended normally, but its log stops before the final result.", "The log has no final result, so nothing was recorded");
      log = log || output;
      if (rep && !passed) emit(this.tsSummary(rep));
      return record(passed, log, "");
    };
    return this.execStream("Troubleshoot: " + t.label, cmd, shown, tech, t.timeout ?? ((this.cfg.app || {}).default_timeout ?? 300), onData, after, started);
  }
  async troubleClose(test, target, technician, id) {
    const tech = this.tsTech(technician), c = id === undefined ? this.tsActive(test, target) : this.cases.find(x => x.id === id && (x.status === "open" || x.status === "escalated"));
    if (!c) throw new Error("This case is not open any more.");
    const engs = (this.tcfg.engineers || []).map(String); if (engs.length && !engs.includes(tech)) throw new Error("Only an engineer can close this case (" + engs.join(", ") + ").");
    const was = c.status; c.status = "closed"; c.closed = this.now(); c.closed_by = tech; this.log("CASE_CLOSED", { tech, label: c.test_label, note: "case #" + c.id + " on " + c.target + ", was " + was });
    const t = this.tsTest(test), g = t && this.tsTarget(t, String(target)); return g ? this.tsView(t, g, null) : null;
  }
  troubleCsvText() {
    const esc = v => { v = v === null || v === undefined ? "" : String(v); return /[",\n\r]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
    const OUT = { same: "Option 1 - Same fail log, no improvement", different: "Option 2 - Different log, partial improvement", resolved: "Option 3 - Failure mode resolved" };
    const rows = [["Case", "Test", "Unit", "Case status", "Case opened", "Opened by", "Round", "Technician", "Finished", "Software actions", "Hardware actions", "Feedback", "Outcome", "Failure lines gone", "Failure lines new", "Fail log before", "New log"]];
    this.cases.slice().reverse().forEach(c => this.rounds.filter(r => r.case_id === c.id).forEach(r => rows.push([c.id, c.test_label, c.target_label, c.status, c.opened, c.opened_by, r.round, r.technician, r.finished, this.tsLabels(r.software, "software").join("; "), this.tsLabels(r.hardware, "hardware").join("; "), r.feedback, OUT[r.outcome], r.gone.join(" | "), r.new.join(" | "), (r.before_log || "").slice(-16000), (r.after_log || "").slice(-16000)])));
    return "﻿" + rows.map(r => r.map(esc).join(",")).join("\r\n") + "\r\n";
  }
  troubleCsv() { download("troubleshooting_rounds_testlab.csv", this.troubleCsvText(), "text/csv"); }
  filterHistory(f) {
    f = f || {}; const q = (f.q || "").toLowerCase();
    return this.runs.filter(r => (!f.technician || r.technician === f.technician) && (!f.button || r.button === f.button) && (!f.status || r.status === f.status)
      && (!f.from || r.started >= f.from) && (!f.to || r.started.slice(0, 10) <= f.to)
      && (!q || (r.output + " " + JSON.stringify(r.inputs) + " " + r.command).toLowerCase().includes(q))).slice().reverse();
  }
  async history(f) {
    const all = this.filterHistory(f), uniq = a => [...new Set(a)].sort();
    return { runs: all.slice(0, 500).map(r => { const { output, ...rest } = r; return rest; }), total: all.length, technicians: uniq(this.runs.map(r => r.technician).filter(Boolean)), buttons: uniq(this.runs.map(r => r.button)) };
  }
  async historyRun(id) { return Object.assign({}, this.runs.find(r => r.id === +id)); }
  csv(f) {
    const esc = v => { v = v === null || v === undefined ? "" : String(v); return /[",\n\r]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
    const rows = [["Run", "Started", "Finished", "Technician", "PC user", "Server", "Button", "Inputs", "Command", "Exit code", "Seconds", "Result", "Output"]];
    this.filterHistory(f).forEach(r => rows.push([r.id, r.started, r.finished, r.technician, r.pc_user, r.server, r.button, Object.entries(r.inputs).map(([k, v]) => k + "=" + v).join(", "), r.command, r.exit_code, r.duration, r.status, r.output.length > 32000 ? r.output.slice(0, 32000) + "\n[... cut for Excel; full output is in History ...]" : r.output]));
    return "﻿" + rows.map(r => r.map(esc).join(",")).join("\r\n") + "\r\n";
  }
  exportCsv(f) { download("server_console_history_testlab.csv", this.csv(f), "text/csv"); }
}
function download(name, text, type) { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: type || "text/plain" })); a.download = name; document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500); }
