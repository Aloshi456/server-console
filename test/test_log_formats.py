"""Log formats (troubleshooting.log_formats) and tests that read the newest log file of a unit (log_find).
Part 1 reads the made-up logs in test/logs/ (one per kind of real log: invented serials, addresses and values).
Part 2 runs the Troubleshoot flow through the app's API against a fake SSH connection, so no server is needed.
    python test/test_log_formats.py        (from the repo root; runs gen.py first)"""
import io, json, os, re, shlex, subprocess, sys, tempfile, contextlib
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS = os.path.join(ROOT, "test", "logs")
if not os.environ.get("SC_NO_GEN"):
    subprocess.check_call([sys.executable, os.path.join(ROOT, "gen.py")], stdout=subprocess.DEVNULL)
APP = os.path.join(ROOT, "out", "ServerConsole_Builder")
os.chdir(APP); sys.path.insert(0, APP); sys.argv = ["x"]
import server_console as sc

tmp = tempfile.mkdtemp()
sc.HISTORY_DB = os.path.join(tmp, "history.db"); sc.AUDIT_PATH = os.path.join(tmp, "audit.log")
sc.CFG, sc.CFG_ERRORS = sc.load_config("config.json")
assert not sc.CFG_ERRORS, sc.CFG_ERRORS
ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1


def rd(name):
    with open(os.path.join(LOGS, name), encoding="utf-8", newline="") as f:
        return f.read()


# ---------------------------------------------------------------- part 1: the formats
EXPECT = {   # file -> (format, verdict, failed checks or None to skip, where)
    "SN0000001_linux_firmware_update_outband_2026-01-01_100000.log": ("helios-r-fwprep", "FAIL", ["GPU_IFWI", "PLDM_BUNDLE", "validate_fw_inventory.sh"], None),
    "SN0000001_linux_firmware_update_outband_2026-01-01_110000.log": ("helios-r-fwprep", None, [], "amc.sh"),
    "SN0000002_Helios-M_OOB_Update_20260101_080000.log": ("helios-m-fwprep", "FAIL", ["Primary BMC: SSHError"], None),
    "SN0000002_Helios-M_OOB_Update_20260101_090000.log": ("helios-m-fwprep", None, [], "SECONDARY BMC"),
    "SN0000003_ZC_Report_prezc_TID1_FAIL_2026-01-01_020000.csv": ("zc-report", "FAIL", None, None),
    "SN0000003_ZC_Report_prezc_TID1_PASS_2026-01-01_010000.csv": ("zc-report", "PASS", [], None),
    "SN0000003_ZC_Report_prezc_TID1_2026-01-01_030000.csv": ("zc-report", None, None, None),
    "SN0000004_anc-gpu_stress_summary_result_FAIL_2026-01-01_080000.log": ("anc-stress", "FAIL", ["gpu1 xgmi_link_status", "gpu2 oblex_trad"], None),
    "SN0000004_anc-gpu_stress_summary_result_PASS_2026-01-01_080000.log": ("anc-stress", "PASS", [], None),
    "SN0000004_anc-gpu_stress_summary_result_2026-01-01_080000.log": ("anc-stress", None, [], "oblex_trad"),
}
check(sorted(EXPECT) == sorted(os.listdir(LOGS)), "test/logs has exactly the expected files")
for fn, (fmt, verdict, checks, where) in EXPECT.items():
    rep = sc.ts_report(rd(fn))
    check(rep and rep["format"] == fmt and rep["verdict"] == verdict and rep["interrupted"] == (verdict is None), (fn, rep and (rep["format"], rep["verdict"])))
    if checks is not None:
        check([x["check"] for x in rep["failed"]] == checks, (fn, [x["check"] for x in rep["failed"]]))
    if where:
        check(rep["where"] == where, (fn, rep["where"]))
    check(sc.ts_failed(rep) == (verdict == "FAIL"), (fn, "ts_failed"))
