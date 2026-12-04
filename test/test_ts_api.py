import json, re, urllib.request, sys
B = "http://127.0.0.1:5077"
tok = re.search(r'TOKEN = "([^"]+)"', urllib.request.urlopen(B + "/").read().decode()).group(1)
ok_all = []
def check(n, c, info=""):
    ok_all.append(bool(c)); print(("PASS " if c else "FAIL ") + n + ("  -- " + str(info)[:200] if info else ""))
def req(path, body=None):
    r = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(), headers={"X-Token": tok, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=60) as f: return f.status, f.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()
def test(target, tech="Sam"):
    s, t = req("/api/trouble/test", {"test": "rack-test", "target": target, "technician": tech})
    if s != 200: return s, json.loads(t), ""
    out, tr = t.split("\x1e"); return s, json.loads(tr), out
def step(target, i, tech="Sam"):
    s, t = req("/api/trouble/step", {"test": "rack-test", "target": target, "step": i, "technician": tech}); return s, json.loads(t)
def steps_all(target, case):
    for i in range(len(case["steps"])):
        s, r = step(target, i); assert s == 200 and (r.get("ok")), (s, r)
        case = r["case"]
    return case

s, r = req("/api/trouble/config"); cfg = json.loads(r)
check("Config exposes test + 3 attempts", cfg["tests"][0]["id"] == "rack-test" and len(cfg["attempts"]) == 3, cfg["attempts"])
s, r, out = test("rack01"); check("Passing unit: no case opened", r.get("passed") is True and r["case"]["status"] == "none", out[-80:])
s, r, out = test("rack03"); c = r["case"]
check("Failing test opens case at attempt 1 and shows failure log", c["status"] == "open" and c["attempt"] == 1 and "failure log" in out, c["attempt_name"])
s, r, _ = test("rack03"); check("Re-test is locked until steps are done", s == 409 and "Finish every step" in r["error"], r)
s, r = step("rack03", 1); check("Steps must be done in order", s == 409 and "in order" in r["error"], r)
s, r = step("rack03", 0); check("Step 1 marked done", s == 200 and r["case"]["steps"][0]["done"])
s, r = step("rack03", 1); s, r = step("rack03", 2)
check("Verify step runs a real check (ping rack03-bmc)", r.get("ok") and r["case"]["can_test"], r.get("output", "")[:80])
s, r, out = test("rack03"); c = r["case"]; check("Still failing -> attempt 2 (Reseat)", c["attempt"] == 2 and "Reseat" in c["attempt_name"], c["attempt_name"])
steps_all("rack03", c)
open("/exports/rack03/results/summary.txt", "w").write("result: PASS\n")
s, r, out = test("rack03"); check("Passing after attempt 2 closes case as fixed", r["passed"] and r["case"]["status"] == "none" and r["case"]["last"]["status"] == "fixed", out[-90:])
# escalate
for a in range(1, 4):
    s, r, out = test("rack05"); c = r["case"]
    if a < 3 or c["status"] == "open": pass
    if c["status"] == "open":
        check("rack05 attempt %d" % c["attempt"], c["attempt"] == a, c["attempt_name"])
        if a == 3: check("Attempt 3 uses default part (empty failure map)", c["part"] is None and "server" in c["steps"][0]["text"], c["steps"][0]["text"])
        steps_all("rack05", c)
s, r, out = test("rack05"); c = r["case"]
check("Failing after attempt 3 escalates to engineer", c["status"] == "escalated" and "call an engineer" in out, out[-120:])
s, r, _ = test("rack05"); check("Escalated case keeps the test locked", s == 409 and "engineer" in r["error"], r)
s, r = step("rack05", 0); check("No steps on escalated case", s == 409)
s, r = req("/api/trouble/close", {"test": "rack-test", "target": "rack05", "technician": "Alaa"}); check("Engineer closes case", s == 200 and json.loads(r)["case"]["status"] == "none")
# verify failure on unreachable unit
open("/exports/rack08/results/summary.txt", "w").write("result: FAIL\n")
s, r, out = test("rack08"); step("rack08", 0); step("rack08", 1); s, r = step("rack08", 2)
check("Verify fails when unit is offline; test stays locked", r.get("ok") is False and not r["case"]["can_test"] and r["case"]["steps"][2]["failed"], r.get("output", "")[:80])
s, r = req("/api/trouble/step", {"test": "rack-test", "target": "rack01; id", "step": 0, "technician": "Sam"}); check("Unknown unit refused", s == 400)
s, r = req("/api/trouble/test", {"test": "rack-test", "target": "rack01", "technician": "Eve"}); check("Unknown technician refused", s == 400)
s, r = req("/api/trouble/cases"); cs = json.loads(r)["cases"]; check("Cases list", len(cs) == 3, [(x["id"], x["target"], x["status"]) for x in cs])
s, r = req("/api/trouble/events.csv?token=" + tok); check("Case log CSV has every step", r.count("step_done") >= 10 and "escalated" in r and "verify_pass" in r, len(r))
s, r = req("/api/history?button=Troubleshoot%3A%20Rack%20hardware%20test"); h = json.loads(r); check("Test runs also in History", h["total"] >= 8, h["total"])
print(sum(ok_all), "/", len(ok_all)); sys.exit(0 if all(ok_all) else 1)
