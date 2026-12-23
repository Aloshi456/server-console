# Server Console

A click-only web dashboard that lets technicians run predefined Linux test commands on a server by pressing buttons, instead of typing in MobaXterm or an SSH terminal.

> **Status: prototype (v3.6).** One Flask + Paramiko app with two modes: single-user on a technician's Windows PC, or **hosted** on one Windows server where every technician signs in with their own SSH login. Not yet tested against real servers: **testers, read [GAPS.md](GAPS.md) first**, it says what to expect and what still has to be worked on. The final product is a **centrally hosted website, run by the SBI team**, that technicians open in a browser, that the team controls remotely from an admin area, and that integrates with the company's other software systems (via API, export or embedding) so everyone gets central visibility of runs, failures and fixes. This repository holds the prototype that proves the workflow.

## What it does

- **Buttons, not typing.** Every command is whitelisted in `config.json`. Options are dropdowns only, and technicians pick their name from a list (or the Windows login is used).
- **One SSH session** to the configured server, with live streaming output, a Stop button and auto-reconnect.
- **Hosted mode (v3.0).** A `"hosting"` section in `config.json` turns the app into an HTTPS server for many technicians. The sign-in *is* an SSH login (through the gateway) with the technician's own username and password, so access follows their company account; each session has its own SSH connection, History records the signed-in user, passwords stay in memory only, idle sessions end, wrong-password attempts are limited, and unconfirmed or changed SSH host keys are refused. Setup: `src/server/SERVER_SETUP.txt`.
- **Roles and Admin page (v3.1, hosted mode).** Technicians run the buttons; leads also edit buttons, commands and fix steps in the browser and add technicians; admins also give roles, decide who may sign in and read the audit log. Every save is a version you can go back to. Actions can be marked leads-only (`"role": "lead"`). A page that was opened before a change can't run anything until it has loaded the new buttons. Server addresses can only be changed in `config.json`.
- **SSH gateway (jump host).** Like MobaXterm's *Network settings → SSH gateway*: set `server.gateway` and the app logs in to the gateway, tunnels to the server and logs in there. `"auth": "same"` reuses the server login (one password prompt), `"password"` asks for the gateway first, `"key"` uses a key file. A **list** of gateways makes a chain (PC → gateway 1 → gateway 2 → server, up to 5), logged in hop by hop. Every hop's host key is remembered, a drop on any hop reconnects, and errors name the hop that failed.
- **History and audit.** Every run is stored in `history.db` (SQLite): technician, button, options, exact command, output, exit code and time. There is a History tab with CSV export, plus a plain-text `audit.log`.
- **Category buttons (v2.3).** The 62-item technician menu is 11 category buttons (Server info, Health & sensors, Power & resets, Boot/POST/BIOS, Firmware, Logs, AINIC & devices, Test run, Multi-server checks, Rack operations, Help). Each has an **Action** dropdown; every action keeps its own command, inputs, confirm prompt and timeout. Multi-server boxes take a list (or `rack:<RACK SN>`), and server/rack boxes remember each technician's last entry.
- **Jump-host helper `sctl` (v2.3).** The Linux commands behind every action live in one bash script on the jump host (`src/jumphost/sctl`): ipmitool and Redfish to the BMCs, ssh to the BMC / OS. Logins and site-specific commands are in one `sctl.env`; anything not filled in reports `NOT CONFIGURED` instead of guessing. `src/ACTIONS.md` maps every old menu item to its action and command.
- **Guided troubleshooting (v2.3).** Fail log → the technician ticks the **software** and **hardware** actions they did and writes **feedback** → re-test gives the **new log** → the round is classified as Option 1 (same fail log, no improvement), Option 2 (different log, partial improvement) or Option 3 (failure mode resolved). Re-testing is locked until an action is ticked and feedback is written. After `max_rounds` rounds without a fix the case escalates to an engineer. Every round (actions, feedback, outcome, logs) is exportable as CSV.
- **Reads validation logs (v3.2).** For logs with one `SUCCESS:` / `FAILED: <check> value [found] ... expected [a|b]` line per check, the Troubleshoot tab lists the failed checks with found and expected values, and rounds are compared by failed check, not by text. `troubleshooting.failure_rules` maps words in a check's name to a kind of failure and the fix steps to suggest (editable on the Admin page). Long logs are cut to the failures and the end; History keeps the complete output.
- **Several power shelves per rack (v3.4).** "Update PMC", "Update PSUs" and "Check rack PMC / PSU" cover every power shelf of a rack (`all`), or one shelf by its number, serial or BMC IP. Updates go one shelf at a time and stop at the first problem. The jump host needs the new `sctl`.
- **Self-made HTTPS certificate (v3.4, hosted mode).** `--make-cert` makes a 2-year certificate and prints its thumbprint; the end date is shown at every start, and a warning goes to the console and audit log from 30 days before. `src/server/TRUST_CERTIFICATE.txt` shows technicians how to trust it on their PC.
- **Any kind of test log (v3.5).** How to read each kind of log is configuration, not code: `troubleshooting.log_formats` in `config.json` says how to recognise it, where its verdict is, which lines name a failure (and how to build a stable name for it, so rounds compare by *what* failed, not by times or measured values), failure tables, CSV reports, and prefixes to strip. Shipped: Server FW Prep (Helios-R, Helios-M), the ZConform CSV report and the NC (ANC stress) summaries. No verdict = **interrupted**: not scored, the case stays as it was. `--check-logs FOLDER` reads a whole folder of real logs on the PC (nothing is sent anywhere) and lists PASS / FAIL / interrupted per file and the kinds of log no format knows yet, grouped by file-name pattern, which is how new formats are added. Other logs still fall back to error-line matching.
- **Log files by serial (v3.5).** A test can read the unit's newest log file (`log_find`: a list and a read command, e.g. `sctl logs SERIAL list|cat`) and take PASS/FAIL from the file name (`result_in_name`, a name without it = interrupted; name and log disagreeing = FAIL). The unit can be typed or scanned (`target.pattern`, e.g. a 12-digit serial). Logins printed in logs (`curl -u user:pass`, `Password: [...]`) are masked before anything is stored or shown.
- **Fewer ways to go wrong (v3.6).** Firmware updates run on the jump host by themselves: closing the page, Stop or a lost connection ends the view, not the update, and "Follow a firmware update" shows it again. Meanwhile a second update and power or reset actions on that server are refused, a server and the power shelves of its rack are never updated at the same time, and after an update without a clear result its power stays protected for 30 minutes. An update only counts as confirmed when a version really changed. A risky question no longer starts on "Yes", so a barcode scanner's Enter can't answer it. Closing the page while a command runs asks first (it stops every other command). Saved changes and `audit.log` show changed commands whole. The jump host needs the new `sctl`.
- **Test Lab.** A single HTML file that simulates a server, so the whole app can be tried in any browser with no SSH access.

