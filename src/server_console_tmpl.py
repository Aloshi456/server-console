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

APP_VERSION = "2.3"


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


INPUT_TYPES = ("text", "select", "list")
LIST_SPLIT_RE = re.compile(r"[\s,;]+")


def resolve_inputs(cfg, inputs):
    """Turn an inputs list into full input objects. An entry may be a full object, the name of an
    "input_presets" entry ("server"), or {"preset": "server", ...overrides}. Unknown presets come back
    as {"_bad_preset": name} so validate_config can report them. Mirrors SC.resolveInputs."""
    presets = cfg.get("input_presets") if isinstance(cfg, dict) else None
    presets = presets if isinstance(presets, dict) else {}
    out = []
    for i in inputs if isinstance(inputs, list) else []:
        ref, extra = (i, {}) if isinstance(i, str) else (i.get("preset"), i) if isinstance(i, dict) and "preset" in i else (None, None)
        if ref is None:
            out.append(i)
            continue
        p = presets.get(ref)
        if not isinstance(p, dict):
            out.append({"_bad_preset": str(ref)})
            continue
        m = dict(p)
        m.setdefault("name", ref)
        m.update({k: v for k, v in extra.items() if k != "preset"})
        out.append(m)
    return out


def split_list(v):
    """Items typed/scanned/pasted into a "list" input: split on spaces, new lines, commas or ;  (duplicates dropped)."""
    seen, items = set(), []
    for x in LIST_SPLIT_RE.split(str(v or "")):
        if x and x not in seen:
            seen.add(x)
            items.append(x)
    return items


def _check_runnable(errs, bl, b, cfg):
    """Checks shared by plain buttons and category actions: command, timeout, inputs."""
    cmd = b.get("command")
    if not cmd or not isinstance(cmd, str):
        errs.append(bl + ': missing "command".')
        return
    if "timeout" in b and not (isinstance(b["timeout"], (int, float)) and not isinstance(b["timeout"], bool) and b["timeout"] >= 0):
        errs.append(bl + ": timeout must be a number of seconds (0 = no limit).")
    raw_inputs = b.get("inputs", [])
    if not isinstance(raw_inputs, list):
        errs.append(bl + ': "inputs" must be a list.')
        return
    names = set()
    for ii, i in enumerate(resolve_inputs(cfg, raw_inputs)):
        il = bl + ", input %d" % (ii + 1)
        if not isinstance(i, dict):
            errs.append(il + ": must be an object or the name of an input preset.")
            continue
        if "_bad_preset" in i:
            errs.append(il + ': there is no input preset called "%s" (see "input_presets").' % i["_bad_preset"])
            continue
        n = i.get("name")
        if not n or not isinstance(n, str) or not NAME_RE.match(n):
            errs.append(il + ': "name" must be letters/numbers/_ (e.g. "rack").')
            continue
        if n in names:
            errs.append(il + ': duplicate name "%s".' % n)
        names.add(n)
        t = i.get("type", "text")
        if t not in INPUT_TYPES:
            errs.append(il + ': type must be "text", "select" or "list".')
        if t == "select":
            if not isinstance(i.get("options"), list) or not i.get("options"):
                errs.append(il + ': a select needs a non-empty "options" list.')
            else:
                vals = [o["value"] for o in _norm_options(i["options"])]
                if any(re.search(r"[\n\r\x00]", v) for v in vals):
                    errs.append(il + ": option values can't contain line breaks.")
                if "default" in i and str(i["default"]) not in vals:
                    errs.append(il + ": default must be one of the option values.")
        if t == "list" and "max_items" in i and not (isinstance(i["max_items"], int) and not isinstance(i["max_items"], bool) and i["max_items"] > 0):
            errs.append(il + ": max_items must be a whole number above 0.")
        if "pattern" in i:
            try:
                re.compile(i["pattern"])
            except (re.error, TypeError):
                errs.append(il + ": pattern is not a valid regular expression.")
        if "{%s}" % n not in cmd:
            errs.append(il + ": command never uses {%s}." % n)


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
        gw = s.get("gateway")
        if gw is not None:   # MobaXterm: Edit session > Network settings > SSH gateway (jump host); a list = a chain
            if isinstance(gw, list):
                if not gw:
                    errs.append("server.gateway is an empty list: use null for no gateway.")
                elif len(gw) > MAX_GATEWAYS:
                    errs.append("server.gateway: at most %d gateways in a chain." % MAX_GATEWAYS)
                items = [("server.gateway[%d]" % (n + 1), g) for n, g in enumerate(gw)]
            else:
                items = [("server.gateway", gw)]
            for gl, g in items:
                if not isinstance(g, dict):
                    errs.append('%s must be {"host": ..., "username": ...}%s.' % (gl, "" if gl != "server.gateway" else " or null (no gateway)"))
                    continue
                if not g.get("host") or not isinstance(g.get("host"), str):
                    errs.append("%s.host is missing (the SSH gateway / jump host from MobaXterm's Network settings)." % gl)
                if "username" in g and not (isinstance(g["username"], str) and g["username"]):
                    errs.append("%s.username must be text (leave it out to use server.username)." % gl)
                if g.get("auth", "same") not in ("same", "password", "key"):
                    errs.append('%s.auth must be "same" (use the server login), "password" or "key".' % gl)
                if g.get("auth") == "key" and not g.get("key_file"):
                    errs.append('%s.auth is "key" but %s.key_file is empty.' % (gl, gl))
                if "port" in g and not (isinstance(g["port"], int) and not isinstance(g["port"], bool) and 0 < g["port"] < 65536):
                    errs.append("%s.port must be a number like 22." % gl)
    a = cfg.get("app", {})
    if not isinstance(a, dict):
        errs.append('"app" must be an object.')
    elif "technicians" in a and not (isinstance(a["technicians"], list) and all(isinstance(t, str) and t.strip() for t in a["technicians"])):
        errs.append('app.technicians must be a list of names, e.g. ["Ali", "Sam"] (or [] to use the Windows login).')
    errs += validate_troubleshooting(cfg)
    ps = cfg.get("input_presets", {})
    if not isinstance(ps, dict):
        errs.append('"input_presets" must be an object like {"server": {...}}.')
    else:
        for k, p in ps.items():
            if not NAME_RE.match(str(k)) or not isinstance(p, dict):
                errs.append('input_presets "%s": the key must be letters/numbers/_ and the value an input object.' % k)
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
            if "actions" not in b:
                _check_runnable(errs, bl, b, cfg)
                continue
            # A category button: one entry in the sidebar, an "Action" dropdown picks the command.
            acts = b.get("actions")
            if not isinstance(acts, list) or not acts:
                errs.append(bl + ': "actions" must be a non-empty list.')
                continue
            if "command" in b:
                errs.append(bl + ': has both "command" and "actions" - keep only one.')
            alabels = set()
            for ai, a in enumerate(acts):
                al = bl + ", action %d" % (ai + 1) + (' "%s"' % a.get("label") if isinstance(a, dict) and a.get("label") else "")
                if not isinstance(a, dict):
                    errs.append(al + ": must be an object.")
                    continue
                if not a.get("label") or not isinstance(a.get("label"), str):
                    errs.append(al + ': missing "label".')
                elif a["label"] in alabels:
                    errs.append(al + ": duplicate action label in this button.")
                else:
                    alabels.add(a["label"])
                _check_runnable(errs, al, a, cfg)
    return errs


