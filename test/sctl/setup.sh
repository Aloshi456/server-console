#!/usr/bin/env bash
# Builds a throwaway fake jump host in ./work (ignored by git).
# Builds a fake jump host around sctl: stub tools on PATH, rack scans, firmware dir, sctl.env.
H="$(cd "$(dirname "$0")" && pwd)"
W="$H/work"; rm -rf "$W"; mkdir -p "$W/bin" "$W/sctl/rackscans" "$W/sctl/firmware/bmc" "$W/sctl/firmware/pmc" "$W/collect"
cp "$1/sctl" "$W/sctl/sctl"; chmod +x "$W/sctl/sctl"
printf 'BMCIMAGE' > "$W/sctl/firmware/bmc/obmc-2.15.0.tar"
printf 'PMCIMAGE' > "$W/sctl/firmware/pmc/pmc-1.1.bin"
{ echo "slot,type,serial,bmc_ip,os_ip,bmc_mac"
  for s in 1 2 3; do echo "$s,compute,ZT2541$s,127.0.0.1:8443,10.20.1.1$s,aa:bb:cc:00:00:0$s"; done
  echo "19,switch,ZTSW01,127.0.0.1:8443,10.20.1.219,aa:bb:cc:00:01:01"
  echo "21,pmc,ZTPMC01,127.0.0.1:8443,,aa:bb:cc:00:02:01"; } > "$W/sctl/rackscans/RK25A01.csv"
cat > "$W/sctl/sctl.env" <<EOF
BMC_USER=root
BMC_PASS=secret
OS_PASS=ospw
RACKSCAN_DIR="$W/sctl/rackscans"
INVENTORY="$W/sctl/none.csv"
FW_DIR="$W/sctl/firmware"
COLLECT_DIR="$W/collect"
MULTI_STAGGER=0
XGMI_HANG_CODES="0xB2"
ZTSA701_ATTRS='{"SmtMode":"Disabled","XgmiSpeed":"32G"}'
CPER_DECODE_CMD="cper-convert to-json {FILE}"
EOF
chmod 600 "$W/sctl/sctl.env"
# ---- stubs
cat > "$W/bin/ipmitool" <<'EOF'
#!/usr/bin/env bash
a="$*"
[ "$IPMI_PASSWORD" = secret ] || { echo "Error: Unable to establish IPMI v2 / RMCP+ session"; exit 1; }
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
for x in "$@"; do h="$x"; done
[ "$h" = 10.9.9.9 ] && exit 1; exit 0
EOF
cat > "$W/bin/sshpass" <<'EOF'
#!/usr/bin/env bash
[ "$1" = -e ] && shift; exec "$@"
EOF
cat > "$W/bin/ssh" <<'EOF'
#!/usr/bin/env bash
for x in "$@"; do c="$x"; done
case "$c" in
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
