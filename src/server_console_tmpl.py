#!/usr/bin/env python3
"""
Server Console - run predefined Linux commands on a server by pressing buttons.

* Buttons and commands come from config.json (next to this file / the .exe).
  Only those commands can ever run: the browser sends a button id and input values,
  never a command.
* One SSH connection is kept open (Paramiko) and re-opened automatically if it drops.
* Output streams live into the browser. Stop sends Ctrl+C.
* Everything that runs is written to audit.log.

Start:  python server_console.py          (or double-click ServerConsole.exe)
Options: --config PATH   use another config file
         --no-browser    don't open the browser automatically
         --check         only check config.json and exit
"""
import codecs
import csv
import datetime
import io
import getpass
import json
import os
import re
import secrets
import shlex
import socket
import sqlite3
import sys
import threading
import time
import uuid
import webbrowser

try:
    import paramiko
    from flask import Flask, Response, jsonify, request
    from werkzeug.serving import make_server
except ImportError as _e:  # friendly message for the "plain python" route
    print("\nA required package is missing: %s" % _e)
    print("Run  run.bat  (it installs everything), or:  python -m pip install flask paramiko\n")
    input("Press Enter to close...")
    sys.exit(1)

APP_VERSION = "2.2"


def _base_dir():
    if getattr(sys, "frozen", False):          # running as ServerConsole.exe
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


BASE = _base_dir()
CONFIG_PATH = os.path.join(BASE, "config.json")
AUDIT_PATH = os.path.join(BASE, "audit.log")
KNOWN_HOSTS = os.path.join(BASE, "known_hosts")
HISTORY_DB = os.path.join(BASE, "history.db")
MAX_SAVED_OUTPUT = 2_000_000      # characters of output kept per run in history.db

SAFE_RE = re.compile(r"^[A-Za-z0-9._:@,+=/-]*$")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PH_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[()][A-Za-z0-9]|\x1b[=>]")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


# --------------------------------------------------------------------------- config
def _norm_options(opts):
    out = []
    for o in opts or []:
        if isinstance(o, dict):
            out.append({"label": str(o.get("label", o.get("value"))), "value": str(o.get("value"))})
        else:
            out.append({"label": str(o), "value": str(o)})
    return out


def validate_config(cfg):
    """Return a list of human readable problems (empty list = OK). Mirrors SC.validateConfig in the UI."""
    errs = []
    if not isinstance(cfg, dict):
        return ["The config must be a JSON object { ... }."]
    s = cfg.get("server")
    if not isinstance(s, dict):
        errs.append('Missing "server" section.')
    else:
        if not s.get("host") or not isinstance(s.get("host"), str):
            errs.append("server.host is missing (the server IP or name).")
        if not s.get("username") or not isinstance(s.get("username"), str):
            errs.append("server.username is missing.")
        if s.get("auth") and s.get("auth") not in ("password", "key"):
            errs.append('server.auth must be "password" or "key".')
        if s.get("auth") == "key" and not s.get("key_file"):
            errs.append('server.auth is "key" but server.key_file is empty.')
        if "port" in s and not (isinstance(s["port"], int) and 0 < s["port"] < 65536):
            errs.append("server.port must be a number like 22.")
    a = cfg.get("app", {})
    if not isinstance(a, dict):
        errs.append('"app" must be an object.')
    elif "technicians" in a and not (isinstance(a["technicians"], list) and all(isinstance(t, str) and t.strip() for t in a["technicians"])):
        errs.append('app.technicians must be a list of names, e.g. ["Ali", "Sam"] (or [] to use the Windows login).')
    errs += validate_troubleshooting(cfg)
    groups = cfg.get("groups")
    if not isinstance(groups, list) or not groups:
        errs.append('"groups" must be a list with at least one group.')
        return errs
    for gi, g in enumerate(groups):
        gl = "Group %d" % (gi + 1) + (' "%s"' % g.get("name") if isinstance(g, dict) and g.get("name") else "")
        if not isinstance(g, dict):
            errs.append(gl + ": must be an object.")
            continue
        if not g.get("name") or not isinstance(g.get("name"), str):
            errs.append(gl + ': missing "name".')
        btns = g.get("buttons")
        if not isinstance(btns, list) or not btns:
            errs.append(gl + ': "buttons" must be a non-empty list.')
            continue
        labels = set()
        for bi, b in enumerate(btns):
            bl = gl + ", button %d" % (bi + 1) + (' "%s"' % b.get("label") if isinstance(b, dict) and b.get("label") else "")
            if not isinstance(b, dict):
                errs.append(bl + ": must be an object.")
                continue
            if not b.get("label") or not isinstance(b.get("label"), str):
                errs.append(bl + ': missing "label".')
            elif b["label"] in labels:
                errs.append(bl + ": duplicate label in this group.")
            else:
                labels.add(b["label"])
            cmd = b.get("command")
            if not cmd or not isinstance(cmd, str):
                errs.append(bl + ': missing "command".')
                continue
            if "timeout" in b and not (isinstance(b["timeout"], (int, float)) and not isinstance(b["timeout"], bool) and b["timeout"] >= 0):
                errs.append(bl + ": timeout must be a number of seconds (0 = no limit).")
            inputs = b.get("inputs", [])
            if not isinstance(inputs, list):
                errs.append(bl + ': "inputs" must be a list.')
                continue
            names = set()
            for ii, i in enumerate(inputs):
                il = bl + ", input %d" % (ii + 1)
                if not isinstance(i, dict):
                    errs.append(il + ": must be an object.")
                    continue
                n = i.get("name")
                if not n or not isinstance(n, str) or not NAME_RE.match(n):
                    errs.append(il + ': "name" must be letters/numbers/_ (e.g. "rack").')
                    continue
                if n in names:
                    errs.append(il + ': duplicate name "%s".' % n)
                names.add(n)
                t = i.get("type", "text")
                if t not in ("text", "select"):
                    errs.append(il + ': type must be "text" or "select".')
                if t == "select":
                    if not isinstance(i.get("options"), list) or not i.get("options"):
                        errs.append(il + ': a select needs a non-empty "options" list.')
                    else:
                        vals = [o["value"] for o in _norm_options(i["options"])]
                        if any(re.search(r"[\n\r\x00]", v) for v in vals):
                            errs.append(il + ": option values can't contain line breaks.")
                        if "default" in i and str(i["default"]) not in vals:
                            errs.append(il + ": default must be one of the option values.")
                if "pattern" in i:
                    try:
                        re.compile(i["pattern"])
                    except (re.error, TypeError):
                        errs.append(il + ": pattern is not a valid regular expression.")
                if "{%s}" % n not in cmd:
                    errs.append(il + ": command never uses {%s}." % n)
    return errs


