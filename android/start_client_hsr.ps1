# Start Lumine2 Client against a scrcpy / QtScrcpy window via the local SASH proxy.
# When targeting QtScrcpy.exe (which owns both the 'QtScrcpy' control panel and the
# 'Phone-<serial>' mirror window), this script automatically resolves the mirror
# window's HWND and passes --window-id so focus/capture never hits the control panel.
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$Game = 'honkai_star_rail_android_cn',
    [string]$ProcessName = 'scrcpy.exe',
    [string]$WindowTitle = '',
    [string]$Instruction = '推进游戏主线剧情，点击屏幕按钮完成对话、探索与回合制战斗',
    [string]$ProxyUrl = $(if ($env:MODEL_API_URL) { $env:MODEL_API_URL } else { 'http://127.0.0.1:18882/v1/chat/completions' }),
    [string]$FrameSize = '960x540',
    [int]$StartDelay = 5,
    [int]$MaxSteps = 0,
    [int]$UserMousePauseMs = 750,
    [int]$HandoffGraceMs = 1200,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs = @()
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).ProviderPath
$clientDir = Join-Path $repoRoot 'client'
. (Join-Path $PSScriptRoot '_resolve_python.ps1')
$python = Resolve-Lumine2Python -RepoRoot $repoRoot

$windowId = $null
if ($ProcessName -ieq 'QtScrcpy.exe' -or $WindowTitle) {
    $titleFilter = if ($WindowTitle) { $WindowTitle } else { 'Phone-' }
    $finderCode = @'
import sys, psutil, win32gui, win32process
proc_name = sys.argv[1].lower()
title_sub = sys.argv[2].lower()
pids = {p.pid for p in psutil.process_iter(["pid", "name"]) if (p.info["name"] or "").lower() == proc_name}
matches = []
def cb(hwnd, _):
    if not win32gui.IsWindowVisible(hwnd):
        return
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    if pid not in pids:
        return
    title = win32gui.GetWindowText(hwnd) or ""
    if title_sub in title.lower():
        matches.append((hwnd, title))
win32gui.EnumWindows(cb, None)
if matches:
    print(f"{matches[0][0]}\t{matches[0][1]}")
'@
    $found = ($finderCode | & $python - $ProcessName $titleFilter | Select-Object -First 1)
    if ($found) {
        $parts = $found -split "`t", 2
        $windowId = $parts[0].Trim()
        Write-Host "[start_client] Auto-matched mirror window: HWND=$windowId ('$($parts[1])')"
    } else {
        throw "Could not find a visible '$ProcessName' mirror window matching title '$titleFilter'. Start mirroring in QtScrcpy first (and make sure the phone window is open)."
    }
}

$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$logPath = "execution_data/${Game}_${timestamp}.jsonl"

Write-Host "[start_client] Python: $python"
Write-Host "[start_client] Game: $Game | Proxy: $ProxyUrl"

$targetArgs = if ($windowId) {
    @('--window-id', $windowId)
} else {
    @('--process-name', $ProcessName)
}

Push-Location $clientDir
try {
    $env:MODEL_API_URL = $ProxyUrl
    if ($HandoffGraceMs -gt 0) {
        $env:LUMINE_HANDOFF_GRACE_MS = "$HandoffGraceMs"
    }
    & $python run.py `
        @targetArgs `
        --game $Game `
        --instruction $Instruction `
        --start-delay $StartDelay `
        --max-steps $MaxSteps `
        --frame-size $FrameSize `
        --user-mouse-pause-ms $UserMousePauseMs `
        --execution-data-path $logPath `
        @ExtraArgs
} finally {
    Pop-Location
}
