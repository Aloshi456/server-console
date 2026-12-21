// Checks the Admin page (src/ui_admin.html) without a browser: a small stand-in for the page, a small stand-in for the app,
// and the real handlers (oninput, onclick, onchange). Needs only Node:
//   node test/test_admin_ui.js            (another ui_admin.html can be given as first argument)
const fs = require("fs"), path = require("path");
const SRC = path.join(__dirname, "..", "src"), FILE = process.argv[2] || path.join(SRC, "ui_admin.html");
const script = f => { const t = fs.readFileSync(f, "utf8"); return t.slice(t.indexOf("<script>") + 8, t.lastIndexOf("</script>")); };
const SC = new Function(script(path.join(SRC, "ui_core.html")) + "\nreturn SC;")();
const ADMIN = script(FILE);

let passed = 0, group = ""; const failures = [];
function check(name, ok, info) { if (ok) passed++; else { failures.push(group); console.log("FAIL " + group + ": " + name + (info === undefined ? "" : "  -- " + (typeof info === "string" ? info : JSON.stringify(info)).slice(0, 400))); } }
const equal = (name, got, want) => check(name, JSON.stringify(got) === JSON.stringify(want), "got " + JSON.stringify(got) + ", expected " + JSON.stringify(want));

/* ---------- the page: only what AdminUI uses ---------- */
function makeDom() {
  const doc = { activeElement: null };
  class Text { constructor(t) { this.data = String(t); this.parent = null; } get textContent() { return this.data; } }
  class El {
    constructor(tag) {
      Object.assign(this, { tagName: tag.toUpperCase(), kids: [], parent: null, dataset: {}, attrs: {}, listeners: {}, _style: {}, className: "", id: "", hidden: false, disabled: false, scrollTop: 0, role: null, ariaLabel: null,
        onclick: null, oninput: null, onchange: null, onkeydown: null, title: "" });
      if (["INPUT", "TEXTAREA", "SELECT", "OPTION", "BUTTON"].includes(this.tagName)) Object.assign(this, { type: this.tagName === "INPUT" ? "text" : "", _value: "", checked: false, placeholder: "", spellcheck: true, autocomplete: "", rows: 2 });
      if (this.tagName === "LABEL") this.htmlFor = "";
      if (this.tagName === "DETAILS") this.open = false;
    }
    get style() { return this._style; } set style(v) { this._style = { cssText: v }; }
    get value() { return this.tagName !== "SELECT" ? this._value : this.picked !== undefined ? this.picked : (this.all("option")[0] || { _value: "" })._value; }
    set value(v) { v = String(v); if (this.tagName !== "SELECT") this._value = v; else this.picked = this.all("option").some(o => o._value === v) ? v : ""; }
    get classList() { return { add: c => { this.className = (this.className + " " + c).trim(); } }; }
    get firstChild() { return this.kids[0] || null; }
    get textContent() { return this.kids.map(k => k.textContent).join(""); }
    set textContent(v) { this.clear(); if (v !== "") this.append(String(v)); }
    set innerHTML(v) { if (v !== "") throw new Error("innerHTML may only be used to empty something, got: " + v); this.clear(); }
    clear() { this.kids.forEach(k => { k.parent = null; }); this.kids = []; if (doc.activeElement && !doc.root.contains(doc.activeElement)) doc.activeElement = null; }
    append(...xs) { xs.forEach(x => { const k = x instanceof El ? x : new Text(x); if (k.parent) k.parent.kids.splice(k.parent.kids.indexOf(k), 1); k.parent = this; this.kids.push(k); }); }
    setAttribute(k, v) { this.attrs[k] = v; }
    addEventListener(k, fn) { (this.listeners[k] = this.listeners[k] || []).push(fn); }
    contains(x) { for (; x; x = x.parent) if (x === this) return true; return false; }
    walk() { return this.kids.filter(k => k instanceof El).flatMap(k => [k, ...k.walk()]); }
    all(q) { return this.walk().filter(e => q[0] === "." ? e.className.split(" ").includes(q.slice(1)) : q[0] === "#" ? e.id === q.slice(1) : e.tagName === q.toUpperCase()); }
    querySelectorAll(q) { return this.all(q); }
    querySelector(q) { return this.all(q)[0] || null; }
    focus() { const was = doc.activeElement; if (was === this) return; if (was) was.blur(); doc.activeElement = this; }
    blur() { doc.activeElement = null; for (let e = this; e; e = e.parent) (e.listeners.focusout || []).forEach(fn => fn({ target: this })); }
  }
  doc.root = new El("body"); doc.createElement = t => new El(t);
  return { doc, El };
}

