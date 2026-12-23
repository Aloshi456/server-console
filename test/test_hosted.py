"""Hosted mode: several technicians signed in at once over real HTTPS, each through a real SSH gateway to a real
SSH server (all started here, on 127.0.0.1). No network needed.
    python test/test_hosted.py        (from the repo root; runs gen.py first; needs paramiko + flask)"""
import concurrent.futures as cf
import contextlib
import copy
import http.client
import io
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not os.environ.get("SC_NO_GEN"):      # set it after one gen.py run to run several tests at once
    subprocess.check_call([sys.executable, os.path.join(ROOT, "gen.py")], stdout=subprocess.DEVNULL)
APP = os.path.join(ROOT, "out", "ServerConsole_Server")
sys.path.insert(0, APP)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import logging
import server_console as sc
from https_browser import Browser
from ssh_servers import Server, free_port
logging.getLogger("paramiko").setLevel(logging.CRITICAL)     # the test servers' expected disconnects are not errors

TMP = tempfile.mkdtemp()
sc.KNOWN_HOSTS, sc.AUDIT_PATH, sc.HISTORY_DB = (os.path.join(TMP, n) for n in ("known_hosts", "audit.log", "history.db"))
ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1


def until(fn, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


# ------------------------------------------------------------------ what the fake server does with a command
SAYS = [b"started\n"]            # what a command that keeps running prints first


def on_exec(user, command, ch):
    cmd = command.decode()
    time.sleep(0.05)                # the "exec accepted" reply has to go out first
    if "SLEEP" in cmd:
        ch.sendall(SAYS[0])
        ch.settimeout(40)
        try:
            ch.recv(1)              # Ctrl+C, or the connection closes
        except socket.timeout:
            pass
        ch.send_exit_status(130)
    elif "FLOOD" in cmd:
        for _ in range(4000):
            ch.sendall(b"x" * 8000 + b"\n")
        ch.send_exit_status(0)
    elif "last_run.log" in cmd and LOG_DROPS:
        LOG_DROPS.pop()
        ch.sendall(b"half a li")
        TARGET.drop_all()
    elif "last_run.log" in cmd:
        ch.sendall(b"ERROR memtest FAIL: DIMM_A2 uncorrectable\n" * 3)
        ch.send_exit_status(0)
    elif "summary.txt" in cmd:
        time.sleep(0.6)
        ch.send_exit_status(1)
    else:
        time.sleep(0.02)
        ch.sendall(("%s ran %s\n" % (user, cmd)).encode())
        ch.send_exit_status(0)
    ch.close()


LOG_DROPS = []                      # one entry = the connection drops while the next log is read
PEOPLE = {"ana": "ana-pw", "Ben": "ben-pw", "cy": "cy-pw", **{"t%02d" % i: "pw%02d" % i for i in range(12)}}
TARGET = Server(PEOPLE, on_exec=on_exec)
VM = Server({**{u.lower() + "-vm": p + "-vm" for u, p in PEOPLE.items()}, "ana": "ana-vm"}, forward=True)
PORT = free_port()
CFG = json.load(open(os.path.join(APP, "config.json"), encoding="utf-8"))
check(sc.validate_config(CFG) == [], sc.validate_config(CFG))
CFG["hosting"].update(hostnames=["localhost", "127.0.0.1"], port=PORT, bind="127.0.0.1",
                      cert_file=os.path.join(TMP, "cert.pem"), key_file=os.path.join(TMP, "key.pem"), data_dir=os.path.join(TMP, "data"))
CFG["server"].update(host="127.0.0.1", port=TARGET.port, gateway={"host": "127.0.0.1", "port": VM.port, "auth": "password", "name": "VM <1>"})
CFG["groups"].append({"name": "T", "buttons": [{"label": "Sleep", "command": "SLEEP", "timeout": 0}, {"label": "Flood", "command": "FLOOD"},
                                               {"label": "Echo", "command": "echo hello"}]})
G = "g%db" % (len(CFG["groups"]) - 1)

# ------------------------------------------------------------------ 1. config checks


def problems(**hosting):
    c = copy.deepcopy(CFG)
    c["hosting"].update(hosting)
    return " ".join(sc.validate_config(c))


check(sc.validate_config(CFG) == [], sc.validate_config(CFG))
check("allowed_user is not a setting" in problems(allowed_user=["ana"]), "typo accepted")
check("hostnames" in problems(hostnames=[]), "empty hostnames accepted")
check("idle_minutes" in problems(idle_minutes=0) and "port" in problems(port="443"), "bad numbers accepted")
for section, extra in (("server", {"password": "x"}), ("server", {"auth": "key", "key_file": "k"}), ("gateway", {"password": "x"})):
    c = copy.deepcopy(CFG)
    (c["server"] if section == "server" else c["server"]["gateway"]).update(extra)
    check("signs in with their own password" in " ".join(sc.validate_config(c)), (section, extra))
c = copy.deepcopy(CFG)
c["hosting"] = None
check("username is missing" in " ".join(sc.validate_config(c)), "one-PC mode must still need a username")

# ------------------------------------------------------------------ 2. start: certificate, server
sc.CFG, sc.CFG_ERRORS = CFG, []
H = sc.hosting_cfg(CFG)
with contextlib.redirect_stdout(io.StringIO()) as out:
    check(sc.serve_hosted(H) == 1 and "certificate" in out.getvalue(), "must not start without a certificate")
    check(sc.make_cert(H) == 0, out.getvalue())
    check(sc.make_cert(H) == 1, "an existing certificate must not be overwritten")
sc.HOSTING = H
sc.history_init(365)
sc.ts_init()
WEB = sc._HttpsServer("127.0.0.1", PORT, sc.app, sc.tls_context(H))
threading.Thread(target=WEB.serve_forever, daemon=True).start()
TLS = ssl.create_default_context(cafile=H["cert_file"])      # checks the certificate and the name for real


Browser.port, Browser.tls = PORT, TLS


def session(b):
    return sc.get_session(b.cookie.split("=", 1)[1])


# ------------------------------------------------------------------ 3. nobody signed in
b = Browser()
r = b.open("GET", "/")
check(r.status == 302 and r.getheader("Location") == "/login", (r.status, r.getheaders()))
for path in ("/api/config", "/api/status", "/api/history", "/api/history.csv", "/api/history/1", "/api/trouble/events.csv", "/api/trouble/cases", "/nothing"):
    check(b.open("GET", path).status == 401, path)
for path in ("/api/run", "/api/stop", "/api/connect", "/api/reconnect", "/api/logout", "/api/trouble/test", "/api/trouble/close"):
    check(b.open("POST", path, {}).status == 401, path)
check(b.open("GET", "/api/history?token=" + sc.TOKEN, headers={"X-Token": sc.TOKEN}).status == 401, "the one-PC token must not work")
check(b.open("GET", "/login", host="evil.example").status == 403, "wrong Host accepted")
r = b.open("GET", "/login")
check(r.status == 200 and "VM &lt;1&gt; login" in r.text and "__" not in r.text.replace("__Host", ""), "login page")
check("frame-ancestors 'none'" in r.getheader("Content-Security-Policy"), "no CSP")
check(b.open("POST", "/api/login", b"username=ana&password=ana-pw", {"Content-Type": "application/x-www-form-urlencoded"}).status == 400, "form login accepted")
for bad in ({}, {"username": "ana"}, {"username": ["ana"], "password": "x"}, {"username": "ana", "password": "x"}, {"username": "ana", "password": "x", "gateways": [{"password": 5}]},
            {"username": "a|b\nx", "password": "x", "gateways": [{"password": "y"}]}, [1]):
    check(b.open("POST", "/api/login", bad).status == 400, bad)

# ------------------------------------------------------------------ 4. unconfirmed servers get no passwords; --trust
r = b.login("ana", "ana-pw")
check(r.status == 502 and "not been confirmed" in r.json["error"], (r.status, r.json))
check(VM.attempts == [] and TARGET.attempts == [], "a password was sent to an unconfirmed server")
answers, asked = [], []
sc.input = lambda p="": (asked.append(p), answers.pop(0))[1]
real_getpass, sc.getpass.getpass = sc.getpass.getpass, lambda p="": answers.pop(0)
with contextlib.redirect_stdout(io.StringIO()) as out:
    answers[:] = ["ana", "ana-pw", "ana-vm", "ana-pw-vm", "no"]
    check(sc.trust_servers(CFG) == 1 and VM.attempts == [], "refused key was used")
    answers[:] = ["ana", "ana-pw", "ana-vm", "ana-pw-vm", "yes", "yes"]
    check(sc.trust_servers(CFG) == 0 and "SHA256:" in out.getvalue(), out.getvalue())
sc.getpass.getpass = real_getpass
del sc.input
check(len(open(sc.KNOWN_HOSTS).read().strip().splitlines()) == 2, "known_hosts")

# ------------------------------------------------------------------ 5. wrong passwords
sc.LIMITER = sc.LoginLimiter()
r = b.login("ana", "WRONG-SECRET")
check(r.status == 401 and "Wrong username or password" in r.json["error"], r.json)
r = b.login("ana", "ana-pw", vm_pw="WRONG-SECRET")
check(r.status == 401 and "gateway" in r.json["error"], r.json)
b.login("ana", "WRONG-SECRET", vm_pw="ana-pw-vm")
b.login("ANA", "WRONG-SECRET", vm_user="ana-vm", vm_pw="ana-pw-vm")
n = len(VM.attempts)
r = b.login("ana", "ana-pw")
check(r.status == 429 and len(VM.attempts) == n, ("limit", r.status, r.json))
sc.LIMITER = sc.LoginLimiter()
with cf.ThreadPoolExecutor(8) as ex:             # guesses sent at the same time must not slip past the limit
    codes = sorted(x.status for x in ex.map(lambda i: Browser().login("cy", "guess%d" % i, vm_pw="cy-pw-vm"), range(8)))
check(codes == [401] * 4 + [429] * 4, codes)
sc.LIMITER = sc.LoginLimiter()
n = VM.attempts.count("ana-vm")                  # another name in the first box must not give more tries on Ana's VM account
codes = [Browser().login("u%d" % i, "x", vm_user=v, vm_pw="guess").status for i, v in enumerate(["ana-vm", "ANA-VM", "CORP\\ana-vm", "ana-vm@corp.com", "ana-vm", "Ana-VM"])]
check(codes == [401] * 4 + [429] * 2 and VM.attempts.count("ana-vm") - n <= 4, codes)
sc.LIMITER = sc.LoginLimiter()
check(b.login("ana", "\ud800").status == 400 and VM.live() == 0, "unsendable password")
VM.auth_drops = 1                                # the network fails during the login: not a wrong password
r = b.login("ana", "ana-pw")
check(r.status == 502 and "dropped during the login" in r.json["error"], (r.status, r.json))
real, sc.paramiko.Transport.open_channel = sc.paramiko.Transport.open_channel, lambda *a, **k: 1 / 0
sc.app.testing = False
r = b.login("ana", "ana-pw")
sc.paramiko.Transport.open_channel = real
check(r.status == 500 and until(lambda: VM.live() == 0) and sc.LOGIN_SLOTS._value == 10, "a crash during the login left a connection open")
sc.LIMITER = sc.LoginLimiter()

# ------------------------------------------------------------------ 6. two people, two connections
ana, ben = Browser(), Browser()
check(ana.login("ana", "ana-pw").status == 200, "ana")
check(ben.login("Ben", "ben-pw").status == 200, "ben")
check(all(x in ana.set_cookie for x in ("__Host-sc=", "Secure", "HttpOnly", "SameSite=Strict", "Path=/")), ana.set_cookie)
check(ana.token != ben.token and ana.cookie != ben.cookie and ana.token not in ana.cookie, "tokens")
check(TARGET.live() == 2 and VM.live() == 2, (TARGET.live(), VM.live()))
cfg = ben.open("GET", "/api/config")
check(cfg.json["app"] == {"technicians": [], "pc_user": "ben", "hosted": True, "role": "technician"} and "Ben@127.0.0.1" in cfg.json["server"]["target"], cfg.json["app"])
check("pw" not in json.dumps([cfg.json["server"], cfg.json["app"]]), "password in config")
r, (text, trailer) = ana.run(G + "2", technician="ben")
check(text.strip() == "ana ran echo hello" and json.loads(trailer)["exit"] == 0, text)
r, (text, _) = ben.run(G + "2")
check(text.strip() == "Ben ran echo hello", text)
runs = ana.open("GET", "/api/history").json["runs"]
check([x["technician"] for x in runs] == ["ben", "ana"] and all(x["pc_user"] == "127.0.0.1" for x in runs), runs)

# ------------------------------------------------------------------ 7. requests from other sites / reused tokens
r = ana.open("POST", "/api/run", {"button": G + "2", "values": {}}, {"X-Token": None})
check(r.status == 403, r.status)
check(ana.open("POST", "/api/run", {"button": G + "2", "values": {}}, {"X-Token": ben.token}).status == 403, "Ben's token worked for Ana")
check(ana.open("POST", "/api/connect", {"secret": "guess"}).status == 403, "password guessing after sign-in")

# ------------------------------------------------------------------ 8. stop only your own commands
live = ana.open("POST", "/api/run", {"button": G + "0", "values": {}}, raw=True)
job = live.getheader("X-Job-Id")
check(live.read(8) == b"started\n", "did not start")
check(ben.open("POST", "/api/stop", {"job": job}).json["ok"] is False and job in sc.JOBS, "Ben stopped Ana's command")
check(ana.open("POST", "/api/stop", {"job": job}).json["ok"] is True, "Ana could not stop her own command")
check(b'"stopped": true' in live.read(), "not stopped")

# a firmware update runs on the jump host by itself: Stop or a closed page end the view, and History and audit.log must not call the update stopped
def last_run(want):
    for _ in range(100):
        row = ana.open("GET", "/api/history").json["runs"][0]
        if row["status"] == want:
            break
        time.sleep(0.1)
    return row, open(sc.AUDIT_PATH, encoding="utf-8").read().strip().split("\n")[-1]


flash, SAYS[0] = SAYS[0], b"This update runs on the jump host by itself.\n"
live = ana.open("POST", "/api/run", {"button": G + "0", "values": {}}, raw=True)
check(live.read(len(SAYS[0])) == SAYS[0], "did not start")
ana.open("POST", "/api/stop", {"job": live.getheader("X-Job-Id")})
check(b'"goes_on": true' in live.read(), "the page has to know that the update goes on")
row, line = last_run("view")
check(row["status"] == "view" and "| VIEW_ENDED |" in line and "note=view ended by user, the firmware update goes on" in line, (row, line))
live = ana.open("POST", "/api/run", {"button": G + "0", "values": {}}, raw=True)
check(live.read(len(SAYS[0])) == SAYS[0], "did not start")
live.close()
n = row["id"]
for _ in range(100):
    row, line = last_run("view")
    if row["id"] != n:
        break
    time.sleep(0.1)
check(row["id"] != n and row["status"] == "view" and "view ended by browser closed" in line, (row, line))
check("The page was closed. The firmware update goes on" in ana.open("GET", "/api/history/%s" % row["id"]).text, "the saved output has to say it")
SAYS[0] = flash
live = ana.open("POST", "/api/run", {"button": G + "0", "values": {}}, raw=True)
live.read(8)
ana.open("POST", "/api/stop", {"job": live.getheader("X-Job-Id")})
check(b'"goes_on": false' in live.read(), "an ordinary command")
row, line = last_run("stopped")
check(row["status"] == "stopped" and "| STOPPED |" in line and "note=stopped by user" in line, (row, line))

# ------------------------------------------------------------------ 9. same rack, two people
TS = {"test": "rack-test", "target": "rack03"}
check(ana.open("GET", "/api/trouble/case?test=rack-test&target=rack03").json["status"] == "none", "clean start")
with cf.ThreadPoolExecutor(2) as ex:
    pair = list(ex.map(lambda x: x.open("POST", "/api/trouble/test", TS), (ana, ben)))
check(sorted(x.status for x in pair) == [200, 409], [(x.status, x.text[:200]) for x in pair])
check("already running" in [x for x in pair if x.status == 409][0].json["error"], "message")
v = ana.open("GET", "/api/trouble/case?test=rack-test&target=rack03").json
check(v["status"] == "open" and v["round"] == 1, v)
DO = dict(TS, software=["bmc-reset"], hardware=[], feedback="=cmd|' /C calc'!A0 reset the BMC", seen=[v["case_id"], 1])
acts = ana.open("GET", "/api/trouble/config").json["actions"]["software"]
DO["software"] = [acts[0]["id"]]
LOG_DROPS.append(1)
r = ana.open("POST", "/api/trouble/test", DO)
check("nothing was recorded" in r.text and "outcome" not in r.text, r.text[-400:])
check(ana.open("GET", "/api/trouble/case?test=rack-test&target=rack03").json["round"] == 1, "a half-read log was recorded as a round")
check(until(lambda: session(ana).ssh.alive() and session(ben).ssh.alive()), "did not reconnect")
r = ana.open("POST", "/api/trouble/test", DO)
check(r.status == 200 and '"outcome": "same"' in r.text, r.text[-300:])
r = ben.open("POST", "/api/trouble/test", DO)          # Ben still looks at round 1
check(r.status == 409 and "Someone else recorded a round" in r.json["error"], r.text[:200])
r = ben.open("POST", "/api/trouble/test", dict(DO, seen=[v["case_id"], 2]))
check(r.status == 200, r.text[:200])                    # and the unit was released right after each run
sheet = ana.open("GET", "/api/trouble/events.csv").text
check("'=cmd" in sheet and ",=cmd" not in sheet and ',"=cmd' not in sheet, "formula in CSV")

# ------------------------------------------------------------------ 10. one bad connection does not block the others
silent = [socket.create_connection(("127.0.0.1", PORT)) for _ in range(5)]        # connect, say nothing
plain = socket.create_connection(("127.0.0.1", PORT))
plain.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")                       # not HTTPS
stalled = ben.open("POST", "/api/run", {"button": G + "1", "values": {}}, raw=True)      # 32 MB that is never read
time.sleep(0.5)
t0 = time.time()
r, (text, _) = ana.run(G + "2")
check("ana ran" in text and ana.open("GET", "/api/history").status == 200 and time.time() - t0 < 3, "blocked %.1fs" % (time.time() - t0))
stalled.con.sock.close() if stalled.con.sock else None
stalled.close()
for s_ in silent + [plain]:
    s_.close()

# one PC that opens many connections and sends almost nothing (127.0.0.2 is the hostile PC)
sc._HttpsServer.REQUEST_SECONDS = 4
check(b.open("POST", "/api/login", b"x" * 1_000_001).status == 413, "huge request accepted")


def drip(i):
    """One slow connection. Returns how long the server kept it."""
    raw_ = socket.create_connection(("127.0.0.1", PORT), timeout=20, source_address=("127.0.0.2", 0))
    start = time.time()
    try:
        c_ = TLS.wrap_socket(raw_, server_hostname="localhost")
        c_.sendall(b"POST /api/login HTTP/1.1\r\nHost: localhost\r\nContent-Length: 900\r\n" + (b"\r\n" if i % 2 else b""))
        while time.time() - start < 12:
            time.sleep(0.5)
            c_.sendall(b"a")
    except OSError:
        pass
    raw_.close()
    return time.time() - start


with cf.ThreadPoolExecutor(60) as ex:
    slow = [ex.submit(drip, i) for i in range(60)]
    time.sleep(1.5)
    check(max(WEB.per_ip.values()) == 40 and WEB.per_ip.get("127.0.0.2") == 40, WEB.per_ip)
    t0 = time.time()
    check("ana ran" in ana.run(G + "2")[1][0] and time.time() - t0 < 2, "one PC blocked the others")
    kept = [x.result() for x in slow]
check(max(kept) < 9, "a slow connection was kept %.1f s" % max(kept))
check(until(lambda: WEB.total == 0 and not WEB.waiting and not WEB.per_ip), (WEB.total, WEB.per_ip))

# searching History never waits for, or blocks, saving
with sc._db_lock:
    check(ana.open("GET", "/api/history?q=ran").status == 200 and "ana ran" in ana.open("GET", "/api/history.csv").text, "history")
sc.daily_upkeep()
check(os.path.getsize(os.path.join(TMP, "history_backup.db")) > 5000, "daily backup")

# ------------------------------------------------------------------ 10b. bad network
# (a) the link drops and a command is started at once: the background reconnect must leave it alone
TARGET.auth_delay = VM.auth_delay = 0.8


def run_after_drop(x):
    s_ = session(x)
    s_.ssh.gw_clients[0].close()
    live_ = x.open("POST", "/api/run", {"button": G + "0", "values": {}}, raw=True)
    head = live_.read(8)
    time.sleep(6)
    alive_ = sc.job_count(s_) == 1
    x.open("POST", "/api/stop", {"job": live_.getheader("X-Job-Id")})
    return head, alive_, live_.read()


with cf.ThreadPoolExecutor(2) as ex:
    for head, alive_, rest in ex.map(run_after_drop, (ana, ben)):
        check(head == b"started\n" and alive_ and b'"stopped": true' in rest, (head, alive_, rest))
TARGET.auth_delay = VM.auth_delay = 0
# (b) it drops while the command is being started: say so, and never send it twice
TARGET.commands.clear()
TARGET.exec_drops = 1
r = ana.open("POST", "/api/run", {"button": G + "2", "values": {}})
check(r.status == 503 and "may have run" in r.json["error"] and len(TARGET.commands) == 1, (r.text, TARGET.commands))
check("ana ran" in ana.run(G + "2")[1][0], "did not recover")
# (c) the server allows no more commands: the ones that are running go on
live = ana.open("POST", "/api/run", {"button": G + "0", "values": {}}, raw=True)
live.read(8)
TARGET.full = True
r = ana.open("POST", "/api/run", {"button": G + "2", "values": {}})
TARGET.full = False
check(r.status == 503 and "refused to start another command" in r.json["error"] and sc.job_count(session(ana)) == 1, r.text)
# (d) the browser goes away during a silent command: it is stopped soon, and Ana is not signed out the moment it ends
session(ana).last_active = 0
t0 = time.time()
live.con.sock.close() if live.con.sock else None
live.close()
check(until(lambda: sc.job_count(session(ana)) == 0, 15), "still running after the browser was closed")
check(session(ana).last_active >= t0, "watching a command must count as activity")
# (e) the login is cut off while reconnecting: try once more, but do not guess on with a password that may be wrong
n = VM.attempts.count("ana-vm")
VM.auth_drops = 1
session(ana).ssh.gw_clients[0].close()
check(until(lambda: VM.attempts.count("ana-vm") == n + 2 and session(ana).ssh.alive(), 15), "signed out by a bad network")
n = VM.attempts.count("ben-vm")
s_ben = session(ben)
VM.auth_drops = 99
s_ben.ssh.gw_clients[0].close()
check(until(lambda: s_ben.ssh.state == "need_password", 15), s_ben.ssh.message)
time.sleep(4)
check(VM.attempts.count("ben-vm") == n + 2, "%d tries" % (VM.attempts.count("ben-vm") - n))
VM.auth_drops = 0
sc.LIMITER = sc.LoginLimiter()
check(ben.login("Ben", "ben-pw").status == 200, "ben again")

# ------------------------------------------------------------------ 11. everybody at once
sc.LOGIN_SLOTS = threading.BoundedSemaphore(20)
crowd = {u: Browser() for u in PEOPLE if u.startswith("t")}


def shift(u):
    w = crowd[u]
    assert w.login(u, PEOPLE[u]).status == 200, u
    return [w.run(G + "2")[1][0].strip() for _ in range(5)]


with cf.ThreadPoolExecutor(12) as ex:
    for u, lines in zip(crowd, ex.map(shift, crowd)):
        check(lines == [u + " ran echo hello"] * 5, (u, lines))
check(sc.LOGIN_SLOTS._value == 20, "sign-in slot leaked")

# ------------------------------------------------------------------ 12. idle sign-out
s_ana, s_ben, idle = session(ana), session(ben), H["idle_minutes"] * 60
check(until(lambda: sc.job_count(s_ben) == 0, 15), "the abandoned command is still running")
before = s_ana.last_active
time.sleep(0.05)
ana.open("GET", "/api/status")
check(s_ana.last_active == before and s_ana.last_contact > before, "polling must not count as activity")
ana.open("GET", "/api/status?active=1")
check(s_ana.last_active > before, "mouse and keyboard must count")
live = ana.open("POST", "/api/run", {"button": G + "0", "values": {}}, raw=True)
live.read(8)
now = time.time() + idle + 5
s_ana.last_contact = s_ben.last_contact = now - 3      # both browsers are open, nobody touches them
sc.reap_sessions(now)
check(session(ana) is s_ana, "signed out while her command was running")
check(session(ben) is None and ben.open("GET", "/api/config").status == 401, "Ben should be signed out")
check(until(lambda: not s_ben.ssh.alive() and all(h["secret"] is None for h in s_ben.ssh.hops)), "Ben's SSH connection or password was kept")
s_ana.last_contact = now - idle - 1
sc.reap_sessions(now)
check(session(ana) is None and until(lambda: sc.job_count(s_ana) == 0), "browser gone: the command must end too")
live.close()

# ------------------------------------------------------------------ 13. sign out
check(ana.login("ana", "ana-pw").status == 200, "sign in again")
s_ana, old = session(ana), ana.cookie
check(ana.open("POST", "/api/logout", {}).status == 200 and ana.open("GET", "/").status == 302, "sign out")
check(until(lambda: not s_ana.ssh.alive()) and s_ana.ssh.connect() is False, "connection survived sign-out")
ana.cookie = old
check(ana.open("GET", "/api/history").status == 401, "old cookie still works")

# ------------------------------------------------------------------ 14. password changed or account disabled while signed in
check(ana.login("ana", "ana-pw").status == 200, "sign in")
s_ana = session(ana)
VM.users["ana-vm"] = "changed"
n = VM.attempts.count("ana-vm")
s_ana.ssh.gw_clients[0].close()
check(until(lambda: s_ana.ssh.state == "need_password", 12), s_ana.ssh.state)
time.sleep(5)
check(VM.attempts.count("ana-vm") == n + 1, "the old password was tried %d times: that locks accounts" % (VM.attempts.count("ana-vm") - n))
check(ana.open("GET", "/api/status").status == 401 and session(ana) is None, "still signed in without a working login")
VM.users["ana-vm"] = "ana-pw-vm"

# ------------------------------------------------------------------ 15. who may use it
CFG["hosting"]["allowed_users"] = H["allowed_users"] = ["ANA"]
check(Browser().login("Ben", "ben-pw").status == 403 and ana.login("ana", "ana-pw").status == 200, "allowed_users")
H["allowed_users"] = []
CFG["troubleshooting"]["engineers"] = ["Ben"]
check(ben.login("Ben", "ben-pw").status == 200, "ben")
with sc._db_lock, sc._db() as con:
    con.execute("UPDATE ts_cases SET status='escalated'")
check(ana.open("POST", "/api/trouble/close", dict(TS, technician="Ben")).status == 403, "Ana closed a case as Ben")
check(ben.open("POST", "/api/trouble/close", TS).status == 200, "the engineer could not close it")

# ------------------------------------------------------------------ 16. one-time codes: a clear message, no hanging sign-in
MFA = Server({"ana": "ana-pw"}, mfa=True)
gw, CFG["server"]["gateway"], CFG["server"]["port"] = CFG["server"]["gateway"], None, MFA.port
with open(sc.KNOWN_HOSTS, "a") as f:
    f.write("[127.0.0.1]:%d %s %s\n" % (MFA.port, MFA.key.get_name(), MFA.key.get_base64()))
r = Browser().open("POST", "/api/login", {"username": "ana", "password": "ana-pw"})
check(r.status == 502 and "one-time code" in r.json["error"], (r.status, r.json))
CFG["server"].update(gateway=gw, port=TARGET.port)

# ------------------------------------------------------------------ 17. nothing secret on disk
con_dump = open(sc.AUDIT_PATH, encoding="utf-8").read() + open(sc.HISTORY_DB, "rb").read().decode("latin-1")
check(not any(x in con_dump for x in ["WRONG-SECRET", "ana.token"] + [p for p in PEOPLE.values()] + [ana.token, ana.cookie.split("=")[1]]), "a secret was written to disk")
log = open(sc.AUDIT_PATH, encoding="utf-8").read()
check(all(x in log for x in ("SIGN_IN", "SIGN_OUT", "LOGIN_FAILED", "LOGIN_BLOCKED", "LOGIN_DENIED", "client=127.0.0.1", 'technician="ben"')), "audit events")

# ------------------------------------------------------------------ 18. the real program, started the way Windows starts it
P2 = free_port()
CFG["hosting"].update(port=P2, allowed_users=[])
CFG["troubleshooting"]["engineers"] = []
path = os.path.join(TMP, "config.json")
json.dump(CFG, open(path, "w", encoding="utf-8"))
cmd = [sys.executable, os.path.join(APP, "server_console.py"), "--config", path, "--service"]
proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
try:
    def up():
        try:
            c = http.client.HTTPSConnection("127.0.0.1", P2, context=TLS, timeout=5)
            c.request("GET", "/login")
            return c.getresponse().status == 200
        except OSError:
            return False
    check(until(up, 20), "the program did not start")
    second = subprocess.run(cmd, stdin=subprocess.DEVNULL, timeout=30)
    text = open(os.path.join(TMP, "data", "server.log"), encoding="utf-8").read()
    check(second.returncode == 1 and "Could not listen on port" in text and "Hosted mode: https://localhost" in text, text[-600:])
finally:
    proc.kill()
print("hosted mode checks passed:", ok)
