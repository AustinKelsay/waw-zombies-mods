<#
.SYNOPSIS
  Fingerprint a World at War install and its deployed waw_gauntlet mod for co-op parity checks (#131).

.DESCRIPTION
  Windows twin of scripts/preflight_fingerprint.py (same JSON report shape, no dependencies beyond
  Windows PowerShell 5.1 or PowerShell 7). It only reads: nothing is uploaded, and the one file it
  can write is the -Out report. Each player runs it and shares the -Paste block (full hashes; no
  folder paths or names a player chose, apart from -Label). -Diff here, or --diff in the Python
  script, lists every file that differs between two saved blocks or JSON reports. JSON reports hold
  local folder paths. A report's checks catch truncation and hand edits; they are not a signature.

  Keys are lowercase and lookups ignore letter case.

  Hashed (SHA-256):
    game/CoDWaW.exe
    zone/<lang>/nazi_zombie_*.ff, localized_nazi_zombie_*.ff, *_patch.ff, patch.ff, common*.ff, code_post_gfx*.ff
    mod/mod.ff, mod/waw_gauntlet.iwd   (from <AppData>\mods\waw_gauntlet\)
    main/iw_*.iwd, main/localized_*.iwd (only with -IncludeMainIwds; slower)
    Zones and .iwd files without a stock name are reported as other-<start of hash>.
  Listed ("layout"): zone language folders, main/*.iwd names, loose asset folders in the game
  folder, and unexpected files in the deployed mod folder. Names that are not stock are replaced by
  a count and a short hash of the contents (stray .iwd files, loose folders and mod files are read
  for this).

  The -Paste block goes to the console output: to save it, redirect the "powershell -File" command.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Label client -Paste

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Label client -Out client.json

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Diff host.txt,client.txt
#>
[CmdletBinding()]
param(
    [string]$GameDir = "",
    [string]$AppData = "",
    [switch]$NoMod,
    [string]$Lang = "auto",
    [string]$Label = "",
    [switch]$IncludeMainIwds,
    [string]$Out = "",
    [switch]$Json,
    [switch]$Paste,
    [string[]]$Diff = @()
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$ReportSchema = 3
$ToolName = "waw_gauntlet-preflight-fingerprint"
$ModName = "waw_gauntlet"
$ZonePatterns = @("nazi_zombie_*.ff", "localized_nazi_zombie_*.ff", "*_patch.ff", "patch.ff", "common*.ff", "code_post_gfx*.ff")
$MainIwdPatterns = @("iw_*.iwd", "localized_*.iwd")
$RequiredKeys = @(
    "game/codwaw.exe",
    "zone/{lang}/common.ff",
    "zone/{lang}/code_post_gfx.ff",
    "zone/{lang}/nazi_zombie_prototype.ff",
    "zone/{lang}/nazi_zombie_asylum.ff",
    "zone/{lang}/nazi_zombie_sumpf.ff",
    "zone/{lang}/nazi_zombie_factory.ff",
    "zone/{lang}/nazi_zombie_asylum_patch.ff",
    "zone/{lang}/nazi_zombie_sumpf_patch.ff",
    "zone/{lang}/nazi_zombie_factory_patch.ff",
    "mod/mod.ff",
    "mod/$ModName.iwd"
)
# Folders that let the game load loose files a clean install does not have.
$LooseGameDirs = @("animtrees", "fx", "maps", "mods", "raw", "weapons", "xanim")
# Layout groups that must be equal for a MATCH.
$StrayGroups = @("loose_game_dirs", "main_iwds", "mod_extra_files")
# Written next to the deployed mod by the game, or by build_mod.deploy_mod (.deploy.lock).
$ModRuntimeFiles = @("console.log", "console_mp.log", "missingasset.csv", ".deploy.lock")
# Why a zone matters, appended to its line in a diff (#123, #131).
$ZoneHints = @{
    "nazi_zombie_sumpf_patch.ff" = "Shi No Numa's dog.atr resolves to this zone"
    "nazi_zombie_factory_patch.ff" = "Der Riese's dog.atr resolves to this zone"
    "nazi_zombie_sumpf.ff" = "Shi No Numa dog xanim names and Acid/Cryo FX, as observed on the host"
    "nazi_zombie_factory.ff" = "Der Riese dog xanim names and Acid/Cryo FX, as observed on the host"
}
$StockLangs = @(
    "chinese", "english", "french", "german", "italian", "japanese", "korean", "polish", "russian", "spanish", "taiwanese"
)
# Zone names that may be printed, without "localized_", "_patch" and ".ff". Any other name may be a
# player's own, so it is replaced by the start of the file's hash.
$StockZoneStems = @(
    "code_post_gfx", "code_post_gfx_mp", "common", "common_mp", "patch", "patch_mp", "nazi_zombie_prototype",
    "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory", "ber1", "ber2", "ber3", "ber3b", "credits", "mak",
    "oki2", "oki3", "outro", "pby_fly", "pel1", "pel1a", "pel1b", "pel2", "see1", "see2", "sniper", "mp_airfield",
    "mp_asylum", "mp_bgate", "mp_castle", "mp_courtyard", "mp_docks", "mp_dome", "mp_downfall", "mp_drum", "mp_hangar",
    "mp_kneedeep", "mp_kwai", "mp_makin", "mp_makin_day", "mp_nachtfeuer", "mp_outskirts", "mp_roundhouse", "mp_seelow",
    "mp_shrine", "mp_stalingrad", "mp_suburban", "mp_subway", "mp_vodka"
)
$StockIwdPattern = "^(iw_|localized_(" + ($StockLangs -join "|") + ")_iw)[0-9]{2}\.iwd$"
# The only folder names and extensions a stray mod file may show; the rest print as "other".
$KnownModDirs = @(
    "animscripts", "animtrees", "clientscripts", "fx", "images", "maps", "materials", "mods", "players", "raw", "screenshots",
    "sound", "ui", "ui_mp", "video", "vision", "waw_gauntlet", "weapons", "xanim", "xmodel", "zone"
)
$KnownExts = @(
    "arena", "atr", "bak", "bik", "cfg", "csc", "csv", "dds", "dll", "efx", "exe", "ff", "gsc", "iwd", "iwi", "log", "menu",
    "str", "txt", "vision", "wav", "zip"
)
$DefaultLang = "english"
$PasteMark = "WAW-FINGERPRINT"
$PasteBegin = "WAW-FINGERPRINT BEGIN"
$PasteEnd = "WAW-FINGERPRINT END"

function Get-DefaultGameDir {
    if ($env:WAW_GAME_DIR) { return $env:WAW_GAME_DIR }
    $candidates = @()
    try {
        $steam = (Get-ItemProperty -Path "HKCU:\Software\Valve\Steam" -Name SteamPath -ErrorAction Stop).SteamPath
        if ($steam) { $candidates += (Join-Path $steam "steamapps\common\Call of Duty World at War") }
    } catch { }
    $pf86 = [Environment]::GetFolderPath("ProgramFilesX86")
    if ($pf86) { $candidates += (Join-Path $pf86 "Steam\steamapps\common\Call of Duty World at War") }
    foreach ($c in $candidates) { if (Test-Path -LiteralPath (Join-Path $c "CoDWaW.exe")) { return $c } }
    if ($candidates.Count -gt 0) { return $candidates[0] }
    return ""
}

function Get-DefaultAppData {
    if ($env:WAW_APPDATA) { return $env:WAW_APPDATA }
    return (Join-Path $env:LOCALAPPDATA "Activision\CoDWaW")
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Test-AnyPattern([string]$Name, [string[]]$Patterns) {
    foreach ($p in $Patterns) { if ($Name -like $p) { return $true } }
    return $false
}

function Get-Utf8Sha256([string]$Text) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text)
        return (($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join "")
    } finally { $sha.Dispose() }
}

function Get-SortedNames([string[]]$Names) {
    # Ordinal order, like Python's sorted(). Callers wrap the result in @().
    $list = New-Object System.Collections.Generic.List[string]
    foreach ($n in @($Names)) { if ($n) { $list.Add($n) } }
    $list.Sort([System.StringComparer]::Ordinal)
    return $list.ToArray()
}

function Get-Entries([string]$Dir) {
    # Lowercase name -> item. The all-lowercase spelling wins over another one of the same name.
    $map = @{}
    if (-not $Dir -or -not (Test-Path -LiteralPath $Dir -PathType Container)) { return $map }
    foreach ($item in @(Get-ChildItem -LiteralPath $Dir -Force)) {
        $low = $item.Name.ToLowerInvariant()
        $old = $null
        if ($map.ContainsKey($low)) { $old = $map[$low].Name }
        if ($null -eq $old -or $item.Name -ceq $low -or
            ($old -cne $low -and [string]::CompareOrdinal($item.Name, $old) -lt 0)) { $map[$low] = $item }
    }
    return $map
}

function Find-Entry([string]$Dir, [string[]]$Names) {
    # Full path of the file or folder at Dir/Names..., ignoring letter case; "" when absent.
    foreach ($n in $Names) {
        $map = Get-Entries $Dir
        if (-not $map.ContainsKey($n)) { return "" }
        $Dir = $map[$n].FullName
    }
    return $Dir
}

function Test-File([string]$Path) {
    return [bool]($Path -and (Test-Path -LiteralPath $Path -PathType Leaf))
}

function Test-StockZone([string]$Name) {
    $stem = $Name -creplace '\.ff$', '' -creplace '^localized_', ''
    return (($StockZoneStems -ccontains $stem) -or ($StockZoneStems -ccontains ($stem -creplace '_patch$', '')))
}

function Get-InstalledLangs([string]$Game) {
    $map = Get-Entries (Find-Entry $Game @("zone"))
    $names = @($map.Keys | Where-Object { Find-Entry $map[$_].FullName @("common.ff") })
    return (Get-SortedNames $names)
}

function Resolve-Lang([string]$Game, [string]$Wanted) {
    $Wanted = $Wanted.ToLowerInvariant()
    if ($Wanted -cne "auto") {
        if ($StockLangs -cnotcontains $Wanted) { throw ("unknown language folder; use one of " + ($StockLangs -join ", ")) }
        return $Wanted
    }
    $langs = @(Get-InstalledLangs $Game | Where-Object { $StockLangs -ccontains $_ })
    if ($langs.Count -eq 0 -or $langs -ccontains $DefaultLang) { return $DefaultLang }
    return $langs[0]
}

function Get-WalkedFiles([string]$Dir) {
    # Relative path (forward slashes) -> full path of every file below Dir.
    $map = New-Object "System.Collections.Generic.Dictionary[string,string]"
    if ($Dir) {
        $base = (Get-Item -LiteralPath $Dir -Force).FullName.TrimEnd("\", "/")
        foreach ($f in @(Get-ChildItem -LiteralPath $Dir -Recurse -File -Force)) {
            $map[$f.FullName.Substring($base.Length + 1).Replace("\", "/")] = $f.FullName
        }
    }
    return , $map
}

function Get-StrayToken([string]$Name, $Files, [bool]$WithNames) {
    # "name x<count> #<start of a hash>"; see _stray_token() in the Python twin.
    $zero = [char]0
    $rows = @(Get-SortedNames @($Files.Keys | ForEach-Object { $_.ToLowerInvariant() + [string]$zero + (Get-Sha256 $Files[$_]) }))
    $count = $rows.Count
    if (-not $WithNames) { $rows = @($rows | ForEach-Object { $_.Substring($_.LastIndexOf($zero) + 1) }) }
    return "$Name x$count #" + (Get-Utf8Sha256 ($rows -join "`n")).Substring(0, 12)
}

function Get-MaskedModFiles($Files) {
    # players/profiles/Someone/config.cfg -> "players:cfg x1 #<hash>": no name a player chose survives.
    $groups = @{}
    foreach ($rel in @($Files.Keys)) {
        $parts = @($rel.ToLowerInvariant().Split("/"))
        $name = $parts[$parts.Count - 1]
        $top = "other"
        if ($parts.Count -eq 1) { $top = "top" } elseif ($KnownModDirs -ccontains $parts[0]) { $top = $parts[0] }
        $ext = "other"
        $dot = $name.LastIndexOf(".")
        if ($dot -ge 0 -and $KnownExts -ccontains $name.Substring($dot + 1)) { $ext = $name.Substring($dot + 1) }
        $group = "${top}:$ext"
        if (-not $groups.ContainsKey($group)) { $groups[$group] = New-Object "System.Collections.Generic.Dictionary[string,string]" }
        $groups[$group][$rel] = $Files[$rel]
    }
    return @(Get-SortedNames @($groups.Keys) | ForEach-Object { Get-StrayToken $_ $groups[$_] $false })
}

function Get-Layout([string]$Game, [string]$ModAppData) {
    $entries = Get-Entries $Game
    $loose = @($LooseGameDirs | Where-Object { $entries.ContainsKey($_) -and $entries[$_].PSIsContainer })
    $main = Get-Entries (Find-Entry $Game @("main"))
    $iwds = @($main.Keys | Where-Object { $_.EndsWith(".iwd") -and -not $main[$_].PSIsContainer })
    $otherIwds = New-Object "System.Collections.Generic.Dictionary[string,string]"
    foreach ($n in @($iwds | Where-Object { $_ -cnotmatch $StockIwdPattern })) { $otherIwds[$n] = $main[$n].FullName }
    $iwdNames = @(Get-SortedNames @($iwds | Where-Object { $_ -cmatch $StockIwdPattern }))
    if ($otherIwds.Count -gt 0) { $iwdNames += (Get-StrayToken "other" $otherIwds $false) }
    $langs = @(Get-InstalledLangs $Game)
    $langNames = @(Get-SortedNames @($langs | Where-Object { $StockLangs -ccontains $_ }))
    if ($langs.Count -gt $langNames.Count) { $langNames += "other x$($langs.Count - $langNames.Count)" }
    $extra = New-Object "System.Collections.Generic.Dictionary[string,string]"
    if ($ModAppData) {
        $expected = @("mod.ff", "$ModName.iwd") + $ModRuntimeFiles
        $modFiles = Get-WalkedFiles (Find-Entry $ModAppData @("mods", $ModName))
        foreach ($rel in @($modFiles.Keys)) {
            if ($expected -cnotcontains $rel.ToLowerInvariant()) { $extra[$rel] = $modFiles[$rel] }
        }
    }
    return [ordered]@{
        # "mods" holds folders a player named; the others hold paths the game itself looks up.
        loose_game_dirs = @($loose | ForEach-Object { Get-StrayToken $_ (Get-WalkedFiles $entries[$_].FullName) ($_ -cne "mods") })
        main_iwds       = @($iwdNames)
        mod_extra_files = @(Get-MaskedModFiles $extra)
        zone_langs      = @($langNames)
    }
}

function Get-Targets([string]$Game, [string]$ModAppData) {
    # A name that is not stock has the key prefix "?"; New-Report replaces it by the hash.
    $targets = @{ "game/codwaw.exe" = (Find-Entry $Game @("codwaw.exe")) }
    $zone = Get-Entries (Find-Entry $Game @("zone", $Lang))
    foreach ($n in $zone.Keys) {
        if (Test-AnyPattern $n $ZonePatterns) {
            $mark = if (Test-StockZone $n) { "" } else { "?" }
            $targets["${mark}zone/$Lang/$n"] = $zone[$n].FullName
        }
    }
    if ($IncludeMainIwds) {
        $main = Get-Entries (Find-Entry $Game @("main"))
        foreach ($n in $main.Keys) {
            if (Test-AnyPattern $n $MainIwdPatterns) {
                $mark = if ($n -cmatch $StockIwdPattern) { "" } else { "?" }
                $targets["${mark}main/$n"] = $main[$n].FullName
            }
        }
    }
    foreach ($n in @("mod.ff", "$ModName.iwd")) {
        if ($ModAppData) { $targets["mod/$n"] = Find-Entry $ModAppData @("mods", $ModName, $n) }
    }
    return $targets
}

function Get-FilesDigest($Files) {
    # Ordinal key order matches Python's sorted() so both scripts compute the same digest.
    return (Get-Utf8Sha256 (@(Get-SortedNames @($Files.Keys) | ForEach-Object { "$_ $($Files[$_].sha256)" }) -join "`n"))
}

function Get-MissingKeys($Report) {
    # Required files that are absent or empty.
    return @($RequiredKeys | ForEach-Object { $_.Replace("{lang}", $Report.lang) } |
        Where-Object { -not $Report.files.Contains($_) -or $Report.files[$_].size -eq 0 })
}

function Get-OneLine([string]$Text) {
    # Printable ASCII on one line, so a label survives any console and chat.
    return ($Text -creplace '[^\x21-\x7e]+', ' ').Trim()
}

function New-Report([string]$Game, [string]$ModAppData) {
    $targets = Get-Targets $Game $ModAppData
    $found = @{}
    foreach ($key in @($targets.Keys)) {
        if (-not (Test-File $targets[$key])) { continue }
        $hash = Get-Sha256 $targets[$key]
        $name = $key
        if ($key.StartsWith("?")) {
            $slash = $key.LastIndexOf("/")
            $name = $key.Substring(1, $slash) + "other-" + $hash.Substring(0, 12) + $key.Substring($key.LastIndexOf("."))
        }
        $found[$name] = [ordered]@{ sha256 = $hash; size = [int64](New-Object System.IO.FileInfo $targets[$key]).Length }
    }
    $files = [ordered]@{}
    foreach ($key in @(Get-SortedNames @($found.Keys))) { $files[$key] = $found[$key] }
    $os = [System.Environment]::OSVersion
    $report = [ordered]@{
        schema   = $ReportSchema
        tool     = $ToolName
        label    = (Get-OneLine $Label)
        platform = (Get-OneLine "$($os.Platform) $($os.Version)")
        lang     = $Lang
        roots    = [ordered]@{ game = $Game; appdata = $ModAppData }
        files    = $files
        missing  = @()
        layout   = (Get-Layout $Game $ModAppData)
        digest   = (Get-FilesDigest $files)
        check    = ""
    }
    $report.missing = @(Get-MissingKeys $report)
    $report.check = Get-ReportCheck $report
    return $report
}

function Get-PasteBody($Report) {
    # Every line of the paste block that "check" covers; same as _paste_body() in the Python twin.
    $lines = @("schema $($Report.schema)")
    foreach ($k in @("label", "platform", "lang")) { $lines += "$k $($Report[$k])".TrimEnd() }
    foreach ($k in @(Get-SortedNames @($Report.files.Keys))) { $lines += "file $($Report.files[$k].sha256) $($Report.files[$k].size) $k" }
    foreach ($k in $Report.missing) { $lines += "missing $k" }
    foreach ($k in @(Get-SortedNames @($Report.layout.Keys))) { $lines += "layout $k=" + (@($Report.layout[$k]) -join "|") }
    return @($lines + "digest $($Report.digest)")
}

function Get-ReportCheck($Report) {
    return (Get-Utf8Sha256 (@(Get-PasteBody $Report) -join "`n"))
}

function Format-Paste($Report) {
    return (@(@($PasteBegin) + @(Get-PasteBody $Report) + @("check $($Report.check)", $PasteEnd)) -join "`n")
}

function Confirm-Report($Report) {
    # The report, if its content has the right shape and its digest and check fit.
    if ("$($Report.schema)" -cne "$ReportSchema") { throw "unsupported schema: re-run the current script on that machine" }
    $bad = ($StockLangs -cnotcontains $Report.lang)
    foreach ($k in $Report.files.Keys) {
        $info = $Report.files[$k]
        if ($k -cne $k.ToLowerInvariant() -or $info.sha256 -cnotmatch '^[0-9a-f]{64}$' -or
            -not ($info.size -is [int] -or $info.size -is [long])) { $bad = $true }
    }
    if ($bad) { throw "malformed fingerprint report" }
    if ((Get-FilesDigest $Report.files) -cne $Report.digest -or (Get-ReportCheck $Report) -cne $Report.check) {
        throw "check mismatch: the report is truncated or edited"
    }
    return $Report
}

function New-EmptyReport {
    return [ordered]@{
        schema = ""; label = ""; platform = ""; lang = ""; files = [ordered]@{}; missing = @(); layout = [ordered]@{}; digest = ""; check = ""
    }
}

function Read-Paste([string]$Text) {
    # Chat lines around and between the block's lines are ignored.
    # Markers are counted anywhere in the text: a chat prefix on a line must not hide a second block.
    foreach ($mark in @($PasteBegin, $PasteEnd)) {
        if ([regex]::Matches($Text, [regex]::Escape($mark)).Count -gt 1) {
            throw "more than one $PasteBegin or ${PasteEnd}: save each block to its own file"
        }
    }
    $lines = @($Text -split '\r\n|\n|\r' | ForEach-Object { ($_ -creplace '^[\s>`]+', '').TrimEnd() })
    $start = [array]::IndexOf($lines, $PasteBegin)
    $end = -1
    if ($start -ge 0) { $end = [array]::IndexOf($lines, $PasteEnd, $start) }
    if ($end -lt 0) { throw "no complete $PasteBegin .. $PasteEnd block" }
    $report = New-EmptyReport
    $seen = New-Object "System.Collections.Generic.HashSet[string]"
    for ($i = $start + 1; $i -lt $end; $i++) {
        $kind, $rest = $lines[$i].Split([string[]]@(" "), 2, [System.StringSplitOptions]::None)
        $rest = "$rest"
        if (@("file", "missing", "layout", "schema", "label", "platform", "lang", "digest", "check") -ccontains $kind) {
            # "file" repeats by key, "layout" by group name; the rest stand alone.
            $name = ""
            if ($kind -ceq "file") { $name = @($rest.Split([string[]]@(" "), 3, [System.StringSplitOptions]::None))[-1] }
            elseif ($kind -ceq "missing") { $name = $rest }
            elseif ($kind -ceq "layout") { $name = $rest.Split("=")[0] }
            if (-not $seen.Add("$kind $name")) { throw "repeated $kind line: copy the block again" }
        }
        if ($kind -ceq "file") {
            if ($rest -cnotmatch '^(\S+) ([0-9]+) (.+)$') { throw "bad file line: copy the block again" }
            $report.files[$Matches[3]] = [ordered]@{ sha256 = $Matches[1]; size = [int64]$Matches[2] }
        } elseif ($kind -ceq "missing") {
            $report.missing = @($report.missing) + $rest
        } elseif ($kind -ceq "layout") {
            $name, $values = $rest.Split([string[]]@("="), 2, [System.StringSplitOptions]::None)
            $report.layout[$name] = if ($values) { @($values.Split("|")) } else { @() }
        } elseif (@("schema", "label", "platform", "lang", "digest", "check") -ccontains $kind) {
            $report[$kind] = $rest
        }
    }
    return (Confirm-Report $report)
}

function Get-Strings($Value) {
    if ($null -eq $Value -or $Value -isnot [array]) { throw "malformed fingerprint report" }
    foreach ($v in $Value) { if ($v -isnot [string]) { throw "malformed fingerprint report" } }
    return $Value
}

function Read-Report([string]$Path) {
    # A JSON report (-Out / --out) or a saved paste block. ReadAllText detects UTF-8 and UTF-16 by BOM.
    $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    $text = [System.IO.File]::ReadAllText($full)
    if ($text.Contains($PasteBegin)) { return (Read-Paste $text) }
    $json = $text | ConvertFrom-Json
    if ($json -isnot [System.Management.Automation.PSCustomObject]) { throw "not a fingerprint report" }
    $report = New-EmptyReport
    $report.schema = $json.schema
    if ("$($report.schema)" -cne "$ReportSchema") { throw "unsupported schema: re-run the current script on that machine" }
    foreach ($k in @("label", "platform", "lang", "digest", "check")) {
        if ($json.$k -isnot [string]) { throw "malformed fingerprint report" }
        $report[$k] = $json.$k
    }
    foreach ($k in @("files", "layout")) {
        if ($json.$k -isnot [System.Management.Automation.PSCustomObject]) { throw "malformed fingerprint report" }
    }
    foreach ($p in $json.files.PSObject.Properties) {
        $report.files[$p.Name] = [ordered]@{ sha256 = $p.Value.sha256; size = $p.Value.size }
    }
    $report.missing = @(Get-Strings $json.missing)
    foreach ($p in $json.layout.PSObject.Properties) { $report.layout[$p.Name] = @(Get-Strings $p.Value) }
    return (Confirm-Report $report)
}

function Compare-Reports($A, $B) {
    $fa = $A.files; $fb = $B.files
    $onlyA = @(Get-SortedNames @($fa.Keys | Where-Object { -not $fb.Contains($_) }))
    $onlyB = @(Get-SortedNames @($fb.Keys | Where-Object { -not $fa.Contains($_) }))
    $shared = @($fa.Keys | Where-Object { $fb.Contains($_) })
    $changed = @(Get-SortedNames @($shared | Where-Object { $fa[$_].sha256 -cne $fb[$_].sha256 }))
    $notCompared = 0
    if ($A.lang -cne $B.lang) {
        # Zone names carry the language, so these are not "missing" on either side.
        $notCompared = $onlyA.Count + $onlyB.Count
        $onlyA = @($onlyA | Where-Object { $_ -cnotmatch '^(zone/|main/localized_)' })
        $onlyB = @($onlyB | Where-Object { $_ -cnotmatch '^(zone/|main/localized_)' })
        $notCompared -= $onlyA.Count + $onlyB.Count
    }
    $missingA = @(Get-MissingKeys $A)
    $missingB = @(Get-MissingKeys $B)
    $layout = @(Get-SortedNames @(@(@($A.layout.Keys) + @($B.layout.Keys)) | Select-Object -Unique |
        Where-Object { (@($A.layout[$_]) -join "|") -cne (@($B.layout[$_]) -join "|") }))
    $strays = @($layout | Where-Object { $StrayGroups -ccontains $_ })
    $mainA = @($fa.Keys | Where-Object { $_.StartsWith("main/") }).Count
    $mainB = @($fb.Keys | Where-Object { $_.StartsWith("main/") }).Count
    return [ordered]@{
        only_a = $onlyA; only_b = $onlyB; changed = $changed; same = $shared.Count - $changed.Count
        missing_a = $missingA; missing_b = $missingB
        lang_a = $A.lang; lang_b = $B.lang; not_compared = $notCompared
        layout = $layout
        # Advisory: this one and "zone_langs" in "layout" do not decide "identical".
        main_iwds_compared = ($mainA -gt 0 -and $mainB -gt 0)
        identical = ($fa.Count -gt 0 -and $fb.Count -gt 0 -and $A.lang -ceq $B.lang -and
            ($onlyA.Count + $onlyB.Count + $changed.Count + $missingA.Count + $missingB.Count + $strays.Count) -eq 0)
    }
}

function Get-Hint([string]$Key) {
    $name = $Key.Substring($Key.LastIndexOf("/") + 1)
    if ($ZoneHints.ContainsKey($name)) { return "  ($($ZoneHints[$name]))" }
    return ""
}

function Format-Diff($A, $B, $R) {
    # Same lines as format_diff() in the Python twin.
    $na = if ($A.label) { $A.label } else { "a" }
    $nb = if ($B.label) { $B.label } else { "b" }
    if ($na -ceq $nb) { $na = "a"; $nb = "b" }
    $sides = @(@($na, $A, $R.missing_a), @($nb, $B, $R.missing_b))
    $lines = @("Fingerprint diff $na vs ${nb}: $($R.same) identical")
    if ($R.lang_a -cne $R.lang_b) {
        $lines += "  LANGUAGE  $na=$($R.lang_a) $nb=$($R.lang_b): $($R.not_compared) zone and localized files" +
            " were not compared; use the same language on both machines"
    }
    foreach ($s in $sides) { if ($s[1].files.Count -eq 0) { $lines += "  EMPTY     $($s[0])  no files hashed (wrong game folder?)" } }
    foreach ($s in $sides) { foreach ($k in $s[2]) { $lines += "  MISSING   $($s[0])  $k$(Get-Hint $k)" } }
    foreach ($k in $R.changed) {
        $ha = $A.files[$k].sha256.Substring(0, 16); $hb = $B.files[$k].sha256.Substring(0, 16)
        $lines += "  DIFFERS   $k  $na=$ha $nb=$hb$(Get-Hint $k)"
    }
    foreach ($k in $R.only_a) { $lines += "  ONLY $na  $k$(Get-Hint $k)" }
    foreach ($k in $R.only_b) { $lines += "  ONLY $nb  $k$(Get-Hint $k)" }
    foreach ($k in $R.layout) {
        $va = @($A.layout[$k]) -join ", "; if (-not $va) { $va = "none" }
        $vb = @($B.layout[$k]) -join ", "; if (-not $vb) { $vb = "none" }
        $lines += "  LAYOUT    $k  $na=[$va] $nb=[$vb]"
    }
    if (-not $R.main_iwds_compared) {
        $lines += "  NOTE      main/*.iwd not hashed on both sides: re-run both with --include-main-iwds / -IncludeMainIwds"
    }
    if ($R.identical) {
        $lines += "MATCH: every hashed file is identical"
    } elseif ($R.lang_a -cne $R.lang_b) {
        $lines += "MISMATCH: different language folders"
    } elseif (($R.only_a.Count + $R.only_b.Count + $R.changed.Count) -gt 0) {
        $lines += "MISMATCH: installs differ"
    } elseif (@($R.layout | Where-Object { $StrayGroups -ccontains $_ }).Count -gt 0) {
        $lines += "MISMATCH: stray files differ, see the LAYOUT lines"
    } else {
        $lines += "INCOMPLETE: required files are missing or empty, so the installs cannot be called identical"
    }
    return ($lines -join "`n")
}

function Stop-WithError([string]$Message) {
    # No error message holds a path: a player may paste it.
    [Console]::Error.WriteLine("ERROR: $Message")
    exit 2
}

function Test-OwnError($Record) {
    # True for this script's own throw "text". Other messages may hold a path.
    return ($Record.CategoryInfo.Category -eq "OperationStopped" -and $Record.TargetObject -is [string])
}

# "-Diff a.txt,b.txt" arrives as one string under "powershell -File"; split it.
if ($Diff.Count -eq 1 -and $Diff[0].Contains(",")) { $Diff = $Diff[0].Split(",") }
if ($Diff.Count -gt 0) {
    if ($Diff.Count -ne 2) { Stop-WithError "-Diff takes exactly two report paths (a.txt,b.txt)" }
    try {
        $a = Read-Report $Diff[0]
        $b = Read-Report $Diff[1]
    } catch {
        if (Test-OwnError $_) { Stop-WithError $_.Exception.Message }
        $cause = $_.Exception.GetBaseException()
        if ($cause -is [System.IO.IOException] -or $cause -is [System.UnauthorizedAccessException]) { Stop-WithError "cannot read a report file" }
        Stop-WithError "not a fingerprint report"
    }
    if ($a.check -ceq $b.check) {
        Stop-WithError "both files hold the same report; save the other machine's, or re-run one side with another -Label"
    }
    $r = Compare-Reports $a $b
    if ($Json) { $r | ConvertTo-Json -Depth 4 } else { Write-Output (Format-Diff $a $b $r) }
    if ($r.identical) { exit 0 } else { exit 1 }
}

if (-not $GameDir) { $GameDir = Get-DefaultGameDir }
$modRoot = ""
try {
    if (-not $GameDir -or -not (Test-Path -LiteralPath $GameDir -PathType Container)) { throw "game folder not found (pass -GameDir)" }
    $entries = Get-Entries $GameDir
    if (-not ($entries.ContainsKey("codwaw.exe") -or $entries.ContainsKey("zone"))) {
        throw "not a World at War folder: no CoDWaW.exe and no zone folder (pass -GameDir)"
    }
    $Lang = Resolve-Lang $GameDir $Lang
    if ((Get-OneLine $Label).Contains($PasteMark)) { throw "-Label must not contain $PasteMark" }
    if (-not $NoMod) { $modRoot = if ($AppData) { $AppData } else { Get-DefaultAppData } }
    $report = New-Report $GameDir $modRoot
} catch {
    if (Test-OwnError $_) { Stop-WithError $_.Exception.Message }
    Stop-WithError "cannot read a file or folder of the game or the mod; close the game and check the permissions"
}
$text = $report | ConvertTo-Json -Depth 5
if ($Out) {
    try {
        $outDir = Split-Path -Parent $Out
        if ($outDir -and -not (Test-Path -LiteralPath $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }
        [System.IO.File]::WriteAllText([System.IO.Path]::GetFullPath($Out), $text + "`n", (New-Object System.Text.UTF8Encoding($false)))
    } catch { Stop-WithError "cannot write the report file" }
    [Console]::Error.WriteLine("Wrote $Out ($($report.files.Count) files, digest $($report.digest.Substring(0, 16)))")
}
if ($Json) {
    Write-Output $text
}
if ($Paste) {
    # Not Write-Output: a console host may wrap or recode long lines.
    foreach ($line in (Format-Paste $report).Split("`n")) { [Console]::Out.WriteLine($line) }
} elseif (-not $Json -and -not $Out) {
    $name = if ($Label) { $Label } else { "unlabeled" }
    Write-Output "$ToolName ($name, $($report.platform), lang=$Lang)"
    foreach ($k in $report.files.Keys) {
        $f = $report.files[$k]
        Write-Output ("  {0}  {1,12}  {2}" -f $f.sha256.Substring(0, 16), $f.size, $k)
    }
    if ($report.missing.Count -gt 0) { Write-Output ("  MISSING: " + ($report.missing -join ", ")) }
    foreach ($k in $report.layout.Keys) {
        $values = @($report.layout[$k]) -join ", "
        if (-not $values) { $values = "none" }
        Write-Output "  layout ${k}: $values"
    }
    Write-Output "  digest $($report.digest)"
}
if ($report.missing.Count -gt 0) { [Console]::Error.WriteLine("WARNING: missing " + ($report.missing -join ", ")) }
exit 0
