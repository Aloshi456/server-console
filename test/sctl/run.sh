#!/usr/bin/env bash
# Runs sctl actions against the fake jump host + mock Redfish and checks results.
# Tests run a few at a time (JOBS, default 8); "sync" waits for all of them and prints the results in order.
H="$(cd "$(dirname "$0")" && pwd)"; W="$H/work"
export PATH="$W/bin:$PATH" SCTL_ENV="$W/sctl/sctl.env" HOME="$W"
S="$W/sctl/sctl"; J="${JOBS:-8}"; pass=0; fail=0; N=0; shown=0
mkdir -p "$W/res"
# t "name" EXPECTED_EXIT "grep regex that must appear" -- args...
#   NOT=regex          must not appear in the output
#   CALLS=N:regex      the stub tools (ipmitool, ssh, ping) must have been called exactly N times with this
#   LIMIT=secs         stop the action after this time (exit 124)
t() {
  N=$((N+1)); _t "$W/res/$(printf %03d "$N")" "$@" </dev/null &
  while [ "$(jobs -rp | wc -l)" -ge "$J" ]; do wait -n; done
}
_t() {
  local f="$1" name="$2" want="$3" rx="$4" out rc why="" c; shift 5
  export SCTL_CALLS="$f.calls"; : > "$SCTL_CALLS"
  if [ -n "${LIMIT:-}" ]; then out="$(timeout "$LIMIT" "$S" "$@" 2>&1)"; rc=$?; else out="$("$S" "$@" 2>&1)"; rc=$?; fi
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

SN=ZT25411
t "help lists actions"        0 "ztsa701 +check\|apply"             -- help
t "selftest"                  0 "sctl 1.0.0"                         -- selftest
t "unknown server"            2 "was not found in the rack scans"    -- ips NOPE123
t "ips"                       0 "USB drives"                         -- ips $SN
t "password masked"           0 '\-U root -E'                        -- ips $SN
t "fru both"                  0 "SN-MOCK"                            -- fru $SN both
t "fru85 board extra"         0 "Board Extra +: REV-B"               -- fru85 $SN
t "cpu revision"              0 "0xb101021"                          -- cpu-rev $SN
t "cfgowner"                  0 "CfgOwner +OCI"                      -- cfgowner $SN
t "redfish discover"          0 "Systems +/redfish/v1/Systems +\[1\]" -- rf-discover $SN
t "assembly scan not conf"    4 "NOT CONFIGURED"                     -- scan assembly $SN
t "sensors redfish (1 warn)"  1 "1 not OK"                           -- sensors $SN redfish
t "leak ok"                   0 "No leak: all 2 detectors OK"        -- leak $SN
t "eam state (none in mock)"  1 "No Chassis/Manager/System matches"                           -- eam-state $SN
t "eam thermal"               1 "EAM0 Temp"                          -- eam-thermal $SN
t "amc check"                 0 "FirmwareVersion +0.9.3"             -- amc $SN
t "power status"              0 "Chassis Power is on"                -- power $SN status
t "power status health"       0 "Health OK, BootProgress OSRunning"  -- power $SN status
t "power ac-cycle redfish"    0 "Chassis.Reset PowerCycle accepted"  -- power $SN ac-cycle
t "power bad op"              2 "unknown power operation"            -- power $SN explode
t "amc reset"                 0 "Reset requested for /redfish/v1/Managers/amc0" -- amc-reset $SN
t "boot show"                 0 "Allowed targets"                    -- boot-show $SN
t "boot set pxe"              0 "BootSourceOverrideTarget +Pxe"      -- boot-set $SN Pxe Once
t "postcodes xgmi verdict"    1 "VERDICT: stuck at 0xB2"             -- postcodes $SN 10
t "postcodes bad count"       2 "is not a number"                    -- postcodes $SN abc
t "nopost"                    0 "No-POST|Last 25 SEL"                -- nopost $SN
t "ztsa check wrong"          1 "SmtMode .*WRONG"                    -- ztsa701 check $SN
t "fw list"                   0 "hpm_cpld +hpm_cpld +0x0C"           -- fw-list $SN
t "fw update bmc"             0 "Update FINISHED"                    -- fw-update $SN bmc/obmc-2.15.0.tar
t "fw update missing image"   2 "not found in"                       -- fw-update $SN bmc/nothere.tar
t "inband not configured"     4 "INBAND_UPDATE_CMDS"                 -- fw-inband $SN
t "cpld dump not configured"  4 "CPLD_DUMP_CMD"                      -- cpld-dump $SN
t "asiccc not configured"     4 "ASICCC_CMD"                         -- asiccc $SN
t "console once"              0 "login:"                             -- console $SN 50 once
t "bmc journal errors"        0 "journalctl --no-pager -b -p warning" -- bmc-journal $SN errors 100
t "amc journal not conf"      4 "AMC_JOURNAL_CMD"                    -- amc-journal $SN 100
t "cper download"             0 "1 CPER file"                        -- cper-get $SN
t "eam logs not conf"         4 "EAM_LOG_CMD"                        -- eam-logs $SN
t "ainic"                     0 "2 AINIC PCI function"               -- ainic $SN
t "i2c list"                  0 "i2c-1"                              -- i2c $SN list
t "autorun not conf"          4 "AUTORUN_CMD"                        -- autorun $SN
t "rack scan"                 0 "compute: 3"                         -- rackscan RK25A01
t "rack scan, other case"     0 "compute: 3"                         -- rackscan rk25a01
t "rack scan missing"         2 "No rack scan"                       -- rackscan NORACK
t "rack trays"                0 "ZTSW01"                             -- rack-trays RK25A01
t "rack power: PSU0 critical" 1 "Critical"                           -- rack-power RK25A01
t "shelf 2 only: power"       1 "Power shelf 2 of 2: slot 22, ZTSHB, BMC 127.0.0.1:8473"  -- rack-power RKSH2 2
NOT="8473" t "shelf by serial: fw"  0 "controller 127.0.0.1:8472 .*Update FINISHED|Update FINISHED" -- rack-fw-update RKSH2 pmc/pmc-1.1.bin ZTSHA
NOT="8472" t "shelf by BMC IP: fw"  0 "Update FINISHED"              -- rack-fw-update RKSH2 pmc/pmc-1.1.bin 127.0.0.1:8473
NOT="8472" t "shelf 2 only: fw"     0 "controller 127.0.0.1:8473"    -- rack-fw-update RKSH2 pmc/pmc-1.1.bin 2
t "rack-power all, one down"  3 "shelf 1 of 2: slot 21, ZTSHD, BMC 127.0.0.1:1: did not answer" -- rack-power RKSHF
t "rack-power all, both seen" 3 "shelf 2 of 2: slot 22, ZTSHE, BMC 127.0.0.1:8475: problem found" -- rack-power RKSHF all
t "rack switches"             0 "Switch tray slot 19"                -- rack-switches RK25A01
t "arc json"                  0 '"rack_sn": "RK25A01"'               -- arc-json RK25A01
t "rack nvme"                 0 "ZT25413 +3 +2 "                     -- rack-nvme RK25A01
t "status table (rack: item)" 0 "ZT25412 .*OSRunning"                -- status rack:RK25A01
t "ips table unknown item"    2 "NOPE .*NOT IN RACK SCAN"            -- ips-multi ZT25411 NOPE
t "fw matrix all match"       0 "All servers match"                  -- fw-multi rack:RK25A01
t "drivers matrix"            0 "6.10.5"                             -- drivers-multi ZT25411 ZT25412
t "power-multi status"        0 "3 of 3 OK"                          -- power-multi status rack:RK25A01
t "switch ac bad ip"          2 "is not an IP"                       -- switch-ac-cycle ZTSW01
t "switch ac by OS ip"        0 "PowerCycle accepted"                -- switch-ac-cycle 10.20.1.219
sync
t "boot bios next"            0 "next reboot"                        -- boot-bios $SN next
t "ztsa apply -> pending"     0 "PENDING"                            -- ztsa701 apply $SN
t "rack pmc fw update"        0 "Update FINISHED"                    -- rack-fw-update RK25A01 pmc/pmc-1.1.bin
t "cper decode"               0 "severity: Fatal"                    -- cper-decode $SN
sync
t "ztsa many with one bad"    2 "1 of 2 OK, 1 failed"                -- ztsa701 check ZT25411 NOPE

# ---- devices that do not answer: exit 3 and "unreachable", never a success, a zero or a match
#      RKDEAD: nothing answers. ZTNOOS: BMC answers, OS does not
D=ZTDEAD1; U="unreachable"
t "dead: power status"        3 "BMC 127.0.0.1:9 is $U"              -- power $D status
NOT="Health |BootProgress" t "dead: power status, no health" 3 "no Redfish answer .*$U" -- power $D status
t "dead: power on"            3 "$U"                                 -- power $D on
t "dead: ac-cycle"            3 "$U"                                 -- power $D ac-cycle
t "dead: power-multi status"  3 "1 of 2 OK, 1 failed"                -- power-multi status ZT25411 $D
t "dead: ips"                 3 "OS  10.20.1.91 +DOWN"               -- ips $D
t "dead: fru both"            3 "$U"                                 -- fru $D both
t "dead: fru ipmi"            3 "$U"                                 -- fru $D ipmi
NOT="none found" t "dead: fru85" 3 "$U"                              -- fru85 $D
t "dead: cpu-rev"             3 "$U"                                 -- cpu-rev $D
t "dead: cpu-rev, only OS off" 0 "OS 10.20.1.93 is $U"               -- cpu-rev ZTNOOS
t "dead: sensors both"        3 "$U"                                 -- sensors $D both
t "dead: sensors ipmi"        3 "$U"                                 -- sensors $D ipmi
NOT="none named|No leak" t "dead: leak" 3 "$U"                       -- leak $D
NOT="^  none" t "dead: eam-state" 3 "$U"                             -- eam-state $D
NOT="^  none" t "dead: eam-thermal" 3 "$U"                           -- eam-thermal $D
t "dead: amc"                 3 "$U"                                 -- amc $D
t "dead: boot-show"           3 "$U"                                 -- boot-show $D
t "dead: boot-bios now"       3 "$U"                                 -- boot-bios $D now
t "dead: bmc-reset"           3 "$U"                                 -- bmc-reset $D
t "dead: nopost"              3 "INCOMPLETE"                         -- nopost $D
t "dead: postcodes"           3 "$U"                                 -- postcodes $D 10
t "dead: ztsa check many"     3 "1 of 2 OK, 1 failed"                -- ztsa701 check ZT25411 $D
t "dead: fw-list"             3 "$U"                                 -- fw-list $D
NOT="Update FINISHED|\[redfish\] POST" t "dead: fw-update" 3 "nothing was flashed" -- fw-update $D bmc/obmc-2.15.0.tar
t "dead: rack-fw-update"      3 "$U"                                 -- rack-fw-update RKDEAD pmc/pmc-1.1.bin
t "dead: console"             3 "$U"                                 -- console $D 50 once
t "dead: bmc-journal"         3 "$U"                                 -- bmc-journal $D errors 100
NOT="nothing to download" t "dead: cper-get" 3 "$U"                  -- cper-get $D
NOT="Nothing to decode" t "dead: cper-decode" 3 "$U"                 -- cper-decode $D
NOT="0 AINIC" t "dead: ainic" 3 "OS 10.20.1.91 is $U"                -- ainic $D
t "dead: ainic-diag"          3 "NOT checked"                        -- ainic-diag $D
t "dead: i2c"                 3 "$U"                                 -- i2c $D list
t "dead: autorun-log"         3 "$U"                                 -- autorun-log $D 10
t "dead: status table"        3 "ZTDEAD1 .*DOWN +$U"                 -- status ZT25411 $D
t "dead: status table count"  3 "1 of 2 did not answer"              -- status ZT25411 $D
t "dead: ips table"           3 "1 of 2 did not answer"              -- ips-multi ZT25411 ZTNOOS
NOT="All servers match" t "dead: fw matrix" 3 "ZTDEAD1 +$U"          -- fw-multi ZT25411 ZT25412 $D
NOT="All servers match" t "dead: drivers, one down" 3 "only 2 of 3 servers could be compared" -- drivers-multi ZT25411 ZT25412 ZTNOOS
NOT="All servers match" t "dead: drivers, all down" 3 "only 0 of 2 servers" -- drivers-multi rack:RKDEAD
NOT="All servers match" t "drivers, one not in a scan" 2 "NOPE +NOT IN RACK SCAN" -- drivers-multi ZT25411 NOPE
t "drivers differ"            1 "ZTVER .*6.9.9\*"                    -- drivers-multi ZT25411 ZT25412 ZTVER
NOT="All servers match" t "driver missing on one" 1 "ZTNODRV .*-\*"  -- drivers-multi ZT25411 ZT25412 ZTNODRV
NOT="ZTDEAD1 +1 +0" t "dead: rack-nvme" 3 "ZTDEAD1 +1 +- +OS $U"     -- rack-nvme RKDEAD
t "dead: rack-trays"          3 "ZTDEAD1 .*DOWN .*DOWN +$U"          -- rack-trays RKDEAD
t "dead: rack-power"          3 "$U"                                 -- rack-power RKDEAD
t "dead: rack-switches"       3 "At least one switch tray"           -- rack-switches RKDEAD
t "dead: switch ac"           3 "0 of 1 OK, 1 failed"                -- switch-ac-cycle 10.20.1.94
LIMIT=6 t "dead: leak-watch"  124 "ZTDEAD1 +ERROR: no Redfish answer" -- leak-watch 1 $D
PING_DOWN=1 t "BMC gone after ac-cycle" 3 "still DOWN"               -- power $SN ac-cycle
export SCTL_ENV="$W/sctl/sctl2.env"      # the site commands are filled in here
NOT="Saved" t "dead: eam-logs" 3 "Nothing was collected"             -- eam-logs $D
t "eam-logs saved"            0 "Saved on"                           -- eam-logs $SN
NOT="Saved" t "dead: cpld-dump" 3 "No CPLD dump of ZTDEAD1 was saved" -- cpld-dump $D
NOT="IDENTICAL" t "dead: cpld-compare" 3 "No CPLD dump"              -- cpld-compare $SN $D
t "dead: amc-journal"         3 "$U"                                 -- amc-journal $D 10
NOT="Follow it with" t "dead: autorun" 3 "NOT started"               -- autorun $D
t "dead: fw-inband versions"  3 "$U"                                 -- fw-inband $D
t "ainic: wrong count"        1 "expected 8"                         -- ainic $SN
t "nvme: wrong count"         1 "expected 8"                         -- rack-nvme RK25A01
t "scan: exact serial only"   0 "scan of ZT25411$"                   -- scan assembly $SN
t "scan: no file"             1 "No assembly scan file"              -- scan assembly ZT25412
export SCTL_ENV="$W/sctl/sctl.env"
sync
ok "$(find "$W/collect/ZTDEAD1" -type f 2>/dev/null | wc -l)" "nothing saved for the unreachable server"

# ---- power / firmware really goes to the right targets (also proves that the call log and mock.log see it)
CALLS="2:ZTx|chassis power cycle" t "dc-cycle two servers" 0 "2 of 2 OK"  -- power-multi dc-cycle ZT25411 ZT25412
CALLS="1:chassis power cycle" t "same server listed twice" 0 "done once"  -- power-multi dc-cycle ZT25411 10.20.1.11
CALLS="3:chassis power off" t "off for a whole rack" 0 "3 of 3 OK"        -- power-multi off rack:RK25A01
CALLS="1:-H 127.0.0.1:8444 .*chassis power off" t "own BMC per server" 0 "Control: off" -- power ZT25412 off
CALLS="1:-H 127.0.0.1:8464 .*chassis power off" t "OS N/A: power off" 0 "Control: off" -- power ZTNA1 off
t "OS 0.0.0.0: power status"      0 "Health OK"                      -- power ZTNA3 status
t "OS -: ips, no OS IP"           0 "OS  - "                         -- ips ZTNA2
t "OS N/A: no ssh to N/A"         2 "No OS IP known for ZTNA4"       -- ainic ZTNA4
CALLS="4:chassis power cycle" t "placeholders: power-multi" 0 "4 of 4 OK" -- power-multi dc-cycle rack:RKNA
t "placeholder serials: switch"   0 "PowerCycle accepted"            -- switch-ac-cycle 10.20.1.71
t "placeholder serial: PMC power" 1 "Critical"                       -- rack-power RKNA
t "placeholders: status table"    0 "ZTNA4 .*OSRunning"              -- status rack:RKNA
CALLS="1:chassis power on" t "same data in scan + inventory" 0 "Up/On|on" -- power ZTSAME on
t "dc-cycle, one does not come back" 3 "Not every server answered"        -- power-multi dc-cycle ZT25411 $D
sync; b="$(rf_seen 'POST .*Chassis.Reset')"
t "rack ac-cycle"             0 "3 of 3 OK, 0 failed"                -- rack-ac-cycle RK25A01
sync; [ $(( $(rf_seen 'POST .*Chassis.Reset') - b )) -eq 3 ]; ok $? "rack ac-cycle sent 3 Chassis.Reset"

# ---- refused before anything happens: exit 2, no ipmitool / ssh / ping call and no Redfish request at all
b="$(rf_seen .)"; export CALLS="0:."
P="Similar rack names:.*"
t "partial rack: rackscan"        2 "${P}RK25A01, RK25A10"           -- rackscan RK25A1
t "partial rack: rack-ac-cycle"   2 "${P}RK25A10"                    -- rack-ac-cycle RK25A1
t "partial rack: rack-fw-update"  2 "${P}RK25A10"                    -- rack-fw-update RK25A1 pmc/pmc-1.1.bin
t "partial rack: rack-trays"      2 "${P}RK25A10"                    -- rack-trays RK25A1
t "partial rack: rack-power"      2 "${P}RK25A10"                    -- rack-power RK25A1
t "partial rack: rack-switches"   2 "${P}RK25A10"                    -- rack-switches RK25A1
t "partial rack: rack-nvme"       2 "${P}RK25A10"                    -- rack-nvme RK25A1
NOT="Saved" t "partial rack: arc-json" 2 "${P}RK25A10"               -- arc-json RK25A1
t "partial rack: status"          2 "${P}RK25A10"                    -- status rack:RK25A1
t "partial rack: ips-multi"       2 "${P}RK25A10"                    -- ips-multi ZT25411 rack:RK25A1
t "partial rack: fw-multi"        2 "${P}RK25A10"                    -- fw-multi rack:RK25A1
t "partial rack: drivers-multi"   2 "${P}RK25A10"                    -- drivers-multi ZT25411 rack:RK25A1
t "partial rack: leak-watch"      2 "${P}RK25A10"                    -- leak-watch 1 rack:RK25A1
t "partial rack: ztsa apply"      2 "${P}RK25A10"                    -- ztsa701 apply ZT25411 rack:RK25A1
t "partial rack: power status"    2 "${P}RK25A10"                    -- power-multi status ZT25411 rack:RK25A1
t "mixed list, rack last"         2 "Stopped before doing anything"  -- power-multi ac-cycle ZT25411 ZT25412 rack:RK25A1
t "mixed list, rack first"        2 "Stopped before doing anything"  -- power-multi dc-cycle rack:RK25A1 ZT25411
t "mixed list, good + bad rack"   2 "No rack scan for 'NORACK'"      -- power-multi off rack:RK25A01 rack:NORACK
t "rack without servers"          2 "no compute servers"             -- power-multi ac-cycle ZT25411 rack:RKSWONLY
t "rack name is not a pattern"    2 "not a valid rack name"          -- rack-ac-cycle 'RK25A*'
t "rack name is not a pattern 2"  2 "not a valid rack name"          -- power-multi off 'rack:RK25A0?'
t "rack name is not a path"       2 "not a valid rack name"          -- rackscan ../rackscans/RK25A01
t "empty rack name"               2 "not a valid rack name"          -- power-multi off rack:
t "empty server"                  2 "No server given"                -- power "" off
t "duplicate serial: power"       2 "RKNEW.csv .*slot 1, ZTDUP, BMC 127.0.0.1:8454, .*scan of 20[0-9-]+ " -- power ZTDUP off
t "duplicate serial: both listed" 2 "RKOLD.csv .*slot 5, ZTDUP, BMC 127.0.0.1:4, " -- power ZTDUP ac-cycle
t "duplicate serial: fw-update"   2 "Remove or refresh the outdated scan" -- fw-update ZTDUP bmc/obmc-2.15.0.tar
t "duplicate serial: by OS IP"    2 "listed more than once"          -- power 10.20.1.41 off
t "duplicate serial: read-only"   2 "listed more than once"          -- sensors ZTDUP ipmi
t "duplicate serial: multi power" 2 "NOTHING WAS DONE: 1 of 2"       -- power-multi dc-cycle ZT25411 ZTDUP
t "duplicate serial: whole rack"  2 "NOTHING WAS DONE: 3 of 4"       -- rack-ac-cycle RKNEW
t "duplicate serial: ztsa apply"  2 "NOTHING WAS DONE: 1 of 2"       -- ztsa701 apply ZT25411 ZTDUP
t "duplicate PMC: rack-fw-update" 2 "ZTPMCD"                         -- rack-fw-update RKNEW pmc/pmc-1.1.bin
t "duplicate serial: inventory"   2 "inv.csv .*ZTINV"                -- power ZTINV off
# an IP of this server is also listed for a DIFFERENT device in another scan
t "BMC IP of another serial"      2 "RKOLD.csv .*slot 7, ZTSTALE, BMC 127.0.0.1:8455, OS 10.20.1.60, scan of 20[0-9-]+ " -- power ZTGOOD off
t "BMC IP of another serial 2"    2 "RKNEW.csv .*slot 2, ZTGOOD, BMC 127.0.0.1:8455, " -- power ZTSTALE ac-cycle
t "BMC IP typed, two devices"     2 "ZTSTALE.*|ZTGOOD"               -- power 127.0.0.1:8455 off
t "OS IP of another serial"       2 "RKOLD.csv .*slot 8, ZTOSOLD, BMC 127.0.0.1:2, OS 10.20.1.45" -- power ZTGOOD2 dc-cycle
t "OS IP typed, two devices"      2 "ZTOSOLD"                        -- power 10.20.1.45 off
t "IP of another serial: fw"      2 "ZTSTALE"                        -- fw-update ZTGOOD bmc/obmc-2.15.0.tar
t "IP of another serial: multi"   2 "NOTHING WAS DONE: 1 of 2"       -- power-multi dc-cycle ZT25411 ZTGOOD
t "IP of another serial: ztsa"    2 "NOTHING WAS DONE: 1 of 2"       -- ztsa701 apply ZT25411 ZTGOOD2
t "IP of another serial: boot"    2 "ZTSTALE"                        -- boot-bios ZTGOOD now
t "real shared BMC, OS N/A"       2 "inv.csv .*ZTNA6, BMC 127.0.0.1:8471, OS -" -- power ZTNA5 off
t "switch BMC claimed twice"      2 "ZTSWOLD.*BMC 127.0.0.1:8460"    -- switch-ac-cycle 10.20.1.46
t "PMC BMC claimed twice: flash"  2 "RKOLD.csv .*slot 22, ZTPMCY, BMC 127.0.0.1:8463" -- rack-fw-update RKPMC pmc/pmc-1.1.bin
t "PMC BMC claimed twice: power"  2 "ZTPMCY"                         -- rack-power RKPMC
t "unknown shelf number"          2 "  2   slot 22   ZTSHB +BMC 127.0.0.1:8473"     -- rack-fw-update RKSH2 pmc/pmc-1.1.bin 3
t "shelf of another rack"         2 "has no power shelf 'ZTPMC01'"   -- rack-fw-update RKSH2 pmc/pmc-1.1.bin ZTPMC01
t "unknown shelf: rack-power"     2 "  1   slot 21   ZTSHA"          -- rack-power RKSH2 9
t "rack without a power shelf"    2 "has no power shelf"             -- rack-fw-update RKSWONLY pmc/pmc-1.1.bin
t "unknown server: multi power"   2 "NOTHING WAS DONE: 1 of 3"       -- power-multi ac-cycle ZT25411 NOPE ZT25412
t "no BMC IP: multi power"        2 "NOTHING WAS DONE: 1 of 2"       -- power-multi off ZT25411 ZTNOBMC
t "unknown switch: switch ac"     2 "NOTHING WAS DONE: 1 of 2"       -- switch-ac-cycle 10.20.1.219 10.20.9.9
if [ -e "$W/sctl/case_ok" ]; then t "scan files differ only by case" 2 "differ only in upper/lower case" -- rack-ac-cycle RKCASE
else echo "SKIP  scan files differ only by case (this file system ignores case)"; fi
sync; unset CALLS
[ "$(rf_seen .)" = "$b" ]; ok $? "refused actions sent no Redfish request"

# ---- several power shelves are flashed strictly one after the other (checked in the mock's request log, port = shelf)
b="$(wc -l < "$W/mock.log")"
t "2 shelves: both flashed"   0 "shelf 2 of 2: slot 22, ZTSHB, BMC 127.0.0.1:8473: updated and confirmed" -- rack-fw-update RKSH2 pmc/pmc-1.1.bin
sync
tail -n +$((b+1)) "$W/mock.log" | awk '$3==8472 && $1=="POST" && $2~/UpdateService\/update$/ {p=NR} p && $3==8472 && $2~/FirmwareInventory$/ {c=NR}
  $3==8473 && !f {f=NR} $3==8473 && $1=="POST" && $2~/UpdateService\/update$/ {q=NR} END {exit !(p && c > p && f > c && q > f)}'
ok $? "shelf 2 was touched only after shelf 1 was flashed and read back"
b="$(wc -l < "$W/mock.log")"
CALLS="0:8475" t "first shelf fails: stop" 3 "shelf 2 of 2: slot 22, ZTSHE, BMC 127.0.0.1:8475: NOT touched" -- rack-fw-update RKSHF pmc/pmc-1.1.bin
sync
! tail -n +$((b+1)) "$W/mock.log" | grep -q ' 8475$'; ok $? "the second shelf got no request at all"

# ---- read-only tables: the unclear server is skipped, the others are still checked
t "duplicate serial: status table" 2 "ZTDUP +SKIPPED"                -- status ZT25411 ZTDUP
t "duplicate serial: others shown" 2 "ZT25411 .*OSRunning"           -- status ZT25411 ZTDUP
NOT="All servers match" t "duplicate serial: fw-multi" 2 "ZTDUP +SKIPPED" -- fw-multi ZT25411 ZTDUP
t "duplicate serial: power status" 2 "1 of 2 OK, 1 failed"           -- power-multi status ZT25411 ZTDUP
t "shared IP: status table"       2 "ZTGOOD +SKIPPED"                -- status ZT25411 ZTGOOD
t "shared IP: ips table"          2 "ZTGOOD2 +SKIPPED"               -- ips-multi ZTGOOD2 ZT25411
NOT="All servers match" t "shared IP: fw-multi" 2 "ZTGOOD +SKIPPED"  -- fw-multi ZT25411 ZTGOOD
t "shared IP: rack trays"         2 "ZTSW03 +SKIPPED"                -- rack-trays RKNEW
t "shared IP: rack trays, rest"   2 "ZTSAME .*up .*on"               -- rack-trays RKNEW
CALLS="0:8460|10.20.1.46" t "shared IP: rack switches" 2 "slot 6  ZTSW03  SKIPPED"              -- rack-switches RKNEW
sync
# ---- sctl logs: test log files on the server OS (Troubleshoot tab). The ssh stub serves work/os as /os
G=/os/logs/ZT25411_gpu_stress
t "logs: not configured"      4 "NOT CONFIGURED: the folders"        -- logs $SN list "${G}_*.log"
export SCTL_ENV="$W/sctl/sctl3.env"      # LOG_DIRS="/os/logs /os/zc/"
CALLS="0:ssh" t "logs: outside LOG_DIRS"   2 "not in one of the LOG_DIRS"   -- logs $SN cat /etc/shadow
CALLS="0:ssh" t "logs: /os/logsX != /os/logs" 2 "not in one of the LOG_DIRS" -- logs $SN cat /os/logsX/ZT25411_x.log
CALLS="0:ssh" t "logs: .. refused"         2 "not a plain absolute path"    -- logs $SN cat /os/logs/../secret/shadow
CALLS="0:ssh" t "logs: ; refused"          2 "not a plain absolute path"    -- logs $SN cat "${G}_PASS_20261201.log;id"
CALLS="0:ssh" t 'logs: $( refused'         2 "not a plain absolute path"    -- logs $SN cat '/os/logs/$(id).log'
CALLS="0:ssh" t "logs: space refused"      2 "not a plain absolute path"    -- logs $SN cat "/os/logs/a b.log"
CALLS="0:ssh" t "logs: backtick refused"   2 "not a plain absolute path"    -- logs $SN cat '/os/logs/`id`.log'
CALLS="0:ssh" t "logs: newline refused"    2 "not a plain absolute path"    -- logs $SN cat $'/os/logs/a.log\nid'
CALLS="0:ssh" t "logs: relative refused"   2 "not a plain absolute path"    -- logs $SN cat os/logs/a.log
CALLS="0:ssh" t "logs: list without *"     2 "list needs a file pattern"    -- logs $SN list "${G}_PASS_20261201.log"
CALLS="0:ssh" t "logs: list * in folder"   2 "list needs a file pattern"    -- logs $SN list "/os/logs/*/ZT25411_*.log"
CALLS="0:ssh" t "logs: cat with *"         2 "cat needs one file"           -- logs $SN cat "${G}_*.log"
CALLS="0:ssh" t "logs: bad action"         2 "Use: sctl logs SERVER"        -- logs $SN rm "${G}_PASS_20261201.log"
CALLS="0:ssh" t "logs: unknown server"     2 "was not found in the rack scans" -- logs NOPE123 list "${G}_*.log"
CALLS="0:ssh" t "logs: no OS IP"           2 "No OS IP known for ZTNA1"     -- logs ZTNA1 list /os/logs/ZTNA1_*.log
CALLS="0:ssh" SCTL_ENV="$W/sctl/sctl4.env" t "logs: LOG_DIRS with *" 2 "is not a plain absolute folder" -- logs $SN list "${G}_*.log"
NOT="ZT25412|_old.log" t "logs: list, this server only" 0 "^${G}_FAIL_20261215.log$" -- logs $SN list "${G}_*.log"
NOT='.' t "logs: list, nothing matches" 0 '^$'                      -- logs $SN list /os/logs/NOPE_*.log
NOT='^\$ ' t "logs: cat, no \$ line"     0 "GPU3 ECC error"             -- logs $SN cat "${G}_FAIL_20261215.log"
t "logs: LOG_DIRS entry with /"  0 "zc report"                      -- logs $SN cat /os/zc/ZT25411_ZC_Report_prezc_PASS.csv
t "logs: cat missing file"       2 "is not a file on the server OS" -- logs $SN cat "${G}_nothere.log"
t "logs: cat a folder"           2 "is not a file on the server OS" -- logs $SN cat "${G}_old.log"
t "logs: list, OS unreachable"   3 "Server OS 10.20.1.91 is unreachable" -- logs ZTDEAD1 list /os/logs/ZTDEAD1_*.log
t "logs: cat, OS unreachable"    3 "Server OS 10.20.1.91 is unreachable" -- logs ZTDEAD1 cat /os/logs/ZTDEAD1_a.log
if [ -e "$W/link_ok" ]; then
  NOT="SECRET" t "logs: link out of LOG_DIRS"  2 "is a link to .*not in one of the LOG_DIRS" -- logs $SN cat /os/logs/ZT25411_evil.log
  NOT="SECRET" t "logs: folder link out"       2 "is a link to .*not in one of the LOG_DIRS" -- logs $SN cat /os/logs/ZT25411_evildir/shadow
  t "logs: link inside LOG_DIRS"               0 "RESULT: FAIL"                               -- logs $SN cat /os/logs/ZT25411_in_link.log
else echo "SKIP  logs: symlink cases (symlinks cannot be made here)"; fi
sync
o="$("$S" logs $SN list "${G}_*.log" 2>&1)"
[ "$o" = "$(printf '%s\n' "${G}_FAIL_20261215.log" "${G}_20261210.log" "${G}_PASS_20261201.log")" ]; ok $? "logs: list = only the file names, newest first"
"$S" logs $SN cat "${G}_FAIL_20261215.log" > "$W/res/logs.out" 2> "$W/res/logs.err"
cmp -s "$W/res/logs.out" "$W/os/logs/ZT25411_gpu_stress_FAIL_20261215.log" && [ ! -s "$W/res/logs.err" ]; ok $? "logs: cat = exactly the file, nothing on stderr"
export SCTL_ENV="$W/sctl/sctl.env"
# regression: echoed commands must not end up inside saved files
echo 'CPLD_DUMP_CMD="cat /proc/cpld"' >> "$W/sctl/sctl.env"
rm -f "$W"/collect/ZT25411/cpld/*
t "cpld dump configured"      0 "Saved: "                            -- cpld-dump ZT25411
sync
f="$(ls -t "$W"/collect/ZT25411/cpld/*.txt | head -n1)"
! grep -q '^\$ ' "$f"; ok $? "dump file holds only the dump"
t "cpld compare identical"    0 "IDENTICAL to ZT25412"               -- cpld-compare ZT25411 ZT25412
sync
echo; echo "sctl harness: $pass passed, $fail failed"; [ "$fail" -eq 0 ]
