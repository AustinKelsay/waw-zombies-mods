<#
.SYNOPSIS
  One command for a co-op friend: install the latest waw_gauntlet release, play, and send the logs back.

.DESCRIPTION
  Windows PowerShell 5.1 or PowerShell 7, no other dependencies. Steps:
    1. Finds World at War (Steam library, or asks for CoDWaW.exe).
    2. Downloads the latest GitHub release (or -Version), checks SHA256SUMS.txt, backs up the old
       mods\waw_gauntlet folder and installs mod.ff + waw_gauntlet.iwd.
    3. Starts the game with the mod and full logging (+set fs_game mods/waw_gauntlet +set logfile 2).
    4. Waits for the game to close (or crash), then asks two yes/no questions (Hellhounds, Stage change).
    5. Zips console.log files, crash events and dumps, file hashes and a summary of what the logs show.
    6. Sends the zip to -Webhook (a Discord webhook URL from the host) if given; otherwise leaves it on
       the Desktop and opens the folder so it can be dragged into a chat.

  Nothing is sent anywhere except the GitHub download and the -Webhook you pass. The zip holds console
  logs, Windows crash records for CoDWaW.exe, hardware names (CPU, GPU, RAM, Windows version) and
  file hashes. No folder paths from outside the game, no other programs' data.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -Command "& ([scriptblock]::Create((irm https://raw.githubusercontent.com/AustinKelsay/waw-zombies-mods/main/scripts/coop_peer_helper.ps1))) -Webhook 'https://discord.com/api/webhooks/...'"

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File coop_peer_helper.ps1 -CollectOnly
  Just zip (and send) the logs from the last session; no download, no launch.

.EXAMPLE
  Driven by an AI agent (never blocks on a prompt; each step returns):
    coop_peer_helper.ps1 -Unattended -InstallOnly
    coop_peer_helper.ps1 -Unattended -LaunchOnly
    (players play; the agent asks the player how it went)
    coop_peer_helper.ps1 -Unattended -CollectOnly -Webhook '<url>' -Note 'dogs ran: yes; stage change: yes; crash: no'
  The last line of output is always "RESULT: ..." for the agent to read.
#>
[CmdletBinding()]
param(
    [string]$Webhook = "",
    [string]$Version = "latest",
    [string]$GameDir = "",
    [switch]$SkipInstall,
    [switch]$CollectOnly,
    [switch]$NoQuestions,
    [switch]$NoLaunch,
    [switch]$InstallOnly,
    [switch]$LaunchOnly,
    [switch]$Unattended,
    [string]$Note = "",
    [string]$Name = $env:USERNAME
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # Windows PowerShell 5.1 downloads crawl with the progress bar on
Set-StrictMode -Version 2.0
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Repo = "AustinKelsay/waw-zombies-mods"
$ModName = "waw_gauntlet"
$AppId = "10090"
$WebhookLimitBytes = 9MB
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$SessionStart = Get-Date
trap { Write-Host "RESULT: error $($_.Exception.Message)"; exit 1 }
if ($Unattended) { $NoQuestions = $true }
if ($LaunchOnly) { $SkipInstall = $true }

function Say([string]$msg, [string]$color = "Gray") { Write-Host $msg -ForegroundColor $color }
function Step([string]$msg) { Write-Host ""; Write-Host "== $msg" -ForegroundColor Cyan }

# --------------------------------------------------------------------------- locate the game
function Get-SteamPath {
    foreach ($key in @("HKCU:\Software\Valve\Steam", "HKLM:\SOFTWARE\WOW6432Node\Valve\Steam", "HKLM:\SOFTWARE\Valve\Steam")) {
        try {
            $p = Get-ItemProperty -Path $key -ErrorAction Stop
            foreach ($prop in @("SteamPath", "InstallPath")) {
                if ($p.PSObject.Properties.Name -contains $prop -and $p.$prop -and (Test-Path $p.$prop)) {
                    return ($p.$prop -replace "/", "\")
                }
            }
        } catch { }
    }
    return $null
}

function Find-GameDir([string]$steam) {
    $candidates = @()
    if ($steam) {
        $candidates += Join-Path $steam "steamapps\common\Call of Duty World at War"
        $vdf = Join-Path $steam "steamapps\libraryfolders.vdf"
        if (Test-Path $vdf) {
            foreach ($m in [regex]::Matches((Get-Content $vdf -Raw), '"path"\s+"([^"]+)"')) {
                $lib = $m.Groups[1].Value -replace "\\\\", "\"
                $candidates += Join-Path $lib "steamapps\common\Call of Duty World at War"
            }
        }
    }
    $candidates += @(
        "${env:ProgramFiles(x86)}\Activision\Call of Duty - World at War",
        "$env:ProgramFiles\Activision\Call of Duty - World at War",
        "C:\Games\Call of Duty World at War"
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path (Join-Path $c "CoDWaW.exe"))) { return $c }
    }
    return $null
}

