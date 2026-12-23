SERVER CONSOLE  (version 3.6)
=============================

NEW IN 3.6
  - UPGRADING FROM 3.5: FIRST copy the new jumphost/sctl to the jump host, while no firmware update
    runs there (keep sctl.env). "Check the helper setup" has to show sctl 1.1.0. With the old one,
    closing the page or Stop still breaks off an update, whatever the new page says.
    Your own config.json: take over the whole "Firmware" button from the new one, and put your own
    image names back in. It has two new actions, "timeout": 0 and new questions.
    Hosted version: the steps are under UPDATE in SERVER_SETUP.txt.
  - Firmware updates run on the jump host by themselves. Closing the page, Stop, a lost connection
    or a time limit no longer ends them. See one again with Firmware > "Follow a firmware update".
    A rack with several power shelves: "Stop after the current power shelf" leaves the rest alone.
    History shows such a run as "View ended, update went on". The result is in "Follow".
    (Not on a jump host with KillUserProcesses=yes. "Check the helper setup" warns about that.)
  - While a server is being updated, Server Console refuses a second update, power off / on / cycle,
    BMC and AMC reset and a restart to BIOS of that server. A server and the power shelves of its
    rack are never updated at the same time, and no AC cycle runs in a rack while its power shelves
    are updated. It cannot stop anybody outside Server Console, and it only knows about updates in
    the same job folder: several people need one shared folder (FW_JOB_DIR in sctl.env).
  - Every update reads the versions back: "updated and confirmed" only when one really changed. If
    not, it says NOT confirmed and counts as failed, also when that image was already installed. A
    BIOS or CPLD may show its new version only after a restart. With several power shelves, a shelf
    that failed or gave no result stops the update, so the next shelf is not touched.
  - LEAVE ITS POWER ON means: there is no clear result, so the BMC may still be writing. Power,
    reset and update actions on it are refused for 30 minutes then (FW_HOLD_MINUTES in sctl.env).
  - A BMC that restarts during its own update no longer makes the update look failed.
  - A question about a risky action no longer starts on "Yes, run it". A barcode scanner sends
    Enter after the code, and that could confirm a power off. Now it takes a click (or Tab).
  - Closing or reloading the page while a command runs asks first, because it stops the command
    (all but firmware updates).
  - Server version: Saved changes and audit.log show changed commands whole (long ones were cut),
    mark a second line of a command, and list every setting of a new button. Changes saved before
    3.6 stay as they were written.

NEW IN 3.5
  - Troubleshoot reads the real test logs: Server FW Prep (Helios-R and Helios-M), the ZConform
    CSV report and the NC (ANC stress) summaries. Each kind of log is described in config.json
    (troubleshooting > log_formats), not in the program, so a new kind of log is a new block there.
  - Try the formats on a folder of real logs on your own PC, nothing is sent anywhere:
        run.bat --check-logs C:\path\to\logs            (add --details for every failed check)
    It lists each file, the kind of log, PASS / FAIL / interrupted, and the kinds no format knows yet.
  - A run that stopped half way (no final result, or no PASS/FAIL in the file name) is
    "interrupted": it is not scored and the case stays as it was. Run the test again.
  - Tests can read the newest log FILE of a server ("log_find"), and the unit can be a typed or
    scanned serial instead of a list ("target" > "pattern"). PASS/FAIL comes from the file name
    when the test writes it there; if the name and the log disagree it counts as FAIL.
  - Logins printed in logs (curl -u user:password, Password: [...]) are masked before a log is
    saved or shown.
  - Hosted mode: the self-made certificate lasts 2 years, with a warning 30 days before it ends.
  - Copy the new jumphost/sctl to the jump host too (new: "sctl logs", set LOG_DIRS in sctl.env).

NEW IN 3.4
  - Racks with more than one power shelf: "Update PMC", "Update PSUs" and "Check rack PMC / PSU"
    now cover every power shelf of the rack ("Power shelf: all"), or one shelf by its number,
    serial or BMC IP. Updates go one shelf at a time and stop at the first problem, so the other
    shelf keeps the rack powered. Copy the new jumphost/sctl to the jump host too.