def public_config(cfg, errors):
    """What the browser is allowed to see (never the password). Mirrors SC.publicConfig."""
    s = cfg.get("server", {}) if isinstance(cfg, dict) else {}
    port = s.get("port", 22)
    groups = []
    for gi, g in enumerate(cfg.get("groups", []) if isinstance(cfg, dict) else []):
        btns = []
        for bi, b in enumerate(g.get("buttons", [])):
            pb = _public_runnable(cfg, b, "g%db%d" % (gi, bi))
            if isinstance(b.get("actions"), list):
                pb["actions"] = [dict(_public_runnable(cfg, a, "g%db%da%d" % (gi, bi, ai)), label="%s › %s" % (b.get("label"), a.get("label")),
                                      short=a.get("label"), menu=str(a.get("menu", "")))
                                 for ai, a in enumerate(b["actions"]) if isinstance(a, dict)]
            btns.append(pb)
        groups.append({"name": g.get("name"), "buttons": btns})
    return {
        "server": {"name": s.get("name") or s.get("host") or "server",
                   "target": "%s@%s%s" % (s.get("username", "?"), s.get("host", "?"), "" if port == 22 else ":%s" % port) + _gw_suffix(s),
                   "auth": s.get("auth", "password")},
        "app": {"technicians": technicians(cfg), "pc_user": PC_USER},
        "groups": groups, "errors": errors,
    }


def _public_input(i):
    return {
        "name": i.get("name"), "label": i.get("label") or i.get("name"), "type": i.get("type", "text"),
        "options": _norm_options(i.get("options")),
        "default": str(i["default"]) if "default" in i else "",
        "placeholder": i.get("placeholder", ""), "hint": i.get("hint", ""), "pattern": i.get("pattern"),
        "max_length": i.get("max_length"), "required": i.get("required"),
        "max_items": i.get("max_items"), "remember": bool(i.get("remember")),
    }


def _public_runnable(cfg, b, rid):
    return {
        "id": rid, "label": b.get("label"), "description": b.get("description", ""),
        "command": b.get("command", ""), "confirm": b.get("confirm", False),
        "inputs": [_public_input(i) for i in resolve_inputs(cfg, b.get("inputs", [])) if isinstance(i, dict) and "_bad_preset" not in i],
    }


MAX_GATEWAYS = 5


def _gateways(s):
    """server.gateway as a list in travel order: null -> [], one object -> [it], a list -> the list."""
    gw = s.get("gateway") if isinstance(s, dict) else None
    items = gw if isinstance(gw, list) else [gw] if gw is not None else []
    return [g for g in items if isinstance(g, dict) and g.get("host")]


def _gw_suffix(s):
    gws = _gateways(s)
    if not gws:
        return ""
    return " via " + " → ".join("%s@%s%s" % (g.get("username") or s.get("username", "?"), g["host"],
                                              "" if g.get("port", 22) == 22 else ":%s" % g.get("port")) for g in gws)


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
    """Return what id "g<group>b<button>" (plain button) or "g<group>b<button>a<action>" (an action of a
    category button) runs: label, command, resolved inputs, confirm, timeout, pty. None if unknown."""
    m = re.match(r"^g(\d+)b(\d+)(?:a(\d+))?$", str(bid or ""))
    if not m:
        return None
    try:
        b = cfg["groups"][int(m.group(1))]["buttons"][int(m.group(2))]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(b, dict):
        return None
    acts = b.get("actions")
    if m.group(3) is None:
        if acts is not None:
            return None                      # a category button needs an action
        src, label = b, b.get("label")
    else:
        if not isinstance(acts, list):
            return None
        try:
            src = acts[int(m.group(3))]
        except IndexError:
            return None
        if not isinstance(src, dict):
            return None
        label = "%s › %s" % (b.get("label"), src.get("label"))
    eff = {"label": label, "command": src.get("command"), "confirm": src.get("confirm", False),
           "inputs": [i for i in resolve_inputs(cfg, src.get("inputs", [])) if isinstance(i, dict) and "_bad_preset" not in i]}
    for k in ("timeout", "pty"):
        if k in src:
            eff[k] = src[k]
        elif k in b:
            eff[k] = b[k]
    return eff