$Steam = Get-SteamPath
if (-not $GameDir) { $GameDir = Find-GameDir $Steam }
if (-not $GameDir) {
    Say "Could not find World at War automatically." Yellow
    if ($Unattended) { Write-Host "RESULT: error game_not_found (pass -GameDir <folder with CoDWaW.exe>)"; exit 2 }
    $exe = Read-Host "Paste the full path to CoDWaW.exe (or its folder)"
    $exe = $exe.Trim('"', ' ')
    if (Test-Path $exe -PathType Container) { $exe = Join-Path $exe "CoDWaW.exe" }
    if (-not (Test-Path $exe)) { throw "CoDWaW.exe not found at $exe" }
    $GameDir = Split-Path $exe -Parent
}
if (-not (Test-Path (Join-Path $GameDir "CoDWaW.exe"))) {
    Write-Host "RESULT: error game_not_found (no CoDWaW.exe in the -GameDir folder)"; exit 2
}
$IsSteamCopy = [bool]($Steam -and ($GameDir -like "*steamapps*"))
$AppDataRoot = Join-Path $env:LOCALAPPDATA "Activision\CoDWaW"
$ModDir = Join-Path $AppDataRoot "mods\$ModName"
Say "Game folder: found ($(if ($IsSteamCopy) { 'Steam' } else { 'non-Steam' }) copy)" Green

# --------------------------------------------------------------------------- install
$Installed = $null
if (-not $SkipInstall -and -not $CollectOnly) {
    Step "Downloading $ModName ($Version)"
    $api = if ($Version -eq "latest") { "https://api.github.com/repos/$Repo/releases/latest" } else { "https://api.github.com/repos/$Repo/releases/tags/$Version" }
    $rel = Invoke-RestMethod -Uri $api -Headers @{ "User-Agent" = "waw-coop-helper" }
    $tmp = Join-Path $env:TEMP "waw_gauntlet_$Stamp"
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $want = @("mod.ff", "waw_gauntlet.iwd", "SHA256SUMS.txt")
    foreach ($n in $want) {
        $asset = $rel.assets | Where-Object { $_.name -eq $n } | Select-Object -First 1
        if (-not $asset) { throw "Release $($rel.tag_name) has no $n" }
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile (Join-Path $tmp $n) -UseBasicParsing -Headers @{ "User-Agent" = "waw-coop-helper" }
    }
    $sums = @{}
    foreach ($line in Get-Content (Join-Path $tmp "SHA256SUMS.txt")) {
        if ($line -match '^([0-9a-fA-F]{64})\s+\*?(.+)$') { $sums[$Matches[2].Trim()] = $Matches[1].ToLower() }
    }
    foreach ($n in @("mod.ff", "waw_gauntlet.iwd")) {
        $h = (Get-FileHash -Algorithm SHA256 (Join-Path $tmp $n)).Hash.ToLower()
        if ($sums[$n] -ne $h) { throw "Checksum mismatch for $n (download damaged). Run this again." }
    }
    Say "Downloaded $($rel.tag_name), checksums OK" Green

    if (Test-Path $ModDir) {
        $backup = Join-Path $AppDataRoot "mods\${ModName}_backup_$Stamp"
        Copy-Item -Recurse -Force $ModDir $backup
        Say "Old mod folder backed up to mods\$(Split-Path $backup -Leaf)"
        Get-ChildItem $ModDir -File | Where-Object { $_.Extension -in ".ff", ".iwd" } | Remove-Item -Force
    }
    New-Item -ItemType Directory -Force -Path $ModDir | Out-Null
    Copy-Item -Force (Join-Path $tmp "mod.ff"), (Join-Path $tmp "waw_gauntlet.iwd") $ModDir
    # A second copy in the game folder would shadow this one; leave it but report it.
    $Installed = $rel.tag_name
    Say "Installed $Installed into %LOCALAPPDATA%\Activision\CoDWaW\mods\$ModName" Green
}
if ($InstallOnly) { Write-Host "RESULT: installed $(if ($Installed) { $Installed } else { 'nothing (skipped)' })"; exit 0 }

