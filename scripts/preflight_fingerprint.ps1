<#
.SYNOPSIS
  Fingerprint a World at War install and its deployed waw_gauntlet mod for co-op parity checks (#131).

.DESCRIPTION
  Windows twin of scripts/preflight_fingerprint.py (same JSON report shape, no dependencies beyond
  Windows PowerShell 5.1 or PowerShell 7). It only reads: nothing is uploaded, and the one file it
  can write is the -Out report. Each player runs it and shares the -Paste block (full hashes, no
  folder paths) or the JSON report; -Diff (here) or `python3 scripts/preflight_fingerprint.py --diff a.json b.json` lists every file
  that differs between two installs.

  Hashed (SHA-256):
    game/CoDWaW.exe
    zone/<lang>/nazi_zombie_*.ff, localized_nazi_zombie_*.ff, *_patch.ff, patch.ff, common*.ff, code_post_gfx*.ff
    mod/mod.ff, mod/waw_gauntlet.iwd   (from <AppData>\mods\waw_gauntlet\)
    main/iw_*.iwd, main/localized_*.iwd (only with -IncludeMainIwds; slower)
  Listed, not hashed ("layout"): zone language folders, main/*.iwd names, loose asset folders in
  the game folder, and unexpected files in the deployed mod folder.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Label client -Paste

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Label client -Out client.json

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Diff host.json,client.json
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

$ReportSchema = 1
$ToolName = "waw_gauntlet-preflight-fingerprint"
$ModName = "waw_gauntlet"
$ZonePatterns = @("nazi_zombie_*.ff", "localized_nazi_zombie_*.ff", "*_patch.ff", "patch.ff", "common*.ff", "code_post_gfx*.ff")
$MainIwdPatterns = @("iw_*.iwd", "localized_*.iwd")
$RequiredKeys = @(
    "game/CoDWaW.exe",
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
# Written by the game itself next to the deployed mod.
$ModRuntimeFiles = @("console.log", "console_mp.log", "missingasset.csv")
$DefaultLang = "english"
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
    foreach ($p in $Patterns) { if ($Name.ToLowerInvariant() -like $p.ToLowerInvariant()) { return $true } }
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

function Get-ZoneLangs([string]$Game) {
    $zone = Join-Path $Game "zone"
    if (-not (Test-Path -LiteralPath $zone -PathType Container)) { return }
    $names = @(Get-ChildItem -LiteralPath $zone -Directory |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "common.ff") -PathType Leaf } |
        ForEach-Object { $_.Name })
    return (Get-SortedNames $names)
}

function Resolve-Lang([string]$Game, [string]$Wanted) {
    if ($Wanted -ne "auto") { return $Wanted }
    $langs = @(Get-ZoneLangs $Game)
    if ($langs.Count -eq 0 -or $langs -ccontains $DefaultLang) { return $DefaultLang }
    return $langs[0]
}

function Get-Layout([string]$Game, [string]$ModAppData) {
    $loose = @($LooseGameDirs | Where-Object { Test-Path -LiteralPath (Join-Path $Game $_) -PathType Container })
    $iwds = @()
    $mainDir = Join-Path $Game "main"
    if (Test-Path -LiteralPath $mainDir -PathType Container) {
        $iwds = @(Get-ChildItem -LiteralPath $mainDir | Where-Object { $_.Name.ToLowerInvariant().EndsWith(".iwd") } | ForEach-Object { $_.Name })
    }
    $extra = @()
    if ($ModAppData) {
        $modDir = Join-Path (Join-Path $ModAppData "mods") $ModName
        if (Test-Path -LiteralPath $modDir -PathType Container) {
            $base = (Get-Item -LiteralPath $modDir).FullName
            $expected = @("mod.ff", "$ModName.iwd") + $ModRuntimeFiles
            $extra = @(Get-ChildItem -LiteralPath $modDir -Recurse -File |
                ForEach-Object { $_.FullName.Substring($base.Length + 1).Replace("\", "/") } |
                Where-Object { $expected -cnotcontains $_.ToLowerInvariant() })
        }
    }
    return [ordered]@{
        loose_game_dirs = @($loose)
        main_iwds       = @(Get-SortedNames $iwds)
        mod_extra_files = @(Get-SortedNames $extra)
        zone_langs      = @(Get-ZoneLangs $Game)
    }
}

function Get-Targets([string]$Game, [string]$ModAppData) {
    $targets = @{}
    $exe = Join-Path $Game "CoDWaW.exe"
    if (Test-Path -LiteralPath $exe -PathType Leaf) { $targets["game/CoDWaW.exe"] = $exe }
    $zoneDir = Join-Path (Join-Path $Game "zone") $Lang
    if (Test-Path -LiteralPath $zoneDir -PathType Container) {
        Get-ChildItem -LiteralPath $zoneDir -File | Sort-Object Name | ForEach-Object {
            if (Test-AnyPattern $_.Name $ZonePatterns) { $targets["zone/$Lang/$($_.Name)"] = $_.FullName }
        }
    }
    if ($IncludeMainIwds) {
        $mainDir = Join-Path $Game "main"
        if (Test-Path -LiteralPath $mainDir -PathType Container) {
            Get-ChildItem -LiteralPath $mainDir -File | Sort-Object Name | ForEach-Object {
                if (Test-AnyPattern $_.Name $MainIwdPatterns) { $targets["main/$($_.Name)"] = $_.FullName }
            }
        }
    }
    if ($ModAppData) {
        $modDir = Join-Path (Join-Path $ModAppData "mods") $ModName
        foreach ($n in @("mod.ff", "$ModName.iwd")) {
            $p = Join-Path $modDir $n
            if (Test-Path -LiteralPath $p -PathType Leaf) { $targets["mod/$n"] = $p }
        }
    }
    return $targets
}

function New-Report([string]$Game, [string]$ModAppData) {
    $targets = Get-Targets $Game $ModAppData
    $files = [ordered]@{}
    $digestLines = @()
    # Ordinal key order matches Python's sorted() so both scripts compute the same digest.
    $keys = New-Object System.Collections.Generic.List[string]
    foreach ($k in $targets.Keys) { $keys.Add([string]$k) }
    $keys.Sort([System.StringComparer]::Ordinal)
    foreach ($key in $keys) {
        $item = Get-Item -LiteralPath $targets[$key]
        $hash = Get-Sha256 $item.FullName
        $files[$key] = [ordered]@{ sha256 = $hash; size = [int64]$item.Length }
        $digestLines += "$key $hash"
    }
    $missing = @()
    foreach ($k in $RequiredKeys) {
        $key = $k.Replace("{lang}", $Lang)
        if (-not $files.Contains($key)) { $missing += $key }
    }
    $os = [System.Environment]::OSVersion
    return [ordered]@{
        schema   = $ReportSchema
        tool     = $ToolName
        label    = $Label
        platform = "$($os.Platform) $($os.Version)"
        lang     = $Lang
        roots    = [ordered]@{ game = $Game; appdata = $ModAppData }
        files    = $files
        missing  = @($missing)
        layout   = (Get-Layout $Game $ModAppData)
        digest   = (Get-Utf8Sha256 ($digestLines -join "`n"))
    }
}

function Format-Paste($Report) {
    # Same block as format_paste() in the Python twin.
    $lines = @($PasteBegin, "schema $($Report.schema)")
    foreach ($k in @("label", "platform", "lang")) { $lines += "$k $($Report[$k])".TrimEnd() }
    foreach ($k in $Report.files.Keys) { $lines += "file $($Report.files[$k].sha256) $($Report.files[$k].size) $k" }
    foreach ($k in $Report.missing) { $lines += "missing $k" }
    foreach ($k in $Report.layout.Keys) { $lines += "layout $k=" + (@($Report.layout[$k]) -join "|") }
    $lines += @("digest $($Report.digest)", $PasteEnd)
    return ($lines -join "`n")
}

function Compare-Reports($A, $B) {
    $fa = @{}; $fb = @{}
    foreach ($p in $A.files.PSObject.Properties) { $fa[$p.Name] = $p.Value.sha256.ToLowerInvariant() }
    foreach ($p in $B.files.PSObject.Properties) { $fb[$p.Name] = $p.Value.sha256.ToLowerInvariant() }
    $onlyA = @($fa.Keys | Where-Object { -not $fb.ContainsKey($_) } | Sort-Object)
    $onlyB = @($fb.Keys | Where-Object { -not $fa.ContainsKey($_) } | Sort-Object)
    $shared = @($fa.Keys | Where-Object { $fb.ContainsKey($_) })
    $changed = @($shared | Where-Object { $fa[$_] -ne $fb[$_] } | Sort-Object)
    return [ordered]@{
        only_a    = $onlyA
        only_b    = $onlyB
        changed   = $changed
        same      = $shared.Count - $changed.Count
        identical = (($onlyA.Count + $onlyB.Count + $changed.Count) -eq 0)
    }
}

# "-Diff a.json,b.json" arrives as one string under "powershell -File"; split it.
if ($Diff.Count -eq 1 -and $Diff[0].Contains(",")) { $Diff = $Diff[0].Split(",") }
if ($Diff.Count -gt 0) {
    if ($Diff.Count -ne 2) { [Console]::Error.WriteLine("ERROR: -Diff takes exactly two report paths (a.json,b.json)"); exit 2 }
    $a = Get-Content -LiteralPath $Diff[0] -Raw | ConvertFrom-Json
    $b = Get-Content -LiteralPath $Diff[1] -Raw | ConvertFrom-Json
    $r = Compare-Reports $a $b
    if ($Json) {
        $r | ConvertTo-Json -Depth 4
    } else {
        $na = if ($a.label) { $a.label } else { "a" }
        $nb = if ($b.label) { $b.label } else { "b" }
        Write-Output "Fingerprint diff $na vs ${nb}: $($r.same) identical"
        foreach ($k in $r.changed) { Write-Output "  DIFFERS   $k" }
        foreach ($k in $r.only_a) { Write-Output "  ONLY $na  $k" }
        foreach ($k in $r.only_b) { Write-Output "  ONLY $nb  $k" }
        if ($r.identical) { Write-Output "MATCH: installs are identical" } else { Write-Output "MISMATCH: installs differ" }
    }
    if ($r.identical) { exit 0 } else { exit 1 }
}

if (-not $GameDir) { $GameDir = Get-DefaultGameDir }
if (-not $GameDir -or -not (Test-Path -LiteralPath $GameDir -PathType Container)) {
    [Console]::Error.WriteLine("ERROR: game folder not found: '$GameDir' (pass -GameDir)")
    exit 2
}
$modRoot = ""
if (-not $NoMod) { $modRoot = if ($AppData) { $AppData } else { Get-DefaultAppData } }

$Lang = Resolve-Lang $GameDir $Lang
$report = New-Report $GameDir $modRoot
$text = $report | ConvertTo-Json -Depth 5
if ($Out) {
    $outDir = Split-Path -Parent $Out
    if ($outDir -and -not (Test-Path -LiteralPath $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }
    [System.IO.File]::WriteAllText([System.IO.Path]::GetFullPath($Out), $text + "`n", (New-Object System.Text.UTF8Encoding($false)))
    Write-Output "Wrote $Out ($($report.files.Count) files, digest $($report.digest.Substring(0, 16)))"
}
if ($Json) {
    Write-Output $text
}
if ($Paste) {
    Write-Output (Format-Paste $report)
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
if ($report.missing.Count -gt 0) { Write-Warning ("missing " + ($report.missing -join ", ")) }
exit 0
