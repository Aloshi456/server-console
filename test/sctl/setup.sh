#!/usr/bin/env bash
# Builds a throwaway fake jump host in ./work (ignored by git): setup.sh SCTL_FOLDER [WORK_NAME] [first two digits of the BMC ports]
# Builds a fake jump host around sctl: stub tools on PATH, rack scans, firmware dir, sctl.env.
H="$(cd "$(dirname "$0")" && pwd)"
W="$H/${2:-work}"; L="127.0.0.1:${3:-84}"; rm -rf "$W"; mkdir -p "$W/bin" "$W/sctl/rackscans" "$W/sctl/firmware/bmc" "$W/sctl/firmware/pmc" "$W/sctl/firmware/bios" "$W/collect"
cp "$1/sctl" "$W/sctl/sctl"; chmod +x "$W/sctl/sctl"
printf 'BMCIMAGE' > "$W/sctl/firmware/bmc/obmc-2.15.0.tar"
printf 'PMCIMAGE' > "$W/sctl/firmware/pmc/pmc-1.1.bin"
printf 'BIOSIMAGE' > "$W/sctl/firmware/bios/bios-1.3.0.bin"
# Two scan files that differ only by case: only possible on a case-sensitive file system (on Windows: switched on for this folder)
cd "$W/sctl/rackscans" && { command -v fsutil.exe >/dev/null && fsutil.exe file setCaseSensitiveInfo "$(cygpath -w "$PWD")" enable
  touch a A; [ "$(ls | wc -l)" -eq 2 ] && touch ../case_ok; rm -f a A; } >/dev/null 2>&1
# Every device has its own BMC address: 127.0.0.1:8440-8499 are ports of the one mock Redfish BMC
# (8540-8599 for run_fw.sh, 8640-8699 for run_job.sh; mock_redfish.py says which ones change their version after an update), 127.0.0.1:1-9 are BMCs that do not answer, OS 10.20.1.90-94 do not answer (see the stubs)
rs() { local f="$W/sctl/rackscans/$1.csv"; shift; { echo "slot,type,serial,bmc_ip,os_ip,bmc_mac"; printf '%s,\n' "$@"; } > "$f"; }
X=127.0.0.1:
rs RK25A01  "1,compute,ZT25411,${L}43,10.20.1.11" "2,compute,ZT25412,${L}44,10.20.1.12" "3,compute,ZT25413,${L}45,10.20.1.13" \
            "19,switch,ZTSW01,${L}46,10.20.1.219" "21,pmc,ZTPMC01,${L}47,"
rs RK25A10  "1,compute,ZT30001,${L}48,10.20.1.31" "21,pmc,ZTPMC10,${L}49,"           # the rack that "RK25A1" must not hit
rs RKDEAD   "1,compute,ZTDEAD1,${X}9,10.20.1.91" "2,compute,ZTDEAD2,${X}8,10.20.1.92" "19,switch,ZTSWDEAD,${X}7,10.20.1.94" "21,pmc,ZTPMCDEAD,${X}6,"
rs RKMISC   "1,compute,ZTNOOS,${L}50,10.20.1.93" "2,compute,ZTVER,${L}51,10.20.1.95" "3,compute,ZTNODRV,${L}52,10.20.1.96" "4,compute,ZTNOBMC,,10.20.1.97"
rs RKSWONLY "19,switch,ZTSW02,${L}53,10.20.1.229"
rs RKNEW    "1,compute,ZTDUP,${L}54,10.20.1.41" "2,compute,ZTGOOD,${L}55,10.20.1.42" "3,compute,ZTSAME,${L}56,10.20.1.43" "4,switch,ZTINV,${L}57,10.20.1.44" \
            "5,compute,ZTGOOD2,${L}59,10.20.1.45" "6,switch,ZTSW03,${L}60,10.20.1.46" "21,pmc,ZTPMCD,${L}58,"