# --------------------------------------------------------------------------- play
$GameExit = $null
$GameWasRunning = $false
if (-not $CollectOnly -and -not $NoLaunch) {
    Step "Starting World at War with the mod and full logging"
    $gameArgs = @("+set", "fs_game", "mods/$ModName", "+set", "logfile", "2")
    if (Get-Process -Name "CoDWaW" -ErrorAction SilentlyContinue) {
        if ($Unattended) { Write-Host "RESULT: error game_already_running (close World at War first)"; exit 3 }
        Say "World at War is already running. Close it, then press Enter here." Yellow
        Read-Host | Out-Null
    }
    if ($IsSteamCopy -and (Test-Path (Join-Path $Steam "steam.exe"))) {
        Start-Process -FilePath (Join-Path $Steam "steam.exe") -ArgumentList (@("-applaunch", $AppId) + $gameArgs)
    } else {
        Start-Process -FilePath (Join-Path $GameDir "CoDWaW.exe") -ArgumentList $gameArgs -WorkingDirectory $GameDir
    }
    Say "Waiting for the game to start..."
    $proc = $null
    for ($i = 0; $i -lt 120 -and -not $proc; $i++) {
        Start-Sleep -Seconds 2
        $proc = Get-Process -Name "CoDWaW" -ErrorAction SilentlyContinue | Select-Object -First 1
    }
    if ($LaunchOnly) {
        if ($proc) { Write-Host "RESULT: launched (CoDWaW.exe pid $($proc.Id)); logs go to <game>\mods\$ModName\console.log" ; exit 0 }
        Write-Host "RESULT: error game_did_not_start"; exit 4
    }
    if (-not $proc) {
        Say "The game did not start within 4 minutes. Collecting what is there anyway." Yellow
    } else {
        $GameWasRunning = $true
        Say ""
        Say "Game is running. Join the host as usual (Co-op -> System Link, or /connect <host IP>:28960)." Green
        Say "Play normally. When you are done, just quit the game. Leave this window open." Green
        # Wait until no CoDWaW process is left (the game can restart itself, e.g. on a mod or video change).
        do {
            try { $proc.WaitForExit() } catch { while (Get-Process -Id $proc.Id -ErrorAction SilentlyContinue) { Start-Sleep 3 } }
            try { $GameExit = $proc.ExitCode } catch { $GameExit = $null }
            Start-Sleep -Seconds 8
            $proc = Get-Process -Name "CoDWaW" -ErrorAction SilentlyContinue | Select-Object -First 1
        } while ($proc)
        Say "Game closed (exit code: $(if ($null -ne $GameExit) { $GameExit } else { 'unknown' }))."
    }
}

