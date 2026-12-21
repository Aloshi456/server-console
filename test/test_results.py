"""Honest results: what is recorded as passed, failed or not at all, and what may cut off a running command.
One-PC app with a real SSH connection to a test server started here. No network needed.
    python test/test_results.py        (from the repo root; runs gen.py first; needs paramiko + flask)"""
import contextlib
import copy
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not os.environ.get("SC_NO_GEN"):
    subprocess.check_call([sys.executable, os.path.join(ROOT, "gen.py")], stdout=subprocess.DEVNULL)
APP = os.path.join(ROOT, "out", "ServerConsole_Builder")
sys.path[:0] = [APP, os.path.dirname(os.path.abspath(__file__))]
import server_console as sc
from ssh_servers import Server
logging.getLogger("paramiko").setLevel(logging.CRITICAL)
sc.print = lambda *a, **k: None
TMP = tempfile.mkdtemp()
sc.KNOWN_HOSTS, sc.AUDIT_PATH, sc.HISTORY_DB = (os.path.join(TMP, n) for n in ("known_hosts", "audit.log", "history.db"))
ok = 0


def check(cond, msg=""):
    global ok
    assert cond, msg
    ok += 1


def until(fn, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.03)
    return False


# what the test server answers: command -> [(kind, bytes or seconds)], exit code. "sleep" waits until the connection or Stop ends it.
PLAN = {}
GOING = []


def on_exec(user, command, ch):
    steps, code = PLAN[command.decode()]
    time.sleep(0.05)
    ch.settimeout(20)
    for kind, x in steps:
        if kind == "out":
            ch.sendall(x)
        elif kind == "err":
            ch.sendall_stderr(x)
        elif kind == "wait":
            time.sleep(x)
        else:
            GOING.append(command)
            try:
                ch.recv(1)
            except OSError:
                pass
            GOING.remove(command)
            code = 130
    ch.send_exit_status(code)
    ch.close()


TARGET = Server({"tech": "pw"}, on_exec=on_exec)
CFG = json.load(open(os.path.join(APP, "config.json"), encoding="utf-8"))
CFG["server"].update(host="127.0.0.1", port=TARGET.port, username="tech", password="pw", gateway=None)
CFG["app"].update(technicians=[])
CFG["troubleshooting"]["tests"][0].update(test_command="TEST {target}", log_command="LOG {target}")
CFG["groups"] = [{"name": "T", "buttons": [{"label": "Err", "command": "ERR", "pty": False}, {"label": "Colour", "command": "COLOUR"}, {"label": "Long", "command": "LONG", "timeout": 0}]}]
check(sc.validate_config(CFG) == [], sc.validate_config(CFG))
sc.CFG, sc.CFG_ERRORS = CFG, []
sc.history_init(365)
sc.ts_init()
sc.SSH = sc.SSHManager(CFG["server"])
check(sc.SSH.connect(), sc.SSH.message)
H = {"X-Token": sc.TOKEN}


def web():
    return sc.app.test_client()


def run(button):
    r = web().post("/api/run", json={"button": button, "values": {}}, headers=H)
    return (r.get_data(as_text=True).split("\x1e") + [""])[:2]


def lastrun():
    return web().get("/api/history", headers=H).get_json()["runs"][0]


# ------------------------------------------------------------------ 1. output
PLAN["ERR"] = [("out", b"starting\n"), ("err", b"permission denied\n" * 3)], 1
text, end = run("g0b0")
check("permission denied" in text and json.loads(end)["exit"] == 1, "error text of a command without a terminal is missing: %r" % text)
check("permission denied" in web().get("/api/history/%d" % lastrun()["id"], headers=H).get_json()["output"], "and in History")
PLAN["ERR"] = [("err", b"x" * 1000 + b"\n") for _ in range(4000)], 0          # 4 MB would block a command nobody reads
text, end = run("g0b0")
check(json.loads(end)["exit"] == 0 and len(text) == 4000 * 1001, len(text))
RED, OFF = b"\x1b[1;31m", b"\x1b[0m"
for cut in range(1, len(RED)):
    PLAN["COLOUR"] = [("out", b"ok\n" + RED[:cut]), ("wait", 0.06), ("out", RED[cut:] + b"FAILED: P0 CHANNEL C value [a] does not match expected [b]" + OFF + b"\n")], 0
    text, _ = run("g0b1")
    check(text == "ok\nFAILED: P0 CHANNEL C value [a] does not match expected [b]\n", (cut, text))
PLAN["COLOUR"] = [("out", b"array[3"), ("wait", 0.05), ("out", b"1] and end \x1b[3")], 0
check(run("g0b1")[0] == "array[31] and end ", "normal text with brackets, and a code that never ends")

