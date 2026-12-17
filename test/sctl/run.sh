#!/usr/bin/env bash
# Runs sctl actions against the fake jump host + mock Redfish and checks results.
H="$(cd "$(dirname "$0")" && pwd)"; W="$H/work"
export PATH="$W/bin:$PATH" SCTL_ENV="$W/sctl/sctl.env" HOME="$W"
S="$W/sctl/sctl"; pass=0; fail=0
t() {  # t "name" EXPECTED_EXIT "grep regex that must appear" -- args...
  local name="$1" want="$2" rx="$3"; shift 4
  local out rc; out="$("$S" "$@" 2>&1)"; rc=$?
  if [ "$rc" = "$want" ] && grep -Eq -- "$rx" <<<"$out" && ! grep -q 'Traceback' <<<"$out"; then pass=$((pass+1)); printf 'PASS  %-34s exit %s\n' "$name" "$rc"
  else fail=$((fail+1)); printf 'FAIL  %-34s exit %s (want %s, /%s/)\n' "$name" "$rc" "$want" "$rx"; printf '%s\n' "$out" | sed 's/^/      | /' | head -n 40; fi
}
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
t "power ac-cycle redfish"    0 "Chassis.Reset PowerCycle accepted"  -- power $SN ac-cycle
t "power bad op"              2 "unknown power operation"            -- power $SN explode
t "amc reset"                 0 "Reset requested for /redfish/v1/Managers/amc0" -- amc-reset $SN
t "boot show"                 0 "Allowed targets"                    -- boot-show $SN
t "boot set pxe"              0 "BootSourceOverrideTarget +Pxe"      -- boot-set $SN Pxe Once
t "boot bios next"            0 "next reboot"                        -- boot-bios $SN next
t "postcodes xgmi verdict"    1 "VERDICT: stuck at 0xB2"             -- postcodes $SN 10
t "postcodes bad count"       2 "is not a number"                    -- postcodes $SN abc
t "nopost"                    0 "No-POST|Last 25 SEL"                -- nopost $SN
t "ztsa check wrong"          1 "SmtMode .*WRONG"                    -- ztsa701 check $SN
t "ztsa apply -> pending"     0 "PENDING"                            -- ztsa701 apply $SN
t "fw list"                   0 "hpm_cpld +hpm_cpld +0x0C"           -- fw-list $SN
t "fw update bmc"             0 "Update FINISHED"                    -- fw-update $SN bmc/obmc-2.15.0.tar
t "fw update missing image"   2 "not found in"                       -- fw-update $SN bmc/nothere.tar
t "rack pmc fw update"        0 "Update FINISHED"                    -- rack-fw-update RK25A01 pmc/pmc-1.1.bin
t "inband not configured"     4 "INBAND_UPDATE_CMDS"                 -- fw-inband $SN
t "cpld dump not configured"  4 "CPLD_DUMP_CMD"                      -- cpld-dump $SN
t "asiccc not configured"     4 "ASICCC_CMD"                         -- asiccc $SN
t "console once"              0 "login:"                             -- console $SN 50 once
t "bmc journal errors"        0 "journalctl --no-pager -b -p warning" -- bmc-journal $SN errors 100
t "amc journal not conf"      4 "AMC_JOURNAL_CMD"                    -- amc-journal $SN 100
t "cper download"             0 "1 CPER file"                        -- cper-get $SN
t "cper decode"               0 "severity: Fatal"                    -- cper-decode $SN
t "eam logs not conf"         4 "EAM_LOG_CMD"                        -- eam-logs $SN
t "ainic"                     0 "2 AINIC PCI function"               -- ainic $SN
t "i2c list"                  0 "i2c-1"                              -- i2c $SN list
t "autorun not conf"          4 "AUTORUN_CMD"                        -- autorun $SN
t "rack scan"                 0 "compute: 3"                         -- rackscan RK25A01
t "rack scan missing"         2 "No rack scan"                       -- rackscan NORACK
t "rack trays"                0 "ZTSW01"                             -- rack-trays RK25A01
t "rack power: PSU0 critical" 1 "Critical"                           -- rack-power RK25A01
t "rack switches"             0 "Switch tray slot 19"                -- rack-switches RK25A01
t "arc json"                  0 '"rack_sn": "RK25A01"'               -- arc-json RK25A01
t "rack nvme"                 0 "ZT25413"                            -- rack-nvme RK25A01
t "status table (rack: item)" 0 "ZT25412 .*OSRunning"                -- status rack:RK25A01
t "ips table unknown item"    0 "NOPE .*NOT IN RACK SCAN"            -- ips-multi ZT25411 NOPE
t "fw matrix all match"       0 "All servers match"                  -- fw-multi rack:RK25A01
t "drivers matrix"            0 "6.10.5"                             -- drivers-multi ZT25411 ZT25412
t "power-multi status"          0 "3 of 3 OK"                          -- power-multi status rack:RK25A01
t "switch ac bad ip"          2 "is not an IP"                       -- switch-ac-cycle ZTSW01
t "switch ac by OS ip"        0 "PowerCycle accepted"                -- switch-ac-cycle 10.20.1.219
t "ztsa many with one bad"    1 "1 of 2 OK, 1 failed"                -- ztsa701 check ZT25411 NOPE
echo; echo "sctl harness: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
# regression: echoed commands must not end up inside saved files
echo 'CPLD_DUMP_CMD="cat /proc/cpld"' >> "$W/sctl/sctl.env"
t "cpld dump configured"      0 "Saved: "                            -- cpld-dump ZT25411
f="$(ls -t "$W"/collect/ZT25411/cpld/*.txt | head -n1)"
if grep -q '^\$ ' "$f"; then echo "FAIL  dump file contains the echoed command"; fail=$((fail+1)); else echo "PASS  dump file holds only the dump"; pass=$((pass+1)); fi
t "cpld compare identical"    0 "IDENTICAL to ZT25412"               -- cpld-compare ZT25411 ZT25412
echo; echo "sctl harness (final): $pass passed, $fail failed"; [ "$fail" -eq 0 ]
