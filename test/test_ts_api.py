"""Troubleshooting flow of the real app (fail log -> actions + feedback -> new log -> Option 1/2/3),
run against a fake SSH connection, so no server is needed.
    python test/test_ts_api.py        (from the repo root; runs gen.py first)"""
import json, os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not os.environ.get("SC_NO_GEN"):      # set it after one gen.py run to run several tests at once
    subprocess.check_call([sys.executable, os.path.join(ROOT, "gen.py")], stdout=subprocess.DEVNULL)
APP = os.path.join(ROOT, "out", "ServerConsole_Builder")
os.chdir(APP); sys.path.insert(0, APP); sys.argv = ["x"]
import server_console as sc

tmp = tempfile.mkdtemp()
sc.HISTORY_DB = os.path.join(tmp, "history.db"); sc.AUDIT_PATH = os.path.join(tmp, "audit.log")
sc.CFG, sc.CFG_ERRORS = sc.load_config("config.json")
assert not sc.CFG_ERRORS, sc.CFG_ERRORS
sc.CFG["app"]["technicians"] = ["Ana", "Ben"]
sc.history_init(365); sc.ts_init()

SCRIPT = {}   # unit -> list of "A"/"B"/"pass"; each test run pops one
LAST = {}


def runlog(step, unit):
    lines = ["2026-12-17 09:00:%02d INFO %s test start" % (len(SCRIPT.get(unit, [])), unit)]
    if step == "A": lines.append("2026-12-17 09:00:01 ERROR %s memtest FAIL: DIMM_A2 uncorrectable ECC error count=%d" % (unit, 5 + len(SCRIPT.get(unit, []))))
    if step == "B": lines.append("2026-12-17 09:00:01 ERROR %s nic-test FAIL: PCIe link degraded on slot 3" % unit)
    return "\n".join(lines) + "\n"


class Chan:
    def __init__(self, out, code): self.out, self.code, self.closed, self.sent = out.encode(), code, False, False
    def settimeout(self, t): pass
    def recv(self, n):
        if self.sent: self.closed = True; return b""
        self.sent = True; return self.out
    def recv_stderr_ready(self): return False
    def exit_status_ready(self): return self.sent
    def recv_exit_status(self): return self.code
    def close(self): self.closed = True
    def send(self, b): pass


class FakeSSH:
    target = "tech@jump"
    def status(self): return {"state": "connected", "message": "", "target": self.target}
    def open(self, cmd, pty=True):
        unit = cmd.split("/exports/")[1].split("/")[0]
        if cmd.startswith("grep"):
            step = SCRIPT[unit].pop(0) if SCRIPT.get(unit) else "pass"
            LAST[unit] = step
            return Chan("" if step != "pass" else "Test PASSED\n", 0 if step == "pass" else 1)
        return Chan(runlog(LAST[unit], unit), 0)      # log_command


sc.SSH = FakeSSH()
c = sc.app.test_client()
H = {"X-Token": sc.TOKEN}
ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1


def test(unit, tech="Ana", **round_):
    body = dict(test="rack-test", target=unit, technician=tech, **round_)
    r = c.post("/api/trouble/test", json=body, headers=H, environ_base={"REMOTE_ADDR": "127.0.0.1"}, base_url="http://127.0.0.1:5000")
    if r.status_code != 200:
        return r.status_code, r.get_json(), ""
    text = r.get_data(as_text=True)
    out, trailer = text.split("\x1e")
    return 200, json.loads(trailer), out


D = {"software": ["ac-cycle"], "hardware": ["reseat-dimm-s"], "feedback": "Reseated DIMM_A2 and AC cycled"}

# config view
r = c.get("/api/trouble/config", headers=H, base_url="http://127.0.0.1:5000").get_json()
check(len(r["actions"]["software"]) == 11 and len(r["actions"]["hardware"]) == 12 and r["max_rounds"] == 3 and r["feedback"]["min_length"] == 10, r)

