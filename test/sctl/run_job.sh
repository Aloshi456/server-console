#!/usr/bin/env bash
# Firmware updates that run while something else happens: the page is closed, somebody else wants the same server or rack, the update is ended.
# Has its own fake jump host and mock BMC, so it can run next to run.sh and run_fw.sh.
WORK=work_job; L=127.0.0.1:86; . "$(dirname "$0")/lib.sh"

# ---- an update goes on when its page is closed (LIMIT ends the view, like a closed page does). The mock holds these updates until go-<device> exists
b="$(wc -l < "$W/mock.log")"; I=bmc/obmc-2.15.0.tar; U5="a firmware update is running on ZTFW5"; UR="a firmware update is running on the power shelves of rack rkjob"
LIMIT=12 t "view closed: one server"   124 "THE UPDATE GOES ON"      -- fw-update ZTFW5 $I
LIMIT=12 t "view closed: rack"         124 "THE UPDATE GOES ON"      -- rack-fw-update RKJOB pmc/pmc-1.1.bin
LIMIT=12 t "view closed: update that will be killed" 124 "THE UPDATE GOES ON" -- fw-update ZTFW6 $I
LIMIT=12 t "view closed: update that will be ended" 124 "THE UPDATE GOES ON" -- fw-update ZTFW7 $I
LIMIT=12 t "view closed: other signal"    124 "THE UPDATE GOES ON" -- fw-update ZTFW8 $I
sync
t "running: not flashed twice"      2 "NOTHING WAS FLASHED: a firmware update is running on ${L}88" -- fw-update ZTFW5 $I
t "running: other shelf, same rack" 2 "NOTHING WAS FLASHED: $UR"     -- rack-fw-update RKJOB pmc/pmc-1.1.bin 2
t "running: shelf as a server"      2 "ZTSHO is a power shelf, not a server" -- fw-update ZTSHO $I
t "shelves running: no server flash" 2 "NOTHING WAS FLASHED: $UR"    -- fw-update ZTJOB1 $I
NOT="accepted" t "shelves running: no AC cycle"  2 "$UR"             -- power ZTJOB1 ac-cycle
NOT="accepted" t "shelves running: no rack AC cycle" 2 "NOTHING WAS DONE: 1 of 1" -- rack-ac-cycle RKJOB
t "shelves running: power off is allowed" 0 "Chassis Power Control: off" -- power ZTJOB1 off
t "server running: no shelf flash"  2 "NOTHING WAS FLASHED: .* a firmware update is running on ZTFW[5678]" -- rack-fw-update RKFW pmc/pmc-1.1.bin
t "running: list of a rack"         0 "4 updates are running"        -- fw-follow RKFW
SCTL_ENV="$W/sctl/sctl7.env" CALLS="0:ipmitool" t "job folder not readable: no power off" 2 "cannot see in .* whether a firmware update is running" -- power ZTFW1 off
SCTL_ENV="$W/sctl/sctl7.env" t "job folder not usable: no flash" 2 "NOTHING WAS FLASHED: sctl cannot see in" -- fw-update ZTFW1 $I
SCTL_ENV="$W/sctl/sctl7.env" t "job folder not usable: selftest" 0 "WARNING: you cannot open it" -- selftest
CALLS="0:ipmitool" t "running: no power off"   2 "$U5"               -- power ZTFW5 off
CALLS="0:ipmitool" t "running: no BMC reset"   2 "$U5"               -- bmc-reset ZTFW5
t "running: no AMC reset"           2 "$U5"                          -- amc-reset ZTFW5
CALLS="0:ipmitool" t "running: no restart to BIOS" 2 "$U5"           -- boot-bios ZTFW5 now
CALLS="0:ipmitool" t "running: list is not power cycled" 2 "NOTHING WAS DONE: 1 of 2" -- power-multi dc-cycle ZT25411 ZTFW5
t "running: power status works"     0 "Chassis Power is on"          -- power ZTFW5 status
sync
t "running: list"                   0 "5 updates are running"        -- fw-follow
t "stop: no update on that rack"    2 "No power shelf update is running on rack RKSH2" -- rack-fw-stop RKSH2
t "stop before the next shelf"      0 "is finished first"            -- rack-fw-stop RKJOB
LIMIT=8 t "follow it again, close again" 124 "THE UPDATE GOES ON"    -- fw-follow ZTFW5
SIG=INT LIMIT=8 t "follow it again, Stop button" 124 "THE UPDATE GOES ON" -- fw-follow ZTFW5
KILL_USER=true NOT="THE UPDATE GOES ON" LIMIT=8 t "jump host ends programs: Stop" 124 "ONLY WHILE YOU STAY SIGNED IN" -- fw-follow ZTFW5
sync
[ "$(posts 88) $(posts 89) $(posts 90)" = "1 1 0" ]; ok $? "running: every BMC got one update"
j="$(job ZTFW6)"; j7="$(job ZTFW7)"; j8="$(job ZTFW8)"; kill -9 "$(cat "$j/pid")"; kill "$(cat "$j7/pid")"; kill -USR1 "$(cat "$j8/pid")"      # e.g. somebody ends them on the jump host
touch "$W/go-42" "$W/go-88" "$W/go-89" "$W/go-90" "$W/go-91" "$W/go-94"
t "follow to the end: server"       0 "Result: ZTFW5, .*: updated and confirmed"     -- fw-follow ZTFW5
t "follow to the end: rack"         1 "shelf 2 of 2: slot 22, ZTSHO, .*: NOT touched" -- fw-follow RKJOB
sync
t "stopped on request: says so"     1 "Stopped because .* asked for it"              -- fw-follow RKJOB
t "stopped on request: first shelf" 1 "ZTSHN, .*: updated and confirmed"             -- fw-follow ZTSHN
[ "$(posts 90)" = 0 ]; ok $? "stopped on request: the second shelf was not updated"
t "finished: power off works again" 0 "Chassis Power Control: off"                   -- power ZTFW5 off
t "finished: its output can be read" 0 "No update is running on ztfw5"               -- fw-follow ztfw5
t "never updated"                   2 "none"                                         -- fw-follow ZT25411
for x in "$j" "$j7" "$j8"; do free "$x/lock"; done
NOT="updated and confirmed" t "killed: no result, not confirmed" 3 "ended without a result" -- fw-follow ZTFW6
NOT="  finished  |updated and confirmed" t "ended: no result, not confirmed" 3 "NO RESULT" -- fw-follow ZTFW7
NOT="  finished  |updated and confirmed" t "other signal: no result"        3 "NO RESULT" -- fw-follow ZTFW8
CALLS="0:ipmitool" t "killed: no power off for a while" 2 "last firmware update of ZTFW6 .* without a clear result, .*Leave its power on" -- power ZTFW6 off
t "killed: no second flash for a while" 2 "NOTHING WAS FLASHED: the last firmware update of ${L}91" -- fw-update ZTFW6 $I
sync
SCTL_ENV="$W/sctl/sctl6.env" t "killed: FW_HOLD_MINUTES=0" 0 "Result: ZTFW6, .*: updated and confirmed" -- fw-update ZTFW6 $I
sync
t "killed: cleared by a good update" 0 "Chassis Power Control: off"                  -- power ZTFW6 off