def public_config(cfg, errors):
    """What the browser is allowed to see (never the password). Mirrors SC.publicConfig."""
    s = cfg.get("server", {}) if isinstance(cfg, dict) else {}
    port = s.get("port", 22)
    groups = []
    for gi, g in enumerate(cfg.get("groups", []) if isinstance(cfg, dict) else []):
        btns = []
        for bi, b in enumerate(g.get("buttons", [])):
            btns.append({
                "id": "g%db%d" % (gi, bi), "label": b.get("label"), "description": b.get("description", ""),
                "command": b.get("command"), "confirm": b.get("confirm", False),
                "inputs": [{
                    "name": i.get("name"), "label": i.get("label") or i.get("name"), "type": i.get("type", "text"),
                    "options": _norm_options(i.get("options")),
                    "default": str(i["default"]) if "default" in i else "",
                    "placeholder": i.get("placeholder", ""), "hint": i.get("hint", ""), "pattern": i.get("pattern"),
                    "max_length": i.get("max_length"), "required": i.get("required"),
                } for i in b.get("inputs", [])],
            })
        groups.append({"name": g.get("name"), "buttons": btns})
    return {
        "server": {"name": s.get("name") or s.get("host") or "server",
                   "target": "%s@%s%s" % (s.get("username", "?"), s.get("host", "?"), "" if port == 22 else ":%s" % port),
                   "auth": s.get("auth", "password")},
        "app": {"technicians": technicians(cfg), "pc_user": PC_USER},
        "groups": groups, "errors": errors,
    }


def technicians(cfg):
    a = cfg.get("app", {}) if isinstance(cfg, dict) else {}
    t = a.get("technicians", []) if isinstance(a, dict) else []
    return [x.strip() for x in t if isinstance(x, str) and x.strip()] if isinstance(t, list) else []


def load_config(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        return {}, ["config.json was not found next to the app (%s)." % path]
    except json.JSONDecodeError as e:
        return {}, ["config.json is not valid JSON: line %d, column %d: %s. "
                    "(Tip: a missing comma or an extra comma before } is the usual cause.)" % (e.lineno, e.colno, e.msg)]
    errs = validate_config(cfg)
    if errs and isinstance(cfg, dict) and isinstance(cfg.get("server"), dict) and not cfg.get("groups"):
        cfg["groups"] = []
    return cfg, errs


def find_button(cfg, bid):
    m = re.match(r"^g(\d+)b(\d+)$", str(bid or ""))
    if not m:
        return None
    try:
        return cfg["groups"][int(m.group(1))]["buttons"][int(m.group(2))]
    except (KeyError, IndexError, TypeError):
        return None


def validate_values(btn, raw):
    """Check what the technician typed. Returns (shell_ready_values, errors). Mirrors SC.validateValues."""
    out, errors = {}, []
    raw = raw if isinstance(raw, dict) else {}
    for inp in btn.get("inputs", []):
        name = inp["name"]
        label = inp.get("label") or name
        v = raw.get(name, "")
        v = "" if v is None else str(v)
        if inp.get("type", "text") == "select":
            if v not in [o["value"] for o in _norm_options(inp.get("options"))]:
                errors.append("%s: please pick one of the listed options." % label)
            else:
                out[name] = v          # options are written by the admin in config.json
            continue
        v = v.strip()
        mx = inp.get("max_length") or 64
        if not v:
            if inp.get("required") is False:
                out[name] = ""
            else:
                errors.append("%s is required." % label)
        elif len(v) > mx:
            errors.append("%s: too long (max %d characters)." % (label, mx))
        elif not SAFE_RE.match(v):
            errors.append("%s: only letters, numbers and . _ : @ , + = / - are allowed "
                          "(no spaces, ; | & $ ` quotes or brackets)." % label)
        elif v.startswith("-"):
            errors.append("%s: can't start with a dash (-)." % label)
        elif ".." in v:
            errors.append('%s: can\'t contain "..".' % label)
        elif inp.get("pattern") and not re.fullmatch("(?:%s)" % inp["pattern"], v):
            errors.append("%s: %s" % (label, inp["hint"]) if inp.get("hint") else "%s: doesn't match the expected format." % label)
        else:
            out[name] = shlex.quote(v)
    return out, errors


def build_command(btn, vals):
    return PH_RE.sub(lambda m: vals[m.group(1)] if m.group(1) in vals else m.group(0), btn["command"])


def clean(text):
    text = ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "")
    return CTRL_RE.sub("", text)


# --------------------------------------------------------------------------- audit
_audit_lock = threading.Lock()
try:
    PC_USER = getpass.getuser()
except Exception:  # pragma: no cover
    PC_USER = "unknown"


def audit(event, target, label="", command="", exit_code="", duration="", note="", tech=""):
    parts = [datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "pc_user=" + PC_USER]
    if tech:
        parts.append('technician="%s"' % tech)
    parts += ["server=" + target, event]
    if label:
        parts.append('button="%s"' % label)
    if exit_code != "":
        parts.append("exit=%s" % exit_code)
    if duration != "":
        parts.append("time=%.1fs" % duration)
    if note:
        parts.append("note=" + note.replace("\n", " "))
    if command:
        parts.append("cmd=" + command.replace("\n", " "))
    line = " | ".join(parts)
    with _audit_lock:
        try:
            with open(AUDIT_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError as e:
            print("WARNING: could not write audit.log:", e)


# --------------------------------------------------------------------------- run history
_db_lock = threading.Lock()


def _db():
    con = sqlite3.connect(HISTORY_DB, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def history_init(keep_days):
    with _db_lock, _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, technician TEXT, pc_user TEXT,
            server TEXT, button TEXT, inputs TEXT, command TEXT, exit_code INTEGER, duration REAL,
            status TEXT, output TEXT)""")
        con.execute("CREATE INDEX IF NOT EXISTS runs_started ON runs(started)")
        if keep_days:
            cut = (datetime.datetime.now() - datetime.timedelta(days=keep_days)).strftime("%Y-%m-%d %H:%M:%S")
            n = con.execute("DELETE FROM runs WHERE started < ?", (cut,)).rowcount
            if n:
                print("History: removed %d runs older than %d days." % (n, keep_days))


def history_add(**r):
    out = r.get("output") or ""
    if len(out) > MAX_SAVED_OUTPUT:
        out = "[... first %d characters not saved ...]\n" % (len(out) - MAX_SAVED_OUTPUT) + out[-MAX_SAVED_OUTPUT:]
    try:
        with _db_lock, _db() as con:
            con.execute("""INSERT INTO runs (started, finished, technician, pc_user, server, button, inputs, command,
                           exit_code, duration, status, output) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (r["started"], r.get("finished"), r.get("technician", ""), PC_USER, r.get("server", ""),
                         r.get("button", ""), json.dumps(r.get("inputs") or {}), r.get("command", ""), r.get("exit_code"),
                         r.get("duration"), r.get("status", ""), out))
    except sqlite3.Error as e:
        print("WARNING: could not save run history:", e)


