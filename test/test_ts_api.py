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
check(len(r["actions"]["software"]) == 10 and len(r["actions"]["hardware"]) == 12 and r["max_rounds"] == 3 and r["feedback"]["min_length"] == 10, r)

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
print("troubleshooting API checks passed:", ok)
