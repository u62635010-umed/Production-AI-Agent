$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
$logsDirectory = Join-Path $projectRoot "Output\logs"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "The existing virtual environment was not found at $python. Install dependencies in .venv first."
}

New-Item -ItemType Directory -Path $logsDirectory -Force | Out-Null
$runId = "{0}-{1}" -f (Get-Date -Format "yyyyMMdd-HHmmss-fff"), ([guid]::NewGuid().ToString("N").Substring(0, 8))
$services = @(
    @{ Name = "backend"; Script = (Join-Path $projectRoot "start_backend.ps1") },
    @{ Name = "frontend"; Script = (Join-Path $projectRoot "start_frontend.ps1") }
)

$schedulerEnabled = $false
if (-not [string]::IsNullOrWhiteSpace($env:SCHEDULER_ENABLED)) {
    $schedulerEnabled = $env:SCHEDULER_ENABLED.Trim().ToLowerInvariant() -in @("1", "true", "yes")
} else {
    $envFile = Join-Path $projectRoot ".env"
    if (Test-Path -LiteralPath $envFile -PathType Leaf) {
        $schedulerLine = Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^\s*SCHEDULER_ENABLED\s*=' } | Select-Object -Last 1
        if ($null -ne $schedulerLine) {
            $schedulerValue = ($schedulerLine -split "=", 2)[1].Trim().Trim('"').Trim("'").ToLowerInvariant()
            $schedulerEnabled = $schedulerValue -in @("1", "true", "yes")
        }
    }
}

if ($schedulerEnabled) {
    $services += @{ Name = "scheduler"; Script = (Join-Path $projectRoot "start_scheduler.ps1") }
}

$started = foreach ($service in $services) {
    $stdout = Join-Path $logsDirectory "$runId-$($service.Name).out.log"
    $stderr = Join-Path $logsDirectory "$runId-$($service.Name).err.log"
    $arguments = @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-File", ('"{0}"' -f $service.Script)
    )
    $process = Start-Process `
        -FilePath "powershell.exe" `
        -ArgumentList $arguments `
        -WorkingDirectory $projectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $stdout `
        -RedirectStandardError $stderr `
        -PassThru
    [pscustomobject]@{
        name = $service.Name
        process_id = $process.Id
        stdout_log = $stdout
        stderr_log = $stderr
    }
}

$metadataPath = Join-Path $logsDirectory "$runId-processes.json"
$metadata = [pscustomobject]@{
    started_at = (Get-Date).ToString("o")
    project_root = $projectRoot
    services = @($started)
}
$metadata | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $metadataPath -Encoding utf8

Write-Output "Started $($started.Count) service processes."
Write-Output "Process and log paths: $metadataPath"
Write-Output "Use Get-Content -Wait on the listed log files to follow startup output."