rs RKPMC    "21,pmc,ZTPMCX,${L}63,"
rs RKSH2    "1,compute,ZTSH1,${L}74,10.20.1.81" "22,pmc,ZTSHB,${L}73," "21,pmc,ZTSHA,${L}72,"      # two power shelves (listed out of slot order)
rs RKSHF    "21,pmc,ZTSHD,${X}1," "22,pmc,ZTSHE,${L}75,"                                    # the first power shelf does not answer
rs RKSHN    "21,pmc,ZTSHF,${L}76," "22,pmc,ZTSHG,${L}77,"      # the update finishes, but no version changes
rs RKSHQ    "21,pmc,ZTSHH,${L}78," "22,pmc,ZTSHI,${L}79,"      # no task to follow and no version changes
rs RKSHT    "21,pmc,ZTSHJ,${L}80," "22,pmc,ZTSHK,${L}81,"      # no task to follow, but the version changes
rs RKSHL    "21,pmc,ZTSHL,${L}82," "22,pmc,ZTSHM,${L}83,"      # the new version shows up late
rs RKFW     "1,compute,ZTFW1,${L}84,10.20.1.101" "2,compute,ZTFW2,${L}85,10.20.1.102" "3,compute,ZTFW3,${L}86,10.20.1.103" "4,compute,ZTFW4,${L}87,10.20.1.104" \
            "5,compute,ZTFW5,${L}88,10.20.1.105" "6,compute,ZTFW6,${L}91,10.20.1.106" "7,compute,ZTFW7,${L}94,10.20.1.107" \
            "8,compute,ZTFW8,${L}42,10.20.1.108" "21,pmc,ZTSHW,${L}96,"      # changed, unchanged, BMC restarts, entry missing, 4 x runs until released
rs RKRES    "1,compute,ZTRES1,${L}97,10.20.1.111" "2,compute,ZTRES2,${L}98,10.20.1.112" "3,compute,ZTRES3,${L}99,10.20.1.113" "4,compute,ZTRES4,${L}41,10.20.1.114" \
            "5,compute,ZTRES5,${L}40,10.20.1.115"                       # afterwards: a version is null, a new entry; before: an empty list; image refused; task fails
rs RKJOB    "1,compute,ZTJOB1,${L}95,10.20.1.116" "21,pmc,ZTSHN,${L}89," "22,pmc,ZTSHO,${L}90,"      # the update runs until the test releases it
rs RKSH1    "21,pmc,ZTSHP,${L}92," "22,pmc,ZTSHR,${L}93,"      # for updates of a single shelf
# placeholders (N/A, -, 0.0.0.0, none) are not addresses: these servers do not clash with each other
rs RKNA     "1,compute,ZTNA1,${L}64,N/A" "2,compute,ZTNA2,${L}65,-" "3,compute,ZTNA3,${L}66,0.0.0.0" "4,compute,ZTNA4,${L}67,N/A" \
            "19,switch,N/A,${L}68,10.20.1.71" "20,switch,none,${L}69,10.20.1.72" "21,pmc,-,${L}70,"
# outdated: ZTDUP and ZTPMCD have moved; the IPs of ZTGOOD (BMC), ZTGOOD2 (OS), ZTSW03 (BMC) and ZTPMCX (BMC) now belong to other devices
rs RKOLD    "5,compute,ZTDUP,${X}4,10.20.1.41" "21,pmc,ZTPMCD,${X}3," "7,compute,ZTSTALE,${L}55,10.20.1.60" "8,compute,ZTOSOLD,${X}2,10.20.1.45" \
            "9,switch,ZTSWOLD,${L}60,10.20.1.61" "22,pmc,ZTPMCY,${L}63," "10,compute,ZTNA5,${L}71,N/A"
