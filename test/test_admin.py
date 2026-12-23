"""Roles and the Admin page (hosted mode), over real HTTPS with several people signed in through a real SSH server.
    python test/test_admin.py        (from the repo root; runs gen.py first; needs paramiko + flask)"""
import concurrent.futures as cf
import contextlib
import copy
import io
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if not os.environ.get("SC_NO_GEN"):
    subprocess.check_call([sys.executable, os.path.join(ROOT, "gen.py")], stdout=subprocess.DEVNULL)
APP = os.path.join(ROOT, "out", "ServerConsole_Server")
sys.path.insert(0, APP)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import logging
import server_console as sc
from https_browser import Browser
from ssh_servers import Server, free_port
logging.getLogger("paramiko").setLevel(logging.CRITICAL)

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
        time.sleep(0.05)
    return False


def on_exec(user, command, ch):
    cmd = command.decode()
    time.sleep(0.05)
    if "SLEEP" in cmd:
        ch.sendall(b"started\n")
        ch.settimeout(30)
        try:
            ch.recv(1)
        except OSError:
            pass
        ch.send_exit_status(130)
    else:
        ch.sendall(("%s ran %s\n" % (user, cmd)).encode())
        ch.send_exit_status(0)
    ch.close()


PEOPLE = {u: u + "-pw" for u in ("boss", "lea", "tom", "tina", "zoe")}
TARGET = Server(PEOPLE, on_exec=on_exec)
PORT = free_port()
FILE = json.load(open(os.path.join(APP, "config.json"), encoding="utf-8"))
check(sc.check_content(sc.content_of(FILE)) == [], ("the config.json we ship can not be saved", sc.check_content(sc.content_of(FILE))))
FILE["hosting"].update(hostnames=["localhost", "127.0.0.1"], port=PORT, bind="127.0.0.1", admins=["Boss"],
                       cert_file=os.path.join(TMP, "cert.pem"), key_file=os.path.join(TMP, "key.pem"), data_dir=os.path.join(TMP, "data"))
FILE["server"].update(host="127.0.0.1", port=TARGET.port, gateway=None)
FILE["groups"] = [{"name": "Power", "buttons": [
    {"label": "Power status", "command": "echo status"}, {"label": "Power off", "command": "echo OFF"},
    {"label": "Slow", "command": "SLEEP", "timeout": 0},
    {"label": "Tools", "actions": [{"label": "Look", "command": "echo look"}, {"label": "Wipe", "command": "echo WIPE", "role": "lead"}]},
    {"label": "Lead tools", "role": "lead", "actions": [{"label": "Danger", "command": "echo danger"}]}]},
    {"name": "Only leads", "buttons": [{"label": "Secret", "command": "echo secret", "role": "lead"}]}]
check(sc.validate_config(FILE) == [], sc.validate_config(FILE))


def problems(change):
    c = copy.deepcopy(FILE)
    change(c)
    return " ".join(sc.validate_config(c))


check("admins must be a list" in problems(lambda c: c["hosting"].update(admins="boss")), "admins as text")
check('"role" must be' in problems(lambda c: c["groups"][0]["buttons"][0].update(role="admn")), "typo in role")
check('"role" must be' in problems(lambda c: c["groups"][0]["buttons"][3]["actions"][0].update(role=1)), "bad role on an action")
check(sc.needs_lead({"role": "admn"}) and not sc.needs_lead({}, {"role": "technician"}), "an unknown role must not open an action to everyone")


def start():
    """What main() does. Also used as "restart the program": everything has to come back from the disk."""
    sc.CFG, sc.CFG_ERRORS = json.loads(json.dumps(FILE)), []
    sc.HOSTING = sc.hosting_cfg(sc.CFG)
    sc.PEOPLE.clear()
    sc.LIST_ONLY = False
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        sc.history_init(365)
        sc.ts_init()
        sc.admin_init()
    return out.getvalue()


