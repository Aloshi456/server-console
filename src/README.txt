SERVER CONSOLE  (version 2.2)
=============================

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
  Stop   sends Ctrl+C - use it to end live views like "Live syslog"
  Copy   copies all output       Clear   empties the output panel

  HISTORY tab: filter by technician, button, result, date, or text found in
  the output. Click a row to see exactly what was chosen, what was sent and
  everything that came back. "Download .txt" saves one run;
  "Export CSV" saves the filtered list for Excel.


7. GUIDED HARDWARE TROUBLESHOOTING  (Troubleshoot tab, config.json > "troubleshooting")
-------------------------------------------------------------------------------------
  For problems that need hands on the hardware. The technician picks the test
  and the unit (e.g. rack03) and presses Run test.

   - Test passes: nothing else to do.
   - Test fails: a CASE opens at Attempt 1 (Reboot). The failure log is shown.
     The technician does each step in order and presses "Mark done". Steps with
     a check (e.g. "is it back online?") run a command and only count when it passes.
   - "Run the test again" stays LOCKED until every step of the attempt is done.
   - Still failing: Attempt 2 (Reseat), then Attempt 3 (Replace).
   - Still failing after the last attempt: the case is ESCALATED. The test stays
     locked and the screen says "Stop: call an engineer". Only an engineer can
     close it ("engineers" list; empty = anyone, after a warning).
  Every test, step, check, attempt and result is saved with the technician's
  name (history.db). "Export case log (CSV)" gives the full trail for Excel.

  Settings in "troubleshooting":
    "tests":    the test to run. "test_command" passes when its exit code is 0.
                THE INCLUDED TEST IS AN EXAMPLE - replace it with your real test.
                "target" = the click-only list of units. "log_command" = shows the
                failure log after a failed test. {target} = the unit picked.
    "attempts": the attempts in order, each with "steps". A step is
                {"text": "..."} (technician marks it done) or
                {"text": "...", "verify": "command"} (must pass to count).
                You can add or remove attempts; the last one is the "replace" one.
    "failure_map": EMPTY for now. Later add rules like
                {"pattern": "DIMM", "part": "memory DIMM"}: when the failure log
                contains the pattern, {part} in the steps becomes that part.
    "parts":    optional click-only list of parts to pick when no rule matches.
    "default_part": used when nothing matches and "parts" is empty ("server").
  Tip: keep the real test ONLY in the troubleshooting section (not as a normal
  button), so nobody can re-run it outside the locked flow.


8. IF SOMETHING GOES WRONG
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