[ ! -e "$W/sctl/case_ok" ] || { rs RKCASE "1,compute,ZTCASE1,${L}61,10.20.1.51"; rs rkcase "1,compute,ZTCASE2,${L}62,10.20.1.52"; }
{ echo "rack,slot,type,serial,bmc_ip,os_ip,bmc_mac"; echo "RKNEW,3,compute,ZTSAME,${L}56,10.20.1.43,"; echo "RKNEW,4,switch,ZTINV,${X}5,10.20.1.44,"; echo "RKX,1,compute,ZTNA6,${L}71,-,"; } > "$W/sctl/inv.csv"
mkdir -p "$W/scan/assembly"; echo "scan of ZT254110" > "$W/scan/assembly/ZT254110.txt"; echo "scan of ZT25411" > "$W/scan/assembly/2026_zt25411_a.txt"
touch -d '2020-01-01' "$W/scan/assembly/2026_zt25411_a.txt"                          # older than the file of the similar serial
cat > "$W/sctl/sctl.env" <<EOF
BMC_USER=root
BMC_PASS=secret
OS_PASS=ospw
RACKSCAN_DIR="$W/sctl/rackscans"
INVENTORY="$W/sctl/inv.csv"
FW_DIR="$W/sctl/firmware"
COLLECT_DIR="$W/collect"
MULTI_STAGGER=0
XGMI_HANG_CODES="0xB2"
ZTSA701_ATTRS='{"SmtMode":"Disabled","XgmiSpeed":"32G"}'
CPER_DECODE_CMD="cper-convert to-json {FILE}"
EOF
cat > "$W/sctl/sctl2.env" <<EOF
. "$W/sctl/sctl.env"
CPLD_DUMP_CMD="cat /proc/cpld"
EAM_LOG_CMD="eamtool logs"
AMC_JOURNAL_CMD="ssh root@amc journalctl -n {N}"
AUTORUN_CMD="/opt/autorun"
INBAND_UPDATE_CMDS="update one; update two"
SCAN_DIR="$W/scan"
AINIC_EXPECTED=8
NVME_EXPECTED=8
EOF
cat > "$W/sctl/sctl3.env" <<EOF
. "$W/sctl/sctl.env"
LOG_DIRS="/os/logs /os/zc/"
EOF
cat > "$W/sctl/sctl4.env" <<EOF
. "$W/sctl/sctl.env"
LOG_DIRS="/os/logs /os/*"
EOF
cat > "$W/sctl/sctl5.env" <<EOF
. "$W/sctl/sctl.env"
AC_CYCLE_CMD="touch '$W/ac-on'; until [ -e '$W/ac-go' ]; do sleep 0.2; done"
EOF
cat > "$W/sctl/sctl6.env" <<EOF
. "$W/sctl/sctl.env"
FW_HOLD_MINUTES=0
EOF
cat > "$W/sctl/sctl7.env" <<EOF
. "$W/sctl/sctl.env"
FW_JOB_DIR="$W/sctl/inv.csv"
EOF
chmod 600 "$W/sctl/"*.env
# The server OS's test logs for "sctl logs": the ssh stub runs those commands here, /os/... = $W/os/...
mkdir -p "$W/os/logs/ZT25411_gpu_stress_old.log" "$W/os/zc" "$W/os/logsX" "$W/os/secret" && cd "$W/os" && {
  printf 'GPU stress\nRESULT: PASS\n' > logs/ZT25411_gpu_stress_PASS_20261201.log; touch -d '2026-12-01' logs/ZT25411_gpu_stress_PASS_20261201.log
  printf 'GPU stress\nGPU3 ECC error\nRESULT: FAIL\n' > logs/ZT25411_gpu_stress_FAIL_20261215.log; touch -d '2026-12-15' logs/ZT25411_gpu_stress_FAIL_20261215.log
  printf 'GPU stress\n(interrupted)\n' > logs/ZT25411_gpu_stress_20261210.log; touch -d '2026-12-10' logs/ZT25411_gpu_stress_20261210.log
  printf 'other server\n' > logs/ZT25412_gpu_stress_PASS_20261220.log; touch -d '2026-12-20' logs/ZT25412_gpu_stress_PASS_20261220.log
  touch -d '2026-12-30' logs/ZT25411_gpu_stress_old.log                         # a folder that matches the pattern
  printf 'zc report\n' > zc/ZT25411_ZC_Report_prezc_PASS.csv; printf 'not a log dir\n' > logsX/ZT25411_x.log
  printf 'root:SECRET-HASH:19000\n' > secret/shadow
  # links: one that stays in LOG_DIRS, one that leads out (only where real symlinks can be made: on Windows needs Developer Mode)
  MSYS=winsymlinks:nativestrict ln -s ZT25411_gpu_stress_FAIL_20261215.log logs/ZT25411_in_link.log && MSYS=winsymlinks:nativestrict ln -s ../secret/shadow logs/ZT25411_evil.log \
    && MSYS=winsymlinks:nativestrict ln -s ../secret logs/ZT25411_evildir && [ -L logs/ZT25411_evil.log ] && touch "$W/link_ok"; } >/dev/null 2>&1