def _history_where(f):
    where, args = [], []
    if f.get("technician"):
        where.append("technician = ?"); args.append(f["technician"])
    if f.get("button"):
        where.append("button = ?"); args.append(f["button"])
    if f.get("status"):
        where.append("status = ?"); args.append(f["status"])
    if re.match(r"^\d{4}-\d{2}-\d{2}$", f.get("from") or ""):
        where.append("started >= ?"); args.append(f["from"])
    if re.match(r"^\d{4}-\d{2}-\d{2}$", f.get("to") or ""):
        where.append("started < date(?, '+1 day')"); args.append(f["to"])
    if f.get("q"):
        where.append("(output LIKE ? ESCAPE '\\' OR inputs LIKE ? ESCAPE '\\' OR command LIKE ? ESCAPE '\\')")
        like = "%" + re.sub(r"([%_\\])", r"\\\1", f["q"]) + "%"
        args += [like, like, like]
    return (" WHERE " + " AND ".join(where)) if where else "", args


def _row(r, with_output=False):
    d = {k: r[k] for k in r.keys() if k != "output" or with_output}
    try:
        d["inputs"] = json.loads(d.get("inputs") or "{}")
    except ValueError:
        d["inputs"] = {}
    return d


def history_query(f, limit=500):
    w, a = _history_where(f)
    with _db_lock, _db() as con:
        total = con.execute("SELECT COUNT(*) FROM runs" + w, a).fetchone()[0]
        rows = con.execute("SELECT id, started, finished, technician, pc_user, server, button, inputs, command, exit_code, "
                           "duration, status FROM runs" + w + " ORDER BY id DESC LIMIT ?", a + [limit]).fetchall()
        techs = [r[0] for r in con.execute("SELECT DISTINCT technician FROM runs WHERE technician <> '' ORDER BY 1")]
        btns = [r[0] for r in con.execute("SELECT DISTINCT button FROM runs ORDER BY 1")]
    return {"runs": [_row(r) for r in rows], "total": total, "technicians": techs, "buttons": btns}


def history_get(rid):
    with _db_lock, _db() as con:
        r = con.execute("SELECT * FROM runs WHERE id = ?", (rid,)).fetchone()
    return _row(r, True) if r else None


def history_csv(f):
    w, a = _history_where(f)
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["Run", "Started", "Finished", "Technician", "PC user", "Server", "Button", "Inputs", "Command",
                 "Exit code", "Seconds", "Result", "Output"])
    with _db_lock, _db() as con:
        for r in con.execute("SELECT * FROM runs" + w + " ORDER BY id DESC", a):
            ins = json.loads(r["inputs"] or "{}")
            out = r["output"] or ""
            if len(out) > 32000:    # Excel's limit per cell is 32,767 characters
                out = out[:32000] + "\n[... cut for Excel; full output is in History ...]"
            wr.writerow([r["id"], r["started"], r["finished"], r["technician"], r["pc_user"], r["server"], r["button"],
                         ", ".join("%s=%s" % kv for kv in ins.items()), r["command"], r["exit_code"], r["duration"],
                         r["status"], out])
    return "\ufeff" + buf.getvalue()      # BOM so Excel reads it as UTF-8


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------- SSH
class _SaveNewHostKey(paramiko.MissingHostKeyPolicy):
    """First connection: trust and remember the server's key (like MobaXterm's 'Accept').
    Later connections: paramiko refuses if the key changed (possible impersonation)."""

    def missing_host_key(self, client, hostname, key):
        client.get_host_keys().add(hostname, key.get_name(), key)
        try:
            client.save_host_keys(KNOWN_HOSTS)
        except OSError:
            pass
        print("Remembered the server's identity (%s key) in known_hosts." % key.get_name())


class SSHManager:
    def __init__(self, server):
        self.s = server
        self.auth = server.get("auth", "password")
        self.secret = (server.get("password") if self.auth == "password" else server.get("key_passphrase")) or None
        self.client = None
        self.lock = threading.RLock()
        self.state, self.message = "disconnected", "Not connected yet."
        self.ever_connected = False
        self.next_retry = 0.0
        self.backoff = 3

    @property
    def target(self):
        port = self.s.get("port", 22)
        return "%s@%s%s" % (self.s.get("username"), self.s.get("host"), "" if port == 22 else ":%s" % port)

    def alive(self):
        c = self.client
        t = c.get_transport() if c else None
        return bool(t and t.is_active())

    def status(self):
        if self.state == "connected" and not self.alive():
            self.state, self.message = "reconnecting", "Connection lost. Reconnecting…"
        return {"state": self.state, "message": self.message, "target": self.target}

    def _close(self):
        if self.client:
            try:
                self.client.close()
            except Exception:
                pass
        self.client = None

    def connect(self, secret=None):
        with self.lock:
            if secret is not None:
                self.secret = secret or None
            if self.auth == "password" and not self.secret:
                self.state, self.message = "need_password", "Enter the password for %s." % self.target
                return False
            self.state, self.message = "connecting", "Connecting to %s…" % self.s.get("host")
            self._close()
            client = paramiko.SSHClient()
            if os.path.exists(KNOWN_HOSTS):
                try:
                    client.load_host_keys(KNOWN_HOSTS)
                except Exception as e:
                    print("Could not read known_hosts:", e)
            client.set_missing_host_key_policy(_SaveNewHostKey())
            kw = dict(hostname=self.s["host"], port=int(self.s.get("port", 22)), username=self.s["username"],
                      timeout=10, banner_timeout=15, auth_timeout=15, look_for_keys=False, allow_agent=False)
            if self.auth == "key":
                kf = os.path.expandvars(os.path.expanduser(self.s.get("key_file", "")))
                kf = kf if os.path.isabs(kf) else os.path.join(BASE, kf)
                try:
                    kw["pkey"] = paramiko.PKey.from_path(kf, self.secret.encode("utf-8") if self.secret else None)
                except FileNotFoundError:
                    self.state, self.message = "error", "Key file not found: %s" % kf
                    return False
                except paramiko.PasswordRequiredException:
                    self.state, self.message = "need_password", "The key file needs its passphrase."
                    return False
                except Exception as e:
                    if not self.secret and "protected" in str(e).lower():
                        self.state, self.message = "need_password", "The key file needs its passphrase."
                    elif self.secret and not kf.lower().endswith(".ppk"):
                        self.secret = None
                        self.state, self.message = "need_password", "Wrong passphrase for the key file. Try again."
                    else:
                        self.state, self.message = "error", ("Couldn't read the key file (%s). It must be in OpenSSH format: "
                                                             "a PuTTY/MobaXterm .ppk key has to be exported with PuTTYgen "
                                                             "(Conversions > Export OpenSSH key)." % e)
                    return False
            else:
                kw["password"] = self.secret
            try:
                client.connect(**kw)
                client.get_transport().set_keepalive(20)
            except paramiko.PasswordRequiredException:
                self.secret = None
                self.state, self.message = "need_password", "The key file needs its passphrase."
            except paramiko.BadHostKeyException:
                self.state, self.message = "error", ("SECURITY WARNING: the server's identity changed since last time. "
                                                     "If IT re-installed the server, delete the known_hosts file next to the app and try again.")
            except paramiko.AuthenticationException:
                if self.auth == "password":
                    self.secret = None
                    self.state, self.message = "need_password", "Wrong username or password for %s. Try again." % self.target
                else:
                    self.state, self.message = "error", "The server refused the key for %s." % self.target
            except (socket.timeout, socket.gaierror, OSError, paramiko.SSHException, EOFError) as e:
                self.state, self.message = "error", "Can't reach %s:%s (%s). Retrying automatically." % (
                    self.s["host"], self.s.get("port", 22), str(e) or e.__class__.__name__)
            else:
                self.client = client
                self.state, self.message = "connected", "Connected to %s" % self.s.get("host")
                self.backoff = 3
                if not self.ever_connected:
                    audit("CONNECT", self.target)
                else:
                    audit("RECONNECT", self.target)
                self.ever_connected = True
                return True
            client.close()
            if self.state == "need_password" and "Wrong" in self.message:
                audit("LOGIN_FAILED", self.target, note=self.message)
            return False

    def open(self, command, pty=True):
        """Open a channel running `command`. Reconnects once if the connection dropped."""
        for attempt in (1, 2):
            with self.lock:
                if not self.alive():
                    if not self.connect():
                        raise ConnectionError(self.message)
                try:
                    chan = self.client.get_transport().open_session(timeout=10)
                    if pty:
                        chan.get_pty(term="dumb", width=220, height=50)
                    chan.exec_command(command)
                    return chan
                except (paramiko.SSHException, OSError, EOFError) as e:
                    if attempt == 2:
                        raise ConnectionError("Could not start the command: %s" % e)
                    self._close()

    def watchdog(self):
        """Background thread: reconnect automatically after a drop."""
        while True:
            time.sleep(2)
            try:
                if self.state in ("need_password",) or (not self.ever_connected and self.state != "error"):
                    continue
                if not self.alive() and time.time() >= self.next_retry:
                    if self.state == "connected":
                        self.state, self.message = "reconnecting", "Connection lost. Reconnecting…"
                        print("Connection lost - reconnecting...")
                    if not self.connect():
                        self.next_retry = time.time() + self.backoff
                        self.backoff = min(self.backoff * 2, 30)
            except Exception as e:  # never let the watchdog die
                print("watchdog:", e)