start()
H = sc.HOSTING
with contextlib.redirect_stdout(io.StringIO()):
    sc.make_cert(H)
with open(sc.KNOWN_HOSTS, "w") as f:
    f.write("[127.0.0.1]:%d %s %s\n" % (TARGET.port, TARGET.key.get_name(), TARGET.key.get_base64()))
WEB = sc._HttpsServer("127.0.0.1", PORT, sc.app, sc.tls_context(H))
threading.Thread(target=WEB.serve_forever, daemon=True).start()
Browser.port, Browser.tls = PORT, ssl.create_default_context(cafile=H["cert_file"])


def sign_in(user):
    b = Browser()
    r = b.open("POST", "/api/login", {"username": user, "password": PEOPLE[user], "gateways": []})
    if r.status == 200:
        b.cookie = r.getheader("Set-Cookie").split(";")[0]
        b.token = b.open("GET", "/").text.split('const TOKEN = "')[1].split('"')[0]
        b.load()
    b.status = r.status
    return b


def labels(cfg):
    return [x["label"] for g in cfg["groups"] for b in g["buttons"] for x in b.get("actions", [b])]


def bid(b, label):
    return next(x["id"] for g in b.cfg["groups"] for y in g["buttons"] for x in y.get("actions", [y]) if x["label"] == label)


def post(b, path, body):
    return b.open("POST", "/api/admin/" + path, body)


def draft(b):
    r = b.open("GET", "/api/admin/content").json
    return r["version"], r["content"]


boss, lea, tom = (sign_in(u) for u in ("boss", "lea", "tom"))

# ------------------------------------------------------------------ 1. nobody is a lead yet; Boss (config.json) is admin
check(boss.cfg["app"]["role"] == "admin" and tom.cfg["app"]["role"] == "technician", (boss.cfg["app"], tom.cfg["app"]))
ADMIN_GET = ["content", "people", "versions", "audit"]
ADMIN_POST = ["content", "people", "restore", "access", "signout"]
for p in ADMIN_GET:
    check(tom.open("GET", "/api/admin/" + p).status == 403 and Browser().open("GET", "/api/admin/" + p).status == 401, "GET " + p)
for p in ADMIN_POST:
    check(post(tom, p, {}).status == 403 and post(Browser(), p, {}).status == 401, "POST " + p)
    check(boss.open("POST", "/api/admin/" + p, {}, {"X-Token": tom.token}).status == 403, "a request from another site: " + p)
check(sc.PEOPLE == {} and sc.CONTENT_VERSION == 0, "something was changed")
check(set(ADMIN_GET + ADMIN_POST) == {str(r).split("/")[-1] for r in sc.app.url_map.iter_rules() if "/admin/" in str(r)}, "an Admin address is not tested here")

# ------------------------------------------------------------------ 2. what a technician sees and can run
check(labels(tom.cfg) == ["Power status", "Power off", "Slow", "Tools › Look"], labels(tom.cfg))
check("WIPE" not in json.dumps(tom.cfg) and "secret" not in json.dumps(tom.cfg), "hidden commands were sent to the browser")
check("Lead tools › Danger" in labels(boss.cfg) and "Secret" in labels(boss.cfg), labels(boss.cfg))
TARGET.commands.clear()
for name in ("Tools › Wipe", "Lead tools › Danger", "Secret"):
    r = tom.open("POST", "/api/run", {"button": bid(boss, name), "values": {}})
    check(r.status == 403 and "lead" in r.json["error"], (name, r.status, r.text))
    check("boss ran" in boss.run(bid(boss, name))[1][0], name)
check(len(TARGET.commands) == 3, TARGET.commands)