cd "$W"
# ---- stubs. Each writes its arguments to $SCTL_CALLS, so a test can check what was really sent
cat > "$W/bin/ipmitool" <<'EOF'
#!/usr/bin/env bash
a="$*"; echo "ipmitool $a" >> "${SCTL_CALLS:-/dev/null}"
case "$a" in *"-H 127.0.0.1:"[1-9]" "*) IPMI_PASSWORD="";; esac      # does not answer
[ "$IPMI_PASSWORD" = secret ] || { echo "Error: Unable to establish IPMI v2 / RMCP+ session" >&2; exit 1; }
case "$a" in
  *"chassis power status"*) echo "Chassis Power is on";;
  *"chassis status"*) printf 'System Power         : on\nPower Overload       : false\nLast Power Event     : \n';;
  *"chassis power"*) echo "Chassis Power Control: ${a##* }";;
  *"lan print"*) printf 'IP Address Source       : DHCP Address\nIP Address              : 10.10.1.11\nSubnet Mask             : 255.255.0.0\nMAC Address             : aa:bb:cc:00:00:01\nDefault Gateway IP      : 10.10.0.1\n';;
  *"fru print 85"*) printf 'FRU Device Description : FRU_85\n Board Mfg             : ZT\n Board Extra           : REV-B\n Board Extra           : PCBA-1234\n';;
  *"fru print"*) printf 'FRU Device Description : Builtin FRU Device (ID 0)\n Product Serial        : ZT25411\n';;
  *"sel elist"*) echo "   1 | 12/15/2026 | 09:59:01 | Processor CPU0_Status | IERR | Asserted";;
  *"sdr type Temperature"*) printf 'EAM0 Temp        | 30h | ok  | 7.1 | 91 degrees C\nCPU0 Temp        | 31h | ok  | 3.1 | 54 degrees C\n';;
  *"sdr elist"*) printf 'CPU0 Temp        | 31h | ok  | 3.1 | 54 degrees C\nLeak_ColdPlate0  | 40h | ok  | 7.1 | 0x00\nEAM0_Status      | 41h | ok  | 7.1 | Device Present\n';;
  *"mc info"*) printf 'Firmware Revision         : 2.14\nAux Firmware Rev Info     : \n';;
  *"mc reset cold"*) echo "Sent cold reset command to MC";;
  *"bootparam get 5"*) printf 'Boot parameter 5 is valid/unlocked\n Boot Flags :\n   - Boot Flag Invalid\n';;
  *) echo "[stub ipmitool] $a";;