# ---- an AC cycle that takes a while: no update can start meanwhile
SCTL_ENV="$W/sctl/sctl5.env" t "slow AC cycle"  0 "up after"                         -- power ZTJOB1 ac-cycle
for i in $(seq 100); do [ -e "$W/ac-on" ] && break; sleep 0.2; done
t "AC cycle runs: no flash"         2 "NOTHING WAS FLASHED: a power or reset action is running on ${L}95" -- fw-update ZTJOB1 $I
t "AC cycle runs: no shelf flash"   2 "NOTHING WAS FLASHED: a power or reset action is running on the power shelves of rack rkjob" -- rack-fw-update RKJOB pmc/pmc-1.1.bin
for i in $(seq 100); do [ -e "$W/res/$(printf %03d $((N-1))).out" ] && [ -e "$W/res/$(printf %03d $N).out" ] && break; sleep 0.2; done; touch "$W/ac-go"
sync

# ---- the folder of a running update is deleted: a stop request could not reach it any more, so it does not start on the next shelf
rm -f "$W/go-89"; b="$(wc -l < "$W/mock.log")"
LIMIT=10 t "folder deleted: view closed" 124 "THE UPDATE GOES ON"                    -- rack-fw-update RKJOB pmc/pmc-1.1.bin
sync
rm -rf "$(job "on rack RKJOB")"; touch "$W/go-89"; free "$W/sctl/fw-jobs/lock-rack-rkjob"
[ "$(posts 89) $(posts 90)" = "1 0" ]; ok $? "folder deleted: the next shelf was not updated"

finish "sctl running updates"