def _check_item(label, v, inp):
    """One typed value (or one item of a list). Returns an error message or None."""
    mx = inp.get("max_length") or 64
    if len(v) > mx:
        return "%s: too long (max %d characters)." % (label, mx)
    if not SAFE_RE.match(v):
        return ("%s: only letters, numbers and . _ : @ , + = / - are allowed "
                "(no spaces, ; | & $ ` quotes or brackets)." % label)
    if v.startswith("-"):
        return "%s: can't start with a dash (-)." % label
    if ".." in v:
        return '%s: can\'t contain "..".' % label
    if inp.get("pattern") and not re.fullmatch("(?:%s)" % inp["pattern"], v):
        return "%s: %s" % (label, inp["hint"]) if inp.get("hint") else "%s: doesn't match the expected format." % label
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
        if inp.get("type") == "list":
            # Several values (e.g. servers): each one is checked like a text box, then they are
            # passed as separate, individually quoted words.
            items = split_list(v)
            mxi = inp.get("max_items") or 64
            if not items:
                if inp.get("required") is False:
                    out[name] = ""
                else:
                    errors.append("%s: enter at least one." % label)
            elif len(items) > mxi:
                errors.append("%s: too many (%d entered, max %d)." % (label, len(items), mxi))
            else:
                bad = [e for e in (_check_item('%s "%s"' % (label, x[:40]), x, inp) for x in items) if e]
                if bad:
                    errors.extend(bad[:5] + (["%s: … and %d more problems." % (label, len(bad) - 5)] if len(bad) > 5 else []))
                else:
                    out[name] = " ".join(shlex.quote(x) for x in items)
            continue
        v = v.strip()
        if not v:
            if inp.get("required") is False:
                out[name] = ""
            else:
                errors.append("%s is required." % label)
            continue
        e = _check_item(label, v, inp)
        if e:
            errors.append(e)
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


def _target_str(user, host, port):
    return "%s@%s%s" % (user, host, "" if int(port or 22) == 22 else ":%s" % port)