NEW IN 3.3  (update: 3.2 has mistakes that can act on the wrong rack)
  - sctl only accepts exact rack names, and stops when a server is in two rack scans with different
    addresses. Copy the new jumphost/sctl to the jump host too.
  - Checks on servers that do not answer say so. They used to look like a good result.
  - Troubleshoot: a round is only recorded when the test really ran and wrote a new, readable log.
    Failed checks in the log always count as failed, also when the test command says it was fine.
  - Reconnect does not cut off a running command. A clicked button keeps what was typed.
  - Any open case can be closed, also when its rack is no longer in the list.
  - build.bat keeps config, history and logs also when a build fails. If it finds two versions of a
    file, the older one is kept next to it with "_kept_" and the date in its name.
  - Pick lists: a value with a space or special character needs "raw": true (used for *rack*).
    Write  "label": "Rack 01", "value": "rack01"  for names with spaces.

NEW IN 3.2
  - Troubleshoot reads the logs of the validation test: it lists the failed checks (found and
    expected), and marks the fix steps your team chose for that kind of failure as "suggested".
    Edit them in config.json: troubleshooting > failure_rules (on the server: Admin > Fix steps).
  - Long logs were compared wrongly: the same failure could count as "partial improvement".
  - If a test ends normally but its log says FAIL, it counts as failed.

NEW IN 3.1
  - Server version only: roles (technician, lead, admin) and an Admin page to change buttons, fix
    steps and people in the browser. On one PC nothing changes: edit config.json as before.

NEW IN 3.0
  - Can also run on one Windows server for everybody: technicians open a web address and sign in
    with their own SSH login. That is the separate ServerConsole_Server folder (SERVER_SETUP.txt).
  - If the connection drops while a test log is read, the round is no longer recorded (it used to
    count as "Option 2, partial improvement").

NEW IN 2.3
  - The technician menu (62 items) is now 11 CATEGORY buttons: Server info, Health & sensors,
    Power & resets, Boot/POST/BIOS, Firmware, Logs, AINIC & devices, Test run, Multi-server
    checks, Rack operations, Help. Pick a category, then the action from the "Action" list.
    The old menu number is shown in front of each action, and the search box finds "#35".
  - The Linux commands live in ONE helper on the jump host: jumphost/sctl (section 8).
  - Servers boxes take many servers (scan, type or paste a list; rack:<RACK SN> = whole rack).
  - Server / Servers / Rack SN boxes remember each technician's last entry
    (this replaces "Set Environment", menu 50/51).
  - ACTIONS.md lists every menu item, its button, the exact command and what it needs.
  - Troubleshoot tab follows: fail log -> software / hardware actions + technician feedback
    -> new log -> Option 1 / 2 / 3 (section 7).

Technicians press buttons. The app sends the matching Linux command to the
server over SSH (the same way MobaXterm connects) and shows the output live.
Nobody types commands. Every press is saved to History with the technician's
name, the options they picked, the exact command and the full output.


1. QUICK START  (pick ONE of these)
-----------------------------------

  A) EASIEST - no install, no build:
     1. Right-click the zip > Properties > tick "Unblock" > OK  (if the box is there)
     2. Right-click the zip > Extract All... to e.g. C:\Users\<you>\ServerConsole
        (NOT inside the zip, NOT Program Files)
     3. Open config.json in Notepad and set "host" and "username" (section 3)
     4. Double-click  run.bat
        Your browser opens the console at http://127.0.0.1:5000

     run.bat uses the Python that is already inside the "python" folder,
     so nothing is downloaded or installed.

  B) Make a real ServerConsole.exe (to copy to other PCs):
     1. Same steps 1-3 as above
     2. Optional but recommended: also extract ServerConsole_BuildKit.zip into the
        SAME folder (it adds a "wheels" folder, so the build needs no internet)
     3. Double-click  build.bat   (about 2 minutes)
     4. It opens dist\ServerConsole\  - that folder holds ServerConsole.exe,
        config.json and _internal\. Copy that whole folder anywhere.
     If build.bat is blocked by company security, just use option A.

  Keep the black console window open while you use the app. Closing it quits.


