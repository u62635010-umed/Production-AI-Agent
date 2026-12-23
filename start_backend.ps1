$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "The existing virtual environment was not found at $python. Install dependencies in .venv first."
}

Set-Location -LiteralPath $projectRoot
& $python -m uvicorn src.backend.main:app --host 127.0.0.1 --port 8000
exit $LASTEXITCODE