# --------------------------------------------------------------------------- web app
PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Server Console</title>
<style>html,body{margin:0;height:100%;background:#0f1419}#root{height:100vh}</style></head>
<body><div id="root"></div>
__UI_CORE__
<script>
const TOKEN = "__TOKEN__";
async function api(path, body) {
  const r = await fetch(path, body === undefined ? { headers: { "X-Token": TOKEN } }
    : { method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: "Bad response from the app (" + r.status + ")" }));
  if (!r.ok) { const e = new Error(j.error || r.statusText); e.state = j.state; throw e; }
  return j;
}
const HttpBackend = {
  getConfig: () => api("/api/config"),
  getStatus: () => api("/api/status"),
  connect: secret => api("/api/connect", { secret }),
  reconnect: () => api("/api/reconnect", {}),
  stop: job => api("/api/stop", { job }),
  history: f => api("/api/history?" + new URLSearchParams(f)),
  historyRun: id => api("/api/history/" + id),
  exportCsv(f) { const a = document.createElement("a"); a.href = "/api/history.csv?" + new URLSearchParams(Object.assign({ token: TOKEN }, f)); document.body.appendChild(a); a.click(); a.remove(); },
  troubleConfig: () => api("/api/trouble/config"),
  troubleCase: (test, target) => api("/api/trouble/case?" + new URLSearchParams({ test, target })),
  troubleCases: () => api("/api/trouble/cases"),
  troubleStep: (test, target, step, technician) => api("/api/trouble/step", { test, target, step, technician }),
  troublePart: (test, target, part, technician) => api("/api/trouble/part", { test, target, part, technician }).then(r => r.case),
  troubleClose: (test, target, technician) => api("/api/trouble/close", { test, target, technician }).then(r => r.case),
  troubleCsv() { const a = document.createElement("a"); a.href = "/api/trouble/events.csv?token=" + TOKEN; document.body.appendChild(a); a.click(); a.remove(); },
  troubleTest(test, target, onData, technician) { return streamPost("/api/trouble/test", { test, target, technician }, onData); },
  run(button, values, onData, technician) { return streamPost("/api/run", { button, values, technician }, onData); }
};
async function streamPost(path, payload, onData) {
  {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify(payload) });
    if (!r.ok) { const j = await r.json().catch(() => ({})); const e = new Error(j.error || ("HTTP " + r.status)); e.state = j.state; throw e; }
    const jobId = r.headers.get("X-Job-Id"), reader = r.body.getReader(), dec = new TextDecoder();
    const done = (async () => {
      let trailer = null;
      for (;;) {
        let chunk;
        try { chunk = await reader.read(); } catch (e) { return { error: "Lost contact with the app" }; }
        if (chunk.done) break;
        let t = dec.decode(chunk.value, { stream: true });
        if (trailer !== null) { trailer += t; continue; }
        const i = t.indexOf("\x1e");
        if (i >= 0) { trailer = t.slice(i + 1); t = t.slice(0, i); }
        if (t) onData(t);
      }
      try { return JSON.parse(trailer); } catch (e) { return { error: "The command ended unexpectedly" }; }
    })();
    return { jobId, done };
  }
}
window.consoleUI = ConsoleUI(document.getElementById("root"), HttpBackend);
</script></body></html>'''

TOKEN = secrets.token_urlsafe(24)
app = Flask(__name__)
CFG, CFG_ERRORS, SSH = {}, [], None
JOBS = {}
JOBS_LOCK = threading.Lock()


@app.before_request
def _guard():
    host = (request.host or "").split(":")[0]
    if host not in ("127.0.0.1", "localhost"):
        return "Forbidden", 403
    if request.path.startswith("/api/") and TOKEN not in (request.headers.get("X-Token"), request.args.get("token")):
        return jsonify(error="Please reload the page (the app was restarted)."), 403


@app.after_request
def _headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


@app.get("/")
def index():
    return PAGE.replace("__TOKEN__", TOKEN)


@app.get("/api/config")
def api_config():
    return jsonify(public_config(CFG, CFG_ERRORS))


@app.get("/api/status")
def api_status():
    return jsonify(SSH.status() if SSH else {"state": "error", "message": "config.json has no valid server section.", "target": "?"})


@app.post("/api/connect")
def api_connect():
    if not SSH:
        return api_status()
    secret = (request.get_json(silent=True) or {}).get("secret", "")
    SSH.connect(secret=str(secret))
    return api_status()


@app.post("/api/reconnect")
def api_reconnect():
    if SSH:
        SSH.connect()
    return api_status()


@app.post("/api/stop")
def api_stop():
    jid = (request.get_json(silent=True) or {}).get("job")
    with JOBS_LOCK:
        job = JOBS.get(jid)
    if not job:
        return jsonify(ok=False, error="That command already finished.")
    stop_job(job, "user")
    return jsonify(ok=True)


def stop_job(job, why):
    if job["stopped"]:
        return
    job["stopped"] = why
    chan = job["chan"]
    try:
        if job["pty"]:
            chan.send(b"\x03")          # Ctrl+C, exactly like pressing it in MobaXterm
    except Exception:
        pass

    def _force():
        time.sleep(2)
        if not chan.closed:
            try:
                chan.close()
            except Exception:
                pass
    threading.Thread(target=_force, daemon=True).start()


@app.post("/api/run")
def api_run():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Bad request"), 400
    btn = find_button(CFG, body.get("button"))
    if btn is None or CFG_ERRORS:
        return jsonify(error="Unknown button (or config.json has errors)."), 400
    techs = technicians(CFG)
    tech = str(body.get("technician") or "").strip()
    if techs and tech not in techs:
        return jsonify(error="Please pick your name first (top right: Technician)."), 400
    if not techs:
        tech = PC_USER
    target = SSH.target if SSH else "?"
    raw_vals = body.get("values") if isinstance(body.get("values"), dict) else {}
    shown_inputs = {}
    for i in btn.get("inputs", []):
        v = str(raw_vals.get(i["name"], ""))[:200]
        labels = {o["value"]: o["label"] for o in _norm_options(i.get("options"))}
        shown_inputs[i.get("label") or i["name"]] = labels.get(v, v)
    vals, errs = validate_values(btn, raw_vals)
    if errs:
        audit("REJECTED", target, btn.get("label"), note="; ".join(errs) + " | input=" + json.dumps(raw_vals)[:300], tech=tech)
        history_add(started=_now(), finished=_now(), technician=tech, server=target, button=btn.get("label"),
                    inputs=shown_inputs, command="", status="rejected", output="Blocked, nothing was sent:\n" + "\n".join(errs))
        return jsonify(error=" ".join(errs), errors=errs), 400
    if not SSH:
        return jsonify(error="No server configured."), 503
    cmd = build_command(btn, vals)
    app_cfg = CFG.get("app", {})
    pty = btn.get("pty", app_cfg.get("use_pty", True))
    timeout = btn.get("timeout", app_cfg.get("default_timeout", 300))
    return stream_response(btn.get("label"), cmd, tech, shown_inputs, pty, timeout)


def stream_response(label, cmd, tech, shown_inputs, pty=True, timeout=300, after=None):
    """Run `cmd`, stream its output to the browser, then audit + save to history.
    `after(result, output)` may be a generator that yields extra text and returns a dict for the trailer."""
    btn = {"label": label}
    target = SSH.target
    started = _now()
    try:
        chan = SSH.open(cmd, pty=pty)
    except ConnectionError as e:
        st = SSH.status()
        audit("FAILED", SSH.target, btn.get("label"), cmd, note=str(e), tech=tech)
        history_add(started=started, finished=_now(), technician=tech, server=target, button=btn.get("label"),
                    inputs=shown_inputs, command=cmd, status="error", output=str(e))
        return jsonify(error=str(e), state=st["state"]), 503
    jid = uuid.uuid4().hex
    job = {"chan": chan, "stopped": None, "pty": pty}
    with JOBS_LOCK:
        JOBS[jid] = job
    print("RUN  %-16s %-26s %s" % (tech[:16], btn.get("label"), cmd))
    saved = []

    def generate():
        start = time.time()
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        chan.settimeout(0.25)
        result = {}
        try:
            while True:
                if timeout and not job["stopped"] and time.time() - start > timeout:
                    stop_job(job, "timeout")
                try:
                    data = chan.recv(32768)
                except socket.timeout:
                    if chan.closed:
                        break
                    continue
                if not data:
                    break
                text = clean(dec.decode(data)).replace("\x1e", "")
                if text:
                    saved.append(text)
                    yield text
            tail = clean(dec.decode(b"", final=True))
            if tail:
                saved.append(tail)
                yield tail
            code = None
            for _ in range(40):                       # wait up to 2s for the exit status
                if chan.exit_status_ready():
                    code = chan.recv_exit_status()
                    break
                if chan.closed:
                    break
                time.sleep(0.05)
            if code is None and chan.exit_status_ready():
                code = chan.recv_exit_status()
            if code == -1:
                code = None
            if code is None and job["stopped"]:
                code = 130
            result = {"exit": code, "duration": round(time.time() - start, 2),
                      "stopped": bool(job["stopped"]), "timed_out": job["stopped"] == "timeout"}
            if code is None and not job["stopped"]:
                result["error"] = "Connection lost while the command was running"
            if after:
                gen = after(result, "".join(saved))
                try:
                    while True:
                        t = next(gen)
                        saved.append(t)
                        yield t
                except StopIteration as e:
                    result.update(e.value or {})
            yield "\x1e" + json.dumps(result)
        except GeneratorExit:                          # browser tab closed mid-run
            stop_job(job, "browser closed")
            result = {"exit": None, "duration": round(time.time() - start, 2), "stopped": True}
            raise
        finally:
            with JOBS_LOCK:
                JOBS.pop(jid, None)
            try:
                chan.close()
            except Exception:
                pass
            ev = "STOPPED" if job["stopped"] else "RUN"
            dur = result.get("duration", round(time.time() - start, 2))
            audit(ev, SSH.target, btn.get("label"), cmd, result.get("exit", ""), dur,
                  note=("stopped by " + job["stopped"]) if job["stopped"] else result.get("error", ""), tech=tech)
            code = result.get("exit")
            status = ("timeout" if job["stopped"] == "timeout" else "stopped" if job["stopped"]
                      else "error" if result.get("error") or not result else "ok" if code == 0 else "failed")
            result["status"] = status
            history_add(started=started, finished=_now(), technician=tech, server=target, button=btn.get("label"),
                        inputs=shown_inputs, command=cmd, exit_code=code, duration=dur, status=status,
                        output="".join(saved))

    return Response(generate(), mimetype="text/plain; charset=utf-8",
                    headers={"X-Job-Id": jid, "X-Accel-Buffering": "no", "Cache-Control": "no-store"})


# --------------------------------------------------------------------------- guided troubleshooting
# A "case" is opened when a troubleshooting test fails for a unit (e.g. rack03).
# Each failure moves the case to the next attempt (1 = easy fix, 2 = reseat, 3 = replace).
# The test can only be run again when every step of the current attempt is done (and verified
# where the step has a "verify" command). If the test still fails after the last attempt,
# the case is escalated to an engineer and the test stays locked until an engineer closes it.

def run_sync(cmd, timeout=60):
    """Run a short command and return (exit_code, output). Used for verify steps and failure logs."""
    chan = SSH.open(cmd, pty=False)
    chan.settimeout(0.5)
    out, start = [], time.time()
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    try:
        while time.time() - start < timeout:
            try:
                data = chan.recv(32768)
            except socket.timeout:
                if chan.closed:
                    break
                continue
            if not data:
                break
            out.append(dec.decode(data))
        while chan.recv_stderr_ready():
            out.append(dec.decode(chan.recv_stderr(32768)))
        timed_out = time.time() - start >= timeout
        for _ in range(40):
            if chan.exit_status_ready() or timed_out:
                break
            time.sleep(0.05)
        code = chan.recv_exit_status() if chan.exit_status_ready() else None
    finally:
        chan.close()
    text = clean("".join(out) + dec.decode(b"", final=True))
    if timed_out:
        text += "\n[stopped after %ss]" % timeout
        code = None
    return code, text


def tcfg():
    t = CFG.get("troubleshooting") if isinstance(CFG, dict) else None
    return t if isinstance(t, dict) else {}


def ts_tests():
    return [x for x in tcfg().get("tests", []) if isinstance(x, dict)]


def ts_attempts():
    return [x for x in tcfg().get("attempts", []) if isinstance(x, dict)]


def ts_test(tid):
    for t in ts_tests():
        if t.get("id") == tid:
            return t
    return None


def ts_target(test, value):
    for o in _norm_options((test.get("target") or {}).get("options")):
        if o["value"] == value:
            return o
    return None


def ts_fill(text, test, target, part, for_command):
    t = text.replace("{target}", target["value"] if for_command else target["label"])
    return t.replace("{part}", part or tcfg().get("default_part", "server"))


def validate_troubleshooting(cfg):
    errs = []
    t = cfg.get("troubleshooting")
    if t is None:
        return errs
    if not isinstance(t, dict):
        return ['"troubleshooting" must be an object.']
    tests, atts = t.get("tests", []), t.get("attempts", [])
    if not isinstance(tests, list):
        errs.append('troubleshooting.tests must be a list.')
        tests = []
    ids = set()
    for i, x in enumerate(tests):
        tl = "Troubleshooting test %d" % (i + 1)
        if not isinstance(x, dict):
            errs.append(tl + ": must be an object.")
            continue
        if not x.get("id") or not NAME_RE.match(str(x.get("id")).replace("-", "_")):
            errs.append(tl + ': "id" must be a short name like "rack-test".')
        elif x["id"] in ids:
            errs.append(tl + ': duplicate id "%s".' % x["id"])
        ids.add(x.get("id"))
        for k in ("label", "test_command"):
            if not x.get(k) or not isinstance(x.get(k), str):
                errs.append(tl + ': missing "%s".' % k)
        tg = x.get("target")
        if not isinstance(tg, dict) or not isinstance(tg.get("options"), list) or not tg.get("options"):
            errs.append(tl + ': "target" needs an "options" list (the units a technician can pick, e.g. racks).')
    if tests and (not isinstance(atts, list) or not atts):
        errs.append("troubleshooting.attempts must be a list with at least one attempt.")
        atts = []
    for i, a in enumerate(atts if isinstance(atts, list) else []):
        al = "Troubleshooting attempt %d" % (i + 1)
        if not isinstance(a, dict) or not a.get("name"):
            errs.append(al + ': needs a "name".')
            continue
        if not isinstance(a.get("steps"), list) or not a["steps"]:
            errs.append(al + ': needs a non-empty "steps" list.')
            continue
        for j, st in enumerate(a["steps"]):
            if not isinstance(st, dict) or not isinstance(st.get("text"), str) or not st.get("text"):
                errs.append(al + ', step %d: needs "text".' % (j + 1))
    fm = t.get("failure_map", [])
    if not isinstance(fm, list):
        errs.append("troubleshooting.failure_map must be a list (it can be empty: []).")
    else:
        for i, m in enumerate(fm):
            if not isinstance(m, dict) or not m.get("pattern") or not m.get("part"):
                errs.append('troubleshooting.failure_map entry %d needs "pattern" and "part".' % (i + 1))
                continue
            try:
                re.compile(m["pattern"], re.I)
            except re.error:
                errs.append("troubleshooting.failure_map entry %d: pattern is not a valid regular expression." % (i + 1))
    if not isinstance(t.get("parts", []), list):
        errs.append("troubleshooting.parts must be a list (it can be empty: []).")
    return errs


def ts_public():
    t = tcfg()
    return {
        "tests": [{"id": x.get("id"), "label": x.get("label"), "description": x.get("description", ""),
                   "target_label": (x.get("target") or {}).get("label", "Unit"),
                   "targets": _norm_options((x.get("target") or {}).get("options"))} for x in ts_tests()],
        "attempts": [{"name": a.get("name"), "steps": len(a.get("steps", []))} for a in ts_attempts()],
        "parts": [str(p) for p in t.get("parts", []) if str(p).strip()],
        "default_part": t.get("default_part", "server"),
        "has_map": bool(t.get("failure_map")),
        "engineers": [str(e) for e in t.get("engineers", []) or []],
    }


def ts_init():
    with _db_lock, _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT, test_id TEXT, test_label TEXT, target TEXT, target_label TEXT,
            status TEXT, attempt INTEGER, part TEXT, part_source TEXT, opened TEXT, opened_by TEXT,
            closed TEXT, closed_by TEXT, failure_log TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS case_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, time TEXT, technician TEXT, attempt INTEGER,
            kind TEXT, step INTEGER, detail TEXT, output TEXT)""")


def ts_event(con, case_id, tech, attempt, kind, detail="", step=None, output=""):
    con.execute("INSERT INTO case_events (case_id, time, technician, attempt, kind, step, detail, output) VALUES (?,?,?,?,?,?,?,?)",
                (case_id, _now(), tech, attempt, kind, step, detail, (output or "")[:200000]))
    audit("CASE_" + kind.upper(), SSH.target if SSH else "?", note="case #%s attempt %s %s" % (case_id, attempt, detail), tech=tech)


def ts_active_case(con, test_id, target):
    return con.execute("SELECT * FROM cases WHERE test_id=? AND target=? AND status IN ('open','escalated') ORDER BY id DESC LIMIT 1",
                       (test_id, target)).fetchone()


def ts_view(con, test, target, case):
    atts = ts_attempts()
    v = {"test": test.get("id"), "target": target["value"], "target_label": target["label"], "max_attempts": len(atts)}
    if case is None:
        last = con.execute("SELECT * FROM cases WHERE test_id=? AND target=? ORDER BY id DESC LIMIT 1", (test["id"], target["value"])).fetchone()
        v.update(status="none", can_test=True, lock_reason="", last=dict(last) if last else None, steps=[], events=[])
        return v
    case = dict(case)
    a = case["attempt"]
    att = atts[a - 1] if 0 < a <= len(atts) else {"name": "", "steps": []}
    done = {}
    for e in con.execute("SELECT * FROM case_events WHERE case_id=? AND attempt=? ORDER BY id", (case["id"], a)):
        if e["kind"] in ("step_done", "verify_pass"):
            done[e["step"]] = {"by": e["technician"], "at": e["time"], "output": e["output"]}
        elif e["kind"] == "verify_fail" and e["step"] not in done:
            done.setdefault("fail_%s" % e["step"], {"output": e["output"], "at": e["time"]})
    need_part = a == len(atts) and not case["part"] and bool(ts_public()["parts"])
    steps = []
    for i, st in enumerate(att.get("steps", [])):
        d = done.get(i)
        f = done.get("fail_%s" % i)
        steps.append({"text": ts_fill(st["text"], test, target, case["part"], False), "verify": bool(st.get("verify")),
                      "verify_label": st.get("verify_label", "Check"), "done": bool(d), "by": d and d["by"], "at": d and d["at"],
                      "output": (d or f or {}).get("output", ""), "failed": bool(f and not d)})
    all_done = all(s["done"] for s in steps) and not need_part
    events = [dict(e) for e in con.execute("SELECT id, time, technician, attempt, kind, step, detail FROM case_events WHERE case_id=? ORDER BY id", (case["id"],))]
    lock = ""
    if case["status"] == "escalated":
        lock = "Escalated to an engineer after %d attempts. Only an engineer can close this case." % len(atts)
    elif not all_done:
        lock = "Finish every step of %s first." % att.get("name", "this attempt")
    v.update(case_id=case["id"], status=case["status"], attempt=a, attempt_name=att.get("name", ""), part=case["part"],
             part_source=case["part_source"], need_part=need_part, steps=steps, can_test=case["status"] == "open" and all_done,
             lock_reason=lock, failure_log=case["failure_log"] or "", opened=case["opened"], opened_by=case["opened_by"], events=events)
    return v


def _ts_args(body):
    test = ts_test(body.get("test"))
    if not test:
        return None, None, "Unknown test."
    target = ts_target(test, str(body.get("target", "")))
    if not target:
        return test, None, "Please pick one of the listed units."
    return test, target, ""


def _tech(body):
    techs = technicians(CFG)
    tech = str(body.get("technician") or "").strip()
    if techs and tech not in techs:
        return None
    return tech if techs else PC_USER


@app.get("/api/trouble/config")
def api_ts_config():
    return jsonify(ts_public())


@app.get("/api/trouble/case")
def api_ts_case():
    test, target, err = _ts_args(request.args)
    if err:
        return jsonify(error=err), 400
    with _db_lock, _db() as con:
        return jsonify(ts_view(con, test, target, ts_active_case(con, test["id"], target["value"])))


@app.get("/api/trouble/cases")
def api_ts_cases():
    with _db_lock, _db() as con:
        rows = con.execute("SELECT * FROM cases ORDER BY CASE WHEN status IN ('open','escalated') THEN 0 ELSE 1 END, id DESC LIMIT 200").fetchall()
    return jsonify(cases=[{k: r[k] for k in r.keys() if k != "failure_log"} for r in rows], max_attempts=len(ts_attempts()))


@app.post("/api/trouble/test")
def api_ts_test():
    body = request.get_json(silent=True) or {}
    test, target, err = _ts_args(body)
    tech = _tech(body)
    if err or tech is None:
        return jsonify(error=err or "Please pick your name first (top right: Technician)."), 400
    with _db_lock, _db() as con:
        view = ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))
    if not view["can_test"]:
        audit("CASE_LOCKED", SSH.target, test["label"], note=target["value"] + ": " + view["lock_reason"], tech=tech)
        return jsonify(error="Test is locked. " + view["lock_reason"]), 409
    cmd = ts_fill(test["test_command"], test, target, view.get("part"), True)
    label = "Troubleshoot: " + test["label"]

    def after(result, output):
        stopped = result.get("stopped") or result.get("error") or result.get("exit") is None
        if stopped:
            yield "\n[Test did not finish, so it doesn't count as an attempt.]\n"
            return {}
        passed = result.get("exit") == 0
        log, part, source = "", None, ""
        if not passed and test.get("log_command"):
            yield "\n----- failure log -----\n"
            try:
                _, log = run_sync(ts_fill(test["log_command"], test, target, None, True), 60)
            except ConnectionError as e:
                log = "(could not read the failure log: %s)" % e
            yield log + ("" if log.endswith("\n") else "\n")
        if not passed:
            for m in tcfg().get("failure_map", []) or []:
                try:
                    if re.search(m["pattern"], log + "\n" + output, re.I):
                        part, source = m["part"], "failure log matched: " + m["pattern"]
                        break
                except (re.error, KeyError, TypeError):
                    continue
        with _db_lock, _db() as con:
            case = ts_active_case(con, test["id"], target["value"])
            n = len(ts_attempts())
            if passed:
                if case:
                    con.execute("UPDATE cases SET status='fixed', closed=?, closed_by=? WHERE id=?", (_now(), tech, case["id"]))
                    ts_event(con, case["id"], tech, case["attempt"], "test_pass", "Test passed: fixed on attempt %d" % case["attempt"], output=output)
                    yield "\n[PASSED - case #%d fixed on attempt %d of %d]\n" % (case["id"], case["attempt"], n)
                else:
                    yield "\n[PASSED]\n"
            else:
                if not case:
                    cur = con.execute("INSERT INTO cases (test_id, test_label, target, target_label, status, attempt, part, part_source, opened, opened_by, failure_log) "
                                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (test["id"], test["label"], target["value"], target["label"], "open", 1, part,
                                                                         source, _now(), tech, log[-20000:]))
                    cid = cur.lastrowid
                    ts_event(con, cid, tech, 0, "test_fail", "Test failed - case opened", output=output + log)
                    ts_event(con, cid, tech, 1, "attempt_start", ts_attempts()[0].get("name", "Attempt 1"))
                    yield "\n[FAILED - case #%d opened. Follow the steps for attempt 1 of %d.]\n" % (cid, n)
                else:
                    cid, a = case["id"], case["attempt"]
                    if part and not case["part"]:
                        con.execute("UPDATE cases SET part=?, part_source=? WHERE id=?", (part, source, cid))
                    con.execute("UPDATE cases SET failure_log=? WHERE id=?", (log[-20000:], cid))
                    ts_event(con, cid, tech, a, "test_fail", "Test failed after attempt %d" % a, output=output + log)
                    if a >= n:
                        con.execute("UPDATE cases SET status='escalated' WHERE id=?", (cid,))
                        ts_event(con, cid, tech, a, "escalated", "Still failing after %d attempts - call an engineer" % n)
                        yield "\n[FAILED - all %d attempts used. Case #%d is escalated: STOP and call an engineer.]\n" % (n, cid)
                    else:
                        con.execute("UPDATE cases SET attempt=? WHERE id=?", (a + 1, cid))
                        ts_event(con, cid, tech, a + 1, "attempt_start", ts_attempts()[a].get("name", "Attempt %d" % (a + 1)))
                        yield "\n[FAILED - go to attempt %d of %d.]\n" % (a + 1, n)
            view = ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))
        return {"case": view, "passed": passed}

    return stream_response(label, cmd, tech, {test.get("target", {}).get("label", "Unit"): target["label"]},
                           pty=True, timeout=test.get("timeout", CFG.get("app", {}).get("default_timeout", 300)), after=after)


@app.post("/api/trouble/step")
def api_ts_step():
    body = request.get_json(silent=True) or {}
    test, target, err = _ts_args(body)
    tech = _tech(body)
    if err or tech is None:
        return jsonify(error=err or "Please pick your name first."), 400
    with _db_lock, _db() as con:
        case = ts_active_case(con, test["id"], target["value"])
        if not case or case["status"] != "open":
            return jsonify(error="There is no open case for this unit."), 409
        view = ts_view(con, test, target, case)
    try:
        idx = int(body.get("step"))
    except (TypeError, ValueError):
        return jsonify(error="Bad step."), 400
    nxt = next((i for i, s in enumerate(view["steps"]) if not s["done"]), None)
    if view["need_part"]:
        return jsonify(error="Pick the part to replace first."), 409
    if idx != nxt:
        return jsonify(error="Do the steps in order: step %d is next." % ((nxt or 0) + 1)), 409
    st = ts_attempts()[case["attempt"] - 1]["steps"][idx]
    if st.get("verify"):
        cmd = ts_fill(st["verify"], test, target, case["part"], True)
        try:
            code, out = run_sync(cmd, int(st.get("verify_timeout", 60)))
        except ConnectionError as e:
            code, out = None, str(e)
        ok = code == 0
        history_add(started=_now(), finished=_now(), technician=tech, server=SSH.target, button="Verify: " + view["steps"][idx]["text"][:60],
                    inputs={"Case": "#%d" % case["id"], "Attempt": str(case["attempt"])}, command=cmd, exit_code=code,
                    status="ok" if ok else "failed", output=out)
        with _db_lock, _db() as con:
            ts_event(con, case["id"], tech, case["attempt"], "verify_pass" if ok else "verify_fail",
                     view["steps"][idx]["text"][:200], step=idx, output="$ " + cmd + "\n" + out)
            v = ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))
        return jsonify(ok=ok, output=out, case=v)
    with _db_lock, _db() as con:
        ts_event(con, case["id"], tech, case["attempt"], "step_done", view["steps"][idx]["text"][:200], step=idx)
        v = ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))
    return jsonify(ok=True, case=v)


@app.post("/api/trouble/part")
def api_ts_part():
    body = request.get_json(silent=True) or {}
    test, target, err = _ts_args(body)
    tech = _tech(body)
    part = str(body.get("part", ""))
    if err or tech is None or part not in ts_public()["parts"]:
        return jsonify(error=err or "Pick a part from the list."), 400
    with _db_lock, _db() as con:
        case = ts_active_case(con, test["id"], target["value"])
        if not case or case["status"] != "open":
            return jsonify(error="There is no open case for this unit."), 409
        con.execute("UPDATE cases SET part=?, part_source=? WHERE id=?", (part, "picked by " + tech, case["id"]))
        ts_event(con, case["id"], tech, case["attempt"], "part_chosen", part)
        return jsonify(ok=True, case=ts_view(con, test, target, ts_active_case(con, test["id"], target["value"])))


@app.post("/api/trouble/close")
def api_ts_close():
    body = request.get_json(silent=True) or {}
    test, target, err = _ts_args(body)
    tech = _tech(body)
    if err or tech is None:
        return jsonify(error=err or "Please pick your name first."), 400
    with _db_lock, _db() as con:
        case = ts_active_case(con, test["id"], target["value"])
        if not case or case["status"] != "escalated":
            return jsonify(error="Only an escalated case can be closed. Finish the attempts first."), 409
        engs = [str(e) for e in tcfg().get("engineers", []) or []]
        if engs and tech not in engs:
            return jsonify(error="Only an engineer can close this case (%s)." % ", ".join(engs)), 403
        con.execute("UPDATE cases SET status='closed', closed=?, closed_by=? WHERE id=?", (_now(), tech, case["id"]))
        ts_event(con, case["id"], tech, case["attempt"], "closed", "Closed by engineer " + tech)
        return jsonify(ok=True, case=ts_view(con, test, target, None))


@app.get("/api/trouble/events.csv")
def api_ts_csv():
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["Case", "Test", "Unit", "Case status", "Part", "Time", "Technician", "Attempt", "Event", "Step", "Detail", "Output"])
    with _db_lock, _db() as con:
        for r in con.execute("SELECT e.*, c.test_label, c.target_label, c.status AS cstatus, c.part FROM case_events e "
                             "JOIN cases c ON c.id = e.case_id ORDER BY e.case_id DESC, e.id"):
            wr.writerow([r["case_id"], r["test_label"], r["target_label"], r["cstatus"], r["part"] or "", r["time"], r["technician"],
                         r["attempt"], r["kind"], "" if r["step"] is None else r["step"] + 1, r["detail"], (r["output"] or "")[:32000]])
    name = "troubleshooting_cases_%s.csv" % datetime.datetime.now().strftime("%Y%m%d_%H%M")
    return Response("﻿" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=" + name})


def _filters():
    return {k: (request.args.get(k) or "").strip()[:100] for k in ("technician", "button", "status", "from", "to", "q")}


@app.get("/api/history")
def api_history():
    return jsonify(history_query(_filters()))


@app.get("/api/history/<int:rid>")
def api_history_run(rid):
    r = history_get(rid)
    return jsonify(r) if r else (jsonify(error="Not found"), 404)


@app.get("/api/history.csv")
def api_history_csv():
    name = "server_console_history_%s.csv" % datetime.datetime.now().strftime("%Y%m%d_%H%M")
    return Response(history_csv(_filters()), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=" + name})


# --------------------------------------------------------------------------- main
def main(argv):
    global CFG, CFG_ERRORS, SSH, CONFIG_PATH
    if "--config" in argv:
        CONFIG_PATH = os.path.abspath(argv[argv.index("--config") + 1])
    print("=" * 64)
    print(" Server Console %s" % APP_VERSION)
    print(" Config: %s" % CONFIG_PATH)
    print("=" * 64)
    CFG, CFG_ERRORS = load_config(CONFIG_PATH)
    if CFG_ERRORS:
        print("\nconfig.json has problems:")
        for e in CFG_ERRORS:
            print("  - " + e)
        print("The app will still open and show these errors.\n")
    if "--check" in argv:
        print("OK" if not CFG_ERRORS else "Config has errors.")
        return 0 if not CFG_ERRORS else 2
    history_init(int((CFG.get("app") or {}).get("history_days", 365) or 0) if isinstance(CFG, dict) else 365)
    print(" History: %s" % HISTORY_DB)
    ts_init()
    server = CFG.get("server") if isinstance(CFG, dict) else None
    if isinstance(server, dict) and server.get("host") and server.get("username"):
        SSH = SSHManager(server)
        threading.Thread(target=SSH.connect, daemon=True).start()
        threading.Thread(target=SSH.watchdog, daemon=True).start()

    app_cfg = CFG.get("app", {}) if isinstance(CFG, dict) else {}
    want = int(app_cfg.get("port", 5000))
    srv = None
    for port in range(want, want + 20):
        try:
            srv = make_server("127.0.0.1", port, app, threaded=True)
            break
        except OSError:
            continue
    if srv is None:
        print("Could not find a free port near %d." % want)
        return 1
    url = "http://127.0.0.1:%d/" % port
    print("\n Open this in your browser:  %s" % url)
    print(" Keep this window open while you use Server Console. Close it to quit.\n")
    if app_cfg.get("open_browser", True) and "--no-browser" not in argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