/* ---------- the app: versions, and one person's open Admin page ---------- */
const CONTENT = {
  groups: [{ name: "Tools", buttons: [
    { label: "Uptime", command: "uptime" },
    { label: "Logs", actions: [{ label: "Find", command: "find {rack}", inputs: [{ name: "rack", label: "Rack", type: "select", options: ["rack01", "rack02"] }] }, { label: "Tail", command: "tail {lines}", inputs: ["lines"] }] }] },
    { name: "Power", buttons: [{ label: "Reset", command: "reset {server}", inputs: ["server"], confirm: true }] }],
  input_presets: { server: { label: "Server", type: "text" }, lines: { label: "Lines", type: "select", options: ["50", "200"], default: "50" } },
  troubleshooting: { tests: [{ id: "test", label: "Rack test", target: { label: "Rack", options: ["rack01"] }, test_command: "run {target}" }],
    actions: { software: ["AC cycle", "Re-flash BIOS"], hardware: ["Reseat DIMM(s)", { label: "Replace PSU" }] },
    failure_rules: [{ area: "Memory", words: ["DIMM"], steps: ["reseat-dimm-s"] }, { area: "Power", words: ["PSU"], steps: ["replace-psu", "ac-cycle"] }], feedback: { min_length: 10 } }
};
const clone = x => JSON.parse(JSON.stringify(x));
async function open(opt) {
  opt = opt || {};
  const { doc, El } = makeDom(), box = new El("div"), timers = [], store = opt.store || new Map(), calls = [], dialogs = [], toasts = [], win = {};
  doc.root.append(box);
  const server = opt.server || { version: 4, content: clone(CONTENT), people: [{ username: "me", role: "admin" }, { username: "ann", role: "lead" }] };
  const p = { box, doc, server, store, calls, dialogs, toasts, answer: () => ({ ok: true, value: "" }), before: null };
  const api = async (url, body) => {
    calls.push([url, body]); if (p.before) await p.before(url, body);
    if (url === "/api/admin/content") {
      if (!body) return clone({ version: server.version, content: server.content, errors: [] });
      const no = (m, state) => { const e = new Error(m); e.state = state; throw e; };
      if (body.base !== server.version) no("Someone else saved a change in the meantime (version " + server.version + ").", "changed");
      const errs = SC.validateConfig(Object.assign({ server: { host: "x", username: "x" } }, body.content)); if (errs.length) no(errs.join("\n"));
      if (server.refuse) no(server.refuse);
      if (body.dry) return { changes: ["Changed: something"] };
      server.content = clone(body.content); server.version++; return { version: server.version, changes: [] };
    }
    if (url === "/api/admin/people") { if (body) { server.people = server.people.filter(x => x.username !== body.username).concat(body.role ? [body] : []); return { ok: true }; } return { user: "me", list_only: false, list_in_file: false, people: server.people.map(x => ({ username: x.username, role: x.role, listed: true, in_file: false, locked: false, removable: true, added: "2026-01-01 10:00", added_by: "me", signed_in: [] })) }; }
    if (url === "/api/admin/versions") return { current: server.version, versions: [{ id: server.version, saved: "now", saved_by: "ann", note: "<b>note</b>", changes: ["<img src=x>"] }] };
    if (url.startsWith("/api/admin/audit")) return { lines: ["line"], total: 1, older: false };
    throw new Error("unknown address " + url);
  };
  const hooks = { modal: async o => { dialogs.push(o); return p.answer(o); }, toast: m => toasts.push(m), saved: () => { p.saved = (p.saved || 0) + 1; } };
  const session = { getItem: k => store.has(k) ? store.get(k) : null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) };
  const navigator = { clipboard: { writeText: async t => { p.clip = t; } } };
  p.ui = new Function("document", "sessionStorage", "navigator", "window", "addEventListener", "setTimeout", "clearTimeout", "SC", ADMIN + "\nreturn AdminUI;")(
    doc, session, navigator, win, (k, fn) => { win[k] = fn; }, (fn, ms) => timers.push({ fn, ms }), n => { if (timers[n - 1]) timers[n - 1].fn = null; }, SC)(box, api, hooks);
  p.win = win; p.A = p.ui.state;
  // everything that is waiting is done: answers of the app and timers
  p.settle = async () => { for (let i = 0; i < 8; i++) { await new Promise(r => setImmediate(r)); timers.forEach(t => { const fn = t.fn; t.fn = null; if (fn) fn(); }); } };
  p.button = (text, inside) => { const b = (inside || box).all("button").find(x => x.textContent === text || x.textContent === text + "leads"); if (!b) throw new Error("no button “" + text + "”"); return b; };
  p.click = async (text, inside) => { const b = p.button(text, inside); if (b.disabled) throw new Error("button “" + text + "” is disabled: " + box.all(".sa-problems").map(x => x.textContent).join(" ")); b.focus(); b.onclick(); await p.settle(); };
  p.field = (label, inside) => { const l = (inside || box).all("label").find(x => x.textContent === label && x.htmlFor); if (!l) throw new Error("no field “" + label + "”"); return box.all("#" + l.htmlFor)[0]; };
  p.type = async (e, text, slow) => { if (typeof e === "string") e = p.field(e); e.focus(); if (slow) for (let i = 1; i <= text.length; i++) { e.value = text.slice(0, i); e.oninput(); } else { e.value = text; e.oninput(); } await p.settle(); return e; };
  p.pick = async (label, v) => { const e = p.field(label); e.focus(); e.value = v; e.onchange(); await p.settle(); };
  p.tick = async (label, on) => { const l = box.all("label").find(x => x.textContent.startsWith(label)); if (!l) throw new Error("no tick box “" + label + "”"); l.kids[0].checked = on; l.kids[0].onchange(); await p.settle(); };
  p.steps = kind => box.all("input").filter(e => String(e.ariaLabel).startsWith(kind === "hardware" ? "Hardware steps" : "Software steps"));
  p.fix = () => p.A.draft.troubleshooting; p.sees = () => box.textContent; p.trouble = () => box.all(".sa-problems").filter(x => !x.hidden).map(x => x.textContent).join("\n");
  p.leave = async () => { if (doc.activeElement) doc.activeElement.blur(); await p.settle(); };
  p.other = change => { change(server.content); server.version++; };      // somebody else saves
  p.told = async () => { p.ui.role(p.A.role, "me"); await p.settle(); };        // the main page noticed it
  p.ui.role("admin", "me"); await p.ui.show(); await p.settle();
  return p;
}

