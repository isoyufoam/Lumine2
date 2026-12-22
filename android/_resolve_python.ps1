# Resolve the Python executable for Lumine2 without hardcoded absolute paths.
# Priority:
#   1. $env:LUMINE2_PYTHON
#   2. Active Conda environment named 'lumine2' ($env:CONDA_PREFIX\python.exe)
#   3. Conda environment named 'lumine2' discovered via `conda info --envs --json`
#   4. Repo-local client\.venv\Scripts\python.exe
#   5. `python` on PATH
function Resolve-Lumine2Python {
    param(
        [string]$RepoRoot,
        [string]$CondaEnvName = 'lumine2'
    )

    if ($env:LUMINE2_PYTHON -and (Test-Path -LiteralPath $env:LUMINE2_PYTHON -PathType Leaf)) {
        return $env:LUMINE2_PYTHON
    }

    if ($env:CONDA_DEFAULT_ENV -eq $CondaEnvName -and $env:CONDA_PREFIX) {
        $activePy = Join-Path $env:CONDA_PREFIX 'python.exe'
        if (Test-Path -LiteralPath $activePy -PathType Leaf) {
            return $activePy
        }
    }

    $condaCmd = Get-Command conda -ErrorAction SilentlyContinue
    if ($condaCmd) {
        try {
            $info = (& $condaCmd.Source info --envs --json 2>$null | Out-String | ConvertFrom-Json)
            foreach ($envPath in $info.envs) {
                if ((Split-Path -Leaf $envPath) -ieq $CondaEnvName) {
                    $condaPy = Join-Path $envPath 'python.exe'
                    if (Test-Path -LiteralPath $condaPy -PathType Leaf) {
                        return $condaPy
                    }
                }
            }
        } catch {
            # Ignore conda discovery errors and fall through.
        }
    }

    if ($RepoRoot) {
        $venvPy = Join-Path $RepoRoot 'client\.venv\Scripts\python.exe'
        if (Test-Path -LiteralPath $venvPy -PathType Leaf) {
            return $venvPy
        }
    }

    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) {
        return $pyCmd.Source
    }

    throw "Could not find a Python interpreter. Create Conda env '$CondaEnvName' or set LUMINE2_PYTHON."
}