class SSHManager:
    """One SSH session to config.json's server, optionally through an SSH gateway (jump host),
    the same way MobaXterm's "SSH gateway" setting works: log in to the gateway, open a tunnel
    from it to the server, then log in to the server through that tunnel."""

    def __init__(self, server):
        self.s = server
        self.hops = []
        gws = _gateways(server)
        for n, gw in enumerate(gws):                       # gateway 1, gateway 2, ... in travel order
            h = self._hop(gw, "gateway", server)
            h["index"], h["count"] = n + 1, len(gws)
            self.hops.append(h)
        self.hops.append(self._hop(server, "server", None))
        self.client = None
        self.gw_clients = []
        self.pending = None                  # the hop whose password/passphrase we are waiting for
        self.lock = threading.RLock()
        self.state, self.message = "disconnected", "Not connected yet."
        self.ever_connected = False
        self.next_retry = 0.0
        self.backoff = 3

    @staticmethod
    def _hop(d, role, parent):
        same = role == "gateway" and d.get("auth", "same") == "same"
        src = parent if same else d
        auth = src.get("auth", "password")
        return {"role": role, "host": d["host"], "port": int(d.get("port", 22)),
                "username": d.get("username") or (parent or {}).get("username"), "auth": auth,
                "key_file": src.get("key_file", ""), "same": same,
                "secret": None if same else ((d.get("password") if auth == "password" else d.get("key_passphrase")) or None)}

    @property
    def server_hop(self):
        return self.hops[-1]

    @property
    def gateways(self):
        return self.hops[:-1]

    @property
    def gw_client(self):               # first gateway's connection (None without a gateway)
        return self.gw_clients[0] if self.gw_clients else None

    def _secret(self, h):
        return self.server_hop["secret"] if h["same"] else h["secret"]

    def _set_secret(self, h, value):
        (self.server_hop if h["same"] else h)["secret"] = value

    def _hop_name(self, h):
        t = _target_str(h["username"], h["host"], h["port"])
        if h["role"] != "gateway":
            return t
        return "the gateway %s" % t if h["count"] == 1 else "gateway %d of %d (%s)" % (h["index"], h["count"], t)

    @property
    def target(self):
        s = self.server_hop
        t = _target_str(s["username"], s["host"], s["port"])
        return t + (" via " + " → ".join(_target_str(g["username"], g["host"], g["port"]) for g in self.gateways) if self.gateways else "")

    def alive(self):
        """True when every hop's connection is up (server, and the gateway if there is one)."""
        if len(self.gw_clients) != len(self.gateways):
            return False
        for c in [self.client] + self.gw_clients:
            t = c.get_transport() if c else None
            if not (t and t.is_active()):
                return False
        return True

    def status(self):
        if self.state == "connected" and not self.alive():
            self.state, self.message = "reconnecting", "Connection lost. Reconnecting…"
        st = {"state": self.state, "message": self.message, "target": self.target}
        if self.state == "need_password" and self.pending is not None:
            h = self.server_hop if self.pending["same"] else self.pending   # a shared password belongs to the server login
            st["prompt"] = {"for": h["role"], "target": _target_str(h["username"], h["host"], h["port"]),
                            "kind": "passphrase" if h["auth"] == "key" else "password",
                            "shared": any(g["same"] for g in self.gateways)}
            if h["role"] == "gateway":
                st["prompt"].update(index=h["index"], count=h["count"])
        return st

    def _close(self):
        for c in [self.client] + self.gw_clients[::-1]:      # innermost first
            if c:
                try:
                    c.close()
                except Exception:
                    pass
        self.client, self.gw_clients = None, []

    def _need(self, h, msg):
        self.pending = h
        self.state, self.message = "need_password", msg

    def _ask(self, h):
        shared = [g for g in self.gateways if g["same"]]
        if shared and (h["same"] or h is self.server_hop):
            self._need(h, "Enter the password for %s (also used for %s)." % (
                _target_str(self.server_hop["username"], self.server_hop["host"], self.server_hop["port"]),
                ", ".join(self._hop_name(g) for g in shared)))
        else:
            self._need(h, "Enter the password for %s." % self._hop_name(h))

    def _pkey(self, h):
        """Load the hop's key file. Returns (pkey, ok). On a problem the state/message is set."""
        kf = os.path.expandvars(os.path.expanduser(h["key_file"] or ""))
        kf = kf if os.path.isabs(kf) else os.path.join(BASE, kf)
        sec = self._secret(h)
        who = " (for %s)" % self._hop_name(h) if len(self.hops) > 1 else ""
        try:
            return paramiko.PKey.from_path(kf, sec.encode("utf-8") if sec else None), True
        except FileNotFoundError:
            self.state, self.message = "error", "Key file not found%s: %s" % (who, kf)
        except paramiko.PasswordRequiredException:
            self._need(h, "The key file%s needs its passphrase." % who)
        except Exception as e:
            if not sec and "protected" in str(e).lower():
                self._need(h, "The key file%s needs its passphrase." % who)
            elif sec and not kf.lower().endswith(".ppk"):
                self._set_secret(h, None)
                self._need(h, "Wrong passphrase for the key file%s. Try again." % who)
            else:
                self.state, self.message = "error", ("Couldn't read the key file%s (%s). It must be in OpenSSH format: "
                                                     "a PuTTY/MobaXterm .ppk key has to be exported with PuTTYgen "
                                                     "(Conversions > Export OpenSSH key)." % (who, e))
        return None, False

    def connect(self, secret=None):
        with self.lock:
            if secret is not None:
                h = self.pending
                if h is None:   # no prompt shown yet: the first hop that uses a password/passphrase
                    h = next((x for x in self.hops if not self._secret(x)), self.server_hop)
                self._set_secret(h, secret or None)
                self.pending = None
            if self.hops[0]["auth"] == "password" and not self._secret(self.hops[0]):
                self._ask(self.hops[0])          # nothing to try yet
                return False
            self.state, self.message = "connecting", "Connecting to %s…" % (
                ", then ".join([g["host"] + " (gateway)" for g in self.gateways] + [self.server_hop["host"]]))
            self._close()
            sock, clients = None, []
            for i, h in enumerate(self.hops):
                client = paramiko.SSHClient()
                if os.path.exists(KNOWN_HOSTS):
                    try:
                        client.load_host_keys(KNOWN_HOSTS)
                    except Exception as e:
                        print("Could not read known_hosts:", e)
                client.set_missing_host_key_policy(_SaveNewHostKey())
                kw = dict(hostname=h["host"], port=h["port"], username=h["username"], timeout=10, banner_timeout=15,
                          auth_timeout=15, look_for_keys=False, allow_agent=False)
                if sock is not None:
                    kw["sock"] = sock
                if h["auth"] == "password" and not self._secret(h):
                    self._ask(h)                 # the gateway login worked; now ask for this hop's password
                    break
                if h["auth"] == "key":
                    kw["pkey"], ok = self._pkey(h)
                    if not ok:
                        break
                else:
                    kw["password"] = self._secret(h)
                try:
                    client.connect(**kw)
                    client.get_transport().set_keepalive(20)
                except paramiko.PasswordRequiredException:
                    self._set_secret(h, None)
                    self._need(h, "The key file needs its passphrase.")
                except paramiko.BadHostKeyException:
                    self.state, self.message = "error", ("SECURITY WARNING: the identity of %s changed since last time. "
                                                         "If IT re-installed it, delete the known_hosts file next to the app and try again."
                                                         % self._hop_name(h))
                except paramiko.AuthenticationException:
                    if h["auth"] == "password":
                        self._set_secret(h, None)
                        self._need(h, "Wrong username or password for %s. Try again." % self._hop_name(h))
                    else:
                        name = self._hop_name(h)
                        self.state, self.message = "error", name[:1].upper() + name[1:] + " refused the key."
                except (socket.timeout, socket.gaierror, OSError, paramiko.SSHException, EOFError) as e:
                    why = str(e) or e.__class__.__name__
                    if h["role"] == "gateway" and sock is None:
                        self.state, self.message = "error", "Can't reach %s%s:%s (%s). Retrying automatically." % (
                            "the gateway " if h["count"] == 1 else "gateway 1 of %d at " % h["count"], h["host"], h["port"], why)
                    elif h["role"] == "gateway":
                        self.state, self.message = "error", ("Reached %s through the previous gateway, but the SSH login there failed (%s). "
                                                             "Retrying automatically." % (self._hop_name(h), why))
                    elif sock is not None:
                        self.state, self.message = "error", ("Reached %s through the gateway, but the SSH login there failed (%s). "
                                                             "Retrying automatically." % (h["host"], why))
                    else:
                        self.state, self.message = "error", "Can't reach %s:%s (%s). Retrying automatically." % (h["host"], h["port"], why)
                else:
                    clients.append(client)
                    if i + 1 < len(self.hops):          # tunnel from this hop to the next one
                        nxt = self.hops[i + 1]
                        try:
                            sock = client.get_transport().open_channel("direct-tcpip", (nxt["host"], nxt["port"]), ("127.0.0.1", 0), timeout=10)
                        except (paramiko.ChannelException, paramiko.SSHException, OSError, EOFError) as e:
                            why = getattr(e, "text", "") or str(e) or e.__class__.__name__
                            self.state, self.message = "error", (
                                "%s is up, but it could not open a connection to %s:%s (%s). Check that address in "
                                "config.json, and that the gateway allows forwarding (AllowTcpForwarding). Retrying automatically."
                                % (self._hop_name(h)[:1].upper() + self._hop_name(h)[1:], nxt["host"], nxt["port"], why))
                            break
                    continue
                client.close()
                break
            else:
                self.client = clients[-1]
                self.gw_clients = clients[:-1]
                self.state, self.message = "connected", "Connected to %s" % self.server_hop["host"] + (
                    " via %s" % " → ".join(g["host"] for g in self.gateways) if self.gateways else "")
                self.backoff = 3
                audit("RECONNECT" if self.ever_connected else "CONNECT", self.target)
                self.ever_connected = True
                return True
            for c in clients:
                try:
                    c.close()
                except Exception:
                    pass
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
  troubleClose: (test, target, technician) => api("/api/trouble/close", { test, target, technician }).then(r => r.case),
  troubleCsv() { const a = document.createElement("a"); a.href = "/api/trouble/events.csv?token=" + TOKEN; document.body.appendChild(a); a.click(); a.remove(); },
  troubleTest(test, target, onData, technician, draft) { draft = draft || {}; return streamPost("/api/trouble/test", { test, target, technician, software: draft.software || [], hardware: draft.hardware || [], feedback: draft.feedback || "" }, onData); },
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
        v = str(raw_vals.get(i["name"], ""))
        if i.get("type") == "list":
            items = split_list(v)
            shown_inputs[i.get("label") or i["name"]] = (", ".join(items))[:1000]
            continue
        v = v[:200]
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