2. FILES
--------
  server_console.py   the app
  config.json         server + buttons + technician names (edit in Notepad)
  run.bat             start without building
  build.bat           build ServerConsole.exe (optional)
  requirements.txt    package list used by build.bat
  python\             a private copy of Python 3.13 with flask + paramiko (for run.bat)
  wheels\             (from ServerConsole_BuildKit.zip) offline package files for build.bat
  ServerConsole_TestLab.html   try everything without a server, in any browser
  ACTIONS.md          old menu number -> category / action -> command -> what it still needs
  jumphost\sctl               the Linux helper: copy to the jump host (section 8)
  jumphost\sctl.env.example   its settings template (logins, folders, site commands)

  Created by the app while it runs (next to the app):
  history.db          every run: who, when, button, options, command, output
  audit.log           one plain-text line per event (connect, run, stop, blocked)
  known_hosts         the server's identity, remembered on first connect


3. CONNECTING TO THE SERVER  (config.json > "server")
----------------------------------------------------
  "host":      the server IP or name you use in MobaXterm, e.g. "10.0.0.50"
  "port":      22 unless told otherwise
  "username":  the Linux login
  "auth":      "password"  or  "key"

  Password login: leave "password" empty. The browser asks for it when the app
    starts and keeps it in memory only. (You CAN type it into config.json so
    nobody is ever asked, but then anyone who can open that file can read it.)

  Key login (best for "no typing at all"): set "auth": "key" and
    "key_file": "C:\\Users\\you\\keys\\server_key"   (note the double \\)
    A MobaXterm / PuTTY .ppk key must first be converted: open it in PuTTYgen >
    Conversions > Export OpenSSH key, and point key_file at the exported file.
    If the key has a passphrase, the browser asks for it once at start.

  SSH GATEWAY (JUMP HOST) - only if your MobaXterm session uses one:
  In MobaXterm: right-click the session > Edit session > Network settings > SSH gateway (jump host).
  If a gateway is filled in there, copy it into config.json > "server" > "gateway":

     "gateway": { "host": "10.0.0.5", "port": 22, "username": "you", "auth": "same" }

     MobaXterm "Gateway host"      ->  "host"
     MobaXterm "Port"              ->  "port"        (22 if left as is)
     MobaXterm "Username"          ->  "username"    (leave out = same as server.username)
     MobaXterm "Use SSH key"       ->  "auth": "key" and "key_file" (exported OpenSSH key, as above)
     same password as the server   ->  "auth": "same"      (you are asked once)
     its own password              ->  "auth": "password"  (you are asked for the gateway, then the server)

  The app logs in to the gateway, opens a tunnel from it to "host", then logs in to the server through
  it - exactly what MobaXterm does. "gateway": null (the default) = no gateway. The top bar then shows
  e.g. tech@10.0.0.50 via you@10.0.0.5. Messages say which step failed: "Can't reach the gateway ...",
  "Wrong username or password for the gateway ...", or "The gateway ... could not open a connection
  to ..." (then check server.host, or ask IT whether the gateway allows forwarding).

  SEVERAL GATEWAYS IN A ROW (a chain: PC -> gateway 1 -> gateway 2 -> server): use a list, in the order
  the connection travels. Each entry takes the same fields as above (max 5):

     "gateway": [
       { "host": "10.0.0.5",  "username": "you",  "auth": "password" },
       { "host": "172.16.0.9", "auth": "same" }
     ]

  You are asked for each password when that gateway is reached ("SSH gateway 2 of 2: ..."); gateways
  with "auth": "same" share the server password, so you type it once. The top bar shows the route,
  e.g. tech@10.0.0.50 via you@10.0.0.5 -> tech@172.16.0.9, and messages name the gateway that failed
  ("Gateway 2 of 2 (...) is up, but it could not open a connection to ...").
  Not supported yet: logins that ask for a second code (MFA/OTP).

  The status dot (top right): green = connected, amber = connecting,
  red = needs password / cannot reach the server. If the connection drops,
  the app reconnects by itself. The Reconnect button forces a retry.