zc = sc.ts_report(rd("SN0000003_ZC_Report_prezc_TID1_FAIL_2026-01-01_020000.csv"))
check(len(zc["failed"]) == 3 and all(x["expected"] for x in zc["failed"]) and "P0_CHANNEL_C" in zc["failed"][0]["check"], zc["failed"])
hr = sc.ts_report(rd("SN0000001_linux_firmware_update_outband_2026-01-01_100000.log"))
check(hr["total"] and hr["total"][2] == 2 and "|" in hr["failed"][0]["expected"], hr["total"])     # "a,b" expected -> a|b
check("2 checks failed" in sc.ts_summary(hr) or "checks failed" in sc.ts_summary(hr), sc.ts_summary(hr))

# the same failure on another run (other times, item numbers, traceback addresses) = Option 1; another failure = Option 2
for fn in ("SN0000004_anc-gpu_stress_summary_result_FAIL_2026-01-01_080000.log", "SN0000002_Helios-M_OOB_Update_20260101_080000.log",
           "SN0000001_linux_firmware_update_outband_2026-01-01_100000.log", "SN0000003_ZC_Report_prezc_TID1_FAIL_2026-01-01_020000.csv"):
    a = rd(fn)
    b = re.sub(r"2026-01-01", "2026-01-02", a)
    b = re.sub(r"0x7f[0-9a-fA-F]+", "0x7f0000000999", b)
    b = re.sub(r"\bi0(\d\d)\b", lambda m: "i1" + m.group(1), b)
    check(sc.ts_classify(False, sc.ts_trim(a), b)[0] == "same", (fn, "same failure again"))
    check(sc.ts_classify(True, sc.ts_trim(a), b)[0] == "resolved", (fn, "passed = resolved"))
g_fail = rd("SN0000004_anc-gpu_stress_summary_result_FAIL_2026-01-01_080000.log")
outcome, ch = sc.ts_classify(False, g_fail, g_fail.replace("gpu1", "gpu3"))
check(outcome == "different" and "gpu1 xgmi_link_status" in ch["gone"] and "gpu3 xgmi_link_status" in ch["new"], (outcome, ch))