def ts_fill(text, target, for_command=True):
    return text.replace("{target}", target["value"] if for_command else target["label"])


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-") or "action"


def ts_actions(t=None):
    """{"software": [{"id","label"}], "hardware": [...]}. Items may be plain strings (id = slug of the text).
    A config from v2.2 (fixed "attempts") is still accepted: each attempt becomes a hardware action."""
    t = tcfg() if t is None else t
    a = t.get("actions")
    if not isinstance(a, dict) and isinstance(t.get("attempts"), list):
        a = {"software": [], "hardware": [re.sub(r"^Attempt \d+:\s*", "", str(x.get("name", ""))) for x in t["attempts"] if isinstance(x, dict)]}
    out = {}
    for kind in ("software", "hardware"):
        items = []
        for x in (a or {}).get(kind, []) if isinstance(a, dict) else []:
            if isinstance(x, str) and x.strip():
                items.append({"id": _slug(x), "label": x.strip()})
            elif isinstance(x, dict) and x.get("label"):
                items.append({"id": str(x.get("id") or _slug(x["label"])), "label": str(x["label"])})
        out[kind] = items
    return out


TS_FEEDBACK_DEFAULT = {"required": True, "min_length": 10, "max_length": 2000,
                       "prompt": "What did you do and what did you notice? (e.g. which DIMM you reseated, anything that looked wrong)"}
TS_SIG_DEFAULT = r"(?i)\b(error|errors|fail|failed|failure|fatal|critical|uncorrectable|timeout|timed out|mismatch|degraded|not found|hang)\b"
TS_TIME_RE = re.compile(r"\b\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?\b|\b[A-Z][a-z]{2} +\d{1,2} \d\d:\d\d:\d\d\b|\b\d\d:\d\d:\d\d(?:\.\d+)?\b")
TS_NUM_RE = re.compile(r"(?<![A-Za-z_0-9])\d+(?:\.\d+)?(?![A-Za-z_0-9])")
TS_OUTCOMES = {"same": "Option 1 - Same fail log, no improvement",
               "different": "Option 2 - Different log, partial improvement",
               "resolved": "Option 3 - Failure mode resolved"}


def ts_feedback_cfg():
    f = dict(TS_FEEDBACK_DEFAULT)
    if isinstance(tcfg().get("feedback"), dict):
        f.update({k: v for k, v in tcfg()["feedback"].items() if k in f})
    return f


