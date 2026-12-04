# Server Console

A click-only web dashboard that lets technicians run predefined Linux test commands on a server by pressing buttons, instead of typing in MobaXterm or an SSH terminal.

> **Status: prototype (v2.2).** The current app is a single-user Flask + Paramiko program that runs on a technician's Windows PC. The final product is a **centrally hosted website, run by the SBI team**, that technicians open in a browser, that the team controls remotely from an admin area, and that integrates with the company's other software systems (via API, export or embedding) so everyone gets central visibility of runs, failures and fixes. This repository holds the prototype that proves the workflow.

## What it does

- **Buttons, not typing.** Every command is whitelisted in `config.json`. Options are dropdowns only, and technicians pick their name from a list (or the Windows login is used).
- **One SSH session** to the configured server, with live streaming output, a Stop button and auto-reconnect.
- **History and audit.** Every run is stored in `history.db` (SQLite): technician, button, options, exact command, output, exit code and time. There is a History tab with CSV export, plus a plain-text `audit.log`.
- **Guided hardware troubleshooting.** When a test fails, the technician is walked through up to three attempts: 1) easy fix (reboot), 2) reseat the server or component, 3) replace the part named by the failure log. Re-testing stays locked until every step of the current attempt is done and verified. After the third failure, the case escalates to an engineer.
- **Test Lab.** A single HTML file that simulates a server, so the whole app can be tried in any browser with no SSH access.

## Repository layout

| Path | What it is |
| --- | --- |
| `src/server_console_tmpl.py` | Flask + Paramiko app (the UI is injected at `__UI_CORE__`) |
| `src/ui_core.html` | Shared UI used by both the app and the Test Lab |
| `src/testlab_tmpl.html`, `src/sim.js` | Test Lab shell and the simulated Linux server |
| `src/config.json` | Example config: server, buttons, technicians, troubleshooting flow |
| `src/run.bat`, `src/build.bat`, `src/requirements.txt` | Windows launcher, PyInstaller build script, Python packages |
| `src/README.txt` | End-user guide shipped inside the Windows zip |
| `gen.py` | Assembles `out/ServerConsole_Builder/server_console.py` and `out/ServerConsole_TestLab.html` |
| `pkg.sh` | Runs `gen.py` and zips the Windows package into `pkg/` |
| `test/` | Playwright UI tests and an API test (they expect the app or Test Lab to be running) |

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

Still to be filled in for production: the real test commands, password vs key auth, the server count, and the failure-log to part mapping (`troubleshooting.failure_map`, left empty on purpose).

## Roadmap

1. Prototype on one PC (this repo, v2.2).
2. Hosted multi-user version: logins, roles, admin area to manage test environments and buttons remotely.
3. Hosting by the SBI team and integration into the company's other software systems for central visibility.
