# Start the Lumine2 SASH adapter proxy (default: 127.0.0.1:18882 -> 127.0.0.1:18881)
[CmdletBinding(PositionalBinding = $false)]
param(
    [string]$BindHost = '127.0.0.1',
    [int]$Port = $(if ($env:PROXY_PORT) { [int]$env:PROXY_PORT } else { 18882 }),
    [string]$Upstream = $(if ($env:LLAMA_UPSTREAM_URL) { $env:LLAMA_UPSTREAM_URL } else { 'http://127.0.0.1:18881' }),
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs = @()
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).ProviderPath
. (Join-Path $PSScriptRoot '_resolve_python.ps1')
$python = Resolve-Lumine2Python -RepoRoot $repoRoot

Write-Host "[start_proxy] Python: $python"
& $python -X utf8 (Join-Path $PSScriptRoot 'llama_sash_proxy.py') `
    --host $BindHost `
    --port $Port `
    --upstream $Upstream `
    @ExtraArgs
