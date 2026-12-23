# The test harness of run.sh and run_fw.sh. They set WORK, the name of their fake jump host.
# Tests run a few at a time (JOBS, default 8); "sync" waits for all of them and prints the results in order.
H="$(cd "$(dirname "$0")" && pwd)"; W="$H/$WORK"
export PATH="$W/bin:$PATH" SCTL_ENV="$W/sctl/sctl.env" HOME="$W"
S="$W/sctl/sctl"; J="${JOBS:-8}"; pass=0; fail=0; N=0; shown=0
mkdir -p "$W/res"
# t "name" EXPECTED_EXIT "grep regex that must appear" -- args...
#   NOT=regex          must not appear in the output
#   CALLS=N:regex      the stub tools (ipmitool, ssh, ping) must have been called exactly N times with this
#   LIMIT=secs         stop the action after this time (exit 124); SIG=INT: like the Stop button (Ctrl+C), not like a lost connection
t() {
  N=$((N+1)); _t "$W/res/$(printf %03d "$N")" "$@" </dev/null &
  while [ "$(jobs -rp | wc -l)" -ge "$J" ]; do wait -n; done
}
_t() {
  local f="$1" name="$2" want="$3" rx="$4" out rc why="" c; shift 5
  export SCTL_CALLS="$f.calls"; : > "$SCTL_CALLS"
  if [ -n "${LIMIT:-}" ]; then timeout -s "${SIG:-TERM}" "$LIMIT" "$S" "$@" > "$f.txt" 2>&1; rc=$?; out="$(<"$f.txt")"; else out="$("$S" "$@" 2>&1)"; rc=$?; fi
  [ "$rc" = "$want" ] || why+=" want exit $want"
  grep -Eq -- "$rx" <<<"$out" || why+=" want /$rx/"
  ! grep -q 'Traceback' <<<"$out" || why+=" traceback"
  [ -z "${NOT:-}" ] || ! grep -Eq -- "$NOT" <<<"$out" || why+=" must not say /$NOT/"
  if [ -n "${CALLS:-}" ]; then c="$(grep -Ec -- "${CALLS#*:}" "$SCTL_CALLS")"; [ "$c" = "${CALLS%%:*}" ] || why+=" want $CALLS, got $c calls"; fi
  if [ -z "$why" ]; then printf 'PASS  %-40s exit %s\n' "$name" "$rc"
  else printf 'FAIL  %-40s exit %s (%s)\n' "$name" "$rc" "$why"; { printf '%s\n' "$out"; sed 's/^/[call] /' "$SCTL_CALLS"; } | sed 's/^/      | /' | head -n 40; fi > "$f.out"
}
ok() { if [ "$1" -eq 0 ]; then pass=$((pass+1)); echo "PASS  $2"; else fail=$((fail+1)); echo "FAIL  $2"; fi; }   # ok EXIT "name"
sync() { wait; while [ "$shown" -lt "$N" ]; do shown=$((shown+1)); local f; f="$W/res/$(printf %03d "$shown").out"
  if grep -q '^PASS' "$f"; then pass=$((pass+1)); else fail=$((fail+1)); fi; cat "$f"; done; }
rf_seen() { grep -c "^$1" "$W/mock.log"; }   # requests the mock Redfish BMC has answered so far

# for run_fw.sh and run_job.sh. L = address and first digits of the BMC ports, b = a line number in the mock's log
posts() { tail -n +$((b+1)) "$W/mock.log" | grep -c "^POST .*UpdateService/update ${L##*:}$1\$"; }
job() { local x; x="$(grep -l "$1" "$W"/sctl/fw-jobs/*/info | tail -n1)"; echo "${x%/info}"; }      # the newest update of it
free() { local i; for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do ( exec 7<"$1"; flock -n -s 7 ) && break; sleep 0.9; done; }      # until the last program of an update has ended

finish() { echo; echo "$1: $pass passed, $fail failed"; [ "$fail" -eq 0 ]; }