esac
EOF
cat > "$W/bin/ping" <<'EOF'
#!/usr/bin/env bash
for x in "$@"; do h="$x"; done; echo "ping $h" >> "${SCTL_CALLS:-/dev/null}"
[ -z "$PING_DOWN" ] || exit 1
case "$h" in 10.9.9.9|127.0.0.1:[1-9]|10.20.1.9[0-4]) exit 1;; esac; exit 0
EOF
# no real waiting, except for the short pauses of a view that waits for its update to start
cat > "$W/bin/sleep" <<'EOF'
#!/usr/bin/env bash
case "$1" in 0.*) PATH=/usr/bin:/bin; exec sleep "$1";; esac
EOF
printf '#!/usr/bin/env bash\necho "b ${KILL_USER:-false}"\n' > "$W/bin/busctl"      # KillUserProcesses of the jump host
# Git Bash has no setsid and flock (util-linux). These make the same system calls
command -v setsid >/dev/null || cat > "$W/bin/setsid" <<'EOF'
#!/usr/bin/env perl
use POSIX (); POSIX::setsid(); exec { $ARGV[0] } @ARGV or exit 127;
EOF
command -v flock >/dev/null || cat > "$W/bin/flock" <<'EOF'
#!/usr/bin/env perl
# flock [-n] [-s|-x] [-w SECONDS] FD      (like on a network drive: -x only when the file is open for writing)
use Fcntl qw(:flock F_GETFL); my ($mode, $nb, $wait) = (LOCK_EX, 0, 0);
while (@ARGV && $ARGV[0] =~ /^-(\w)$/) { shift; if ($1 eq "s") { $mode = LOCK_SH } elsif ($1 eq "n") { $nb = 1 } elsif ($1 eq "w") { $nb = 1; $wait = shift } }
open(my $f, "<&=", $ARGV[0]) or exit 65; exit 65 if $mode == LOCK_EX && !(fcntl($f, F_GETFL, 0) & 3); exit(flock($f, $mode) ? 0 : 66) unless $nb;
my $end = time + $wait; while (1) { exit 0 if flock($f, $mode | LOCK_NB); exit 1 if time >= $end; select(undef, undef, undef, 0.1); }
EOF
cat > "$W/bin/sshpass" <<'EOF'
#!/usr/bin/env bash
[ "$1" = -e ] && shift; exec "$@"
EOF
cat > "$W/bin/ssh" <<'EOF'
#!/usr/bin/env bash
for x in "$@"; do c="$x"; done; echo "ssh $*" >> "${SCTL_CALLS:-/dev/null}"
case "$*" in
  *@127.0.0.1:[1-9]\ *|*@10.20.1.9[0-4]\ *) echo "ssh: connect to host: No route to host" >&2; exit 255;;
  *@10.20.1.95\ *"uname -r"*"modinfo"*"rocm"*) echo "6.8.0-45|6.9.9|6.4.1|25.1.0"; exit;;      # another amdgpu version
  *@10.20.1.96\ *"uname -r"*"modinfo"*"rocm"*) echo "6.8.0-45|-|6.4.1|25.1.0"; exit;;          # no amdgpu driver
esac
case "$c" in
  *"/os/"*) cd "$(dirname "$0")/.." && bash -c "${c//\/os\//os/}" | sed 's|^os/|/os/|'; exit "${PIPESTATUS[0]}";;   # sctl logs: the fake log folders in work/os
  *"uname -r"*"modinfo"*"rocm"*) echo "6.8.0-45|6.10.5|6.4.1|25.1.0";;
  *"lspci -nn -d 1dd8"*) printf 'PCI devices:\n41:00.0 Ethernet controller [0200]: Pensando Systems DSC Ethernet Controller [1dd8:1002]\nc1:00.0 Ethernet controller [0200]: Pensando Systems DSC Ethernet Controller [1dd8:1002]\n\nNetwork ports (ionic driver):\n  enp65s0np0   up     version: 25.1.0 firmware-version: 1.2.3\n';;
  *"nvme list"*) printf 'Node  SN  Model\n/dev/nvme0n1  S1  SAMSUNG MZ\n/dev/nvme1n1  S2  SAMSUNG MZ\n';;
  *journalctl*) printf 'Dec 15 10:00:01 bmc systemd[1]: Started phosphor-ipmi-host\nDec 15 10:00:02 bmc kernel: aspeed-i2c 1e78a080.i2c-bus: timeout\n';;
  *"tail -n"*) printf 'BIOS POST ok\nLinux version 6.8.0\nlogin:\n';;
  *"i2cdetect -l"*) printf 'i2c-0  i2c  1e78a080.i2c-bus  I2C adapter\ni2c-1  i2c  1e78a100.i2c-bus  I2C adapter\n';;
  *hostname*) printf 'node1\nens1   UP  10.20.1.11/16\n\nUSB drives:\nNAME TRAN SIZE MODEL SERIAL\nsda  usb  29G  Ultra  4C53\n\nUSB network (BMC host interface):\n  none\n';;
  *lscpu*) printf 'Model name: AMD EPYC 9575F\nStepping: 0\n';;
  *) echo "[stub ssh] $c";;
esac
EOF
cat > "$W/bin/cper-convert" <<'EOF'
#!/usr/bin/env bash
echo '{"header":{"severity":{"name":"Fatal"},"sectionCount":1,"timestamp":"2026-12-15T09:59:00"},"sectionDescriptors":[{"sectionType":{"type":"AMD Processor Specific"},"severity":{"name":"Fatal"}}]}'
EOF
chmod +x "$W/bin/"*
echo "$W"