def ts_signature(log):
    """The failure 'fingerprint' of a log: its error lines, with timestamps and plain numbers (counts,
    PIDs, durations) blanked so the same fault gives the same fingerprint. Names like DIMM_A2, rack03
    and hex codes are kept, so a different part or code counts as a different failure."""
    sig = tcfg().get("signature") if isinstance(tcfg().get("signature"), dict) else {}
    try:
        keep = re.compile(sig.get("pattern") or TS_SIG_DEFAULT)
    except re.error:
        keep = re.compile(TS_SIG_DEFAULT)
    ignore = None
    if sig.get("ignore"):
        try:
            ignore = re.compile(sig["ignore"])
        except re.error:
            ignore = None
    out = set()
    for line in clean(log or "").splitlines():
        if not keep.search(line):
            continue
        s = TS_TIME_RE.sub(" ", line)
        if ignore:
            s = ignore.sub(" ", s)
        s = re.sub(r"\s+", " ", TS_NUM_RE.sub("#", s)).strip().lower()
        if s:
            out.add(s)
    return sorted(out)


def ts_classify(passed, before_log, after_log):
    """Option 3 if the test passed; else Option 1 if the new log has the same failure fingerprint
    as the one the technician worked on, Option 2 if it changed. Returns (outcome, changes)."""
    if passed:
        return "resolved", {"gone": ts_signature(before_log), "new": []}
    a, b = ts_signature(before_log), ts_signature(after_log)
    if not a and not b:   # no recognisable error lines: compare the (normalised) logs themselves
        norm = lambda x: re.sub(r"\s+", " ", TS_NUM_RE.sub("#", TS_TIME_RE.sub(" ", clean(x or "")))).strip()
        return ("same" if norm(before_log) == norm(after_log) else "different"), {"gone": [], "new": []}
    return ("same" if a == b else "different"), {"gone": [x for x in a if x not in b], "new": [x for x in b if x not in a]}


def validate_troubleshooting(cfg):
    errs = []
    t = cfg.get("troubleshooting")
    if t is None:
        return errs
    if not isinstance(t, dict):
        return ['"troubleshooting" must be an object.']
    tests = t.get("tests", [])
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
    a = t.get("actions")
    if a is not None:
        if not isinstance(a, dict):
            errs.append('troubleshooting.actions must be {"software": [...], "hardware": [...]}.')
        else:
            for kind in ("software", "hardware"):
                if kind in a and not isinstance(a[kind], list):
                    errs.append("troubleshooting.actions.%s must be a list." % kind)
            for k in a:
                if k not in ("software", "hardware") and not str(k).startswith("_"):
                    errs.append('troubleshooting.actions: unknown list "%s" (use "software" and "hardware").' % k)
    elif tests and not isinstance(t.get("attempts"), list):
        errs.append('troubleshooting.actions is missing: add {"software": [...], "hardware": [...]} (the actions technicians can tick).')
    acts = ts_actions(t)
    seen = set()
    for kind in ("software", "hardware"):
        for x in acts[kind]:
            if x["id"] in seen:
                errs.append('troubleshooting.actions: duplicate action "%s".' % x["label"])
            seen.add(x["id"])
    if tests and not seen:
        errs.append("troubleshooting.actions needs at least one software or hardware action.")
    if "max_rounds" in t and not (isinstance(t["max_rounds"], int) and not isinstance(t["max_rounds"], bool) and t["max_rounds"] >= 0):
        errs.append("troubleshooting.max_rounds must be a whole number (0 = never escalate).")
    fb = t.get("feedback", {})
    if not isinstance(fb, dict):
        errs.append("troubleshooting.feedback must be an object.")
    else:
        for k in ("min_length", "max_length"):
            if k in fb and not (isinstance(fb[k], int) and not isinstance(fb[k], bool) and fb[k] >= 0):
                errs.append("troubleshooting.feedback.%s must be a whole number." % k)
    sg = t.get("signature", {})
    if isinstance(sg, dict):
        for k in ("pattern", "ignore"):
            if sg.get(k):
                try:
                    re.compile(sg[k])
                except (re.error, TypeError):
                    errs.append("troubleshooting.signature.%s is not a valid regular expression." % k)
    return errs


def ts_max_rounds():
    m = tcfg().get("max_rounds", 3)
    return m if isinstance(m, int) and not isinstance(m, bool) and m >= 0 else 3


def ts_public():
    t = tcfg()
    return {
        "tests": [{"id": x.get("id"), "label": x.get("label"), "description": x.get("description", ""),
                   "target_label": (x.get("target") or {}).get("label", "Unit"),
                   "targets": _norm_options((x.get("target") or {}).get("options"))} for x in ts_tests()],
        "actions": ts_actions(), "feedback": ts_feedback_cfg(), "max_rounds": ts_max_rounds(),
        "outcomes": TS_OUTCOMES, "engineers": [str(e) for e in t.get("engineers", []) or []],
    }


