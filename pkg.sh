#!/bin/bash
# Builds the release zips in pkg/. Usage: ./pkg.sh [version]      (PYTHON=... to use another Python than python3)
# out/ is also where people try the app, so it can hold their history, logs, logins and the HTTPS private key.
# Only the files listed here are packed; nothing in out/ is deleted.
set -eo pipefail
V=${1:-v3.4}
PY=${PYTHON:-python3}
COMMON=(server_console.py config.json run.bat requirements.txt ACTIONS.md jumphost/sctl jumphost/sctl.env.example)
APP_FILES=("${COMMON[@]}" README.txt build.bat ServerConsole_TestLab.html)
SERVER_FILES=("${COMMON[@]}" SERVER_SETUP.txt install_server.ps1 TRUST_CERTIFICATE.txt)

die() { echo "ERROR: $*" >&2; exit 1; }

stage() {      # stage FROM TO FILE...   copies just these files, and says what stayed behind
  local from=$1 to=$2 f; shift 2
  for f in "$@"; do
    [ -f "$from/$f" ] || die "$from/$f is missing"
    mkdir -p "$(dirname "$to/$f")" && cp "$from/$f" "$to/$f"
  done
  for f in "$from"/* "$from"/.[!.]* "$from"/jumphost/*; do
    case ${f##*/} in python|wheels|__pycache__) continue;; esac
    if [ -e "$f" ] && [ ! -e "$to/${f#"$from"/}" ]; then echo "not packed: $f"; fi
  done
}

pack() {       # pack ZIP FOLDER   zips pkg/FOLDER, then looks inside the zip for anything private
  "$PY" - "$1" "$2" <<'EOF'
import fnmatch, json, os, sys, zipfile
out, folder = sys.argv[1:]
PRIVATE = ["*.db", "*.db-*", "*.log", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "known_hosts*", "data", "demo_data", "_keep", "*.env"]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for d, dirs, files in os.walk(folder):
        dirs.sort()
        for f in sorted(files):
            z.write(os.path.join(d, f))
def secrets(x):       # logins filled in in config.json
    if isinstance(x, dict):
        return [k for k, v in x.items() if k.lower().endswith(("password", "passphrase")) and isinstance(v, str) and v] + [s for v in x.values() for s in secrets(v)]
    return [s for v in x for s in secrets(v)] if isinstance(x, list) else []
bad = []
with zipfile.ZipFile(out) as z:
    for n in z.namelist():
        parts = n.lower().split("/")[1:]
        if parts[0] == "python":
            continue
        if any(fnmatch.fnmatchcase(p, pat) for p in parts for pat in PRIVATE):
            bad.append(n)
        if parts == ["config.json"]:
            bad += ["%s (%s is filled in)" % (n, k) for k in secrets(json.loads(z.read(n).decode("utf-8-sig")))]
if bad:
    os.remove(out)
    sys.exit("ERROR: private files in the release, %s was NOT made:\n  %s" % (out, "\n  ".join(bad)))
EOF
}

cd "$(dirname "$0")"
"$PY" gen.py >/dev/null
for f in src/server/*; do      # a new file for the hosted package must be added to the list above, not silently left out
  case " ${SERVER_FILES[*]} hosting.json " in *" ${f##*/} "*) ;; *) die "$f is not in SERVER_FILES in pkg.sh";; esac
done
rm -rf pkg && mkdir -p pkg
stage out/ServerConsole_Builder pkg/ServerConsole "${APP_FILES[@]}"
stage out/ServerConsole_Server pkg/ServerConsole_Server "${SERVER_FILES[@]}"
if [ -d out/ServerConsole_Builder/python ]; then
  cp -r out/ServerConsole_Builder/python pkg/ServerConsole/
  find pkg/ServerConsole/python -name __pycache__ -prune -exec rm -rf {} +
  cp -r pkg/ServerConsole/python pkg/ServerConsole_Server/
else
  echo "WARNING: out/ServerConsole_Builder/python is missing, the zips will have no bundled Python" >&2
fi
cd pkg
pack ServerConsole_$V.zip ServerConsole
pack ServerConsole_Server_$V.zip ServerConsole_Server
if [ -d ../out/ServerConsole_Builder/wheels ]; then mkdir -p kit && cp -r ../out/ServerConsole_Builder/wheels kit/ && (cd kit && pack ../ServerConsole_BuildKit.zip wheels); fi
cp ../out/ServerConsole_TestLab.html ServerConsole_TestLab_$V.html
ls -la *.zip *.html
# Outputs are left in pkg/ (zip, build kit, Test Lab html).
