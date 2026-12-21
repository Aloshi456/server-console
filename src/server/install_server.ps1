# ======================================================================
#  Server Console - install as a Windows background service (hosted mode)
#
#  Run in PowerShell "as Administrator", in the ServerConsole folder:
#    powershell -ExecutionPolicy Bypass -File install_server.ps1 -AllowFrom 10.20.30.0/24
#  See what it would do, without changing anything:
#    powershell -ExecutionPolicy Bypass -File install_server.ps1 -AllowFrom 10.20.30.0/24 -WhatIf
#  Remove it again (settings and history stay):
#    powershell -ExecutionPolicy Bypass -File install_server.ps1 -Uninstall
#
#  What it does:
#    1. checks config.json
#    2. folder rights: only administrators, plus read for the service account (write in "data" only)
#    3. firewall: opens the port for the addresses in -AllowFrom, nobody else
#    4. a scheduled task that starts Server Console with Windows, and again if it ever stops,
#       as LOCAL SERVICE (a built-in Windows account with few rights and no password)
# ======================================================================
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string[]]$AllowFrom,          # technicians' network(s), e.g. 10.20.30.0/24 or 10.20.30.1-10.20.30.99
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$name = 'Server Console'
$dir = $PSScriptRoot
$py = Join-Path $dir 'python\python.exe'
$app = Join-Path $dir 'server_console.py'

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin -and -not $WhatIfPreference) { throw 'Run this in PowerShell "as Administrator".' }

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        if ($PSCmdlet.ShouldProcess($name, 'Stop and remove the scheduled task')) {
            Stop-ScheduledTask -TaskName $name
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
        }
    }
    if (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue) {
        if ($PSCmdlet.ShouldProcess($name, 'Remove the firewall rule')) { Remove-NetFirewallRule -DisplayName $name }
    }
    if (-not $WhatIfPreference) { Write-Host 'Removed. The folder, settings and history are still there.' }
    return
}

# ---- rights (SIDs, so it works on every Windows language) ---------------
$adminSid = 'S-1-5-32-544'; $systemSid = 'S-1-5-18'; $serviceSid = 'S-1-5-19'

function Assert-SafePlace([string]$Path) {
    # Replacing all rights on C:\, Windows or somebody's profile would break the server.
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    $no = @($env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramData, $env:PUBLIC, (Split-Path $env:USERPROFILE), $env:USERPROFILE) |
        Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') }
    if ($full.Length -le 3 -or $no -contains $full -or $full.StartsWith($env:SystemRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "$full is not a place of its own. Put Server Console in its own folder, for example C:\ServerConsole"
    }
}

function Set-OnlyRights([string]$Path, [string]$ServiceRights) {
    # Administrators own it, and only administrators, SYSTEM and LOCAL SERVICE have rights. Everything
    # that was there before is removed, also on the files inside: otherwise somebody who could change
    # the program before could still do it, and collect passwords.
    $isDir = Test-Path -LiteralPath $Path -PathType Container
    Assert-SafePlace $Path
    & icacls.exe $Path /setowner "*$adminSid" /T /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not take ownership of $Path" }
    if ($isDir) { $acl = New-Object Security.AccessControl.DirectorySecurity; $inherit = 'ContainerInherit,ObjectInherit' }
    else { $acl = New-Object Security.AccessControl.FileSecurity; $inherit = 'None' }
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($e in @(@($adminSid, 'FullControl'), @($systemSid, 'FullControl'), @($serviceSid, $ServiceRights))) {
        $sid = New-Object Security.Principal.SecurityIdentifier $e[0]
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid, $e[1], $inherit, 'None', 'Allow')))
    }
    if ($isDir) {
        [IO.Directory]::SetAccessControl($Path, $acl)
        if (Get-ChildItem -LiteralPath $Path -Force | Select-Object -First 1) {
            & icacls.exe (Join-Path $Path '*') /reset /T /C /Q | Out-Null       # inside: only what the folder gives
            if ($LASTEXITCODE -ne 0) { throw "Could not reset the rights inside $Path" }
        }
    } else { [IO.File]::SetAccessControl($Path, $acl) }
}

function Test-OnlyRights([string]$Path) {
    # Returns everything that somebody else still has rights on, or owns.
    $ok = @($adminSid, $systemSid, $serviceSid)
    $items = @(Get-Item -LiteralPath $Path -Force)
    if ($items[0].PSIsContainer) { $items += @(Get-ChildItem -LiteralPath $Path -Recurse -Force) }
    foreach ($i in $items) {
        $acl = $i.GetAccessControl()
        $bad = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | Where-Object { $ok -notcontains $_.IdentityReference.Value })
        $owner = $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
        if ($bad.Count -or ($owner -ne $adminSid -and $owner -ne $systemSid)) {
            # files that Server Console writes itself belong to LOCAL SERVICE
            if ($bad.Count -or $owner -ne $serviceSid) { $i.FullName }
        }
    }
}