def ts_init():
    # New tables (v2.3). The v2.2 "cases"/"case_events" tables are left untouched in history.db.
    with _db_lock, _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS ts_cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT, test_id TEXT, test_label TEXT, target TEXT, target_label TEXT,
            status TEXT, round INTEGER, opened TEXT, opened_by TEXT, closed TEXT, closed_by TEXT,
            first_log TEXT, current_log TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS ts_rounds (
            id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, round INTEGER, technician TEXT, started TEXT, finished TEXT,
            software TEXT, hardware TEXT, feedback TEXT, outcome TEXT, gone TEXT, new TEXT, before_log TEXT, after_log TEXT)""")


def ts_active_case(con, test_id, target):
    return con.execute("SELECT * FROM ts_cases WHERE test_id=? AND target=? AND status IN ('open','escalated') ORDER BY id DESC LIMIT 1",
                       (test_id, target)).fetchone()


def _labels(ids, kind):
    m = {a["id"]: a["label"] for a in ts_actions()[kind]}
    return [m.get(i, i) for i in ids]


def ts_view(con, test, target, case):
    v = {"test": test.get("id"), "target": target["value"], "target_label": target["label"], "max_rounds": ts_max_rounds()}
    if case is None:
        last = con.execute("SELECT id, status, round, opened, closed, closed_by FROM ts_cases WHERE test_id=? AND target=? ORDER BY id DESC LIMIT 1",
                           (test["id"], target["value"])).fetchone()
        v.update(status="none", can_test=True, lock_reason="", last=dict(last) if last else None, rounds=[], fail_log="")
        return v
    case = dict(case)
    rounds = []
    for r in con.execute("SELECT * FROM ts_rounds WHERE case_id=? ORDER BY round", (case["id"],)):
        sw, hw = json.loads(r["software"] or "[]"), json.loads(r["hardware"] or "[]")
        rounds.append({"round": r["round"], "technician": r["technician"], "time": r["finished"], "software": _labels(sw, "software"),
                       "hardware": _labels(hw, "hardware"), "feedback": r["feedback"], "outcome": r["outcome"],
                       "gone": json.loads(r["gone"] or "[]"), "new": json.loads(r["new"] or "[]")})
    lock = ""
    if case["status"] == "escalated":
        lock = "Escalated to an engineer after %d rounds without a fix. Only an engineer can close this case." % len(rounds)
    v.update(case_id=case["id"], status=case["status"], round=case["round"], opened=case["opened"], opened_by=case["opened_by"],
             fail_log=case["current_log"] or "", first_log=case["first_log"] or "", rounds=rounds,
             can_test=case["status"] == "open", lock_reason=lock)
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


def ts_check_round(body):
    """Validate the technician's ticked actions + feedback. Returns (software_ids, hardware_ids, feedback, errors)."""
    acts, fb, errs = ts_actions(), ts_feedback_cfg(), []
    picked = {}
    for kind in ("software", "hardware"):
        raw = body.get(kind) if isinstance(body.get(kind), list) else []
        valid = {a["id"] for a in acts[kind]}
        bad = [str(x)[:40] for x in raw if str(x) not in valid]
        if bad:
            errs.append("Unknown %s action: %s." % (kind, ", ".join(bad)))
        picked[kind] = [a["id"] for a in acts[kind] if a["id"] in {str(x) for x in raw}]
    if not picked["software"] and not picked["hardware"]:
        errs.append("Tick at least one action you did (software or hardware).")
    text = CTRL_RE.sub("", str(body.get("feedback") or "")).strip()
    if fb["required"] and len(text) < max(1, fb["min_length"]):
        errs.append("Write your feedback first (at least %d characters)." % max(1, fb["min_length"]))
    if len(text) > fb["max_length"]:
        errs.append("Feedback is too long (max %d characters)." % fb["max_length"])
    return picked["software"], picked["hardware"], text, errs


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
        rows = con.execute("SELECT id, test_id, test_label, target, target_label, status, round, opened, opened_by, closed, closed_by "
                           "FROM ts_cases ORDER BY CASE WHEN status IN ('open','escalated') THEN 0 ELSE 1 END, id DESC LIMIT 200").fetchall()
    return jsonify(cases=[dict(r) for r in rows], max_rounds=ts_max_rounds())


