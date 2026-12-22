# Start scrcpy mirroring for Lumine2 Android control.
# Tip: On 4K 200% DPI monitors, align the physical window width close to 1920px
# (e.g. -WindowWidth 1920 -WindowHeight 1280, or 960x640 if DPI-scaled).
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$Serial = $env:ANDROID_SERIAL,
    [int]$MaxSize = 1280,
    [int]$WindowWidth = 1920,
    [int]$WindowHeight = 1280,
    [string]$WindowTitle = 'Lumine2-Android',
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs = @()
)
$ErrorActionPreference = 'Stop'
if (-not (Get-Command scrcpy -ErrorAction SilentlyContinue)) {
    throw 'scrcpy was not found on PATH. Install scrcpy and add it to PATH first.'
}

$scrcpyArgs = @(
    '--max-size', $MaxSize,
    '--window-width', $WindowWidth,
    '--window-height', $WindowHeight,
    '--window-title', $WindowTitle
)
if ($Serial) {
    $scrcpyArgs = @('-s', $Serial) + $scrcpyArgs
}
$scrcpyArgs += $ExtraArgs

Write-Host "[start_scrcpy] scrcpy $($scrcpyArgs -join ' ')"
& scrcpy @scrcpyArgs