4. TECHNICIANS  (config.json > "app" > "technicians")
-----------------------------------------------------
  "technicians": ["Ali", "Sam", "Maria"]
     Each person picks their name from a list when the console opens
     (and can switch with the "Technician" button, top right). No typing.
  "technicians": []
     Nobody is asked; the Windows login name is recorded instead.


5. BUTTONS  (config.json > "groups")
-----------------------------------
  Buttons are grouped in the left sidebar. A button with no options runs as
  soon as it is clicked. A button with options shows dropdowns and a Run button.

  {
    "label": "Rack log size",                       <- text on the button
    "description": "Total size of the rack logs.",  <- shown under the title
    "command": "find /exports/{rack} -type f | xargs -r du -ch | tail -n 1",
    "inputs": [                                     <- optional dropdowns
      { "name": "rack", "label": "Rack", "type": "select",
        "options": [ { "label": "All racks", "value": "*rack*" }, "rack01", "rack02" ] }
    ],
    "confirm": "This restarts the service. Sure?",  <- optional: asks before running
    "timeout": 120                                  <- optional: seconds, 0 = no limit
  }

  {name} in the command is replaced by the option picked in the dropdown with
  that name. An option can be just "rack01" or {"label": "...", "value": "..."}.
  "default": "rack01" preselects an option.

  Safety rules built in:
   - The browser can only say "run button X with option Y". It never sends a
     command, so only commands written in config.json can run.
   - A dropdown value that is not in the list is refused.
   - (For admins only) "type": "text" makes a free-text box. Typed values may only
     contain letters, numbers and . _ : @ , + = / -  ; they can't start with "-"
     or contain "..". Add "pattern" (a regular expression) to be stricter.
     Blocked attempts are saved in History as "Blocked input".
   - "confirm" buttons (marked with a warning sign) ask "Are you sure?" first.

  CATEGORY BUTTONS (one sidebar entry, an "Action" dropdown picks the command):

  {
    "label": "Power & resets",
    "description": "Power state, power cycles and controller resets.",
    "actions": [
      { "label": "Power status", "menu": "13", "command": "~/sctl/sctl power {server} status",
        "inputs": ["server"] },
      { "label": "AC cycle", "menu": "13", "command": "~/sctl/sctl power {server} ac-cycle",
        "inputs": ["server"], "timeout": 900,
        "confirm": "AC cycle {server}? ALL power to the tray is cut." }
    ]
  }

  Each action has its own command, inputs, confirm and timeout. {name} in a confirm text
  shows what the technician entered, so they confirm the right server. "menu" is the old
  menu number (shown in the dropdown and searchable).

  INPUT PRESETS ("input_presets" at the top of config.json): define a box once, use it by
  name. "inputs": ["server"] uses the "server" preset. To change one detail:
  {"preset": "servers", "name": "switch_ips", "label": "Switch tray OS IPs", "max_items": 16}
  "remember": true  = the box is pre-filled with the technician's last entry.

  LIST BOXES ("type": "list"): several values, one per line (or separated by spaces , ;).
  Each value is checked like a text box (letters, numbers . _ : @ , + = / -, plus "pattern");
  one bad value blocks the whole run. Values are passed as separate quoted words.
  "max_items" (default 64) limits how many.

  "app" settings:
    "port": 5000            web page port (the next free one is used if busy)
    "open_browser": true    open the browser automatically
    "default_timeout": 300  seconds before a command is stopped (per-button "timeout" wins)
    "use_pty": true         needed for Stop (Ctrl+C) to work - leave on
    "history_days": 365     delete history older than this (0 = keep forever)

  After editing config.json: save, close the console window, start again.
  If the file has a mistake, the page shows a red box saying exactly where.
  Tip: try changes in ServerConsole_TestLab.html first (Button Config tab).


6. USING THE CONSOLE
--------------------
  Run    runs the selected button (buttons without options run on click)
  Stop   sends Ctrl+C - use it to end live views like "Live syslog". A firmware update goes on:
         only its view ends, so do not cut the power
  Copy   copies all output       Clear   empties the output panel

  HISTORY tab: filter by technician, button, result, date, or text found in
  the output. Click a row to see exactly what was chosen, what was sent and
  everything that came back. "Download .txt" saves one run;
  "Export CSV" saves the filtered list for Excel.


