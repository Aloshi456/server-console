# Gaps: read this before you test Server Console v3.6

What to expect if you test the console as it is today, and what still has to be worked on.
Last checked against the code: 23 December 2026, version 3.6.

## In short

- The program works from start to end **against simulated servers**. It has **never run on a real server, BMC or jump host**.
- Many names, addresses, folders and firmware images in it are **examples**. They have to be replaced before a real test means anything.
- 13 of the 68 menu actions answer `NOT CONFIGURED` until someone fills in the site's own commands. That is on purpose, not a bug.
- **Do not make a firmware update or a power action your first real test.** Start with actions that only read. See [Suggested test order](#suggested-test-order).

## Which version are you testing?

| Version | What is real | Good for |
| --- | --- | --- |
| **Test Lab** (`ServerConsole_TestLab.html`, opens in any browser) | Nothing. The servers and their answers are made up. | Looking at every button, the confirm questions and the Troubleshoot steps |
| **Demo** (`START_DEMO.bat`) | The website, sign-in, roles, History and Admin page. The servers are made up, and technical actions only show the command that would run. | Testing with several people, sign-in, the Admin page |
| **App or hosted server, with a real jump host** | Everything. **Buttons do what they say, on real machines.** | The real test, after the setup below |

Never type a real password into the Demo.

## Needed before a real test

On the jump host:

- [ ] `sctl` version 1.1.0 (the one that comes with v3.6) and its settings file `sctl.env`, with the BMC and OS logins
- [ ] One rack scan file (CSV) per rack. Without it a server can't be found by its serial.
- [ ] Firmware images in the firmware folder **and** in the lists in `config.json`. Only images that are in both places can be flashed.
- [ ] With several technicians: one shared `fw-jobs` folder that everyone can write to. Without it, `sctl` can't see the updates of other people.
- [ ] `KillUserProcesses` not set to `yes`. Otherwise a firmware update can be cut off when the page closes.

In `config.json`:

- [ ] The real server address and login name, and the gateway if you use one
- [ ] The real technician names (now "Technician 1" to "Technician 3")

Then run **Help & setup > Check the helper setup**. It lists what is still missing.

## What will not work until it is filled in

### Actions that answer NOT CONFIGURED (exit code 4)

| Category | Action | Setting in `sctl.env` |
| --- | --- | --- |
| Server info | Check assembly scan, Check offline scan | `SCAN_DIR` or the scan commands |
| Boot, POST & BIOS | Check and Change OCI BIOS setting ZTSA-701 | `ZTSA701_ATTRS` |
| Firmware | In-band update commands | `INBAND_UPDATE_CMDS` |
| Firmware | CPLD dump, Compare CPLD dump | `CPLD_DUMP_CMD` (compare also needs a known good dump, `CPLD_GOLDEN`, or a second server) |
| Firmware | asiccc tool | `ASICCC_CMD` |
| Logs & error records | Get AMC journalctl | `AMC_JOURNAL_CMD` |
| Logs & error records | Collect EAM logs | `EAM_LOG_CMD` |
| AINIC & devices | AINIC full diagnostics | `AINIC_DIAG_CMD` |
| Test run | Autorun server | `AUTORUN_CMD` |
| Test run | Check test route | `TEST_ROUTE_CMD` |

"Check POST codes for XGMI hang" does run, but gives no verdict until `XGMI_HANG_CODES` is filled in.

### Examples that look real

- **All firmware images** in the pick lists are marked EXAMPLE.
- **Troubleshoot tests:** the "Rack hardware test" is an example, and three of the four log-file tests look in `/EXAMPLE/...` folders. The log-file tests also need `LOG_DIRS`.
- **Fix steps and failure rules** in Troubleshoot are examples until engineers have confirmed them. Don't repair a real server by them yet.
- **Engineers** for escalated cases: the list is empty.

## Behaviour that may surprise you

### Firmware updates

- **An update goes on when you close the page or press Stop.** Only your view ends. Find it again with **Firmware > Follow a firmware update**.
- **An update of one server can't be stopped from the console.** For a rack's power shelves, "Stop after the current power shelf" lets the current shelf finish and skips the rest.
- **"NOT confirmed" does not always mean it failed.** You also see it when you flash the version that is already there, or when a BIOS or CPLD only takes the new version after a restart. Look at "Check firmware versions".
- **"LEAVE ITS POWER ON" is serious.** The BMC may still be writing. Power, reset and update actions on that server are refused for 30 minutes.
- **The protection only covers this console.** It can't stop someone who cuts the power by hand, or who uses another tool.
- While a rack's power shelves are updated, AC cycles and firmware updates of its servers are refused. Normal power on, power off and DC cycle are still allowed.
- **A rack update stops at the first power shelf with a problem,** with one exception: a shelf that is back and answering but shows no new version counts as failed, and the next shelf is still updated.
- After you close the page, History only gets the result of an update if someone opens it with "Follow a firmware update".

### Everything else

- **Other commands stop** when you close or reload the page. Two exceptions: Autorun goes on in the background on the server, and a power cycle or reset that was already sent can't be taken back.
- In hosted mode you are signed out after 15 minutes without mouse or keyboard use. A running command keeps you signed in while the page is open.
- **No action is limited to leads yet.** Every technician who can sign in can flash firmware and cut power.
- Exit codes: `0` OK, `1` a problem was found, `2` refused or bad input, `3` no answer or no clear result, `4` not configured.

### Troubleshoot

- It **does not start a test**. It reads the newest result of a test that has already run.
- It knows **four kinds of logs** so far, built from eight real ones: Server FW Prep for Helios-R and for Helios-M, the ZConform report, and the NC (ANC stress) summaries. For a log of another kind, only a PASS or FAIL in its file name counts. Without that, nothing is recorded.
- It only reads logs on the tested server itself, not on a separate log server.
- To find out which logs it can't read yet, run `run.bat --check-logs FOLDER`.

### Where the Test Lab differs from the real thing

- It refuses a rack name in lower case and the shelf name "ALL". The real helper accepts both.
- With one unknown server in a list of servers to power cycle, the Lab cycles the others. The real helper does nothing at all.
- It does not show an update without a clear result, or the 30-minute protection after it.

## What still has to be worked on

**Prove it on real hardware**

- Every action once against a real server, a real rack and a real power shelf
- Firmware updates that go on after the page is closed, on a real Linux jump host. So far this was only tested with stand-ins on Windows.
- Several technicians, each with their own Linux login, sharing the `fw-jobs` folder

**Engineers and leads**

- The commands for the 13 actions above
- The real firmware images, and which one belongs to which product
- The real fix steps and failure rules, and the names of the engineers for escalated cases
- Which actions only leads may run. The console can already do this, it only has to be decided.
- More kinds of failure logs, and the folders where each test saves them

**IT**

- A Windows server to host it, with a DNS name
- An HTTPS certificate. The console can make its own, but then every PC has to be told to trust it.
- Who may read the BMC login on the jump host

**Not built yet**

- Sign-in with one-time codes (MFA). An account that needs a code can't sign in.
- A link to SFC or other company systems
- Reading logs from a separate log server
- Managing test environments remotely
- Editing the log kinds on the Admin page (now only in `config.json`)
- Cleaning up old `fw-jobs` folders

## Suggested test order

1. **Test Lab:** go through the menu and one Troubleshoot case.
2. **Demo:** two people at once, one as technician and one as admin.
3. **Real, setup only:** Help & setup > Check the helper setup.
4. **Real, reading only, one server:** Check IPs, Check FRU, Check sensors, Power status, Check firmware versions. Compare with what you get by hand.
5. **Real, reading only, one rack:** Get rack scan, Check node / switch trays, Check rack PMC / PSU.
6. **Power, on one spare server:** power off, power on, DC cycle, then AC cycle.
7. **Firmware, on one spare server, with an engineer present.** First with the page open, later with the page closed halfway.
8. **Power shelves last,** on a rack that nobody needs that day.

## What to report

For each problem, write down:

- The version you tested (Test Lab, Demo or real) and the action you pressed
- What you expected and what happened
- The full output: open the run in **History** and press **Download .txt**
- For a wrong answer: what the same check shows when you do it by hand

**Look through the output before you share it.** It can contain serial numbers, IP addresses and names. Never put real logs or passwords in this repository or in a GitHub issue.
