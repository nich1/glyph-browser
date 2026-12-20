<#
.SYNOPSIS
Runs Glyph's benchmark (scripts/bench/bench.py) on your own Windows PC, the
same way the "Benchmark (Windows)" workflow runs it on a GitHub runner.

.DESCRIPTION
Measures Glyph, official Firefox of the same version, LibreWolf and your
installed Google Chrome: cold startup, memory and Speedometer 3.1 by default,
on each browser's own defaults and with settings matched, three rounds. It
writes results.json and summary.md in the same format as the workflow's
bench-results artifact, so a PC run and a CI run can be compared.
docs/BENCHMARKS.md, "On your own PC", says what this script downloads, from
where, how each download is checked, where it writes, and what it cleans up.

Your own browsers, profiles and saved passwords are never used: every launch
gets a new, empty profile folder inside this script's work folder. Nothing
needs administrator rights, and Windows' certificate store is never changed
(which is why the real-site measurement, `sites`, cannot run here).

Prerequisites (the script checks each and stops with a message):
  - Windows 10 or 11, x64; Windows PowerShell 5.1 or PowerShell 7.
  - Python 3.10 or newer (python.org's installer, "Install for me only").
  - Git for Windows: its bash, curl, gpg, sha256sum and sha512sum run the
    same download-and-verify scripts CI runs.
  - 7-Zip (7z.exe), which unpacks Firefox's installer and LibreWolf's zip.
  - GitHub CLI (gh), signed in, only to download a Glyph build from CI
    (the default, or -GlyphRun).
  - About 5 GB free on the work folder's drive, and a few hours.
  - Close every browser first, and keep the PC plugged in.

.PARAMETER GlyphRun
Run id of a successful "Build (Windows x64)" run of nich1/glyph-browser.
Its glyph-windows-x64 artifact is downloaded with gh. Default (when no other
Glyph source is given): the latest successful scheduled (nightly, PGO) build
of main, the build the nightly benchmark measures.

.PARAMETER GlyphPackage
A Glyph package zip you already have (glyph-*.win64.zip, the
glyph-windows-x64 artifact's file), instead of downloading one.

.PARAMETER GlyphSha256
With -GlyphPackage: the zip's expected SHA-256; the run stops if it differs.

.PARAMETER GlyphExe
An installed Glyph's glyph.exe. Its folder is copied into the work folder
and the copy is measured, so the installed Glyph is never started or changed.

.PARAMETER Rounds
1 to 9 (3, as the workflow).

.PARAMETER Metrics
As the workflow's metrics input: startup, memory, speedometer; on demand
jetstream, motionmark, warm-startup, tabs, idle, video. Not sites.

.PARAMETER Measure
As the workflow's measure input, browsers separated by ';'.

.PARAMETER Settings
own, matched or both (both, as a manual workflow run).

.PARAMETER Settle
Seconds of idle before the memory readings (15).

.PARAMETER Idle
tabs and idle: seconds idle (120, as the workflow).

.PARAMETER OutDir
Where the results go. Default: %USERPROFILE%\glyph-bench\<date-time>.

.PARAMETER WorkDir
Where browsers are unpacked and profiles made; deleted at the end.
Default: a new folder under %TEMP%.

.PARAMETER KeepWorkDir
Keep the work folder (the unpacked browsers) instead of deleting it.

.PARAMETER CheckOnly
Check the prerequisites and print the plan; download and run nothing. When
a Glyph build is to come from CI, `gh auth status` asks api.github.com
whether gh is signed in.

.PARAMETER AllowRunningBrowsers
Run even though a browser is already running (its load skews the numbers).

.EXAMPLE
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bench\run-on-pc.ps1 -CheckOnly

.EXAMPLE
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bench\run-on-pc.ps1

.EXAMPLE
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bench\run-on-pc.ps1 -GlyphExe "$env:LOCALAPPDATA\Glyph\glyph.exe"
#>
[CmdletBinding()]
param(
    [string]$GlyphRun = '',
    [string]$GlyphPackage = '',
    [string]$GlyphSha256 = '',
    [string]$GlyphExe = '',
    [ValidateRange(1, 9)][int]$Rounds = 3,
    [string]$Metrics = 'startup,memory,speedometer',
    [string]$Measure = 'Glyph;Firefox;LibreWolf;Chrome',
    [ValidateSet('own', 'matched', 'both')][string]$Settings = 'both',
    [ValidateRange(0, 600)][int]$Settle = 15,
    [ValidateRange(10, 1800)][int]$Idle = 120,
    [string]$OutDir = '',
    [string]$WorkDir = '',
    [switch]$KeepWorkDir,
    [switch]$CheckOnly,
    [switch]$AllowRunningBrowsers
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Repo = 'nich1/glyph-browser'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Known = @('startup', 'memory', 'speedometer', 'jetstream', 'motionmark', 'warm-startup', 'tabs', 'idle', 'video')

function Stop-Run([string]$Message) {
    throw "run-on-pc.ps1: $Message"
}

function Write-Step([string]$Message) {
    Write-Host ''
    Write-Host "== $Message"
}

# ------------------------------------------------------------ prerequisites

# A full path, relative paths counted from PowerShell's current location.
function Resolve-FullPath([string]$Path) {
    $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    $full = [IO.Path]::GetFullPath($full).TrimEnd('\')
    if ($full.EndsWith(':')) { $full += '\' }
    return $full
}

# Whether one folder is the other or inside it (either way round).
function Test-PathOverlap([string]$First, [string]$Second) {
    $one = $First.TrimEnd('\') + '\'
    $two = $Second.TrimEnd('\') + '\'
    return $one.StartsWith($two, [StringComparison]::OrdinalIgnoreCase) -or $two.StartsWith($one, [StringComparison]::OrdinalIgnoreCase)
}

# Runs a native command with its error output dropped. Windows PowerShell 5.1
# turns a native program's error output into errors once it is redirected,
# which $ErrorActionPreference = 'Stop' would make fatal.
function Invoke-Quiet([scriptblock]$Block) {
    $ErrorActionPreference = 'Continue'
    & $Block 2>$null
}

function Find-Python {
    foreach ($candidate in @('py -3', 'python', 'python3')) {
        $words = $candidate.Split(' ')
        $cmd = Get-Command $words[0] -CommandType Application -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        $exe = @($cmd)[0].Source
        $pre = @($words | Select-Object -Skip 1)
        # The Microsoft Store placeholder exists but does not run Python.
        # No double quotes in the code: Windows PowerShell 5.1 drops them
        # from a native program's arguments.
        $ver = Invoke-Quiet { & $exe @pre -c 'import sys; print(sys.version_info[0], sys.version_info[1])' }
        if ($LASTEXITCODE -ne 0 -or "$ver" -notmatch '^\s*(\d+) (\d+)\s*$') { continue }
        if ([int]$Matches[1] -eq 3 -and [int]$Matches[2] -ge 10) {
            return @{ Exe = $exe; Pre = $pre; Version = "$($Matches[1]).$($Matches[2])" }
        }
    }
    return $null
}

function Find-GitBash {
    $git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue
    $roots = @()
    if ($git) {
        # ...\Git\cmd\git.exe or ...\Git\bin\git.exe or ...\Git\mingw64\bin\git.exe
        $dir = Split-Path -Parent @($git)[0].Source
        $roots += (Split-Path -Parent $dir)
        $roots += (Split-Path -Parent (Split-Path -Parent $dir))
    }
    $roots += @("$env:ProgramFiles\Git", "$env:LOCALAPPDATA\Programs\Git")
    foreach ($r in $roots) {
        # Git's own bash, never C:\Windows\System32\bash.exe (WSL).
        if ($r -and (Test-Path (Join-Path $r 'bin\bash.exe')) -and (Test-Path (Join-Path $r 'usr\bin\cygpath.exe'))) {
            return @{ Bash = (Join-Path $r 'bin\bash.exe'); Cygpath = (Join-Path $r 'usr\bin\cygpath.exe'); Root = $r }
        }
    }
    return $null
}

function Find-SevenZip {
    $cmd = Get-Command 7z -CommandType Application -ErrorAction SilentlyContinue
    if ($cmd) { return @($cmd)[0].Source }
    foreach ($p in @("$env:ProgramFiles\7-Zip\7z.exe", "${env:ProgramFiles(x86)}\7-Zip\7z.exe",
                     "$env:LOCALAPPDATA\Programs\7-Zip\7z.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

function Find-Chrome {
    foreach ($p in @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
                     "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
                     "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

function Find-Gh {
    $cmd = Get-Command gh -CommandType Application -ErrorAction SilentlyContinue
    if ($cmd) { return @($cmd)[0].Source }
    $p = "$env:ProgramFiles\GitHub CLI\gh.exe"
    if (Test-Path $p) { return $p }
    return $null
}

# Version from application.ini's [App] section, beside a Firefox-family exe.
function Get-IniVersion([string]$Exe) {
    $ini = Join-Path (Split-Path -Parent $Exe) 'application.ini'
    if (-not (Test-Path $ini)) { return $null }
    $section = ''
    foreach ($line in Get-Content -LiteralPath $ini) {
        $t = $line.Trim()
        if ($t -match '^\[(.+)\]$') { $section = $Matches[1]; continue }
        if ($section -eq 'App' -and $t -match '^Version=(.+)$') { return $Matches[1].Trim() }
    }
    return $null
}

# ------------------------------------------------------- what the run wrote

# Files written, registry keys added and scheduled tasks added outside the
# work folder while the run went on, in the places Firefox-family browsers
# and Chrome keep per-machine or per-user state. Listed, never deleted: the
# same places hold your own browsers' state.
$WatchedFolders = @("$env:APPDATA\Mozilla", "$env:LOCALAPPDATA\Mozilla", "$env:APPDATA\Glyph", "$env:LOCALAPPDATA\Glyph",
                    "$env:APPDATA\LibreWolf", "$env:LOCALAPPDATA\LibreWolf", "$env:LOCALAPPDATA\Google\Chrome\User Data")
$WatchedKeys = @('HKCU:\Software\Mozilla', 'HKCU:\Software\Glyph', 'HKCU:\Software\LibreWolf', 'HKCU:\Software\Google\Chrome')

function Get-OutsideState {
    $keys = @()
    foreach ($k in $WatchedKeys) {
        if (Test-Path $k) {
            $keys += $k
            $keys += @(Get-ChildItem -Path $k -Recurse -ErrorAction SilentlyContinue | ForEach-Object { $_.PSPath })
        }
    }
    $tasks = @()
    try { $tasks = @(Get-ScheduledTask -ErrorAction Stop | ForEach-Object { $_.TaskPath + $_.TaskName }) } catch { $tasks = @() }
    $updates = @()
    if ($env:ProgramData) {
        $updates = @(Get-ChildItem -LiteralPath $env:ProgramData -Directory -ErrorAction SilentlyContinue |
                     Where-Object { $_.Name -like 'Mozilla*' -or $_.Name -like 'Glyph*' -or $_.Name -like 'LibreWolf*' } |
                     ForEach-Object { $_.FullName })
    }
    return @{ Keys = $keys; Tasks = $tasks; ProgramData = $updates }
}

function Write-OutsideReport($Before, [datetime]$Since, [string]$Path) {
    $after = Get-OutsideState
    $lines = @('# Written outside the work folder during the run', '',
               "Since $($Since.ToString('u')), by any program (close your own browsers for a clean list).",
               'Listed only; run-on-pc.ps1 deletes none of it.', '')
    $files = @()
    $folders = @($WatchedFolders)
    foreach ($d in $after.ProgramData) { $folders += $d }
    foreach ($d in $folders) {
        if ($d -and (Test-Path -LiteralPath $d)) {
            $files += @(Get-ChildItem -LiteralPath $d -Recurse -File -Force -ErrorAction SilentlyContinue |
                        Where-Object { $_.LastWriteTime -ge $Since } | ForEach-Object { $_.FullName })
        }
    }
    $lines += '## Files written or changed'
    if ($files.Count) { $lines += @($files | ForEach-Object { "- $_" }) } else { $lines += '- none' }
    $lines += '', '## Registry keys added'
    $newKeys = @($after.Keys | Where-Object { $Before.Keys -notcontains $_ })
    if ($newKeys.Count) { $lines += @($newKeys | ForEach-Object { "- $_" }) } else { $lines += '- none' }
    $lines += '', '## Scheduled tasks added'
    $newTasks = @($after.Tasks | Where-Object { $Before.Tasks -notcontains $_ })
    if ($newTasks.Count) { $lines += @($newTasks | ForEach-Object { "- $_" }) } else { $lines += '- none' }
    $lines += '', '## Folders added under ProgramData'
    $newPd = @($after.ProgramData | Where-Object { $Before.ProgramData -notcontains $_ })
    if ($newPd.Count) { $lines += @($newPd | ForEach-Object { "- $_" }) } else { $lines += '- none' }
    [IO.File]::WriteAllText($Path, (($lines -join "`n") + "`n"))
    Write-Host "What was written outside the work folder: $Path"
}

# The processes a run may leave behind: those started from the work folder,
# and those whose command line names it (Chrome runs from its own folder on
# a profile there). The folder must be followed by \, a quote, white space or
# the end, so D:\b never matches D:\backup. This script and the processes
# that started it are never chosen.
function Get-LeftoverProcess([string]$Folder, $Processes, [int]$Self) {
    $byId = @{}
    foreach ($p in $Processes) { $byId[[int]$p.ProcessId] = $p }
    $keep = @{}
    $id = $Self
    while ($id -and -not $keep.ContainsKey($id)) {
        $keep[$id] = $true
        if (-not $byId.ContainsKey($id)) { break }
        $id = [int]$byId[$id].ParentProcessId
    }
    $base = $Folder.TrimEnd('\')
    $pattern = [regex]::Escape($base) + '(\\|"|\s|$)'
    return @($Processes | Where-Object {
        -not $keep.ContainsKey([int]$_.ProcessId) -and (
            ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($base + '\', [StringComparison]::OrdinalIgnoreCase)) -or
            ($_.CommandLine -and [regex]::IsMatch($_.CommandLine, $pattern, [Text.RegularExpressions.RegexOptions]::IgnoreCase)))
    })
}

# Keeps Windows from sleeping or turning the display off while the run goes
# on; undone at the end (it applies to this process only).
function Set-KeepAwake([bool]$On) {
    if (-not ('GlyphBench.Power' -as [type])) {
        Add-Type -Namespace GlyphBench -Name Power -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);
'@
    }
    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED, or ES_CONTINUOUS alone.
    $flags = [uint32]2147483648
    if ($On) { $flags = [uint32]2147483651 }
    [void][GlyphBench.Power]::SetThreadExecutionState($flags)
}

# --------------------------------------------------------------- the checks

Write-Step 'Checking prerequisites'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) { Stop-Run 'needs 64-bit Windows.' }
if ($PSVersionTable.PSVersion.Major -lt 5) { Stop-Run "needs Windows PowerShell 5.1 or newer; this is $($PSVersionTable.PSVersion)." }

$sources = @(@($GlyphRun, $GlyphPackage, $GlyphExe) | Where-Object { $_ })
if ($sources.Count -gt 1) { Stop-Run 'give at most one of -GlyphRun, -GlyphPackage and -GlyphExe.' }
if ($GlyphSha256 -and -not $GlyphPackage) { Stop-Run '-GlyphSha256 goes with -GlyphPackage.' }
if ($GlyphSha256 -and $GlyphSha256 -notmatch '^[0-9a-fA-F]{64}$') { Stop-Run '-GlyphSha256 must be 64 hex digits.' }
if ($GlyphRun -and $GlyphRun -notmatch '^[0-9]+$') { Stop-Run '-GlyphRun must be a run id (digits only).' }
if ($GlyphPackage -and -not (Test-Path -LiteralPath $GlyphPackage -PathType Leaf)) { Stop-Run "no file $GlyphPackage." }
if ($GlyphPackage -and $GlyphPackage -notlike '*.zip') { Stop-Run '-GlyphPackage takes a Glyph package zip (glyph-*.win64.zip).' }
if ($GlyphExe -and -not (Test-Path -LiteralPath $GlyphExe -PathType Leaf)) { Stop-Run "no file $GlyphExe." }
$needGh = -not ($GlyphPackage -or $GlyphExe)

$metricList = @($Metrics.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if ($metricList -contains 'sites') {
    Stop-Run ('the real sites (sites) cannot run on a PC: replaying them needs a certificate authority in Windows' +
              ' Root store, which bench.py adds only on a GitHub runner (docs/BENCHMARKS.md, Real sites). Run them on CI.')
}
foreach ($m in $metricList) { if ($Known -notcontains $m) { Stop-Run "unknown metric '$m'; known: $($Known -join ', ')." } }
if (-not $metricList.Count) { Stop-Run '-Metrics names no metric.' }

$py = Find-Python
if (-not $py) { Stop-Run 'no Python 3.10 or newer found (py -3, python or python3). Install it from python.org ("Install for me only" needs no administrator).' }
Write-Host "Python:   $($py.Exe) $($py.Pre -join ' ') ($($py.Version))"
$git = Find-GitBash
if (-not $git) { Stop-Run 'Git for Windows not found (its bin\bash.exe). Install it from git-scm.com; the per-user install needs no administrator.' }
Write-Host "Git bash: $($git.Bash)"
foreach ($tool in @('curl', 'gpg', 'sha256sum', 'sha512sum', 'git')) {
    & $git.Bash -c "command -v $tool > /dev/null"
    if ($LASTEXITCODE -ne 0) { Stop-Run "Git for Windows' bash has no $tool." }
}
$sevenZip = Find-SevenZip
if (-not $sevenZip) { Stop-Run '7-Zip (7z.exe) not found. Install it from 7-zip.org (its installer may ask for administrator rights; this script never does).' }
Write-Host "7-Zip:    $sevenZip"
$gh = $null
if ($needGh) {
    $gh = Find-Gh
    if (-not $gh) { Stop-Run 'downloading a Glyph build needs GitHub CLI (gh). Install it, or give -GlyphPackage or -GlyphExe.' }
    [void](Invoke-Quiet { & $gh auth status --hostname github.com })
    if ($LASTEXITCODE -ne 0) { Stop-Run 'gh is not signed in: run "gh auth login" yourself, or give -GlyphPackage or -GlyphExe.' }
    Write-Host "gh:       $gh (signed in)"
}

$measureList = @($Measure.Split(';') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$chrome = Find-Chrome
if (-not $chrome) {
    if ($measureList -contains 'Chrome') {
        Write-Warning 'Google Chrome is not installed: it is left out (this script does not install it).'
        $measureList = @($measureList | Where-Object { $_ -ne 'Chrome' })
    }
} else {
    Write-Host "Chrome:   $chrome, $((Get-Item -LiteralPath $chrome).VersionInfo.ProductVersion) (your installed Chrome, on new empty profiles)"
}
if (-not $measureList.Count) { Stop-Run '-Measure names no browser.' }
$wantLibreWolf = [bool]($Measure -match 'LibreWolf')
foreach ($b in $measureList) {
    if ($b -match '(^|[=+])Chrome($|\+)' -and -not $chrome) { Stop-Run "'$b' needs Chrome, which is not installed." }
}

if (-not $AllowRunningBrowsers) {
    $running = @(Get-Process -Name chrome, firefox, glyph, librewolf, msedge -ErrorAction SilentlyContinue)
    if ($running.Count) {
        $names = ($running | ForEach-Object { $_.ProcessName } | Sort-Object -Unique) -join ', '
        Stop-Run "close every browser first ($names running): their load would skew the numbers. Or pass -AllowRunningBrowsers."
    }
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
if (-not $OutDir) { $OutDir = Join-Path $env:USERPROFILE "glyph-bench\$stamp" }
if (-not $WorkDir) { $WorkDir = Join-Path ([IO.Path]::GetTempPath()) "glyph-bench-$stamp" }
# Relative paths count from PowerShell's current location, as Test-Path and
# Copy-Item read them, not from the process's working directory.
$OutDir = Resolve-FullPath $OutDir
$WorkDir = Resolve-FullPath $WorkDir
# The work folder is deleted at the end: the results must not be in it, and
# it must not be in the results.
if (Test-PathOverlap $OutDir $WorkDir) { Stop-Run "the results folder ($OutDir) and the work folder ($WorkDir) overlap; the work folder is deleted at the end, so give two separate folders." }
if (Test-PathOverlap $Root $WorkDir) { Stop-Run "the work folder ($WorkDir) overlaps this checkout ($Root); give a folder outside it." }
if ((Test-Path -LiteralPath $WorkDir) -and @(Get-ChildItem -LiteralPath $WorkDir -Force).Count) { Stop-Run "the work folder $WorkDir is not empty." }
if ((Test-Path -LiteralPath (Join-Path $OutDir 'results.json'))) { Stop-Run "$OutDir already holds a results.json." }
$drive = [IO.Path]::GetPathRoot($WorkDir)
$free = (New-Object IO.DriveInfo $drive).AvailableFreeSpace
if ($free -lt 5GB) { Stop-Run ("only {0:N1} GB free on {1}; about 5 GB is wanted." -f ($free / 1GB), $drive) }

$ondemand = @($metricList | Where-Object { @('jetstream', 'motionmark', 'video') -contains $_ })
$version = (Get-Content -LiteralPath (Join-Path $Root 'version') -Raw).Trim()

Write-Step 'Plan'
if ($GlyphExe) {
    Write-Host "Glyph:      copy of $(Split-Path -Parent $GlyphExe) (the installed copy is not started)"
} elseif ($GlyphPackage) {
    Write-Host "Glyph:      $GlyphPackage, unpacked"
} elseif ($GlyphRun) {
    Write-Host "Glyph:      artifact glyph-windows-x64 of run $GlyphRun, through gh (github.com)"
} else {
    Write-Host 'Glyph:      artifact glyph-windows-x64 of the latest scheduled Build (Windows x64) run of main, through gh (github.com)'
}
Write-Host 'Firefox:    win64 en-US from archive.mozilla.org at the Glyph build''s Firefox version, checked against SHA512SUMS signed by Mozilla (keys/)'
if ($wantLibreWolf) { Write-Host 'LibreWolf:  portable zip from dl.librewolf.net at the release pinned in fetch-librewolf.sh, checked against its pinned SHA-256 and signature' }
Write-Host 'Speedometer 3.1: github.com/WebKit/Speedometer at the commit pinned in fetch-speedometer.sh'
foreach ($o in $ondemand) { Write-Host "$o`: pinned in fetch-benchmark.sh" }
Write-Host "Measure:    $($measureList -join '; ')   settings: $Settings   metrics: $($metricList -join ',')   rounds: $Rounds"
Write-Host "Work folder (deleted at the end$(if ($KeepWorkDir) { ': no, -KeepWorkDir' })): $WorkDir"
Write-Host "Results:    $OutDir"
if ($CheckOnly) {
    Write-Host ''
    Write-Host 'Prerequisites OK. -CheckOnly: nothing downloaded or run (gh auth status, when gh is needed, asks api.github.com).'
    exit 0
}

# ------------------------------------------------------------------ the run

function Invoke-Bash([string]$Script, [string[]]$Arguments) {
    $s = ($Script -replace '\\', '/')
    $lines = @(& $git.Bash $s @Arguments)
    $code = $LASTEXITCODE
    $lines | ForEach-Object { Write-Host "  $_" }
    if ($code -ne 0) { Stop-Run "$Script failed (exit code $code)." }
    return $lines
}

function ConvertTo-WindowsPath([string]$Posix) {
    $w = & $git.Cygpath -w $Posix
    if ($LASTEXITCODE -ne 0) { Stop-Run "cannot convert $Posix" }
    return "$w".Trim()
}

function Invoke-Python([string[]]$Arguments) {
    & $py.Exe @($py.Pre) -I @Arguments | Out-Host
    return $LASTEXITCODE
}

$saved = @{ TEMP = $env:TEMP; TMP = $env:TMP; TMPDIR = $env:TMPDIR; PATH = $env:PATH; FFV = $env:GLYPH_BENCH_FIREFOX_VERSION }
$started = Get-Date
$before = Get-OutsideState
New-Item -ItemType Directory -Force -Path $WorkDir, $OutDir | Out-Null
$tmp = Join-Path $WorkDir 'tmp'
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$exitCode = 1
try {
    # Every temporary file of this run, the browsers' profiles included
    # (bench.py makes them with Python's tempfile), goes in the work folder.
    $env:TEMP = $tmp; $env:TMP = $tmp; $env:TMPDIR = ($tmp -replace '\\', '/')
    $env:PATH = (Split-Path -Parent $sevenZip) + ';' + $env:PATH
    Set-KeepAwake $true

    Write-Step 'Glyph'
    $glyphDir = Join-Path $WorkDir 'glyph-build'
    $glyphZip = ''
    $source = ''
    if ($GlyphExe) {
        $GlyphExe = Resolve-FullPath $GlyphExe
        New-Item -ItemType Directory -Force -Path $glyphDir | Out-Null
        Copy-Item -LiteralPath (Split-Path -Parent $GlyphExe) -Destination (Join-Path $glyphDir 'glyph') -Recurse
        $glyph = Join-Path $glyphDir ('glyph\' + (Split-Path -Leaf $GlyphExe))
        $source = "copy of the installed $GlyphExe"
    } else {
        if ($GlyphPackage) {
            $glyphZip = Resolve-FullPath $GlyphPackage
            $source = "$(Split-Path -Leaf $glyphZip) given by hand"
        } else {
            if (-not $GlyphRun) {
                $GlyphRun = "$(& $gh run list --repo $Repo --workflow build-windows.yml --branch main --event schedule --status success --limit 1 --json databaseId --jq '.[0].databaseId')".Trim()
                if ($LASTEXITCODE -ne 0 -or $GlyphRun -notmatch '^[0-9]+$') { Stop-Run 'found no successful scheduled Build (Windows x64) run of main.' }
            }
            $json = & $gh run view $GlyphRun --repo $Repo --json workflowName,conclusion,headSha,headBranch,event
            if ($LASTEXITCODE -ne 0) { Stop-Run "gh could not read run $GlyphRun." }
            $info = ($json -join "`n") | ConvertFrom-Json
            # Never a fork's build: as bench.yml's "Pick the build", only
            # runs of code from this repository.
            $headRepo = "$(& $gh api "repos/$Repo/actions/runs/$GlyphRun" --jq .head_repository.full_name)".Trim()
            if ($LASTEXITCODE -ne 0 -or $headRepo -ne $Repo) {
                Stop-Run "run $GlyphRun built code from '$headRepo'; need a build of a branch of $Repo, never a fork's."
            }
            if ($info.workflowName -ne 'Build (Windows x64)' -or $info.conclusion -ne 'success') {
                Stop-Run "run $GlyphRun is '$($info.workflowName)' with conclusion '$($info.conclusion)'; need a successful Build (Windows x64) run."
            }
            $f = @($info.workflowName, $info.conclusion, $info.headSha, $info.headBranch, $info.event)
            Write-Host "Run $GlyphRun built $($f[2]) on $($f[3]) ($($f[4]))."
            $artifact = Join-Path $WorkDir 'artifact'
            & $gh run download $GlyphRun --repo $Repo --name glyph-windows-x64 --dir $artifact
            if ($LASTEXITCODE -ne 0) { Stop-Run "could not download run $GlyphRun's glyph-windows-x64 artifact (artifacts expire)." }
            $zips = @(Get-ChildItem -LiteralPath $artifact -Filter '*.win64.zip' -File)
            if ($zips.Count -ne 1) { Stop-Run "expected one *.win64.zip in the artifact, found $($zips.Count)." }
            $glyphZip = $zips[0].FullName
            $source = "$($zips[0].Name) from https://github.com/$Repo/actions/runs/$GlyphRun (commit $($f[2]), $($f[4]))"
        }
        $hash = (Get-FileHash -LiteralPath $glyphZip -Algorithm SHA256).Hash.ToLowerInvariant()
        Write-Host "SHA-256 of $(Split-Path -Leaf $glyphZip): $hash"
        if ($GlyphSha256 -and $hash -ne $GlyphSha256.ToLowerInvariant()) { Stop-Run "the zip's SHA-256 is $hash, not $GlyphSha256." }
        if ((Invoke-Python @('-m', 'zipfile', '-e', $glyphZip, $glyphDir)) -ne 0) { Stop-Run "could not unpack $glyphZip." }
        $glyph = Join-Path $glyphDir 'glyph\glyph.exe'
    }
    if (-not (Test-Path -LiteralPath $glyph)) { Stop-Run "no $glyph." }
    $ffVersion = Get-IniVersion $glyph
    if (-not $ffVersion -or $ffVersion -notmatch '^[0-9]+(\.[0-9]+)*$') { Stop-Run "cannot read the Firefox version from $glyph's application.ini." }
    Write-Host "Glyph is built on Firefox $ffVersion (this checkout's version file: $version)."

    Write-Step "Firefox $ffVersion"
    $env:GLYPH_BENCH_FIREFOX_VERSION = $ffVersion
    $ffDir = Join-Path $WorkDir 'firefox'
    $out = @(Invoke-Bash (Join-Path $Root 'scripts\bench\fetch-firefox.sh') @(($ffDir -replace '\\', '/')))
    $firefox = ConvertTo-WindowsPath $out[-1]

    $librewolf = ''
    $lwDir = Join-Path $WorkDir 'librewolf'
    if ($wantLibreWolf) {
        Write-Step 'LibreWolf'
        $out = @(Invoke-Bash (Join-Path $Root 'scripts\bench\fetch-librewolf.sh') @(($lwDir -replace '\\', '/')))
        $librewolf = ConvertTo-WindowsPath $out[-1]
        $lwVersion = Get-IniVersion $librewolf
        if ($lwVersion -and $lwVersion -ne $ffVersion) { Write-Warning "LibreWolf is on Firefox $lwVersion, Glyph on $ffVersion (docs/BENCHMARKS.md, LibreWolf lags Firefox)." }
    }

    Write-Step 'Speedometer'
    $spDir = Join-Path $WorkDir 'speedometer'
    [void](Invoke-Bash (Join-Path $Root 'scripts\bench\fetch-speedometer.sh') @(($spDir -replace '\\', '/')))
    $extra = @()
    foreach ($o in $ondemand) {
        Write-Step $o
        $d = Join-Path $WorkDir $o
        [void](Invoke-Bash (Join-Path $Root 'scripts\bench\fetch-benchmark.sh') @($o, ($d -replace '\\', '/')))
        $extra += @("--$o", $d)
    }
    if ($metricList -contains 'tabs' -or $metricList -contains 'idle') { $extra += @('--idle', "$Idle") }

    Write-Step 'Benchmark (bench.py run)'
    $browserArgs = @('--browser', "Glyph=$glyph", '--browser', "Firefox=$firefox")
    if ($chrome) { $browserArgs += @('--browser', "Chrome=$chrome") }
    if ($librewolf) { $browserArgs += @('--browser', "LibreWolf=$librewolf") }
    $results = Join-Path $OutDir 'results.json'
    $summary = Join-Path $OutDir 'summary.md'
    $benchArgs = @((Join-Path $Root 'scripts\bench\bench.py'), 'run') + $browserArgs + @(
        '--measure', ($measureList -join ';'), '--settings', $Settings, '--metrics', ($metricList -join ','),
        '--settle', "$Settle", '--warm', '0', '--speedometer', $spDir, '--rounds', "$Rounds") + $extra + @(
        '--out', $results, '--summary', $summary, '--source', "PC run: $source")
    $benchCode = Invoke-Python $benchArgs

    Write-Step 'Size report (size.py)'
    $sizeArgs = @((Join-Path $Root 'scripts\bench\size.py'), 'report', '--browser', "Glyph=$glyph")
    if ($glyphZip) { $sizeArgs += @('--download', "Glyph=$glyphZip") }
    $sizeArgs += @('--browser', "Firefox=$firefox", '--download', "Firefox=$(Join-Path $ffDir 'download.json')")
    if ($librewolf) { $sizeArgs += @('--browser', "LibreWolf=$librewolf", '--download', "LibreWolf=$(Join-Path $lwDir 'download.json')") }
    if ($chrome) { $sizeArgs += @('--browser', "Chrome=$chrome") }
    if (Test-Path -LiteralPath $results) { $sizeArgs += @('--merge-into', $results) } else { $sizeArgs += @('--out', (Join-Path $OutDir 'size.json')) }
    $sizeArgs += @('--summary', $summary)
    $sizeCode = Invoke-Python $sizeArgs

    $exitCode = 0
    if ($benchCode -ne 0) { Write-Warning "bench.py ended with exit code ${benchCode}: see the errors in $summary."; $exitCode = $benchCode }
    if ($sizeCode -ne 0) { Write-Warning "size.py ended with exit code $sizeCode."; if (-not $exitCode) { $exitCode = $sizeCode } }
} finally {
    Set-KeepAwake $false
    $env:TEMP = $saved.TEMP; $env:TMP = $saved.TMP; $env:TMPDIR = $saved.TMPDIR; $env:PATH = $saved.PATH
    $env:GLYPH_BENCH_FIREFOX_VERSION = $saved.FFV
    # bench.py ends every browser it started; a run stopped with Ctrl+C may
    # leave one. Ended here: processes started from the work folder, and
    # those whose command line names it (Chrome runs from its own folder,
    # on a profile in the work folder).
    $leftover = @(Get-LeftoverProcess $WorkDir @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue) $PID)
    foreach ($p in $leftover) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    try { Write-OutsideReport $before $started (Join-Path $OutDir 'outside-work-folder.md') } catch { Write-Warning "could not list what was written outside the work folder: $_" }
    if ($KeepWorkDir) {
        Write-Host "Work folder kept: $WorkDir"
    } elseif (Test-Path -LiteralPath $WorkDir) {
        Start-Sleep -Seconds 2
        Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $WorkDir) { Write-Warning "could not delete all of $WorkDir; delete it by hand." } else { Write-Host "Work folder deleted: $WorkDir" }
    }
}
Write-Host ''
Write-Host "Results: $OutDir (results.json, summary.md, outside-work-folder.md)"
exit $exitCode