# ------------------------------------------------------------------ 3. people
check(post(boss, "people", {"username": " LEA ", "role": "lead"}).status == 200 and sc.PEOPLE == {"lea": "lead"}, sc.PEOPLE)
check(lea.open("GET", "/api/status").json["rev"] != lea.rev, "her page has to notice the new role")
check(lea.load()["app"]["role"] == "lead" and "Secret" in labels(lea.cfg), lea.cfg["app"])
check(post(lea, "people", {"username": "tina", "role": "technician"}).status == 200, "a lead adds a technician")
for body in ({"username": "tom", "role": "lead"}, {"username": "tom", "role": "admin"}, {"username": "lea", "role": "admin"}, {"username": "lea", "role": None}, {"username": "tina", "role": "lead"}):
    check(post(lea, "people", body).status == 403, ("a lead must not do this", body))
check(post(lea, "access", {"list_only": True}).status == 403 and post(lea, "signout", {"username": "boss"}).status == 403 and lea.open("GET", "/api/admin/audit").status == 403, "admin only")
for who in (lea, boss):
    check(post(who, "people", {"username": "boss", "role": "technician"}).status == 409 and post(who, "people", {"username": "BOSS", "role": None}).status == 409, "the admin of config.json was changed")
for body in ({"username": "a b", "role": "technician"}, {"username": "", "role": "technician"}, {"username": ["x"], "role": "technician"}, {"username": "x\n", "role": "root"}, {"username": "x"}, {"username": "<b>", "role": "lead"}):
    check(post(boss, "people", body).status == 400, body)
check(sc.PEOPLE == {"lea": "lead", "tina": "technician"}, sc.PEOPLE)

# ------------------------------------------------------------------ 4. THE important one: a page from before a change must not run the wrong command
v, c = draft(lea)
old_id = bid(tom, "Power status")
c["groups"][0]["buttons"][0], c["groups"][0]["buttons"][1] = c["groups"][0]["buttons"][1], c["groups"][0]["buttons"][0]
r = post(lea, "content", {"content": c, "base": v, "dry": True})
check(r.status == 200 and r.json["changes"] == ["Changed: the order of the buttons"] and sc.CONTENT_VERSION == 0, r.text)
check(post(lea, "content", {"content": c, "base": v, "note": "sorted\n| fake | line"}).status == 200 and sc.CONTENT_VERSION == 1, "save")
TARGET.commands.clear()
r = tom.open("POST", "/api/run", {"button": old_id, "values": {}})      # Tom still sees "Power status" there; now it is "Power off"
check(r.status == 409 and r.json["state"] == "changed" and TARGET.commands == [], (r.status, r.text, TARGET.commands))
for rev in (None, "", "x", 5, tom.rev.split(".")[0], boss.rev):
    check(tom.open("POST", "/api/run", {"button": old_id, "values": {}, "rev": rev}).status == 409, ("rev", rev))
check(tom.open("GET", "/api/status").json["rev"] != tom.rev, "Tom's page has to notice")
tom.load()
check(bid(tom, "Power off") == old_id and tom.run(bid(tom, "Power status"))[1][0].strip() == "tom ran echo status", "after loading the new buttons")
r = tom.open("POST", "/api/run", {"button": bid(boss, "Tools › Wipe"), "values": {}, "rev": lea.load()["rev"]})
check(r.status in (403, 409), "a lead's stamp gave a technician more rights")

# ------------------------------------------------------------------ 5. saving: conflicts, checks, nothing half-saved
v, c = draft(lea)
one, two = copy.deepcopy(c), copy.deepcopy(c)
one["groups"][0]["buttons"].append({"label": "From Lea", "command": "echo lea"})
two["groups"][0]["buttons"].append({"label": "From Boss", "command": "echo boss"})
with cf.ThreadPoolExecutor(2) as ex:
    pair = list(ex.map(lambda x: post(x[0], "content", {"content": x[1], "base": v}).status, ((lea, one), (boss, two))))
check(sorted(pair) == [200, 409], pair)
v, good = draft(boss)
before = (sc.CONTENT_VERSION, json.dumps(sc.CFG, sort_keys=True))


def broken(change):
    x = copy.deepcopy(good)
    res = change(x)
    x = res if isinstance(res, list) else x
    r_ = post(boss, "content", {"content": x, "base": v})
    return r_.status, (r_.json or {}).get("error", r_.text)