# open a case, then refusals
SCRIPT["rack02"] = ["A", "A", "A", "A", "A"]
code, res, out = test("rack02")
check(code == 200 and res["case"]["status"] == "open" and "DIMM_A2" in res["case"]["fail_log"] and "fail log" in out, (code, res))
for bad, rx in [({}, "Tick at least one"), ({"software": ["ac-cycle"], "feedback": "short"}, "feedback"), ({"software": ["zzz"], "feedback": "long enough text"}, "Unknown software action")]:
    code, res, _ = test("rack02", **bad)
    check(code == 400 and rx in res["error"], (bad, code, res))
# Option 1 x3 -> escalated
for i in range(3):
    code, res, out = test("rack02", **D)
    check(res["outcome"] == "same" and "Option 1" in out, (i, res.get("outcome"), out[-300:]))
check(res["case"]["status"] == "escalated", res["case"]["status"])
code, res, _ = test("rack02", **D)
check(code == 409 and "locked" in res["error"], res)
r = c.post("/api/trouble/close", json={"test": "rack-test", "target": "rack02", "technician": "Ben"}, headers=H, base_url="http://127.0.0.1:5000").get_json()
check(r["case"]["status"] == "none" and r["case"]["last"]["status"] == "closed", r)

# Option 2 then Option 3
SCRIPT["rack05"] = ["A", "B"]
test("rack05")
code, res, out = test("rack05", **D)
rd = res["case"]["rounds"][0]
check(res["outcome"] == "different" and any("dimm_a2" in x for x in rd["gone"]) and any("pcie link degraded" in x for x in rd["new"]) and "PCIe" in res["case"]["fail_log"], rd)
check(rd["software"] == ["AC cycle"] and rd["hardware"] == ["Reseat DIMM(s)"] and rd["feedback"] == D["feedback"], rd)
code, res, out = test("rack05", software=[], hardware=["reseat-ainic-card"], feedback="Reseated AINIC in slot 3")
check(res["outcome"] == "resolved" and res["case"]["status"] == "none" and res["case"]["last"]["status"] == "resolved" and "Option 3" in out, res)

# pass with no case = no case
SCRIPT["rack07"] = ["pass"]
code, res, out = test("rack07")
check(res.get("passed") and res["case"]["status"] == "none" and "[PASSED]" in out, res)

# CSV + history + audit
csv_text = c.get("/api/trouble/events.csv?token=" + sc.TOKEN, base_url="http://127.0.0.1:5000").get_data(as_text=True)
check(csv_text.count("Option 1 - Same fail log") == 3 and "Option 2 - Different log" in csv_text and "Option 3 - Failure mode resolved" in csv_text and "Reseated AINIC in slot 3" in csv_text, csv_text[:400])
hist = c.get("/api/history?q=Reseated+AINIC", headers=H, base_url="http://127.0.0.1:5000").get_json()
check(hist["total"] == 1, hist)
audit = open(sc.AUDIT_PATH, encoding="utf-8").read()
check(all(k in audit for k in ("CASE_OPENED", "CASE_ROUND", "CASE_ESCALATED", "CASE_CLOSED", "CASE_LOCKED")), audit[-400:])

# classifier unit checks
a = "2026-12-15 10:00:01 ERROR rack03 memtest FAIL: DIMM_A2 uncorrectable ECC error count=17"
check(sc.ts_classify(False, a, a.replace("10:00:01", "11:11:11").replace("17", "4"))[0] == "same", "time/count")
check(sc.ts_classify(False, a, a.replace("DIMM_A2", "DIMM_B1"))[0] == "different", "part name")
check(sc.ts_classify(True, a, "")[0] == "resolved", "pass")
check(sc.ts_classify(False, "boot stuck", "boot stuck")[0] == "same" and sc.ts_classify(False, "boot stuck", "no output")[0] == "different", "no error lines")