## Repository layout

| Path | What it is |
| --- | --- |
| `GAPS.md` | For testers: what to expect today, what is not filled in or not built yet, and what to report |
| `src/server_console_tmpl.py` | Flask + Paramiko app (the UI is injected at `__UI_CORE__`) |
| `src/ui_core.html` | Shared UI used by both the app and the Test Lab |
| `src/testlab_tmpl.html`, `src/sim.js` | Test Lab shell and the simulated Linux server |
| `src/config.json` | Example config: server, input presets, category buttons and actions, technicians, troubleshooting flow |
| `src/jumphost/sctl`, `src/jumphost/sctl.env.example` | Jump-host helper with the Linux commands, and its settings template (kept LF via `.gitattributes`) |
| `src/ACTIONS.md` | Old technician menu number → category / action → command → what it still needs |
| `src/run.bat`, `src/build.bat`, `src/requirements.txt` | Windows launcher, PyInstaller build script, Python packages |
| `src/README.txt` | End-user guide shipped inside the Windows zip |
| `src/server/` | Hosted mode: `SERVER_SETUP.txt` (install guide), `install_server.ps1` (folder rights, firewall, start with Windows), `TRUST_CERTIFICATE.txt` (technicians: trust the self-made certificate), `hosting.json` (what differs in its `config.json`) |
| `src/ui_admin.html` | The Admin page (hosted mode): buttons and commands, fix steps, people and roles, saved changes, audit log |
| `gen.py` | Assembles `out/ServerConsole_Builder/` (one PC), `out/ServerConsole_Server/` (hosted) and `out/ServerConsole_TestLab.html` |
| `pkg.sh` | Runs `gen.py` and zips the Windows package into `pkg/` |
| `test/` | Playwright UI tests (`test_app.js` expects the app running against an sshd; `test_lab*.js` use the generated Test Lab) |
| `test/test_results.py` | Honest results: what is recorded as passed, failed or not at all; Stop and Reconnect; settings with mistakes: `python test/test_results.py` |
| `test/test_admin_ui.js` | The Admin page's editor in Node, without a browser: `node test/test_admin_ui.js` |
| `test/test_packaging.py` | No private files in the release zips: `python test/test_packaging.py` |
| `test/test_admin.py` | Roles and the Admin page: rights of every address, refused saves, outdated pages, versions, user list, restart: `python test/test_admin.py` |
| `test/test_hosted.py` | Hosted mode over real HTTPS with several technicians at once, through real SSH servers it starts itself (`test/ssh_servers.py`): `python test/test_hosted.py` |
| `test/test_gateway.py` | SSH gateway login against two real SSH servers it starts itself: `python test/test_gateway.py` (needs paramiko + flask) |
| `test/test_ts_api.py` | Troubleshooting API test against a fake SSH connection: `python test/test_ts_api.py` (no server needed) |
| `test/test_log_formats.py`, `test/logs/` | The log formats on made-up logs of each real kind (invented serials, addresses and values; real logs never go in the repo), and the log-file flow through the API: `python test/test_log_formats.py` |
| `test/sctl/run_all.sh` | Tests `sctl` against stub tools and a mock Redfish BMC: `bash test/sctl/run_all.sh` (needs bash, python3, openssl) |

