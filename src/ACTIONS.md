# Technician menu → Server Console

Each of the 62 items from the old technician menu, the category button and action it became, the `sctl` command the console sends to the jump host, what that command does, and which `sctl.env` setting it still needs. ⚠ = asks "Are you sure?" first and names the target.

**Not buttons:** 50 / 51 *Set Environment* — every Servers / Rack SN box remembers each technician's last entry, and `rack:<RACK SN>` in a Servers box means every server in that rack. 62 *Exit* — close the browser tab.

**sctl.env setting:** a plain name (e.g. `CPLD_DUMP_CMD`) is **required**: the action prints `NOT CONFIGURED` (exit code 4) until it is filled in. These are in-house tools and file locations that are not standard; copy the exact commands from the old menu script. Names marked *optional*, *verify* or *if ...* work without it but may need tuning for this platform. — = nothing site-specific.

| # | Category | Action | Command sent | What it runs | sctl.env setting | |
|---|---|---|---|---|---|---|
| 1 | Server info | Check IPs (BMC, OS, USB drive) | `sctl ips {server}` | `ping`; `ipmitool lan print 1`; OS `ip -br addr`, `lsblk` (USB) | — |  |
| 2 | Test run | View server STDOUT (console) | `sctl console {server} {lines} {follow}` | BMC `tail [-F] /var/log/obmc-console.log` | CONSOLE_LOG (if not OpenBMC default) |  |
| 3 | Test run | Autorun server | `sctl autorun {server}` | OS `nohup <autorun> &` | AUTORUN_CMD, AUTORUN_LOG | ⚠ |
| 3 | Test run | Follow autorun log | `sctl autorun-log {server} {lines}` | OS `tail -F <autorun log>` | AUTORUN_LOG |  |
| 4 | Firmware | Check firmware versions | `sctl fw-list {server}` | Redfish `UpdateService/FirmwareInventory`; `ipmitool mc info` | — |  |
| 5 | Health & sensors | Check sensors (IPMI, Redfish) | `sctl sensors {server} {source}` | `ipmitool sdr elist`; Redfish `Chassis/*/Sensors` | — |  |
| 6 | Server info | Check assembly scan | `sctl scan assembly {server}` | reads scan record | SCAN_DIR or SCAN_CMD_assembly / SCAN_CMD_offline |  |
| 7 | Server info | Check offline scan | `sctl scan offline {server}` | reads scan record | SCAN_DIR or SCAN_CMD_assembly / SCAN_CMD_offline |  |
| 8 | Server info | Check FRU (IPMI, Redfish) | `sctl fru {server} {source}` | `ipmitool fru print`; Redfish `Systems/*`, `Chassis/*` | — |  |
| 9 | Boot, POST & BIOS | No POST diagnostics | `sctl nopost {server}` | chassis status, BootProgress, POST codes, `sel elist last 25`, BMC `journalctl -p err` | — |  |
| 10 | Logs & error records | Check boot logs (BMC journalctl) | `sctl bmc-journal {server} {which} {lines}` | BMC `journalctl` (errors / this boot / latest) | — |  |
| 11 | Logs & error records | Get AMC journalctl | `sctl amc-journal {server} {lines}` | site command run on the BMC | AMC_JOURNAL_CMD |  |
| 12 | Boot, POST & BIOS | Check boot options | `sctl boot-show {server}` | `ipmitool chassis bootparam get 5`; Redfish `Boot` | — |  |
| 12 | Boot, POST & BIOS | Change boot device | `sctl boot-set {server} {target} {mode}` | Redfish PATCH `Boot.BootSourceOverrideTarget/Enabled` | — | ⚠ |
| 13 | Power & resets | Power status | `sctl power {server} status` | `ipmitool chassis power status\|on\|off\|soft\|cycle`; AC = Redfish `Chassis.Reset PowerCycle` | AC_CYCLE_CMD (only if AC cycle needs PDU/PMC) |  |
| 13 | Power & resets | Power on | `sctl power {server} on` | `ipmitool chassis power status\|on\|off\|soft\|cycle`; AC = Redfish `Chassis.Reset PowerCycle` | AC_CYCLE_CMD (only if AC cycle needs PDU/PMC) | ⚠ |
| 13 | Power & resets | Power off (hard) | `sctl power {server} off` | `ipmitool chassis power status\|on\|off\|soft\|cycle`; AC = Redfish `Chassis.Reset PowerCycle` | AC_CYCLE_CMD (only if AC cycle needs PDU/PMC) | ⚠ |
| 13 | Power & resets | Graceful shutdown | `sctl power {server} soft` | `ipmitool chassis power status\|on\|off\|soft\|cycle`; AC = Redfish `Chassis.Reset PowerCycle` | AC_CYCLE_CMD (only if AC cycle needs PDU/PMC) | ⚠ |
| 13 | Power & resets | DC cycle | `sctl power {server} dc-cycle` | `ipmitool chassis power status\|on\|off\|soft\|cycle`; AC = Redfish `Chassis.Reset PowerCycle` | AC_CYCLE_CMD (only if AC cycle needs PDU/PMC) | ⚠ |
| 13 | Power & resets | AC cycle | `sctl power {server} ac-cycle` | `ipmitool chassis power status\|on\|off\|soft\|cycle`; AC = Redfish `Chassis.Reset PowerCycle` | AC_CYCLE_CMD (only if AC cycle needs PDU/PMC) | ⚠ |
| 14 | Firmware | CPLD dump | `sctl cpld-dump {server}` | site command on the BMC; saved to sctl-collect | CPLD_DUMP_CMD |  |
| 15 | Firmware | Update BMC / BIOS / CPLD | `sctl fw-update {server} {image}` | Redfish `MultipartHttpPushUri` upload + task polling, then reads the versions back: "confirmed" only when one changed. Runs on the jump host by itself | FW_TARGET_* (CPLDs likely need it); images in FW_DIR | ⚠ |
| 16 | Firmware | Update AMC | `sctl fw-update {server} {image}` | Redfish `MultipartHttpPushUri` upload + task polling, then reads the versions back: "confirmed" only when one changed. Runs on the jump host by itself | FW_TARGET_* (CPLDs likely need it); images in FW_DIR | ⚠ |
| 17 | Firmware | Update PMC (power shelf) | `sctl rack-fw-update {rack} {image} {shelf}` | same upload, to the rack's power shelf controller(s): `all` = one shelf after the other, the next one only when this one is back and answering, and "confirmed" only when a version changed; stops when a shelf fails or gives no result (a shelf that is back but shows no new version counts as failed, and the next one is still updated). Runs on the jump host by itself | FW_TARGET_pmc / FW_TARGET_psu; PMC login | ⚠ |
| 18 | Firmware | Update PSUs (power shelf) | `sctl rack-fw-update {rack} {image} {shelf}` | same upload, to the rack's power shelf controller(s): `all` = one shelf after the other, the next one only when this one is back and answering, and "confirmed" only when a version changed; stops when a shelf fails or gives no result (a shelf that is back but shows no new version counts as failed, and the next one is still updated). Runs on the jump host by itself | FW_TARGET_pmc / FW_TARGET_psu; PMC login | ⚠ |
|  | Firmware | Follow a firmware update | `sctl fw-follow {server or rack}` | lists the updates in FW_JOB_DIR and shows the running one until it ends. A rack: its servers and its power shelves | FW_JOB_DIR (shared install) |  |
|  | Firmware | Stop after the current power shelf | `sctl rack-fw-stop {rack}` | tells a running PMC / PSU update not to start on the next shelf | FW_JOB_DIR (shared install) | ⚠ |
| 19 | Power & resets | Reset BMC | `sctl bmc-reset {server}` | `ipmitool mc reset cold`, waits for ping | — | ⚠ |
| 20 | Power & resets | Reset AMC | `sctl amc-reset {server}` | Redfish `Manager.Reset GracefulRestart` on the AMC | — | ⚠ |
| 21 | AINIC & devices | List I2C devices | `sctl i2c {server} {bus}` | BMC `i2cdetect -l` / `i2cdetect -y N` | — | ⚠ |
| 22 | Server info | Check CPU revision | `sctl cpu-rev {server}` | Redfish `Systems/*/Processors` (ProcessorId); OS `lscpu` | — |  |
| 23 | Health & sensors | Leak detection | `sctl leak {server}` | Redfish `ThermalSubsystem/LeakDetection/LeakDetectors`; `sdr elist \| grep -i leak` | — |  |
| 24 | Health & sensors | Check EAM state | `sctl eam-state {server}` | Redfish resources named like EAM; IPMI EAM sensors | EAM_REGEX (verify naming) |  |
| 25 | Health & sensors | Check EAM thermal | `sctl eam-thermal {server}` | Redfish temperature sensors named like EAM | EAM_REGEX (verify naming) |  |
| 26 | Health & sensors | Check AMC | `sctl amc {server}` | Redfish `Managers/<amc>` | AMC_MANAGER (auto-found if named *amc*) |  |
| 27 | AINIC & devices | Check AINIC (Vulcano) cards | `sctl ainic {server}` | OS `lspci -d 1dd8:` (Pensando), LnkSta, ionic ports | AINIC_EXPECTED (optional) |  |
| 28 | Boot, POST & BIOS | Check POST codes for XGMI hang | `sctl postcodes {server} {count}` | Redfish `LogServices/PostCodes/Entries` (latest boot) | XGMI_HANG_CODES for a verdict |  |
| 29 | Test run | Check test route | `sctl test-route {server}` | site command | TEST_ROUTE_CMD |  |
| 30 | Health & sensors | Leak monitoring (multiple servers) | `sctl leak-watch {interval} {servers}` | repeats `leak` per server until Stop | — |  |
| 31 | Server info | Redfish discovery | `sctl rf-discover {server}` | Redfish service root + member collections | — |  |
| 32 | Firmware | In-band update commands | `sctl fw-inband {server}` | prints commands only | INBAND_UPDATE_CMDS |  |
| 33 | Firmware | Compare CPLD dump | `sctl cpld-compare {server} {other}` | two fresh dumps (or golden) + `diff -u` | CPLD_DUMP_CMD, CPLD_GOLDEN |  |
| 34 | Server info | Check CFGOWNER | `sctl cfgowner {server}` | Redfish `Systems/*/Bios` attributes matching `cfg.?owner` | CFGOWNER_REGEX (verify name) |  |
| 35 | Logs & error records | Download all AMC CPER files | `sctl cper-get {server}` | Redfish LogServices entries with CPER `AdditionalDataURI` → files | — |  |
| 36 | Logs & error records | Decode the CPER files | `sctl cper-decode {server}` | `cper-convert to-json` (libcper) per file | CPER_DECODE_CMD if not libcper |  |
| 37 | Logs & error records | Collect EAM logs | `sctl eam-logs {server}` | site command on the BMC; saved to sctl-collect | EAM_LOG_CMD |  |
| 38 | AINIC & devices | AINIC full diagnostics | `sctl ainic-diag {server}` | `ainic` + `dmesg \| grep ionic` + vendor tool | AINIC_DIAG_CMD |  |
| 39 | Multi-server checks | Get latest status of servers | `sctl status {servers}` | ping, power, health, BootProgress, last SEL; parallel table | — |  |
| 40 | Rack operations | Get rack scan | `sctl rackscan {rack}` | reads `rackscans/<RACK>.csv` (or RACKSCAN_CMD) | RACKSCAN_DIR / RACKSCAN_CMD |  |
| 41 | Rack operations | Check rack PMC / PSU | `sctl rack-power {rack} {shelf}` | Redfish `PowerSubsystem/PowerSupplies` on each chosen power shelf controller, with a summary | PMC_USER / PMC_PASS if different |  |
| 42 | Rack operations | Check rack switch trays | `sctl rack-switches {rack}` | ping + Redfish system info per switch tray BMC | SWITCH_USER / SWITCH_PASS if different |  |
| 43 | Rack operations | Create ARC json file | `sctl arc-json {rack}` | JSON from the rack scan (generic layout) | ARC_JSON_CMD if ARC needs its own format |  |
| 44 | Rack operations | Check NVMes of all servers | `sctl rack-nvme {rack}` | OS `nvme list` per server, table | NVME_EXPECTED (optional) |  |
| 45 | Rack operations | Check node / switch trays | `sctl rack-trays {rack}` | ping + power per tray, table | — |  |
| 46 | Rack operations | AC cycle servers from rack scan | `sctl rack-ac-cycle {rack}` | `power-multi ac-cycle rack:<SN>` | — | ⚠ |
| 47 | Power & resets | AC cycle a list of servers | `sctl power-multi ac-cycle {servers}` | `power` per server, staggered, then a status table | — | ⚠ |
| 48 | Power & resets | DC cycle a list of servers | `sctl power-multi dc-cycle {servers}` | `power` per server, staggered, then a status table | — | ⚠ |
| 49 | Rack operations | AC cycle switch trays | `sctl switch-ac-cycle {switch_ips}` | Redfish `Chassis.Reset PowerCycle` on each switch tray BMC | SWITCH_AC_CYCLE_CMD (if done another way) | ⚠ |
| 52 | Multi-server checks | Check server IPs | `sctl ips-multi {servers}` | ping BMC/OS; parallel table | — |  |
| 53 | Multi-server checks | Check server FWs | `sctl fw-multi {servers}` | FirmwareInventory per server; odd versions marked * | — |  |
| 54 | Multi-server checks | Check server drivers | `sctl drivers-multi {servers}` | OS `uname -r`, `modinfo amdgpu/ionic`, ROCm version; odd marked * | DRIVER_EXTRA_CMD (optional) |  |
| 55 | Boot, POST & BIOS | Change boot to BIOS | `sctl boot-bios {server} {when}` | Redfish PATCH Boot → `BiosSetup` Once; optional power cycle | — | ⚠ |
| 56 | Server info | Check FRU 85 Board Extra | `sctl fru85 {server}` | `ipmitool fru print 85` → Board Extra lines | — |  |
| 57/58 | Boot, POST & BIOS | Change OCI BIOS setting ZTSA-701 | `sctl ztsa701 apply {servers}` | Redfish GET `Bios` / PATCH `Bios/Settings` | ZTSA701_ATTRS (from the ZTSA-701 doc) | ⚠ |
| 59 | Boot, POST & BIOS | Check OCI BIOS setting ZTSA-701 | `sctl ztsa701 check {servers}` | Redfish GET `Bios` / PATCH `Bios/Settings` | ZTSA701_ATTRS (from the ZTSA-701 doc) |  |
| 60 | Firmware | asiccc tool - check FW / drivers | `sctl asiccc {servers}` | site tool per server | ASICCC_CMD |  |
| 61 | Help & setup | Help: list all actions | `sctl help` | lists actions | — |  |
|  | Help & setup | Check the helper setup | `sctl selftest` | checks tools, logins, folders, empty settings | — |  |
|  | Troubleshoot tab (not a button) | Find / read a unit's test logs | `sctl logs {server} list {pattern}` · `sctl logs {server} cat {file}` | OS `ls -1t` (newest first) / `cat` of one file; only inside LOG_DIRS, links are followed and checked again | LOG_DIRS |  |