# a v2.2 config (fixed "attempts") still loads; the attempt names become the hardware list
old = json.load(open("config.json", encoding="utf-8"))
old["troubleshooting"] = {"tests": old["troubleshooting"]["tests"], "attempts": [
    {"name": "Attempt %d: %s" % (i + 1, n), "steps": [{"text": "x"}]} for i, n in enumerate(["Reboot", "Reseat", "Replace"])]}
check(sc.validate_config(old) == [], sc.validate_config(old))
check([x["label"] for x in sc.ts_actions(old["troubleshooting"])["hardware"]] == ["Reboot", "Reseat", "Replace"], sc.ts_actions(old["troubleshooting"]))
# ------------------------------------------------------------------ validation logs: thousands of checks, much longer than what is kept
def validation(fails=(), parts=(), extra=0, verdict=None, found="[1.2]"):
    """A made-up log in the format of the validation test."""
    names = ["Redfish EROT_FW Version", "P0 CHANNEL C", "Overall Uncorrected Errors Test", "Smart Critical Warning", "SGPIO0 Error Count Health"] + ["EAM_%d SENSOR %d State" % (k % 4, k) for k in range(2600 + extra)]
    line = lambda n: ("FAILED: %s value [%s] does not match expected [[1.3]|[1.4]]" % (n, found)) if n in fails else "SUCCESS: %s value [Enabled] matches expected [Enabled]" % n
    bad = [n for n in names if n in fails]
    out = ["[2026-12-01 02:%02d:31] [INFO] start" % (extra % 60)] + [line(n) for n in names]
    if bad:
        out += ["===== FAILED SUMMARY (GOLDENSPEC ORDER) ====="] + [line(n) for n in bad]
    out += ["Total: %d Success: %d Failed: %d" % (len(names), len(names) - len(bad), len(bad)), "Component StockCode  with SN DUMMY1 did not match Assembly Scan records"] + ["padding line %d" % k for k in range(40)]
    ok_ = lambda x: "FAIL" if x else "PASS"
    out += ["--- Final Results ---", "SYSTEM VALIDATION TEST Result   : " + ok_(bad), "Asbuilt Result   : " + ok_("Asbuilt" in parts), "MAC Dup Result   : PASS",
            "Overall Result   : " + (verdict or ok_(bad or parts)), "---------------------", "INFO: Total of %d seconds elapsed for process" % (870 + extra)]
    return "\n".join(out) + "\n"


EROT, MEM = "Redfish EROT_FW Version", "P0 CHANNEL C"
one = validation([EROT])
check(len(one) > 2 * sc.TS_KEEP and sc.ts_report(runlog("A", "x")) is None, "the test log should be long; other logs are no validation logs")
rep = sc.ts_report(one)
check(rep["failed"] == [{"check": EROT, "found": "[1.2]", "expected": "[1.3]|[1.4]"}] and rep["total"] == [2605, 2604, 1] and rep["verdict"] == "FAIL" and rep["parts"] == [] and rep["scan_notes"] == 1, rep)
check(sc.ts_signature(one) == [EROT], "passed checks with words like Error Count are no failures: %s" % sc.ts_signature(one)[:4])
kept = sc.ts_trim(one)
check(len(kept) <= sc.TS_KEEP and sc.ts_trim(kept) == kept and kept.startswith("FAILED: " + EROT) and sc.ts_report(kept)["total"][2] == 1, kept[:200])
check(sc.ts_classify(False, kept, validation([EROT], extra=3, found="[9.9]"))[0] == "same", "the same check failed again")
check(sc.ts_classify(False, kept, validation([MEM])) == ("different", {"gone": [EROT], "new": [MEM]}), "another check")
check(sc.ts_signature(validation(parts=["Asbuilt"])) == ["Asbuilt: FAIL"], "a later part failed")
check(sc.ts_signature("SUCCESS: a value [1] matches expected [1]\n[2026-12-01 02:00:00] [ERROR] lost contact with BMC\n") == ["[ERROR] lost contact with BMC"], "stopped halfway")
many = validation(["EAM_%d SENSOR %d State" % (k % 4, k) for k in range(700)])
check(len(sc.ts_trim(many)) <= sc.TS_KEEP and sc.ts_classify(False, sc.ts_trim(many), many)[0] == "same", "hundreds of failures")
plain = "x INFO fine\n" * 9000 + "ERROR nic down\n" + "x INFO fine\n" * 9000
check("ERROR nic down" in sc.ts_trim(plain) and sc.ts_classify(False, sc.ts_trim(plain), plain)[0] == "same", "an error in the middle of another long log")