7. GUIDED TROUBLESHOOTING  (Troubleshoot tab, config.json > "troubleshooting")
-----------------------------------------------------------------------------
  The flow, left to right on screen:

    FAIL LOG  ->  ACTIONS (Software / Hardware) + FEEDBACK  ->  NEW LOG  ->  OUTCOME
                                                                     Option 1  same fail log, no improvement
                                                                     Option 2  different log, partial improvement
                                                                     Option 3  failure mode resolved

   - The technician picks the test and the unit (e.g. rack03) and presses Run test.
     Passes: nothing else to do. Fails: a CASE opens and the fail log is shown.
   - The technician ticks every action they did (as many as apply) from the Software and
     Hardware lists, and writes feedback: what they did and what they noticed.
   - "Run the test again" stays LOCKED until at least one action is ticked and the feedback
     is written. Ticks and text are kept in the browser if the page is closed.
   - The re-test gives the NEW LOG and the round is marked automatically:
       Option 3 if the test passes (case resolved);
       Option 1 if the new log shows the same failure as before;
       Option 2 if the failure changed (the screen lists the error lines that went away / appeared).
     After Option 1 or 2 the new log becomes the fail log of the next round.
   - After "max_rounds" rounds (default 3) without Option 3, the case is ESCALATED: the test
     stays locked and the screen says "Stop: call an engineer". Only an engineer can close it.
  "Export rounds (CSV)" gives one row per round: unit, technician, software actions, hardware
  actions, feedback, outcome, error lines gone/new, both logs. This is the feedback data.

  How "same" is decided: logs that a format in "log_formats" knows are compared by the names of
  their failed checks (e.g. "gpu3 xgmi_link_status", "GPU_IFWI", "Primary BMC: SSHError"), so
  new times, run numbers and measured values do not matter. A validation log (one SUCCESS: /
  FAILED: line per check) is compared by its failed checks too. Any other log: its error lines
  (lines with error / fail / fatal / critical / timeout / uncorrectable / mismatch / degraded /
  not found / hang) are compared, ignoring timestamps, plain numbers, run stamps in file names,
  memory addresses and MACs. Names and codes like DIMM_A2, slot names and 0x1F are kept, so
  DIMM_A2 -> DIMM_B1 counts as a different failure.
  Tune it with "signature": {"pattern": "...", "ignore": "..."} if your logs need it.

  A run is NOT scored ("interrupted", the case stays as it was) when its log has no final
  result, when a log_find test reads a file whose name should carry PASS/FAIL and does not,
  or when it is the same file as the last round.

  ADDING A KIND OF LOG ("log_formats"): copy the block of the format most like it and change the
  patterns (regular expressions). "detect" = a line only this kind of log has. "verdict" = where
  the final result is, with (?P<result>...). "failures" = the lines that name a failure, with
  (?P<check>...) or a "key" built from groups. "tables" = a failure table (start / row / end),
  "csv" = a report with one row per check. "strip" = prefixes (time, level) removed from each
  line first. No verdict line = interrupted. Then check it on real logs:
      run.bat --check-logs C:\path\to\logs --details
  Do it until no kind is left under "Kinds of log no format knows yet". The full list of keys is
  in config.json > troubleshooting > _log_formats_help.

  Settings in "troubleshooting":
    "tests":       the test. "test_command" passes when its exit code is 0. "target" = the
                   click-only list of units. "log_command" = prints the log of the LATEST
                   run only (it is what gets compared). {target} = the unit picked.
                   THE INCLUDED TEST IS AN EXAMPLE - replace it with your real test.
                   "target": {"label": "Server serial", "pattern": "^[0-9]{12}$", "hint": "..."}
                   lets the technician type or scan the unit instead of picking it.
                   "log_find": {"list": "...", "read": "... {file}"} reads the unit's newest
                   log FILE instead of "log_command": list prints the files, read prints one.
                   "result_in_name": true = PASS/FAIL is in the file name (ZConform, NC tests).
                   "new_file": false = the test runs at the station and this only reads the
                   newest result. The four included log_find tests use EXAMPLE folders.
    "log_formats": the kinds of log the Troubleshoot tab can read (see above).
    "redact":      extra patterns for logins to mask in logs (group 1 = the part that stays).
    "actions":     {"software": [...], "hardware": [...]}: the tick lists. Plain text, or
                   {"id": "reseat-dimm", "label": "Reseat DIMM(s)"} so reports stay stable
                   if you reword a label later. THE INCLUDED LISTS ARE EXAMPLES.
    "feedback":    "required" (true), "min_length" (10), "max_length" (2000), "prompt".
    "max_rounds":  rounds before escalation (3). 0 = never escalate.
    "engineers":   names allowed to close an escalated case ([] = anyone, after a warning).
  A config.json from version 2.2 (Reboot / Reseat / Replace "attempts") still works: the
  attempt names become the hardware list. Old 2.2 cases stay in history.db untouched.


