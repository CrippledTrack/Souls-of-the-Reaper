#Requires -Version 5.1
<#
.SYNOPSIS
  First-run setup for Souls of the Reaper (Diablo III ReXGlue port).
  Extracts the Xbox 360 disc beside the staged RexGlue 0.16 host.
#>

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$ROOT    = $PSScriptRoot
$TOOLS   = Join-Path $ROOT "tools"
$EXTRACT = Join-Path $TOOLS "extract-xiso.exe"
$GAMEOUT = Join-Path $ROOT "game"
$DONE    = Join-Path $ROOT ".setup_done"

$EXE = Join-Path $GAMEOUT 'bin\windows-x64\diablo3-base.exe'

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

function Write-Header {
    Clear-Host
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "   Souls of the Reaper  -  First-Run Setup" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host ""
}

function Fail([string]$msg) {
    Write-Host ""
    Write-Host "ERROR: $msg" -ForegroundColor Red
    Write-Host ""
    Write-Host "Press any key to exit..."
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
    exit 1
}

function Write-Step([string]$msg) {
    Write-Host "  >> $msg" -ForegroundColor Yellow
}

function Get-InstalledLocale {
    <#
      Each Xbox 360 regional disc ships exactly one Diablo III language pack
      (verified against a US and a Spain UEE disc - same base data, single
      <locale>_*.cpk set each), so the language is decided by which disc you
      installed from, not a separate menu. Scans the just-copied CPKs for the
      one <locale>_Common.cpk actually present. Table duplicated in
      installer\SoulsOfTheReaper.iss (LocaleTable) and installer\Setup.ps1's
      copy - touch all three if a locale is added.
    #>
    param([string]$CpkDir)
    # Names are plain ASCII on purpose - see the matching table in
    # installer\Setup.ps1 for why (encoding round-trip risk there).
    $table = @(
        @{ prefix='enUS'; langId=1;  countryId=103; name='English' }
        @{ prefix='enGB'; langId=1;  countryId=35;  name='English (UK)' }
        @{ prefix='esES'; langId=5;  countryId=31;  name='Spanish' }
        @{ prefix='esMX'; langId=5;  countryId=71;  name='Spanish (LatAm)' }
        @{ prefix='frFR'; langId=4;  countryId=34;  name='French' }
        @{ prefix='deDE'; langId=3;  countryId=24;  name='German' }
        @{ prefix='itIT'; langId=6;  countryId=50;  name='Italian' }
        @{ prefix='ptBR'; langId=9;  countryId=13;  name='Portuguese' }
        @{ prefix='ptPT'; langId=9;  countryId=84;  name='Portuguese (Portugal)' }
        @{ prefix='ruRU'; langId=12; countryId=88;  name='Russian' }
        @{ prefix='plPL'; langId=11; countryId=82;  name='Polish' }
        @{ prefix='frCA'; langId=4;  countryId=16;  name='French (Canada)' }
        @{ prefix='jaJP'; langId=2;  countryId=53;  name='Japanese' }
        @{ prefix='koKR'; langId=7;  countryId=56;  name='Korean' }
        @{ prefix='zhCN'; langId=8;  countryId=20;  name='Chinese (Simplified)' }
        @{ prefix='zhTW'; langId=8;  countryId=101; name='Chinese (Traditional)' }
        @{ prefix='trTR'; langId=14; countryId=99;  name='Turkish' }
        @{ prefix='enSG'; langId=1;  countryId=91;  name='English (SG)' }
    )
    $found = @()
    foreach ($f in (Get-ChildItem -LiteralPath $CpkDir -Filter "*_Common.cpk" -ErrorAction SilentlyContinue)) {
        if ($f.Name -match '^([A-Za-z]{4})_Common\.cpk$') {
            $row = $table | Where-Object { $_.prefix -eq $Matches[1] } | Select-Object -First 1
            if ($row) { $found += $row }
        }
    }
    if ($found.Count -eq 0) { return @{ prefix='enUS'; langId=1; countryId=103; name='English' } }
    $pick = $found | Where-Object { $_.prefix -ne 'enUS' -and $_.prefix -ne 'enGB' } | Select-Object -First 1
    if (-not $pick) { $pick = $found[0] }
    return $pick
}

# ---------------------------------------------------------------------------
# Check prerequisites
# ---------------------------------------------------------------------------

Write-Header
Write-Host "  This wizard will extract the game data from your Xbox 360 ISO."
Write-Host "  You only need to do this once."
Write-Host ""

if (-not (Test-Path $EXTRACT)) {
    Fail "extract-xiso.exe not found in tools\. Make sure you extracted the full release zip."
}

if (-not (Test-Path -LiteralPath $EXE) -or -not (Test-Path -LiteralPath "$EXE.rexglue-0.16.0.json")) {
    Fail "Missing the staged RexGlue 0.16 Base build."
}

# ---------------------------------------------------------------------------
# Pick ISO
# ---------------------------------------------------------------------------

Write-Host "  Select your Diablo III Xbox 360 ISO file." -ForegroundColor White
Write-Host "  (A Windows file picker will open now...)" -ForegroundColor Gray
Write-Host ""