# through the app: fail, same again, better but one new, wrapper that hides the failure behind exit code 0, fixed
VAL, real_open = [], FakeSSH.open
FakeSSH.open = lambda self, cmd, pty=True: (Chan("", VAL[0][1]) if cmd.startswith("grep") and VAL[0][1] else Chan(VAL[0][0], 0)) if VAL else real_open(self, cmd, pty)


def go(log, code, **extra):
    VAL[:] = [(log, code)]
    r_ = c.post("/api/trouble/test", json=dict({"test": "rack-test", "target": "rack08", "technician": "Ana"}, **extra), headers=H)
    return r_.get_data(as_text=True), json.loads(r_.get_data(as_text=True).split("\x1e")[1])


DO = {"software": ["re-flash-amc-accelerator-firmware"], "hardware": [], "feedback": "Flashed the AMC bundle again."}
text, r = go(one, 1)
check("1 of 2605 checks failed" in text and "found: [1.2]   expected: [1.3] or [1.4]" in text and r["case"]["fail_log"] == kept, text[-600:])
text, r = go(validation([EROT], extra=5), 1, **DO)
check(r["outcome"] == "same", r["outcome"])
text, r = go(validation([EROT, MEM]), 1, **DO)
check(r["outcome"] == "different" and "CAREFUL: nothing was fixed" in text, text[-500:])
text, r = go(validation([MEM]), 0, **DO)
check(r["passed"] is False and r["outcome"] == "different" and "its output says FAIL" in text, "exit code 0 hid a failure: %s" % text[-400:])
sheet = c.get("/api/trouble/events.csv", headers=H).get_data(as_text=True)
check("FAILED: " + MEM in sheet and len(sheet) < 200000, "CSV")
for con_ in [sc._db()]:
    con_.execute("UPDATE ts_cases SET status='open' WHERE target='rack08'"); con_.commit(); con_.close()
text, r = go(validation(), 0, **DO)
check(r["passed"] and r["outcome"] == "resolved", text[-300:])
VAL.clear()

# suggestions
rules = c.get("/api/trouble/config", headers=H).get_json()["failure_rules"]
area = lambda n: next((x["area"] for x in rules if any(w.lower() in n.lower() for w in x["words"])), None)
check([area(n) for n in (EROT, MEM, "Redfish SDR [System] LEAK Alert Health", "[LBB_AINIC] NETWORK ADAPTER #0 Firmware Version", "Redfish BMC Version", "lsusb Count")] ==
      ["AMC / accelerator firmware", "Memory", "Leak detection", "AINIC / network card", "BMC firmware", None], "areas")
for bad, says in (("x", "must be a list"), ([{"area": "a"}], "needs"), ([{"area": "a", "words": []}], "needs"), ([{"area": "a", "words": ["b"], "steps": ["nope"]}], "no fix step with the id"), ([{"area": "a", "words": ["b"], "steps": [["x"]]}], "list of step ids"), (["x"], "needs")):
    cfg_ = json.loads(json.dumps(sc.CFG)); cfg_["troubleshooting"]["failure_rules"] = bad
    check(says in " ".join(sc.validate_config(cfg_)), (bad, sc.validate_config(cfg_)))
print("troubleshooting API checks passed:", ok)