@app.post("/api/trouble/test")
def api_ts_test():
    """Run the test. With no open case: a fail opens one (the fail log). With an open case: the technician's
    ticked actions + feedback are required, the test gives the new log, and the round is classified
    as Option 1 (same log), 2 (different log) or 3 (resolved)."""
    body = request.get_json(silent=True) or {}
    test, target, err = _ts_args(body)
    tech = _tech(body)
    if err or tech is None:
        return jsonify(error=err or "Please pick your name first (top right: Technician)."), 400
    with _db_lock, _db() as con:
        case = ts_active_case(con, test["id"], target["value"])
        view = ts_view(con, test, target, case)
    if not view["can_test"]:
        audit("CASE_LOCKED", SSH.target, test["label"], note=target["value"] + ": " + view["lock_reason"], tech=tech)
        return jsonify(error="Test is locked. " + view["lock_reason"]), 409
    sw, hw, feedback, shown = [], [], "", {test.get("target", {}).get("label", "Unit"): target["label"]}
    if case:
        sw, hw, feedback, errs = ts_check_round(body)
        if errs:
            return jsonify(error=" ".join(errs), errors=errs), 400
        shown.update({"Round": str(case["round"]), "Software actions": "; ".join(_labels(sw, "software")) or "-",
                      "Hardware actions": "; ".join(_labels(hw, "hardware")) or "-", "Feedback": feedback})
    started = _now()
    cmd = ts_fill(test["test_command"], target)
    label = "Troubleshoot: " + test["label"]

    def after(result, output):
        if result.get("stopped") or result.get("error") or result.get("exit") is None:
            yield "\n[Test did not finish, so nothing was recorded. Your ticks and feedback are kept - run it again.]\n"
            return {}
        passed = result.get("exit") == 0
        log = ""
        if not passed and test.get("log_command"):
            yield "\n----- new log -----\n" if case else "\n----- fail log -----\n"
            try:
                _, log = run_sync(ts_fill(test["log_command"], target), 60)
            except ConnectionError as e:
                log = "(could not read the log: %s)" % e
            yield log + ("" if log.endswith("\n") else "\n")
        log = log or output
        with _db_lock, _db() as con:
            c = ts_active_case(con, test["id"], target["value"])
            if not c:
                if passed:
                    yield "\n[PASSED]\n"
                    return {"passed": True, "case": ts_view(con, test, target, None)}
                cur = con.execute("INSERT INTO ts_cases (test_id, test_label, target, target_label, status, round, opened, opened_by, first_log, current_log) "
                                  "VALUES (?,?,?,?,?,?,?,?,?,?)", (test["id"], test["label"], target["value"], target["label"], "open", 1,
                                                                   _now(), tech, log[-20000:], log[-20000:]))
                audit("CASE_OPENED", SSH.target, test["label"], note="case #%d %s" % (cur.lastrowid, target["value"]), tech=tech)
                yield "\n[FAILED - case #%d opened. Tick the actions you take, write your feedback, then run the test again.]\n" % cur.lastrowid
                return {"passed": False, "case": ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))}
            outcome, ch = ts_classify(passed, c["current_log"], log)
            con.execute("INSERT INTO ts_rounds (case_id, round, technician, started, finished, software, hardware, feedback, outcome, gone, new, before_log, after_log) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (c["id"], c["round"], tech, started, _now(), json.dumps(sw), json.dumps(hw), feedback,
                                                               outcome, json.dumps(ch["gone"]), json.dumps(ch["new"]), (c["current_log"] or "")[-20000:], log[-20000:]))
            audit("CASE_ROUND", SSH.target, test["label"], note="case #%d round %d: %s" % (c["id"], c["round"], outcome), tech=tech)
            yield "\n[Round %d: %s]\n" % (c["round"], TS_OUTCOMES[outcome])
            if outcome == "different":
                for x in ch["gone"][:8]:
                    yield "  gone: %s\n" % x
                for x in ch["new"][:8]:
                    yield "  new:  %s\n" % x
            if outcome == "resolved":
                con.execute("UPDATE ts_cases SET status='resolved', closed=?, closed_by=? WHERE id=?", (_now(), tech, c["id"]))
                yield "[Case #%d resolved in round %d.]\n" % (c["id"], c["round"])
            elif ts_max_rounds() and c["round"] >= ts_max_rounds():
                con.execute("UPDATE ts_cases SET status='escalated', current_log=? WHERE id=?", (log[-20000:], c["id"]))
                audit("CASE_ESCALATED", SSH.target, test["label"], note="case #%d after %d rounds" % (c["id"], c["round"]), tech=tech)
                yield "[Not fixed after %d rounds. Case #%d is escalated: STOP and call an engineer.]\n" % (c["round"], c["id"])
            else:
                con.execute("UPDATE ts_cases SET round=?, current_log=? WHERE id=?", (c["round"] + 1, log[-20000:], c["id"]))
                yield "[Round %d: this new log is now the fail log. Tick what you do next and add feedback.]\n" % (c["round"] + 1)
            view = ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))   # resolved -> "none" + last case
        return {"passed": passed, "outcome": outcome, "case": view}

    return stream_response(label, cmd, tech, shown, pty=True,
                           timeout=test.get("timeout", CFG.get("app", {}).get("default_timeout", 300)), after=after)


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
            return jsonify(error="Only an escalated case can be closed."), 409
        engs = [str(e) for e in tcfg().get("engineers", []) or []]
        if engs and tech not in engs:
            return jsonify(error="Only an engineer can close this case (%s)." % ", ".join(engs)), 403
        con.execute("UPDATE ts_cases SET status='closed', closed=?, closed_by=? WHERE id=?", (_now(), tech, case["id"]))
        audit("CASE_CLOSED", SSH.target, test["label"], note="case #%d by engineer" % case["id"], tech=tech)
        return jsonify(ok=True, case=ts_view(con, test, target, None))


@app.get("/api/trouble/events.csv")
def api_ts_csv():
    """One row per round: what was tried, the technician's feedback and the outcome. For Excel."""
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["Case", "Test", "Unit", "Case status", "Case opened", "Opened by", "Round", "Technician", "Finished",
                 "Software actions", "Hardware actions", "Feedback", "Outcome", "Failure lines gone", "Failure lines new", "Fail log before", "New log"])
    with _db_lock, _db() as con:
        for r in con.execute("SELECT r.*, c.test_label, c.target_label, c.status AS cstatus, c.opened, c.opened_by FROM ts_rounds r "
                             "JOIN ts_cases c ON c.id = r.case_id ORDER BY r.case_id DESC, r.round"):
            wr.writerow([r["case_id"], r["test_label"], r["target_label"], r["cstatus"], r["opened"], r["opened_by"], r["round"], r["technician"],
                         r["finished"], "; ".join(_labels(json.loads(r["software"] or "[]"), "software")),
                         "; ".join(_labels(json.loads(r["hardware"] or "[]"), "hardware")), r["feedback"], TS_OUTCOMES.get(r["outcome"], r["outcome"]),
                         " | ".join(json.loads(r["gone"] or "[]")), " | ".join(json.loads(r["new"] or "[]")),
                         (r["before_log"] or "")[-16000:], (r["after_log"] or "")[-16000:]])
    name = "troubleshooting_rounds_%s.csv" % datetime.datetime.now().strftime("%Y%m%d_%H%M")
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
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
