#Requires -Version 5.1
# Launch a staged RexGlue 0.16 game. Build with scripts/build_client.py.
param(
    [switch]$ExtraFeatures,
    [switch]$Plain,
    [ValidateSet("usa")]
    [string]$TitleUpdate,
    [string]$GameDir = (Join-Path $PSScriptRoot '..\game'),
    [string]$UserDataRoot = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'diablo3'),
    [ValidateSet(1, 2, 3)]
    [int]$ResScale = 1,
    [ValidateSet("Windowed", "Borderless")]
    [string]$WindowMode,
    # ROV is the faithful path; auto/RTV render Diablo III's aliased lighting black on some GPUs.
    [ValidateSet("rov", "rtv")]
    [string]$RenderPath = "rov",
    [ValidateSet("d3d12", "vulkan")]
    [string]$Backend = "d3d12",
    [ValidateSet("fsi", "fbo")]
    [string]$VulkanPath = "fbo",
    [int]$VulkanDevice = -1
)

$ErrorActionPreference = 'Stop'
if ($Plain -and $ExtraFeatures) { throw '-ExtraFeatures requires a Normal build.' }
$game = (Resolve-Path -LiteralPath $GameDir).Path
$buildDir = Join-Path $game 'bin\windows-x64'
$title = if ($TitleUpdate) { 'update' } else { 'base' }
$mode = if ($Plain) { 'basic' } else { 'normal' }
$exe = $null
$markers = Get-ChildItem -LiteralPath $buildDir -Filter 'diablo3*.exe.rexglue-0.16.0.json' -File -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTimeUtc -Descending
foreach ($marker in $markers) {
    try {
        $info = Get-Content -LiteralPath $marker.FullName -Raw | ConvertFrom-Json -ErrorAction Stop
    } catch { continue }
    if ($info.title -notin @('native', $title) -or $info.mode -ne $mode) { continue }
    $candidate = $marker.FullName.Substring(0, $marker.FullName.Length - '.rexglue-0.16.0.json'.Length)
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
    if ($info.runtime | Where-Object { -not (Test-Path -LiteralPath (Join-Path $buildDir $_) -PathType Leaf) }) { continue }
    $exe = $candidate
    break
}
if (-not $exe) { throw "No complete $title $mode build under $buildDir. Run scripts/build_client.py first." }
if (-not $PSBoundParameters.ContainsKey('UserDataRoot')) {
    $previous = $UserDataRoot
    if ($TitleUpdate) {
        $previous += '-update'
        if (-not (Test-Path -LiteralPath $previous) -and (Test-Path -LiteralPath "$UserDataRoot-tu2")) {
            $previous = "$UserDataRoot-tu2"
        }
        $UserDataRoot += '-update'
    }
    $UserDataRoot += '-normal-016'
    if (-not (Test-Path -LiteralPath $UserDataRoot) -and (Test-Path -LiteralPath $previous)) {
        $UserDataRoot = $previous
    }
}
# The title update is either an overlay (<game>\update holds the patched executable and update CPKs) or a full staged copy.
$updateRoot = $game
$xex = Join-Path $game 'Default.xex'
# The overlay was staged as <game>\tu2 before it was renamed; that folder still works.
$overlay = @('update', 'tu2') | Where-Object { Test-Path -LiteralPath (Join-Path $game "$_\Default.xex") } | Select-Object -First 1
if ($TitleUpdate -and $overlay) {
    $updateRoot = Join-Path $game $overlay
    $xex = Join-Path $updateRoot 'Default.xex'
}
if (-not (Test-Path -LiteralPath $xex)) {
    throw 'GameDir must contain Default.xex (for update: build or stage the update first).'
}
if ($TitleUpdate) {
    $expected = '447652ffa8abe4c7b8bed590a3887efc23e1181fd836b7a3192b8a2a37ddf80f'
    if ((Get-FileHash -LiteralPath $xex -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
        if ($updateRoot -eq $game) {
            throw "The title update is not installed in $game (there is no update\Default.xex). Add it with: python scripts/build_client.py --title-update <Title Update package> --game-dir `"$game`" --variants update"
        }
        throw 'The executable in GameDir\update is not the verified USA update executable.'
    }
} elseif ((Get-FileHash -LiteralPath $xex -Algorithm SHA256).Hash -ne 'cc918a70940517f974d0fd60d4936c8236e8dc21130cf4a8b8ae915451c289ef') {
    throw 'The executable in GameDir is not the verified base executable.'
}
$state = [System.IO.Path]::GetFullPath($UserDataRoot)
New-Item -ItemType Directory -Path $state -Force | Out-Null

# Start-Process joins arguments into a Windows command line. Quote path values
# explicitly so directories with spaces stay a single guest-runtime argument.
function ConvertTo-QuotedArgument([string]$Value) {
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}
$entry = $xex.Substring($game.TrimEnd('\').Length + 1).Replace('\', '/')
$arguments = @(
    (ConvertTo-QuotedArgument "--title.game_root=$game"),
    (ConvertTo-QuotedArgument "--title.entry=$entry"),
    (ConvertTo-QuotedArgument "--app.user_root=$state"),
    "--runtime.title_memory_mb=0", "--runtime.ignore_thread_affinities=false",
    "--gpu.driver=$Backend"
)
if ($Backend -eq 'vulkan') {
    $arguments += "--gpu.vulkan.render_target_path=$VulkanPath"
    if ($VulkanDevice -ge 0) { $arguments += "--gpu.vulkan.device=$VulkanDevice" }
} else {
    $arguments += "--gpu.d3d12.render_target_path=$RenderPath"
}
if ($ExtraFeatures) { $arguments += '--pc.extra_features=true' }
if ($TitleUpdate) { $arguments += ConvertTo-QuotedArgument "--title.update_root=$updateRoot" }
if ($PSBoundParameters.ContainsKey('ResScale')) {
    $arguments += @("--gpu.resolution_scale_x=$ResScale", "--gpu.resolution_scale_y=$ResScale")
}
if ($PSBoundParameters.ContainsKey('WindowMode')) {
    $fullscreen = if ($WindowMode -eq 'Borderless') { 'true' } else { 'false' }
    $arguments += "--ui.fullscreen=$fullscreen"
}
$process = Start-Process -FilePath $exe -WorkingDirectory $buildDir -ArgumentList $arguments -PassThru -Wait
exit $process.ExitCode
