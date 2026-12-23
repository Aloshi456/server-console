"""Helper of test/test_log_parity.js: reads logs as JSON on stdin and prints what the Python side (src/server_console_tmpl.py)
makes of each, so the JS copy of the log reader in ui_core.html can be compared with it. Not a test by itself.
    {"cfg": <troubleshooting config or null = src/config.json>, "logs": [{"log", "keep"}], "pairs": [{"passed", "before", "after"}]}"""
import importlib.util, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.argv = ["x"]
spec = importlib.util.spec_from_file_location("sc_parity", os.path.join(ROOT, "src", "server_console_tmpl.py"))
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)
req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
base = json.load(open(os.path.join(ROOT, "src", "config.json"), encoding="utf-8"))
out = []
for run in req["runs"]:
    sc.CFG = dict(base, troubleshooting=run["cfg"]) if run.get("cfg") is not None else base
    res = {"logs": [], "pairs": []}
    for x in run["logs"]:
        try:
            rep = sc.ts_report(x["log"])
            r = {"report": rep, "trim": sc.ts_trim(x["log"], x["keep"]) if x.get("keep") else sc.ts_trim(x["log"]),
                 "signature": sc.ts_signature(x["log"])}
        except Exception as e:       # reported as a mismatch by the JS side
            r = {"crash": "%s: %s" % (type(e).__name__, e)}
        res["logs"].append(r)
    for p in run["pairs"]:
        outcome, ch = sc.ts_classify(p["passed"], p["before"], p["after"])
        res["pairs"].append({"outcome": outcome, "gone": ch["gone"], "new": ch["new"]})
    out.append(res)
sys.stdout.write(json.dumps(out))