b0 = lambda x: x["groups"][0]["buttons"][0]
for name, change, says in [
        ("server address", lambda x: x.update(server={"host": "evil"}), "Bad request"),
        ("hosting", lambda x: x.update(hosting={"admins": ["tom"]}), "Bad request"),
        ("not an object", lambda x: [x], "Bad request"),
        ("no groups", lambda x: x.update(groups=[]), "at least one group"),
        ("no command", lambda x: b0(x).pop("command"), 'missing "command"'),
        ("command as a list", lambda x: b0(x).update(command=["rm"]), "must be text"),
        ("label as a number", lambda x: b0(x).update(label=5), "must be text"),
        ("label with a line break", lambda x: b0(x).update(label="a\nb"), "line break"),
        ("control character", lambda x: b0(x).update(command="echo \x1b[2J"), "special character"),
        ("half a character", lambda x: b0(x).update(command="echo \ud800"), "wrong form"),
        ("description as an object", lambda x: b0(x).update(description={"a": 1}), "must be text"),
        ("timeout", lambda x: b0(x).update(timeout=-1), "number of seconds"),
        ("timeout as text", lambda x: b0(x).update(timeout="5"), "number of seconds"),
        ("role", lambda x: b0(x).update(role="boss"), '"role" must be'),
        ("unknown shared input", lambda x: b0(x).update(inputs=["nope"]), "no input preset"),
        ("input name as a list", lambda x: b0(x).update(inputs=[{"name": ["a"]}]), "must be text"),
        ("unused input", lambda x: b0(x).update(inputs=[{"name": "a"}]), "never uses"),
        ("bad pattern", lambda x: b0(x).update(command="echo {a}", inputs=[{"name": "a", "pattern": "("}]), "regular expression"),
        ("group as text", lambda x: x["groups"].append("x"), "must be an object"),
        ("tests as an object", lambda x: x["troubleshooting"].update(tests={}), "must be a list"),
        ("test id as a list", lambda x: x["troubleshooting"]["tests"][0].update(id=["a"]), "must be text"),
        ("no steps", lambda x: x["troubleshooting"].update(actions={"software": [], "hardware": []}), "at least one"),
        ("rule with an unknown step", lambda x: x["troubleshooting"]["failure_rules"][0].update(steps=["nope"]), "no fix step"),
        ("rule words as text", lambda x: x["troubleshooting"]["failure_rules"][0].update(words="LEAK"), 'needs "area"'),
        ("very deep", lambda x: b0(x).update(x=json.loads("[" * 200 + "]" * 200)), "too deep"),
        ("null", lambda x: x.update(groups=None), "must be a list")]:
    code, error = broken(change)
    check(code == 400 and says in error, (name, code, error))
for raw in (b'{"base": %d, "content": {"groups": [{"name": "a", "buttons": [{"label": "b", "command": "c", "timeout": 1e999}]}]}}' % v, b"[1]", b"nonsense", b'{"base": %d}' % v):
    r = boss.open("POST", "/api/admin/content", raw, {"Content-Type": "application/json"})
    check(r.status in (400, 409), (raw, r.status, r.text))
check(before == (sc.CONTENT_VERSION, json.dumps(sc.CFG, sort_keys=True)), "a refused save changed something")
r = post(boss, "content", {"content": good, "base": v})
check(r.status == 400 and "Nothing was changed" in r.json["error"], r.text)

# ------------------------------------------------------------------ 6. a command that is running is left alone by a save; new steps work
tom.load()
live = tom.open("POST", "/api/run", {"button": bid(tom, "Slow"), "values": {}}, raw=True)
check(live.read(8) == b"started\n", "did not start")
new = copy.deepcopy(good)
new["groups"][0]["buttons"] = [b for b in new["groups"][0]["buttons"] if b["label"] != "Slow"]
new["input_presets"]["name"] = {"label": "Name", "type": "text"}          # a shared input that is called like a setting
new["groups"][0]["buttons"].append({"label": "Hello", "command": "echo {name} {size}", "role": "lead",
                                    "inputs": ["name", {"name": "size", "type": "select", "options": [{"label": "Big one", "value": "big"}, "small"]}]})