8. JUMP-HOST HELPER  (jumphost\sctl)
-----------------------------------
  The category buttons run  ~/sctl/sctl <action> ...  on the server in config.json (the jump
  host). sctl holds the real commands: ipmitool and Redfish to the BMCs, ssh to the BMC / OS.
  Every command it sends is printed first ("$ ..." or "[redfish] ..."), passwords as ****,
  so History shows exactly what happened.

  Install once (as the Linux user in config.json), e.g. with MobaXterm's file browser:
     mkdir -p ~/sctl/rackscans ~/sctl/firmware
     copy sctl and sctl.env.example into ~/sctl/
     cd ~/sctl && cp sctl.env.example sctl.env && chmod 600 sctl.env && chmod 700 sctl
     edit sctl.env (BMC login at least), then run:  ~/sctl/sctl selftest
     (or press Help & setup > Check the helper setup in the console)
  If you see  $'\r': command not found  the file got Windows line endings: run  dos2unix sctl

  Needs on the jump host: bash, python3, ipmitool, ssh, ping, setsid and flock (util-linux, part
  of every normal Linux). sshpass only if BMC/OS logins
  use passwords instead of SSH keys. cper-convert (libcper) only for "Decode the CPER files".

  RACK SCANS: one CSV per rack in ~/sctl/rackscans/<RACK SN>.csv:
     slot,type,serial,bmc_ip,os_ip,bmc_mac        (type = compute | switch | pmc)
  This is how a scanned serial finds its BMC/OS IP. Or set RACKSCAN_CMD to pull it from MES.

  FIRMWARE: put images in ~/sctl/firmware/<component>/ (bmc, bios, hpm_cpld, lbb_cpld, amc, pmc,
  psu) AND list them in config.json (Firmware > image dropdowns, now marked EXAMPLE). Only
  images in both places can be flashed. Each update keeps its output in ~/sctl/fw-jobs. If several
  people use this jump host, they need one shared folder: see FW_JOB_DIR in sctl.env.

  SITE COMMANDS: in-house tools (asiccc, CPLD dump, AMC journal, EAM logs, AINIC diagnostics,
  autorun, test route, scans, ZTSA-701 values, XGMI hang codes) are set in sctl.env. Until a
  line is filled in, that action prints NOT CONFIGURED (exit code 4) instead of guessing.
  "Check the helper setup" lists what is still empty. ACTIONS.md shows which action needs what.

  Exit codes: 0 OK · 1 a check found a problem · 2 stopped before doing anything: bad input, unknown
              rack or server, or rack scans that disagree about a server ·
              3 BMC or host did not answer · 4 not configured in sctl.env


9. IF SOMETHING GOES WRONG
--------------------------
  "Windows protected your PC" (SmartScreen): More info > Run anyway, or ask IT.
  run.bat closes at once: open a Command Prompt in the folder and type run.bat
    to read the message.
  "Can't reach 10.0.0.50:22": check host/port, VPN and that MobaXterm can connect.
  "SECURITY WARNING: the server's identity changed": if IT rebuilt the server,
    delete the known_hosts file next to the app. Otherwise tell IT.
  Page says "Please reload the page": the app was restarted; press F5.
  build.bat: SSL / proxy errors = firewall blocks pypi.org (it uses the offline
    "wheels" folder first, so this is rare). "Access is denied" or files
    vanishing = antivirus/AppLocker; use run.bat instead.
