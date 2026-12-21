"""pkg.sh must pack the app and never what people left behind in out/ (they run the app from there).
Runs the real gen.py + pkg.sh in a temporary copy of the repo, with fake private files planted in out/."""
import os, shutil, subprocess, sys, tempfile, zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
n = 0


def check(name, ok, info=""):
    global n
    if not ok:
        print("FAIL", name, info)
        sys.exit(1)
    print("ok  ", name)
    n += 1


def find_bash():      # on Windows a plain "bash" can be WSL's, which has other paths
    git = shutil.which("git") or ""
    up = os.path.dirname(os.path.dirname(git))
    for p in [r"C:\Program Files\Git\bin\bash.exe", up + r"\bin\bash.exe", os.path.dirname(up) + r"\bin\bash.exe"] if os.name == "nt" else []:
        if os.path.exists(p):
            return p
    return shutil.which("bash")


def put(path, text="private"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def files_in(folder):
    return {os.path.relpath(os.path.join(d, f), folder).replace(os.sep, "/") for d, _, fs in os.walk(folder) for f in fs}


def pkg(repo, *args):
    r = subprocess.run([BASH, "pkg.sh", *args], cwd=repo, env=dict(os.environ, PYTHON=sys.executable.replace("\\", "/")),
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=50)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def names(repo, zip_name, top):
    with zipfile.ZipFile(os.path.join(repo, "pkg", zip_name)) as z:
        assert z.testzip() is None
        return {x[len(top) + 1:] for x in z.namelist() if x.startswith(top + "/")}, len(z.namelist())


BASH = find_bash()
if not BASH:
    print("FAIL no bash found")
    sys.exit(1)
tmp = tempfile.mkdtemp(prefix="sc pkg ")
try:
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    for f in ("gen.py", "pkg.sh"):
        shutil.copy(os.path.join(REPO, f), repo)
    shutil.copytree(os.path.join(REPO, "src"), os.path.join(repo, "src"), ignore=shutil.ignore_patterns("__pycache__"))
    # what gen.py makes in an empty folder is exactly what belongs in the release
    subprocess.run([sys.executable, "gen.py"], cwd=repo, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=50)
    B, S = (os.path.join(repo, "out", d) for d in ("ServerConsole_Builder", "ServerConsole_Server"))
    want_b, want_s = files_in(B), files_in(S)

    private = ["history.db", "history.db-wal", "history.db-shm", "history_backup.db", "audit.log", "known_hosts", "cert.pem", "key.pem", "web.key",
               "web.pfx", ".env", "jumphost/sctl.env", "data/history.db", "data/known_hosts", "data/notes.txt", "demo_data/x.txt",
               "dist/ServerConsole/history.db", "config.local.json", "my notes.txt", "__pycache__/server_console.pyc"]
    for d in (B, S):
        for f in private:
            put(d + "/" + f)
    for f in ("python.exe", "Lib/site-packages/certifi/cacert.pem", "Lib/__pycache__/x.pyc"):
        put(B + "/python/" + f, "runtime")
    put(B + "/wheels/flask-3-py3-none-any.whl", "wheel")
    py = {"python/python.exe", "python/Lib/site-packages/certifi/cacert.pem"}
    before = files_in(repo + "/out")

    rc, out = pkg(repo, "vT")
    check("pkg.sh succeeds with private files in out/", rc == 0, out)
    for zip_name, top, want in (("ServerConsole_vT.zip", "ServerConsole", want_b), ("ServerConsole_Server_vT.zip", "ServerConsole_Server", want_s)):
        got, total = names(repo, zip_name, top)
        check(zip_name + ": everything gen.py makes, the bundled Python, nothing else", got == want | py and total == len(got), sorted(got ^ (want | py)))
        check(zip_name + ": no private file", not got & set(private))
        check(top + " staging folder is the same", files_in(repo + "/pkg/" + top) == got)
    check("build kit has the wheels", names(repo, "ServerConsole_BuildKit.zip", "wheels")[0] == {"flask-3-py3-none-any.whl"})
    check("Test Lab page is copied", os.path.exists(repo + "/pkg/ServerConsole_TestLab_vT.html"))
    check("nothing was deleted from out/", files_in(repo + "/out") == before, before - files_in(repo + "/out"))
    check("files left out are named", "not packed: out/ServerConsole_Server/key.pem" in out and "not packed: out/ServerConsole_Builder/history.db" in out, out)

    # the look inside the finished zip: something private gets in although only listed files are copied
    put(B + "/wheels/key.pem")
    rc, out = pkg(repo, "vT")
    check("private file in the zip stops the build", rc != 0 and "wheels/key.pem" in out and not os.path.exists(repo + "/pkg/ServerConsole_BuildKit.zip"), out)
    os.remove(B + "/wheels/key.pem")
    with open(repo + "/src/config.json", encoding="utf-8") as f:
        cfg = f.read()
    check("config.json has an empty password to test with", cfg.count('"password": ""') >= 1)
    put(repo + "/src/config.json", cfg.replace('"password": ""', '"password": "s3cret!"', 1))
    rc, out = pkg(repo, "vT")
    check("a password in config.json stops the build, and is not printed", rc != 0 and "password is filled in" in out and "s3cret!" not in out
          and not os.path.exists(repo + "/pkg/ServerConsole_vT.zip"), out)
    put(repo + "/src/config.json", cfg)
    put(repo + "/src/server/NEW_FILE.txt", "new")
    rc, out = pkg(repo, "vT")
    check("a new file in src/server that pkg.sh does not list stops the build", rc != 0 and "NEW_FILE.txt" in out, out)
    os.remove(repo + "/src/server/NEW_FILE.txt")
    shutil.rmtree(B + "/python")
    rc, out = pkg(repo, "vT")
    check("a missing bundled Python gives a warning", rc == 0 and "WARNING" in out, out)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("packaging checks passed: %d" % n)