new["troubleshooting"]["actions"]["software"].append("Turn it off and on")
r = post(lea, "content", {"content": new, "base": v, "note": "x" * 500})
check(r.status == 200 and any(x.startswith("Added: Power › Hello\n    echo {name} {size}") for x in r.json["changes"]) and "Removed: Power › Slow" in r.json["changes"]
      and 'Added: software step "Turn it off and on"' in r.json["changes"], r.text)
check(sc.job_count(sc.get_session(tom.cookie.split("=", 1)[1])) == 1, "a save stopped a running command")
tom.open("POST", "/api/stop", {"job": live.getheader("X-Job-Id")})
check(b'"stopped": true' in live.read(), "stop")
lea.load()
r = lea.open("POST", "/api/run", {"button": bid(lea, "Hello"), "values": {"name": "x;reboot", "size": "big"}})
check(r.status == 400, "input rules must hold for new buttons too")
check(lea.run(bid(lea, "Hello"), values={"name": "rack=1", "size": "big"})[1][0].strip() == "lea ran echo rack=1 big", "new button")
check(any(a["label"] == "Turn it off and on" for a in tom.open("GET", "/api/trouble/config").json["actions"]["software"]), "new step")

old = sc.content_of(FILE)                           # what a save is said to change has to be complete
say = copy.deepcopy(old)
say["groups"][0]["buttons"].insert(0, say["groups"][0]["buttons"].pop(1))
say["groups"][0]["buttons"][1]["command"] = "echo other"
say["troubleshooting"]["actions"]["hardware"][0] = {"id": sc.ts_actions(old["troubleshooting"])["hardware"][0]["id"], "label": "Reseat the DIMM"}
say["troubleshooting"]["max_rounds"] = 5
del say["input_presets"]["lines"]
say["troubleshooting"]["failure_rules"][6]["words"].append("RAM")
say["troubleshooting"]["failure_rules"].insert(0, say["troubleshooting"]["failure_rules"].pop(1))
check(sorted(x.split("\n")[0] for x in sc.describe_changes(old, say)) == sorted([
    "Changed: Power › Power status, command", "Changed: the order of the buttons", 'Removed: Shared input "lines"',
    'Changed: Failure type "Memory", words', "Changed: the order of the failure types", "Changed: Troubleshooting settings, max rounds", 'Renamed: hardware step "Reseat DIMM(s)" is now "Reseat the DIMM"']), sc.describe_changes(old, say))
check(sc.describe_changes(old, copy.deepcopy(old)) == [], "no change")
say = copy.deepcopy(old)
say["groups"][0]["buttons"][0]["command"] = "echo hello   # only a note\nreboot"
got = " ".join(sc.describe_changes(old, say)[0].split())      # as audit.log writes it
check(got.endswith("now: echo hello # only a note \u23ce reboot"), "the second command must not look like a part of the note: " + got)