# --------------------------------------------------------------------------- questions
$Answers = [ordered]@{}
if (-not $NoQuestions -and -not $CollectOnly -and -not $NoLaunch) {
    try {
        Add-Type -AssemblyName PresentationFramework
        $q = @(
            @("hellhounds", "Did the Hellhounds (dogs) RUN normally on your screen?`n`nYes = they ran and moved their legs`nNo = they slid around stiff`nCancel = didn't see a dog round"),
            @("stage_change", "Did the Stage change work (back to the lobby, then the next map)?`n`nYes = it worked`nNo = something broke`nCancel = didn't get that far"),
            @("crash", "Did the game crash, freeze or kick you out?`n`nYes / No")
        )
        foreach ($item in $q) {
            $buttons = if ($item[0] -eq "crash") { "YesNo" } else { "YesNoCancel" }
            $r = [System.Windows.MessageBox]::Show($item[1], "WaW co-op check", $buttons, "Question")
            $Answers[$item[0]] = switch ("$r") { "Yes" { "yes" } "No" { "no" } default { "not seen" } }
        }
        $Answers["note"] = Read-Host "Anything else to tell the host? (Enter to skip)"
    } catch {
        Say "Skipping questions ($($_.Exception.Message))" Yellow
    }
}

# --------------------------------------------------------------------------- collect
Step "Collecting logs"
$OutRoot = Join-Path $env:TEMP "waw_coop_report_$Stamp"
New-Item -ItemType Directory -Force -Path $OutRoot | Out-Null

$logCandidates = @(
    (Join-Path $GameDir "mods\$ModName\console.log"),
    (Join-Path $ModDir "console.log"),
    (Join-Path $GameDir "main\console.log"),
    (Join-Path $AppDataRoot "main\console.log"),
    (Join-Path $GameDir "console.log")
)
$logs = @()
$i = 0
foreach ($c in $logCandidates) {
    if (Test-Path $c) {
        $i++
        $item = Get-Item $c
        $label = switch -Wildcard ($c) { "*mods*" { "mod" } "*main*" { "main" } default { "root" } }
        $dest = Join-Path $OutRoot ("console_{0}_{1}.log" -f $label, $i)
        Copy-Item $c $dest
        $logs += [pscustomobject]@{ File = (Split-Path $dest -Leaf); Modified = $item.LastWriteTime; Bytes = $item.Length; FromThisSession = ($item.LastWriteTime -ge $SessionStart) }
    }
}

# Windows crash records for the game since the session started (or the last 3 days with -CollectOnly).
$since = if ($CollectOnly) { (Get-Date).AddDays(-3) } else { $SessionStart.AddMinutes(-2) }
$crashText = @()
try {
    $events = Get-WinEvent -FilterHashtable @{ LogName = "Application"; StartTime = $since } -ErrorAction Stop |
        Where-Object { $_.Message -match "CoDWaW" -and ($_.Id -in 1000, 1001, 1002) }
    foreach ($e in $events) { $crashText += "[$($e.TimeCreated)] id=$($e.Id) $($e.ProviderName)`r`n$($e.Message)`r`n" }
} catch { }
if ($crashText) { $crashText | Set-Content -Encoding UTF8 (Join-Path $OutRoot "windows_crash_events.txt") }
$dumps = @()
foreach ($d in @((Join-Path $env:LOCALAPPDATA "CrashDumps"), $GameDir)) {
    if (Test-Path $d) {
        $dumps += Get-ChildItem $d -Filter "*.dmp" -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "CoDWaW" -and $_.LastWriteTime -ge $since }
    }
}
foreach ($d in ($dumps | Sort-Object LastWriteTime -Descending | Select-Object -First 1)) {
    if ($d.Length -le 6MB) { Copy-Item $d.FullName (Join-Path $OutRoot $d.Name) }
}