# ------------------------------------------------------------------ 2. Reconnect leaves a running command alone
PLAN["LONG"] = [("out", b"updating\n"), ("sleep", 0)], 0
done = []
t = threading.Thread(target=lambda: done.append(run("g0b2")))
t.start()
check(until(lambda: GOING), "did not start")
r = web().post("/api/reconnect", json={}, headers=H)
check(r.status_code == 409 and "still running" in r.get_json()["error"] and GOING and not done, r.get_data(as_text=True))
web().post("/api/stop", json={"job": next(iter(sc.JOBS))}, headers=H)
t.join(10)
check(json.loads(done[0][1])["stopped"] is True and web().post("/api/reconnect", json={}, headers=H).get_json()["state"] == "connected", "after it ended, Reconnect works")

# ------------------------------------------------------------------ 3. troubleshooting: what is recorded
STEP = {"software": ["bmc-reset"], "hardware": [], "feedback": "Reset the BMC, then ran it again."}
LINE = "FAILED: %s value [1] does not match expected [2]\n"
N = [0]


def log(fails=(), final=True, stamp=None):
    N[0] += 1
    body = "[2026-12-01 02:%02d:%02d] [INFO] start\n" % (N[0] // 60, N[0] % 60) if stamp is None else stamp
    body += "".join("SUCCESS: check %d value [1] matches expected [1]\n" % k for k in range(50)) + "".join(LINE % f for f in fails)
    if final:
        body += "Total: %d Success: 50 Failed: %d\n--- Final Results ---\nOverall Result   : %s\n---------------------\n" % (50 + len(fails), len(fails), "FAIL" if fails else "PASS")
    return body.encode()


def unit(name, test, logs, **extra):
    """Run the test on a unit. test, logs = (steps or bytes, exit code). Returns (text, end, active case or None)."""
    for cmd, (what, code) in (("TEST " + name, test), ("LOG " + name, logs)):
        PLAN[cmd] = ([("out", what)] if isinstance(what, bytes) else what), code
    r = web().post("/api/trouble/test", json=dict({"test": "rack-test", "target": name}, **extra), headers=H)
    text, end = (r.get_data(as_text=True).split("\x1e") + ["{}"])[:2]
    v = web().get("/api/trouble/case?test=rack-test&target=" + name, headers=H).get_json()
    return text, json.loads(end), v if v["status"] != "none" else None


for code in (126, 127):
    text, end, case = unit("rack01", (b"bash: validation_test: command not found\n", code), (log(["old failure"]), 0))
    check(case is None and "did not start" in text and "outcome" not in end and "passed" not in end and lastrun()["status"] == "error", (code, text, end))
text, end, case = unit("rack01", (b"", 1), (b"cat: /exports/rack01/logs/last_run.log: No such file or directory\n", 1))
check(case is None and "Could not read the log (exit code 1)" in text and "error" in end, "an error message became the fail log: %s" % text)
text, end, case = unit("rack01", (log(["A"]), 1), (b"cat: no such file\n", 1))
check(case and "FAILED: A" in case["fail_log"] and "cat:" not in case["fail_log"], "the output of the test itself is a complete log")
text, end, case = unit("rack02", (b"done\n", 0), (log(["DIMM_A2"], final=False), 0))
check(case is None and "passed" not in end and "the log says FAIL" in text, "the test says passed, the log (maybe an old one) says FAIL: %s" % text)
text, end, case = unit("rack02", (b"done\n", 0), (log(["DIMM_A2"]), 0))
check(case is None and "passed" not in end and "error" in end, "no case open yet: an old failing log must not open one either")
text, end, case = unit("rack02", (log(["DIMM_A2"], final=False), 1), (b"", 0))
check(case and "FAILED: DIMM_A2" in case["fail_log"], "an empty log: the output of the test counts")
text, end, case = unit("rack03", (log(["DIMM_A2"], final=False), 0), (b"plain words\n", 0))
check(case and end["passed"] is False and "FAILED: DIMM_A2" in case["fail_log"], "failed checks in the output of the test")
text, end, case = unit("rack04", (b"done\n", 0), (log(final=False), 0))
check(case is None and "passed" not in end and "stops before the final result" in text, "a log that stops halfway counted as passed")
text, end, case = unit("rack04", (b"done\n", 0), (log(), 0))
check(case is None and end["passed"] is True and "PASSED" in text, text[-300:])
text, end, case = unit("rack04", (b"done\n", 0), (b"no errors found\n", 1))
check(end["passed"] is True and "no log to read" in text, "a log command that finds nothing after a pass")
text, end, case = unit("rack04", (b"done\n", 0), (b"plain log, all fine\n", 0))
check(end["passed"] is True, "other kinds of logs")

same = log(["DIMM_A2"], stamp="[2026-12-01 09:09:09] [INFO] start\n")
text, end, case = unit("rack05", (b"", 1), (same, 0))
check(case and case["round"] == 1, text)
for code in (1, 0):
    text, end, case = unit("rack05", (b"", code), (same, 0), **STEP)
    check(case["round"] == 1 and case["rounds"] == [] and "did not write a new one" in text and "outcome" not in end, "the old log was compared with itself")
text, end, case = unit("rack05", (b"", 1), (log(["DIMM_A2"]), 0), **STEP)
check(end["outcome"] == "same" and case["round"] == 2, "a new log with the same failure is Option 1")
text, end, case = unit("rack05", (b"", 0), (log(), 0), **STEP)
check(end["outcome"] == "resolved" and case is None, text[-300:])

# a test without a log command, whose output shows its checks but no final block: a pass is a pass
lc = CFG["troubleshooting"]["tests"][0].pop("log_command")
text, end, case = unit("rack07", (log(final=False), 0), (b"", 0))
check(end.get("passed") is True and case is None, "a pass without a final block was not recorded: %s" % text[-200:])
text, end, case = unit("rack07", (log(["X"], final=False), 0), (b"", 0))
check(end.get("passed") is False and case, "but failed checks in it count")
CFG["troubleshooting"]["tests"][0]["log_command"] = lc

# Stop while the log is being read
got = []
t = threading.Thread(target=lambda: got.append(unit("rack06", (b"", 1), ([("out", log(["X"])), ("sleep", 0)], 0))))
t.start()
check(until(lambda: GOING), "the log is not being read")
t0 = time.time()
check(web().post("/api/stop", json={"job": next(iter(sc.JOBS))}, headers=H).get_json()["ok"], "stop")
t.join(15)
text, end, case = got[0]
check(case is None and end["stopped"] is True and "passed" not in end and "Stopped while the log was being read" in text and time.time() - t0 < 5, (text[-200:], end))
check(lastrun()["status"] == "stopped" and until(lambda: not GOING) and not sc.TS_RUNNING, "History, the log command, or the unit's lock")

# ------------------------------------------------------------------ 4. closing cases


def close(**b):
    r = web().post("/api/trouble/close", json=b, headers=H)
    return r.status_code, r.get_json()


def cases():
    return [c for c in web().get("/api/trouble/cases", headers=H).get_json()["cases"] if c["status"] in ("open", "escalated")]


check(close(case_id=next(c["id"] for c in cases() if c["target"] == "rack07"))[0] == 200, "the case of the test above")
ids = {c["target"]: c["id"] for c in cases()}
check(set(ids) == {"rack01", "rack02", "rack03"}, ids)
for bad in (999, "1 OR 1=1", [1], ids["rack01"] + 0.5):
    check(close(case_id=bad)[0] == 409, bad)
check(close()[0] == 400 and len(cases()) == 3, "nothing named")
code, r = close(test="rack-test", target="rack01", case_id=ids["rack01"])
check(code == 200 and r["case"]["status"] == "none" and r["case"]["last"]["status"] == "closed", r)
check(close(case_id=ids["rack01"])[0] == 409, "closed twice")
units = CFG["troubleshooting"]["tests"][0]["target"]["options"]
CFG["troubleshooting"]["tests"][0]["target"]["options"] = ["R-100"]                    # the real names replace the examples
code, r = close(test="rack-test", target="rack02", case_id=ids["rack02"])
check(code == 200 and r["case"] is None and [c["target"] for c in cases()] == ["rack03"], "a case on a unit that is gone")
CFG["troubleshooting"]["tests"][0]["target"]["options"] = units
sc.TS_RUNNING[("rack-test", "rack03")] = 1
check(close(case_id=ids["rack03"])[0] == 409, "closed under a running test")
sc.TS_RUNNING.clear()
CFG["troubleshooting"]["engineers"] = ["Eve"]
check(close(case_id=ids["rack03"])[0] == 403, "engineers only")
CFG["troubleshooting"]["engineers"] = []
check(close(case_id=ids["rack03"])[0] == 200 and cases() == [], "last one")

# ------------------------------------------------------------------ 5. settings with mistakes: the page works and says what is wrong
path = os.path.join(TMP, "config.json")


def load(cfg):
    with open(path, "w", encoding="utf-8") as f:
        f.write(cfg if isinstance(cfg, str) else json.dumps(cfg))
    sc.CFG, sc.CFG_ERRORS = sc.load_config(path)
    a, b = (web().get(x, headers=H) for x in ("/api/config", "/api/trouble/config"))
    run_ = web().post("/api/run", json={"button": "g0b0", "values": {}}, headers=H)
    return a.status_code, b.status_code, " ".join((a.get_json() or {}).get("errors", [])), run_.status_code


def but(change):
    x = copy.deepcopy(CFG)
    change(x)
    return x


T = lambda x: x["troubleshooting"]
B = lambda x: x["groups"][0]["buttons"][0]
for name, cfg, says in [
        ("not JSON", '{"server": 1,, }', "not valid JSON"), ("a list", "[1]", "must be a JSON object"), ("text", '"x"', "must be a JSON object"),
        ("server as text", but(lambda x: x.update(server="10.0.0.1")), "server"), ("app as text", but(lambda x: x.update(app="x")), '"app" must be'),
        ("buttons null", but(lambda x: x["groups"][0].update(buttons=None)), '"buttons" must be'), ("text in groups", but(lambda x: x["groups"].append("oops")), "must be an object"),
        ("text in buttons", but(lambda x: x["groups"][0]["buttons"].append("oops")), "must be an object"), ("groups as text", but(lambda x: x.update(groups="x")), '"groups" must be'),
        ("actions as text", but(lambda x: B(x).update(actions="x")), '"actions" must be'), ("options as number", but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "type": "select", "options": 5}])), "options"),
        ("bad failure rule", but(lambda x: T(x).update(failure_rules=[5, {"area": "a", "words": "x"}])), "Failure type 1"), ("rules as text", but(lambda x: T(x).update(failure_rules="x")), "must be a list"),
        ("target as text", but(lambda x: T(x)["tests"][0].update(target="rack")), '"target" needs'), ("engineers as number", but(lambda x: T(x).update(engineers=5)), "engineers must be"),
        ("history_days as text", but(lambda x: x["app"].update(history_days="a year")), "history_days"), ("port as text", but(lambda x: x["app"].update(port="80x")), "app.port"),
        ("max_length as text", but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "max_length": "40 chars"}])), "max_length must be"),
        ("max_length 0", but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "max_length": 0}])), "max_length must be"),
        ("test timeout as text", but(lambda x: T(x)["tests"][0].update(timeout="5m")), "timeout must be a number"),
        ("test timeout below 0", but(lambda x: T(x)["tests"][0].update(timeout=-1)), "timeout must be a number"),
        ("raw on a text box", but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "raw": True}])), '"raw" is'),
        ]:
    a, b, errs, r = load(cfg)
    check(a == 200 and b == 200 and says in errs and r in (400, 503), (name, a, b, errs, r))
    check(sc.app_number("history_days", 365) in (365, 0) and sc.app_number("port", 5000) == 5000, name)