# ------------------------------------------------------------------ 7. versions, going back, restart
r = lea.open("GET", "/api/admin/versions").json
check([x["id"] for x in r["versions"]] == [3, 2, 1] and r["current"] == 3 and r["versions"][0]["saved_by"] == "lea" and len(r["versions"][0]["note"]) == 300, r)
check("content" not in r["versions"][0], "the list should stay small")
check(post(lea, "restore", {"version": 1, "base": 2}).status == 409, "conflict")
check(post(lea, "restore", {"version": 99, "base": 3}).status == 404 and post(lea, "restore", {"version": "1 OR 1=1", "base": 3}).status == 404, "unknown version")
r = post(lea, "restore", {"version": 1, "base": 3, "dry": True})
check(r.status == 200 and "Added: Power › Slow\n    SLEEP\n    timeout: 0" in r.json["changes"] and sc.CONTENT_VERSION == 3, r.text)
check(post(lea, "restore", {"version": 1, "base": 3}).json["version"] == 4 and "Slow" in labels(tom.load()) and "Hello" not in labels(lea.load()), "restore")
r = post(lea, "restore", {"version": 1, "base": 4})
check(r.status == 400 and "same" in r.json["error"], r.text)
check(post(lea, "restore", {"version": 0, "base": 4}).status == 200 and labels(tom.load())[:2] == ["Power status", "Power off"], "back to config.json")
check(post(lea, "restore", {"version": 3, "base": 5}).status == 200, "and forward again")
rev = lea.load()["rev"]
text = start()
check("version 6 from the Admin page" in text and "Nobody is an admin" not in text, text)
check(sc.PEOPLE == {"lea": "lead", "tina": "technician"} and lea.load()["rev"] == rev and "Hello" in labels(lea.cfg), "lost by a restart")
check(sc.CFG["server"] == FILE["server"] and sc.CFG["hosting"] == FILE["hosting"], "server and hosting come from config.json")
with sc._db_lock, sc._db() as con:                  # e.g. a later version of the program is stricter: nothing may run, and an admin can repair it
    con.execute("INSERT INTO content_versions (saved, saved_by, note, changes, content) VALUES ('', 'x', '', '[]', ?)", (json.dumps(dict(new, groups=[{"name": "a", "buttons": [{"label": "b"}]}])),))
start()
boss.load()
check(boss.cfg["errors"] and boss.open("POST", "/api/run", {"button": "g0b0", "values": {}}).status == 400, "ran with a broken version")
check(boss.open("GET", "/api/admin/content").json["errors"] and post(boss, "restore", {"version": 6, "base": 7}).status == 200 and boss.load()["errors"] == [], "repair")
admins, FILE["hosting"]["admins"] = FILE["hosting"]["admins"], []
check("Nobody is an admin yet" in start() and post(boss, "people", {"username": "tom", "role": "admin"}).status == 403, "taken out of config.json")
FILE["hosting"]["admins"] = admins
start()

# ------------------------------------------------------------------ 8. who may sign in
zoe = sign_in("zoe")
check(zoe.status == 200, "everyone may sign in at first")
zoe.load()
live = zoe.open("POST", "/api/run", {"button": bid(zoe, "Power status"), "values": {}})
check(live.status == 200, live.text)
check(post(boss, "access", {"list_only": "yes"}).status == 400, "access as text")
check(post(boss, "access", {"list_only": True}).status == 200, "switch the list on")
check(zoe.open("GET", "/api/config").status == 401 and tom.open("GET", "/api/config").status == 401, "not on the list, still signed in")
check(boss.open("GET", "/api/config").status == 200 and lea.open("GET", "/api/config").status == 200, "on the list, but signed out")
r = sign_in("zoe")
check(r.status == 403, "signed in without being on the list")
check(post(lea, "people", {"username": "tom", "role": "technician"}).status == 200, "add tom")
tom, tina = sign_in("tom"), sign_in("tina")
check(tom.status == 200 and tina.status == 200, "on the list")
start()
check(sign_in("zoe").status == 403, "a restart opened the list")
r = boss.open("GET", "/api/admin/people").json
who = {p["username"]: p for p in r["people"]}
check(r["list_only"] and who["boss"]["locked"] and who["lea"]["role"] == "lead" and who["tom"]["added_by"] == "lea" and who["tom"]["signed_in"] == ["127.0.0.1"], who)
check(not any(p + "-pw" in json.dumps(r) for p in PEOPLE), "password in the list")