## Build and run

```bash
python3 gen.py            # writes out/ServerConsole_Builder/ and out/ServerConsole_TestLab.html
cd out/ServerConsole_Builder
pip install -r requirements.txt
python server_console.py  # opens http://127.0.0.1:5000
```

Open `out/ServerConsole_TestLab.html` in a browser to try everything against the simulated server.

On Windows, see `src/README.txt` for `run.bat` (no install) and `build.bat` (makes `ServerConsole.exe`). The bundled portable Python and offline wheels used by the Windows zip are **not** in this repo; they are added at packaging time.

## Configuration

`src/config.json` is an example only. The host, rack names and commands are placeholders, and the password is intentionally empty: the app asks for it at login and never saves it. Do not commit real server addresses or credentials; keep them in a local copy (`config.local.json` is git-ignored).

Still to be filled in for production: the real test command and log command, password vs key auth, the SSH gateway if your MobaXterm sessions use one, the real software/hardware action lists for troubleshooting, the firmware image lists (marked EXAMPLE), the rack-scan source, and the site commands in `sctl.env` (asiccc, CPLD dump, AMC journal, EAM logs, AINIC diagnostics, autorun, test route, scans, ZTSA-701 values, XGMI hang codes, `LOG_DIRS`). For the log-file tests: the real log folders (three of the four example tests use `/EXAMPLE/...`), and a `log_formats` block for every other kind of log, found with `--check-logs` on the full set of real logs. The four shipped formats were built from 8 real logs; treat them as a start, not as complete.

## Roadmap

1. Prototype on one PC (done, v2.3).
2. Hosted multi-user version: own logins (v3.0), roles and an Admin page (v3.1). Still to do: one-time codes (MFA), and managing test environments remotely.
3. Hosting by the SBI team and integration into the company's other software systems for central visibility.