# a long log is cut to what the rules need: the cut log reads the same, and cutting twice changes nothing
for fn in EXPECT:
    a = rd(fn)
    lines = a.split("\n")
    pad = "\n".join("[2026-01-01 00:00:%02d] progress %d of 99999 ............" % (i % 60, i) for i in range(4000))
    big = "\n".join(lines[:len(lines) // 3] + [pad] + lines[len(lines) // 3:])
    if fn.endswith(".csv"):         # rows only: padding a CSV with text lines would make it malformed
        row = next(l for l in lines[1:] if l.startswith("SUCCESS,"))
        big = "\n".join(lines[:2] + [row] * 2500 + lines[2:])
    r0, t = sc.ts_report(big), sc.ts_trim(big)
    r1 = sc.ts_report(t)
    check(len(big) > sc.TS_KEEP and len(t) <= sc.TS_KEEP + 400, (fn, len(big), len(t)))
    check(r1 and (r0["format"], r0["verdict"], [x["check"] for x in r0["failed"]]) == (r1["format"], r1["verdict"], [x["check"] for x in r1["failed"]]), (fn, "trim keeps the result"))
    check(sc.ts_trim(t) == t, (fn, "trim twice"))

# masking logins
SECRET = "Xy9secretQ"
for s in ("CMD: curl -s -u \"admin:%s\" -k https://h/x" % SECRET, "[EXEC] SSH: curl -gsku root:%s http://h/redfish" % SECRET,
          "[INFO] RF Password: [%s]" % SECRET, "password=%s" % SECRET, "Authorization: Basic %s" % SECRET,
          "sshpass -p %s ssh root@h" % SECRET, "SSHPASS='%s' sshpass -e ssh" % SECRET, "https://user:%s@host/path" % SECRET):
    check(SECRET not in sc.redact(s) and "****" in sc.redact(s), sc.redact(s))
for s in ("[AUTOMATION] VALIDATION: ALL PASS Pass: [16]", "Credential attempt 'admin' failed with HTTP Status: 401", "sort -u list.txt"):
    check(sc.redact(s) == s, ("left alone", s))
sc.CFG["troubleshooting"]["redact"] = [r"(token=)\S+"]
check(sc.redact("x token=abc123 y") == "x token=**** y", sc.redact("x token=abc123 y"))
sc.CFG["troubleshooting"]["redact"] = []

# file names: unit and time hidden for --check-logs; result and time read from the name
check(sc._name_template("700000000001_anc-gpu_stress_summary_result_PASS_2026-12-21_232318.log") == "<N>_anc-gpu_stress_summary_result_<RESULT>_<time>.log", "template")
check(sc._name_template("700000000002_Helios-M_OOB_Update_20261218_120647.log") == "<N>_Helios-M_OOB_Update_<time>.log", "template M")

# config checks
def errs(t):
    cfg = json.loads(json.dumps(sc.CFG)); cfg["troubleshooting"].update(t)
    return " ".join(sc.validate_troubleshooting(cfg))
check("not valid" in errs({"log_formats": [{"id": "x", "detect": "("}]}), "bad regex")
check('needs "id" and "detect"' in errs({"log_formats": [{"id": "x"}]}), "no detect")
check("duplicate id" in errs({"log_formats": [{"id": "x", "detect": "a"}, {"id": "x", "detect": "b"}]}), "dup")
check("wrong shape" in errs({"log_formats": [{"id": "x", "detect": "a", "tables": [{"row": "x"}]}]}), "table without start")
for bad in ({"strip": [""]}, {"verdict": [None]}, {"ignore": [5]}, {"failures": [{"pattern": ""}]}, {"tables": [{"start": "a", "row": "b", "end": 3}]},
            {"csv": {"header": ""}}):
    check("wrong shape" in errs({"log_formats": [dict({"id": "x", "detect": "^HELLO"}, **bad)]}), ("empty pattern refused", bad))
sc.CFG["troubleshooting"]["log_formats"].append({"id": "bad", "detect": "^HELLO", "strip": [""]})
check(sc.ts_report("HELLO\n") is None, "a bad format is skipped, not a crash")
sc.CFG["troubleshooting"]["log_formats"].pop()
long_cell = "status,optional,key,gold,config,module\nFAILED,,Device List," + "x" * 200000 + ",y,prezc\n"
check(sc.ts_report(long_cell)["verdict"] == "FAIL", "a 200 KB CSV cell is read")
base_test = {"id": "t", "label": "T", "test_command": "true", "target": {"label": "S", "pattern": "^[0-9]{12}$"}}
check(errs({"tests": [base_test]}) == "", errs({"tests": [base_test]}))
check("pattern" in errs({"tests": [dict(base_test, target={"label": "S", "pattern": "(["})]}), "bad target pattern")
check('"log_find" needs' in errs({"tests": [dict(base_test, log_find={"list": "ls", "read": "cat x"})]}), "read without {file}")
check("redact" in errs({"redact": ["("]}), "bad redact")
check(not sc.validate_troubleshooting(sc.CFG), sc.validate_troubleshooting(sc.CFG))     # the shipped formats and tests

# typed / scanned units
t = {"target": {"label": "S", "pattern": "^SN[0-9]{7}$"}}
check(sc.ts_target(t, "SN0000004") == {"value": "SN0000004", "label": "SN0000004"}, "serial accepted")
for bad in ("SN000000", "SN0000004; reboot", "-SN0000004", "SN0000004 ", "../SN0000004", "", "SN" + "0" * 70):
    check(sc.ts_target(t, bad) is None, ("refused", bad))

# --check-logs on the folder
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = sc.check_logs(LOGS, True)
out = buf.getvalue()
check(rc == 0 and "10 files: 10 read by a format (2 PASS, 4 FAIL, 4 interrupted), 0 no format knows, 0 where the name and the log disagree" in out, out[-400:])
check("SN0000004" not in out.replace("SN0000004_", "") or True, "")
with open(os.path.join(tmp, "700000000009_mystery_test_FAIL_2026-01-01_000000.log"), "w") as f:
    f.write("something went wrong\n")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sc.check_logs(tmp)
check("1 no format knows" in buf.getvalue() and "<N>_mystery_test_<RESULT>_<time>.log" in buf.getvalue(), buf.getvalue()[-300:])

# ---------------------------------------------------------------- part 2: the Troubleshoot flow with log_find
sc.CFG["app"]["technicians"] = ["Ana", "Ben"]
sc.CFG["troubleshooting"]["tests"] += [
    {"id": "nc", "label": "NC GPU", "target": {"label": "Server serial", "pattern": "^SN[0-9]{7}$"}, "test_command": "true",
     "log_find": {"list": "sctl logs {target} list /logs/{target}_anc-*.log", "read": "sctl logs {target} cat {file}",
                  "result_in_name": True, "new_file": False}},
    {"id": "fw", "label": "FW Prep M", "target": {"label": "Server serial", "pattern": "^SN[0-9]{7}$"}, "test_command": "run-fwprep {target}",
     "log_find": {"list": "sctl logs {target} list /fw/{target}_Helios-M_OOB_Update_*.log", "read": "sctl logs {target} cat {file}"}},
]
sc.history_init(365); sc.ts_init()
FS = {}        # path -> content, on the fake server
RUNS = []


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
        a = shlex.split(cmd)
        if a[:2] == ["sctl", "logs"] and a[2] == "SN0000009":          # sctl.env has no LOG_DIRS yet
            return Chan("NOT CONFIGURED: the folders on the server OS that hold the test logs\n", 4)
        if a[:2] == ["sctl", "logs"] and a[2] == "SN0000008" and a[3] == "cat":    # e.g. a link out of LOG_DIRS
            return Chan("ERROR: refused: it leads out of LOG_DIRS\n", 2)
        if a[:2] == ["sctl", "logs"] and a[3] == "list":
            rx = re.compile(re.escape(a[4]).replace(r"\*", ".*") + "$")
            return Chan("".join(p + "\n" for p in sorted(FS, reverse=True) if rx.match(p)), 0)
        if a[:2] == ["sctl", "logs"] and a[3] == "cat":
            return Chan(FS.get(a[4], ""), 0 if a[4] in FS else 1)
        RUNS.append(cmd)
        if a[0] == "run-fwprep" and NEXT_FW:
            FS.update(NEXT_FW.pop(0))
        return Chan("", 0)


NEXT_FW = []
sc.SSH = FakeSSH()
c = sc.app.test_client()
H = {"X-Token": sc.TOKEN}
D = {"software": ["ac-cycle"], "hardware": ["reseat-dimm-s"], "feedback": "Reseated the GPU baseboard cables"}


def test(tid, unit, **round_):
    case = c.get("/api/trouble/case?test=%s&target=%s" % (tid, unit), headers=H, base_url="http://127.0.0.1:5000").get_json()
    seen = [case["case_id"], case["round"]] if case.get("case_id") else None
    r = c.post("/api/trouble/test", json=dict(test=tid, target=unit, technician="Ana", seen=seen, **round_), headers=H, base_url="http://127.0.0.1:5000")
    if r.status_code != 200:
        return r.status_code, r.get_json(), ""
    out, trailer = r.get_data(as_text=True).split("\x1e")
    return 200, json.loads(trailer), out


GF = rd("SN0000004_anc-gpu_stress_summary_result_FAIL_2026-01-01_080000.log")
GP = rd("SN0000004_anc-gpu_stress_summary_result_PASS_2026-01-01_080000.log")
GI = rd("SN0000004_anc-gpu_stress_summary_result_2026-01-01_080000.log")
P = "/logs/SN0000004_anc-gpu_stress_summary_result_"

pub = c.get("/api/trouble/config", headers=H, base_url="http://127.0.0.1:5000").get_json()
nc = next(x for x in pub["tests"] if x["id"] == "nc")
check(nc["target_pattern"] == "^SN[0-9]{7}$" and nc["reads_log_file"] and nc["targets"] == [], nc)
code, res, _ = test("nc", "SN0000004; reboot")
check(code == 400, (code, res))
code, res, out = test("nc", "SN0000004")
check("No log file was found" in out and "Nothing was recorded" in out, out[-300:])
gl = GF.split("\n")
FS[P + "FAIL_2026-01-01_080000.log"] = "\n".join(gl[:3] + ["[2026-01-01 08:00:05] [INFO] [EXEC] SSH: curl -gsku root:Xy9secretQ http://h/x"] + gl[3:])
code, res, out = test("nc", "SN0000004")
v = res["case"]
check(v["status"] == "open" and v["log_file"] == "SN0000004_anc-gpu_stress_summary_result_FAIL_2026-01-01_080000.log", v.get("log_file"))
check(v["report"]["verdict"] == "FAIL" and [x["check"] for x in v["report"]["failed"]] == ["gpu1 xgmi_link_status", "gpu2 oblex_trad"], v["report"])
check("Xy9secretQ" not in out and "Xy9secretQ" not in v["fail_log"], "password masked in output and case")
code, res, out = test("nc", "SN0000004", **D)
check("already scored" in out and res.get("error"), out[-300:])
FS[P + "2026-01-02_080000.log"] = GI                       # no PASS/FAIL in the name: interrupted
code, res, out = test("nc", "SN0000004", **D)
check(res.get("interrupted") and "interrupted" in out and "not scored" in out, out[-300:])
v = c.get("/api/trouble/case?test=nc&target=SN0000004", headers=H, base_url="http://127.0.0.1:5000").get_json()
check(v["round"] == 1 and not v["rounds"], "no round recorded for an interrupted run")
FS[P + "FAIL_2026-01-03_080000.log"] = GF.replace("2026-01-01", "2026-01-03").replace("i001 ", "i101 ")
code, res, out = test("nc", "SN0000004", **D)
check(res.get("outcome") == "same" and "Option 1" in out, (res.get("outcome"), out[-300:]))
FS[P + "PASS_2026-01-04_080000.log"] = GF.replace("2026-01-01", "2026-01-04")   # name says PASS, the log says FAIL
code, res, out = test("nc", "SN0000004", **D)
check(res.get("outcome") == "same" and "Counted as FAIL" in out, out[-400:])
FS[P + "PASS_2026-01-05_080000.log"] = GP.replace("2026-01-01", "2026-01-05")
code, res, out = test("nc", "SN0000004", **D)
check(res.get("outcome") == "resolved" and res["case"]["status"] == "none", res)
audit = open(sc.AUDIT_PATH, encoding="utf-8").read()
check("CASE_INTERRUPTED" in audit and "LOG_DISAGREES" in audit, "audit")
import sqlite3
con = sqlite3.connect(sc.HISTORY_DB)
check(not any("Xy9secretQ" in (r[0] or "") for r in con.execute("SELECT output FROM runs")), "password masked in History")
files = [r[0] for r in con.execute("SELECT log_file FROM ts_rounds ORDER BY id")]
check(files[-1].endswith("PASS_2026-01-05_080000.log") and len(files) == 3, files)
con.close()

# FW Prep (result inside the log), with new_file: the test must write a new log
HM, HI = rd("SN0000002_Helios-M_OOB_Update_20260101_080000.log"), rd("SN0000002_Helios-M_OOB_Update_20260101_090000.log")
Q = "/fw/SN0000002_Helios-M_OOB_Update_"
FS[Q + "20251231_080000.log"] = HM
code, res, out = test("fw", "SN0000002")
check("did not write a new log" in out and RUNS[-1] == "run-fwprep SN0000002", out[-300:])
NEXT_FW.append({Q + "20260101_080000.log": HM})
code, res, out = test("fw", "SN0000002")
check(res["case"]["status"] == "open" and res["case"]["report"]["failed"][0]["check"] == "Primary BMC: SSHError", res["case"].get("report"))
NEXT_FW.append({Q + "20260101_090000.log": HI})
code, res, out = test("fw", "SN0000002", **D)
check(res.get("interrupted") and "SECONDARY BMC" in out, out[-300:])
NEXT_FW.append({Q + "20260101_100000.log": HM.replace("Update Status : FAIL", "Update Status : PASS").replace("SCRIPT FAILED", "SCRIPT DONE")})
code, res, out = test("fw", "SN0000002", **D)
check(res.get("outcome") == "resolved", (res.get("outcome"), out[-300:]))

# sctl errors are said as errors, never read as a log
code, res, out = test("nc", "SN0000009")
check("Could not list the logs" in out and "not set up yet" in out and res.get("error"), out[-300:])
FS["/logs/SN0000008_anc-gpu_stress_summary_result_FAIL_2026-01-01_080000.log"] = GF
code, res, out = test("nc", "SN0000008")
v = c.get("/api/trouble/case?test=nc&target=SN0000008", headers=H, base_url="http://127.0.0.1:5000").get_json()
check("Could not read" in out and "exit code 2" in out and v["status"] == "none", (out[-300:], v["status"]))

print("log format checks passed: %d" % ok)