const TESTS = {
  async A() {
    let p = await open(); await p.click("Fix steps");
    const add = async (n, text) => { await p.click("+ Add a step", p.box.all("div").find(d => d.kids.some(k => k.tagName === "BUTTON" && k.textContent === "+ Add a step") && d.all("input").some(i => i.ariaLabel.startsWith(n)))); const l = p.box.all("input").filter(i => String(i.ariaLabel).startsWith(n)); return p.type(l[l.length - 1], text, true); };
    await add("Hardware", "Reseat GPU"); await add("Hardware", "Replace GPU");
    equal("new steps stay plain text", p.fix().actions.hardware.slice(2), ["Reseat GPU", "Replace GPU"]);
    check("two new steps with the same first letter can be saved", !p.button("Save…").disabled, p.trouble());
    // a saved step keeps its id, also one that is {label} without an id
    await p.type(p.steps("software")[0], "Power cycle the rack", true); equal("renamed step keeps its id", p.fix().actions.software[0], { id: "ac-cycle", label: "Power cycle the rack" });
    await p.type(p.steps("hardware")[1], "Swap PSU"); equal("renamed {label} step keeps its id", p.fix().actions.hardware[1], { label: "Swap PSU", id: "replace-psu" });
    // cleared and typed again
    const c = p.steps("software")[1]; await p.type(c, ""); check("empty text is not an id", !/"id":"(action)?"/.test(JSON.stringify(p.fix().actions)), p.fix().actions);
    await p.type(c, "Flash the BIOS again", true); equal("cleared step keeps its id", p.fix().actions.software[1], { id: "re-flash-bios", label: "Flash the BIOS again" });
    // collisions
    await add("Software", "AC cycle"); equal("same text as the id of a renamed step", p.fix().actions.software[2], { id: "ac-cycle-2", label: "AC cycle" });
    await add("Software", "Reseat GPU"); equal("same text as another new step", p.fix().actions.software[3], { id: "reseat-gpu-2", label: "Reseat GPU" });
    await p.type(p.steps("software")[3], "Reseat GPU riser"); equal("plain text again when nothing collides", p.fix().actions.software[3], "Reseat GPU riser");
    check("no problem is shown", !p.trouble(), p.trouble());
    // after the save the new steps are saved ones
    await p.click("Save…"); check("saved", p.server.version === 5, p.trouble()); await p.leave();
    await p.type(p.steps("software")[3], "Reseat riser", true); equal("a step saved a moment ago keeps its id", p.fix().actions.software[3], { id: "reseat-gpu-riser", label: "Reseat riser" });
    await p.type(p.steps("software")[3], "Reseat GPU riser"); check("renamed back = no change", !p.ui.dirty());
    // a new step in a failure type, then its text changes
    p = await open(); await p.click("Fix steps"); await add("Hardware", "Check fan"); await p.tick("Check fan", true);
    equal("suggested step ticked", p.fix().failure_rules[0].steps, ["reseat-dimm-s", "check-fan"]);
    await p.type(p.steps("hardware")[2], "Check fans now", true); equal("the failure type follows the new step", p.fix().failure_rules[0].steps, ["reseat-dimm-s", "check-fans-now"]); check("still no problem", !p.trouble(), p.trouble());
    await p.click("Remove", p.steps("hardware")[2].parent); equal("removed step leaves the failure type", p.fix().failure_rules[0].steps, ["reseat-dimm-s"]);
    await p.type(p.steps("hardware")[0], ""); await p.click("Remove", p.steps("hardware")[0].parent); equal("also when its text was cleared first", p.fix().failure_rules[0].steps, []);
  },
  async B() {
    for (const how of ["cancel", "refused", "saved"]) {
      const p = await open(); await p.click("Fix steps");
      await p.click("+ Add a step"); await p.type(p.steps("software")[0], "Cold restart");
      if (how === "cancel") p.answer = () => ({ ok: false }); if (how === "refused") p.server.refuse = "No.";
      await p.click("Save…"); p.answer = () => ({ ok: true, value: "" });
      if (how === "refused") check("the reason is shown", p.trouble().includes("No."), p.trouble());
      const sent = p.calls.filter(c => c[1]).pop()[1].content.troubleshooting.actions.software; equal(how + ": empty rows are not sent", sent, [{ id: "ac-cycle", label: "Cold restart" }, "Re-flash BIOS"]);
      p.server.refuse = ""; await p.type(p.steps("software")[0], "Warm restart"); await p.type(p.steps("software")[1], "Flash it");
      equal(how + ": edits afterwards count", p.fix().actions.software.slice(0, 2).map(x => x.label), ["Warm restart", "Flash it"]);
      const shown = p.steps("software").map(x => x.value); equal(how + ": the screen shows the data", shown, p.fix().actions.software.map(x => x.label || x));
      await p.click("Save…"); equal(how + ": and are saved", p.server.content.troubleshooting.actions.software.map(x => x.label), ["Warm restart", "Flash it"]);
      check(how + ": nothing left to save", !p.ui.dirty() && p.button("Save…").disabled);
    }
    // typed while the save is on its way
    const p = await open(); await p.click("Uptime"); await p.type("Command", "uptime -p");
    p.before = async (url, body) => { if (body && !body.dry) { const c = p.field("Command"); c.value = "uptime -s"; c.oninput(); } };
    await p.click("Save…"); check("saved what was shown", p.server.content.groups[0].buttons[0].command === "uptime -p"); check("what was typed meanwhile is not saved yet, and says so", p.ui.dirty() && p.sees().includes("Not saved yet"));
    // looking at the fix steps changes nothing, also when other work is waiting
    const q = await open({ server: { version: 1, content: { groups: clone(CONTENT.groups).slice(0, 1).map(g => ({ name: g.name, buttons: g.buttons.slice(0, 1) })) }, people: [] } });
    await q.click("Uptime"); await q.type("Command", "uptime -p"); await q.click("Fix steps"); await q.click("Buttons & commands"); await q.click("Uptime"); await q.type("Command", "uptime");
    check("only looking is not a change", !q.ui.dirty());
  },
  async C() {
    let p = await open();
    for (let i = 0; i < 3; i++) { await p.click("+ Add a shared input"); await p.type("Question / label", "Mine " + (i + 1)); }
    equal("three shared inputs", Object.entries(p.A.draft.input_presets).slice(2).map(([k, v]) => [k, v.label]), [["input", "Mine 1"], ["input2", "Mine 2"], ["input3", "Mine 3"]]);
    await p.click("Uptime"); for (let i = 0; i < 3; i++) await p.click("Add another input");
    equal("three inputs", p.A.draft.groups[0].buttons[0].inputs.map(i => i.name), ["value", "value2", "value3"]); check("command uses them", p.A.draft.groups[0].buttons[0].command === "uptime {value} {value2} {value3}");
    await p.click("Fix steps"); for (let i = 0; i < 3; i++) await p.click("+ Add a test");
    equal("three tests", p.fix().tests.map(t => t.id), ["test", "test-2", "test-3", "test-4"]);
    check("no problem is shown", !p.trouble(), p.trouble());
  },
  async D() {
    const p = await open(), RAW = "Put the values into the command exactly as written"; await p.click("Logs"); await p.click("Find");
    const hintOf = label => p.field(label).parent.all(".sc-hint").map(x => x.textContent).join(" ");
    check("no promise that everything is quoted", !/safely quoted/.test(p.sees()) && hintOf("Command").includes("goes in as it is")); check("hint for names with spaces", hintOf("Choices").includes("Rack 01 = rack01"));
    const input = () => p.A.draft.groups[0].buttons[1].actions[0].inputs[0];
    await p.tick(RAW, true); check("ticked", input().raw === true); await p.type("Choices", "All racks = *rack*\nrack01"); check("a pattern is fine then", !p.trouble(), p.trouble()); equal("text and value", input().options, [{ label: "All racks", value: "*rack*" }, "rack01"]);
    await p.tick(RAW, false); check("unticked = removed", !("raw" in input())); check("a pattern is a problem now", p.trouble().includes("*rack*"), p.trouble());
    await p.tick(RAW, true); await p.pick("Kind", "text"); check("another kind = removed", !("raw" in input()) && !("options" in input()));
    check("not offered for a text box", !p.sees().includes(RAW)); await p.pick("Kind", "select"); check("the first choice of a new list is allowed", !p.trouble(), p.trouble());
    await p.click("Lines"); await p.tick(RAW, true); check("also for shared inputs", p.A.draft.input_presets.lines.raw === true);
    await p.click("Fix steps"); check("hint for units", hintOf("Units to pick from").includes("Rack 01 = rack01"));
    // a line nobody touched stays exactly what it was
    const c = clone(CONTENT); c.input_presets.lines = { label: "Lines", type: "select", raw: true, options: [{ label: "Both", value: "a = b" }, 7] };
    const q = await open({ server: { version: 1, content: c, people: [] } }); await q.click("Lines"); await q.type("Choices", q.field("Choices").value + "\nnew"); equal("other lines unchanged", q.A.draft.input_presets.lines.options, [{ label: "Both", value: "a = b" }, 7, "new"]);
  },
  async E() {
    // nothing unsaved
    let p = await open(); await p.click("Logs"); await p.click("Tail"); p.other(c => { c.groups[0].buttons[1].actions[1].command = "tail -n {lines} log"; c.groups[0].buttons.unshift({ label: "New one", command: "true" }); }); await p.told();
    check("new version loaded", p.A.version === 5 && p.sees().includes("Version 5 is in use")); check("selection kept by name", p.A.sel && p.A.sel.a && p.A.sel.a.label === "Tail" && p.field("Command").value === "tail -n {lines} log" && p.A.sel.a === p.A.draft.groups[0].buttons[2].actions[1]);
    p.other(c => { c.groups[0].buttons[2].actions.splice(1, 1); }); await p.told(); check("selection gone = nothing selected", p.A.sel === null && p.A.version === 6);
    await p.click("Uptime"); await p.type("Command", "uptime -p"); await p.click("Save…"); check("work can be saved then", p.server.version === 7 && !p.ui.dirty()); const n = p.toasts.length; await p.told(); check("own save is not somebody else's", p.toasts.length === n && !p.trouble());
    // in a box, nothing typed yet
    let box = p.field("Command"); box.focus(); p.other(c => { c.groups[1].name = "Power 2"; }); await p.told();
    check("no redraw while somebody is in a box", p.doc.activeElement === box && p.field("Command") === box && p.A.version === 7 && p.sees().includes("Someone saved version 8")); await p.leave(); check("loaded when they leave it", p.A.version === 8 && p.sees().includes("Power 2"));
    // unsaved changes, other things changed
    await p.click("Uptime"); box = await p.type("Command", "uptime -s"); p.other(c => { c.groups[0].buttons[2].actions[0].command = "find / {rack}"; c.input_presets.server.label = "Machine"; }); await p.told();
    check("told at once, nothing redrawn", p.trouble().includes("Someone else saved version 9") && p.field("Command") === box && p.doc.activeElement === box && box.value === "uptime -s"); check("saving on top is off", p.button("Save…").disabled);
    await p.click("Copy my changes…"); check("copy has the own change only", p.clip.includes("uptime -s") && !p.clip.includes("find /") && p.clip.startsWith("Changed: Tools › Uptime"), p.clip);
    await p.click("Load it and keep my changes"); check("both changes are there", p.A.draft.groups[0].buttons[1].command === "uptime -s" && p.A.draft.groups[0].buttons[2].actions[0].command === "find / {rack}" && p.A.draft.input_presets.server.label === "Machine"); check("still selected, not saved, no message", p.field("Command").value === "uptime -s" && p.ui.dirty() && !p.trouble() && p.server.version === 9);
    await p.click("Save…"); check("and can be saved", p.server.version === 10 && p.server.content.groups[0].buttons[1].command === "uptime -s" && p.server.content.groups[0].buttons[2].actions[0].command === "find / {rack}");
    // both changed the same thing
    await p.type("Command", "uptime --mine"); p.other(c => { c.groups[0].buttons[1].description = "theirs"; }); await p.told(); await p.click("Load it and keep my changes");
    check("same thing = nothing is mixed", p.A.version === 10 && p.A.draft.groups[0].buttons[1].command === "uptime --mine" && !p.A.draft.groups[0].buttons[1].description && p.trouble().includes("Tools › Uptime"), p.trouble()); check("work is still kept for a reload", [...p.store.values()].join().includes("uptime --mine"));
    // the page is loaded again: the same message, not lost work
    const again = await open({ server: p.server, store: p.store }); check("after a reload the work is still there", again.A.draft.groups[0].buttons[1].command === "uptime --mine" && again.trouble().includes("Someone else saved version 11"), again.trouble());
    await p.click("Discard my changes"); check("discard loads the new one", p.A.version === 11 && !p.ui.dirty() && !p.trouble() && p.field("Explanation for the technician").value === "theirs");
    // a command and the shared input it uses
    p = await open(); await p.click("Reset"); await p.type("Command", "reset -f {server}"); p.other(c => { c.input_presets.server.type = "list"; }); await p.told(); await p.click("Load it and keep my changes"); check("a shared input of the command changed = nothing is mixed", p.A.version === 4 && p.trouble().includes("shared input “server”"), p.trouble());
    // deleted by the other person; different fix steps; saved before the page was told
    p = await open(); await p.click("Uptime"); await p.type("Command", "uptime -p"); p.other(c => { c.groups[0].buttons.shift(); }); await p.click("Save…"); check("a refused save says it, too", p.trouble().includes("Someone else saved version 5"), p.trouble()); await p.click("Load it and keep my changes"); check("changed here, deleted there = nothing is mixed", p.A.version === 4 && p.trouble().includes("Tools › Uptime"), p.trouble());
    p = await open(); await p.click("Fix steps"); await p.type(p.steps("software")[0], "Cold restart"); p.other(c => { c.troubleshooting.actions.software.push("Update driver"); c.troubleshooting.max_rounds = 3; }); await p.told(); await p.click("Load it and keep my changes");
    equal("fix steps of both", [p.fix().actions.software, p.fix().max_rounds], [[{ id: "ac-cycle", label: "Cold restart" }, "Re-flash BIOS", "Update driver"], 3]);
    // another question is open
    p = await open(); await p.click("Uptime"); let done; p.answer = () => new Promise(r => { done = r; }); await p.click("Delete"); p.other(c => { c.groups[1].name = "P"; }); await p.told(); check("nothing is swapped under an open question", p.A.version === 4); done({ ok: true }); await p.settle(); check("the deletion counts", p.A.draft.groups[0].buttons.length === 1 && p.ui.dirty());
    // People and Saved changes
    p = await open(); await p.click("People"); const name = p.box.all("#sa-newuser")[0]; name.focus(); name.value = "jsm"; p.server.people.push({ username: "bob", role: "technician" }); await p.told(); check("people: not while somebody types", p.box.all("#sa-newuser")[0] === name && !p.sees().includes("bob"));
    await p.leave(); await p.told(); check("people: new list, typed name kept", p.sees().includes("bob") && p.box.all("#sa-newuser")[0].value === "jsm");
    p.answer = () => ({ ok: false }); p.box.all("#sa-newuser")[0].value = "Ann"; await p.click("Add person"); check("adding somebody who is a lead asks first", p.dialogs.length === 1 && p.server.people.find(x => x.username === "ann").role === "lead");
    await p.click("Saved changes"); check("version list", p.sees().includes("4 (in use)") && p.sees().includes("<img src=x>")); p.other(c => { c.groups[1].name = "P"; }); await p.told(); check("version list is up to date", p.sees().includes("5 (in use)")); await p.click("Buttons & commands"); check("and so are the buttons", p.sees().includes("Version 5 is in use"));
    p.other(() => {}); p.win.focus(); await p.settle(); check("coming back to the window loads the news", p.A.version === 6);
  }
};
(async () => {
  for (group of Object.keys(TESTS)) { try { await TESTS[group](); } catch (e) { failures.push(group); console.log("FAIL " + group + ": " + String(e.stack || e).split("\n").slice(0, 3).join(" ")); } }
  if (failures.length) { console.log("Admin page checks FAILED: " + failures.length + " in " + [...new Set(failures)].join(", ") + " (" + passed + " passed)"); process.exit(1); }
  console.log("Admin page checks passed: " + passed);
})();
