$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
$app = Join-Path $projectRoot "app.py"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "The existing virtual environment was not found at $python. Install dependencies in .venv first."
}

Set-Location -LiteralPath $projectRoot
& $python -m streamlit run $app --server.address 127.0.0.1
exit $LASTEXITCODE
