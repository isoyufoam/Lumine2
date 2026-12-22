# Portable llama-server launcher for Lumine2 GGUF + mmproj.
# Usage:
#   $env:LUMINE2_GGUF_DIR = "path\to\Lumine2-GGUF"
#   .\start_llama_server.ps1
# Or pass paths explicitly:
#   .\start_llama_server.ps1 -ModelDir "path\to\Lumine2-GGUF" -Port 18881 -ContextSize 65536
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$ModelDir = $env:LUMINE2_GGUF_DIR,
    [string]$ModelFile = $env:LUMINE2_MODEL_FILE,
    [string]$MmprojFile = $env:LUMINE2_MMPROJ_FILE,
    [string]$LlamaServerExe = $(if ($env:LLAMA_SERVER_EXE) { $env:LLAMA_SERVER_EXE } else { 'llama-server.exe' }),
    [string]$BindHost = '127.0.0.1',
    [int]$Port = 18881,
    [int]$ContextSize = 65536,
    [string]$KvCacheType = 'q8_0',
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs = @()
)
$ErrorActionPreference = 'Stop'

# Auto-discover GGUF and mmproj files inside -ModelDir when not explicitly specified.
if (-not $ModelFile -or -not $MmprojFile) {
    if (-not $ModelDir) {
        $defaultDir = Join-Path (Resolve-Path (Join-Path $PSScriptRoot '..')).ProviderPath 'models\Lumine2-GGUF'
        if (Test-Path -LiteralPath $defaultDir -PathType Container) {
            $ModelDir = $defaultDir
        }
    }
    if (-not $ModelDir -or -not (Test-Path -LiteralPath $ModelDir -PathType Container)) {
        throw "Model directory not found. Pass -ModelDir <dir>, set LUMINE2_GGUF_DIR, or place GGUF files in Lumine2\models\Lumine2-GGUF."
    }
    $ggufs = Get-ChildItem -LiteralPath $ModelDir -Filter '*.gguf' -File | Sort-Object Name
    if (-not $MmprojFile) {
        $mm = $ggufs | Where-Object { $_.Name -imatch 'mmproj' } | Select-Object -First 1
        if (-not $mm) { throw "No mmproj *.gguf found in $ModelDir" }
        $MmprojFile = $mm.FullName
    }
    if (-not $ModelFile) {
        $main = $ggufs | Where-Object { $_.Name -inotmatch 'mmproj' } | Select-Object -First 1
        if (-not $main) { throw "No main Lumine2 *.gguf found in $ModelDir" }
        $ModelFile = $main.FullName
    }
}

if (-not (Test-Path -LiteralPath $ModelFile -PathType Leaf)) { throw "Model file not found: $ModelFile" }
if (-not (Test-Path -LiteralPath $MmprojFile -PathType Leaf)) { throw "mmproj file not found: $MmprojFile" }

Write-Host "[start_llama_server] Model  : $ModelFile"
Write-Host "[start_llama_server] MMProj : $MmprojFile"
Write-Host "[start_llama_server] Listen : http://${BindHost}:${Port} (ctx=$ContextSize, kv=$KvCacheType)"

& $LlamaServerExe `
    -m $ModelFile `
    --mmproj $MmprojFile `
    -ngl all `
    -c $ContextSize `
    -ctk $KvCacheType `
    -ctv $KvCacheType `
    --flash-attn on `
    --reasoning-format none `
    --special `
    --host $BindHost `
    --port $Port `
    @ExtraArgs