# values that go into commands as written: an older config.json keeps working (with a note); the Admin page requires them plain
for name, cfg, says in [("choice with a space", but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "type": "select", "options": ["one two"]}])), "one two"),
                        ("choice with ;", but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "type": "select", "options": [{"label": "x", "value": "a;reboot"}]}])), "a;reboot"),
                        ("pattern without raw, as in 3.2", but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "type": "select", "options": ["*rack*"]}])), "*rack*"),
                        ("unit with a space", but(lambda x: T(x)["tests"][0]["target"].update(options=["Rack 01"])), "Rack 01 = rack01"),
                        ("unit with ;", but(lambda x: T(x)["tests"][0]["target"].update(options=[{"label": "a", "value": "a;b"}])), "a;b")]:
    a, b, errs, r = load(cfg)
    notes = " ".join(sc.plain_values(sc.CFG))
    check((a, b, errs) == (200, 200, "") and says in notes and "has a space or a special character" in notes, (name, errs, notes))
a, b, errs, r = load(but(lambda x: B(x).update(command="{a}", inputs=[{"name": "a", "type": "select", "raw": True, "options": ["*rack*"]}])))
check((a, b, errs) == (200, 200, "") and sc.plain_values(sc.CFG) == [], "patterns with raw")
check(sc.plain_values(json.load(open(os.path.join(APP, "config.json"), encoding="utf-8"))) == [], "the config we ship")
a, b, errs, r = load(but(lambda x: T(x)["tests"][0]["target"].update(options=[{"label": "Rack 01", "value": "rack01"}])))
check(errs == "", errs)

# started by Windows with settings that can't be read
svc = os.path.join(TMP, "svc")
os.makedirs(svc)
with open(os.path.join(ROOT, "out", "ServerConsole_Server", "server_console.py"), encoding="utf-8") as f, open(os.path.join(svc, "server_console.py"), "w", encoding="utf-8") as g:
    g.write(f.read())
for text, says in (('{"hosting": {} "server": {}}', "not valid JSON"), ('{"server": {"host": "x"}}', "hosting")):
    with open(os.path.join(svc, "config.json"), "w") as f:
        f.write(text)
    r = subprocess.run([sys.executable, "-B", os.path.join(svc, "server_console.py"), "--service"], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    said = open(os.path.join(svc, "data", "server.log"), encoding="utf-8").read()
    check(r.returncode == 2 and says in said and "did not start" in said, (r.returncode, said, r.stderr[-300:]))
print("results and settings checks passed:", ok)
