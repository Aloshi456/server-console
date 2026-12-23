#!/usr/bin/env bash
# Firmware updates: power shelves one after the other, "confirmed" only with a new version, updates that go on when the page is closed.
# Has its own fake jump host and mock BMC, so it can run next to run.sh.
WORK=work_fw; L=127.0.0.1:85; . "$(dirname "$0")/lib.sh"
SN=ZT25411

# ---- several power shelves are flashed strictly one after the other (checked in the mock's request log, port = shelf)
b="$(wc -l < "$W/mock.log")"
t "2 shelves: both flashed"   0 "shelf 2 of 2: slot 22, ZTSHB, BMC ${L}73: updated and confirmed" -- rack-fw-update RKSH2 pmc/pmc-1.1.bin
sync
tail -n +$((b+1)) "$W/mock.log" | awk -v a="${L##*:}72" -v b="${L##*:}73" '$3==a && $1=="POST" && $2~/UpdateService\/update$/ {p=NR} p && $3==a && $2~/FirmwareInventory$/ {c=NR}
  $3==b && !f {f=NR} $3==b && $1=="POST" && $2~/UpdateService\/update$/ {q=NR} END {exit !(p && c > p && f > c && q > f)}'
ok $? "shelf 2 was touched only after shelf 1 was flashed and read back"
b="$(wc -l < "$W/mock.log")"
CALLS="0:${L}75" t "first shelf fails: stop" 3 "shelf 2 of 2: slot 22, ZTSHE, BMC ${L}75: NOT touched" -- rack-fw-update RKSHF pmc/pmc-1.1.bin
sync
! tail -n +$((b+1)) "$W/mock.log" | grep -q " ${L##*:}75\$"; ok $? "the second shelf got no request at all"

# ---- "confirmed" needs a version that really changed
b="$(wc -l < "$W/mock.log")"
t "2 shelves: shows what changed"    0 "bmc_active: 1\.0\.[0-9]+ -> 1\.0\.[0-9]+"        -- rack-fw-update RKSH2 pmc/pmc-1.1.bin
NOT="updated and confirmed" t "no version changed: not confirmed" 1 "shelf 1 of 2: slot 21, ZTSHF, .*: NOT confirmed: the update finished, but no version changed" -- rack-fw-update RKSHN pmc/pmc-1.1.bin
sync
[ "$(posts 76) $(posts 77)" = "1 1" ]; ok $? "no version changed: the next shelf is still updated"
NOT="updated and confirmed" t "no task, no change: not confirmed" 1 "shelf 1 of 2: slot 21, ZTSHH, .*: NOT confirmed: the BMC gave no result" -- rack-fw-update RKSHQ pmc/pmc-1.1.bin
t "no task, version changed"         0 "shelf 2 of 2: slot 22, ZTSHK, .*: updated and confirmed" -- rack-fw-update RKSHT pmc/pmc-1.1.bin
NOT="NOT confirmed" t "new version shows up late" 0 "shelf 2 of 2: slot 22, ZTSHM, .*: updated and confirmed" -- rack-fw-update RKSHL pmc/pmc-1.1.bin
sync
[ "$(posts 79)" = 0 ]; ok $? "no task, no change: the second shelf was not updated"
t "no task, no change: stop"         1 "shelf 2 of 2: slot 22, ZTSHI, .*: NOT touched"      -- fw-follow RKSHQ

# ---- one server or one shelf: the versions are compared as well
NOT="updated and confirmed" t "one shelf, no version changed" 1 "shelf 1 of 2: .*: NOT confirmed: the update finished, but no version changed" -- rack-fw-update RKSHN pmc/pmc-1.1.bin 1
t "one server: confirmed"            0 "Result: ZTFW1, BMC ${L}84: updated and confirmed"  -- fw-update ZTFW1 bmc/obmc-2.15.0.tar
NOT="updated and confirmed" t "one server: no version changed" 1 "Result: ZTFW2, .*: NOT confirmed: the update finished, but no version changed" -- fw-update ZTFW2 bmc/obmc-2.15.0.tar
t "BMC restarts during its update"   0 "Result: ZTFW3, .*: updated and confirmed"           -- fw-update ZTFW3 bmc/obmc-2.15.0.tar
NOT="updated and confirmed" t "a missing entry is not a new version" 1 "lbb_cpld: 0x04 -> .not listed." -- fw-update ZTFW4 bmc/obmc-2.15.0.tar
sync
NOT="updated and confirmed" t "BIOS: says that a restart may be needed" 1 "until the server has restarted" -- fw-update ZTFW2 bios/bios-1.3.0.bin
t "BMC restarts: says why it waits"  0 "no answer from the BMC - it may be restarting"      -- fw-follow ZTFW3
KILL_USER=true t "jump host ends programs: warned" 0 "KEEP THIS PAGE OPEN"                  -- fw-update ZTFW1 bmc/obmc-2.15.0.tar
KILL_USER=true t "jump host ends programs: selftest" 0 "KillUserProcesses=yes"              -- selftest
sync

I=bmc/obmc-2.15.0.tar
# ---- no false "confirmed", and what may still be writing is left alone
NOT="updated and confirmed" t "a version that became null"     1 "lbb_cpld: 0x04 -> .no version" -- fw-update ZTRES1 $I
NOT="updated and confirmed" t "a new entry, nothing else"      1 "nic0: - -> 25.1.0"             -- fw-update ZTRES2 $I
NOT="updated and confirmed" t "no versions before the update"  1 "versions before the update could not be read" -- fw-update ZTRES3 $I
NOT="LEAVE ITS POWER ON" t "image refused by the BMC"          3 "nothing was flashed, the BMC did not take the image" -- fw-update ZTRES4 $I
NOT="LEAVE ITS POWER ON" t "the BMC says that it failed"       1 "the BMC says that the update failed" -- fw-update ZTRES5 $I
t "no clear result: shelf not flashed again" 2 "last firmware update of the power shelves of rack rkshq .* without a clear result" -- rack-fw-update RKSHQ pmc/pmc-1.1.bin
t "no clear result: says so at the end"      1 "DO NOT CUT THE POWER YET"            -- fw-follow RKSHQ
sync
t "failed for sure: power off works" 0 "Chassis Power Control: off"                  -- power ZTRES5 off

finish "sctl firmware updates"