`{server}` = serial, BMC IP or OS IP (looked up in the rack scans). `{servers}` = one or more, or `rack:<SN>`. `{shelf}` = `all` (default), or one power shelf of the rack: its number (1, 2, ... in slot order), serial or BMC IP. Exit codes: 0 OK · 1 a check found a problem · 2 bad input / not found · 3 BMC or host did not answer · 4 not configured. With many servers the exit code is the highest of them all.

**How targets are found.** `{rack}` and `rack:<SN>` must be the full rack name: the file `rackscans/<SN>.csv` (upper/lower case does not matter). A partial name is refused and similar rack names are listed. A serial or IP that appears in more than one rack scan / the inventory with a different rack, serial, BMC IP or OS IP is refused — and so is a server whose BMC IP or OS IP is also listed for a different device (switch trays and power shelves too) — and the scans that disagree are listed with their dates: remove or refresh the outdated scan. Power, firmware and BIOS actions on several servers look up every server first and do **nothing** if one of them is unknown or unclear. Read-only tables still show the other servers and mark that one as skipped.

**Firmware updates run on their own.** The update is a separate process on the jump host that writes to `FW_JOB_DIR/<time>-<number>/log`; the page only watches. Closing the page, Stop, a lost connection or a time limit end the view, not the update (except on a jump host with KillUserProcesses=yes: `sctl selftest` warns about it). While it runs, a second update of the same BMC is refused, and so are power off / on / cycle, BMC and AMC reset and a restart to BIOS of that server; in a list, one such server stops the action for all of them. A server and the power shelves of its rack are never updated at the same time, and while the shelves are updated no AC cycle runs in that rack (power off / on of its servers does). The other way round, no update starts while a power or reset action runs on that server. An update that ends without a clear result (e.g. the jump host restarted, or the BMC stopped answering) is shown as NO RESULT or "LEAVE ITS POWER ON", never as finished, and the same actions stay refused for FW_HOLD_MINUTES (30). All this only covers Server Console, and only updates in the same FW_JOB_DIR: all technicians have to share one.

**Unreachable is never OK.** When a BMC or OS does not answer, the action says *unreachable* and exits 3: no "0 found", no "Saved", no "All servers match.". Tables (status, IPs, trays, NVMe, firmware, drivers) say how many servers did not answer or were not checked.
