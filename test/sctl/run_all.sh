#!/usr/bin/env bash
# Tests src/jumphost/sctl against stub tools (ipmitool, ssh, ping...) and a mock Redfish BMC.
# Needs bash, python3 and openssl. Usage:  bash test/sctl/run_all.sh
set -e
H="$(cd "$(dirname "$0")" && pwd)"; R="$(cd "$H/../.." && pwd)"
bash "$H/setup.sh" "$R/src/jumphost" >/dev/null
( cd "$H/work" && MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 1 -subj "/CN=127.0.0.1" 2>/dev/null ) \
  || { echo "openssl failed: cannot make the test certificate"; exit 1; }
python3 "$H/mock_redfish.py" 8443-8470 "$H/work/cert.pem" "$H/work/key.pem" > "$H/work/mock.log" 2>&1 &
M=$!; trap 'kill $M 2>/dev/null' EXIT
sleep 2
bash "$H/run.sh"
