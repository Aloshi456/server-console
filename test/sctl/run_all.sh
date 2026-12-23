#!/usr/bin/env bash
# Tests src/jumphost/sctl against stub tools (ipmitool, ssh, ping...) and a mock Redfish BMC.
# Needs bash, python3 and openssl (on Windows: Git Bash, whose perl stands in for setsid and flock). Usage:  bash test/sctl/run_all.sh
set -e
H="$(cd "$(dirname "$0")" && pwd)"; R="$(cd "$H/../.." && pwd)"; M=""; trap 'kill $M 2>/dev/null' EXIT
export SC_POLL=0.5      # look at a running update more often than sctl does on a real BMC
part() {      # part WORK PORTS SCRIPT : three independent parts, each with its own fake jump host and mock BMC
  bash "$H/setup.sh" "$R/src/jumphost" "$1" "${2:0:2}" >/dev/null
  ( cd "$H/$1" && MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 1 -subj "/CN=127.0.0.1" 2>/dev/null ) \
    || { echo "openssl failed: cannot make the test certificate"; exit 1; }
  python3 "$H/mock_redfish.py" "$2" "$H/$1/cert.pem" "$H/$1/key.pem" > "$H/$1/mock.log" 2>&1 & M+=" $!"
}
part work 8440-8499; part work_fw 8540-8599; part work_job 8640-8699
sleep 2
bash "$H/run_fw.sh" > "$H/work_fw/result.txt" 2>&1 & F=$!
bash "$H/run_job.sh" > "$H/work_job/result.txt" 2>&1 & G=$!
a=0; bash "$H/run.sh" || a=$?
b=0; wait $F || b=$?
c=0; wait $G || c=$?
echo; cat "$H/work_fw/result.txt"; echo; cat "$H/work_job/result.txt"
[ $a -eq 0 ] && [ $b -eq 0 ] && [ $c -eq 0 ]