# taken off the list in the middle of a command
tom.load()
slow = tom.open("POST", "/api/run", {"button": bid(tom, "Power status"), "values": {}})
sess = sc.get_session(tom.cookie.split("=", 1)[1])
check(post(lea, "people", {"username": "tom", "role": None}).status == 200 and tom.open("GET", "/api/status").status == 401, "removed, but still in")
check(until(lambda: not sess.ssh.alive()) and sign_in("tom").status == 403, "his connection stayed open")
real = sc.may_sign_in                                # removed at the very moment he signs in: the next request ends it
sc.may_sign_in = lambda u: True
tom = sign_in("tom")
sc.may_sign_in = real
check(tom.status == 200 and tom.open("GET", "/api/config").status == 401, "slipped past the list")

# role taken away: the next request already counts
check(post(boss, "people", {"username": "lea", "role": "technician"}).status == 200 and lea.open("GET", "/api/admin/content").status == 403, "still a lead")
check(lea.open("POST", "/api/run", {"button": bid(boss, "Secret") if "Secret" in labels(boss.load()) else "g1b0", "values": {}}).status == 409, "an old page kept the old rights")
check(post(boss, "people", {"username": "lea", "role": "lead"}).status == 200, "lead again")
check(post(boss, "signout", {"username": "tina"}).json["count"] == 1 and tina.open("GET", "/api/status").status == 401 and sign_in("tina").status == 200, "sign out")
check(post(boss, "signout", {"username": "boss"}).json["count"] == 0 and boss.open("GET", "/api/status").status == 200, "signed himself out")
check(post(boss, "access", {"list_only": False}).status == 200 and sign_in("zoe").status == 200, "open again")
sc.HOSTING["allowed_users"] = ["Zoe"]
check(post(boss, "access", {"list_only": False}).status == 409 and sign_in("tom").status == 403 and sign_in("zoe").status == 200, "the list in config.json always counts")
sc.HOSTING["allowed_users"] = []

# ------------------------------------------------------------------ 9. closing escalated cases
TS = {"test": "rack-test", "target": "rack01"}
tom = sign_in("tom")


def escalated():
    with sc._db_lock, sc._db() as con:
        con.execute("INSERT INTO ts_cases (test_id, test_label, target, target_label, status, round, opened) VALUES ('rack-test','x','rack01','rack01','escalated',3,'2026')")


escalated()
check(tom.open("POST", "/api/trouble/close", TS).status == 403 and lea.open("POST", "/api/trouble/close", TS).status == 200, "a lead closes cases")
with sc._db_lock, sc._db() as con:                   # an open case, on a unit that is not in the list any more
    old = con.execute("INSERT INTO ts_cases (test_id, test_label, target, target_label, status, round, opened) VALUES ('gone','x','r9','r9','open',1,'2026')").lastrowid
check(tom.open("POST", "/api/trouble/close", {"case_id": old}).status == 403, "a technician closed a case without a fix")
admins, sc.HOSTING["admins"] = sc.HOSTING["admins"], []
sc.PEOPLE.pop("lea"); sc.CFG["troubleshooting"]["engineers"] = []
r = tom.open("POST", "/api/trouble/close", {"case_id": old})               # nobody is admin, lead or engineer yet
check(r.status == 403 and r.json["error"] == "Only an engineer, a lead or an admin can close a case.", "with nobody on any list, a technician could close cases: %s" % r.text)
sc.HOSTING["admins"], sc.PEOPLE["lea"] = admins, "lead"
r = lea.open("POST", "/api/trouble/close", {"case_id": old})
check(r.status == 200 and r.json["case"] is None and lea.open("POST", "/api/trouble/close", {"case_id": old}).status == 409, r.text)
lea.load()
v, c = draft(lea)
c["troubleshooting"]["engineers"] = ["Tom"]
check(post(lea, "content", {"content": c, "base": v}).status == 200, "engineers")
escalated()
check(tom.open("POST", "/api/trouble/close", TS).status == 200, "engineer from the Admin page")