# Hashes: game exe, mod files (both possible places), Zombies zones.
$hashLines = @()
$hashTargets = @((Join-Path $GameDir "CoDWaW.exe"), (Join-Path $ModDir "mod.ff"), (Join-Path $ModDir "waw_gauntlet.iwd"),
    (Join-Path $GameDir "mods\$ModName\mod.ff"), (Join-Path $GameDir "mods\$ModName\waw_gauntlet.iwd"))
$zoneDir = Join-Path $GameDir "zone"
if (Test-Path $zoneDir) {
    $hashTargets += Get-ChildItem $zoneDir -Recurse -File -Include "nazi_zombie_*.ff", "*_patch.ff", "patch.ff", "common.ff", "code_post_gfx.ff" | ForEach-Object { $_.FullName }
}
foreach ($t in $hashTargets) {
    if (Test-Path $t) {
        $rel = $t.Replace($GameDir, "<game>").Replace($AppDataRoot, "<appdata>")
        $hashLines += "{0}  {1}  {2}" -f (Get-FileHash -Algorithm SHA256 $t).Hash.ToLower(), (Get-Item $t).Length, $rel
    }
}
$hashLines | Set-Content -Encoding ASCII (Join-Path $OutRoot "file_hashes.txt")

# System summary (names only).
$sys = [ordered]@{}
try { $os = Get-CimInstance Win32_OperatingSystem; $sys["windows"] = "$($os.Caption) $($os.Version)"; $sys["ram_gb"] = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1) } catch { }
try { $sys["cpu"] = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name } catch { }
try { $sys["gpu"] = ((Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name) ($($_.DriverVersion))" }) -join "; ") } catch { }
$sys["steam_copy"] = $IsSteamCopy
$sys["powershell"] = "$($PSVersionTable.PSVersion)"

# --------------------------------------------------------------------------- summarize what the logs show
function Get-MatchCount([string[]]$lines, [string]$pattern) { @($lines | Where-Object { $_ -cmatch $pattern }).Count }
$summary = New-Object System.Collections.Generic.List[string]
$summary.Add("WaW co-op report from $Name, $Stamp")
$summary.Add("Installed this run: $(if ($Installed) { $Installed } else { 'no (skipped)' })")
$summary.Add("Game ran: $GameWasRunning, exit code: $(if ($null -ne $GameExit) { $GameExit } else { 'unknown' })")
foreach ($k in $Answers.Keys) { $summary.Add("Answer $k : $($Answers[$k])") }
if ($Note) { $summary.Add("Player note: $Note") }
foreach ($k in $sys.Keys) { $summary.Add("System $k : $($sys[$k])") }
$summary.Add("Windows crash events for CoDWaW: $(@($crashText).Count); crash dumps: $(@($dumps).Count)")
$summary.Add("")
$main = $logs | Where-Object { $_.File -like "console_mod_*" } | Sort-Object Modified -Descending | Select-Object -First 1
if (-not $main) { $main = $logs | Sort-Object Modified -Descending | Select-Object -First 1 }
if ($main) {
    $lines = Get-Content (Join-Path $OutRoot $main.File) -ErrorAction SilentlyContinue
    $summary.Add("Main log: $($main.File) ($($main.Bytes) bytes, from this session: $($main.FromThisSession))")
    $checks = [ordered]@{
        "mod fastfile loaded"            = "Loading fastfile 'mod'"
        "mod build id (BUILD_PARITY)"    = "BUILD_PARITY"
        "host/guest build mismatch"      = "parity_mismatch|BUILD_PARITY_MISMATCH|mismatch=1"
        "maps loaded"                    = "Loading fastfile 'nazi_zombie_"
        "dog rounds started"             = "dog_start"
        "dog animation load errors"      = 'Could not load xanim "(zombie_dog|ai_zombie_dog)'
        "script runtime errors"          = "script runtime error|Terminal script error"
        "out of script memory"           = "MT_AllocIndex|failed memory allocation"
        "Stage changes (LOBBY_HANDOFF)"  = "LOBBY_HANDOFF|TRANSITION_PATH"
        "connection problems"            = "Connection Interrupted|Server connection timed out|Server disconnected|EXE_TIMEDOUT|EXE_SERVERDISCONNECTED"
        "engine errors (ERROR:)"         = "^ERROR:|Com_Error|EXE_ERR"
    }
    foreach ($k in $checks.Keys) { $summary.Add(("  {0,-32} {1}" -f $k, (Get-MatchCount $lines $checks[$k]))) }
    $ids = @($lines | Select-String -Pattern "build_id=([0-9.]+-[0-9a-f]+)" -AllMatches | ForEach-Object { $_.Matches } | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
    if ($ids) { $summary.Add("  build ids seen: $($ids -join ', ')") }
    $summary.Add("")
    $summary.Add("Last 40 lines of the log:")
    $lines | Select-Object -Last 40 | ForEach-Object { $summary.Add("  $_") }
} else {
    $summary.Add("No console.log found. Was +set logfile 2 on? Logs looked for in the game and AppData mod folders.")
}
$summary | Set-Content -Encoding UTF8 (Join-Path $OutRoot "SUMMARY.txt")
([pscustomobject]@{ answers = $Answers; note = $Note; system = $sys; logs = $logs; installed = $Installed; exit_code = $GameExit } | ConvertTo-Json -Depth 4) |
    Set-Content -Encoding UTF8 (Join-Path $OutRoot "report.json")

$desktop = [Environment]::GetFolderPath("Desktop")
if (-not $desktop -or -not (Test-Path $desktop)) { $desktop = $env:USERPROFILE }
if (-not $desktop -or -not (Test-Path $desktop)) { $desktop = $env:TEMP }
$zip = Join-Path $desktop "waw_coop_report_$Stamp.zip"
Compress-Archive -Path (Join-Path $OutRoot "*") -DestinationPath $zip -Force
Say "Report: $zip ($([math]::Round((Get-Item $zip).Length / 1KB)) KB)" Green

# --------------------------------------------------------------------------- send
$sent = $false
if ($Webhook) {
    Step "Sending the report to the host"
    $toSend = $zip
    if ((Get-Item $zip).Length -gt $WebhookLimitBytes) {
        # Too big for a webhook: send the summary and the newest mod log only.
        $small = Join-Path $env:TEMP "waw_coop_report_small_$Stamp.zip"
        $keep = @((Join-Path $OutRoot "SUMMARY.txt"), (Join-Path $OutRoot "report.json"))
        if ($main) { $keep += (Join-Path $OutRoot $main.File) }
        Compress-Archive -Path $keep -DestinationPath $small -Force
        $toSend = $small
    }
    $content = "WaW co-op report from $Name ($Stamp)."
    if ($Answers.Count) { $content += " Hellhounds ran: $($Answers['hellhounds']); Stage change: $($Answers['stage_change']); crash: $($Answers['crash'])" }
    if ($Note) { $content += " Note: $Note" }
    if ($content.Length -gt 1900) { $content = $content.Substring(0, 1900) }
    try {
        $curl = Get-Command curl.exe -ErrorAction Stop
        $out = & $curl.Source -sS -o NUL -w "%{http_code}" --form-string "content=$content" -F "file=@$toSend" $Webhook
        if ("$out" -match "^2") { $sent = $true; Say "Sent. Thanks!" Green } else { Say "Upload failed (HTTP $out)." Yellow }
    } catch {
        Say "Upload failed: $($_.Exception.Message)" Yellow
    }
}
if (-not $sent -and -not $Unattended) {
    Say "Please send the zip on your Desktop to the host (drag it into Discord)." Yellow
    try { Start-Process explorer.exe "/select,`"$zip`"" } catch { }
}
Write-Host "RESULT: report $zip sent=$sent"
if (-not $Unattended) {
    Say ""
    Read-Host "Done. Press Enter to close"
}
