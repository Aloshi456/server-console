#!/usr/bin/env python3
"""
Server Console - run predefined Linux commands on a server by pressing buttons.

* Buttons and commands come from config.json (next to this file / the .exe).
  Only those commands can ever run: the browser sends a button id and input values,
  never a command.
* One SSH connection is kept open (Paramiko) and re-opened automatically if it drops.
* Output streams live into the browser. Stop sends Ctrl+C.
* Everything that runs is written to audit.log.
* Hosted mode ("hosting" in config.json): one HTTPS server for many technicians, each signed in
  with their own SSH login and their own SSH connection.

Start:  python server_console.py          (or double-click ServerConsole.exe)
Options: --config PATH   use another config file
         --no-browser    don't open the browser automatically
         --check         only check config.json and exit
         --check-logs FOLDER [--details]   read every log in FOLDER with the log formats in config.json
Hosted mode: --trust            log in once and confirm the identity of the gateway and server
             --import-pfx FILE  use the HTTPS certificate in a Windows .pfx file
             --make-cert        self-signed HTTPS certificate (2 years), when IT has none to give
             --service          started by Windows: messages go to server.log in the data folder
"""
import codecs
import csv
import datetime
import functools
import hashlib
import html
import io
import ipaddress
import getpass
import json
import logging
import os
import re
import secrets
import shlex
import socket
import sqlite3
import ssl
import sys
import threading
import time
import uuid
import webbrowser

try:
    import paramiko
    from flask import Flask, Response, g, jsonify, redirect, request
    from werkzeug.serving import ThreadedWSGIServer, WSGIRequestHandler, make_server
except ImportError as _e:  # friendly message for the "plain python" route
    print("\nA required package is missing: %s" % _e)
    print("Run  run.bat  (it installs everything), or:  python -m pip install flask paramiko\n")
    input("Press Enter to close...")
    sys.exit(1)

APP_VERSION = "3.6"


def _base_dir():
    if getattr(sys, "frozen", False):          # running as ServerConsole.exe
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


BASE = _base_dir()
CONFIG_PATH = os.path.join(BASE, "config.json")
AUDIT_PATH = os.path.join(BASE, "audit.log")
KNOWN_HOSTS = os.path.join(BASE, "known_hosts")
HISTORY_DB = os.path.join(BASE, "history.db")
ROLES = ("technician", "lead", "admin")      # hosted mode: each one can also do what the ones before it can
MAX_SAVED_OUTPUT = 2_000_000      # characters of output kept per run in history.db

SAFE_RE = re.compile(r"^[A-Za-z0-9._:@,+=/-]*$")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PH_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[()][A-Za-z0-9]|\x1b[=>]")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
ESC_TAIL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]{0,500}\x1b?|[()]?)?\Z")      # an escape code whose end is still on its way


# --------------------------------------------------------------------------- config
def _norm_options(opts):
    out = []
    for o in opts if isinstance(opts, list) else []:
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


def _check_role(errs, bl, b):
    if b.get("role", "technician") not in ("technician", "lead"):
        errs.append(bl + ': "role" must be "technician" (everyone) or "lead" (leads and admins only).')


def needs_lead(*items):
    """Any other value than "technician" counts as leads only, so a mistake never opens an action to everyone."""
    return any(x.get("role", "technician") != "technician" for x in items)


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
        if "raw" in i and (not isinstance(i["raw"], bool) or t != "select"):
            errs.append(il + ': "raw" is true or false, and only for a pick list.')
        if "max_length" in i and not (isinstance(i["max_length"], int) and not isinstance(i["max_length"], bool) and i["max_length"] > 0):
            errs.append(il + ": max_length must be a whole number above 0.")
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
        if cfg.get("hosting") is None and (not s.get("username") or not isinstance(s.get("username"), str)):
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
    if isinstance(a, dict):
        for k, low, high in (("port", 1, 65535), ("history_days", 0, 36500), ("default_timeout", 0, 10 ** 7)):
            if k in a and not (isinstance(a[k], int) and not isinstance(a[k], bool) and low <= a[k] <= high):
                errs.append("app.%s must be a whole number%s." % (k, " (0 = %s)" % ("keep everything" if k == "history_days" else "no limit") if low == 0 else " like 5000"))
    errs += validate_troubleshooting(cfg)
    errs += validate_hosting(cfg)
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
            _check_role(errs, bl, b)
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
                _check_role(errs, al, a)
                _check_runnable(errs, al, a, cfg)
    return errs


def plain_values(cfg):
    """Values from pick lists and units of tests go into commands exactly as written. They have to be plain (no spaces,
    no ; | & $ quotes...), unless a pick list says "raw": true. Required for what is saved on the Admin page. An older
    config.json may still have such values: it keeps working as before, and --check and the start say so."""
    out = []
    for gi, g in enumerate(cfg.get("groups") or [] if isinstance(cfg, dict) else []):
        for b in (g.get("buttons") or []) if isinstance(g, dict) else []:
            for a in (b.get("actions") or [b]) if isinstance(b, dict) else []:
                if not isinstance(a, dict):
                    continue
                for i in resolve_inputs(cfg, a.get("inputs", [])):
                    if isinstance(i, dict) and i.get("type") == "select" and i.get("raw") is not True:
                        bad = [o["value"] for o in _norm_options(i.get("options")) if not SAFE_RE.match(o["value"])]
                        if bad:
                            out.append('%s > %s > %s: the value "%s" has a space or a special character. Write  Text people see = value  with a plain value, '
                                       'or set "raw": true if it has to go into the command exactly like that.' % (g.get("name"), b.get("label"),
                                                                                                                 i.get("label") or i.get("name"), bad[0]))
    for x in tcfg_of(cfg).get("tests") or []:
        tg = x.get("target") if isinstance(x, dict) else None
        bad = [o["value"] for o in _norm_options(tg.get("options")) if not o["value"] or not SAFE_RE.match(o["value"])] if isinstance(tg, dict) else []
        if bad:
            out.append('Test "%s": the unit "%s" has a space or a special character. Write  Text people see = value  with a plain value, e.g.  Rack 01 = rack01 .'
                       % (x.get("label"), bad[0]))
    return out


def tcfg_of(cfg):
    t = cfg.get("troubleshooting") if isinstance(cfg, dict) else None
    return t if isinstance(t, dict) else {}


def public_config(cfg, errors, role=None):
    """What the browser is allowed to see (never the password). Mirrors SC.publicConfig.
    role = hosted mode: leave out what this person may not run. The ids stay the same."""
    s = cfg.get("server", {}) if isinstance(cfg, dict) else {}
    port = s.get("port", 22)
    groups = []
    for gi, g in enumerate(cfg.get("groups", []) if isinstance(cfg, dict) else []):
        btns = []
        for bi, b in enumerate(g.get("buttons", [])):
            if role == "technician" and needs_lead(b):
                continue
            pb = _public_runnable(cfg, b, "g%db%d" % (gi, bi))
            if isinstance(b.get("actions"), list):
                pb["actions"] = [dict(_public_runnable(cfg, a, "g%db%da%d" % (gi, bi, ai)), label="%s › %s" % (b.get("label"), a.get("label")),
                                      short=a.get("label"), menu=str(a.get("menu", "")))
                                 for ai, a in enumerate(b["actions"])
                                 if isinstance(a, dict) and not (role == "technician" and needs_lead(a))]
                if not pb["actions"]:
                    continue
            btns.append(pb)
        if btns or role is None:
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
        "command": b.get("command", ""), "confirm": b.get("confirm", False), "lead": needs_lead(b),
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
    if errs:              # the page shows the problems, so it has to work: leave out what has the wrong form
        cfg = {k: v for k, v in cfg.items() if isinstance(v, dict) or k not in ("server", "app", "troubleshooting", "input_presets", "hosting")} if isinstance(cfg, dict) else {}
        cfg["groups"] = [dict(x, buttons=[b for b in x["buttons"] if isinstance(b, dict)]) for x in cfg["groups"]
                         if isinstance(x, dict) and isinstance(x.get("buttons"), list)] if isinstance(cfg.get("groups"), list) else []
    return cfg, errs


