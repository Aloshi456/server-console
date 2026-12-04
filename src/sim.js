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

class SimServer {
  constructor() {
    this.settings = { latency: 120, password: "test123", rejectLogins: false, networkDown: false, speed: 1, faults: { rack03: 1, rack05: 2, rack06: 99 }, offline: [] };
    this.hostname = "testserver01"; this.user = "tech";
    this.reset();
  }
  reset() {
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
    this.fs = fs; this.rnd = rnd; this.bootTime = now - (12 * 86400 + 3 * 3600 + 41 * 60) * 1000;
  }
  // Troubleshooting demo: a unit with faults[unit] = N fails its next N tests (99 = always).
  applyFault(unit) {
    const path = "/exports/" + unit + "/results/summary.txt"; if (!this.fs.has(path)) return;
    const n = this.settings.faults[unit] || 0;
    if (n > 0) {
      this.writeFile(null, path, "rack " + unit + "\nresult: FAIL\n");
      this.appendFile("/exports/" + unit + "/logs/test.log", fmtStamp(new Date()) + " ERROR " + unit + " memtest FAIL: DIMM_A2 uncorrectable ECC error count=" + (3 + Math.floor(this.rnd() * 40)) + "\n");
      if (n < 99) this.settings.faults[unit] = n - 1;
    } else this.writeFile(null, path, "rack " + unit + "\nresult: PASS\n");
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

/* ======================= Simulated backend (same interface as the real app) ======================= */
class SimBackend {
  constructor(sim, getConfig) {
    this.sim = sim; this.cfgFn = getConfig; this.state = "disconnected"; this.message = "Not connected yet."; this.secret = null;
    this.jobs = new Map(); this.audit = []; this.runs = []; this.cases = []; this.caseEvents = []; this.seq = 0; this.pcUser = "testlab-pc\\you"; this.everConnected = false;
    this.onChange = () => {};
    this.init();
    this._wd = setInterval(() => this.watchdog(), 700);
  }
  get cfg() { return this.cfgFn(); }
  get target() { const s = this.cfg.server || {}; return (s.username || "?") + "@" + (s.host || "?") + (s.port && s.port !== 22 ? ":" + s.port : ""); }
  init() { const s = this.cfg.server || {}; this.secret = (s.auth === "key" ? s.key_passphrase : s.password) || null; this.state = "disconnected"; this.everConnected = false; if (this.secret || s.auth === "key") setTimeout(() => this.connect(), 10); else { this.state = "need_password"; this.message = "Enter the password for " + this.target + ". (Test Lab password: " + this.sim.settings.password + ")"; } }
  now() { return fmtStamp(new Date()); }
  log(event, extra) { const e = Object.assign({ time: this.now(), pc_user: this.pcUser, server: this.target, event }, extra || {}); this.audit.push(e); this.onChange("audit"); }
  auditLine(e) { const p = [e.time, "pc_user=" + e.pc_user]; if (e.tech) p.push('technician="' + e.tech + '"'); p.push("server=" + e.server, e.event); if (e.label) p.push('button="' + e.label + '"'); if (e.exit !== undefined && e.exit !== "") p.push("exit=" + e.exit); if (e.duration !== undefined) p.push("time=" + e.duration.toFixed(1) + "s"); if (e.note) p.push("note=" + e.note); if (e.cmd) p.push("cmd=" + e.cmd); return p.join(" | "); }
  getConfig() { return Promise.resolve(Object.assign(SC.publicConfig(this.cfg, SC.validateConfig(this.cfg)), {})).then(c => { c.app.pc_user = this.pcUser; return c; }); }
  async getStatus() { return { state: this.state, message: this.message, target: this.target }; }
  delay(ms) { return new Promise(r => setTimeout(r, ms)); }
  async connect(secret) {
    if (secret !== undefined) this.secret = secret || null;
    const s = this.cfg.server || {}, isKey = s.auth === "key";
    if (!isKey && !this.secret) { this.state = "need_password"; this.message = "Enter the password for " + this.target + ". (Test Lab password: " + this.sim.settings.password + ")"; return this.getStatus(); }
    this.state = "connecting"; this.message = "Connecting to " + s.host + "…";
    await this.delay(this.sim.settings.latency * 2);
    if (this.sim.settings.networkDown) { this.state = "error"; this.message = "Can't reach " + s.host + ":" + (s.port || 22) + " (timed out). Retrying automatically."; return this.getStatus(); }
    if (this.sim.settings.rejectLogins || (!isKey && this.secret !== this.sim.settings.password)) {
      this.secret = null; this.state = "need_password"; this.message = "Wrong username or password for " + this.target + ". Try again.";
      this.log("LOGIN_FAILED", { note: this.message }); return this.getStatus();
    }
    this.state = "connected"; this.message = "Connected to " + s.host + " (simulated)";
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
  findButton(id) { const m = /^g(\d+)b(\d+)$/.exec(id || ""); if (!m) return null; const pc = SC.publicConfig(this.cfg); const g = pc.groups[+m[1]]; return g && g.buttons[+m[2]] ? g.buttons[+m[2]] : null; }
  addHistory(r) { r.id = ++this.seq; r.pc_user = this.pcUser; r.server = this.target; this.runs.push(r); this.onChange("history"); return r; }
  async run(id, values, onData, technician) {
    const btn = this.findButton(id), errs = SC.validateConfig(this.cfg);
    if (!btn || errs.length) throw new Error("Unknown button (or the config has errors).");
    const techs = ((this.cfg.app || {}).technicians || []);
    let tech = String(technician || "").trim();
    if (techs.length && !techs.includes(tech)) throw new Error("Please pick your name first (top right: Technician).");
    if (!techs.length) tech = this.pcUser;
    values = values && typeof values === "object" ? values : {};
    const shown = {}; btn.inputs.forEach(i => { const v = String(values[i.name] ?? "").slice(0, 200); const o = i.options.find(o => o.value === v); shown[i.label] = o ? o.label : v; });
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
    const raw = (this.cfg.groups[+/^g(\d+)/.exec(id)[1]].buttons[+/b(\d+)$/.exec(id)[1]]);
    const timeout = raw.timeout !== undefined ? raw.timeout : ((this.cfg.app || {}).default_timeout ?? 300);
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
      if (job.abortReason === "connlost") { res.exit = null; res.error = "Connection lost while the command was running"; }
      if (error) res.error = error;
      if (after) { const before = out; Object.assign(res, (await after(res, before, job.emit)) || {}); }
      const status = res.timed_out ? "timeout" : res.stopped ? "stopped" : res.error ? "error" : res.exit === 0 ? "ok" : "failed";
      this.log(res.stopped ? "STOPPED" : "RUN", { tech, label, cmd, exit: res.exit === null ? "" : res.exit, duration, note: res.stopped ? "stopped by " + job.abortReason : res.error || "" });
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
  tsAttempts() { return (this.tcfg.attempts || []).filter(x => x && typeof x === "object"); }
  tsTest(id) { return this.tsTests().find(t => t.id === id) || null; }
  tsTarget(test, v) { return SC.normOptions((test.target || {}).options).find(o => o.value === v) || null; }
  tsFill(text, target, part, forCmd) { return text.split("{target}").join(forCmd ? target.value : target.label).split("{part}").join(part || this.tcfg.default_part || "server"); }
  async troubleConfig() {
    const t = this.tcfg;
    return { tests: this.tsTests().map(x => ({ id: x.id, label: x.label, description: x.description || "", target_label: (x.target || {}).label || "Unit", targets: SC.normOptions((x.target || {}).options) })),
      attempts: this.tsAttempts().map(a => ({ name: a.name, steps: (a.steps || []).length })), parts: (t.parts || []).map(String).filter(x => x.trim()),
      default_part: t.default_part || "server", has_map: !!(t.failure_map || []).length, engineers: (t.engineers || []).map(String) };
  }
  tsActive(testId, target) { return this.cases.filter(c => c.test_id === testId && c.target === target && (c.status === "open" || c.status === "escalated")).pop() || null; }
  tsEvent(c, tech, attempt, kind, detail, step, output) {
    this.caseEvents.push({ id: this.caseEvents.length + 1, case_id: c.id, time: this.now(), technician: tech, attempt, kind, step: step === undefined ? null : step, detail: detail || "", output: (output || "").slice(0, 200000) });
    this.log("CASE_" + kind.toUpperCase(), { tech, note: "case #" + c.id + " attempt " + attempt + " " + (detail || "") });
  }
  tsView(test, target, c) {
    const atts = this.tsAttempts(), v = { test: test.id, target: target.value, target_label: target.label, max_attempts: atts.length };
    if (!c) { const last = this.cases.filter(x => x.test_id === test.id && x.target === target.value).pop(); return Object.assign(v, { status: "none", can_test: true, lock_reason: "", last: last ? Object.assign({}, last) : null, steps: [], events: [] }); }
    const a = c.attempt, att = atts[a - 1] || { name: "", steps: [] }, done = {}, fail = {};
    this.caseEvents.filter(e => e.case_id === c.id && e.attempt === a).forEach(e => { if (e.kind === "step_done" || e.kind === "verify_pass") done[e.step] = e; else if (e.kind === "verify_fail" && !done[e.step]) fail[e.step] = e; });
    const parts = ((this.tcfg.parts) || []).filter(x => String(x).trim());
    const needPart = a === atts.length && !c.part && parts.length > 0;
    const steps = (att.steps || []).map((st, i) => { const d = done[i], f = fail[i]; return { text: this.tsFill(st.text, target, c.part, false), verify: !!st.verify, verify_label: st.verify_label || "Check", done: !!d, by: d && d.technician, at: d && d.time, output: ((d || f || {}).output) || "", failed: !!(f && !d) }; });
    const allDone = steps.every(s => s.done) && !needPart;
    const lock = c.status === "escalated" ? "Escalated to an engineer after " + atts.length + " attempts. Only an engineer can close this case." : !allDone ? "Finish every step of " + att.name + " first." : "";
    return Object.assign(v, { case_id: c.id, status: c.status, attempt: a, attempt_name: att.name, part: c.part, part_source: c.part_source, need_part: needPart, steps, can_test: c.status === "open" && allDone, lock_reason: lock,
      failure_log: c.failure_log || "", opened: c.opened, opened_by: c.opened_by, events: this.caseEvents.filter(e => e.case_id === c.id).map(({ output, ...e }) => e) });
  }
  tsArgs(test, target) { const t = this.tsTest(test); if (!t) throw new Error("Unknown test."); const g = this.tsTarget(t, String(target)); if (!g) throw new Error("Please pick one of the listed units."); return [t, g]; }
  tsTech(tech) { const techs = (this.cfg.app || {}).technicians || []; tech = String(tech || "").trim(); if (techs.length && !techs.includes(tech)) throw new Error("Please pick your name first (top right: Technician)."); return techs.length ? tech : this.pcUser; }
  async troubleCase(test, target) { const [t, g] = this.tsArgs(test, target); return this.tsView(t, g, this.tsActive(t.id, g.value)); }
  async troubleCases() { const c = this.cases.slice().reverse(); c.sort((a, b) => ((a.status === "open" || a.status === "escalated") ? 0 : 1) - ((b.status === "open" || b.status === "escalated") ? 0 : 1)); return { cases: c.map(({ failure_log, ...x }) => x), max_attempts: this.tsAttempts().length }; }
  async troubleTest(test, target, onData, technician) {
    const [t, g] = this.tsArgs(test, target), tech = this.tsTech(technician);
    const view = this.tsView(t, g, this.tsActive(t.id, g.value));
    if (!view.can_test) { this.log("CASE_LOCKED", { tech, label: t.label, note: g.value + ": " + view.lock_reason }); throw new Error("Test is locked. " + view.lock_reason); }
    await this.ensureConnected();
    this.sim.applyFault(g.value);
    const cmd = this.tsFill(t.test_command, g, view.part, true), shown = {}; shown[(t.target || {}).label || "Unit"] = g.label;
    const after = async (res, output, emit) => {
      if (res.stopped || res.error || res.exit === null) { emit("\n[Test did not finish, so it doesn't count as an attempt.]\n"); return {}; }
      const passed = res.exit === 0; let log = "", part = null, source = "";
      if (!passed && t.log_command) { emit("\n----- failure log -----\n"); try { log = (await this.runSync(this.tsFill(t.log_command, g, null, true), 60)).out; } catch (e) { log = "(could not read the failure log: " + e.message + ")"; } emit(log.endsWith("\n") ? log : log + "\n"); }
      if (!passed) for (const m of (this.tcfg.failure_map || [])) { try { if (new RegExp(m.pattern, "i").test(log + "\n" + output)) { part = m.part; source = "failure log matched: " + m.pattern; break; } } catch (e) { } }
      let c = this.tsActive(t.id, g.value); const n = this.tsAttempts().length;
      if (passed) {
        if (c) { c.status = "fixed"; c.closed = this.now(); c.closed_by = tech; this.tsEvent(c, tech, c.attempt, "test_pass", "Test passed: fixed on attempt " + c.attempt, undefined, output); emit("\n[PASSED - case #" + c.id + " fixed on attempt " + c.attempt + " of " + n + "]\n"); }
        else emit("\n[PASSED]\n");
      } else if (!c) {
        c = { id: this.cases.length + 1, test_id: t.id, test_label: t.label, target: g.value, target_label: g.label, status: "open", attempt: 1, part, part_source: source, opened: this.now(), opened_by: tech, closed: null, closed_by: null, failure_log: log.slice(-20000) };
        this.cases.push(c); this.tsEvent(c, tech, 0, "test_fail", "Test failed - case opened", undefined, output + log); this.tsEvent(c, tech, 1, "attempt_start", this.tsAttempts()[0].name);
        emit("\n[FAILED - case #" + c.id + " opened. Follow the steps for attempt 1 of " + n + ".]\n");
      } else {
        if (part && !c.part) { c.part = part; c.part_source = source; }
        c.failure_log = log.slice(-20000); this.tsEvent(c, tech, c.attempt, "test_fail", "Test failed after attempt " + c.attempt, undefined, output + log);
        if (c.attempt >= n) { c.status = "escalated"; this.tsEvent(c, tech, c.attempt, "escalated", "Still failing after " + n + " attempts - call an engineer"); emit("\n[FAILED - all " + n + " attempts used. Case #" + c.id + " is escalated: STOP and call an engineer.]\n"); }
        else { c.attempt++; this.tsEvent(c, tech, c.attempt, "attempt_start", this.tsAttempts()[c.attempt - 1].name); emit("\n[FAILED - go to attempt " + c.attempt + " of " + n + ".]\n"); }
      }
      return { case: this.tsView(t, g, this.tsActive(t.id, g.value)), passed };
    };
    return this.execStream("Troubleshoot: " + t.label, cmd, shown, tech, t.timeout ?? ((this.cfg.app || {}).default_timeout ?? 300), onData, after);
  }
  async troubleStep(test, target, step, technician) {
    const [t, g] = this.tsArgs(test, target), tech = this.tsTech(technician), c = this.tsActive(t.id, g.value);
    if (!c || c.status !== "open") throw new Error("There is no open case for this unit.");
    const view = this.tsView(t, g, c), next = view.steps.findIndex(s => !s.done);
    if (view.need_part) throw new Error("Pick the part to replace first.");
    if (+step !== next) throw new Error("Do the steps in order: step " + (next + 1) + " is next.");
    const st = this.tsAttempts()[c.attempt - 1].steps[next];
    if (st.verify) {
      const cmd = this.tsFill(st.verify, g, c.part, true); let r;
      try { r = await this.runSync(cmd, st.verify_timeout || 60); } catch (e) { r = { code: null, out: e.message }; }
      const ok = r.code === 0;
      this.addHistory({ started: this.now(), finished: this.now(), technician: tech, button: "Verify: " + view.steps[next].text.slice(0, 60), inputs: { Case: "#" + c.id, Attempt: String(c.attempt) }, command: cmd, exit_code: r.code, duration: null, status: ok ? "ok" : "failed", output: r.out });
      this.tsEvent(c, tech, c.attempt, ok ? "verify_pass" : "verify_fail", view.steps[next].text.slice(0, 200), next, "$ " + cmd + "\n" + r.out);
      return { ok, output: r.out, case: this.tsView(t, g, this.tsActive(t.id, g.value)) };
    }
    this.tsEvent(c, tech, c.attempt, "step_done", view.steps[next].text.slice(0, 200), next);
    return { ok: true, case: this.tsView(t, g, this.tsActive(t.id, g.value)) };
  }
  async troublePart(test, target, part, technician) {
    const [t, g] = this.tsArgs(test, target), tech = this.tsTech(technician), c = this.tsActive(t.id, g.value);
    if (!(await this.troubleConfig()).parts.includes(part)) throw new Error("Pick a part from the list.");
    if (!c || c.status !== "open") throw new Error("There is no open case for this unit.");
    c.part = part; c.part_source = "picked by " + tech; this.tsEvent(c, tech, c.attempt, "part_chosen", part);
    return this.tsView(t, g, c);
  }
  async troubleClose(test, target, technician) {
    const [t, g] = this.tsArgs(test, target), tech = this.tsTech(technician), c = this.tsActive(t.id, g.value);
    if (!c || c.status !== "escalated") throw new Error("Only an escalated case can be closed. Finish the attempts first.");
    const engs = (this.tcfg.engineers || []).map(String); if (engs.length && !engs.includes(tech)) throw new Error("Only an engineer can close this case (" + engs.join(", ") + ").");
    c.status = "closed"; c.closed = this.now(); c.closed_by = tech; this.tsEvent(c, tech, c.attempt, "closed", "Closed by engineer " + tech);
    return this.tsView(t, g, null);
  }
  troubleCsvText() {
    const esc = v => { v = v === null || v === undefined ? "" : String(v); return /[",\n\r]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
    const rows = [["Case", "Test", "Unit", "Case status", "Part", "Time", "Technician", "Attempt", "Event", "Step", "Detail", "Output"]];
    this.cases.slice().reverse().forEach(c => this.caseEvents.filter(e => e.case_id === c.id).forEach(e => rows.push([c.id, c.test_label, c.target_label, c.status, c.part || "", e.time, e.technician, e.attempt, e.kind, e.step === null ? "" : e.step + 1, e.detail, e.output.slice(0, 32000)])));
    return "\ufeff" + rows.map(r => r.map(esc).join(",")).join("\r\n") + "\r\n";
  }
  troubleCsv() { download("troubleshooting_cases_testlab.csv", this.troubleCsvText(), "text/csv"); }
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