# ---- 1. checks --------------------------------------------------------
if (-not $AllowFrom) { throw 'Say which network may open Server Console, e.g.  -AllowFrom 10.20.30.0/24' }
# "powershell -File" passes a,b as one text
$AllowFrom = @($AllowFrom | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
foreach ($f in @($py, $app)) { if (-not (Test-Path -LiteralPath $f)) { throw "Missing: $f" } }
$cfg = Get-Content -LiteralPath (Join-Path $dir 'config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $cfg.hosting) { throw 'config.json has no "hosting" section.' }
& $py -B $app --check
if ($LASTEXITCODE -ne 0) { throw 'config.json has problems (listed above). Fix them first.' }
$port = 443; if ($cfg.hosting.port) { $port = [int]$cfg.hosting.port }
$data = 'data'; if ($cfg.hosting.data_dir) { $data = $cfg.hosting.data_dir }
if (-not [IO.Path]::IsPathRooted($data)) { $data = Join-Path $dir $data }
$cert = 'cert.pem'; if ($cfg.hosting.cert_file) { $cert = $cfg.hosting.cert_file }
if (-not [IO.Path]::IsPathRooted($cert)) { $cert = Join-Path $dir $cert }
$key = 'key.pem'; if ($cfg.hosting.key_file) { $key = $cfg.hosting.key_file }
if (-not [IO.Path]::IsPathRooted($key)) { $key = Join-Path $dir $key }
if (-not (Test-Path -LiteralPath $cert)) {
    $msg = "No HTTPS certificate at $cert. Do the certificate step in SERVER_SETUP.txt first."
    if ($WhatIfPreference) { Write-Warning $msg } else { throw $msg }
}

Assert-SafePlace $dir; Assert-SafePlace $data
if (-not $data.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $data) -and
    -not (Test-Path -LiteralPath (Join-Path $data 'known_hosts')) -and (Get-ChildItem -LiteralPath $data -Force | Select-Object -First 1)) {
    throw "$data (data_dir) already holds something else. Use a folder of its own."
}

# ---- 2. folder rights -------------------------------------------------
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    if ($PSCmdlet.ShouldProcess($name, 'Stop the running copy')) { Stop-ScheduledTask -TaskName $name }
}
if ($PSCmdlet.ShouldProcess($dir, 'Allow only administrators, SYSTEM and (read only) LOCAL SERVICE; remove all other rights')) {
    Set-OnlyRights $dir 'ReadAndExecute'
}
foreach ($f in @($cert, $key)) {       # when they are kept somewhere else
    if (-not $f.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase) -and $PSCmdlet.ShouldProcess($f, 'The same rights')) { Set-OnlyRights $f 'Read' }
}
if ($PSCmdlet.ShouldProcess($data, 'Let LOCAL SERVICE write here (history, logs)')) {
    New-Item -ItemType Directory -Force -Path $data | Out-Null
    Set-OnlyRights $data 'Modify'
}
if (-not $WhatIfPreference) {
    $left = @(@($dir, $data, $cert, $key) | ForEach-Object { Test-OnlyRights $_ } | Select-Object -Unique)
    if ($left.Count) { throw "Other people still have rights on: $(@($left | Select-Object -First 5) -join ', ')" }
}

# ---- 3. firewall ------------------------------------------------------
if ($PSCmdlet.ShouldProcess("TCP port $port from $($AllowFrom -join ', ')", 'Allow in Windows Firewall')) {
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port -RemoteAddress $AllowFrom -Program $py | Out-Null
}

# ---- 4. scheduled task -------------------------------------------------
$action = New-ScheduledTaskAction -Execute $py -Argument ('-B "{0}" --service' -f $app) -WorkingDirectory $dir
$triggers = @(
    (New-ScheduledTaskTrigger -AtStartup),
    # every 5 minutes: does nothing while it is running, starts it again if it stopped
    (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5))
)
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 4
$who = New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount -RunLevel Limited
if ($PSCmdlet.ShouldProcess($name, 'Create the scheduled task and start it')) {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Principal $who -Force `
        -Description 'Server Console web app for technicians. See SERVER_SETUP.txt.' | Out-Null
    Start-ScheduledTask -TaskName $name
    $up = $false
    foreach ($i in 1..20) {
        Start-Sleep -Seconds 1
        $c = New-Object Net.Sockets.TcpClient
        try { $c.Connect('127.0.0.1', $port); $up = $true } catch { } finally { $c.Close() }
        if ($up) { break }
    }
    if ($up) { Write-Host "Running. Open https://$(@($cfg.hosting.hostnames)[0])$(if ($port -ne 443) { ":$port" })/ from a technician's PC." }
    else {
        Write-Warning "It did not start. The last lines of $data\server.log:"
        Get-Content -LiteralPath (Join-Path $data 'server.log') -Tail 15 -ErrorAction SilentlyContinue
        exit 1
    }
}