def app_number(key, default):
    v = (CFG.get("app") or {}).get(key, default)
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else default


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
    eff = {"label": label, "command": src.get("command"), "confirm": src.get("confirm", False), "lead": needs_lead(b, src),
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


def audit(event, target, label="", command="", exit_code="", duration="", note="", tech="", who=""):
    """who = the address of the technician's PC in hosted mode."""
    parts = [datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "client=" + who if who else "pc_user=" + PC_USER]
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
        parts.append("cmd=" + " \u23ce ".join(command.splitlines()))
    line = re.sub(r"[\r\n]+", " ", " | ".join(parts))      # one line per event, whatever the texts contain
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
        con.execute("PRAGMA journal_mode=WAL")      # searching and exporting do not block saving
        con.execute("""CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT, technician TEXT, pc_user TEXT,
            server TEXT, button TEXT, inputs TEXT, command TEXT, exit_code INTEGER, duration REAL,
            status TEXT, output TEXT)""")
        con.execute("CREATE INDEX IF NOT EXISTS runs_started ON runs(started)")
    history_prune(keep_days)


def history_prune(keep_days):
    with _db_lock, _db() as con:
        if keep_days:
            cut = (datetime.datetime.now() - datetime.timedelta(days=keep_days)).strftime("%Y-%m-%d %H:%M:%S")
            n = con.execute("DELETE FROM runs WHERE started < ?", (cut,)).rowcount
            if n:
                print("History: removed %d runs older than %d days." % (n, keep_days))


def history_backup(path):
    """A complete copy that is safe to back up while the app is running."""
    src, dst = _db(), sqlite3.connect(path)
    try:
        src.backup(dst, pages=2000, sleep=0.01)
    finally:
        dst.close()
        src.close()


# Test logs print logins, e.g. "curl -u admin:secret" or "RF Password: [secret]". They are masked before a log or an
# output is stored or shown. Extra patterns: troubleshooting.redact in config.json (group 1 = the part that stays).
REDACT_RE = [
    (re.compile(r"((?:\s|^)(?:-[A-Za-z]*u|--user)[ =]?['\"]?)([^\s:'\"]+):([^\s'\"]+)"), r"\1\2:****"),     # curl -u, -ku, -gsku
    (re.compile(r"(?i)\b((?:password|passwd|pwd)\s*[:=]\s*\[?['\"]?)([^\]\s'\",}]+)"), r"\1****"),
    (re.compile(r"(?i)(authorization:\s*(?:basic|bearer)\s+)\S+"), r"\1****"),
    (re.compile(r"(?i)(\bsshpass\s+-p\s*['\"]?|\bSSHPASS=['\"]?)[^\s'\"]+"), r"\1****"),
    (re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@\s/]+@"), r"\1****@"),
]


def redact(text):
    if not text:
        return text or ""
    for rx, to in REDACT_RE:
        text = rx.sub(to, text)
    extra = tcfg().get("redact") if isinstance(CFG, dict) else None
    for p in extra if isinstance(extra, list) else []:
        try:
            text = re.sub(p, lambda m: (m.group(1) if m.re.groups else "") + "****", text)
        except (re.error, TypeError, IndexError):
            pass
    return text


def history_add(**r):
    out = redact(r.get("output") or "")
    if len(out) > MAX_SAVED_OUTPUT:
        out = "[... first %d characters not saved ...]\n" % (len(out) - MAX_SAVED_OUTPUT) + out[-MAX_SAVED_OUTPUT:]
    try:
        with _db_lock, _db() as con:
            con.execute("""INSERT INTO runs (started, finished, technician, pc_user, server, button, inputs, command,
                           exit_code, duration, status, output) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (r["started"], r.get("finished"), r.get("technician", ""), r.get("who") or PC_USER, r.get("server", ""),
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
    with _db() as con:
        total = con.execute("SELECT COUNT(*) FROM runs" + w, a).fetchone()[0]
        rows = con.execute("SELECT id, started, finished, technician, pc_user, server, button, inputs, command, exit_code, "
                           "duration, status FROM runs" + w + " ORDER BY id DESC LIMIT ?", a + [limit]).fetchall()
        techs = [r[0] for r in con.execute("SELECT DISTINCT technician FROM runs WHERE technician <> '' ORDER BY 1")]
        btns = [r[0] for r in con.execute("SELECT DISTINCT button FROM runs ORDER BY 1")]
    return {"runs": [_row(r) for r in rows], "total": total, "technicians": techs, "buttons": btns}


def history_get(rid):
    with _db() as con:
        r = con.execute("SELECT * FROM runs WHERE id = ?", (rid,)).fetchone()
    return _row(r, True) if r else None


def _cell(v):
    """Text people typed (or a server printed) must not run as a formula when the CSV is opened in Excel."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


def history_csv(f):
    """The CSV in pieces, so a big export is never in memory as a whole."""
    w, a = _history_where(f)

    def line(cells):
        buf = io.StringIO()
        csv.writer(buf).writerow(cells)
        return buf.getvalue()
    yield "\ufeff" + line(["Run", "Started", "Finished", "Technician", "PC user", "Server", "Button", "Inputs", "Command",
                           "Exit code", "Seconds", "Result", "Output"])      # BOM so Excel reads it as UTF-8
    con = _db()
    try:
        for r in con.execute("SELECT * FROM runs" + w + " ORDER BY id DESC", a):
            ins = json.loads(r["inputs"] or "{}")
            out = r["output"] or ""
            if len(out) > 32000:    # Excel's limit per cell is 32,767 characters
                out = out[:32000] + "\n[... cut for Excel; full output is in History ...]"
            yield line([r["id"], r["started"], r["finished"], r["technician"], r["pc_user"], r["server"], r["button"],
                        _cell(", ".join("%s=%s" % kv for kv in ins.items())), r["command"], r["exit_code"], r["duration"],
                        r["status"], _cell(out)])
    finally:
        con.close()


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


class UnknownHostKey(paramiko.SSHException):
    pass


class _RefuseNewHostKey(paramiko.MissingHostKeyPolicy):
    """Hosted mode: only servers the admin confirmed with --trust get technicians' passwords."""

    def missing_host_key(self, client, hostname, key):
        raise UnknownHostKey(hostname)


class _ConfirmNewHostKey(_SaveNewHostKey):
    """--trust: the admin compares the fingerprint before it is remembered."""

    def missing_host_key(self, client, hostname, key):
        print("\n%s identifies itself with this %s key:\n   %s" % (hostname, key.get_name(), key.fingerprint))
        if input("Is this the right server? Type yes to remember it: ").strip().lower() != "yes":
            raise UnknownHostKey(hostname)
        super().missing_host_key(client, hostname, key)


class NeedsCode(paramiko.SSHException):
    pass


def _no_codes(*a, **k):
    """Paramiko would ask for a one-time code in this program's own window, where nobody can answer it."""
    raise NeedsCode("the login also asks for a one-time code (MFA), which Server Console does not support yet")


paramiko.Transport.auth_interactive_dumb = _no_codes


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
        self.hosted = False                  # True = belongs to one signed-in technician
        self.confirm_keys = False            # True = --trust: ask the admin about new host keys
        self.tech = self.who = ""            # for audit.log
        self.closed = False                  # signed out: never connect again
        self.unsure = 0                      # logins in a row that ended without an answer about the password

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

    def shutdown(self):
        """Sign-out: close everything for good and forget the passwords."""
        self.closed = True
        with self.lock:                      # waits for a login in progress
            self._close()
            for h in self.hops:
                h["secret"] = None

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
            opened = []
            try:
                return self._connect(secret, opened)
            except BaseException:            # whatever goes wrong, no half-finished login stays open
                for c in opened:
                    c.close()
                self._close()
                self.state, self.message = "error", "Unexpected problem while logging in. Retrying automatically."
                raise

    def _connect(self, secret, opened):
        with self.lock:
            if self.closed:
                self.state, self.message = "error", "You are signed out."
                return False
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
                opened.append(client)
                if os.path.exists(KNOWN_HOSTS):
                    try:
                        client.load_host_keys(KNOWN_HOSTS)
                    except Exception as e:
                        print("Could not read known_hosts:", e)
                client.set_missing_host_key_policy(_ConfirmNewHostKey() if self.confirm_keys else _RefuseNewHostKey() if self.hosted else _SaveNewHostKey())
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
                    if not client.get_transport().is_authenticated():
                        _no_codes()          # password accepted, but the server wants more: that is not a login
                    client.get_transport().set_keepalive(20)
                except paramiko.PasswordRequiredException:
                    self._set_secret(h, None)
                    self._need(h, "The key file needs its passphrase.")
                except UnknownHostKey:
                    self.state, self.message = "error", ("The identity of %s has not been confirmed yet. The person who runs Server Console "
                                                         "has to do that once (setup guide: --trust)." % self._hop_name(h))
                except NeedsCode as e:
                    self.state, self.message = "error", "Can't log in to %s: %s." % (self._hop_name(h), e)
                except paramiko.BadHostKeyException:
                    self.state, self.message = "error", ("SECURITY WARNING: the identity of %s changed since last time. "
                                                         "If IT re-installed it, delete the known_hosts file next to the app and try again."
                                                         % self._hop_name(h))
                except paramiko.AuthenticationException as e:
                    # Paramiko also raises this when the link dies or times out during the login. Try that once more, not
                    # for ever: the server may have counted it as a wrong password, and enough of those lock an account.
                    no_answer = "transport shut down" in str(e) or "timeout" in str(e).lower()
                    self.unsure = self.unsure + 1 if no_answer else 0
                    if no_answer and self.unsure < 2:
                        self.state, self.message = "error", "The connection to %s dropped during the login. Retrying automatically." % self._hop_name(h)
                    elif h["auth"] == "password":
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
                except Exception as e:       # nothing may leave a connection open behind our back
                    print("login:", repr(e))
                    self.state, self.message = "error", "Unexpected problem while logging in to %s (%s)." % (self._hop_name(h), e.__class__.__name__)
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
                self.backoff, self.unsure = 3, 0
                audit("RECONNECT" if self.ever_connected else "CONNECT", self.target, tech=self.tech, who=self.who)
                self.ever_connected = True
                return True
            for c in clients:
                try:
                    c.close()
                except Exception:
                    pass
            if self.state == "need_password" and "Wrong" in self.message:
                audit("LOGIN_FAILED", self.target, note=self.message, tech=self.tech, who=self.who)
            return False

    def open(self, command, pty=True):
        """Open a channel running `command`. Reconnects once if the connection dropped, but never sends a command twice."""
        for attempt in (1, 2):
            sent = False
            with self.lock:
                if not self.alive():
                    if not self.connect():
                        raise ConnectionError(self.message)
                try:
                    chan = self.client.get_transport().open_session(timeout=10)
                    if pty:
                        chan.get_pty(term="dumb", width=220, height=50)
                    else:
                        chan.set_combine_stderr(True)        # error texts belong to the output; nobody reads them separately
                    sent = True
                    chan.exec_command(command)
                    return chan
                except paramiko.ChannelException as e:       # the connection is fine, and other commands are using it
                    raise ConnectionError("The server refused to start another command (%s). Stop one that is running, "
                                          "or wait until it has finished." % (getattr(e, "text", "") or e))
                except (paramiko.SSHException, OSError, EOFError) as e:
                    if sent:
                        raise ConnectionError("The connection dropped while the command was being started. It may have run: "
                                              "check before you run it again. (%s)" % e)
                    if attempt == 2:
                        raise ConnectionError("Could not start the command: %s" % e)
                    self._close()

    def watchdog(self):
        """Background thread: reconnect automatically after a drop."""
        while not self.closed:
            time.sleep(2)
            try:
                if self.closed:
                    return
                if self.state in ("need_password",) or (not self.ever_connected and self.state != "error"):
                    continue
                if self.alive() or time.time() < self.next_retry:
                    continue
                with self.lock:
                    if self.closed or self.alive() or self.state == "need_password":
                        continue             # open() reconnected while we waited: a command may be running on it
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
__UI_ADMIN__
<script>
const TOKEN = "__TOKEN__", HOSTED = __HOSTED__;
const signedOut = r => { if (HOSTED && r.status === 401) { window.leaving = true; location.replace("/login#ended"); return true; } return false; };
const csvToken = HOSTED ? {} : { token: TOKEN };       // hosted: the cookie is enough, keep tokens out of addresses
let lastInput = Date.now(), lastPoll = 0;              // mouse or keyboard used since the last poll = still here
for (const ev of ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"]) addEventListener(ev, () => { lastInput = Date.now(); }, { passive: true, capture: true });
async function api(path, body) {
  const r = await fetch(path, body === undefined ? { headers: { "X-Token": TOKEN } }
    : { method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify(body) });
  if (signedOut(r)) return new Promise(() => {});      // the sign-in page is loading
  const j = await r.json().catch(() => ({ error: "Bad response from the app (" + r.status + ")" }));
  if (!r.ok) { const e = new Error(j.error || r.statusText); e.state = j.state; throw e; }
  return j;
}
const HttpBackend = {
  getConfig: () => api("/api/config"),
  getStatus: () => { const active = lastInput > lastPoll; lastPoll = Date.now(); return api("/api/status" + (active ? "?active=1" : "")); },
  logout: () => api("/api/logout", {}).then(() => { window.leaving = true; try { sessionStorage.clear(); } catch (e) {} }).then(() => location.replace("/login#out")),
  connect: secret => api("/api/connect", { secret }),
  reconnect: () => api("/api/reconnect", {}),
  stop: job => api("/api/stop", { job }),
  history: f => api("/api/history?" + new URLSearchParams(f)),
  historyRun: id => api("/api/history/" + id),
  // download = the browser saves the file and does not count it as leaving the page (that asks first while a command runs)
  exportCsv(f) { const a = document.createElement("a"); a.href = "/api/history.csv?" + new URLSearchParams(Object.assign({}, csvToken, f)); a.download = ""; document.body.appendChild(a); a.click(); a.remove(); },
  troubleConfig: () => api("/api/trouble/config"),
  troubleCase: (test, target) => api("/api/trouble/case?" + new URLSearchParams({ test, target })),
  troubleCases: () => api("/api/trouble/cases"),
  troubleClose: (test, target, technician, case_id) => api("/api/trouble/close", { test, target, technician, case_id }).then(r => r.case),
  troubleCsv() { const a = document.createElement("a"); a.href = "/api/trouble/events.csv?" + new URLSearchParams(csvToken); a.download = ""; document.body.appendChild(a); a.click(); a.remove(); },
  troubleTest(test, target, onData, technician, draft) { draft = draft || {}; return streamPost("/api/trouble/test", { test, target, technician, software: draft.software || [], hardware: draft.hardware || [], feedback: draft.feedback || "", seen: draft.seen }, onData); },
  run(button, values, onData, technician, rev) { return streamPost("/api/run", { button, values, technician, rev }, onData); }
};
async function streamPost(path, payload, onData) {
  {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN }, body: JSON.stringify(payload) });
    if (signedOut(r)) return new Promise(() => {});
    if (!r.ok) { const j = await r.json().catch(() => ({})); const e = new Error(j.error || ("HTTP " + r.status)); e.state = j.state; throw e; }
    const jobId = r.headers.get("X-Job-Id"), reader = r.body.getReader(), dec = new TextDecoder();
    const done = (async () => {
      let trailer = null;
      for (;;) {
        let chunk;
        try { chunk = await reader.read(); } catch (e) { return { error: "Lost contact with the app" }; }
        if (chunk.done) break;
        let t = dec.decode(chunk.value, { stream: true });
        t = t.replace(/\x05/g, "");                   // "still there?" signs from the app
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
window.consoleUI = ConsoleUI(document.getElementById("root"), HttpBackend, { admin: HOSTED ? (box, hooks) => AdminUI(box, api, hooks) : null });
</script></body></html>'''

# --------------------------------------------------------------------------- hosted mode (one server, many technicians)
# Switched on by a "hosting" section in config.json. Every technician signs in with their own SSH login:
# the sign-in IS an SSH login to the server (through the gateways), so access ends when IT disables the
# account. Each sign-in gets its own SSH connection; passwords stay in memory until sign-out.
HOSTING = None            # the "hosting" section when hosted, else None
SESSIONS = {}             # cookie value -> Session
SESS_LOCK = threading.Lock()
COOKIE = "__Host-sc"      # browsers only accept this name over HTTPS, for this host only
LOGIN_SLOTS = threading.BoundedSemaphore(10)     # sign-ins being checked at the same time
USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._@\\-]{0,63}\Z")
HOSTING_KEYS = {"port": 443, "bind": "0.0.0.0", "hostnames": None, "cert_file": "cert.pem", "key_file": "key.pem",
                "data_dir": "data", "idle_minutes": 15, "allowed_users": [], "admins": [], "max_sessions": 100}


def hosting_cfg(cfg):
    h = cfg.get("hosting") if isinstance(cfg, dict) else None
    return dict(HOSTING_KEYS, **h) if isinstance(h, dict) else None


def validate_hosting(cfg):
    h = cfg.get("hosting")
    if h is None:
        return []
    if not isinstance(h, dict):
        return ['"hosting" must be an object, or null to run on one PC.']
    errs = []

    def is_int(v):
        return isinstance(v, int) and not isinstance(v, bool)

    def is_names(v):
        return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)

    for k in h:            # a typo such as "allowed_user" must not silently let everyone in
        if k not in HOSTING_KEYS and not str(k).startswith("_"):
            errs.append("hosting.%s is not a setting. Known: %s." % (k, ", ".join(HOSTING_KEYS)))
    h = hosting_cfg(cfg)
    if not is_names(h["hostnames"]) or not h["hostnames"]:
        errs.append('hosting.hostnames must list the names technicians type, e.g. ["server-console", "server-console.company.com"].')
    if not (is_int(h["port"]) and 0 < h["port"] < 65536):
        errs.append("hosting.port must be a number like 443.")
    if not (is_int(h["idle_minutes"]) and 1 <= h["idle_minutes"] <= 480):
        errs.append("hosting.idle_minutes must be 1 to 480.")
    if not (is_int(h["max_sessions"]) and 1 <= h["max_sessions"] <= 1000):
        errs.append("hosting.max_sessions must be 1 to 1000.")
    for k in ("bind", "cert_file", "key_file", "data_dir"):
        if not isinstance(h[k], str) or not h[k].strip():
            errs.append("hosting.%s must be text." % k)
    if not is_names(h["admins"]):
        errs.append('hosting.admins must be a list of usernames, e.g. ["jsmith"].')
    if not is_names(h["allowed_users"]):
        errs.append("hosting.allowed_users must be a list of usernames ([] = everyone who can log in to the server).")
    s = cfg.get("server") if isinstance(cfg.get("server"), dict) else {}
    for name, hop in [("server", s)] + [("server.gateway", x) for x in _gateways(s) if isinstance(x, dict)]:
        if hop.get("auth") == "key" or hop.get("password") or hop.get("key_passphrase"):
            errs.append('%s: in hosted mode every technician signs in with their own password, so remove the key / password here.' % name)
    return errs


def in_base(path):
    return path if os.path.isabs(path) else os.path.join(BASE, path)


class Session:
    """One signed-in technician: their own SSH connection, cookie and request token."""

    def __init__(self, user, ip, ssh):
        self.user, self.who, self.ssh = user, ip, ssh
        self.token, self.csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.last_active = self.last_contact = time.time()


def job_count(sess):
    with JOBS_LOCK:
        return sum(1 for j in JOBS.values() if j.get("owner") is sess)


def get_session(token):
    with SESS_LOCK:
        return SESSIONS.get(token or "")


def end_session(sess, why):
    with SESS_LOCK:
        if SESSIONS.pop(sess.token, None) is None:
            return
    audit("SIGN_OUT", sess.ssh.target, note=why, tech=sess.user, who=sess.who)
    threading.Thread(target=sess.ssh.shutdown, daemon=True).start()     # may have to wait for a reconnect in progress


def reap_sessions(now=None):
    """Sign out idle technicians. A running command keeps a session alive, but only while its browser is still there."""
    now, limit = now or time.time(), HOSTING["idle_minutes"] * 60
    with SESS_LOCK:
        live = list(SESSIONS.values())
    for s in live:
        if now - s.last_contact > limit:
            end_session(s, "browser gone")
        elif now - s.last_active > limit and not job_count(s):
            end_session(s, "idle")


def daily_upkeep():
    try:
        cert_check(HOSTING)
    except Exception as e:          # a certificate problem must not stop the history upkeep
        print("certificate check:", e)
    history_prune(app_number("history_days", 365))
    path = os.path.join(os.path.dirname(HISTORY_DB), "history_backup.db")
    history_backup(path + ".new")
    os.replace(path + ".new", path)


def _reaper():
    day = None
    while True:
        time.sleep(10)
        try:
            reap_sessions()
            if day != datetime.date.today():
                day = datetime.date.today()
                threading.Thread(target=daily_upkeep, daemon=True).start()
        except Exception as e:      # never let it die
            print("session check:", e)


def account(name):
    """ana, ANA, CORP\\ana and ana@corp.com are one account to the server that locks it."""
    return name.split("\\")[-1].split("@")[0].lower()


class LoginLimiter:
    """Slows down password guessing, and keeps the console from locking a technician's company account.
    Every try counts for each account in it (server and gateways), from whichever PC."""
    WINDOW, PER_ACCOUNT, PER_IP = 600, 4, 20

    def __init__(self):
        self.hits, self.lock = {}, threading.Lock()

    @staticmethod
    def _keys(ip, names):
        return [("account", x) for x in sorted({account(n) for n in names})] + [("ip", ip)]

    def take(self, ip, names):
        """Reserve an attempt before it is tried. Returns the seconds to wait (0 = go ahead)."""
        now, keys = time.time(), self._keys(ip, names)
        with self.lock:
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] > self.WINDOW]:
                del self.hits[k]
            for key in keys:
                v = [t for t in self.hits.get(key, []) if now - t <= self.WINDOW]
                if len(v) >= (self.PER_IP if key[0] == "ip" else self.PER_ACCOUNT):
                    return max(1, int(self.WINDOW - (now - v[0])))
            for key in keys:
                self.hits.setdefault(key, []).append(now)
            return 0

    def give_back(self, ip, names, success=False):
        """The attempt was not a wrong password. success = it was right, so forget these accounts' earlier mistakes."""
        with self.lock:
            for key in self._keys(ip, names):
                if self.hits.get(key):
                    self.hits[key].pop()
                if success and key[0] == "account":
                    self.hits.pop(key, None)


LIMITER = LoginLimiter()


def own_password_gateways(cfg):
    return [x for x in _gateways(cfg.get("server") or {}) if x.get("auth", "same") == "password"]


def personal_ssh(cfg, user, password, gw_logins):
    """An SSHManager for one person: config.json's route, with their logins. gw_logins = [(username, password)]
    for the gateways that have their own password, in travel order."""
    s = {k: v for k, v in cfg["server"].items() if k not in ("username", "password", "gateway")}
    s.update(username=user, auth="password")
    gws, hop_secrets, left = [], [], list(gw_logins)
    for x in _gateways(cfg["server"]):
        x = {k: v for k, v in x.items() if k not in ("username", "password")}
        u, p = left.pop(0) if x.get("auth", "same") == "password" else ("", None)
        x["username"] = u or user
        gws.append(x)
        hop_secrets.append(p)
    if gws:
        s["gateway"] = gws
    ssh = SSHManager(s)
    for hop, secret in zip(ssh.hops, hop_secrets + [password]):
        if not hop["same"]:
            hop["secret"] = secret
    return ssh


def login_page():
    s = CFG.get("server") or {}
    gws, fields = own_password_gateways(CFG), ""
    for n, x in enumerate(gws):
        name = html.escape(str(x.get("name") or ("Gateway" if len(gws) == 1 else "Gateway %d" % (n + 1))))
        fields += ('<fieldset><legend>%s login</legend><label>Username<input class="gu" autocomplete="off" autocapitalize="none" spellcheck="false" '
                   'placeholder="same as above if empty"></label><label>Password<input class="gp" type="password" autocomplete="off" required></label></fieldset>' % name)
    return (LOGIN_PAGE.replace("__SERVER__", html.escape(str(s.get("name") or "the server")))
            .replace("__GATEWAYS__", fields).replace("__IDLE__", str(HOSTING["idle_minutes"])))


LOGIN_PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in - Server Console</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:#0a0a0b;color:#e6edf3;font:15px/1.5 "Segoe UI",system-ui,sans-serif}
form{width:100%;max-width:380px;background:#141416;border:1px solid #2a2a2e;border-radius:12px;padding:26px}
h1{font-size:20px;margin:0 0 4px}p{margin:0 0 18px;color:#a6a6b0}label{display:block;margin:0 0 12px;font-weight:600}
input{display:block;width:100%;margin-top:5px;padding:10px 11px;font:inherit;font-weight:400;color:inherit;background:#0a0a0b;border:1px solid #5c5c66;border-radius:7px}
input:focus,button:focus-visible{outline:2px solid #4c9aff;outline-offset:1px}fieldset{border:1px solid #2a2a2e;border-radius:8px;margin:4px 0 14px;padding:10px 12px 2px}legend{padding:0 6px;color:#a6a6b0}
button{width:100%;padding:11px;font:inherit;font-weight:600;color:#fff;background:#2563eb;border:0;border-radius:7px;cursor:pointer}button:disabled{opacity:.6;cursor:default}
#m{margin:0 0 14px;padding:9px 11px;border-radius:7px;background:#3a2a12;color:#ffd9a0;white-space:pre-wrap;overflow-wrap:anywhere}#m.bad{background:#45191c;color:#ffc9c9}#m[hidden]{display:none}small{display:block;margin-top:14px;color:#a6a6b0}
</style></head><body>
<form id="f" method="post"><h1>Server Console</h1><p>Sign in to __SERVER__ with your own SSH login, the one you use in MobaXterm.</p>
<div id="m" role="alert" hidden></div>
<label>Username<input id="u" autocomplete="off" autocapitalize="none" spellcheck="false" required autofocus></label>
<label>Password<input id="p" type="password" autocomplete="off" required></label>
__GATEWAYS__
<button id="b">Sign in</button>
<small>Everything you run is recorded under your name. Sign out when you leave a shared PC. You are signed out after __IDLE__ minutes without activity.</small></form>
<script>
const $ = id => document.getElementById(id), msg = (t, bad) => { $("m").textContent = t; $("m").className = bad ? "bad" : ""; $("m").hidden = !t; };
if (location.hash === "#ended") msg("You were signed out because you were inactive or your login stopped working. Please sign in again.");
if (location.hash === "#out") msg("You are signed out.");
history.replaceState(null, "", "/login");
$("f").onsubmit = async e => {
  e.preventDefault(); $("b").disabled = true; $("b").textContent = "Signing in…"; msg("");
  const gu = [...document.querySelectorAll(".gu")], gp = [...document.querySelectorAll(".gp")];
  try {
    const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: $("u").value.trim(), password: $("p").value, gateways: gp.map((x, i) => ({ username: gu[i].value.trim(), password: x.value })) }) });
    const j = await r.json().catch(() => ({}));
    if (r.ok) { location.replace("/"); return; }
    msg(j.error || "Sign-in failed (" + r.status + ").", true);
    if (r.status === 401) { $("p").value = ""; gp.forEach(x => x.value = ""); $("p").focus(); }
  } catch (x) { msg("Can't reach the Server Console server. Check your network, then try again.", true); }
  $("b").disabled = false; $("b").textContent = "Sign in";
};
</script></body></html>'''


TOKEN = secrets.token_urlsafe(24)
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1_000_000
CFG, CFG_ERRORS, SSH = {}, [], None
JOBS = {}
JOBS_LOCK = threading.Lock()


@app.before_request
def _guard():
    host = (request.host or "").split(":")[0].lower()
    g.sess = None
    if HOSTING:
        return _guard_hosted(host)
    if host not in ("127.0.0.1", "localhost"):
        return "Forbidden", 403
    if request.path.startswith("/api/") and TOKEN not in (request.headers.get("X-Token"), request.args.get("token")):
        return jsonify(error="Please reload the page (the app was restarted)."), 403


def _guard_hosted(host):
    if host not in {n.strip().lower() for n in HOSTING["hostnames"]}:
        return "Forbidden: this address is not in hosting.hostnames", 403
    if (request.method, request.path) in (("GET", "/login"), ("HEAD", "/login"), ("POST", "/api/login")):
        return None
    sess = get_session(request.cookies.get(COOKIE))
    if sess and sess.ssh.state == "need_password":     # their password stopped working while they were signed in
        end_session(sess, "login no longer accepted")
        sess = None
    if sess and not may_sign_in(sess.user):            # taken off the list at the moment they were signing in
        end_session(sess, "not on the user list")
        sess = None
    if not sess:
        return redirect("/login") if request.path == "/" else (jsonify(error="Please sign in."), 401)
    if request.method not in ("GET", "HEAD") and not secrets.compare_digest(
            (request.headers.get("X-Token") or "").encode("utf-8"), sess.csrf.encode("utf-8")):
        return jsonify(error="Please reload the page."), 403
    sess.last_contact = time.time()
    if request.path != "/api/status" or request.args.get("active"):
        sess.last_active = sess.last_contact
    g.sess = sess
    return None


def cur_ssh():
    """The SSH connection for this request: the signed-in technician's own, or the app's single one."""
    return g.sess.ssh if HOSTING else SSH


def cur_who():
    return g.sess.who if HOSTING else ""


@app.after_request
def _headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
                                               "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
    return resp


@app.get("/")
def index():
    return PAGE.replace("__TOKEN__", g.sess.csrf if HOSTING else TOKEN).replace("__HOSTED__", "true" if HOSTING else "false")


@app.get("/login")
def login():
    return login_page() if HOSTING else redirect("/")


@app.post("/api/login")
def api_login():
    if not HOSTING:
        return jsonify(error="Not available."), 404
    b = request.get_json(silent=True)       # needs Content-Type: application/json, so other sites can't post here
    if not isinstance(b, dict):
        return jsonify(error="Bad request"), 400
    ip, typed, password = request.remote_addr or "?", b.get("username"), b.get("password")
    raw = b.get("gateways") if isinstance(b.get("gateways"), list) else []
    gw = [(x.get("username") or "", x.get("password") or "") for x in raw if isinstance(x, dict)]
    texts = [typed, password] + [v for pair in gw for v in pair]
    if not all(isinstance(x, str) and len(x) <= 256 for x in texts) or not typed or not password:
        return jsonify(error="Enter your username and password."), 400
    if len(gw) != len(own_password_gateways(CFG)) or not all(p for _, p in gw):
        return jsonify(error="Enter every password."), 400
    if not all(USER_RE.match(u) for u in [typed] + [u for u, _ in gw if u]):
        return jsonify(error="That username contains characters that are not allowed."), 400
    try:
        "".join(texts).encode("utf-8")
    except UnicodeEncodeError:
        return jsonify(error="The password contains a character that can't be sent."), 400
    user = typed.lower()                    # one name per person in History, however they type it
    names = [typed] + [u for u, _ in gw if u]
    with SESS_LOCK:
        full = len(SESSIONS) >= HOSTING["max_sessions"]
    if full:
        return jsonify(error="Too many people are signed in right now. Try again in a few minutes."), 503
    ssh = personal_ssh(CFG, typed, password, gw)
    ssh.hosted, ssh.tech, ssh.who = True, user, ip
    if not LOGIN_SLOTS.acquire(blocking=False):
        return jsonify(error="Several people are signing in right now. Try again in a few seconds."), 503
    try:
        wait = LIMITER.take(ip, names)
        if wait:
            audit("LOGIN_BLOCKED", ssh.target, note="too many wrong passwords", tech=user, who=ip)
            return jsonify(error="Too many wrong passwords. Wait %d minutes, so your account does not get locked." % (wait // 60 + 1)), 429
        good = ssh.connect()
    except BaseException:
        ssh.shutdown()
        raise
    finally:
        LOGIN_SLOTS.release()
    if not good:
        state, message = ssh.state, ssh.message
        ssh.shutdown()
        if state == "need_password":        # connect() wrote LOGIN_FAILED to audit.log
            return jsonify(error=message), 401
        if not ssh.unsure:                  # no answer: the server may have counted it as a wrong password
            LIMITER.give_back(ip, names)
        audit("LOGIN_ERROR", ssh.target, note=message, tech=user, who=ip)
        return jsonify(error=message.replace(" Retrying automatically.", "")), 502
    LIMITER.give_back(ip, names, success=True)
    if not may_sign_in(user):
        ssh.shutdown()
        audit("LOGIN_DENIED", ssh.target, note="not on the user list", tech=user, who=ip)
        return jsonify(error="Your login works, but you are not on the Server Console user list. Ask a lead or an admin to add you."), 403
    old = get_session(request.cookies.get(COOKIE))
    if old:
        end_session(old, "signed in again")
    sess = Session(user, ip, ssh)
    with SESS_LOCK:
        SESSIONS[sess.token] = sess
    threading.Thread(target=ssh.watchdog, daemon=True).start()
    audit("SIGN_IN", ssh.target, tech=user, who=ip)
    resp = jsonify(ok=True)
    resp.set_cookie(COOKIE, sess.token, secure=True, httponly=True, samesite="Strict", path="/")
    return resp


@app.post("/api/logout")
def api_logout():
    if not HOSTING:
        return jsonify(error="Not available."), 404
    end_session(g.sess, "signed out")
    resp = jsonify(ok=True)
    resp.delete_cookie(COOKIE, secure=True, httponly=True, samesite="Strict", path="/")
    return resp


@app.get("/api/config")
def api_config():
    cfg = CFG                               # one version for the whole answer: a lead may be saving another one
    try:
        pc = public_config(cfg, CFG_ERRORS, role_of(g.sess.user) if HOSTING else None)
    except Exception as e:      # whatever is wrong in the settings, the page has to show the list of problems
        print("config page:", repr(e))
        pc = {"server": {"name": "?", "target": "?", "auth": "password"}, "app": {"technicians": [], "pc_user": PC_USER}, "groups": [],
              "errors": CFG_ERRORS or ["The settings could not be shown (%s). Run --check." % e.__class__.__name__]}
    if HOSTING:
        pc["server"]["target"] = g.sess.ssh.target
        pc["app"] = {"technicians": [], "pc_user": g.sess.user, "hosted": True, "role": role_of(g.sess.user)}
    pc["rev"] = page_rev(cfg)
    return jsonify(pc)


@app.get("/api/status")
def api_status():
    ssh = cur_ssh()
    st = ssh.status() if ssh else {"state": "error", "message": "config.json has no valid server section.", "target": "?"}
    return jsonify(dict(st, rev=page_rev(CFG)))


@app.post("/api/connect")
def api_connect():
    if HOSTING:             # passwords are only checked on the sign-in page, where guessing is limited
        return jsonify(error="Sign out and sign in again."), 403
    if not SSH:
        return api_status()
    secret = (request.get_json(silent=True) or {}).get("secret", "")
    SSH.connect(secret=str(secret))
    return api_status()


@app.post("/api/reconnect")
def api_reconnect():
    ssh = cur_ssh()
    if ssh and ssh.alive() and job_count(g.sess):
        return jsonify(error="A command is still running on this connection, and reconnecting would cut it off. "
                             "Wait until it has finished, or press Stop first."), 409
    if ssh:
        ssh.connect()
    return api_status()


@app.post("/api/stop")
def api_stop():
    jid = (request.get_json(silent=True) or {}).get("job")
    with JOBS_LOCK:
        job = JOBS.get(jid) if isinstance(jid, str) else None
    if not job or job.get("owner") is not g.sess:          # only your own commands
        return jsonify(ok=False, error="That command already finished.")
    stop_job(job, "user")
    return jsonify(ok=True)


# What sctl prints for a firmware update that runs on the jump host by itself: Stop, a closed page or a time limit end only the view.
GOES_ON = ("This update runs on the jump host by itself", "Following the running update")


def stop_job(job, why):
    if job["stopped"]:
        return
    job["stopped"] = why
    chan, extra = job["chan"], job.get("extra")
    if extra is not None:
        try:
            extra.close()                # the log of a test is being read
        except Exception:
            pass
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
    cfg = CFG
    if HOSTING and body.get("rev") != page_rev(cfg):
        return jsonify(error="The buttons were changed a moment ago, so nothing was run. Check your choice, then press Run again.", state="changed"), 409
    btn = find_button(cfg, body.get("button"))
    if btn is None or CFG_ERRORS:
        return jsonify(error="Unknown button (or config.json has errors)."), 400
    tech = _tech(body)
    if HOSTING and btn["lead"] and role_of(tech) == "technician":
        audit("DENIED", cur_ssh().target, btn.get("label"), note="leads only", tech=tech, who=cur_who())
        return jsonify(error="Only a lead or an admin can run this."), 403
    if tech is None:
        return jsonify(error="Please pick your name first (top right: Technician)."), 400
    ssh, who = cur_ssh(), cur_who()
    target = ssh.target if ssh else "?"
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
        audit("REJECTED", target, btn.get("label"), note="; ".join(errs) + " | input=" + json.dumps(raw_vals)[:300], tech=tech, who=who)
        history_add(started=_now(), finished=_now(), technician=tech, who=who, server=target, button=btn.get("label"),
                    inputs=shown_inputs, command="", status="rejected", output="Blocked, nothing was sent:\n" + "\n".join(errs))
        return jsonify(error=" ".join(errs), errors=errs), 400
    if not ssh:
        return jsonify(error="No server configured."), 503
    cmd = build_command(btn, vals)
    app_cfg = cfg.get("app", {})
    pty = btn.get("pty", app_cfg.get("use_pty", True))
    timeout = btn.get("timeout", app_cfg.get("default_timeout", 300))
    return stream_response(btn.get("label"), cmd, tech, shown_inputs, pty, timeout)


BEAT = "\x05"             # sent to the browser during silence, and dropped there. clean() removes it from real output.


def stream_response(label, cmd, tech, shown_inputs, pty=True, timeout=300, after=None, release=None):
    """Run `cmd`, stream its output to the browser, then audit + save to history.
    `after(result, output, job)` may be a generator that yields extra text and returns a dict for the trailer.
    `release()` is called when the streamed run is over, whatever happened (it may be called twice)."""
    btn = {"label": label}
    ssh, who, owner = cur_ssh(), cur_who(), g.sess       # output is streamed after this request's context is gone
    target = ssh.target
    started = _now()
    try:
        chan = ssh.open(cmd, pty=pty)
    except ConnectionError as e:
        st = ssh.status()
        audit("FAILED", target, btn.get("label"), cmd, note=str(e), tech=tech, who=who)
        history_add(started=started, finished=_now(), technician=tech, who=who, server=target, button=btn.get("label"),
                    inputs=shown_inputs, command=cmd, status="error", output=str(e))
        return jsonify(error=str(e), state=st["state"]), 503
    jid = uuid.uuid4().hex
    job = {"chan": chan, "stopped": None, "pty": pty, "owner": owner}
    with JOBS_LOCK:
        JOBS[jid] = job
    print("RUN  %-16s %-26s %s" % (tech[:16], btn.get("label"), cmd))
    saved = []

    def generate():
        start = time.time()
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        chan.settimeout(0.25)
        result, beat, held = {}, start, ""

        def goes_on():
            return bool(job["stopped"]) and any(x in "".join(saved) for x in GOES_ON)
        try:
            while True:
                if timeout and not job["stopped"] and time.time() - start > timeout:
                    stop_job(job, "timeout")
                try:
                    data = chan.recv(32768)
                except socket.timeout:
                    if chan.closed:
                        break
                    if time.time() - beat > 3:         # a write is the only way to notice that the browser is gone
                        beat = time.time()
                        yield BEAT
                    continue
                if not data:
                    break
                text = held + dec.decode(data)
                m = ESC_TAIL.search(text)
                held = text[m.start():] if m else ""
                text = clean(text[:len(text) - len(held)])
                if text:
                    saved.append(text)
                    yield text
            tail = clean(ESC_TAIL.sub("", held + dec.decode(b"", final=True)))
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
                      "stopped": bool(job["stopped"]), "timed_out": job["stopped"] == "timeout", "goes_on": goes_on()}
            if code is None and not job["stopped"]:
                result["error"] = "Connection lost while the command was running"
            if after:
                gen = after(result, "".join(saved), job)
                try:
                    while True:
                        t = next(gen)
                        saved.append(t)
                        yield t
                except StopIteration as e:
                    result.update(e.value or {})
                result["stopped"] = bool(job["stopped"])
            yield "\x1e" + json.dumps(result)
        except GeneratorExit:                          # browser tab closed mid-run
            stop_job(job, "browser closed")
            result = {"exit": None, "duration": round(time.time() - start, 2), "stopped": True}
            if goes_on():
                saved.append("\n[The page was closed. The firmware update goes on on the jump host: see Follow a firmware update]\n")
            raise
        finally:
            if owner is not None:                      # time to read the result before the idle sign-out
                owner.last_active = time.time()
            with JOBS_LOCK:
                JOBS.pop(jid, None)
            try:
                chan.close()
            except Exception:
                pass
            on = goes_on()
            ev = "VIEW_ENDED" if on else "STOPPED" if job["stopped"] else "RUN"
            dur = result.get("duration", round(time.time() - start, 2))
            audit(ev, target, btn.get("label"), cmd, result.get("exit", ""), dur,
                  note=("view ended by " + job["stopped"] + ", the firmware update goes on") if on
                  else ("stopped by " + job["stopped"]) if job["stopped"] else result.get("error", ""), tech=tech, who=who)
            code = result.get("exit")
            status = ("view" if on else "timeout" if job["stopped"] == "timeout" else "stopped" if job["stopped"]
                      else "error" if result.get("error") or not result else "ok" if code == 0 else "failed")
            result["status"] = status
            history_add(started=started, finished=_now(), technician=tech, who=who, server=target, button=btn.get("label"),
                        inputs=shown_inputs, command=cmd, exit_code=code, duration=dur, status=status,
                        output="".join(saved))
            if release:            # as soon as the run is over: the browser may ask for the next one at once
                release()

    def cleanup():          # also when the browser left before the first byte, so generate() never started
        with JOBS_LOCK:
            JOBS.pop(jid, None)
        try:
            chan.close()
        except Exception:
            pass
        if release:
            release()

    resp = Response(generate(), mimetype="text/plain; charset=utf-8",
                    headers={"X-Job-Id": jid, "X-Accel-Buffering": "no", "Cache-Control": "no-store"})
    resp.call_on_close(cleanup)
    return resp


# --------------------------------------------------------------------------- guided troubleshooting
# A "case" is opened when a troubleshooting test fails for a unit (e.g. rack03).
# Each failure moves the case to the next attempt (1 = easy fix, 2 = reseat, 3 = replace).
# The test can only be run again when every step of the current attempt is done (and verified
# where the step has a "verify" command). If the test still fails after the last attempt,
# the case is escalated to an engineer and the test stays locked until an engineer closes it.

def run_sync(ssh, cmd, timeout=60, job=None):
    """Run a short command and return (exit_code, output). Used for failure logs. Exit code None = it did not finish.
    job = the run it belongs to: Stop ends this command too."""
    chan = ssh.open(cmd, pty=False)
    if job is not None:
        job["extra"] = chan
    chan.settimeout(0.5)
    out, start = [], time.time()
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    try:
        while time.time() - start < timeout and not (job and job["stopped"]):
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
        if code == -1:              # the connection dropped before the command ended
            code = None
    finally:
        chan.close()
    text = clean("".join(out) + dec.decode(b"", final=True))
    if timed_out:
        text += "\n[stopped after %ss]" % timeout
    return None if timed_out or job and job["stopped"] else code, text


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


TS_TARGET_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def ts_target(test, value):
    """The unit picked from the list, or typed / scanned when the test has a "pattern" (e.g. a 12-digit serial)."""
    tg = test.get("target") or {}
    for o in _norm_options(tg.get("options")):
        if o["value"] == value:
            return o
    pat = tg.get("pattern")
    if isinstance(pat, str) and pat and TS_TARGET_SAFE.match(value or ""):
        try:
            if re.fullmatch(pat, value):
                return {"value": value, "label": value}
        except re.error:
            pass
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


def ts_rules(t=None):
    """troubleshooting.failure_rules: [{"area": "Memory", "words": ["DIMM", "CHANNEL"], "steps": ["reseat-dimm-s"]}]. The first
    rule with one of its words in the name of the failed check counts. The browser shows the area and the suggested steps."""
    t = tcfg() if t is None else t
    rules = t.get("failure_rules")
    return [{"area": x["area"], "words": x["words"], "steps": x["steps"] if isinstance(x.get("steps"), list) else []}
            for x in rules if isinstance(x, dict) and isinstance(x.get("area"), str) and isinstance(x.get("words"), list)] if isinstance(rules, list) else []


def ts_feedback_cfg():
    f = dict(TS_FEEDBACK_DEFAULT)
    if isinstance(tcfg().get("feedback"), dict):
        f.update({k: v for k, v in tcfg()["feedback"].items() if k in f})
    return f


# The validation test writes one line per check:  SUCCESS: <check> value [found] matches expected [a|b]
#                                                 FAILED: <check> value [found] does not match expected [a|b]
# and ends with "Total: 2755 Success: 2754 Failed: 1" and a block "--- Final Results ---" with "<part> Result : PASS|FAIL".
TS_CHECK_RE = re.compile(r"^(SUCCESS|FAILED): (.+?) value \[(.*)\] (?:matches|does not match) expected \[(.*)\]\s*$")
TS_TOTAL_RE = re.compile(r"^Total: (\d+) Success: (\d+) Failed: (\d+)\s*$")
TS_RESULT_RE = re.compile(r"^(.+?) Result\s*: *(PASS|FAIL)\w*\s*$")
TS_KEEP = 60000           # characters of a log kept with a case. The complete output is in History.


# --------------------------------------------------------------------------- log formats
# Every kind of test log is described in config.json (troubleshooting.log_formats), not in code: how to recognise it,
# where its verdict is, which lines name a failure, and what to ignore. One engine reads them all, so a new kind of
# log is a new block in config.json. Check a folder of real logs with --check-logs FOLDER.
LOG_MATCH_MAX = 5000            # longer lines (progress bars, JSON dumps) are not matched against the rules
LOG_PASS_WORDS = ["pass", "passed", "success", "successful", "ok", "all pass", "completed successfully", "y"]
LOG_FAIL_WORDS = ["fail", "failed", "failure", "error", "errors", "n"]
LOG_NOISE = [(re.compile(r"<[\w .]+ object at 0x[0-9a-fA-F]+>"), "<object>"),          # Python traceback addresses
             (re.compile(r"\b0x[0-9a-fA-F]{9,}\b"), "<addr>"),                          # long pointers; short error codes stay
             (re.compile(r"\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b"), "<MAC>"),
             (re.compile(r"(?<![0-9])\d{4}-?\d\d-?\d\d[_T-]\d{6}(?![0-9])"), "<time>")]  # 2026-12-21_110843, 20261218_120647
LOG_NAME_RESULT_RE = re.compile(r"_(PASS|FAIL)(?=[_.])", re.I)
LOG_NAME_TIME_RE = re.compile(r"(\d{4})-?(\d\d)-?(\d\d)[_T-](\d{6})")
TRIM_MARK = "[... "
_fmt_cache = {}
try:
    csv.field_size_limit(2 ** 31 - 1)      # report cells can be long (device lists); the default limit is 128 KB
except OverflowError:
    pass


def _fmt_rx(p, flags=0):
    return re.compile(p, flags | re.M) if isinstance(p, str) and p else None


def _fmt_compile(f):
    """A log_formats entry from config.json, compiled. Raises re.error / KeyError / TypeError on a bad entry."""
    fl = re.I if f.get("ignore_case") else 0

    def rx(p):              # an optional pattern may be left out, but one that is there must be a non-empty text
        if p is None:
            return None
        if not isinstance(p, str) or not p:
            raise TypeError("a pattern is empty or not a text")
        return _fmt_rx(p, fl)

    def need(p):            # a pattern that must be there
        if p is None:
            raise TypeError("a pattern is missing")
        return rx(p)

    def rule(r):
        r = {"pattern": r} if isinstance(r, str) else r
        return {"rx": need(r["pattern"]), "next": rx(r.get("next")), "key": r.get("key", "{check}"), "split": r.get("split"),
                "found": r.get("found", "{found}"), "expected": r.get("expected", "{expected}"), "sep": r.get("expected_sep")}
    tables = []
    for t in f.get("tables", []):
        x = rule(t["row"] if isinstance(t["row"], dict) else {"pattern": t["row"], **{k: t[k] for k in ("key", "found", "expected", "expected_sep", "split") if k in t}})
        x.update(start=need(t["start"]), end=need(t.get("end", r"^\s*-{5,}\s*$")), skip=rx(t.get("skip")))
        tables.append(x)
    csvc = f.get("csv")
    return {"id": f["id"], "label": f.get("label", f["id"]), "detect": need(f["detect"]), "file_name": rx(f.get("file_name")),
            "strip": [need(p) for p in f.get("strip", [])], "verdict": [need(p) for p in f.get("verdict", [])],
            "pass": [w.lower() for w in f.get("pass_words", LOG_PASS_WORDS)], "fail": [w.lower() for w in f.get("fail_words", LOG_FAIL_WORDS)],
            "failures": [rule(r) for r in f.get("failures", [])], "tables": tables, "total": rx(f.get("total")),
            "where": rx(f.get("where")), "complete": rx(f.get("complete")), "ignore": [need(p) for p in f.get("ignore", [])],
            "normalize": [need(p) for p in f.get("normalize", [])], "derive": bool(f.get("derive_verdict")) or bool(csvc),
            "csv": csvc and {"header": need(csvc["header"]), "status": csvc.get("status", "status"),
                             "fail": [str(v).upper() for v in csvc.get("fail", ["FAILED", "FAIL"])],
                             "pass": [str(v).upper() for v in csvc.get("pass", ["SUCCESS", "PASS", "PASSED", "OK"])],
                             "check": csvc.get("check", "key"), "found": csvc.get("found"), "expected": csvc.get("expected"),
                             "sep": csvc.get("expected_sep")}}


def log_formats():
    """The compiled formats of the config in use (bad entries are reported by --check, and skipped here)."""
    raw = tcfg().get("log_formats")
    raw = raw if isinstance(raw, list) else []
    key = id(raw), len(raw)
    if key not in _fmt_cache:
        out = []
        for f in raw:
            try:
                out.append(_fmt_compile(f))
            except (re.error, KeyError, TypeError, AttributeError):
                pass
        _fmt_cache.clear()
        _fmt_cache[key] = out
    return _fmt_cache[key]


def log_format_for(log):
    for f in log_formats():
        if f["detect"] and f["detect"].search(log or ""):
            return f
    return None


def _fill_key(tmpl, groups):
    return re.sub(r"\{(\w+)\}", lambda m: str(groups.get(m.group(1)) or ""), tmpl)


def _norm_key(f, s):
    s = TS_TIME_RE.sub(" ", s)
    for rx, to in LOG_NOISE:
        s = rx.sub(to, s)
    for rx in f["normalize"] if f else []:
        s = rx.sub("", s)
    return re.sub(r"\s+", " ", s).strip(" :-,")


def _verdict_word(f, w):
    w = re.sub(r"\s+", " ", str(w or "")).strip().lower()
    return "PASS" if w in f["pass"] else "FAIL" if w in f["fail"] or w else None


def _add_failure(f, rule, groups, out, seen):
    groups = {k: v for k, v in groups.items() if v is not None}
    groups.setdefault("check", groups.get("item", ""))
    parts = [None]
    if rule.get("split") and groups.get(rule["split"]):
        parts = [p for p in re.split(r"[,;\s]+", groups[rule["split"]]) if p.strip(" .")] or [None]
    for p in parts:
        g = dict(groups)
        if p is not None:
            g[rule["split"]] = p.strip(" .")
        key = _norm_key(f, _fill_key(rule["key"], g))
        if not key or key in seen:
            continue
        seen.add(key)
        exp = _fill_key(rule["expected"], g)
        if rule.get("sep"):
            exp = "|".join(x.strip() for x in exp.split(rule["sep"]))
        out.append({"check": key, "found": _fill_key(rule["found"], g).strip(), "expected": exp.strip()})


def fmt_report(f, log):
    """What a log of format f says, in the same shape as ts_report: failed checks, verdict, and whether it was cut off."""
    text = clean(log or "").lstrip("\ufeff")
    lines = text.split("\n")
    failed, seen, keep, verdicts, total, where, bad_rows = [], set(), set(), {}, None, "", 0
    if f["csv"]:
        c = f["csv"]
        hdr, ix = None, {}
        for i, line in enumerate(lines):
            if line.startswith(TRIM_MARK) or not line.strip():
                continue
            try:
                row = next(csv.reader([line]), [])
            except csv.Error:             # e.g. a cell longer than the csv module allows: a bad row, not a crash
                row = None
            if row is None:
                if hdr is not None:
                    bad_rows += 1
                continue
            if hdr is None:
                if c["header"] and c["header"].search(line):
                    hdr = [h.strip().lower() for h in row]
                    ix = {h: n for n, h in enumerate(hdr)}
                    keep.add(i)
                continue
            if len(row) != len(hdr):
                bad_rows += 1
                continue
            col = lambda k: row[ix[k.lower()]] if k and k.lower() in ix else ""
            st = col(c["status"]).strip().upper()
            if st in c["fail"]:
                keep.add(i)
                _add_failure(f, {"key": "{check}", "found": "{found}", "expected": "{expected}", "sep": c["sep"]},
                             {"check": col(c["check"]), "found": col(c["found"]), "expected": col(c["expected"])}, failed, seen)
        complete = hdr is not None and not bad_rows and text.endswith("\n")    # a cut-off file ends mid-row
    else:
        table = None
        for i, line in enumerate(lines):
            if len(line) > LOG_MATCH_MAX or line.startswith(TRIM_MARK):
                continue
            s = line
            for rx in f["strip"]:
                s = rx.sub("", s, count=1)
            if any(rx.search(s) for rx in f["ignore"]):
                continue
            if table:
                if table["end"].search(s):
                    table = None
                    keep.add(i)
                elif not (table["skip"] and table["skip"].search(s)) and table["rx"].search(s):
                    keep.add(i)
                    _add_failure(f, table, table["rx"].search(s).groupdict(), failed, seen)
                continue
            t = next((t for t in f["tables"] if t["start"].search(s)), None)
            if t:
                table = t
                keep.add(i)
                continue
            for n, rx in enumerate(f["verdict"]):
                m = rx.search(s)
                if m:
                    verdicts[n] = m.groupdict().get("result") or m.group(m.lastindex or 0)
                    keep.add(i)
            if f["total"]:
                m = f["total"].search(s)
                if m:
                    g = {k: int(v) for k, v in m.groupdict().items() if v and v.isdigit()}
                    bad = g.get("failed", 0) + g.get("missing", 0)
                    total = [g.get("total", g.get("passed", 0) + bad), g.get("passed", g.get("total", 0) - bad), bad]
                    keep.add(i)
            if f["where"]:
                m = f["where"].search(s)
                if m:
                    where = (m.groupdict().get("where") or m.group(0)).strip()
                    keep.add(i)
            for r in f["failures"]:
                m = r["rx"].search(s)
                if not m:
                    continue
                g = m.groupdict()
                if r["next"] and i + 1 < len(lines):
                    s2 = lines[i + 1]
                    for rx in f["strip"]:
                        s2 = rx.sub("", s2, count=1)
                    m2 = r["next"].search(s2[:LOG_MATCH_MAX])
                    if m2:
                        g.update({k: v for k, v in m2.groupdict().items() if v is not None})
                        keep.add(i + 1)
                keep.add(i)
                _add_failure(f, r, g, failed, seen)
                break
        complete = not f["complete"] or bool(f["complete"].search(text))
    if f["detect"]:
        m = f["detect"].search(text)
        if m:
            keep.add(text.count("\n", 0, m.start()))
    word = next((verdicts[n] for n in sorted(verdicts)), None)
    verdict = _verdict_word(f, word) if word is not None else None
    if verdict is None and f["derive"]:
        verdict = "FAIL" if failed else "PASS" if complete else None
    elif verdict == "PASS" and failed:
        verdict = "FAIL"          # a line says PASS, but a check failed: never call that a pass
    return {"failed": failed, "parts": [], "errors": [], "total": total, "verdict": verdict, "scan_notes": 0,
            "format": f["id"], "format_label": f["label"], "interrupted": verdict is None, "where": where,
            "keep": sorted(keep), "bad_rows": bad_rows}


def _name_template(name):
    """A file name with its unit and time taken out, so names of one kind of log group together: <N>_anc-..._<time>.log"""
    s = LOG_NAME_TIME_RE.sub("<time>", name)
    s = re.sub(r"(?<![A-Za-z0-9])\d{6,}(?![0-9])", "<N>", s)
    return LOG_NAME_RESULT_RE.sub("_<RESULT>", s)


def check_logs(folder, details=False):
    """--check-logs FOLDER: read every log in a folder (and below) with the log formats in config.json, and say what
    each gives. For trying the formats on many real logs at once: nothing is sent anywhere or stored."""
    if not os.path.isdir(folder):
        print("No such folder:", folder)
        return 2
    rows, unknown, n = [], {}, {"files": 0, "known": 0, "pass": 0, "fail": 0, "interrupted": 0, "disagree": 0, "unknown": 0}
    for d, _, fs in sorted(os.walk(folder)):
        for fn in sorted(fs):
            p = os.path.join(d, fn)
            if os.path.getsize(p) > 50 * 2 ** 20:
                continue
            with open(p, encoding="utf-8", errors="replace", newline="") as fh:
                log = fh.read()
            n["files"] += 1
            t0 = time.time()
            rep = ts_report(log)
            ms = (time.time() - t0) * 1000
            named = LOG_NAME_RESULT_RE.search(fn)
            name_res = named.group(1).upper() if named else ""
            fmt = rep.get("format") if rep else None
            if not fmt:
                n["unknown"] += 1
                unknown.setdefault(_name_template(fn), []).append(fn)
                verdict = (rep or {}).get("verdict") or ""
            else:
                n["known"] += 1
                verdict = rep["verdict"] or "INTERRUPTED"
            key = "interrupted" if verdict == "INTERRUPTED" else verdict.lower() if verdict in ("PASS", "FAIL") else None
            if key:
                n[key] += 1
            dis = bool(name_res and verdict in ("PASS", "FAIL") and name_res != verdict)
            n["disagree"] += dis
            checks = [x["check"] for x in (rep or {}).get("failed", [])] + list((rep or {}).get("parts", []))
            rows.append((_name_template(fn), fmt or "UNKNOWN", name_res or "-", verdict or "-", "NO" if dis else "", len(checks),
                         checks if details else checks[:2], ms, (rep or {}).get("where", "")))
    w = max([len(r[0]) for r in rows] + [10])
    print("\n%-*s  %-12s %-5s %-11s %-6s %s" % (w, "file (unit and time hidden)", "format", "name", "log says", "agree", "failed checks"))
    for r in rows:
        print("%-*s  %-12s %-5s %-11s %-6s %d %s%s%s" % (w, r[0], r[1][:12], r[2], r[3], r[4], r[5], "; ".join(r[6])[:160],
                                                     "  (last step: %s)" % r[8] if r[3] == "INTERRUPTED" and r[8] else "",
                                                     "  SLOW %.0f ms" % r[7] if r[7] > 1000 else ""))
    print("\n%(files)d files: %(known)d read by a format (%(pass)d PASS, %(fail)d FAIL, %(interrupted)d interrupted), "
          "%(unknown)d no format knows, %(disagree)d where the name and the log disagree." % n)
    if unknown:
        print("\nKinds of log no format knows yet (add a block to troubleshooting.log_formats in config.json for each):")
        for k, v in sorted(unknown.items(), key=lambda x: -len(x[1])):
            print("  %4d  %s" % (len(v), k))
    return 0


def ts_report(log):
    """What a log says, or None when no format knows it. Formats from config.json first, then the built-in validation log."""
    f = log_format_for(clean(log or "")) if log else None
    if f:
        return fmt_report(f, log)
    return _validation_report(log)


def _validation_report(log):
    """What a validation log says, or None for any other kind of log. Mirrors SC.tsReport."""
    checks, failed, parts, seen, total, verdict, final, errors, notes = 0, [], [], set(), None, None, False, [], 0
    for line in clean(log or "").splitlines():
        if line.startswith(("SUCCESS: ", "FAILED: ")):
            m = TS_CHECK_RE.match(line) if len(line) <= LOG_MATCH_MAX else None
            checks += bool(m)
            if line.startswith("FAILED: ") and line not in seen:       # it is printed again in the summary
                seen.add(line)
                failed.append({"check": m.group(2), "found": m.group(3), "expected": m.group(4)} if m
                              else {"check": line[8:].strip(), "found": "", "expected": ""})
        elif TS_TOTAL_RE.match(line):
            total = [int(x) for x in TS_TOTAL_RE.match(line).groups()]
        elif line.startswith("--- Final Results"):
            final, parts = True, []
        elif final and line.startswith("-----"):
            final = False
        elif final and TS_RESULT_RE.match(line):
            name, res = TS_RESULT_RE.match(line).groups()
            if name == "Overall":
                verdict = res
            else:
                parts.append((name, res))
        elif verdict is None and re.match(r"^RESULT: (PASS|FAIL)", line):
            verdict = line[8:12]
        elif "[ERROR]" in line and "Final Status" not in line:
            errors.append(re.sub(r"\s+", " ", TS_TIME_RE.sub(" ", line)).replace("[ ]", "").strip())
        elif "did not match Assembly Scan records" in line:
            notes += 1
    if not checks and not total and verdict is None:
        return None
    bad = [n for n, r in parts if r == "FAIL"]
    if failed and parts and parts[0][1] == "FAIL":     # the first part is the checks themselves
        bad = bad[1:]
    return {"failed": failed, "parts": bad, "errors": errors, "total": total, "verdict": verdict, "scan_notes": notes}


def ts_failed(rep):
    return bool(rep and (rep["verdict"] == "FAIL" or rep["failed"] or rep["parts"] or rep["total"] and rep["total"][2]))


def ts_trim(log, keep=TS_KEEP):
    """The part of a long log that is kept: every failure line, then the end. Two copies of one log are cut the same way,
    so they still compare as the same."""
    if len(log or "") <= keep:
        return log or ""
    rep = ts_report(log)
    if rep and rep.get("format"):          # a known format: keep the lines its rules use, so the cut log reads the same
        text = clean(log)
        tail = text[-(keep // 3):]
        tail = tail[tail.find("\n") + 1:]
        cut, head, size = len(text) - len(tail), [], 0
        lines, pos = text.split("\n"), {}
        at = 0
        for n, line in enumerate(lines):
            pos[n] = at
            at += len(line) + 1
        for n in rep["keep"]:
            if pos[n] < cut and size + len(lines[n]) < keep * 2 // 3 - 200:
                head.append(lines[n][:LOG_MATCH_MAX])
                size += len(head[-1]) + 1
        return "\n".join(head) + "\n[... %d characters left out here, the complete output is in History ...]\n" % (cut - size) + tail
    tail = log[-(keep // 3):]
    tail = tail[tail.find("\n") + 1:]
    head, size, seen = [], 0, set()
    plain, wanted = rep is None, _sig_pattern()
    for line in log[:len(log) - len(tail)].splitlines():
        if (wanted.search(line) if plain else line.startswith("FAILED:")) and line not in seen and size + len(line) < keep * 2 // 3 - 200:
            seen.add(line)
            head.append(line)
            size += len(line) + 1
    return "\n".join(head) + "\n[... %d characters left out here, the complete output is in History ...]\n" % (len(log) - len(tail) - size) + tail


def ts_summary(rep, most=20):
    """The report as text, for the output window and History."""
    if not rep["failed"] and not rep["parts"]:
        return ""
    n = rep["total"][2] if rep["total"] else len(rep["failed"])
    out = "\n===== %d%s checks failed =====\n" % (n, " of %d" % rep["total"][0] if rep["total"] else "")
    for x in rep["failed"][:most]:
        out += "  x %s\n" % x["check"] + ("      found: %s   expected: %s\n" % (x["found"], x["expected"].replace("|", " or ")) if x["expected"] else "")
    if len(rep["failed"]) > most:
        out += "  ... and %d more\n" % (len(rep["failed"]) - most)
    return out + "".join("  x %s: FAIL\n" % x for x in rep["parts"])


def _sig_pattern():
    sig = tcfg().get("signature") if isinstance(tcfg().get("signature"), dict) else {}
    try:
        return re.compile(sig.get("pattern") or TS_SIG_DEFAULT)
    except re.error:
        return re.compile(TS_SIG_DEFAULT)


def ts_signature(log):
    """The failure 'fingerprint' of a log. For a validation log: the names of the failed checks. For any other log: its
    error lines, with timestamps and plain numbers (counts, PIDs, durations) blanked so the same fault gives the same
    fingerprint. Names like DIMM_A2, rack03 and hex codes are kept, so a different part or code counts as a different failure."""
    sig = tcfg().get("signature") if isinstance(tcfg().get("signature"), dict) else {}
    rep = None if sig.get("pattern") else ts_report(log)
    if rep:
        out = {x["check"] for x in rep["failed"]} | {x + ": FAIL" for x in rep["parts"]}
        if not out and rep["verdict"] != "PASS":        # it stopped or failed without naming a check
            out = set(rep["errors"]) or {"The test failed without a failed check"}
        return sorted(out)
    keep = _sig_pattern()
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
        for rx, to in LOG_NOISE:           # run stamps in file names, traceback addresses, MACs change every run
            s = rx.sub(to, s)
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
    before_log, after_log = ts_trim(before_log), ts_trim(after_log)      # the stored log was cut: cut the new one the same way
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
        if "timeout" in x and not (isinstance(x["timeout"], (int, float)) and not isinstance(x["timeout"], bool) and 0 <= x["timeout"] < 10 ** 7):
            errs.append(tl + ": timeout must be a number of seconds (0 = no limit).")
        tg = x.get("target")
        if not isinstance(tg, dict) or not (isinstance(tg.get("options"), list) and tg.get("options") or tg.get("pattern")):
            errs.append(tl + ': "target" needs an "options" list (the units a technician can pick, e.g. racks) or a "pattern" '
                             '(units typed or scanned, e.g. "^[0-9]{12}$" for a serial).')
        elif tg.get("pattern"):
            try:
                re.compile(tg["pattern"])
            except (re.error, TypeError):
                errs.append(tl + ': target "pattern" is not a valid regular expression.')
        lf = x.get("log_find")
        if lf is not None:
            if not isinstance(lf, dict) or not isinstance(lf.get("list"), str) or not lf["list"].strip() \
                    or not isinstance(lf.get("read", "cat {file}"), str) or "{file}" not in lf.get("read", "cat {file}"):
                errs.append(tl + ': "log_find" needs "list" (a command that prints the log files, newest first) and '
                                 '"read" (a command with {file}, e.g. "cat {file}").')
    fmts = t.get("log_formats", [])
    if not isinstance(fmts, list):
        errs.append("troubleshooting.log_formats must be a list.")
        fmts = []
    fids = set()
    for i, f in enumerate(fmts):
        fl = "Log format %d" % (i + 1) + (' "%s"' % f.get("id") if isinstance(f, dict) and f.get("id") else "")
        if not isinstance(f, dict) or not f.get("id") or not isinstance(f.get("detect"), str) or not f["detect"]:
            errs.append(fl + ': needs "id" and "detect" (a regular expression that only this kind of log matches).')
            continue
        if f["id"] in fids:
            errs.append(fl + ": duplicate id.")
        fids.add(f["id"])
        try:
            _fmt_compile(f)
        except re.error as e:
            errs.append(fl + ": a regular expression is not valid (%s)." % e)
        except (KeyError, TypeError, AttributeError) as e:
            errs.append(fl + ": wrong shape (%s). See log_formats._help." % e)
    if t.get("redact") is not None:
        if not isinstance(t["redact"], list):
            errs.append("troubleshooting.redact must be a list of regular expressions.")
        else:
            for p in t["redact"]:
                try:
                    re.compile(p)
                except (re.error, TypeError):
                    errs.append("troubleshooting.redact: %r is not a valid regular expression." % (p,))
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
    rules = t.get("failure_rules", [])
    if not isinstance(rules, list):
        errs.append("troubleshooting.failure_rules must be a list.")
        rules = []
    for i, x in enumerate(rules):
        rl = "Failure type %d" % (i + 1) + (' "%s"' % x["area"] if isinstance(x, dict) and x.get("area") else "")
        texts = lambda v: isinstance(v, list) and all(isinstance(y, str) and y.strip() for y in v)
        if not isinstance(x, dict) or not isinstance(x.get("area"), str) or not x["area"].strip() or not texts(x.get("words")) or not x["words"]:
            errs.append(rl + ': needs "area" (a name) and "words" (a list of texts to look for in the name of the failed check).')
        elif not texts(x.get("steps", [])):
            errs.append(rl + ': "steps" must be a list of step ids.')
        else:
            errs += [rl + ': there is no fix step with the id "%s".' % y for y in x.get("steps", []) if y not in seen]
    if not (isinstance(t.get("engineers", []), list) and all(isinstance(e, str) for e in t.get("engineers", []))):
        errs.append("troubleshooting.engineers must be a list of names.")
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


def ts_engineers():
    e = tcfg().get("engineers")
    return e if isinstance(e, list) else []


def ts_max_rounds():
    m = tcfg().get("max_rounds", 3)
    return m if isinstance(m, int) and not isinstance(m, bool) and m >= 0 else 3


def ts_public():
    t = tcfg()
    return {
        "tests": [{"id": x.get("id"), "label": x.get("label"), "description": x.get("description", ""),
                   "target_label": x["target"].get("label", "Unit"),
                   "targets": _norm_options(x["target"].get("options")),
                   "target_pattern": x["target"].get("pattern") or "", "target_hint": x["target"].get("hint", ""),
                   "reads_log_file": isinstance(x.get("log_find"), dict)} for x in ts_tests() if isinstance(x.get("target"), dict)],
        "actions": ts_actions(), "failure_rules": ts_rules(), "feedback": ts_feedback_cfg(), "max_rounds": ts_max_rounds(),
        "outcomes": TS_OUTCOMES, "engineers": [str(e) for e in ts_engineers()] + (["leads and admins"] if HOSTING else []),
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
        for table, col in (("ts_cases", "current_file"), ("ts_rounds", "log_file")):     # v3.5: which log file was read
            if col not in [r[1] for r in con.execute("PRAGMA table_info(%s)" % table)]:
                con.execute("ALTER TABLE %s ADD COLUMN %s TEXT" % (table, col))


def ts_report_public(log):
    """What the page shows about a log: the failed checks and verdict, read by the format rules on the server."""
    rep = ts_report(log) if log else None
    if not rep:
        return None
    return {k: rep.get(k) for k in ("failed", "parts", "errors", "total", "verdict", "scan_notes", "format", "format_label", "where")}


LOG_PATH_RE = re.compile(r"^[A-Za-z0-9._/~+-]+$")


def ts_log_files(ssh, test, target, job=None):
    """The log files of this unit, newest first: by the time in their names, else in the order the list command printed.
    Returns (paths, exit code, output of the list command)."""
    lf = test["log_find"]
    code, out = run_sync(ssh, ts_fill(lf["list"], target), lf.get("timeout", 60), job)
    if code is None:
        raise ConnectionError("listing the logs did not finish")
    paths = [p.strip() for p in clean(out).splitlines() if LOG_PATH_RE.match(p.strip()) and not p.strip().endswith("/")]
    order = {p: n for n, p in enumerate(paths)}

    def stamp(p):
        m = LOG_NAME_TIME_RE.search(p.rsplit("/", 1)[-1])
        return "".join(m.groups()) if m else ""
    return sorted(dict.fromkeys(paths), key=lambda p: (stamp(p), -order[p]), reverse=True), code, out


def ts_read_log_file(ssh, test, target, path, job=None):
    lf = test["log_find"]
    cmd = ts_fill(lf.get("read", "cat {file}"), target).replace("{file}", shlex.quote(path))
    return run_sync(ssh, cmd, lf.get("timeout", 60), job)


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
             can_test=case["status"] == "open", lock_reason=lock, report=ts_report_public(case["current_log"]),
             log_file=(case.get("current_file") or "").rsplit("/", 1)[-1])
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
    """Who is doing this: the signed-in user (hosted), the picked name, or the Windows login. None = not picked yet."""
    if HOSTING:
        return g.sess.user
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


TS_RUNNING = {}           # (test id, unit) being tested now: two people must not record the same round twice
TS_RUN_LOCK = threading.Lock()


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
    ssh, who, key, mine = cur_ssh(), cur_who(), (test["id"], target["value"]), object()
    if not ssh:
        return jsonify(error="No server configured."), 503
    with TS_RUN_LOCK:
        if key in TS_RUNNING:
            return jsonify(error="Someone is already running this test on %s. Wait until it has finished." % target["label"]), 409
        TS_RUNNING[key] = mine

    def release():
        with TS_RUN_LOCK:
            if TS_RUNNING.get(key) is mine:
                del TS_RUNNING[key]
    resp = None
    try:
        resp = _ts_test(body, test, target, tech, ssh, who, release)
    finally:
        if resp is None or isinstance(resp, tuple):      # refused or crashed: nothing is running
            release()
    return resp


def _ts_test(body, test, target, tech, ssh, who, release):
    with _db_lock, _db() as con:
        case = ts_active_case(con, test["id"], target["value"])
        view = ts_view(con, test, target, case)
    if body.get("seen") is not None and body["seen"] != ([case["id"], case["round"]] if case else None):
        return jsonify(error="Someone else recorded a round for this unit in the meantime. The latest log is shown now: "
                             "check it before you record yours."), 409
    if not view["can_test"]:
        audit("CASE_LOCKED", ssh.target, test["label"], note=target["value"] + ": " + view["lock_reason"], tech=tech, who=who)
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
    lf = test.get("log_find") if isinstance(test.get("log_find"), dict) else None
    before_file = None
    if lf and lf.get("new_file", True):       # the newest log before the test: the one read after it must be another one
        try:
            files, _, _ = ts_log_files(ssh, test, target)
            before_file = files[0] if files else ""
        except (ConnectionError, paramiko.SSHException, OSError, EOFError):
            before_file = None

    def record(passed, log, say, path=""):
        """Store the result. The text is collected in `say`: never wait for a browser while the database is locked."""
        with _db_lock, _db() as con:
            c = ts_active_case(con, test["id"], target["value"])
            if not c:
                if passed:
                    say.append("\n[PASSED]\n")
                    return {"passed": True, "case": ts_view(con, test, target, None)}
                cur = con.execute("INSERT INTO ts_cases (test_id, test_label, target, target_label, status, round, opened, opened_by, first_log, current_log, current_file) "
                                  "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (test["id"], test["label"], target["value"], target["label"], "open", 1,
                                                                     _now(), tech, ts_trim(log), ts_trim(log), path))
                audit("CASE_OPENED", ssh.target, test["label"], note="case #%d %s" % (cur.lastrowid, target["value"]), tech=tech, who=who)
                say.append("\n[FAILED - case #%d opened. Tick the actions you take, write your feedback, then run the test again.]\n" % cur.lastrowid)
                return {"passed": False, "case": ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))}
            outcome, ch = ts_classify(passed, c["current_log"], log)
            con.execute("INSERT INTO ts_rounds (case_id, round, technician, started, finished, software, hardware, feedback, outcome, gone, new, before_log, after_log, log_file) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (c["id"], c["round"], tech, started, _now(), json.dumps(sw), json.dumps(hw), feedback,
                                                                 outcome, json.dumps(ch["gone"]), json.dumps(ch["new"]), c["current_log"] or "", ts_trim(log), path))
            audit("CASE_ROUND", ssh.target, test["label"], note="case #%d round %d: %s" % (c["id"], c["round"], outcome), tech=tech, who=who)
            say.append("\n[Round %d: %s]\n" % (c["round"], TS_OUTCOMES[outcome]))
            if outcome == "different":
                for x in ch["gone"][:8]:
                    say.append("  gone: %s\n" % x)
                for x in ch["new"][:8]:
                    say.append("  new:  %s\n" % x)
                if ch["new"] and not ch["gone"]:
                    say.append("  CAREFUL: nothing was fixed, and there are new failures.\n")
            if outcome == "resolved":
                con.execute("UPDATE ts_cases SET status='resolved', closed=?, closed_by=? WHERE id=?", (_now(), tech, c["id"]))
                say.append("[Case #%d resolved in round %d.]\n" % (c["id"], c["round"]))
            elif ts_max_rounds() and c["round"] >= ts_max_rounds():
                con.execute("UPDATE ts_cases SET status='escalated', current_log=?, current_file=? WHERE id=?", (ts_trim(log), path, c["id"]))
                audit("CASE_ESCALATED", ssh.target, test["label"], note="case #%d after %d rounds" % (c["id"], c["round"]), tech=tech, who=who)
                say.append("[Not fixed after %d rounds. Case #%d is escalated: STOP and call an engineer.]\n" % (c["round"], c["id"]))
            else:
                con.execute("UPDATE ts_cases SET round=?, current_log=?, current_file=? WHERE id=?", (c["round"] + 1, ts_trim(log), path, c["id"]))
                say.append("[Round %d: this new log is now the fail log. Tick what you do next and add feedback.]\n" % (c["round"] + 1))
            view = ts_view(con, test, target, ts_active_case(con, test["id"], target["value"]))   # resolved -> "none" + last case
        return {"passed": passed, "outcome": outcome, "case": view}

    def nothing(why):
        return "\n[%s Nothing was recorded. Your ticks and feedback are kept.]\n" % why

    def after_log_file(job):
        """log_find: the newest log file of the unit decides. PASS/FAIL in its name when the test writes it there
        (no result in the name = the run was interrupted), else the verdict inside the log, read by its format."""
        yield "\n----- newest log of %s -----\n" % target["label"]
        try:
            files, code, out = ts_log_files(ssh, test, target, job)
        except (ConnectionError, paramiko.SSHException, OSError, EOFError) as e:
            yield nothing("Could not list the logs (%s)." % e)
            return {"error": "The logs could not be listed, so nothing was recorded"}
        if job and job["stopped"]:
            yield nothing("Stopped.")
            return {}
        if not files:
            yield redact(clean(out))[-1500:]
            if code:                      # NOT CONFIGURED (4), server OS unreachable (3), refused (2): say why, not "no log"
                yield nothing("Could not list the logs of %s (exit code %d%s)." % (target["label"], code,
                              {3: ": the server did not answer", 4: ": not set up yet"}.get(code, "")))
                return {"error": "The logs could not be listed, so nothing was recorded"}
            yield nothing("No log file was found for %s." % target["label"])
            return {"error": "No log file was found, so nothing was recorded"}
        path = files[0]
        base = path.rsplit("/", 1)[-1]
        if before_file is not None and path == before_file:
            yield nothing("The test did not write a new log: the newest is still %s." % base)
            return {"error": "The test did not write a new log, so nothing was recorded"}
        if case and case["current_file"] and path == case["current_file"]:
            yield nothing("%s is the log already scored in the last round: there is no new run to score." % base)
            return {"error": "There is no new log, so nothing was recorded"}
        yield base + "\n"
        try:
            code, log = ts_read_log_file(ssh, test, target, path, job)
        except (ConnectionError, paramiko.SSHException, OSError, EOFError) as e:
            code, log = None, str(e)
        if code is None or code != 0:     # an error message is not a log: never score it
            if code is not None and log.strip():
                yield redact(clean(log))[-1500:] + "\n"
            yield nothing("Could not read %s (%s)." % (base, "it took too long" if code is None else "exit code %d" % code))
            return {"error": "The log could not be read, so nothing was recorded"}
        log = redact(log)
        yield log + ("" if log.endswith("\n") else "\n")
        if job and job["stopped"]:
            yield nothing("Stopped while the log was being read.")
            return {}
        rep = ts_report(log)
        named = LOG_NAME_RESULT_RE.search(base)
        where = rep.get("where") if rep else ""
        if lf.get("result_in_name"):
            verdict = named.group(1).upper() if named else None
            if verdict and rep and rep.get("verdict") and rep["verdict"] != verdict:
                yield "\n[CAREFUL: the file name says %s, but the log says %s. Counted as FAIL.]\n" % (verdict, rep["verdict"])
                audit("LOG_DISAGREES", ssh.target, test["label"], note="%s: name %s, log %s" % (base, verdict, rep["verdict"]), tech=tech, who=who)
                verdict = "FAIL"
        elif rep and rep.get("format"):
            verdict = rep["verdict"]
        else:
            verdict = named.group(1).upper() if named else (rep or {}).get("verdict")
            if verdict is None:
                yield nothing("No result could be read from %s: no log format in config.json (troubleshooting.log_formats) "
                              "knows this kind of log, and its name has no PASS or FAIL." % base)
                return {"error": "The result could not be read, so nothing was recorded"}
        if verdict is None:
            yield nothing("%s has no final result%s: the test did not finish (interrupted), so this run is not scored. Run it again."
                          % (base, " (last step: %s)" % where if where else ""))
            audit("CASE_INTERRUPTED", ssh.target, test["label"], note="%s %s" % (target["value"], base), tech=tech, who=who)
            return {"error": "The test did not finish, so nothing was recorded", "interrupted": True}
        passed = verdict == "PASS"
        if rep and not passed:
            yield ts_summary(rep)
        if job and job["stopped"]:
            yield nothing("Stopped.")
            return {}
        say = []
        res = record(passed, log, say, path)
        yield from say
        return res

    def after(result, output, job):
        if result.get("stopped") or result.get("error") or result.get("exit") is None:
            yield nothing("The test did not finish.")
            return {}
        if result["exit"] in (126, 127):
            yield nothing("The test did not start: the server did not find the test command, or this login may not run it (exit code %d)." % result["exit"])
            return {"error": "The test did not start, so nothing was recorded"}
        if lf:
            res = yield from after_log_file(job)
            return res
        passed, log, why = result["exit"] == 0, "", ""
        if test.get("log_command"):      # also after a pass: the log has the last word
            yield "\n----- log -----\n" if passed else "\n----- new log -----\n" if case else "\n----- fail log -----\n"
            code = None
            try:
                code, log = run_sync(ssh, ts_fill(test["log_command"], target), 60, job)
                if code is None:
                    why = "the connection dropped or it took too long"
                elif code and not ts_report(log):
                    why = "exit code %d" % code
            except (ConnectionError, paramiko.SSHException, OSError, EOFError) as e:
                why = str(e)
            log = redact(log)
            yield log + ("" if log.endswith("\n") or not log else "\n")
            if job["stopped"]:
                yield nothing("Stopped while the log was being read.")
                return {}
            if why and code and (passed or ts_report(output)):       # there is no such log: go by the output of the test
                yield "\n[There is no log to read (%s), so the output of the test itself counts.]\n" % why
                log = ""
            elif why:                    # comparing half a log would record a false "partial improvement"
                yield nothing("Could not read the log (%s)." % why)
                return {"error": "The log could not be read, so nothing was recorded"}
            if case and log and TS_TIME_RE.search(log) and ts_trim(log) == case["current_log"]:
                yield nothing("This is exactly the log of the last run, with the same times: the test did not write a new one.")
                return {"error": "The test did not write a new log, so nothing was recorded"}
        rep = ts_report(log or output)
        if rep and rep.get("interrupted"):               # a known kind of log that stops before its verdict: a crash, a hang, Stop
            yield nothing("The log stops before its final result%s: the test did not finish, so this run is not scored. Run it again."
                          % (" (last step: %s)" % rep["where"] if rep.get("where") else ""))
            audit("CASE_INTERRUPTED", ssh.target, test["label"], note=target["value"], tech=tech, who=who)
            return {"error": "The test did not finish, so nothing was recorded", "interrupted": True}
        if passed and ts_failed(ts_report(output)):      # the test itself printed failures, e.g. a wrapper that always ends with exit code 0
            passed, log, rep = False, output, ts_report(output)
            yield "\n[The command ended normally, but its output says FAIL. Counted as failed.]\n"
        elif passed and ts_failed(rep):                  # the log may well be an older one: don't guess
            yield nothing("The test command says it passed, but the log says FAIL. Check that the log command reads the log of this run "
                          "(%s)." % test.get("log_command", "")[:120])
            return {"error": "The test and its log disagree, so nothing was recorded"}
        elif passed and log and rep and rep["verdict"] is None and not rep["total"]:
            yield nothing("The command ended normally, but its log stops before the final result.")
            return {"error": "The log has no final result, so nothing was recorded"}
        log = log or output
        if rep and not passed:
            yield ts_summary(rep)
        if job["stopped"]:
            yield nothing("Stopped.")
            return {}
        say = []
        res = record(passed, log, say)
        yield from say
        return res

    return stream_response(label, cmd, tech, shown, pty=True,
                           timeout=test.get("timeout", CFG.get("app", {}).get("default_timeout", 300)), after=after, release=release)


@app.post("/api/trouble/close")
def api_ts_close():
    """Close an active case without a fix. case_id is enough: the test or unit may be gone from the settings by now."""
    body = request.get_json(silent=True) or {}
    cid, tech = body.get("case_id"), _tech(body)
    test, target, err = _ts_args(body)
    if tech is None or cid is None and err:
        return jsonify(error=err or "Please pick your name first."), 400
    engs = [str(e).lower() if HOSTING else str(e) for e in ts_engineers()]
    if HOSTING and tech not in engs and role_of(tech) == "technician":      # signed-in people: engineers, leads and admins only
        audit("DENIED", "-", note="close case", tech=tech, who=cur_who())
        return jsonify(error="Only an engineer, a lead or an admin can close a case."), 403
    if not HOSTING and engs and tech not in engs:        # one PC: names are picked, not signed in. Without engineers, anyone.
        return jsonify(error="Only an engineer can close this case (%s)." % ", ".join(engs)), 403
    with _db_lock, _db() as con:
        if cid is None:
            case = ts_active_case(con, test["id"], target["value"])
        else:
            case = con.execute("SELECT * FROM ts_cases WHERE id=? AND status IN ('open','escalated')", (cid,)).fetchone() if isinstance(cid, int) else None
        if not case:
            return jsonify(error="This case is not open any more."), 409
        with TS_RUN_LOCK:
            if (case["test_id"], case["target"]) in TS_RUNNING:
                return jsonify(error="The test is running on %s. Wait until it has finished." % case["target_label"]), 409
        con.execute("UPDATE ts_cases SET status='closed', closed=?, closed_by=? WHERE id=?", (_now(), tech, case["id"]))
        audit("CASE_CLOSED", cur_ssh().target if cur_ssh() else "?", case["test_label"], note="case #%d on %s, was %s" % (case["id"], case["target"], case["status"]),
              tech=tech, who=cur_who())
        return jsonify(ok=True, case=None if err else ts_view(con, test, target, ts_active_case(con, test["id"], target["value"])))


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
                         "; ".join(_labels(json.loads(r["hardware"] or "[]"), "hardware")), _cell(r["feedback"]), TS_OUTCOMES.get(r["outcome"], r["outcome"]),
                         _cell(" | ".join(json.loads(r["gone"] or "[]"))), _cell(" | ".join(json.loads(r["new"] or "[]"))),
                         _cell(ts_trim(r["before_log"], 16000)), _cell(ts_trim(r["after_log"], 16000))])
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


# --------------------------------------------------------------------------- roles and the Admin page (hosted mode)
# technician: runs the buttons. lead: also edits buttons, fix steps and the list of technicians. admin: also gives
# roles, decides who may sign in, and reads audit.log. hosting.admins in config.json are always admins.
# What the Admin page changes is kept in history.db (so the daily backup has it): every save is a new version, and
# the newest one replaces groups / input_presets / troubleshooting of config.json. "server" and "hosting" can only be
# changed in config.json itself, by someone with administrator rights on this computer: whoever could change the
# server's address from a browser could collect everybody's passwords.
CONTENT_KEYS = ("groups", "input_presets", "troubleshooting")
FILE_CFG = {}             # config.json as it was read
CONTENT_VERSION = 0       # 0 = config.json, else the id in content_versions
PEOPLE = {}               # username -> role, for people added on the Admin page
LIST_ONLY = False         # only people on the list may sign in
ADMIN_LOCK = threading.RLock()


def _names(key):
    return {u.strip().lower() for u in (HOSTING or {}).get(key) or []}


def role_of(user):
    return "admin" if user in _names("admins") else PEOPLE.get(user, "technician")


def list_only():
    return LIST_ONLY or bool(_names("allowed_users"))


def may_sign_in(user):
    return not list_only() or user in _names("allowed_users") or user in _names("admins") or user in PEOPLE


def content_of(cfg):
    return {k: cfg[k] for k in CONTENT_KEYS if k in cfg}


def with_content(content):
    """config.json with these buttons, shared inputs and fix steps."""
    cfg = {k: v for k, v in FILE_CFG.items() if k not in CONTENT_KEYS}
    cfg.update(content)
    return stamp(cfg)


def stamp(cfg):
    """Button ids are positions, so a page that was opened before a change would run the wrong command. The page sends
    this stamp with every run, and the run is refused when it is not the current one."""
    cfg["_rev"] = hashlib.sha256(json.dumps(content_of(cfg), sort_keys=True).encode("ascii")).hexdigest()[:16]
    return cfg


def page_rev(cfg):
    return "%s.%s" % (cfg.get("_rev", ""), role_of(g.sess.user) if HOSTING else "")


def admin_init():
    """Load what was changed on the Admin page. Called once at start, after history_init()."""
    global FILE_CFG, CFG, CFG_ERRORS, CONTENT_VERSION, LIST_ONLY
    with _db_lock, _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS content_versions (id INTEGER PRIMARY KEY AUTOINCREMENT, saved TEXT,
            saved_by TEXT, note TEXT, changes TEXT, content TEXT)""")
        con.execute("CREATE TABLE IF NOT EXISTS people (username TEXT PRIMARY KEY, role TEXT, added TEXT, added_by TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT)")
        row = con.execute("SELECT id, content FROM content_versions ORDER BY id DESC LIMIT 1").fetchone()
        PEOPLE.clear()
        PEOPLE.update((r["username"], r["role"]) for r in con.execute("SELECT username, role FROM people"))
        LIST_ONLY = con.execute("SELECT 1 FROM settings WHERE name='list_only' AND value='1'").fetchone() is not None
    FILE_CFG, CONTENT_VERSION = CFG, 0
    if row:
        CONTENT_VERSION = row["id"]
        CFG = with_content(json.loads(row["content"]))
        CFG_ERRORS = validate_config(CFG)       # an update of the program may be stricter: say so, run nothing
        print(" Buttons: version %d from the Admin page. The buttons in config.json are not used." % row["id"])
    else:
        stamp(CFG)
    if not _names("admins") and "admin" not in PEOPLE.values():
        print(' Nobody is an admin yet: put your username in "hosting" > "admins" in config.json to get the Admin page.')


# Checks for content that comes from a browser. validate_config() then checks what it means.
_TEXT_KEYS = {"label", "name", "description", "placeholder", "hint", "pattern", "command", "id", "test_command", "log_command",
              "preset", "role", "type", "prompt", "ignore", "area"}
_LONG_TEXT = {"description", "hint", "placeholder", "command", "test_command", "log_command", "confirm", "prompt"}
_BAD_CHARS = re.compile("[\\x00-\\x08\\x0b-\\x1f\\x7f\\u2028\\u2029]")


def check_content(content):
    """Problems with the kind of values (a list where text should be, control characters, ...)."""
    if not isinstance(content, dict) or set(content) - set(CONTENT_KEYS):
        return ["Bad request."]
    errs = []

    def walk(v, key, path):
        where = " > ".join(path[-4:])
        if len(path) > 12:
            errs.append(where + ": too deep.")
        elif isinstance(v, (dict, list)):
            if key in _TEXT_KEYS:
                errs.append(where + ": must be text.")
            elif isinstance(v, dict):
                for k, x in v.items():          # the keys of input_presets are names somebody chose, not settings
                    walk(x, "" if path == ["input_presets"] else k, path + [k[:40]])
            else:
                for n, x in enumerate(v):
                    name = x.get("label") or x.get("name") if isinstance(x, dict) else None
                    walk(x, "", path + [name[:40] if isinstance(name, str) else str(n + 1)])
        elif isinstance(v, str):
            if _BAD_CHARS.search(v) or ("\n" in v and key not in _LONG_TEXT and not key.startswith("_")):
                errs.append(where + ": contains a line break or a special character that is not allowed.")
        elif key in _TEXT_KEYS:
            errs.append(where + ": must be text.")
        elif key == "timeout" and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
            errs.append(where + ": must be a number of seconds.")
    for k in content:
        walk(content[k], k, [k])
    return errs[:20]


def _content_items(content):
    """{name: settings} for everything a person would call one thing, to describe what a save changes."""
    out = {}

    def add(name, value):
        while name in out:
            name += " (2)"
        out[name] = value
    for grp in content.get("groups") or []:
        add('Group "%s"' % grp.get("name"), {k: v for k, v in grp.items() if k not in ("name", "buttons")})
        for b in grp.get("buttons") or []:
            name = "%s › %s" % (grp.get("name"), b.get("label"))
            add(name, {k: v for k, v in b.items() if k not in ("label", "actions")})
            for a in b.get("actions") or []:
                add("%s › %s" % (name, a.get("label")), {k: v for k, v in a.items() if k != "label"})
    for k, v in (content.get("input_presets") or {}).items():
        add('Shared input "%s"' % k, v)
    t = content.get("troubleshooting") or {}
    for x in t.get("tests") or []:
        add('Test "%s"' % x.get("label"), {k: v for k, v in x.items() if k != "label"})
    add("Troubleshooting settings", {k: v for k, v in t.items() if k not in ("tests", "actions", "failure_rules")})
    for x in t.get("failure_rules") or []:
        add('Failure type "%s"' % x.get("area"), {k: v for k, v in x.items() if k != "area"})
    return out


def describe_changes(old, new):
    """What a save changes, in words, for the person who saves, Saved changes and audit.log. Nothing is cut or left out:
    the end of a long command, or a setting that goes into a command, is where something could be hidden."""
    a, b, out = _content_items(old), _content_items(new), []

    def text(v):                      # a second line of a command is marked: on one line, in audit.log, it would look like part of the first
        return "\n    \u23ce ".join(v.splitlines()) if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    for k in b:
        if k not in a:
            main = "command" if b[k].get("command") else "test_command"
            out.append("Added: " + k + ("\n    " + text(b[k][main]) if b[k].get(main) else "")
                       + "".join("\n    %s: %s" % (f.replace("_", " "), text(v)) for f, v in b[k].items() if f != main and v not in ("", None)))
    out += ["Removed: " + k for k in a if k not in b]
    for k in b:
        if k in a and a[k] != b[k]:
            for f in sorted(set(a[k]) | set(b[k])):
                if a[k].get(f) != b[k].get(f):
                    out.append("Changed: %s, %s\n    was: %s\n    now: %s" % (
                        k, f.replace("_", " "), text(a[k].get(f, "(not set)")), text(b[k].get(f, "(not set)"))))
    steps = [ts_actions(x.get("troubleshooting") or {}) for x in (old, new)]
    for kind in ("software", "hardware"):
        was, now = ({x["id"]: x["label"] for x in s[kind]} for s in steps)
        out += ['Added: %s step "%s"' % (kind, now[i]) for i in now if i not in was]
        out += ['Removed: %s step "%s"' % (kind, was[i]) for i in was if i not in now]
        out += ['Renamed: %s step "%s" is now "%s"' % (kind, was[i], now[i]) for i in now if i in was and was[i] != now[i]]
        if [i for i in was if i in now] != [i for i in now if i in was]:
            out.append("Changed: the order of the %s steps" % kind)
    kinds = [k for k in a if k in b and k.startswith("Failure type")], [k for k in b if k in a and k.startswith("Failure type")]
    if kinds[0] != kinds[1]:
        out.append("Changed: the order of the failure types")
    other = ("Shared input", "Failure type")
    moved = [k for k in a if k in b and not k.startswith(other)] != [k for k in b if k in a and not k.startswith(other)]
    if moved or not out and old != new:
        out.append("Changed: the order of the buttons" if moved else "Changed: small details")
    return out


def save_content(content, base, note, user, dry=False):
    """Make `content` the new version. dry = only say what would change. Returns (http status, answer)."""
    global CFG, CFG_ERRORS, CONTENT_VERSION
    with ADMIN_LOCK:
        if base != CONTENT_VERSION:
            return 409, {"error": "Someone else saved a change in the meantime (version %d). Load the newest version and make your "
                                  "change again, so theirs is not lost." % CONTENT_VERSION, "state": "changed"}
        changes = []
        try:
            json.dumps(content, ensure_ascii=False, allow_nan=False).encode("utf-8")
            errs = check_content(content)
            if not errs:
                cfg = with_content(content)
                errs = validate_config(cfg) + plain_values(cfg)
            if not errs:                 # everything that is built from it for the browser has to work
                changes = describe_changes(content_of(CFG), content)
                json.dumps(public_config(cfg, [], "technician"))
                json.dumps(ts_actions(content.get("troubleshooting") or {}))
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as e:
            print("admin: refused content:", repr(e)[:300])
            errs = ["Something in it has the wrong form, so nothing was saved."]
        if errs:
            return 400, {"error": "\n".join("• " + e for e in errs[:12]), "errors": errs}
        if not changes:
            return 400, {"error": "Nothing was changed."}
        if dry:
            return 200, {"changes": changes}
        with _db_lock, _db() as con:
            vid = con.execute("INSERT INTO content_versions (saved, saved_by, note, changes, content) VALUES (?,?,?,?,?)",
                              (_now(), user, note, json.dumps(changes), json.dumps(content))).lastrowid
        CFG, CFG_ERRORS, CONTENT_VERSION = cfg, [], vid
    audit("ADMIN_BUTTONS", "-", note="version %d%s: %s" % (vid, " (%s)" % note if note else "",
                                                           "; ".join(re.sub(r"\s+", " ", c) for c in changes)), tech=user, who=cur_who())
    return 200, {"version": vid, "changes": changes}


def needs_role(role):
    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            if not HOSTING:
                return jsonify(error="The Admin page is only there in hosted mode."), 404
            if ROLES.index(role_of(g.sess.user)) < ROLES.index(role):
                audit("DENIED", "-", note=request.path, tech=g.sess.user, who=cur_who())
                return jsonify(error="Only %s can do this." % ("an admin" if role == "admin" else "a lead or an admin")), 403
            return fn(*a, **k)
        return inner
    return deco


def _body():
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


def _note(b):
    return re.sub(r"\s+", " ", CTRL_RE.sub(" ", str(b.get("note") or ""))).encode("utf-8", "replace").decode("utf-8").strip()[:300]


@app.get("/api/admin/content")
@needs_role("lead")
def api_admin_content():
    with ADMIN_LOCK:
        return jsonify(version=CONTENT_VERSION, content=content_of(CFG), errors=CFG_ERRORS)


@app.post("/api/admin/content")
@needs_role("lead")
def api_admin_save():
    b = _body()
    code, answer = save_content(b.get("content"), b.get("base"), _note(b), g.sess.user, dry=b.get("dry") is True)
    return jsonify(answer), code


@app.get("/api/admin/versions")
@needs_role("lead")
def api_admin_versions():
    with _db_lock, _db() as con:
        rows = [dict(r, changes=json.loads(r["changes"])) for r in
                con.execute("SELECT id, saved, saved_by, note, changes FROM content_versions ORDER BY id DESC LIMIT 200")]
    return jsonify(versions=rows, current=CONTENT_VERSION)


@app.post("/api/admin/restore")
@needs_role("lead")
def api_admin_restore():
    b = _body()
    vid = b.get("version")
    if vid == 0:
        content = content_of(FILE_CFG)
    else:
        with _db_lock, _db() as con:
            row = con.execute("SELECT content FROM content_versions WHERE id=?", (vid,)).fetchone() if isinstance(vid, int) else None
        if not row:
            return jsonify(error="That version does not exist."), 404
        content = json.loads(row["content"])
    code, answer = save_content(content, b.get("base"), "went back to " + ("version %d" % vid if vid else "the buttons in config.json"),
                                g.sess.user, dry=b.get("dry") is True)
    if code == 400 and not answer.get("errors"):
        answer["error"] = "That version is the same as what is used now."
    return jsonify(answer), code


@app.get("/api/admin/people")
@needs_role("lead")
def api_admin_people():
    with SESS_LOCK:
        live = [(s.user, s.who) for s in SESSIONS.values()]
    with _db_lock, _db() as con:
        rows = {r["username"]: dict(r) for r in con.execute("SELECT * FROM people")}
    fixed, out = _names("admins") | _names("allowed_users"), []
    for u in sorted(fixed | set(rows) | {u for u, _ in live}):
        r = rows.get(u, {})
        out.append({"username": u, "role": role_of(u), "listed": u in fixed or u in rows, "in_file": u in fixed,
                    "locked": u in _names("admins"), "removable": u in rows and u not in _names("admins"),
                    "added": r.get("added", ""), "added_by": r.get("added_by", ""), "signed_in": sorted(w for x, w in live if x == u)})
    return jsonify(people=out, list_only=list_only(), list_in_file=bool(_names("allowed_users")), user=g.sess.user)


def _end_unlisted():
    with SESS_LOCK:
        gone = [s for s in SESSIONS.values() if not may_sign_in(s.user)]
    for s in gone:
        end_session(s, "not on the user list")


@app.post("/api/admin/people")
@needs_role("lead")
def api_admin_people_set():
    """{"username", "role"}: add someone or change their role. role null = take them off the list."""
    b, me = _body(), g.sess.user
    user, role = b.get("username"), b.get("role")
    user = user.strip().lower() if isinstance(user, str) else ""
    if not USER_RE.match(user):
        return jsonify(error="Type the username they sign in with, without spaces."), 400
    if "role" not in b or role is not None and role not in ROLES:
        return jsonify(error="Unknown role."), 400
    with ADMIN_LOCK:
        if user in _names("admins"):
            return jsonify(error="%s is an admin in config.json. That can only be changed there." % user), 409
        now = PEOPLE.get(user)
        if role_of(me) != "admin" and (role not in (None, "technician") or now not in (None, "technician")):
            return jsonify(error="Only an admin can add, change or remove leads and admins."), 403
        if role is None and now is None:
            return jsonify(error="%s is not on this list%s." % (user, " (config.json allows them)" if user in _names("allowed_users") else "")), 409
        with _db_lock, _db() as con:
            if role is None:
                con.execute("DELETE FROM people WHERE username=?", (user,))
            elif now is None:
                con.execute("INSERT INTO people VALUES (?,?,?,?)", (user, role, _now(), me))
            else:
                con.execute("UPDATE people SET role=? WHERE username=?", (role, user))
        if role is None:
            del PEOPLE[user]
        else:
            PEOPLE[user] = role
    audit("ADMIN_PEOPLE", "-", note="%s: %s -> %s" % (user, now or "not on the list", role or "removed"), tech=me, who=cur_who())
    _end_unlisted()
    return jsonify(ok=True)


@app.post("/api/admin/access")
@needs_role("admin")
def api_admin_access():
    """{"list_only": true} = only people on the list may sign in, false = everyone with a login on the server."""
    global LIST_ONLY
    want = _body().get("list_only")
    if not isinstance(want, bool):
        return jsonify(error="Bad request"), 400
    if _names("allowed_users") and not want:
        return jsonify(error="config.json has a user list (hosting.allowed_users). Empty it there first."), 409
    with ADMIN_LOCK:
        with _db_lock, _db() as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES ('list_only', ?)", ("1" if want else "0",))
        LIST_ONLY = want
    audit("ADMIN_ACCESS", "-", note="sign-in for " + ("people on the list only" if want else "everyone with a login"), tech=g.sess.user, who=cur_who())
    _end_unlisted()
    return jsonify(ok=True)


@app.post("/api/admin/signout")
@needs_role("admin")
def api_admin_signout():
    user = _body().get("username")
    with SESS_LOCK:
        theirs = [s for s in SESSIONS.values() if s.user == user and s is not g.sess]
    for s in theirs:
        end_session(s, "signed out by " + g.sess.user)
    return jsonify(ok=True, count=len(theirs))


@app.get("/api/admin/audit")
@needs_role("admin")
def api_admin_audit():
    """The newest lines of audit.log, newest first."""
    q, keep, lines, cut = (request.args.get("q") or "").strip().lower()[:100], 5_000_000, [], 0
    try:
        with open(AUDIT_PATH, "rb") as f:
            f.seek(0, os.SEEK_END)
            cut = max(0, f.tell() - keep)
            f.seek(cut)
            lines = f.read().decode("utf-8", "replace").split("\n")[1 if cut else 0:]
    except OSError:
        pass
    hits = [x for x in reversed(lines) if x and q in x.lower()]
    return jsonify(lines=hits[:500], total=len(hits), older=cut > 0)


# --------------------------------------------------------------------------- hosted mode: HTTPS server and setup commands
class _HttpsHandler(WSGIRequestHandler):
    timeout = 60                      # an idle browser connection is closed after this many seconds

    def log_request(self, *a, **k):   # every open page polls every 3 s; audit.log has what matters
        pass


class _HttpsServer(ThreadedWSGIServer):
    """Werkzeug's threaded server, made safe for a network with careless or hostile clients: the TLS handshake runs in
    the connection's own thread, one address can't take all connections, and a request has to arrive in time."""
    MAX_CONNECTIONS, MAX_PER_IP, REQUEST_SECONDS = 400, 40, 15
    allow_reuse_address = os.name != "nt"     # on Windows it would let two programs share the port

    def __init__(self, host, port, wsgi_app, ctx):
        self.wsgi = wsgi_app
        super().__init__(host, port, self._whole_request, _HttpsHandler)
        self.ssl_context = ctx                # only tells Werkzeug that the scheme is https
        self.con_lock, self.per_ip, self.total, self.waiting = threading.Lock(), {}, 0, {}
        threading.Thread(target=self._hurry, daemon=True).start()

    def _hurry(self):
        """Hang up on clients that connected but have not sent a complete request in time."""
        while True:
            time.sleep(1)
            with self.con_lock:
                for sock, since in list(self.waiting.items()):
                    if time.time() - since > self.REQUEST_SECONDS:
                        del self.waiting[sock]
                        try:
                            socket.socket.shutdown(sock, socket.SHUT_RDWR)      # wakes up the thread that is reading
                        except OSError:
                            pass

    def _whole_request(self, environ, start_response):
        """Read the body here, while the clock is running. Then the app may take as long as it needs."""
        size = environ.get("CONTENT_LENGTH") or "0"
        if environ.get("HTTP_TRANSFER_ENCODING") or not size.isdigit() or int(size) > app.config["MAX_CONTENT_LENGTH"]:
            start_response("413 Request too large", [("Content-Type", "text/plain"), ("Content-Length", "0")])
            return [b""]
        environ["wsgi.input"] = io.BytesIO(environ["wsgi.input"].read(int(size)) if int(size) else b"")
        with self.con_lock:
            self.waiting.pop(environ.get("werkzeug.socket"), None)
        return self.wsgi(environ, start_response)

    def _count(self, ip, step):
        with self.con_lock:
            n = self.per_ip.get(ip, 0)
            if step > 0 and (self.total >= self.MAX_CONNECTIONS or n >= self.MAX_PER_IP):
                return False
            self.total += step
            self.per_ip[ip] = n + step
            if not self.per_ip[ip]:
                del self.per_ip[ip]
            return True

    def process_request(self, request, client_address):
        if not self._count(client_address[0], 1):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._count(client_address[0], -1)
            raise

    def process_request_thread(self, request, client_address):
        tls = None
        try:
            try:
                request.settimeout(10)
                tls = self.ssl_context.wrap_socket(request, server_side=True, do_handshake_on_connect=False)
                with self.con_lock:
                    self.waiting[tls] = time.time()
                tls.do_handshake()
            except (OSError, ValueError):     # not HTTPS, gave up, or does not trust the certificate
                self.shutdown_request(tls or request)
                return
            super().process_request_thread(tls, client_address)
        finally:
            with self.con_lock:
                self.waiting.pop(tls, None)
            self._count(client_address[0], -1)


def tls_context(h):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(in_base(h["cert_file"]), in_base(h["key_file"]))
    return ctx


def _write_pem(h, cert_pem, key_pem):
    for path, data in ((in_base(h["key_file"]), key_pem), (in_base(h["cert_file"]), cert_pem)):
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(data)
        print("Wrote", path)


CERT_DAYS = 730          # how long a certificate made by --make-cert lasts
CERT_WARN_DAYS = 30      # warn this many days before the certificate in use runs out


def cert_days_left(h):
    """Whole days until the certificate in cert_file runs out (negative = already ran out)."""
    from cryptography import x509
    with open(in_base(h["cert_file"]), "rb") as f:
        cert = x509.load_pem_x509_certificate(f.read())
    end = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    return (end - datetime.datetime.now(datetime.timezone.utc)).days, end


def cert_thumbprint(h):
    """The SHA-1 thumbprint Windows shows when a technician installs the certificate (TRUST_CERTIFICATE.txt)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    with open(in_base(h["cert_file"]), "rb") as f:
        fp = x509.load_pem_x509_certificate(f.read()).fingerprint(hashes.SHA1()).hex().upper()
    return " ".join(fp[i:i + 4] for i in range(0, len(fp), 4))


def cert_check(h):
    """Runs at start and once a day: a certificate that runs out stops every browser from opening the site."""
    if not h:
        return None
    left, end = cert_days_left(h)
    if left > CERT_WARN_DAYS:
        return left
    when = end.strftime("%Y-%m-%d")
    if left < 0:
        msg = "The HTTPS certificate ran out on %s. Browsers will refuse the site until it is replaced." % when
    else:
        msg = "The HTTPS certificate runs out on %s (in %d days). Replace it before then." % (when, left)
    print("\nWARNING: " + msg + " See CERTIFICATE in SERVER_SETUP.txt.")
    audit("CERT_EXPIRING", "-", note=msg)
    return left


def make_cert(h):
    """Self-signed certificate for a pilot. Browsers show a warning until it is trusted on each PC
    (TRUST_CERTIFICATE.txt) or IT's certificate replaces it."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    for k in ("cert_file", "key_file"):
        if os.path.exists(in_base(h[k])):
            print("%s already exists. Move it away first if you really want a new one." % in_base(h[k]))
            return 1
    names = []
    for n in h["hostnames"]:
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            names.append(x509.DNSName(n))
    key = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, h["hostnames"][0][:64])])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=CERT_DAYS))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True).sign(key, hashes.SHA256()))
    _write_pem(h, cert.public_bytes(serialization.Encoding.PEM),
               key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    print("Self-signed certificate made, valid %d days (until %s)." % (CERT_DAYS, (now + datetime.timedelta(days=CERT_DAYS)).strftime("%Y-%m-%d")))
    print("Browsers warn about it until it is trusted on each PC: see TRUST_CERTIFICATE.txt.")
    print("Names it covers (technicians must type one of these): " + ", ".join(h["hostnames"]))
    print("Thumbprint (give it to technicians with the certificate): " + cert_thumbprint(h))
    return 0


def import_pfx(h, path):
    """Turn the .pfx file that Windows certificate tools export into the two files the app reads."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12
    with open(path, "rb") as f:
        data = f.read()
    pw = getpass.getpass("Password of the .pfx file: ")
    try:
        key, cert, chain = pkcs12.load_key_and_certificates(data, pw.encode("utf-8") if pw else None)
    except ValueError as e:
        print("Could not open the .pfx (wrong password?):", e)
        return 1
    if not key or not cert:
        print("That .pfx has no private key in it. Export it again with the private key.")
        return 1
    pem = serialization.Encoding.PEM
    _write_pem(h, b"".join(c.public_bytes(pem) for c in [cert] + list(chain or [])),
               key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return 0


def trust_servers(cfg):
    """Admin step: log in once and confirm the identity (host key) of the gateway and the server.
    Hosted mode refuses servers that were not confirmed here, so no password goes to an impostor."""
    print("\nLog in once to confirm the identity of every server on the route.")
    print("Compare each fingerprint with the one IT gives you.\n")
    user = input("Username: ").strip()
    password = getpass.getpass("Password: ")
    gws = []
    for x in own_password_gateways(cfg):
        u = input("Username for gateway %s (Enter = same): " % x["host"]).strip()
        gws.append((u, getpass.getpass("Password for gateway %s: " % x["host"])))
    ssh = personal_ssh(cfg, user, password, gws)
    ssh.confirm_keys = True
    good = ssh.connect()
    print("\n" + ssh.message)
    ssh.shutdown()
    return 0 if good else 1


def serve_hosted(h):
    try:
        ctx = tls_context(h)
    except (OSError, ssl.SSLError) as e:
        print("\nCould not load the HTTPS certificate (%s, %s): %s" % (h["cert_file"], h["key_file"], e))
        print("Hosted mode only runs over HTTPS. Use --import-pfx FILE, or --make-cert for a pilot.")
        return 1
    try:
        srv = _HttpsServer(h["bind"], h["port"], app, ctx)
    except (OSError, SystemExit) as e:
        print("\nCould not listen on port %s. Is another program (IIS?) using it? %s" % (h["port"], e))
        return 1
    try:
        left, end = cert_days_left(h)
        print("\n HTTPS certificate: valid until %s (%d days left), thumbprint %s" % (end.strftime("%Y-%m-%d"), left, cert_thumbprint(h)))
    except Exception as e:         # it loaded for HTTPS above, so this is only the date check
        print("\n Could not read the certificate's end date:", e)
    if not os.path.exists(KNOWN_HOSTS):
        print("\nWARNING: no server has been confirmed yet, so nobody can sign in. Run --trust first.")
    threading.Thread(target=_reaper, daemon=True).start()
    print("\n Hosted mode: https://%s%s/" % (h["hostnames"][0], "" if h["port"] == 443 else ":%s" % h["port"]))
    audit("STARTED", "-", note="hosted mode, version " + APP_VERSION)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


# --------------------------------------------------------------------------- main
def main(argv):
    global CFG, CFG_ERRORS, SSH, CONFIG_PATH, HOSTING, AUDIT_PATH, KNOWN_HOSTS, HISTORY_DB
    if "--config" in argv:
        CONFIG_PATH = os.path.abspath(argv[argv.index("--config") + 1])
    CFG, CFG_ERRORS = load_config(CONFIG_PATH)
    h = hosting_cfg(CFG)
    if "--service" in argv and not h:
        os.makedirs(in_base("data"), exist_ok=True)
        with open(os.path.join(in_base("data"), "server.log"), "a", encoding="utf-8") as f:
            f.write("\n%s\nServer Console did not start: %s\n" % (_now(), " ".join(CFG_ERRORS + (['config.json has no "hosting" section.'] if CFG else []))))
        return 2
    if h and isinstance(h["data_dir"], str):                 # everything the hosted app writes is in one folder
        data = in_base(h["data_dir"])
        if "--check" not in argv:
            os.makedirs(data, exist_ok=True)
        AUDIT_PATH, KNOWN_HOSTS, HISTORY_DB = (os.path.join(data, n) for n in ("audit.log", "known_hosts", "history.db"))
        if "--service" in argv:                              # there is no window to print to
            sys.stdout = sys.stderr = open(os.path.join(data, "server.log"), "a", encoding="utf-8", buffering=1)
            logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
            logging.getLogger("paramiko").setLevel(logging.CRITICAL)
            print("\n" + _now())
    print("=" * 64)
    print(" Server Console %s" % APP_VERSION)
    print(" Config: %s" % CONFIG_PATH)
    print("=" * 64)
    if CFG_ERRORS:
        print("\nconfig.json has problems:")
        for e in CFG_ERRORS:
            print("  - " + e)
        print("Hosted mode does not start until config.json is fixed." if h else "The app will still open and show these errors.\n")
    for note in plain_values(CFG) if not CFG_ERRORS else []:
        print("  Note: " + note)
    if "--check-logs" in argv:
        if argv[-1] == "--check-logs":
            print("Usage: --check-logs FOLDER [--details]")
            return 2
        return check_logs(argv[argv.index("--check-logs") + 1], "--details" in argv)
    if "--check" in argv:
        print("OK" if not CFG_ERRORS else "Config has errors.")
        return 0 if not CFG_ERRORS else 2
    if h:
        if CFG_ERRORS:
            return 2
        if "--make-cert" in argv:
            return make_cert(h)
        if "--import-pfx" in argv:
            if argv[-1] == "--import-pfx":
                print("Usage: --import-pfx FILE.pfx")
                return 2
            return import_pfx(h, argv[argv.index("--import-pfx") + 1])
        if "--trust" in argv:
            return trust_servers(CFG)
        HOSTING = h
    history_init(app_number("history_days", 365))
    print(" History: %s" % HISTORY_DB)
    ts_init()
    if HOSTING:
        admin_init()
        return serve_hosted(h)
    server = CFG.get("server") if isinstance(CFG, dict) else None
    if isinstance(server, dict) and server.get("host") and server.get("username"):
        SSH = SSHManager(server)
        threading.Thread(target=SSH.connect, daemon=True).start()
        threading.Thread(target=SSH.watchdog, daemon=True).start()

    app_cfg = CFG.get("app", {}) if isinstance(CFG, dict) else {}
    want = app_number("port", 5000) or 5000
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