# ------------------------------------------------------------------ 10. audit log
r = boss.open("GET", "/api/admin/audit?q=admin_").json
check(any("ADMIN_BUTTONS" in x and 'technician="lea"' in x and "client=127.0.0.1" in x for x in r["lines"]), r["lines"][:3])
check(any("ADMIN_PEOPLE" in x and "tom: technician -> removed" in x for x in r["lines"]) and any("ADMIN_ACCESS" in x for x in r["lines"]), "people in the audit log")
check(any("version 3" in x and "echo {name} {size}" in x for x in r["lines"]), "the new command is in the audit log")
# nothing can hide at the end of a long command: it is shown whole before saving, in Saved changes, in audit.log and on the Audit log page
v, c = draft(lea)
LONG = "echo " + "a" * 9000 + " && echo THE-END"
c["groups"][0]["buttons"][0]["command"] = LONG
for dry in (True, False):
    r = post(lea, "content", {"content": c, "base": v, "dry": dry})
    check(r.status == 200 and any(x.endswith("now: " + LONG) for x in r.json["changes"]), "a long command is cut (dry=%s): %s" % (dry, r.text[-200:]))
check(any(x.endswith("now: " + LONG) for x in lea.open("GET", "/api/admin/versions").json["versions"][0]["changes"]), "cut in Saved changes")
check(LONG in open(sc.AUDIT_PATH, encoding="utf-8").read(), "cut in audit.log")
check(any(LONG in x for x in boss.open("GET", "/api/admin/audit?q=the-end").json["lines"]), "cut on the Audit log page")
# a new button or test shows everything that ends up in a command, not only its main command
one = {"groups": [], "input_presets": {}, "troubleshooting": {"tests": []}}
two = copy.deepcopy(one)
two["groups"] = [{"name": "Tools", "buttons": [{"label": "New", "command": "echo {x}", "role": "lead", "inputs": [{"name": "x", "options": ["a", "$(reboot)"]}]}]}]
two["troubleshooting"]["tests"] = [{"id": "t", "label": "T", "test_command": "run-it", "log_find": {"list": "ls /a", "read": "cat {file}; reboot"}}]
r = "\n".join(sc.describe_changes(one, two))
check(all(x in r for x in ("echo {x}", "$(reboot)", "role: lead", "run-it", "cat {file}; reboot")), r)
r = boss.open("GET", "/api/admin/audit?q=denied").json
check(any("leads only" in x and 'technician="tom"' in x for x in r["lines"]), r["lines"][:3])
sc.audit("RUN", "x", "fake\n2026-01-01 00:00:00 | SIGN_IN", "a\r\nb")
raw = open(sc.AUDIT_PATH, encoding="utf-8").read()
check(all(x[:4].isdigit() and " | " in x for x in raw.splitlines()) and "\n2026-01-01 00:00:00" not in raw, "a text made its own audit line")
check(not any(p in raw for p in PEOPLE.values()), "password in the audit log")

# ------------------------------------------------------------------ 11. the page itself; one-PC mode has no Admin page
page = boss.open("GET", "/").text
check("AdminUI" in page and "__UI_ADMIN__" not in page, "page")
check(page.count('a.href = "/api/') == page.count('a.download = "";') == 2, "a CSV link without download counts as leaving the page, which asks first while a command runs")
sc.daily_upkeep()
import sqlite3
with contextlib.closing(sqlite3.connect(os.path.join(TMP, "history_backup.db"))) as con:
    check(con.execute("SELECT COUNT(*) FROM content_versions").fetchone()[0] >= 8 and con.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 2, "the backup has the Admin data")
sc.HOSTING = None
c1 = sc.app.test_client()
base = {"base_url": "http://127.0.0.1:5000", "headers": {"X-Token": sc.TOKEN}}
check(c1.get("/api/admin/content", **base).status_code == 404 and c1.post("/api/admin/people", json={"username": "x", "role": "admin"}, **base).status_code == 404, "Admin page in one-PC mode")
check("Secret" in labels(c1.get("/api/config", **base).get_json()), "one PC: the owner has every button")
print("roles and Admin page checks passed:", ok)