$dialog = New-Object System.Windows.Forms.OpenFileDialog
$dialog.Title            = "Select Diablo III Xbox 360 ISO"
$dialog.Filter           = "Xbox 360 ISO (*.iso;*.xiso)|*.iso;*.xiso|All files (*.*)|*.*"
$dialog.InitialDirectory = [Environment]::GetFolderPath("Desktop")

if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) {
    Write-Host "  Setup cancelled." -ForegroundColor Gray
    exit 0
}

$iso = $dialog.FileName
if (-not (Test-Path $iso)) { Fail "ISO not found: $iso" }

$isoSizeMB = [int]((Get-Item $iso).Length / 1MB)
Write-Header
Write-Host "  ISO selected: $iso"
Write-Host "  Size: ${isoSizeMB} MB"
Write-Host ""

# ---------------------------------------------------------------------------
# Extract
# ---------------------------------------------------------------------------

Write-Host "  Extracting game data from ISO..." -ForegroundColor White
Write-Host "  (This may take several minutes - the game is ~7.4 GB)"
Write-Host ""

$tempDir = Join-Path $ROOT "game_extract_temp"
if (Test-Path $tempDir) { Remove-Item $tempDir -Recurse -Force }
New-Item -ItemType Directory -Path $tempDir | Out-Null

Write-Step "Running extract-xiso..."
# Run with WorkingDirectory=$tempDir so the extracted folder lands inside it.
$proc = Start-Process -FilePath $EXTRACT `
    -ArgumentList "-x", "`"$iso`"" `
    -WorkingDirectory $tempDir `
    -NoNewWindow -Wait -PassThru
if ($proc.ExitCode -ne 0) {
    Remove-Item $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    Fail "extract-xiso failed (exit code $($proc.ExitCode)). Make sure the ISO is a valid Xbox 360 Diablo III disc dump."
}

# ---------------------------------------------------------------------------
# Locate CPKs
# ---------------------------------------------------------------------------

Write-Step "Locating game files..."

# CPKs may be at root or inside a subdirectory (title folder on some dumps).
$cpkSearch = Get-ChildItem $tempDir -Filter "Common.cpk" -Recurse -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $cpkSearch) {
    Remove-Item $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    Fail "Common.cpk not found in the extracted ISO. Make sure this is the Xbox 360 version of Diablo III."
}

$extractedRoot = $cpkSearch.DirectoryName

# ---------------------------------------------------------------------------
# Copy to game\
# ---------------------------------------------------------------------------

Write-Step "Setting up game directory..."

$cpkOut = Join-Path $GAMEOUT "CPKs"
New-Item -ItemType Directory -Force -Path $cpkOut | Out-Null

$copied = 0
# Copy CPKs from the directory that contains Common.cpk
foreach ($f in (Get-ChildItem $extractedRoot -Filter "*.cpk" -ErrorAction SilentlyContinue)) {
    Write-Step "  Copying $($f.Name)..."
    Copy-Item $f.FullName (Join-Path $cpkOut $f.Name) -Force
    $copied++
}

# XEX and CommonTOC may be in a parent directory (disc root), so search the whole tempDir
foreach ($pattern in @("Default.xex", "CommonTOC.dat", "Default_decrypted.exe")) {
    $found = Get-ChildItem $tempDir -Filter $pattern -Recurse -ErrorAction SilentlyContinue |
             Select-Object -First 1
    if ($found) {
        Write-Step "  Copying $($found.Name)..."
        Copy-Item $found.FullName (Join-Path $GAMEOUT $found.Name) -Force
    }
}

if ($copied -eq 0) {
    Remove-Item $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    Fail "No CPK files were found in the ISO. Is this the correct game?"
}

$locale = Get-InstalledLocale -CpkDir $cpkOut
Write-Step "Detected game language: $($locale.name) ($($locale.prefix))"

# ---------------------------------------------------------------------------
# Cleanup temp
# ---------------------------------------------------------------------------

Write-Step "Cleaning up temporary files..."
Remove-Item $tempDir -Recurse -Force -ErrorAction SilentlyContinue

Set-Content -LiteralPath $DONE -Value (Get-Date -Format "yyyy-MM-dd HH:mm:ss") -Encoding utf8

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------

Write-Header
Write-Host "  Setup complete!" -ForegroundColor Green
Write-Host ""
Write-Host "  Game data: $GAMEOUT"
Write-Host "  CPK files: $copied found"
Write-Host "  Language:  $($locale.name)"
Write-Host ""
Write-Host "  The launcher will now open. Next time just run SoulsOfTheReaper.exe directly."
Write-Host ""
Write-Host "  Press any key to continue to the launcher..."
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")

# The Tauri launcher: SoulsOfTheReaper.exe as the installer names it, or the
# release download's sotr-launcher.exe.
$launcherExe = @("SoulsOfTheReaper.exe", "sotr-launcher.exe", "sotr-launcher-windows-x64.exe") |
    ForEach-Object { Join-Path $ROOT $_ } |
    Where-Object { Test-Path -LiteralPath $_ } |
    Select-Object -First 1
if ($launcherExe) {
    & $launcherExe
} else {
    Write-Host "  WARNING: the launcher (SoulsOfTheReaper.exe) was not found next to setup.ps1 - launch it manually." -ForegroundColor Yellow
}
